"""
智学伴 · 后端 API 服务（数据库升级版）
FastAPI 应用 - 提供所有 AI 学习功能的后端接口

启动方式：uvicorn main:app --reload --port 8000

升级内容：
  ✅ MySQL→SQLite 数据库存储（考试数据、答题记录、错题本）
  ✅ 交卷后立即查看详细解析
  ✅ 历史记录持久化，可回溯每次答题详情
  ✅ 错题本自动同步（做错即入库）
  ✅ 支持多用户（JWT 认证就绪，当前演示用 user_id=1）
"""

import os
import json
import shutil
import uuid
import re
import statistics
from datetime import datetime
from typing import List, Optional

from fastapi import FastAPI, File, UploadFile, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel

# 本地模块
from knowledge_base import (
    KNOWLEDGE_POINTS, KNOWLEDGE_DEPENDENCIES,
    ERROR_TYPES, get_all_chapters, get_knowledge_points
)
from error_analyzer import analyze_error
from learning_engine import (
    compute_forgetting_curve, compute_score_prediction,
    compute_mastery_levels, generate_learning_path,
    generate_suggestions, generate_social_data
)
import storage

# 数据库模块（升级新增）
from db import get_db
from models import (
    UserAnswer, SubmitExamRequest, AnswerDetail, ExamResult,
    UserRegister, UserLogin, UserInfo
)

# ========== 应用初始化 ==========

app = FastAPI(
    title="智学伴 API",
    description="AI 考研学习助手后端 API（数据库版）",
    version="3.0.0",
)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 前端静态文件服务（让 http://localhost:8000 直接打开首页）
# 前端首页服务
FRONTEND_INDEX = os.path.join(os.path.dirname(os.path.dirname(__file__)), "index.html")

# 上传文件存储目录
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
PDF_DIR = os.path.join(UPLOAD_DIR, "pdf")
PPT_DIR = os.path.join(UPLOAD_DIR, "ppt")
os.makedirs(PDF_DIR, exist_ok=True)
os.makedirs(PPT_DIR, exist_ok=True)

# 演示阶段默认用户 ID
DEFAULT_USER_ID = 1

# ========== 请求/响应模型（原有） ==========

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


# ========== 健康检查 ==========

@app.get("/health")
def health_check():
    # 检查数据库连通性
    db_ok = False
    try:
        with get_db() as conn:
            conn.execute("SELECT 1")
            db_ok = True
    except Exception:
        pass
    return {
        "status": "ok",
        "version": "3.0.0",
        "database": "connected" if db_ok else "disconnected",
        "timestamp": datetime.now().isoformat(),
        "chapters": len(KNOWLEDGE_POINTS),
        "knowledge_points": sum(len(v) for v in KNOWLEDGE_POINTS.values()),
    }


# ========== 文件相关 API（原有） ==========

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in [".pdf", ".pptx"]:
        raise HTTPException(status_code=400, detail="仅支持 PDF 和 PPTX 格式")
    file_id = storage.generate_id()
    content_type = "pdf" if ext == ".pdf" else "ppt"
    target_dir = PDF_DIR if ext == ".pdf" else PPT_DIR
    file_path = os.path.join(target_dir, f"{file_id}{ext}")
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)
    file_size = len(content)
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
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")
    storage.mark_file_processed(file_id)
    return {"file_id": file_id, "status": "success", "message": "文件处理完成"}


@app.get("/summary/{file_id}")
def generate_summary(file_id: str):
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")
    filename = meta.get("original_filename", "")
    chapter = _guess_chapter_from_filename(filename)
    kps = get_knowledge_points(chapter)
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
    }


@app.get("/exam/{file_id}")
def generate_exam(file_id: str):
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")
    chapter = _guess_chapter_from_filename(meta.get("original_filename", ""))
    kps = get_knowledge_points(chapter)
    if not kps:
        kps = ["基础概念", "核心原理", "应用分析"]
    questions = []
    for i, kp in enumerate(kps[:4]):
        questions.append(f"{i+1}. 请简要说明「{kp}」的核心概念和主要特点？（简答题）")
        questions.append(f"   【参考答案】{kp} 是 {chapter} 的重要组成部分，主要涉及...")
    return {"file_id": file_id, "result": "## 📝 模拟试题\n\n" + "\n\n".join(questions)}


@app.get("/mindmap/{file_id}")
def generate_mindmap(file_id: str):
    meta = storage.get_file_meta(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="文件未找到")
    chapter = _guess_chapter_from_filename(meta.get("original_filename", ""))
    kps = get_knowledge_points(chapter)
    deps = KNOWLEDGE_DEPENDENCIES.get(chapter, [])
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
    }


@app.get("/files")
def list_files():
    files = storage.list_files()
    return {"files": files}


# ========== 错题本 API（原有） ==========

@app.post("/api/errors/analyze")
def analyze_error_endpoint(req: ErrorCreateRequest):
    result = analyze_error(
        question=req.question,
        my_answer=req.my_answer,
        correct_answer=req.correct_answer,
        chapter=req.chapter,
        thought=req.thought,
    )
    entry = {
        "question": req.question,
        "my_answer": req.my_answer,
        "correct_answer": req.correct_answer,
        "chapter": req.chapter,
        "thought": req.thought,
        "result": result,
    }
    saved = storage.save_error(entry)
    return {"id": saved["id"], "created_at": saved["created_at"], "result": result}


@app.get("/api/errors")
def list_errors(chapter: Optional[str] = None, error_type: Optional[str] = None):
    errors = storage.get_errors()
    if chapter and chapter != "all":
        errors = [e for e in errors if e.get("result", {}).get("chapter") == chapter
                  or e.get("chapter") == chapter]
    if error_type and error_type != "all":
        errors = [e for e in errors if e.get("result", {}).get("error_type") == error_type]
    return {"errors": errors, "total": len(errors)}


@app.delete("/api/errors/{error_id}")
def delete_error(error_id: str):
    success = storage.delete_error(error_id)
    if not success:
        raise HTTPException(status_code=404, detail="错题未找到")
    return {"status": "deleted"}


# ========== 习题集 API（原有） ==========

@app.post("/api/exercises/parse")
def parse_exercises(req: ExerciseParseRequest):
    text = req.text
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    exercises = []
    current = None
    for line in lines:
        qm = re.match(r"^(\d+)[.、）)]?\s+(.+)", line)
        if qm:
            if current and current.get("stem"):
                exercises.append(current)
            current = {"stem": qm.group(2), "options": [], "answer": "",
                       "type": "选择题", "knowledge_points": [], "difficulty": "中等", "chapter": ""}
            continue
        om = re.match(r"^([A-E])[.、）)]?\s*(.*)", line)
        if om and current:
            current["options"].append({"label": om.group(1), "text": om.group(2)})
            continue
        am = re.match(r"^(?:正确?)?答案[：:]\s*(.+)", line)
        if am and current:
            current["answer"] = am.group(1).strip()
            continue
        if current and current.get("stem"):
            current["stem"] += " " + line
    if current and current.get("stem"):
        exercises.append(current)
    for ex in exercises:
        tags = _auto_tag(ex)
        ex["knowledge_points"] = tags["kps"]
        ex["difficulty"] = tags["difficulty"]
        ex["type"] = "选择题" if ex.get("options") else "简答题"
        ex["chapter"] = tags.get("chapter", "")
        ex["id"] = storage.generate_id()
    existing = storage.get_exercises()
    storage.save_exercises(existing + exercises)
    return {"exercises": exercises, "count": len(exercises)}


@app.get("/api/exercises")
def list_exercises(knowledge_point: Optional[str] = None):
    exercises = storage.get_exercises()
    if knowledge_point and knowledge_point != "all":
        exercises = [e for e in exercises
                     if knowledge_point in e.get("knowledge_points", [])]
    return {"exercises": exercises, "total": len(exercises)}


@app.delete("/api/exercises")
def clear_exercises():
    storage.clear_exercises()
    return {"status": "cleared"}


# ========== 仪表盘 API（原有） ==========

@app.get("/api/dashboard")
def get_dashboard():
    cached = storage.get_dashboard()
    if cached:
        return cached
    return _generate_dashboard_data()


@app.post("/api/dashboard/refresh")
def refresh_dashboard():
    data = _generate_dashboard_data()
    return data


def _generate_dashboard_data() -> dict:
    errors = storage.get_errors()
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data] if scores_data else []
    if not score_values:
        score_values = [50 + i * 3 + (i % 5) * 2 for i in range(12)]
        score_values = [min(95, max(30, s)) for s in score_values]
    score_history = []
    for i, s in enumerate(score_values):
        score_history.append({
            "week_label": f"第{i+1}周",
            "score": round(s, 1),
            "date": datetime.now().isoformat(),
        })
    mastery = compute_mastery_levels(errors)
    weak_chapters = [ch for ch, score in mastery.items() if score < 60]
    forgetting_curve = compute_forgetting_curve(days=30, stability=7.0)
    slope, intercept, future_scores = compute_score_prediction(score_values)
    predicted_score = future_scores[0]["pred"] if future_scores else \
        (score_values[-1] if score_values else 60)
    suggestions = generate_suggestions(mastery, weak_chapters, len(weak_chapters))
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


# ========== 学习路径 API（原有） ==========

@app.get("/api/learning-path")
def get_learning_path():
    cached = storage.get_learning_path()
    if cached:
        return {"path": cached}
    dashboard = _generate_dashboard_data()
    path = generate_learning_path(dashboard["mastery"], dashboard["weak_chapters"])
    storage.save_learning_path(path)
    return {"path": path}


@app.post("/api/learning-path/update")
def update_learning_path(req: LearningPathUpdateRequest):
    result = storage.update_learning_path_day(req.day_idx, req.completed)
    if result is None:
        raise HTTPException(status_code=400, detail="无效的 day_idx")
    return {"path": result}


# ========== 社交 API（原有） ==========

@app.get("/api/social")
def get_social():
    cached = storage.get_social()
    if cached:
        return cached
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data]
    data = generate_social_data(score_values)
    storage.save_social(data)
    return data


@app.post("/api/social/refresh")
def refresh_social():
    scores_data = storage.get_scores()
    score_values = [s["score"] for s in scores_data]
    data = generate_social_data(score_values)
    storage.save_social(data)
    return data


# ========== 成绩记录 API（原有） ==========

@app.post("/api/scores")
def add_score_record(req: ScoreAddRequest):
    entry = storage.add_score(req.score, req.chapter)
    return entry


@app.get("/api/scores")
def list_scores():
    scores = storage.get_scores()
    return {"scores": scores}


# ========== 知识图谱 API（原有） ==========

@app.get("/api/knowledge-graph")
def get_knowledge_graph(chapter: str = "数据结构"):
    kps = get_knowledge_points(chapter)
    deps = KNOWLEDGE_DEPENDENCIES.get(chapter, [])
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


# ========== 🔥 真题数据库 API（升级新增） ==========

@app.get("/api/exams")
def list_exams_from_db():
    """从数据库获取试卷列表"""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, year, title, question_count, total_score, created_at
                FROM exams ORDER BY year DESC
            """)
            rows = cursor.fetchall()
            if rows:
                return {
                    "papers": [
                        {"id": r["id"], "year": int(r["year"]), "title": r["title"],
                         "sc": 40, "cq": max(0, r["question_count"] - 40), "qty": r["question_count"]}
                        for r in rows
                    ]
                }
    except Exception:
        pass
    # Fallback: 返回空列表
    return {"papers": []}


@app.get("/api/exams/{year}")
def get_exam_from_db(year: int):
    """从数据库获取指定年份的真题"""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, year, title FROM exams WHERE year = ?", (str(year),))
            exam = cursor.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="真题未找到")

            cursor.execute("""
                SELECT id, q_number, content, options, correct_answer, explanation, q_type, difficulty, score
                FROM questions WHERE exam_id = ? ORDER BY q_number
            """, (exam["id"],))
            questions = cursor.fetchall()

            # 组装选择题和综合题
            q_list = []
            cq_list = []
            for q in questions:
                q_dict = dict(q)
                item = {
                    "id": q_dict["q_number"],
                    "stem": q_dict["content"],
                    "options": json.loads(q_dict["options"]) if q_dict["options"] else [],
                    "answer": q_dict["correct_answer"],
                    "explanation": q_dict.get("explanation", ""),
                }
                if q_dict["q_number"] <= 40:
                    q_list.append(item)
                else:
                    item["chapter"] = q_dict.get("knowledge_point", "未分类")
                    cq_list.append(item)

            return {
                "year": exam["year"],
                "title": exam["title"],
                "q": q_list,
                "cq": cq_list,
                "from_db": True,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"数据库查询失败: {str(e)}")


# ========== 🔥 提交答题 API（升级新增：交卷后返回解析） ==========

@app.post("/api/exams/{exam_id}/submit", response_model=ExamResult)
async def submit_exam(exam_id: int, req: SubmitExamRequest):
    """提交试卷，判卷并返回每题解析 + 薄弱点分析"""
    with get_db() as conn:
        cursor = conn.cursor()

        # 1. 拉取该试卷所有题目
        cursor.execute("""
            SELECT id, q_number, content, options, correct_answer,
                   explanation, knowledge_point, score
            FROM questions WHERE exam_id = ?
        """, (exam_id,))
        questions_raw = cursor.fetchall()
        if not questions_raw:
            raise HTTPException(404, "试卷不存在")

        questions = {q["id"]: dict(q) for q in questions_raw}

        # 2. 判卷
        correct_count = 0
        total_score = 0
        details = []
        weak_stats = {}

        # 构建答案映射 {question_id: user_answer}
        answer_map = {ans.question_id: ans.answer for ans in req.answers}

        for qid, q in questions.items():
            user_ans = answer_map.get(qid, "").strip().upper()
            correct_ans = q["correct_answer"].strip().upper()
            is_correct = user_ans == correct_ans

            if is_correct:
                correct_count += 1
                total_score += q["score"]

            # 知识点统计
            kp = q["knowledge_point"] or "未分类"
            if kp not in weak_stats:
                weak_stats[kp] = [0, 0]
            weak_stats[kp][1] += 1
            if is_correct:
                weak_stats[kp][0] += 1

            # 解析选项 JSON
            options = {}
            try:
                options = json.loads(q["options"]) if q["options"] else {}
            except (json.JSONDecodeError, TypeError):
                options = {}

            details.append(AnswerDetail(
                question_id=q["id"],
                q_number=q["q_number"],
                content=q["content"],
                options=options,
                user_answer=user_ans or "未作答",
                correct_answer=correct_ans,
                is_correct=is_correct,
                explanation=q["explanation"] or "暂无解析",
                knowledge_point=kp,
                score=q["score"] if is_correct else 0,
            ))

        # 3. 写入答题记录
        cursor.execute("""
            INSERT INTO exam_records
            (user_id, exam_id, score, correct_count, total_count, duration_seconds)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (DEFAULT_USER_ID, exam_id, total_score, correct_count, len(questions),
              req.duration_seconds))
        record_id = cursor.lastrowid

        # 4. 写入答题详情 + 错题本同步 + 用户统计
        for d in details:
            # 答题详情
            cursor.execute("""
                INSERT INTO answer_details (record_id, question_id, user_answer, is_correct)
                VALUES (?, ?, ?, ?)
            """, (record_id, d.question_id, d.user_answer, 1 if d.is_correct else 0))

            # 错题本同步：错了就插入或更新
            if not d.is_correct:
                cursor.execute("""
                    INSERT INTO error_book (user_id, question_id, wrong_count, last_wrong_time)
                    VALUES (?, ?, 1, datetime('now', 'localtime'))
                    ON CONFLICT(user_id, question_id) DO UPDATE SET
                    wrong_count = wrong_count + 1,
                    last_wrong_time = datetime('now', 'localtime'),
                    is_mastered = 0
                """, (DEFAULT_USER_ID, d.question_id))

            # 用户知识点统计
            cursor.execute("""
                INSERT INTO user_stats (user_id, knowledge_point, total_attempts, correct_count, accuracy_rate, last_practice_time)
                VALUES (?, ?, 1, ?, ?, datetime('now', 'localtime'))
                ON CONFLICT(user_id, knowledge_point) DO UPDATE SET
                total_attempts = total_attempts + 1,
                correct_count = correct_count + ?,
                accuracy_rate = CAST((correct_count + ?) AS REAL) / (total_attempts + 1) * 100,
                last_practice_time = datetime('now', 'localtime')
            """, (DEFAULT_USER_ID, d.knowledge_point,
                  1 if d.is_correct else 0, 100 if d.is_correct else 0,
                  1 if d.is_correct else 0, 1 if d.is_correct else 0))

        conn.commit()

        # 5. 组装薄弱点
        weak_points = [
            {"knowledge_point": kp, "accuracy": round(c/t*100, 1), "correct": c, "total": t}
            for kp, (c, t) in weak_stats.items()
        ]
        weak_points.sort(key=lambda x: x["accuracy"])

        return ExamResult(
            record_id=record_id,
            score=total_score,
            correct_count=correct_count,
            total_count=len(questions),
            accuracy_rate=round(correct_count/len(questions)*100, 1),
            duration_seconds=req.duration_seconds,
            submit_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            details=details,
            weak_points=weak_points[:5],
        )


# ========== 🔥 历史记录 API（升级新增） ==========

@app.get("/api/history")
def get_history(limit: int = 50):
    """获取答题历史记录列表"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT r.id, r.score, r.correct_count, r.total_count,
                   r.duration_seconds, r.submit_time,
                   e.year, e.title,
                   (SELECT COUNT(*) FROM answer_details WHERE record_id = r.id AND is_correct = 0) as wrong_count
            FROM exam_records r
            JOIN exams e ON r.exam_id = e.id
            WHERE r.user_id = ?
            ORDER BY r.submit_time DESC
            LIMIT ?
        """, (DEFAULT_USER_ID, limit))
        rows = cursor.fetchall()
        result = []
        for r in rows:
            result.append({
                "id": r["id"],
                "score": r["score"],
                "correct_count": r["correct_count"],
                "total_count": r["total_count"],
                "accuracy": round(r["correct_count"]/max(r["total_count"], 1)*100, 1),
                "duration_seconds": r["duration_seconds"],
                "submit_time": r["submit_time"],
                "year": r["year"],
                "title": r["title"],
                "wrong_count": r["wrong_count"],
            })
        return result


@app.get("/api/history/{record_id}")
def get_history_detail(record_id: int):
    """获取某次答题的详细记录（含每道题的解析）"""
    with get_db() as conn:
        cursor = conn.cursor()
        # 基础信息
        cursor.execute("""
            SELECT r.*, e.year, e.title FROM exam_records r
            JOIN exams e ON r.exam_id = e.id
            WHERE r.id = ? AND r.user_id = ?
        """, (record_id, DEFAULT_USER_ID))
        record = cursor.fetchone()
        if not record:
            raise HTTPException(404, "记录不存在")

        # 详情
        cursor.execute("""
            SELECT ad.*, q.q_number, q.content, q.options, q.correct_answer,
                   q.explanation, q.knowledge_point, q.score
            FROM answer_details ad
            JOIN questions q ON ad.question_id = q.id
            WHERE ad.record_id = ?
            ORDER BY q.q_number
        """, (record_id,))
        details = cursor.fetchall()

        detail_list = []
        for d in details:
            options = {}
            try:
                options = json.loads(d["options"]) if d["options"] else {}
            except (json.JSONDecodeError, TypeError):
                options = {}
            detail_list.append({
                "question_id": d["question_id"],
                "q_number": d["q_number"],
                "content": d["content"],
                "options": options,
                "user_answer": d["user_answer"],
                "correct_answer": d["correct_answer"],
                "is_correct": bool(d["is_correct"]),
                "explanation": d["explanation"],
                "knowledge_point": d["knowledge_point"],
                "score": d["score"] if d["is_correct"] else 0,
            })

        return {
            "record": {
                "id": record["id"],
                "score": record["score"],
                "correct_count": record["correct_count"],
                "total_count": record["total_count"],
                "accuracy": round(record["correct_count"]/max(record["total_count"], 1)*100, 1),
                "duration_seconds": record["duration_seconds"],
                "submit_time": record["submit_time"],
                "year": record["year"],
                "title": record["title"],
            },
            "details": detail_list,
        }


# ========== 🔥 错题本数据库 API（升级新增：自动同步） ==========

@app.get("/api/error-book")
def get_error_book(knowledge_point: Optional[str] = None, only_unmastered: bool = False):
    """获取错题本"""
    with get_db() as conn:
        cursor = conn.cursor()
        sql = """
            SELECT eb.id as eb_id, eb.wrong_count, eb.last_wrong_time,
                   eb.is_mastered, eb.notes,
                   q.id as question_id, q.q_number, q.content, q.options,
                   q.correct_answer, q.explanation, q.knowledge_point,
                   e.year
            FROM error_book eb
            JOIN questions q ON eb.question_id = q.id
            JOIN exams e ON q.exam_id = e.id
            WHERE eb.user_id = ?
        """
        params = [DEFAULT_USER_ID]

        if only_unmastered:
            sql += " AND eb.is_mastered = 0"
        if knowledge_point:
            sql += " AND q.knowledge_point = ?"
            params.append(knowledge_point)

        sql += " ORDER BY eb.last_wrong_time DESC"
        cursor.execute(sql, params)
        rows = cursor.fetchall()

        result = []
        for r in rows:
            options = {}
            try:
                options = json.loads(r["options"]) if r["options"] else {}
            except (json.JSONDecodeError, TypeError):
                options = {}
            result.append({
                "id": r["eb_id"],
                "question_id": r["question_id"],
                "q_number": r["q_number"],
                "content": r["content"],
                "options": options,
                "correct_answer": r["correct_answer"],
                "explanation": r["explanation"],
                "knowledge_point": r["knowledge_point"],
                "year": r["year"],
                "wrong_count": r["wrong_count"],
                "last_wrong_time": r["last_wrong_time"],
                "is_mastered": bool(r["is_mastered"]),
                "notes": r["notes"],
            })
        return result


@app.post("/api/error-book/{question_id}/master")
def master_question(question_id: int):
    """标记错题已掌握"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE error_book SET is_mastered = 1
            WHERE user_id = ? AND question_id = ?
        """, (DEFAULT_USER_ID, question_id))
        conn.commit()
        return {"success": True}


@app.post("/api/error-book/{question_id}/unmaster")
def unmaster_question(question_id: int):
    """取消标记掌握"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE error_book SET is_mastered = 0
            WHERE user_id = ? AND question_id = ?
        """, (DEFAULT_USER_ID, question_id))
        conn.commit()
        return {"success": True}


@app.post("/api/error-book/{question_id}/note")
def add_note(question_id: int, note: str = ""):
    """添加错题笔记"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE error_book SET notes = ?
            WHERE user_id = ? AND question_id = ?
        """, (note, DEFAULT_USER_ID, question_id))
        conn.commit()
        return {"success": True}


# ========== 🔥 用户统计 API（升级新增） ==========

@app.get("/api/user-stats")
def get_user_stats():
    """获取用户知识点掌握统计"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT knowledge_point, total_attempts, correct_count, accuracy_rate, last_practice_time
            FROM user_stats
            WHERE user_id = ?
            ORDER BY accuracy_rate ASC
        """, (DEFAULT_USER_ID,))
        rows = cursor.fetchall()
        return [dict(r) for r in rows]


# ========== 🔥 用户认证 API（升级新增：多用户支持） ==========

@app.post("/api/auth/register")
def register(user: UserRegister):
    """用户注册"""
    import hashlib
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE username = ?", (user.username,))
        if cursor.fetchone():
            raise HTTPException(400, "用户名已存在")
        password_hash = hashlib.sha256(user.password.encode()).hexdigest()
        cursor.execute(
            "INSERT INTO users (username, password_hash, email) VALUES (?, ?, ?)",
            (user.username, password_hash, user.email or "")
        )
        conn.commit()
        user_id = cursor.lastrowid
        return {"id": user_id, "username": user.username, "message": "注册成功"}


@app.post("/api/auth/login")
def login(user: UserLogin):
    """用户登录"""
    import hashlib
    import jwt as pyjwt
    from datetime import timedelta

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, username, email, avatar FROM users WHERE username = ?",
                       (user.username,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(401, "用户名或密码错误")

        # 验证密码
        password_hash = hashlib.sha256(user.password.encode()).hexdigest()
        cursor.execute("SELECT id FROM users WHERE username = ? AND password_hash = ?",
                       (user.username, password_hash))
        if not cursor.fetchone():
            raise HTTPException(401, "用户名或密码错误")

        # 更新最后登录时间
        cursor.execute("UPDATE users SET last_login = datetime('now', 'localtime') WHERE id = ?",
                       (row["id"],))
        conn.commit()

        # 生成简易 token
        token = pyjwt.encode({
            "user_id": row["id"],
            "username": row["username"],
            "exp": datetime.utcnow().timestamp() + 86400 * 7
        }, "kaoyan-helper-secret", algorithm="HS256")

        return {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"],
            "avatar": row["avatar"],
            "token": token,
        }


@app.get("/api/auth/userinfo")
def get_userinfo():
    """获取当前用户信息（演示模式返回默认用户）"""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, username, email, avatar, created_at FROM users WHERE id = ?",
                           (DEFAULT_USER_ID,))
            user = cursor.fetchone()
            if user:
                return {
                    "id": user["id"],
                    "username": user["username"],
                    "email": user["email"],
                    "avatar": user["avatar"],
                    "created_at": user["created_at"],
                }
    except Exception:
        pass
    return {"id": 1, "username": "demo", "avatar": "😊"}


# ========== 统计汇总 API ==========

@app.get("/api/stats/summary")
def get_stats_summary():
    """获取学习统计汇总"""
    result = {
        "total_exams": 0,
        "total_questions": 0,
        "total_correct": 0,
        "avg_accuracy": 0,
        "total_wrong": 0,
        "mastered_count": 0,
    }
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT COUNT(*) as cnt, SUM(correct_count) as correct,
                       SUM(total_count) as total
                FROM exam_records WHERE user_id = ?
            """, (DEFAULT_USER_ID,))
            row = cursor.fetchone()
            result["total_exams"] = row["cnt"] or 0
            result["total_correct"] = row["correct"] or 0
            result["total_questions"] = row["total"] or 0
            result["avg_accuracy"] = round(
                (row["correct"] or 0) / max(row["total"] or 1, 1) * 100, 1
            )

            cursor.execute("""
                SELECT COUNT(*) as cnt FROM error_book
                WHERE user_id = ? AND is_mastered = 0
            """, (DEFAULT_USER_ID,))
            result["total_wrong"] = cursor.fetchone()["cnt"] or 0

            cursor.execute("""
                SELECT COUNT(*) as cnt FROM error_book
                WHERE user_id = ? AND is_mastered = 1
            """, (DEFAULT_USER_ID,))
            result["mastered_count"] = cursor.fetchone()["cnt"] or 0
    except Exception:
        pass
    return result


# ========== 工具函数 ==========

def _guess_chapter_from_filename(filename: str) -> str:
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
    for i, kp in enumerate(kps):
        if name == kp or name in kp or kp in name:
            return i
    return -1


def _auto_tag(exercise: dict) -> dict:
    text = (exercise.get("stem", "") + " " + exercise.get("answer", "")).lower()
    from knowledge_base import KEYWORD_KNOWLEDGE_MAP
    matched_kps = []
    for keyword, kp in KEYWORD_KNOWLEDGE_MAP.items():
        if keyword.lower() in text and kp not in matched_kps:
            matched_kps.append(kp)
    matched_chapter = ""
    for chapter, kps in KNOWLEDGE_POINTS.items():
        if chapter.lower() in text:
            matched_chapter = chapter
            for kp in kps[:2]:
                if kp not in matched_kps:
                    matched_kps.append(kp)
    if not matched_kps:
        matched_kps.append("基础概念")
    difficulty = "基础"
    if any(kw in text for kw in ["综合", "复杂", "证明", "推导", "分析"]):
        difficulty = "难题"
    elif any(kw in text for kw in ["中等", "计算", "应用"]):
        difficulty = "中等"
    return {"kps": matched_kps[:4], "difficulty": difficulty, "chapter": matched_chapter}


# ========== 前端静态文件服务 ==========
@app.get("/")
def serve_frontend():
    if os.path.exists(FRONTEND_INDEX):
        return FileResponse(FRONTEND_INDEX)
    return JSONResponse({"error": "index.html not found"}, status_code=404)


# ========== 启动入口 ==========
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
