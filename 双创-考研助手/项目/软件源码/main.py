"""
智学伴 · 后端 API 服务
FastAPI 应用 - 提供所有 AI 学习功能的后端接口

启动方式：uvicorn main:app --reload --port 8000
"""

import os
import shutil
import uuid
import statistics
from datetime import datetime, date, timedelta
from typing import List, Optional

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

# 本地模块
from knowledge_base import (
    KNOWLEDGE_POINTS, KNOWLEDGE_DEPENDENCIES,
    ERROR_TYPES, get_all_chapters, get_knowledge_points
)
from error_analyzer import analyze_error, get_engine_stats
from learning_engine import (
    compute_forgetting_curve, compute_score_prediction,
    compute_mastery_levels, generate_learning_path,
    generate_suggestions, generate_social_data
)
try:
    import llm_service
    HAS_LLM = True
except ImportError:
    HAS_LLM = False
import sm2  # SM-2 间隔重复算法
import storage
import database  # SQLite 数据库层

# ========== 应用初始化 ==========

app = FastAPI(
    title="智学伴 API",
    description="AI 考研学习助手后端 API",
    version="2.0.0",
)

# CORS 配置（允许前端跨域访问）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 上传文件存储目录
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
PDF_DIR = os.path.join(UPLOAD_DIR, "pdf")
PPT_DIR = os.path.join(UPLOAD_DIR, "ppt")
os.makedirs(PDF_DIR, exist_ok=True)
os.makedirs(PPT_DIR, exist_ok=True)

# 初始化 SQLite 数据库
database.init_db()

# 从 users.txt 迁移旧用户到数据库（每次启动重新同步密码）
_users_txt = os.path.join(os.path.dirname(os.path.dirname(__file__)), "users.txt")
if os.path.exists(_users_txt):
    with open(_users_txt, "r", encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if ":" in _line:
                _u, _p = _line.split(":", 1)
                if _u and _p:
                    # 删除再重新创建，确保密码同步
                    _conn = database.get_conn()
                    _conn.execute("DELETE FROM users WHERE username=?", (_u,))
                    _conn.commit()
                    database.register_user(_u, _p, _u)

# ========== 请求/响应模型 ==========

class ErrorCreateRequest(BaseModel):
    question: str
    my_answer: str
    correct_answer: str
    chapter: str
    thought: str = ""


class ExerciseParseRequest(BaseModel):
    text: str
    knowledge_points: Optional[List[str]] = None


class LearningPathUpdateRequest(BaseModel):
    day_idx: int
    completed: bool


class ScoreAddRequest(BaseModel):
    score: float
    chapter: str = ""


class ExamSubmitRequest(BaseModel):
    answers: dict  # {"0": "A", "1": "B", ...}


class ErrorCreateRequestV2(BaseModel):
    question: str
    my_answer: str
    correct_answer: str
    chapter: str = ""
    thought: str = ""
    error_type: str = "未分类"
    analysis: str = ""
    advice: str = ""


# ========== 健康检查 ==========

@app.get("/health")
def health_check():
    """健康检查（含 LLM 状态）"""
    llm_status = {}
    if HAS_LLM:
        llm_status = llm_service.health_check()
        llm_status["engine_stats"] = get_engine_stats()
    return {
        "status": "ok",
        "version": "2.1.0",
        "timestamp": datetime.now().isoformat(),
        "chapters": len(KNOWLEDGE_POINTS),
        "knowledge_points": sum(len(v) for v in KNOWLEDGE_POINTS.values()),
        "llm": llm_status if HAS_LLM else {"configured": False, "message": "llm_service not available"},
    }


# ========== 文件相关 API（原有功能） ==========

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """上传 PDF/PPTX 文件"""
    # 验证文件类型
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in [".pdf", ".pptx"]:
        raise HTTPException(status_code=400, detail="仅支持 PDF 和 PPTX 格式")

    # 生成文件 ID
    file_id = storage.generate_id()
    content_type = "pdf" if ext == ".pdf" else "ppt"

    # 保存文件
    target_dir = PDF_DIR if ext == ".pdf" else PPT_DIR
    file_path = os.path.join(target_dir, f"{file_id}{ext}")
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)

    file_size = len(content)

    # 保存元数据
    meta = storage.save_file_meta(file_id, file.filename, file_size, content_type)

    return {
        "file_id": file_id,
        "original_filename": file.filename,
        "size": file_size,
        "content_type": content_type,
        "status": "uploaded",
    }


@app.post("/process/{file_id}")
def process_file(file_id: str):
    """处理文件（模拟解析）"""
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")

    storage.mark_file_processed(file_id)

    return {
        "file_id": file_id,
        "status": "success",
        "message": "文件处理完成",
    }


@app.get("/summary/{file_id}")
def generate_summary(file_id: str):
    """生成文档摘要（LLM 优先，规则兜底）"""
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")

    filename = meta.get("original_filename", "")
    chapter = _guess_chapter_from_filename(filename)
    kps = get_knowledge_points(chapter)

    # LLM 生成
    if HAS_LLM:
        llm_result = llm_service.generate_summary_with_llm(filename, chapter, kps)
        if llm_result:
            return {
                "file_id": file_id,
                "result": llm_result,
                "source": "llm",
            }

    # 规则引擎兜底
    kp_text = "、".join(kps[:5]) if kps else "基础知识"
    return {
        "file_id": file_id,
        "result": f"""## 📖 文档摘要 - {filename}

### 核心知识点
本节主要涵盖 **{chapter}** 的重要知识点，包括：

1. **{kp_text}** 等核心内容
2. 重点掌握各知识点之间的关联关系
3. 理解基本概念和原理

### 学习重点
- 掌握 **{kps[0] if kps else '基础概念'}** 的基本原理
- 理解 **{kps[1] if len(kps) > 1 else '核心算法'}** 的应用场景
- 熟悉典型例题和解题思路

### 复习建议
- 建议用时：2-3 小时
- 重点标记：{kps[0] if kps else '第一章'}、{kps[1] if len(kps) > 1 else '第二章'}
- 配套练习：课后习题 1-10 题
""",
        "source": "rule",
    }


@app.get("/exam/{file_id}")
def generate_exam(file_id: str):
    """生成考题（LLM 优先，规则兜底）"""
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")

    chapter = _guess_chapter_from_filename(meta.get("original_filename", ""))
    kps = get_knowledge_points(chapter)

    # LLM 生成
    if HAS_LLM:
        llm_result = llm_service.generate_exam_with_llm(
            meta.get("original_filename", ""), chapter, kps
        )
        if llm_result:
            return {
                "file_id": file_id,
                "result": llm_result,
                "source": "llm",
            }

    # 规则引擎兜底
    if not kps:
        kps = ["基础概念", "核心原理", "应用分析"]

    # 基于当前分钟轮换题目，避免每次都一样
    import random
    _seed = int(__import__("time").time() * 10) % 100
    random.seed(_seed)
    random.shuffle(kps)

    question_types = [
        ("选择题", f"关于「{kps[0]}」以下哪个说法是正确的？",
         "A. 这是基础概念\\nB. 这是核心原理\\nC. 这是应用分析\\nD. 以上都不对"),
        ("简答题", f"请简述「{kps[1] if len(kps) > 1 else kps[0]}」的核心要点？",
         f"「{kps[1] if len(kps) > 1 else kps[0]}」是 {chapter} 的重要内容..."),
        ("判断题", f"「{kps[2] if len(kps) > 2 else kps[0]}」是否属于 {chapter} 的核心范畴？请说明理由。",
         "是。这是该科目的基础知识点之一。"),
        ("填空题", f"在 {chapter} 中，____ 是理解 {kps[0]} 的前提条件。",
         f"「{kps[1] if len(kps) > 1 else '基本概念'}」"),
    ]

    questions = []
    for i, (qtype, qstem, qanswer) in enumerate(question_types[:4]):
        questions.append(f"{i+1}. [{qtype}] {qstem}")
        questions.append(f"   【参考答案】{qanswer}")

    return {
        "file_id": file_id,
        "result": "## 📝 模拟试题\n\n" + "\n\n".join(questions),
        "source": "rule",
    }


@app.get("/mindmap/{file_id}")
def generate_mindmap(file_id: str):
    """生成思维导图（LLM 优先，规则兜底）"""
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")

    chapter = _guess_chapter_from_filename(meta.get("original_filename", ""))
    kps = get_knowledge_points(chapter)
    deps = KNOWLEDGE_DEPENDENCIES.get(chapter, [])

    # LLM 生成
    if HAS_LLM:
        llm_result = llm_service.generate_mindmap_with_llm(chapter, kps, deps)
        if llm_result and "==SPLIT==" in llm_result:
            parts = llm_result.split("==SPLIT==")
            mermaid_code = parts[0].strip()
            description = parts[1].strip() if len(parts) > 1 else ""
            return {
                "file_id": file_id,
                "result": f"```mermaid\n{mermaid_code}\n```\n\n## 🧠 {chapter} 知识结构\n\n{description}",
                "source": "llm",
            }
        elif llm_result:
            return {
                "file_id": file_id,
                "result": llm_result,
                "source": "llm",
            }

    # 规则引擎兜底
    if not kps:
        kps = ["基础概念", "核心原理", "应用分析"]

    code = "graph TD\n"
    for i, kp in enumerate(kps):
        code += f"  K{i}[\"{kp}\"]\n"

    for dep_from, dep_to in deps:
        fi = _find_index(dep_from, kps)
        ti = _find_index(dep_to, kps)
        if fi >= 0 and ti >= 0:
            code += f"  K{fi} --> K{ti}\n"

    if not deps:
        for i in range(len(kps) - 1):
            code += f"  K{i} --> K{i+1}\n"

    return {
        "file_id": file_id,
        "result": f"```mermaid\n{code}\n```\n\n## 🧠 {chapter} 知识结构\n\n以上思维导图展示了「{chapter}」的核心知识点及其关联关系。",
        "source": "rule",
    }


@app.get("/files")
def list_files():
    """获取文件列表"""
    files = storage.list_files()
    return {"files": files}


# ========== 错题本 API（新功能） ==========

@app.post("/api/errors/analyze")
def analyze_error_endpoint(req: ErrorCreateRequest):
    """AI 错题归因分析"""
    result = analyze_error(
        question=req.question,
        my_answer=req.my_answer,
        correct_answer=req.correct_answer,
        chapter=req.chapter,
        thought=req.thought,
    )

    # 保存到数据库
    entry = {
        "question": req.question,
        "my_answer": req.my_answer,
        "correct_answer": req.correct_answer,
        "chapter": req.chapter,
        "thought": req.thought,
        "result": result,
    }
    saved = storage.save_error(entry)

    return {
        "id": saved["id"],
        "created_at": saved["created_at"],
        "result": result,
    }


@app.get("/api/errors")
def list_errors(chapter: Optional[str] = None, error_type: Optional[str] = None):
    """获取错题列表"""
    errors = storage.get_errors()

    if chapter and chapter != "all":
        errors = [e for e in errors if e.get("result", {}).get("chapter") == chapter
                  or e.get("chapter") == chapter]
    if error_type and error_type != "all":
        errors = [e for e in errors if e.get("result", {}).get("error_type") == error_type]

    return {"errors": errors, "total": len(errors)}


@app.delete("/api/errors/{error_id}")
def delete_error(error_id: str):
    """删除错题"""
    success = storage.delete_error(error_id)
    if not success:
        raise HTTPException(status_code=404, detail="错题未找到")
    return {"status": "deleted"}


# ========== 习题集 API（新功能） ==========

@app.post("/api/exercises/parse")
def parse_exercises(req: ExerciseParseRequest):
    """解析并标注习题"""
    text = req.text
    lines = [l.strip() for l in text.split("\n") if l.strip()]

    exercises = []
    current = None

    for line in lines:
        # 匹配题号
        import re
        qm = re.match(r"^(\d+)[.、）)]?\s+(.+)", line)
        if qm:
            if current and current.get("stem"):
                exercises.append(current)
            current = {"stem": qm.group(2), "options": [], "answer": "",
                       "type": "选择题", "knowledge_points": [], "difficulty": "中等",
                       "chapter": ""}
            continue

        # 匹配选项
        om = re.match(r"^([A-E])[.、）)]?\s*(.*)", line)
        if om and current:
            current["options"].append({"label": om.group(1), "text": om.group(2)})
            continue

        # 匹配答案
        am = re.match(r"^(?:正确?)?答案[：:]\s*(.+)", line)
        if am and current:
            current["answer"] = am.group(1).strip()
            continue

        # 追加到当前题目
        if current and current.get("stem"):
            current["stem"] += " " + line

    if current and current.get("stem"):
        exercises.append(current)

    # AI 标注知识点
    for ex in exercises:
        tags = _auto_tag(ex)
        ex["knowledge_points"] = tags["kps"]
        ex["difficulty"] = tags["difficulty"]
        ex["type"] = "选择题" if ex.get("options") else "简答题"
        ex["chapter"] = tags.get("chapter", "")
        ex["id"] = storage.generate_id()

    # 保存
    existing = storage.get_exercises()
    storage.save_exercises(existing + exercises)

    return {"exercises": exercises, "count": len(exercises)}


@app.get("/api/exercises")
def list_exercises(knowledge_point: Optional[str] = None):
    """获取习题列表"""
    exercises = storage.get_exercises()
    if knowledge_point and knowledge_point != "all":
        exercises = [e for e in exercises
                     if knowledge_point in e.get("knowledge_points", [])]
    return {"exercises": exercises, "total": len(exercises)}


@app.delete("/api/exercises")
def clear_exercises():
    """清空习题"""
    storage.clear_exercises()
    return {"status": "cleared"}


# ========== 仪表盘 API（新功能） ==========

@app.get("/api/dashboard")
def get_dashboard():
    """获取仪表盘数据（带缓存）"""
    cached = storage.get_dashboard()
    if cached:
        return cached

    # 首次生成
    return _generate_dashboard_data()


@app.post("/api/dashboard/refresh")
def refresh_dashboard():
    """刷新仪表盘数据"""
    data = _generate_dashboard_data()
    return data


def _generate_dashboard_data() -> dict:
    """生成完整的仪表盘数据"""
    errors = storage.get_errors()
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data] if scores_data else []

    # 生成模拟历史成绩（如果没有真实数据）
    if not score_values:
        score_values = [50 + i * 3 + (i % 5) * 2 for i in range(12)]
        score_values = [min(95, max(30, s)) for s in score_values]

    # 构建成绩历史
    score_history = []
    for i, s in enumerate(score_values):
        score_history.append({
            "week_label": f"第{i+1}周",
            "score": round(s, 1),
            "date": datetime.now().isoformat(),
        })

    # 掌握度分析
    mastery = compute_mastery_levels(errors)
    weak_chapters = [ch for ch, score in mastery.items() if score < 60]

    # 遗忘曲线
    forgetting_curve = compute_forgetting_curve(days=30, stability=7.0)

    # 分数预测
    slope, intercept, future_scores = compute_score_prediction(score_values)
    predicted_score = future_scores[0]["pred"] if future_scores else \
        (score_values[-1] if score_values else 60)

    # 生成建议
    suggestions = generate_suggestions(mastery, weak_chapters, len(weak_chapters))

    # 统计
    total_kps = sum(len(v) for v in KNOWLEDGE_POINTS.values())
    avg_mastery = statistics.mean(mastery.values()) if mastery else 50
    mastered_count = round(avg_mastery / 100 * total_kps)

    data = {
        "score_history": score_history,
        "predicted_score": round(predicted_score, 1),
        "mastery": mastery,
        "forgetting_curve": forgetting_curve,
        "alert_count": len(weak_chapters),
        "weak_chapters": weak_chapters,
        "future_scores": future_scores,
        "suggestions": suggestions,
        "total_knowledge_points": total_kps,
        "mastered_count": mastered_count,
        "score_history_last": score_values[-1] if score_values else 0,
        "score_history_prev": score_values[-2] if len(score_values) > 1 else 0,
    }

    storage.save_dashboard(data)
    return data


# ========== 学习路径 API ==========

@app.get("/api/learning-path")
def get_learning_path():
    """获取学习路径"""
    cached = storage.get_learning_path()
    if cached:
        return {"path": cached}

    # 首次生成
    dashboard = _generate_dashboard_data()
    path = generate_learning_path(dashboard["mastery"], dashboard["weak_chapters"])
    storage.save_learning_path(path)
    return {"path": path}


@app.post("/api/learning-path/update")
def update_learning_path(req: LearningPathUpdateRequest):
    """更新某天的完成状态"""
    result = storage.update_learning_path_day(req.day_idx, req.completed)
    if result is None:
        raise HTTPException(status_code=400, detail="无效的 day_idx")
    return {"path": result}


# ========== 社交 API ==========

@app.get("/api/social")
def get_social():
    """获取社交数据"""
    cached = storage.get_social()
    if cached:
        return cached

    # 首次生成
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data]
    data = generate_social_data(score_values)
    storage.save_social(data)
    return data


@app.post("/api/social/refresh")
def refresh_social():
    """刷新社交数据"""
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data]
    data = generate_social_data(score_values)
    storage.save_social(data)
    return data


# ========== 成绩记录 API ==========

@app.post("/api/scores")
def add_score_record(req: ScoreAddRequest):
    """添加成绩记录"""
    entry = storage.add_score(req.score, req.chapter)
    return entry


@app.get("/api/scores")
def list_scores():
    """获取成绩历史"""
    scores = storage.get_scores()
    return {"scores": scores}


# ========== 真题数据 API ==========

# 内嵌三年完整真题（40选择题 + 7综合题）
EXAM_DATA = {
    2024: {"year":2024,"title":"2024年计算机学科专业基础","answers":"D A A B D A D A B C D B B C D D C B C B A C A A D A A B A C C C B C D B D D C D".split(" "),
    "q": [
        {"id": 1, "stem": "已知带头结点的非空单链表L的头指针为h,结点结构为data next,其中next是指向直接后继结 点的指针。现有指针p和q,若p指向L中非首且非尾的任意一个结点,则执行语句序列 \"q= p->next ; p->next =q->next ; q->next=h->next ; h->next=q \"的结果是()。", "options": [{"l": "A", "t": "在p所指结点后插入q所指结点"}, {"l": "B", "t": "在q所指结点后插入p所指结点"}, {"l": "C", "t": "将p所指结点移动到L的头结点之后"}, {"l": "D", "t": "将q所指结点移动到L的头结点之后"}], "answer": "D"},
        {"id": 2, "stem": "与表达式 x+y*(z-u)/v 等价的后缀表达式是()。", "options": [{"l": "A", "t": "x y z u - * v / +"}, {"l": "B", "t": "x y z u-v / *+"}, {"l": "C", "t": "+x / * y-z u v"}, {"l": "D", "t": "+x * y-z u v"}], "answer": "A"},
        {"id": 3, "stem": "若 p q 和v均为二叉树T中的结点,v有两个孩子结点,的中序遍历序列形如\"..., p v q...\", 则下列叙述中,正确的是()。", "options": [{"l": "A", "t": "p 没有右孩子, q 没有左孩子"}, {"l": "B", "t": "p 没有右孩子, q 有左孩子"}, {"l": "C", "t": "p 有右孩子, q 没有左孩子"}, {"l": "D", "t": "p 有右孩子, q 有左孩子"}], "answer": "A"},
        {"id": 4, "stem": "若无向图 G=(V, E) 的邻接多重表如下图所示,则 G 中顶点 b 与 d 的度分别是()。", "options": [{"l": "A", "t": "0,2"}, {"l": "B", "t": "2,4"}, {"l": "C", "t": "2,5"}, {"l": "D", "t": "3,4"}], "answer": "B"},
        {"id": 5, "stem": "下列数据结构中,不适合直接使用折半查找的是()。", "options": [{"l": "A", "t": "仅I、III"}, {"l": "B", "t": "仅II、IV"}, {"l": "C", "t": "仅I、II、IV"}, {"l": "D", "t": "I、II、IV"}], "answer": "D"},
        {"id": 6, "stem": "KMP算法使用修正后的next数组进行模式匹配,模式串 S= \"aabaab\" ,当主串中某字符与S中某 字符失配时,S将向右滑动的最长距离是()。", "options": [{"l": "A", "t": "5"}, {"l": "B", "t": "4"}, {"l": "C", "t": "3"}, {"l": "D", "t": "2"}], "answer": "A"},
        {"id": 7, "stem": "一棵二叉搜索树如右图所示, k₁、k₂、k₃ 分别是对应结点中保存的关键字。 子树T的任一结点中保存的关键字x满足的是()。", "options": [{"l": "A", "t": "x<k₁"}, {"l": "B", "t": "x>k₂"}, {"l": "C", "t": "k₁<x<k₃"}, {"l": "D", "t": "k₃<x<k₂"}], "answer": "D"},
        {"id": 8, "stem": "使用快速排序算法对含 n(n ≥3) 个元素的数组 M 进行排序,若第一趟排序 将 M 中除枢轴外的 n-1 个元素划分为均不为空的 P 和 Q 两块,则下列叙述中, 正确的是()。", "options": [{"l": "A", "t": "P 与 Q 块间有序"}, {"l": "B", "t": "P 与 Q 均块内有序"}, {"l": "C", "t": "P 和 Q 的元素个数大致相等"}, {"l": "D", "t": "P 和 Q 中均不存在相等的元素"}], "answer": "A"},
        {"id": 9, "stem": "已知关键字序列28,22, 20, 19,8,12,15,5是大根堆(最大堆),对该堆进行两次删除操作后, 得到的新堆是()。", "options": [{"l": "A", "t": "20, 19, 15, 12, 8,5"}, {"l": "B", "t": "20, 19, 15,5,8, 12"}, {"l": "C", "t": "20, 19, 12, 15, 8,5"}, {"l": "D", "t": "20, 19, 8, 12, 15,5"}], "answer": "B"},
        {"id": 10, "stem": "现有由关键字组成的3个有序序列(3,5)、(7,9)和(6),若按从左至右的次序选择有序序列进行 二路归并排序,则关键字之间的总比较次数是()。", "options": [{"l": "A", "t": "3"}, {"l": "B", "t": "4"}, {"l": "C", "t": "5"}, {"l": "D", "t": "6"}], "answer": "C"},
        {"id": 11, "stem": "在外排序中,利用败者树对初始为升序的归并段进行多路归并,败者树中记录\"冠军\"的结 点保存的是()。", "options": [{"l": "A", "t": "最大关键字"}, {"l": "B", "t": "最小关键字"}, {"l": "C", "t": "最大关键字所在的归并段号"}, {"l": "D", "t": "最小关键字所在的归并段号"}], "answer": "D"},
        {"id": 12, "stem": "C语言代码段如下,执行该代码段后,j的值是()。", "options": [{"l": "A", "t": "-32777"}, {"l": "B", "t": "-32759"}, {"l": "C", "t": "32759"}, {"l": "D", "t": "32777"}], "answer": "B"},
        {"id": 13, "stem": "通常情况下,将汇编语言程序中实现特定功能的指令序列定义成一条伪指令(pseudoinstruction)。 下列选项中,CPU能理解并直接执行的是()。", "options": [{"l": "A", "t": "仅I、IV"}, {"l": "B", "t": "仅II、III"}, {"l": "C", "t": "仅III、IV"}, {"l": "D", "t": "仅I、III、IV"}], "answer": "B"},
        {"id": 14, "stem": "某科学实验中,需要使用大量的整型参数,为了在保证表数精度的基础上提高运算速度,需 要选择合理的数据表示方法。若整型参数a、 β 的取值范围分别为 -2^20 ~ 2^20 、 -2^40 ~ 2^40 ,则下 列选项中,a、 β 最适宜采用的数据表示方法分别是()。", "options": [{"l": "A", "t": "32位整数、32位整数"}, {"l": "B", "t": "单精度浮点数、单精度浮点数"}, {"l": "C", "t": "32位整数、双精度浮点数"}, {"l": "D", "t": "单精度浮点数、双精度浮点数"}], "answer": "C"},
        {"id": 15, "stem": "下列关于整数乘法运算的叙述中,错误的是()。", "options": [{"l": "A", "t": "用阵列乘法器实现的乘运算可以在一个时钟周期内完成"}, {"l": "B", "t": "用ALU和移位器实现的乘运算无法在一个时钟周期内完成"}, {"l": "C", "t": "变量与常数的乘运算可编译优化为若干条移位及加/减运算指令"}, {"l": "D", "t": "两个变量的乘运算无法编译转换为移位及加法等指令的循环实现"}], "answer": "D"},
        {"id": 16, "stem": "对于页式虚拟存储管理系统,下列关于存储器层次结构的叙述中,错误的是()。", "options": [{"l": "A", "t": "Cache-主存层次的交换单位为主存块,主存-外存层次的交换单位为页"}, {"l": "B", "t": "Cache-主存层次替换算法由硬件实现,主存-外存层次替换算法由软件实现"}, {"l": "C", "t": "Cache-主存层次可采用回写法写策略,主存-外存层次通常采用回写法写策略"}, {"l": "D", "t": "Cache-主存层次可采用直接映射方式,主存-外存层次通常采用直接映射方式"}], "answer": "D"},
        {"id": 17, "stem": "某计算机按字节编址,采用页式虚拟存储管理方式,虚拟地址为32位,主存地址为30位,页 大小为1KB。若TLB共有32个表项,采用4路组相联映射方式,则TLB表项中标记字段的位数 至少是()。", "options": [{"l": "A", "t": "17"}, {"l": "B", "t": "18"}, {"l": "C", "t": "19"}, {"l": "D", "t": "20"}], "answer": "C"},
        {"id": 18, "stem": "下列事件中,不是在MMU地址转换过程中检测的是()。", "options": [{"l": "A", "t": "访问越权"}, {"l": "B", "t": "Cache缺失"}, {"l": "C", "t": "页面缺失"}, {"l": "D", "t": "TLB缺失"}], "answer": "B"},
        {"id": 19, "stem": "对于采用\"取指、译码/取数、执行、访存、写回\"5段流水线的RISC数据通路,下列关于指 令流水线数据冒险处理的叙述中,错误的是()。", "options": [{"l": "A", "t": "相邻两条指令中的操作数相关可能引起数据冒险"}, {"l": "B", "t": "在数据相关的指令间插入\"气泡\"能避免数据冒险"}, {"l": "C", "t": "所有数据冒险都可以通过加入转发(旁路)电路解决"}, {"l": "D", "t": "所有数据冒险都能通过调整指令顺序和插入nop指令解决"}], "answer": "C"},
        {"id": 20, "stem": "某存储器总线的时钟频率为420MHz,总线宽度为64位,每个时钟周期传送2次数据:其总线事务支持突发传送方式,最多传送8次数据,第1个时钟周期传送地址和读/写命令,从第4个至第个时钟期连续传送8次数据。该总的总线带宽(最大数据传输率)为()", "options": [{"l": "A", "t": "3.84GB/s"}, {"l": "B", "t": "6.72GB/s C. 30.72GB/s"}, {"l": "D", "t": "53.76GB/s"}], "answer": "B"},
        {"id": 21, "stem": "下列关于中断I/O方式的叙述中,错误的是()。", "options": [{"l": "A", "t": "中断屏蔽字用于确定中断响应的优先级"}, {"l": "B", "t": "保存断点和程序状态字在中断响应阶段完成"}, {"l": "C", "t": "保存通用寄存器和设置新中断屏蔽字由软件实现"}, {"l": "D", "t": "单重中断方式下中断处理时CPU处于关中断状态"}], "answer": "A"},
        {"id": 22, "stem": "DMA控制I/O方式下,设备的输入/输出由DMA控制器控制完成,此时,DMA控制器控制的数 据传输通路位于()。", "options": [{"l": "A", "t": "CPU和主存之间"}, {"l": "B", "t": "CPU和DMA控制器之间"}, {"l": "C", "t": "设备接口和主存之间"}, {"l": "D", "t": "设备接口和DMA控制器之间"}], "answer": "C"},
        {"id": 23, "stem": "下列关于中断、异常和系统调用的叙述中,错误的是()。", "options": [{"l": "A", "t": "中断或异常发生时,CPU处于内核态"}, {"l": "B", "t": "每个系统调用都有对应的内核服务例程"}, {"l": "C", "t": "中断处理程序开始执行时,CPU处于内核态"}, {"l": "D", "t": "系统添加新类型设备时,需注册相应的中断服务例程"}], "answer": "A"},
        {"id": 24, "stem": "下列选项中,操作系统在终止进程时不一定执行的是()。", "options": [{"l": "A", "t": "终止子进程"}, {"l": "B", "t": "回收进程占用的设备"}, {"l": "C", "t": "释放进程控制块"}, {"l": "D", "t": "回收为进程分配的内存"}], "answer": "A"},
        {"id": 25, "stem": "在支持页式存储管理的系统中,进程切换时操作系统需要执行的操作是()。", "options": [{"l": "A", "t": "仅III"}, {"l": "B", "t": "仅I、II"}, {"l": "C", "t": "仅I、III"}, {"l": "D", "t": "I、II、III"}], "answer": "D"},
        {"id": 26, "stem": "文件系统需占用部分外存空间记录空闲块位置。下列方法中,占用外存空间的大小与当前空 闲块数量无关的是()。", "options": [{"l": "A", "t": "位图法"}, {"l": "B", "t": "空闲表法"}, {"l": "C", "t": "成组链接法"}, {"l": "D", "t": "空闲链表法"}], "answer": "A"},
        {"id": 27, "stem": "下列算法中,每次回收分区时仅合并大小相等的空闲分区的是()。", "options": [{"l": "A", "t": "伙伴算法"}, {"l": "B", "t": "最佳适应算法"}, {"l": "C", "t": "最坏适应算法"}, {"l": "D", "t": "首次适应算法"}], "answer": "A"},
        {"id": 28, "stem": "若进程P中的线程T先打开文件,得到文件描述符fd,再创建两个线程Ta和Tb,则下列资源中, Ta与Tb可共享的是()。", "options": [{"l": "A", "t": "仅I"}, {"l": "B", "t": "仅I、III"}, {"l": "C", "t": "仅II、III"}, {"l": "D", "t": "I、II、III"}], "answer": "B"},
        {"id": 29, "stem": "下列系统调用的实现中,包含文件按名查找功能的是()。", "options": [{"l": "A", "t": "open()"}, {"l": "B", "t": "read()"}, {"l": "C", "t": "write()"}, {"l": "D", "t": "close()"}], "answer": "A"},
        {"id": 30, "stem": "假设某系统使用时间片轮转调度算法进行CPU调度,时间片大小为5ms,系统共有10个进程, 初始时均处于就绪队列,执行结束前仅处于执行态或就绪态。若队尾的进程P所需CPU时间最 短,时间为25ms,在不考虑系统开销的情况下,则进程P的周转时间为()。", "options": [{"l": "A", "t": "200ms"}, {"l": "B", "t": "205ms"}, {"l": "C", "t": "250ms"}, {"l": "D", "t": "295ms"}], "answer": "C"},
        {"id": 31, "stem": "键盘中断服务例程执行结束时,所输入数据的存放位置是()。", "options": [{"l": "A", "t": "用户缓冲区"}, {"l": "B", "t": "CPU中的通用寄存器"}, {"l": "C", "t": "内核缓冲区"}, {"l": "D", "t": "键盘控制器的数据寄存器"}], "answer": "C"},
        {"id": 32, "stem": "某磁盘的磁道数为400(磁道号为0~399),采用循环扫描算法(CSCAN)进行磁调度,完 成对200号磁道的请求后,磁头向磁道号小的方向移动。若还有7个磁请求,对应的磁道 号分别为300,120, 110,0,160, 210,399,则完成上述磁盘访问请求后磁头移动的距离是()。", "options": [{"l": "A", "t": "599"}, {"l": "B", "t": "619"}, {"l": "C", "t": "788"}, {"l": "D", "t": "799"}], "answer": "C"},
        {"id": 33, "stem": "若某分组交换网络及每段链路的带宽如下图所示,则H1到H2的最大吞吐量约为", "options": [{"l": "A", "t": "1Mb/s"}, {"l": "B", "t": "10Mb/s"}, {"l": "C", "t": "100Mb/s"}, {"l": "D", "t": "1000Mb/s"}], "answer": "B"},
        {"id": 34, "stem": "在下列二进制数字调制方法中,需要2个不同频率载波的是()。", "options": [{"l": "A", "t": "ASK"}, {"l": "B", "t": "PSK"}, {"l": "C", "t": "FSK"}, {"l": "D", "t": "DPSK"}], "answer": "C"},
        {"id": 35, "stem": "如下图所示的支持VLAN划分的交换机,已按端口划分了3个VLAN,部分端口连接主机的IP 地址和MAC地址如图中所示,ARP表结构为<IP地址,MAC地址, TTL>。下列选项中,不会 出现在H4的ARP表中的是()。", "options": [{"l": "A", "t": "192.168.3.81, 00-18-A2-3B-36-21, 14:32:00"}, {"l": "B", "t": "192.168.3.91, 00-3E-C2-39-12-B5, 14:37:00"}, {"l": "C", "t": "192.168.3.125, 00-E5-78-4A-09-B2, 14:45:00"}, {"l": "D", "t": "192.168.3.129, 00-08-6E-05-A7-82, 14:52:00"}], "answer": "D"},
        {"id": 36, "stem": "在采用CSMA/CA的802.11无线局域网中, DIFS =128 μs , SIFS=28 μs ,RTS、CTS和ACK帧的 传输时延分别是3us、2us和2us,忽略信号传播时延。若主机A欲向AP发送一个总长度为1998B 的数据帧,无线链路带宽为54Mb/s,则隐藏站B收到AP发送的CTS帧时,设置的网络分配向 量NAV的值是()。", "options": [{"l": "A", "t": "326us"}, {"l": "B", "t": "354us"}, {"l": "C", "t": "385us"}, {"l": "D", "t": "513us"}], "answer": "B"},
        {"id": 37, "stem": "主机甲通过选择重传(SR)滑动窗口协议向主机乙发 送帧的部分过程如右图所示,Fx为数据帧,ACKx为 确认帧, x 是位数为3比特的序号。乙只对正确接收的 数据帧进行独立确认,发送窗口与接收窗口大小相同 且均为最大值。甲在 t₁时刻和 t₂时刻发送的数据帧分别 是()。", "options": [{"l": "A", "t": "F1,F3"}, {"l": "B", "t": "F1, F4"}, {"l": "C", "t": "F3,F1"}, {"l": "D", "t": "F4,F1"}], "answer": "D"},
        {"id": 38, "stem": "假设主机H通过TCP向服务器发送长度为3000B的报 文,往返时间 RTT=10 ms ,最长报文段寿命 MSL=30 s , 最大报文段长度 MSS =1000 B ,忽略TCP段的传输时 延,报文传输结束后H首先请求断开连接,则从H请求 建立TCP连接时刻起,到H进入CLOSED状态为止,所 需的时间至少是()。", "options": [{"l": "A", "t": "30.03s"}, {"l": "B", "t": "30.04s"}, {"l": "C", "t": "60.03s"}, {"l": "D", "t": "60.04s"}], "answer": "D"},
        {"id": 39, "stem": "若UDP协议在计算校验和过程中,计算得到中间结果为10111001 10110110时,还需要加上最", "options": [{"l": "A", "t": "0001 1111 0111 1011"}, {"l": "B", "t": "0001 1111 0111 1100"}, {"l": "C", "t": "1110 0000 1000 0011"}, {"l": "D", "t": "1110 0000 1000 0100"}], "answer": "C"},
        {"id": 40, "stem": "若浏览器不支持并行TCP连接,使用非持久的HTTP/1.0协议请求浏览1个Web页,该页中引用 同一网站上的7个小图像文件,则从浏览器为传输Web页请求建立TCP连接开始,到接收完所 有内容为止,所需要的往返时间RTT数至少是()。", "options": [{"l": "A", "t": "4"}, {"l": "B", "t": "9"}, {"l": "C", "t": "14"}, {"l": "D", "t": "16"}], "answer": "D"},
    ],
    "cq":[
        {"id":41,"stem":"设计算法int uniquely(MGraph G)判定有向图是否存在唯一拓扑序列。\n1)算法设计思想 2)C/C++代码","answer":"每次入度为0的顶点有且仅有一个则拓扑序列唯一。用队列存储入度为0的顶点，每次弹出后更新邻接点入度。","chapter":"数据结构"},
        {"id":42,"stem":"关键字序列20,3,11,18,9,14,7散列表HT长11，H(key)=(key×3)%11，二次探测Hk=(H0+k²)%11。\n1)构造HT 2)查找14比较序列 3)查找8失败地址","answer":"装填因子7/11。14:H0=9→H1=10成功。8:H0=2空。","chapter":"数据结构"},
        {"id":43,"stem":"计算机M字长32位按字节编址，32位定长指令字，分析add/slli/lw指令格式。\n1)寄存器数?shamt占5位原因 2)add执行后F/OF/CF 3)slli的Ext可0可1原因 4)lw的Ext/ALUctr 5)机器码A040A103H分析","answer":"32个寄存器。shamt5位表示32位移位数。Ext=1符号扩展。","chapter":"计组"},
        {"id":44,"stem":"sum+=a[i]对应指令序列slli r4,r2,2 / add r4,r3,r4 / lw r5,0(r4) / add r1,r1,r5。\n1)a首址/i/sum寄存器编号 2)a[5]地址和机器数 3)slli机器码","answer":"a首址r3,i在r2,sum在r1。a[5]地址=0013DFF0+20=0013E004H。","chapter":"计组"},
        {"id":45,"stem":"页式虚拟存储页4MB，页表起始虚址B8C00000H映射到物理65400000H。\n1)12345678H缺页后页表项虚/物理地址 2)页表所在页页号","answer":"页号048H，页表项虚址B8C00120H，物理65400120H。","chapter":"操作系统"},
        {"id":46,"stem":"缓冲区B操作C1写/C2读/C3修改。\n1)C1代码是临界区？2)P1执行C1,P2执行C2同步 3)P1,P2执行C3互斥","answer":"是临界区。信号量S=1,empty=1,full=0。P(empty)→C1→V(full)。","chapter":"操作系统"},
        {"id":47,"stem":"AS1~AS4自治系统互连，AS1运行RIP，AS3小规模，AS4大规模。\n1)AS4选RIP还是OSPF 2)AS3内TTL至少 3)R11~R16路由收敛时间","answer":"OSPF；TTL≥16。RIP收敛时间取决于距离向量交换。","chapter":"计网"},
    ]},
    2023: {"year":2023,"title":"2023年计算机学科专业基础","answers":"D C A B A B B B C C D C A A C B A B C D D C D A C D C D B C B D D C B C D A B D".split(" "),
    "q": [
        {"id": 1, "stem": "下列对顺序存储的有序表(长度为 n )实现给定操作的算法中,平均时间复杂度为 O(1) 的是()。", "options": [{"l": "A", "t": "查找包含指定值元素的算法"}, {"l": "B", "t": "插入包含指定值元素的算法"}, {"l": "C", "t": "删除第 i(1 ≤i ≤n) 个元素的算法"}, {"l": "D", "t": "获取第 i(1 ≤i ≤n) 个元素的算法"}], "answer": "D", "explanation": "【解析】A选项的操作涉及在有序表中搜索给定值元素。在顺序存储结构中,可以通过遍历数 组来进行搜索,遍历的时间复杂度为 O(n) ,也可以采用折半查找,遍历的时间复杂度为 O(log n)。 B选项的操作涉及将给定值元素插入到有序表中的适当位置。在顺序存储结构中,插入一个元 素可能需要移动其他元素,以便为新元素腾出空间。这个过程的时间复杂度取决于元素的插入 位置,最坏情况下可能需要移动整个数组,时间复杂度为 O(n)。C选项涉及从有序表中删除指定 位置的元素。在顺序存储结构中,删除一个元素后,后面的元素需要向前移动以填补空缺。 这个过程的时间复杂度也取决于删除位置,最坏情况下可能需要移动整个数组,时间复杂度为 O(n)。 D选项的操作涉及直接访问有序表中指定位置的元素值,在顺序存储结构中,可以通过索引来 直接访问数组中的元素,因此这个操作的时间复杂度为 O(1)。所以本题的正确选项为D。"},
        {"id": 2, "stem": "现有非空双向链表L,其结点结构为:prev data next,prev是指向直接前驱结点的指针, next是指向后继结点的指针。若要在L中指针 P 所指向的节点(非尾结点)之后插入指针s指 向的新结点,则在执行了语句序列 \"s -> next =p -> next ; p -> next =s \" 后,下列语句序列中还需 要执行的是()。", "options": [{"l": "A", "t": "s-> next -> prev =p ; s -> prev =p;"}, {"l": "B", "t": "p-> next -> prev =s ; s -> prev =p;"}, {"l": "C", "t": "s -> prev =s-> next -> prev; s -> next -> prev =s;"}, {"l": "D", "t": "p-> next -> prev =s-> prev; s-> next -> prev =p;"}], "answer": "C"},
        {"id": 3, "stem": "若采用三元组表存储结构存储稀疏矩阵M,则除三元组表外,下列数据中还需要保存的是()。", "options": [{"l": "A", "t": "仅I、III"}, {"l": "B", "t": "仅I、IV"}, {"l": "C", "t": "仅II、IV"}, {"l": "D", "t": "I、II、III、IV"}], "answer": "A", "explanation": "【解析】存储稀疏矩阵M,我们只需要知道M的行数和列数,便可以算出该矩阵共有多少个元素,三元组存储每个非零元素的位置,当我们需要某个位置的元素,可以先根据M的行数 和列数判断是否越界,如果没有越界,在三元组进行查找,如果三元组没有保存对应位置的值, 代表矩阵中该位置的值为 0。所以正确选项为A。"},
        {"id": 4, "stem": "在由6个字符组成的字符集S中,各字符出现的频次分别为3,4,5,6,8,10,为S构造的哈 夫曼编码的加权平均长度为()。", "options": [{"l": "A", "t": "2.4"}, {"l": "B", "t": "2.5"}, {"l": "C", "t": "2.67"}, {"l": "D", "t": "2.75"}], "answer": "B", "explanation": "【解析】计算字符集S构造的哈夫曼编码的加权平均长度,我们需要使用字符的频次来确定 每个字符的编码长度,并计算加权平均值。给定字符集S中各字符出现的频次为3,4,5,6,8,10, 我们可以按照哈夫曼编码算法构造哈夫曼树。加权平均长度=((3+4+5+6)×3+(8+10)×2)/(3+4+5+6+8+10)=2.5 。"},
        {"id": 5, "stem": "已知一棵二叉树的树形如右图所示,若其后序遍历序列为f,d,b,e,c,a, 则其先(前)序遍历序列是()。", "options": [{"l": "A", "t": "a,e,d,f,b,c"}, {"l": "B", "t": "a,c,e,b,d,f"}, {"l": "C", "t": "c,a,b,e,f,d D, d,f,e,b,a,c"}], "answer": "A", "explanation": "【解析】后序序列fdbeca,a为树根；a左子树4个结点(f,d,b,e)，右子树c；e是左子树根，e左f,d，右b；d左f。先序:a e d f b c。"},
        {"id": 6, "stem": "已知无向连通图G中各边的权值均为 1 。下列算法中,一定能够求出图G中从某顶点到其余各 个顶点最短路径的是()。", "options": [{"l": "A", "t": "仅I"}, {"l": "B", "t": "仅III"}, {"l": "C", "t": "I、II"}, {"l": "D", "t": "I、II、III"}], "answer": "B", "explanation": "【解析】Prim、Kruskal是最小生成树算法；无权图边权全1，BFS天然求单源最短路径。"},
        {"id": 7, "stem": "下列非空 B 树的叙述中,正确的是()。", "options": [{"l": "A", "t": "仅I"}, {"l": "B", "t": "I、II"}, {"l": "C", "t": "III、IV"}, {"l": "D", "t": "I、II、IV"}], "answer": "B", "explanation": "【解析】I插入结点满则分裂，树高+1正确；II删除非叶子关键字要下移到叶子删除，叶子必变；III可在非叶子命中；IV插入关键字可能上浮到上层，错误。"},
        {"id": 8, "stem": "对含有600个元素的有序顺序表进行折半查找,关键字间的比较次数最多是()。", "options": [{"l": "A", "t": "9"}, {"l": "B", "t": "10"}, {"l": "C", "t": "30"}, {"l": "D", "t": "300"}], "answer": "B", "explanation": "【解析】2^9=512<600，2^10=1024>600，折半查找最多比较10次。"},
        {"id": 9, "stem": "现有长度为5,初始为空的散列表HT,散列表函数 H(k)=(k+4) % 5 ,用线性探查再散列法解 决冲突。若将关键字序列2022,12,25依次插入HT中,然后删除关键字25,则HT中查找失 败的平均查找长度为()。", "options": [{"l": "A", "t": "1"}, {"l": "B", "t": "1.6"}, {"l": "C", "t": "1.8"}, {"l": "D", "t": "2.2"}], "answer": "C", "explanation": "【解析】H(k)=(k+4)%5，2022:H=(2022+4)%5=1；12:(12+4)%5=1冲突，k=1→(1+1)%5=2；25:(25+4)%5=4；删除25做删除标记；失败ASL=(1+3+2+1+2)/5=1.8。"},
        {"id": 10, "stem": "下列排序算法中,不稳定的是()。", "options": [{"l": "A", "t": "I、II"}, {"l": "B", "t": "II、V"}, {"l": "C", "t": "I、 III、IV"}, {"l": "D", "t": "III、IV、V"}], "answer": "C"},
        {"id": 11, "stem": "使用快速排序算法对数据进行升序排序,若经过一次划分后得到的数据序列是68,11,70,23, 80,77,48,81,93,88,则该次划分的枢轴是()。", "options": [{"l": "A", "t": "11"}, {"l": "B", "t": "70"}, {"l": "C", "t": "80"}, {"l": "D", "t": "81"}], "answer": "D", "explanation": "【解析】升序划分：左全部<枢轴，右全部>枢轴，81左侧全小、右侧全大。"},
        {"id": 12, "stem": "若机器M的主频为1.5GHz,在M上执行程序P指令条数为 5×10^5，P的平均CPI为1.2,则P 在M上的指令执行速度和用户CPU时间分别为()。", "options": [{"l": "A", "t": "0.8GIPS, 0.4ms"}, {"l": "B", "t": "0.8GIPS, 0.4 us"}, {"l": "C", "t": "1.25GIPS, 0.4ms"}, {"l": "D", "t": "1.25GIPS, 0.4 us"}], "answer": "C"},
        {"id": 13, "stem": "若short型变量 x=-8190 ,则 x 的机器数是()。", "options": [{"l": "A", "t": "E002H"}, {"l": "B", "t": "E001H"}, {"l": "C", "t": "9FFFH"}, {"l": "D", "t": "9FFEH"}], "answer": "A", "explanation": "【解析】short16位，-8190原码0001 1111 1111 1110，补码1110 0000 0000 0010=E002H。"},
        {"id": 14, "stem": "已知float型变量用IEEE754单精度浮点数格式表示。若float型变量x的机器数为80200000H, 则 x 的值是()。", "options": [{"l": "A", "t": "-2^(-128)"}, {"l": "B", "t": "-1.01 × 2^(-127)"}, {"l": "C", "t": "-1.01 × 2^(-126)"}, {"l": "D", "t": "非数(NaN)"}], "answer": "A", "explanation": "【解析】80200000H=1 00000000 01000000000000000000000；阶码全0非规格，尾数0.01，真值=-0.01×2^(-126)=-2^(-128)。"},
        {"id": 15, "stem": "某计算机的CPU有30根地址线,按字节编址,CPU和主存芯片连接时,要求主存芯片占满所 有可能存储地址空间,并且RAM区和ROM区所分配的空间大小比为3: 1 。若RAM在连续低 地址区,ROM在连续高地址区,则ROM的地址范围是()。", "options": [{"l": "A", "t": "0000 0000H ~ 0FFF FFFFH"}, {"l": "B", "t": "1000 0000H~2FFF FFFFH"}, {"l": "C", "t": "3000 0000H~ 3FFF FFFFH"}, {"l": "D", "t": "4000 0000H~4FFF FFFFH"}], "answer": "C"},
        {"id": 16, "stem": "已知 x 、 y 为int类型,当 x=100 , y=200 时,执行 x-y 指令得到的溢出标志OF和借位标志 CF分别为0、1,那么当 x=10 , y=-20 时,执行该指令得到的OF和CF分别是()。", "options": [{"l": "A", "t": "OF=0, CF=0"}, {"l": "B", "t": "OF=0, CF=1"}, {"l": "C", "t": "OF=1, CF=0"}, {"l": "D", "t": "OF=1, CF=1"}], "answer": "B", "explanation": "【解析】x=10,y=-20，x-y=30正数无符号够减CF=1；正负相加无溢出OF=0。"},
        {"id": 17, "stem": "某运算类型指令中有一个地址码为通用寄存器编号,对应通用寄存器中存放的是操作数或操作 数地址,CPU区分两者的依据是()。", "options": [{"l": "A", "t": "操作数的寻址方式"}, {"l": "B", "t": "操作数的编码方式"}, {"l": "C", "t": "通用寄存器的编号"}, {"l": "D", "t": "通用寄存器的内容"}], "answer": "A", "explanation": "【解析】寻址方式区分寄存器内容是操作数/地址。"},
        {"id": 18, "stem": "数据通路由组合逻辑元件(操作元件)和时序逻辑元件(状态元件)组成。下列给出的元件中, 属于操作元件的是()。", "options": [{"l": "A", "t": "仅I,II"}, {"l": "B", "t": "仅I,IV"}, {"l": "C", "t": "仅II,III"}, {"l": "D", "t": "I, II, IV"}], "answer": "B", "explanation": "【解析】ALU、多路选择器是组合逻辑（操作元件）；PC、通用寄存器时序逻辑。"},
        {"id": 19, "stem": "在采用\"取指、译码/取数、执行、访存、写回\"5段流水线的RISC处理器中、执行如下指令序 列(第一列为指令序号),其中S0、S1、S2、S3和2表示寄存器编号。", "options": [{"l": "A", "t": "仅I3"}, {"l": "B", "t": "I2、I4"}, {"l": "C", "t": "I3、I4"}, {"l": "D", "t": "I2、I3、I4"}], "answer": "C", "explanation": "【解析】I2-I3是load-use冒险，I3阻塞；I3分支控制冒险，I4阻塞。"},
        {"id": 20, "stem": "某存储总线宽度为64位,总线时钟频率为1GHz,在总线上传输一个数据或地址需要一个时钟 周期,不支持突发传送方式。若通过该总线连接CPU和主存,主存每次准备一个64位数据需 要6ns,主存块大小为32B,则读取一个主存块时间是()。", "options": [{"l": "A", "t": "8ns"}, {"l": "B", "t": "11ns"}, {"l": "C", "t": "26ns"}, {"l": "D", "t": "32ns"}], "answer": "D"},
        {"id": 21, "stem": "下列关于硬件和异常/中断关系的叙述中,错误的是()。", "options": [{"l": "A", "t": "CPU在执行一条指令过程中检测异常事件"}, {"l": "B", "t": "CPU在执行完一条指令时检测中断请求信号"}, {"l": "C", "t": "开中断中CPU检测到中断请求后就进行中断响应"}, {"l": "D", "t": "外部设备通过中断控制器向CPU发中断结束信号"}], "answer": "D", "explanation": "【解析】外设中断发请求，CPU响应中断；中断结束由CPU内核处理，外设不发结束信号。"},
        {"id": 22, "stem": "下列关于I/O控制方式的叙述中,错误的是()。", "options": [{"l": "A", "t": "查询方式下,通过CPU执行查询程序进行IO操作"}, {"l": "B", "t": "中断方式下,通过CPU执行中断服务程序进行I/O操作"}, {"l": "C", "t": "DMA方式下,通过CPU执行DMA传送程序进行I/O操作"}, {"l": "D", "t": "对于SSD、网络适配器等高速设备,采用DMA方式输入/输出"}], "answer": "C", "explanation": "【解析】DMA数据传输由DMA硬件自动完成，不需要CPU执行DMA传送程序。"},
        {"id": 23, "stem": "与宏内核操作系统相比,下列特征中,微内核操作系统具有的是()。", "options": [{"l": "A", "t": "II, IV"}, {"l": "B", "t": "I,II, III"}, {"l": "C", "t": "I, III, IV"}, {"l": "D", "t": "II, III,IV"}], "answer": "D", "explanation": "【解析】微内核：可靠性高、安全高、易扩展；IPC开销大性能差。"},
        {"id": 24, "stem": "在操作系统内核中,中断向量表适合采用的数据结构是()。", "options": [{"l": "A", "t": "数组"}, {"l": "B", "t": "队列"}, {"l": "C", "t": "单向链表"}, {"l": "D", "t": "双向链表"}], "answer": "A", "explanation": "【解析】中断号为数组下标，数组O(1)寻址。"},
        {"id": 25, "stem": "某系统采用页式存储管理,用位图管理空闲页框。若页大小为4KB,物理内存大小为16GB,则 位图所占空间的大小是()。", "options": [{"l": "A", "t": "128B"}, {"l": "B", "t": "128KB"}, {"l": "C", "t": "512KB"}, {"l": "D", "t": "4MB"}], "answer": "C", "explanation": "【解析】16GB/4KB=2^22页，位图位数2^22，字节=2^22/8=512KB。"},
        {"id": 26, "stem": "下列操作完成时,导致CPU从内核态转为用户态的是()。", "options": [{"l": "A", "t": "阻塞进程"}, {"l": "B", "t": "执行CPU调度"}, {"l": "C", "t": "唤醒进程"}, {"l": "D", "t": "执行系统调用"}], "answer": "D", "explanation": "【解析】系统调用返回时CPU从内核态切回用户态。"},
        {"id": 27, "stem": "下列由当前线程引起的事件或执行的操作中,可能导致该线程由执行态变为就绪态的是()。", "options": [{"l": "A", "t": "键盘输入"}, {"l": "B", "t": "缺页异常"}, {"l": "C", "t": "主动出让CPU"}, {"l": "D", "t": "执行信号量的wait()操作"}], "answer": "C", "explanation": "【解析】主动放弃CPU→就绪；缺页、wait阻塞；键盘输入不直接改状态。"},
        {"id": 28, "stem": "对于采用虚拟内存管理方式的系统,下列关于进程虚拟地址空间的叙述中,错误的是()。", "options": [{"l": "A", "t": "每个进程都有自己独立的虚拟地址空间"}, {"l": "B", "t": "C语言中malloc()函数返回的是虚拟地址"}, {"l": "C", "t": "进程对数据段和代码段可以有不同的访问权限"}, {"l": "D", "t": "虚拟地址空间的大小由内存和硬盘的大小决定"}], "answer": "D", "explanation": "【解析】虚拟地址空间由地址总线/操作系统架构决定，与物理内存、硬盘容量无关。"},
        {"id": 29, "stem": "进程P1,P2和P3进入就绪队列的时刻、优先级(值越大优先权越高)以及CPU的执行时间如 下表所示。", "options": [{"l": "A", "t": "60ms"}, {"l": "B", "t": "61ms"}, {"l": "C", "t": "70ms"}, {"l": "D", "t": "71ms"}], "answer": "B", "explanation": "【解析】调度时序：0~20ms P1(20ms)；20~30ms P2(10ms)；30~43ms P3(13ms结束)；43~75ms P2(32ms结束)；75~115ms P1(40ms结束)。周转：P1=115、P2=55、P3=13；平均=(115+55+13)/3=61ms。"},
        {"id": 30, "stem": "进程R和S共享数据data,若data在R和S中所在页的页号分别为p1和p2,两个页所对应的 页框号分别为f1和f2,则下列叙述中,正确的是()。", "options": [{"l": "A", "t": "p1和p2一定相等,f1和f2一定相等"}, {"l": "B", "t": "pl和p2一定相等,f1和f2不一定相等"}, {"l": "C", "t": "p1和p2不一定相等,f1和f2一定相等"}, {"l": "D", "t": "p1和p2不一定相等,f1和f2不一定相等"}], "answer": "C", "explanation": "【解析】不同进程虚拟页号可不同，共享数据映射同一物理页框。"},
        {"id": 31, "stem": "若文件F仅被进程P打开并访问,则当进程P关闭F时,下列操作中,文件系统需要完成的 是()。", "options": [{"l": "A", "t": "删除目录中文件F的目录项"}, {"l": "B", "t": "释放F的索引节点所占的内存空间"}, {"l": "C", "t": "释放F的索引节点所占的外存空间"}, {"l": "D", "t": "将文件磁盘索引节点中链接计数器减1"}], "answer": "B", "explanation": "【解析】close释放内存中的inode，磁盘inode链接计数只有删除文件才-1。"},
        {"id": 32, "stem": "下列因素中,设备分配需要考虑的是()。", "options": [{"l": "A", "t": "I、II"}, {"l": "B", "t": "II、III"}, {"l": "C", "t": "III、IV"}, {"l": "D", "t": "I、II、III、IV"}], "answer": "D", "explanation": "【解析】设备分配需要：设备类型、访问权限、占用状态、逻辑-物理映射。"},
        {"id": 33, "stem": "在下图所示的分组交换网络中,主机HI和H2通过路由器互连,2段链路的带宽均为100Mbps, 时延带宽积(即单向传播时延x带宽)均为1000b。若H1向H2发送1个大小为IMB的文件, 分组长度为1000B,则从H1开始发送时刻起到H2收到文件全部数据时刻止,所需的时间至少 是(注: M=10^6 )()。", "options": [{"l": "A", "t": "80.02ms"}, {"l": "B", "t": "80.08ms"}, {"l": "C", "t": "80.09ms"}, {"l": "D", "t": "80.10ms"}], "answer": "D", "explanation": "【解析】分组数=1MB/1000B=1000；单分组发送时延=1000×8bit/100Mbps=0.08ms；1001×0.08=80.08ms；两段传播时延0.01×2=0.02；合计80.10ms。"},
        {"id": 34, "stem": "某无噪声理想信道带宽为4MHz,采用QAM调制,若该信道的最大数据传输率是48Mbps,则 该信道采用的QAM调制方案是()。", "options": [{"l": "A", "t": "QAM-16"}, {"l": "B", "t": "QAM-32"}, {"l": "C", "t": "QAM-64"}, {"l": "D", "t": "QAM-128"}], "answer": "C"},
        {"id": 35, "stem": "假设通过同一信道,数据链路层分别采用停止-等待协议、GBN协议和SR协议(发送窗口和 接收窗口相等)传输数据,三个协议的数据帧长相同,忽略确认帧长度,帧序号位数为3比特。 若对应三个协议的发送方最大信道利用率分别是U1、U2和U3,则U1、U2和U3满足的关系 是()。", "options": [{"l": "A", "t": "U1 ≤ U2 ≤ U3"}, {"l": "B", "t": "U1 ≤ U3 ≤ U2"}, {"l": "C", "t": "U2 ≤ U3 ≤ U1"}, {"l": "D", "t": "U3 ≤ U2 ≤ U1"}], "answer": "B", "explanation": "【解析】3bit序号：停止等待U1最小；GBN最大窗口7，SR最大窗口4→U2>U3>U1。"},
        {"id": 36, "stem": "已知10BaseT以太网的争用时间片为51.2us。若网卡在发送某帧时发生了连续4次冲突,则基 于二进制指数退避算法确定的再次尝试重发该帧前等待的最长时间是()。", "options": [{"l": "A", "t": "51.2us"}, {"l": "B", "t": "204.8us"}, {"l": "C", "t": "768us"}, {"l": "D", "t": "819.2us"}], "answer": "C", "explanation": "【解析】4次冲突k=4，等待区间0~2^4-1=15，最长15×51.2=768us。"},
        {"id": 37, "stem": "若甲向乙发送数据时采用CRC校验,生成多项式为 G(x)=x^4+x+1 (即 G=10011 ),则乙接 收到下列比特串时,可以断定其在传输过程中未发生错误的是()。", "options": [{"l": "A", "t": "101110000"}, {"l": "B", "t": "101110100"}, {"l": "C", "t": "101111000"}, {"l": "D", "t": "101111100"}], "answer": "D", "explanation": "【解析】10011除101111100余数为0，无错。"},
        {"id": 38, "stem": "某网络拓扑如下图所示,其中路由器R2实现NAT功能。若主机H向Internet发送一个IP分组, 则经过R2转发后,该IP分组的源IP地址是()。", "options": [{"l": "A", "t": "195.123.0.33"}, {"l": "B", "t": "195.123.0.35"}, {"l": "C", "t": "192.168.0.1"}, {"l": "D", "t": "192.168.0.3"}], "answer": "A", "explanation": "【解析】/30子网：网络195.123.0.32，可用33、34；R1占用34，NAT公网地址33。"},
        {"id": 39, "stem": "主机168.16.84.24/20所在子网的最小可分配IP地址和最大可分配IP地址分别是()。", "options": [{"l": "A", "t": "168.16.80.1, 168.16.84.254"}, {"l": "B", "t": "168.16.80.1, 168.16.95.254"}, {"l": "C", "t": "168.16.84.1, 168.16.84.254"}, {"l": "D", "t": "168.16.84.1, 168.16.95.254"}], "answer": "B", "explanation": "【解析】/20掩码255.255.2"},
        {"id": 40, "stem": "下列关于IPv4和IPv6的叙述中,正确的是()。", "options": [{"l": "A", "t": "I、II"}, {"l": "B", "t": "I、IV"}, {"l": "C", "t": "II、III"}, {"l": "D", "t": "III、IV"}], "answer": "D", "explanation": "01.D。【解析】A选项的操作涉及在有序表中搜索给定值元素。在顺序存储结构中,可以通过遍历数 组来进行搜索,遍历的时间复杂度为 O(n) ,也可以采用折半查找,遍历的时间复杂度为 O(log n)。 B选项的操作涉及将给定值元素插入到有序表中的适当位置。在顺序存储结构中,插入一个元 素可能需要移动其他元素,以便为新元素腾出空间。这个过程的时间复杂度取决于元素的插入 位置,最坏情况下可能需要移动整个数组,时间复杂度为 O(n)。C选项涉及从有序表中删除指定 位置的元素。在顺序存储结构中,删除一个元素后,后面的元素需要向前移动以填补空缺。 这个过程的时间复杂度也取决于删除位置,最坏情况下可能需要移动整个数组,时间复杂度为 O(n)。 D选项的操作涉及直接访问有序表中指定位置的元素值,在顺序存储结构中,可以通过索引来 直接访问数组中的元素,因此这个操作的时间复杂度为 O(1)。所以本题的正确选项为D。\n02. C。【解析】本题选项为C,主要考察双链表的插入操作,解决这类问题可在纸上画出具体的双 链表进行模拟。因为s->next已经赋值为p的后一个结点,同时p->next指针已经赋值为 s。所 以只需要处理s->prev和s->next->prev的赋值,s->prev需要指向p,s->next->prev需要指 向s,因为 p->next 和s指向同一个结点,所以可以用 p->next 代表 s。故本题的正确选项为 C。\n03.A。【解析】存储稀疏矩阵M,我们只需要知道M的行数和列数,便可以算出该矩阵共有多少个元素,三元组存储每个非零元素的位置,当我们需要某个位置的元素,可以先根据M的行数 和列数判断是否越界,如果没有越界,在三元组进行查找,如果三元组没有保存对应位置的值, 代表矩阵中该位置的值为 0。所以正确选项为A。\n04.B。【解析】计算字符集S构造的哈夫曼编码的加权平均长度,我们需要使用字符的频次来确定 每个字符的编码长度,并计算加权平均值。给定字符集S中各字符出现的频次为3,4,5,6,8,10, 我们可以按照哈夫曼编码算法构造哈夫曼树。加权平均长度=((3+4+5+6)×3+(8+10)×2)/(3+4+5+6+8+10)=2.5 。\n05.A。【解析】后序序列fdbeca,a为树根；a左子树4个结点(f,d,b,e)，右子树c；e是左子树根，e左f,d，右b；d左f。先序:a e d f b c。\n06.B。【解析】Prim、Kruskal是最小生成树算法；无权图边权全1，BFS天然求单源最短路径。\n07.B。【解析】I插入结点满则分裂，树高+1正确；II删除非叶子关键字要下移到叶子删除，叶子必变；III可在非叶子命中；IV插入关键字可能上浮到上层，错误。\n08.B。【解析】2^9=512<600，2^10=1024>600，折半查找最多比较10次。\n09.C。【解析】H(k)=(k+4)%5，2022:H=(2022+4)%5=1；12:(12+4)%5=1冲突，k=1→(1+1)%5=2；25:(25+4)%5=4；删除25做删除标记；失败ASL=(1+3+2+1+2)/5=1.8。\n10. C。【解析】不稳定排序：希尔、快排、堆排；归并、基数稳定。\n11.D。【解析】升序划分：左全部<枢轴，右全部>枢轴，81左侧全小、右侧全大。\n12. C。【解析】指令速度=主频/CPI=1.5G/1.2=1.25GIPS；CPU周期数=5e5×1.2=6e5；时间=6e5/1.5e9=0.4ms。\n13.A。【解析】short16位，-8190原码0001 1111 1111 1110，补码1110 0000 0000 0010=E002H。\n14.A。【解析】80200000H=1 00000000 01000000000000000000000；阶码全0非规格，尾数0.01，真值=-0.01×2^(-126)=-2^(-128)。\n15. C。【解析】30根地址线，总空间2^30；RAM:ROM=3:1，ROM占最高1/4；30位地址高两位11，11000...0=30000000H~3FFFFFFFH。\n16.B。【解析】x=10,y=-20，x-y=30正数无符号够减CF=1；正负相加无溢出OF=0。\n17.A。【解析】寻址方式区分寄存器内容是操作数/地址。\n18.B。【解析】ALU、多路选择器是组合逻辑（操作元件）；PC、通用寄存器时序逻辑。\n19.C。【解析】I2-I3是load-use冒险，I3阻塞；I3分支控制冒险，I4阻塞。\n20. D。【解析】总线64bit=8B，32B需要4次传送；单次传输耗时：地址1ns+等待6ns+数据1ns=8ns；4×8=32ns。\n21.D。【解析】外设中断发请求，CPU响应中断；中断结束由CPU内核处理，外设不发结束信号。\n22.C。【解析】DMA数据传输由DMA硬件自动完成，不需要CPU执行DMA传送程序。\n23.D。【解析】微内核：可靠性高、安全高、易扩展；IPC开销大性能差。\n24.A。【解析】中断号为数组下标，数组O(1)寻址。\n25.C。【解析】16GB/4KB=2^22页，位图位数2^22，字节=2^22/8=512KB。\n26.D。【解析】系统调用返回时CPU从内核态切回用户态。\n27.C。【解析】主动放弃CPU→就绪；缺页、wait阻塞；键盘输入不直接改状态。\n28.D。【解析】虚拟地址空间由地址总线/操作系统架构决定，与物理内存、硬盘容量无关。\n29.B。【解析】调度时序：0~20ms P1(20ms)；20~30ms P2(10ms)；30~43ms P3(13ms结束)；43~75ms P2(32ms结束)；75~115ms P1(40ms结束)。周转：P1=115、P2=55、P3=13；平均=(115+55+13)/3=61ms。\n30.C。【解析】不同进程虚拟页号可不同，共享数据映射同一物理页框。\n31.B。【解析】close释放内存中的inode，磁盘inode链接计数只有删除文件才-1。\n32.D。【解析】设备分配需要：设备类型、访问权限、占用状态、逻辑-物理映射。\n33.D。【解析】分组数=1MB/1000B=1000；单分组发送时延=1000×8bit/100Mbps=0.08ms；1001×0.08=80.08ms；两段传播时延0.01×2=0.02；合计80.10ms。\n34. C。【解析】奈奎斯特速率=2×4M=8M波特；比特数=48M/8M=6bit；2^6=64→QAM64。\n35.B。【解析】3bit序号：停止等待U1最小；GBN最大窗口7，SR最大窗口4→U2>U3>U1。\n36.C。【解析】4次冲突k=4，等待区间0~2^4-1=15，最长15×51.2=768us。\n37.D。【解析】10011除101111100余数为0，无错。\n38.A。【解析】/30子网：网络195.123.0.32，可用33、34；R1占用34，NAT公网地址33。\n39.B。【解析】/20掩码255.255.240.0；网络168.16.80.0，广播168.16.95.255；可用最小80.1，最大95.254。\n40. D。【解析】I：2^96倍错；II：IPv4首部可变、IPv6固定；III双栈+隧道正确；IV Hop Limit等价TTL正确。\n\n二、综合题解析略，原文已有标准答案。"},
    ],
    "cq":[
        {"id":41,"stem":"设计算法int printVertices(MGraph G)输出有向图G中所有K顶点(出度>入度)并返回个数。\n1)算法设计思想 2)C/C++代码","answer":"遍历顶点表统计出度和入度，出度>入度则输出，计数器+1。","chapter":"数据结构"},
        {"id":42,"stem":"含n个记录文件外部排序，工作区存m个记录。\n1)19个记录m=4时生成几个归并段？2)第一个归并段长度最值？","answer":"1)2个归并段。2)最大值=n，最小值=1。","chapter":"数据结构"},
        {"id":43,"stem":"计算机M字长32位按字节编址，虚拟32位页4KB，数据Cache 4路组相联8KB块32B。a[24][64]数组。\n1)数组跨几页？缺页几次？2)时间局部性？3)虚地址哪几位作索引？4)Cache命中率？","answer":"2页，缺页2次。行优先命中率约87.5%。","chapter":"计组"},
        {"id":44,"stem":"题43程序段机器级代码分析。\n1)第20条指令虚地址？2)jmp/jge跳转计算 3)mov指令ecx/edx含义 4)首次执行第19条是否缺页？","answer":"可能缺页(指令跨页)。ecx存放i偏移。","chapter":"计组"},
        {"id":45,"stem":"swap指令和bool变量lock实现临界区互斥。\n1)伪代码错误语句及改正 2)函数调用newSwap能否替代swap实现互斥？","answer":"改为进入区swap(key,lock)，退出区key=TRUE。函数调用非原子操作。","chapter":"操作系统"},
        {"id":46,"stem":"进程P通过系统调用从键盘接收字符。\n1)操作顺序 2)CPU切换时机 3)哪些操作属键盘驱动？4)P状态？","answer":"P阻塞后切换。键盘中断处理中P处于阻塞态。","chapter":"操作系统"},
        {"id":47,"stem":"H登录FTP上传18000B文件，MSS=1000B，阈值4MSS。\n1)控制连接/数据连接持久性？2)第一个字节序号？3)拥塞窗口变化？","answer":"控制连接持久，数据连接非持久。序号100。","chapter":"计网"},
    ]},
    2025: {"year":2025,"title":"2025年计算机学科专业基础","answers":"B D D B D C C C A D A D D D C B C B A A B A D C C B D C C D C B B C C C B A B B".split(" "),
    "q": [
        {"id": 1, "stem": "下列程序段的时间复杂度是", "options": [{"l": "A", "t": "O(logn)"}, {"l": "B", "t": "O(n)"}, {"l": "C", "t": "O(nlogn)"}, {"l": "D", "t": "O(n²)"}], "answer": "B"},
        {"id": 2, "stem": "已知算法A用于检查字符串中各类括号是否匹配,A执行过程中使用初始为空的栈保存遇到的括号。若栈的容量是3,则下列选项中,A不能处理的是", "options": [{"l": "A", "t": "(a+[b+(c+d)) / e]+f)+9-h"}, {"l": "B", "t": "[ (a*(b+c)/(d-e)+/g-h ]"}, {"l": "C", "t": "(a*[b-(c-d)*e/(f+g))-h]"}, {"l": "D", "t": "[a-(b+[c*(d+e)-f]+g+h)"}], "answer": "D"},
        {"id": 3, "stem": "若二叉树的节点值均为正数,采用顺序存储方式保存在数组R中,用-1表示节点不存在,则下列数组中,不能表示一棵二叉树的是", "options": [{"l": "A", "t": "{20, 15,40, -1, -1,35}"}, {"l": "B", "t": "{15, 40, 10, 18, 35,-1, -1, 12}"}, {"l": "C", "t": "{15, 40, 10, -1,-1,-1, 12}"}, {"l": "D", "t": "{17, 20, 35, -1, 18, 45, -1, -1, 19, 2}"}], "answer": "D"},
        {"id": 4, "stem": "下列关于二叉树及森林的叙述中,正确的是", "options": [{"l": "A", "t": "完全二叉树中不存在度为1的节点"}, {"l": "B", "t": "任意一个森林都可以转换为一棵二叉树"}, {"l": "C", "t": "二叉树的分支节点个数比叶节点个数少"}, {"l": "D", "t": "链式树的根中保存的是最先计算的运算符"}], "answer": "B"},
        {"id": 5, "stem": "设字符集S包含6个字符,各字符的出现的频次分别为2,3,4,6,10,11。为S中的各字符构造哈夫曼编码,编码长度不小于3的字符个数是", "options": [{"l": "A", "t": "2"}, {"l": "B", "t": "3"}, {"l": "C", "t": "4"}, {"l": "D", "t": "5"}], "answer": "D"},
        {"id": 6, "stem": "下列关于图的叙述中,正确的是", "options": [{"l": "A", "t": "有向图必存在入度为0的顶点"}, {"l": "B", "t": "有向无环图的拓扑有序序列存在且唯一"}, {"l": "C", "t": "各顶点的度均大于等于2的无向图必有回路"}, {"l": "D", "t": "可用BFS算法求出带权图中每一对顶点间的最短路径"}], "answer": "C"},
        {"id": 7, "stem": "已知查找表中有400个元素,查找元素概率相同。采用分块查找法且均匀分块。若采用顺序查找法确定元素所在块,且块内也用顺序查找法,为效率最高,每块包含元素应为", "options": [{"l": "A", "t": "8"}, {"l": "B", "t": "10"}, {"l": "C", "t": "20"}, {"l": "D", "t": "25"}], "answer": "C"},
        {"id": 8, "stem": "给7个不同的关键字,能够构成的不同4阶B树的个数是", "options": [{"l": "A", "t": "7"}, {"l": "B", "t": "8"}, {"l": "C", "t": "9"}, {"l": "D", "t": "10"}], "answer": "C"},
        {"id": 9, "stem": "下列关于散列法处理冲突的叙述中,正确的是", "options": [{"l": "A", "t": "只要散列表不满,线性探查一定能找到空闲位置"}, {"l": "B", "t": "只要散列表不满,二次探查一定能找到一个空闲位置"}, {"l": "C", "t": "线性探查处理的冲突,一定是发生在同义词之间"}, {"l": "D", "t": "二次探查处理的冲突,一定是发生在非同义词之间"}], "answer": "A"},
        {"id": 10, "stem": "下列排序算法中,最坏情况下元素移动最少的是", "options": [{"l": "A", "t": "起泡排序"}, {"l": "B", "t": "直接插入排序"}, {"l": "C", "t": "快速排序"}, {"l": "D", "t": "简单选择排序"}], "answer": "D"},
        {"id": 11, "stem": "对含9个关键字的初始序列进行排序,序列变化:", "options": [{"l": "A", "t": "希尔排序"}, {"l": "B", "t": "基数排序"}, {"l": "C", "t": "归并排序"}, {"l": "D", "t": "折半插入排序"}], "answer": "A"},
        {"id": 12, "stem": "在32位计算机上执行下列C代码", "options": [{"l": "A", "t": "2¹³⁻¹"}, {"l": "B", "t": "2¹⁵⁺¹"}, {"l": "C", "t": "2³²-2¹⁵-1"}, {"l": "D", "t": "2³²-2¹⁵+1"}], "answer": "D"},
        {"id": 13, "stem": "已知float用IEEE754单精度,机器数47300000H,则x的值为", "options": [{"l": "A", "t": "0.375 × 2¹⁴"}, {"l": "B", "t": "1.375 × 2¹⁴"}, {"l": "C", "t": "0.375 × 2¹⁵"}, {"l": "D", "t": "1.375 × 2¹⁵"}], "answer": "D"},
        {"id": 14, "stem": "8位字长, [x]补=A3H,[y]补=75H,x-y的真值和OF标志", "options": [{"l": "A", "t": "24,0"}, {"l": "B", "t": "24,1"}, {"l": "C", "t": "46,0"}, {"l": "D", "t": "46,1"}], "answer": "D"},
        {"id": 15, "stem": "32位小端机,边界对齐", "options": [{"l": "A", "t": "0000 A0C3H"}, {"l": "B", "t": "0000 A0C4H"}, {"l": "C", "t": "0000 A0C5H"}, {"l": "D", "t": "0000 A0C6H"}], "answer": "C"},
        {"id": 16, "stem": "下列由ISA指令集体系结构规定的是", "options": [{"l": "A", "t": "是否采用阵列乘法器"}, {"l": "B", "t": "是否采用定长指令字格式"}, {"l": "C", "t": "是否采用微程序控制器"}, {"l": "D", "t": "是否采用单总线数据通路"}], "answer": "B"},
        {"id": 17, "stem": "关于RISC错误的是", "options": [{"l": "A", "t": "硬连线控制器"}, {"l": "B", "t": "Load/Store架构"}, {"l": "C", "t": "难以流水线实现"}, {"l": "D", "t": "寄存器传参"}], "answer": "C"},
        {"id": 18, "stem": "关于CPI错误的是", "options": [{"l": "A", "t": "不同指令CPI可不同"}, {"l": "B", "t": "程序CPI和Cache缺失无关"}, {"l": "C", "t": "单周期CPU时钟由最慢指令决定"}, {"l": "D", "t": "流水线时钟由最慢段决定"}], "answer": "B"},
        {"id": 19, "stem": "CPU部件错误描述", "options": [{"l": "A", "t": "通用寄存器含PC"}, {"l": "B", "t": "控制器含译码电路"}, {"l": "C", "t": "单周期控制器更简单"}, {"l": "D", "t": "流水线存在数据/控制冒险"}], "answer": "A"},
        {"id": 20, "stem": "同步并行总线,每时钟4次数据,1333MHz,64位,总线带宽", "options": [{"l": "A", "t": "10.66GB/s"}, {"l": "B", "t": "42.66GB/s"}, {"l": "C", "t": "85.31GB/s"}, {"l": "D", "t": "341.25 GB/s"}], "answer": "A"},
        {"id": 21, "stem": "适合DMA设备", "options": [{"l": "A", "t": "I、II"}, {"l": "B", "t": "II、III"}, {"l": "C", "t": "II、IV"}, {"l": "D", "t": "III、IV"}], "answer": "B"},
        {"id": 22, "stem": "触发外部中断", "options": [{"l": "A", "t": "DMA传送结束"}, {"l": "B", "t": "总线事务结束"}, {"l": "C", "t": "页故障处理结束"}, {"l": "D", "t": "断点指令执行"}], "answer": "A"},
        {"id": 23, "stem": "进程上下文切换不用更新", "options": [{"l": "A", "t": "通用寄存器"}, {"l": "B", "t": "页表基址寄存器"}, {"l": "C", "t": "PC"}, {"l": "D", "t": "内核中断向量基址寄存器"}], "answer": "D"},
        {"id": 24, "stem": "虚拟机错误说法", "options": [{"l": "A", "t": "OS可跑在虚拟机"}, {"l": "B", "t": "单机多虚拟机"}, {"l": "C", "t": "VMM和OS特权级相同"}, {"l": "D", "t": "一台主机模拟多种ISA"}], "answer": "C"},
        {"id": 25, "stem": "高优先级放队头单链表就绪队列,插入、选中进程复杂度", "options": [{"l": "A", "t": "O(1),O(1)"}, {"l": "B", "t": "O(1),O(n)"}, {"l": "C", "t": "O(n), O(1)"}, {"l": "D", "t": "O(n), O(n)"}], "answer": "C"},
        {"id": 26, "stem": "分配3页框LRU,访问序列{0,1,2,0,5,1,4,3,0,2,3,2,0},初始012在内存,缺页数", "options": [{"l": "A", "t": "5"}, {"l": "B", "t": "6"}, {"l": "C", "t": "7"}, {"l": "D", "t": "8"}], "answer": "B"},
        {"id": 27, "stem": "确定进程最小页框数依据", "options": [{"l": "A", "t": "代码段长"}, {"l": "B", "t": "虚拟地址空间"}, {"l": "C", "t": "物理内存大小"}, {"l": "D", "t": "寻址方式"}], "answer": "D"},
        {"id": 28, "stem": "VFS正确", "options": [{"l": "A", "t": "驻留虚拟内存的文件系统"}, {"l": "B", "t": "提升文件访问速度"}, {"l": "C", "t": "统一各类文件系统调用接口"}, {"l": "D", "t": "仅支持本地文件"}], "answer": "C"},
        {"id": 29, "stem": "索引节点,新建文件F目录不会做", "options": [{"l": "A", "t": "初始化inode"}, {"l": "B", "t": "目录写入inode号"}, {"l": "C", "t": "目录写入权限"}, {"l": "D", "t": "新增目录项"}], "answer": "C"},
        {"id": 30, "stem": "内存映射文件", "options": [{"l": "A", "t": "I、III"}, {"l": "B", "t": "I、IV"}, {"l": "C", "t": "II、III"}, {"l": "D", "t": "I、II、III"}], "answer": "D"},
        {"id": 31, "stem": "系统获知磁盘空闲空间", "options": [{"l": "A", "t": "目录"}, {"l": "B", "t": "系统打开文件表"}, {"l": "C", "t": "FAT"}, {"l": "D", "t": "FCB"}], "answer": "C"},
        {"id": 32, "stem": "文件系统可对机械硬盘、SSD共同实现", "options": [{"l": "A", "t": "划分扇区"}, {"l": "B", "t": "确定盘块大小"}, {"l": "C", "t": "降低寻道时间"}, {"l": "D", "t": "磨损均衡"}], "answer": "B"},
        {"id": 33, "stem": "H1-R1-R2-H2,链路依次10Mbps、100Mbps、1000Mbps,2MB文件:电路交换Tcs、分组(400B)Tps、报文Tms", "options": [{"l": "A", "t": "Tcs>Tms>Tps"}, {"l": "B", "t": "Tms>Tps>Tcs"}, {"l": "C", "t": "Tms>Tcs>Tps"}, {"l": "D", "t": "Tps>Tms>Tcs"}], "answer": "B"},
        {"id": 34, "stem": "码字{1001 1010,0101 1100,1111 0000,0000 1111}检错纠错", "options": [{"l": "A", "t": "检≤2错,纠1错"}, {"l": "B", "t": "检≤2错,纠2错"}, {"l": "C", "t": "检≤3错,纠1错"}, {"l": "D", "t": "检≤3错,纠2错"}], "answer": "C"},
        {"id": 35, "stem": "10BaseT甲乙同一冲突域,连续11次冲突,下次最长等待", "options": [{"l": "A", "t": "0.512ms"}, {"l": "B", "t": "0.5632ms"}, {"l": "C", "t": "52.3776ms"}, {"l": "D", "t": "104.8064ms"}], "answer": "C"},
        {"id": 36, "stem": "DHCP客户端REQUEST报文源、目的IP", "options": [{"l": "A", "t": "源0.0.0.0,目的192.168.5.1"}, {"l": "B", "t": "源192.168.5.9,目的192.168.5.1"}, {"l": "C", "t": "源0.0.0.0,目的255.255.255.255"}, {"l": "D", "t": "源192.168.5.9,目的255.255.255.255"}], "answer": "C"},
        {"id": 37, "stem": "NAT转发UDP,被修改UDP字段:源端口、目的端口、总长、校验", "options": [{"l": "A", "t": "I、III"}, {"l": "B", "t": "I、IV"}, {"l": "C", "t": "II、III"}, {"l": "D", "t": "II、IV"}], "answer": "B"},
        {"id": 38, "stem": "t0:cwnd=2000,ssthresh=8000,MSS=1000。收到ack:seq=2001,确认1000字节;seq=3001,确认1000字节。还可发送段数", "options": [{"l": "A", "t": "2"}, {"l": "B", "t": "3"}, {"l": "C", "t": "4"}, {"l": "D", "t": "5"}], "answer": "A"},
        {"id": 39, "stem": "UDP/TCP访问时间查询服务,RTT=8ms,最少耗时", "options": [{"l": "A", "t": "8ms,8ms"}, {"l": "B", "t": "8ms,16ms"}, {"l": "C", "t": "16ms,8ms"}, {"l": "D", "t": "16ms,16ms"}], "answer": "B"},
        {"id": 40, "stem": "POP3正确", "options": [{"l": "A", "t": "I、III"}, {"l": "B", "t": "I、IV"}, {"l": "C", "t": "I、II、III"}, {"l": "D", "t": "I、II、III"}], "answer": "B"},
    ],
    "cq":[
        {"id":41,"stem":"设两长度n数组A和res，对每个A[i]计算A[i]与A[j](i≤j)乘积最大值存入res[i]。\n1)算法思想 2)C代码 3)时空复杂度","answer":"动态规划O(n)。","chapter":"数据结构"},
        {"id":42,"stem":"AOE网工程12个活动。\n1)最短工期和关键活动 2)并行活动 3)余量最大活动 4)b调整后压缩哪个活动？","answer":"关键路径长度=最短工期。压缩关键活动。","chapter":"数据结构"},
        {"id":43,"stem":"M:32位字节编址页4KB，Cache32KB 8路组相联块64B。int d[2048],for(i=0;i<2048;i++)d[i]=d[i]/x；d起VA=01800020H。\n1)索引位 2)d[100]Cache组号 3)缺失率 4)缺页次数","answer":"块内6位，组号9位。缺页次数取决于页表初态。","chapter":"计组"},
        {"id":44,"stem":"i在R4,a首址R3,x在R2。mov/scov/idiv指令序列分析。\n1)除法器初值/ALU类型 2)异常条件及CPU操作","answer":"除法溢出和除零异常。保存PC到EPC跳转异常处理。","chapter":"计组"},
        {"id":45,"stem":"甲挖坑乙放苗填土丙浇水，铁锹1把水桶1个，坑<3甲才能挖。信号量同步互斥。","answer":"mutex_shovel=1,mutex_bucket=1,empty=3,full=0。","chapter":"操作系统"},
        {"id":46,"stem":"进程虚存分区：内核区/用户栈/堆/读写数据区。char*ptr; main中malloc/scanf/printf分析。\n1)PCB位置?scanf阻塞状态 2)哪些函数依赖驱动 3)各变量所在分区","answer":"PCB内核区。scanf依赖键盘驱动。ptr和length在栈，字符串在堆。","chapter":"操作系统"},
        {"id":47,"stem":"卫星高36000km光速300000km/s，链路200Kbps，H→服务器4000B。\n1)传播时延/吞吐量/耗时 2)GBN帧1500B利用率≥80%窗口大小 3)10.10.10.0/24划3子网","answer":"传播时延120ms。子网10.10.10.0/25,10.10.10.128/26,10.10.10.192/26。","chapter":"计网"},
    ]},
}

@app.get("/api/exams")
def list_exams():
    papers = []
    for y, d in EXAM_DATA.items():
        papers.append({"year": y, "title": d["title"], "sc": 40, "cq": 7, "qty": 47})
    return {"papers": papers}

@app.get("/api/exams/{year}")
def get_exam(year: int):
    if year not in EXAM_DATA:
        raise HTTPException(status_code=404, detail="真题未找到")
    return EXAM_DATA[year]


# ========== 考试提交与历史记录 API（SQLite） ==========

@app.post("/api/exams/{year}/submit")
def submit_exam(year: int, req: ExamSubmitRequest):
    """提交考试答卷，保存详细结果并自动同步错题"""
    if year not in EXAM_DATA:
        raise HTTPException(status_code=404, detail="真题未找到")

    exam = EXAM_DATA[year]
    # 合并选择题和综合题
    all_q = []
    for q in exam.get("q", []):
        all_q.append({**q, "type": "choice"})
    for q in exam.get("cq", []):
        all_q.append({**q, "type": "comp"})

    total = len(all_q)
    correct = 0
    results = []

    for idx, q in enumerate(all_q):
        user_ans = str(req.answers.get(str(idx), "")).strip()
        correct_ans = str(q.get("answer", "")).strip()
        is_correct = user_ans == correct_ans
        if is_correct:
            correct += 1

        results.append({
            "id": q.get("id", idx + 1),
            "type": q.get("type", "choice"),
            "stem": q.get("stem", ""),
            "options": q.get("options", []),
            "user_answer": user_ans,
            "correct_answer": correct_ans,
            "is_correct": is_correct,
            "explanation": q.get("explanation", ""),
            "chapter": q.get("chapter", ""),
        })

    score = round(correct / total * 100, 1) if total > 0 else 0

    # 保存到 SQLite 并自动同步错题
    record = database.save_exam_result(
        year=year,
        title=exam.get("title", f"{year}年真题"),
        score=score,
        total_q=total,
        correct_q=correct,
        answers=req.answers,
        results=results,
    )

    # 同时保存成绩记录到原有 JSON（保持仪表盘兼容）
    storage.add_score(score, chapter=f"{year}年真题")

    return {
        **record,
        "results": results,
        "total": total,
        "correct": correct,
    }


@app.get("/api/exam-history")
def list_exam_history():
    """获取考试历史列表"""
    history = database.get_exam_history()
    return {"history": history}


@app.get("/api/exam-history/{history_id}")
def get_exam_history_detail(history_id: str):
    """获取某次考试的详细结果"""
    detail = database.get_exam_detail(history_id)
    if not detail:
        raise HTTPException(status_code=404, detail="记录未找到")
    return detail


@app.delete("/api/exam-history/{history_id}")
def delete_exam_history(history_id: str):
    """删除考试历史记录"""
    success = database.delete_exam_history(history_id)
    if not success:
        raise HTTPException(status_code=404, detail="记录未找到")
    return {"status": "deleted"}


# ========== 错题本 API（SQLite 版） ==========

@app.get("/api/v2/errors")
def list_errors_v2(
    chapter: Optional[str] = None,
    error_type: Optional[str] = None,
    source: Optional[str] = None,
):
    """获取错题列表（SQLite）"""
    errors = database.get_errors(
        chapter=chapter,
        error_type=error_type,
        source=source,
    )
    stats = database.get_error_stats()
    return {"errors": errors, "total": len(errors), "stats": stats}


@app.post("/api/v2/errors")
def create_error(req: ErrorCreateRequestV2):
    """手动添加错题（SQLite）"""
    entry = database.save_error({
        "question": req.question,
        "my_answer": req.my_answer,
        "correct_answer": req.correct_answer,
        "chapter": req.chapter,
        "thought": req.thought,
        "error_type": req.error_type,
        "analysis": req.analysis,
        "advice": req.advice,
        "source": "manual",
    })
    return entry


@app.delete("/api/v2/errors/{error_id}")
def delete_error_v2(error_id: str):
    """删除错题（SQLite）"""
    success = database.delete_error(error_id)
    if not success:
        raise HTTPException(status_code=404, detail="错题未找到")
    return {"status": "deleted"}

# ========== 知识图谱 API ==========

@app.get("/api/knowledge-graph")
def get_knowledge_graph(chapter: str = "数据结构"):
    """获取知识图谱数据"""
    kps = get_knowledge_points(chapter)
    deps = KNOWLEDGE_DEPENDENCIES.get(chapter, [])

    # 生成 Mermaid 代码
    code = "graph TD\n"
    for i, kp in enumerate(kps):
        code += f"  K{i}[\"{kp}\"]\n"

    for dep_from, dep_to in deps:
        fi = _find_index(dep_from, kps)
        ti = _find_index(dep_to, kps)
        if fi >= 0 and ti >= 0:
            code += f"  K{fi} --> K{ti}\n"

    return {
        "chapter": chapter,
        "knowledge_points": kps,
        "dependencies": [{"from": d[0], "to": d[1]} for d in deps],
        "mermaid_code": code,
    }


# ========== LLM 增强版错题分析 API ==========

@app.post("/api/v2/errors/analyze")
def analyze_error_v2(req: ErrorCreateRequest):
    """双引擎错题归因分析（LLM + 规则兜底）"""
    result = analyze_error(
        question=req.question,
        my_answer=req.my_answer,
        correct_answer=req.correct_answer,
        chapter=req.chapter,
        thought=req.thought,
    )

    # 保存到数据库
    entry = {
        "question": req.question,
        "my_answer": req.my_answer,
        "correct_answer": req.correct_answer,
        "chapter": req.chapter,
        "thought": req.thought,
        "error_type": result.get("error_type", "未分类"),
        "analysis": result.get("analysis", ""),
        "advice": result.get("advice", ""),
        "source": result.get("source", "rule"),
    }
    saved = database.save_error(entry)

    return {
        "id": saved.get("id"),
        "created_at": saved.get("created_at"),
        "result": result,
        "engine": result.get("source", "rule"),
    }


# ========== SM-2 间隔重复复习 API ==========

REVIEW_MANAGER = sm2.get_manager()


@app.get("/api/review/schedule")
def get_review_schedule(chapter: Optional[str] = None):
    """获取今日复习计划"""
    due_items = REVIEW_MANAGER.get_due_items(chapter=chapter)
    stats = REVIEW_MANAGER.get_stats()

    return {
        "due_today": due_items,
        "count": len(due_items),
        "stats": stats,
        "date": datetime.now().isoformat(),
    }


@app.post("/api/review/items")
def add_review_item(item: dict):
    """添加新的复习项"""
    from storage import generate_id
    result = REVIEW_MANAGER.add_item(
        item_id=item.get("id", generate_id()),
        chapter=item.get("chapter", ""),
        knowledge_point=item.get("knowledge_point", ""),
        question=item.get("question", ""),
        answer=item.get("answer", ""),
    )
    return result


@app.post("/api/review/items/{item_id}/review")
def do_review_item(item_id: str, quality: int = 3):
    """对复习项进行评分"""
    if quality < 0 or quality > 5:
        raise HTTPException(status_code=400, detail="quality 必须在 0-5 之间")

    result = REVIEW_MANAGER.review_item(item_id, quality)
    if not result:
        raise HTTPException(status_code=404, detail="复习项未找到")

    return result


@app.get("/api/review/items")
def list_review_items(chapter: Optional[str] = None):
    """获取所有复习项"""
    items = REVIEW_MANAGER.get_all_items(chapter=chapter)
    stats = REVIEW_MANAGER.get_stats()
    return {"items": items, "total": len(items), "stats": stats}


@app.get("/api/review/stats")
def get_review_stats():
    """获取复习统计"""
    return REVIEW_MANAGER.get_stats()


# ========== 学习周报 API ==========

@app.get("/api/report/weekly")
def generate_weekly_report():
    """生成 AI 学习周报"""
    # 获取成绩数据
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data] if scores_data else []

    # 获取错题数据
    errors = storage.get_errors()
    weak_chapters = set()
    for e in errors:
        ch = e.get("result", {}).get("chapter") or e.get("chapter", "")
        if ch:
            weak_chapters.add(ch)

    # 计算统计数据
    total_hours = round(len(scores_data) * 2.5 + len(errors) * 0.3, 1)
    completed_tasks = len(scores_data) + len(errors)

    # 正确率趋势（模拟或真实）
    if len(score_values) >= 4:
        accuracy_trend = score_values[-4:]
    else:
        base = score_values[-1] if score_values else 65
        accuracy_trend = [base + i * 3 for i in range(4)]

    weak_areas = list(weak_chapters)[:3] or ["需要更多练习"]

    # AI 评语
    week_num = date.today().isocalendar()[1]
    week_label = f"{date.today().year}年第{week_num}周"

    report = {
        "week": week_label,
        "total_hours": total_hours,
        "completed_tasks": completed_tasks,
        "accuracy_trend": accuracy_trend,
        "weak_areas": weak_areas,
        "improvement": "数据不足，继续加油！",
        "recommendation": "建议多做一些真题，分析错题原因，针对性复习薄弱知识点。",
        "ai_comment": "本周学习状态良好，继续保持！",
    }

    # LLM 生成更丰富的评语
    if HAS_LLM:
        llm_comment = llm_service.generate_weekly_report_with_llm(
            week_label=week_label,
            total_hours=total_hours,
            completed_tasks=completed_tasks,
            accuracy_trend=accuracy_trend,
            weak_areas=weak_areas,
        )
        if llm_comment:
            report["ai_comment"] = llm_comment.get("ai_comment", report["ai_comment"])
            report["recommendation"] = llm_comment.get("recommendation", report["recommendation"])
            report["improvement"] = llm_comment.get("improvement", report["improvement"])

    return report


# ========== 用户认证 API ==========

class AuthRegisterRequest(BaseModel):
    username: str
    password: str
    nickname: str = ""


class AuthLoginRequest(BaseModel):
    username: str
    password: str


@app.post("/api/auth/register")
def register(req: AuthRegisterRequest):
    """用户注册"""
    if not req.username or len(req.username) < 2:
        raise HTTPException(status_code=400, detail="用户名至少2个字符")
    if not req.password or len(req.password) < 4:
        raise HTTPException(status_code=400, detail="密码至少4个字符")

    user = database.register_user(req.username, req.password, req.nickname)
    if not user:
        raise HTTPException(status_code=409, detail="用户名已存在")

    token = database.create_token(user["id"])
    return {
        "user": user,
        "token": token,
        "message": "注册成功",
    }


@app.post("/api/auth/login")
def login(req: AuthLoginRequest):
    """用户登录"""
    user = database.verify_user(req.username, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    token = database.create_token(user["id"])
    return {
        "user": user,
        "token": token,
        "message": "登录成功",
    }


@app.get("/api/auth/me")
def get_current_user(token: str = ""):
    """获取当前用户信息"""
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    user = database.verify_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    return {"user": user}


# ========== 学习打卡 API ==========

class CheckInRequest(BaseModel):
    duration_min: int = 30
    note: str = ""
    token: str = ""


@app.post("/api/check-in")
def do_check_in(req: CheckInRequest):
    """学习打卡"""
    user = database.verify_token(req.token)
    user_id = user["id"] if user else "default"

    result = database.check_in(user_id, req.duration_min, req.note)
    streak = database.get_check_in_streak(user_id)
    return {**result, "streak": streak}


@app.get("/api/check-in/streak")
def get_streak(token: str = ""):
    """获取打卡连续天数"""
    user = database.verify_token(token)
    user_id = user["id"] if user else "default"
    return database.get_check_in_streak(user_id)


# ========== 学习行为分析 API ==========

@app.get("/api/analytics/study-patterns")
def analyze_study_patterns(token: str = ""):
    """分析用户学习行为模式"""
    user = database.verify_token(token)
    user_id = user["id"] if user else "default"

    # 获取各类数据
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data] if scores_data else []

    errors_data = storage.get_errors()
    exam_history = database.get_exam_history(user_id)

    # 分析错误类型分布
    error_type_counts = {}
    for e in errors_data:
        et = e.get("result", {}).get("error_type") or e.get("error_type", "未分类")
        error_type_counts[et] = error_type_counts.get(et, 0) + 1

    most_common_errors = sorted(error_type_counts.items(), key=lambda x: -x[1])[:3]
    common_mistake_types = [et for et, _ in most_common_errors]

    # 成绩趋势分析
    score_trend = "上升" if len(score_values) >= 2 and score_values[-1] > score_values[0] else \
                  "波动" if len(score_values) >= 2 else "待积累"

    # 得分区间预测
    avg_score = sum(score_values[-5:]) / max(len(score_values[-5:]), 1) if score_values else 70
    estimated_low = max(0, round(avg_score - 10))
    estimated_high = min(100, round(avg_score + 10))

    # 模拟学习效率时段（基于数据模式）
    total_sessions = len(scores_data) + len(exam_history)
    if total_sessions > 5:
        efficiency = "高效"
    elif total_sessions > 2:
        efficiency = "一般"
    else:
        efficiency = "数据不足"

    # 注意力下降时间估算
    if total_sessions > 3:
        attention_decline = f"{30 + (total_sessions % 3) * 10}分钟"
    else:
        attention_decline = "约45分钟"

    # 薄弱科目识别
    weak_chapters = set()
    for e in errors_data:
        ch = e.get("result", {}).get("chapter") or e.get("chapter", "")
        if ch:
            weak_chapters.add(ch)

    return {
        "total_sessions": total_sessions,
        "total_errors": len(errors_data),
        "average_score": round(avg_score, 1),
        "score_trend": score_trend,
        "estimated_score_range": f"{estimated_low}-{estimated_high}",
        "common_mistake_types": common_mistake_types,
        "weak_areas": list(weak_chapters)[:5],
        "efficiency": efficiency,
        "attention_decline_after": attention_decline,
        "suggestion": _generate_study_suggestion(common_mistake_types, list(weak_chapters)),
    }


def _generate_study_suggestion(mistake_types: list, weak_areas: list) -> str:
    """根据分析结果生成学习建议"""
    if not mistake_types and not weak_areas:
        return "建议多做一些练习，积累错题数据后可以获得更精准的分析。"

    suggestions = []
    if "概念混淆" in mistake_types:
        suggestions.append("多做对比总结，将易混淆的知识点列表对比记忆")
    if "计算失误" in mistake_types:
        suggestions.append("做题时放慢速度，养成验算习惯，减少粗心错误")
    if "审题不清" in mistake_types:
        suggestions.append("读题时圈出关键词，做完后检查是否回答了题目的问题")
    if "知识点缺失" in mistake_types:
        suggestions.append("回归教材，系统性地补全薄弱章节的基础知识")

    if weak_areas:
        areas = "、".join(weak_areas[:3])
        suggestions.append(f"重点突破 {areas} 等薄弱章节")

    if not suggestions:
        suggestions.append("继续保持良好的学习节奏，定期进行模拟测试查漏补缺")

    return "；".join(suggestions[:3]) + "。"


# ========== 同类错题推荐 API ==========

@app.get("/api/analytics/similar-errors/{error_id}")
def get_similar_errors(error_id: str):
    """根据错题推荐同类题目"""
    # 查找当前错题
    errors_data = storage.get_errors()
    current_error = None
    for e in errors_data:
        if e.get("id") == error_id:
            current_error = e
            break

    if not current_error:
        # 尝试从 SQLite 查找
        db_errors = database.get_errors()
        for e in db_errors:
            if e.get("id") == error_id:
                current_error = e
                break

    if not current_error:
        raise HTTPException(status_code=404, detail="错题未找到")

    chapter = current_error.get("result", {}).get("chapter") or current_error.get("chapter", "")
    error_type = current_error.get("result", {}).get("error_type") or current_error.get("error_type", "")
    weak_kps = current_error.get("result", {}).get("weak_kps", [])

    # 1. 从所有错题中找到同类型的
    similar = []
    for e in errors_data:
        if e.get("id") == error_id:
            continue
        e_chapter = e.get("result", {}).get("chapter") or e.get("chapter", "")
        e_type = e.get("result", {}).get("error_type") or e.get("error_type", "")
        e_kps = e.get("result", {}).get("weak_kps", [])

        score = 0
        if e_chapter == chapter:
            score += 3
        if e_type == error_type:
            score += 2
        common_kps = set(weak_kps) & set(e_kps)
        score += len(common_kps) * 2

        if score > 0:
            similar.append({
                "id": e.get("id"),
                "question": e.get("question", "")[:80],
                "chapter": e_chapter,
                "error_type": e_type,
                "similarity_score": score,
            })

    similar.sort(key=lambda x: -x["similarity_score"])
    similar = similar[:5]

    # 2. 从习题库中找到同知识点的推荐练习
    exercises = storage.get_exercises()
    recommended_exercises = []
    for ex in exercises:
        ex_kps = ex.get("knowledge_points", [])
        if set(weak_kps) & set(ex_kps):
            recommended_exercises.append({
                "id": ex.get("id"),
                "stem": ex.get("stem", "")[:60],
                "knowledge_points": ex_kps,
                "difficulty": ex.get("difficulty", "中等"),
            })
        elif ex.get("chapter") == chapter:
            recommended_exercises.append({
                "id": ex.get("id"),
                "stem": ex.get("stem", "")[:60],
                "knowledge_points": ex_kps,
                "difficulty": ex.get("difficulty", "中等"),
            })

    # 去重
    seen_stems = set()
    unique_exercises = []
    for ex in recommended_exercises:
        if ex["stem"] not in seen_stems:
            seen_stems.add(ex["stem"])
            unique_exercises.append(ex)

    return {
        "current_error": {
            "id": current_error.get("id"),
            "question": current_error.get("question", "")[:100],
            "chapter": chapter,
            "error_type": error_type,
            "weak_kps": weak_kps,
        },
        "similar_errors": similar[:5],
        "recommended_exercises": unique_exercises[:6],
        "total_similar": len(similar),
        "total_recommended": len(unique_exercises),
    }


# ========== 学习圈升级 API ==========

@app.get("/api/social/v2")
def get_social_v2(token: str = ""):
    """获取社交数据（含真实打卡和学习数据）"""
    user = database.verify_token(token)
    user_id = user["id"] if user else "default"

    # 获取基础社交数据
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data]
    base_data = generate_social_data(score_values)

    # 获取真实打卡数据
    streak_data = database.get_check_in_streak(user_id)

    # 获取真实错题统计数据
    error_stats = database.get_error_stats(user_id)

    # 获取考试历史
    exam_history = database.get_exam_history(user_id)
    exam_count = len(exam_history)

    # 替换伪数据为真实数据
    base_data["my_streak"] = streak_data["streak"]
    base_data["my_checkin_days"] = streak_data["total_days"]
    base_data["my_total_minutes"] = streak_data["total_minutes"]
    base_data["checked_in_today"] = streak_data["checked_in_today"]
    base_data["exam_count"] = exam_count
    base_data["error_count"] = error_stats["total"]
    base_data["total_hours"] = round(streak_data["total_minutes"] / 60, 1)

    return base_data


@app.post("/api/social/check-in")
def social_check_in(req: CheckInRequest):
    """社交打卡"""
    user = database.verify_token(req.token)
    user_id = user["id"] if user else "default"

    result = database.check_in(user_id, req.duration_min, req.note)
    return result


# ========== 工具函数 ==========

def _guess_chapter_from_filename(filename: str) -> str:
    """从文件名猜测所属章节"""
    fname = filename.lower()
    chapter_map = {
        "数据结构": ["数据结构", "ds", "线性表", "栈", "队列", "树", "图", "排序"],
        "计算机网络": ["网络", "计算机网络", "tcp", "ip", "http"],
        "操作系统": ["操作系统", "os", "进程", "内存", "文件系统"],
        "计算机组成原理": ["组成", "计算机组成", "原理", "cpu", "存储"],
        "高等数学": ["高数", "高等数学", "数学", "微积分", "极限", "导数"],
        "线性代数": ["线代", "线性代数", "矩阵", "向量"],
        "概率论": ["概率", "概率论", "数理统计"],
        "英语": ["英语", "词汇", "阅读", "语法"],
        "政治": ["政治", "马原", "毛概", "思修", "近代史"],
    }
    for chapter, keywords in chapter_map.items():
        if any(kw in fname for kw in keywords):
            return chapter
    return "数据结构"


def _find_index(name: str, kps: List[str]) -> int:
    """在知识点列表中查找索引"""
    for i, kp in enumerate(kps):
        if name == kp or name in kp or kp in name:
            return i
    return -1


def _auto_tag(exercise: dict) -> dict:
    """基于关键词自动标注知识点"""
    text = (exercise.get("stem", "") + " " + exercise.get("answer", "")).lower()
    from knowledge_base import KEYWORD_KNOWLEDGE_MAP

    matched_kps = []
    for keyword, kp in KEYWORD_KNOWLEDGE_MAP.items():
        if keyword.lower() in text and kp not in matched_kps:
            matched_kps.append(kp)

    # 尝试匹配章节
    matched_chapter = ""
    for chapter, kps in KNOWLEDGE_POINTS.items():
        if chapter.lower() in text:
            matched_chapter = chapter
            # 补充该章节的知识点
            for kp in kps[:2]:
                if kp not in matched_kps:
                    matched_kps.append(kp)

    if not matched_kps:
        matched_kps.append("基础概念")

    # 判断难度
    difficulty = "基础"
    if any(kw in text for kw in ["综合", "复杂", "证明", "推导", "分析"]):
        difficulty = "难题"
    elif any(kw in text for kw in ["中等", "计算", "应用"]):
        difficulty = "中等"

    return {
        "kps": matched_kps[:4],
        "difficulty": difficulty,
        "chapter": matched_chapter,
    }


# ========== 启动入口 ==========
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
