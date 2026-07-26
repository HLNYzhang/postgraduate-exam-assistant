"""
数据迁移脚本 - 将 exam_data.json 中的真题数据导入 SQLite 数据库
运行方式: python migrate_db.py
"""

import json
import os
import sys

# 确保能导入同级模块
sys.path.insert(0, os.path.dirname(__file__))

from db import get_db


def migrate_exam_data():
    """将 exam_data.json 迁移到数据库"""
    json_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "exam_data.json")

    if not os.path.exists(json_path):
        print(f"❌ 未找到 exam_data.json: {json_path}")
        return False

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    with get_db() as conn:
        cursor = conn.cursor()

        total_questions = 0

        for year_key, exam in data.items():
            # 检查是否已导入
            cursor.execute("SELECT id FROM exams WHERE year = ?", (year_key,))
            existing = cursor.fetchone()
            if existing:
                print(f"⏭️  {year_key} 年真题已存在，跳过")
                continue

            # 插入试卷
            q_list = exam.get("q", []) + exam.get("cq", [])
            cursor.execute(
                "INSERT INTO exams (year, title, question_count) VALUES (?, ?, ?)",
                (year_key, f"{year_key}年408真题", len(q_list))
            )
            exam_id = cursor.lastrowid
            print(f"📝 导入 {year_key} 年试卷 (exam_id={exam_id})，共 {len(q_list)} 题")

            # 插入题目（选择题 + 综合题）
            for q in q_list:
                q_number = q.get("id", 0)
                content = q.get("stem", q.get("content", ""))

                # 处理选项：将 [{l, t}] 转为 {A: xxx, B: xxx}
                raw_options = q.get("options", [])
                if raw_options and isinstance(raw_options, list):
                    options_dict = {opt["l"]: opt["t"] for opt in raw_options if "l" in opt and "t" in opt}
                else:
                    options_dict = {}

                # 判断题型
                has_options = bool(options_dict)
                q_type = "single" if has_options else "multiple"

                # 知识点推断
                chapter = q.get("chapter", "")
                kp = chapter if chapter else _infer_knowledge_point(q_number, content)

                # 难度估计
                difficulty = _estimate_difficulty(q_number)

                explanation = q.get("explanation", q.get("answer", ""))
                if not explanation:
                    explanation = f"正确答案：{q.get('answer', '')}"

                cursor.execute("""
                    INSERT INTO questions
                    (exam_id, q_number, q_type, content, options, correct_answer,
                     explanation, knowledge_point, difficulty, score)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    exam_id, q_number, q_type, content,
                    json.dumps(options_dict, ensure_ascii=False),
                    q.get("answer", ""), explanation, kp,
                    difficulty, 2 if q_number <= 40 else 10
                ))

                total_questions += 1

        conn.commit()

    print(f"\n✅ 迁移完成！共导入 {total_questions} 道题目")
    return True


def _infer_knowledge_point(q_number, content):
    """根据题号和内容推断知识点"""
    content_lower = content.lower()
    if any(kw in content for kw in ["链表", "栈", "队列", "树", "二叉树", "图", "排序", "查找", "哈希", "散列", "B树", "KMP", "串"]):
        return "数据结构"
    if any(kw in content for kw in ["CPU", "指令", "流水线", "Cache", "主存", "总线", "中断", "DMA", "浮点", "IEEE", "补码"]):
        return "计算机组成原理"
    if any(kw in content for kw in ["进程", "线程", "内存", "页", "文件", "磁盘", "信号量", "死锁", "调度", "文件系统"]):
        return "操作系统"
    if any(kw in content for kw in ["TCP", "IP", "UDP", "HTTP", "路由", "交换机", "链路", "MAC", "DNS", "FTP", "CSMA", "以太网"]):
        return "计算机网络"
    # 按题号推断
    if 1 <= q_number <= 15:
        return "数据结构"
    elif 16 <= q_number <= 22:
        return "计算机组成原理"
    elif 23 <= q_number <= 32:
        return "操作系统"
    elif 33 <= q_number <= 40:
        return "计算机网络"
    return "未分类"


def _estimate_difficulty(q_number):
    """估计题目难度"""
    if q_number <= 10:
        return 3   # 中等
    elif q_number <= 20:
        return 4   # 较难
    elif q_number <= 40:
        return 3   # 中等
    else:
        return 4   # 综合题较难


if __name__ == "__main__":
    # 先初始化数据库
    from init_db import init_database, seed_default_user
    init_database()
    seed_default_user()
    # 再迁移数据
    migrate_exam_data()
