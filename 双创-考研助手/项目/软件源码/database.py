"""
SQLite 数据库管理模块
提供考试历史记录和错题本的持久化存储
"""

import sqlite3
import json
import os
import uuid
import hashlib
import secrets
import threading
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

# 数据库文件路径
DB_DIR = os.path.join(os.path.dirname(__file__), "data")
DB_PATH = os.path.join(DB_DIR, "study_mate.db")

os.makedirs(DB_DIR, exist_ok=True)

# 全局单例连接
_conn: Optional[sqlite3.Connection] = None


# 线程本地存储，每个线程维护自己的连接
_local = threading.local()


def get_conn() -> sqlite3.Connection:
    """获取当前线程的数据库连接"""
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(DB_PATH)
        _local.conn.row_factory = sqlite3.Row
        _local.conn.execute("PRAGMA journal_mode=WAL")
        _local.conn.execute("PRAGMA foreign_keys=ON")
    return _local.conn


def init_db():
    """初始化数据库表结构"""
    conn = get_conn()
    conn.executescript("""
        -- 考试历史记录表
        CREATE TABLE IF NOT EXISTS exam_history (
            id          TEXT PRIMARY KEY,
            year        INTEGER NOT NULL,
            title       TEXT NOT NULL DEFAULT '',
            score       REAL NOT NULL DEFAULT 0,
            total_q     INTEGER NOT NULL DEFAULT 0,
            correct_q   INTEGER NOT NULL DEFAULT 0,
            answers     TEXT NOT NULL DEFAULT '{}',
            results     TEXT NOT NULL DEFAULT '[]',
            created_at  TEXT NOT NULL DEFAULT '',
            user_id     TEXT NOT NULL DEFAULT 'default'
        );

        -- 错题本表（替代原有 JSON 文件）
        CREATE TABLE IF NOT EXISTS error_book (
            id              TEXT PRIMARY KEY,
            question        TEXT NOT NULL DEFAULT '',
            my_answer       TEXT NOT NULL DEFAULT '',
            correct_answer  TEXT NOT NULL DEFAULT '',
            chapter         TEXT NOT NULL DEFAULT '',
            thought         TEXT NOT NULL DEFAULT '',
            error_type      TEXT NOT NULL DEFAULT '未分类',
            analysis        TEXT NOT NULL DEFAULT '',
            advice          TEXT NOT NULL DEFAULT '',
            source          TEXT NOT NULL DEFAULT 'manual',
            source_year     INTEGER DEFAULT NULL,
            question_id     INTEGER DEFAULT NULL,
            created_at      TEXT NOT NULL DEFAULT '',
            user_id         TEXT NOT NULL DEFAULT 'default'
        );

        -- 索引
        CREATE INDEX IF NOT EXISTS idx_exam_history_year ON exam_history(year);
        CREATE INDEX IF NOT EXISTS idx_exam_history_user ON exam_history(user_id);
        CREATE INDEX IF NOT EXISTS idx_error_book_source ON error_book(source);
        CREATE INDEX IF NOT EXISTS idx_error_book_user ON error_book(user_id);

        -- 用户表
        CREATE TABLE IF NOT EXISTS users (
            id              TEXT PRIMARY KEY,
            username        TEXT UNIQUE NOT NULL,
            password_hash   TEXT NOT NULL,
            salt            TEXT NOT NULL,
            nickname        TEXT DEFAULT '',
            avatar          TEXT DEFAULT '',
            created_at      TEXT NOT NULL DEFAULT '',
            last_login      TEXT DEFAULT ''
        );

        -- 用户 Token 表（简化版 session）
        CREATE TABLE IF NOT EXISTS auth_tokens (
            token       TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            created_at  TEXT NOT NULL DEFAULT '',
            expires_at  TEXT NOT NULL DEFAULT ''
        );

        -- 学习打卡表
        CREATE TABLE IF NOT EXISTS check_ins (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL DEFAULT 'default',
            check_date  TEXT NOT NULL DEFAULT '',
            duration_min INTEGER DEFAULT 0,
            note        TEXT DEFAULT ''
        );
    """)
    conn.commit()


# ========== 工具函数 ==========

def _now() -> str:
    return datetime.now().isoformat()


def _uid() -> str:
    return uuid.uuid4().hex[:12]


# ========== 考试历史 ==========

def save_exam_result(
    year: int,
    title: str,
    score: float,
    total_q: int,
    correct_q: int,
    answers: dict,
    results: list,
) -> dict:
    """保存考试结果并自动同步错题"""
    conn = get_conn()
    record_id = _uid()
    now = _now()

    conn.execute(
        """INSERT INTO exam_history (id, year, title, score, total_q, correct_q, answers, results, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (record_id, year, title, score, total_q, correct_q,
         json.dumps(answers, ensure_ascii=False),
         json.dumps(results, ensure_ascii=False),
         now),
    )
    conn.commit()

    # 自动同步错题
    for r in results:
        if not r.get("is_correct"):
            # 检查是否已存在相同错题
            existing = conn.execute(
                "SELECT id FROM error_book WHERE question_id=? AND source_year=? AND source='exam'",
                (r.get("id"), year),
            ).fetchone()

            if not existing:
                conn.execute(
                    """INSERT INTO error_book
                       (id, question, my_answer, correct_answer, chapter, thought,
                        error_type, analysis, advice, source, source_year, question_id, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (_uid(), r.get("stem", ""), r.get("user_answer", ""), r.get("correct_answer", ""),
                     r.get("chapter", ""), "",
                     "未分类", "", "",
                     "exam", year, r.get("id"), now),
                )

    conn.commit()
    return {
        "id": record_id,
        "year": year,
        "title": title,
        "score": score,
        "total_q": total_q,
        "correct_q": correct_q,
        "created_at": now,
    }


def get_exam_history(user_id: str = "default") -> List[dict]:
    """获取考试历史列表"""
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, year, title, score, total_q, correct_q, created_at FROM exam_history "
        "WHERE user_id=? ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_exam_detail(history_id: str) -> Optional[dict]:
    """获取某次考试的详细结果"""
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM exam_history WHERE id=?", (history_id,)
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["answers"] = json.loads(d.get("answers", "{}"))
    d["results"] = json.loads(d.get("results", "[]"))
    return d


def delete_exam_history(history_id: str) -> bool:
    """删除考试历史"""
    conn = get_conn()
    cur = conn.execute("DELETE FROM exam_history WHERE id=?", (history_id,))
    conn.commit()
    return cur.rowcount > 0


# ========== 错题本 ==========

def get_errors(
    chapter: Optional[str] = None,
    error_type: Optional[str] = None,
    source: Optional[str] = None,
    user_id: str = "default",
) -> list:
    """获取错题列表"""
    conn = get_conn()
    conditions = ["user_id=?"]
    params: list = [user_id]

    if chapter and chapter != "all":
        conditions.append("chapter=?")
        params.append(chapter)
    if error_type and error_type != "all":
        conditions.append("error_type=?")
        params.append(error_type)
    if source and source != "all":
        conditions.append("source=?")
        params.append(source)

    sql = f"SELECT * FROM error_book WHERE {' AND '.join(conditions)} ORDER BY created_at DESC"
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def save_error(entry: dict) -> dict:
    """保存单条错题"""
    conn = get_conn()
    now = _now()
    eid = entry.get("id", _uid())

    conn.execute(
        """INSERT OR REPLACE INTO error_book
           (id, question, my_answer, correct_answer, chapter, thought,
            error_type, analysis, advice, source, source_year, question_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (eid,
         entry.get("question", ""),
         entry.get("my_answer", ""),
         entry.get("correct_answer", ""),
         entry.get("chapter", ""),
         entry.get("thought", ""),
         entry.get("error_type", "未分类"),
         entry.get("analysis", ""),
         entry.get("advice", ""),
         entry.get("source", "manual"),
         entry.get("source_year"),
         entry.get("question_id"),
         entry.get("created_at", now)),
    )
    conn.commit()

    # 返回完整记录
    row = conn.execute("SELECT * FROM error_book WHERE id=?", (eid,)).fetchone()
    return dict(row) if row else {"id": eid}


def delete_error(error_id: str) -> bool:
    """删除错题"""
    conn = get_conn()
    cur = conn.execute("DELETE FROM error_book WHERE id=?", (error_id,))
    conn.commit()
    return cur.rowcount > 0


def get_error_stats(user_id: str = "default") -> dict:
    """错题统计"""
    conn = get_conn()
    total = conn.execute(
        "SELECT COUNT(*) as c FROM error_book WHERE user_id=?", (user_id,)
    ).fetchone()["c"]

    by_chapter = conn.execute(
        "SELECT chapter, COUNT(*) as c FROM error_book WHERE user_id=? GROUP BY chapter ORDER BY c DESC",
        (user_id,),
    ).fetchall()

    by_type = conn.execute(
        "SELECT error_type, COUNT(*) as c FROM error_book WHERE user_id=? GROUP BY error_type ORDER BY c DESC",
        (user_id,),
    ).fetchall()

    return {
        "total": total,
        "by_chapter": [{"chapter": r["chapter"], "count": r["c"]} for r in by_chapter],
        "by_type": [{"type": r["error_type"], "count": r["c"]} for r in by_type],
    }


# ========== 用户认证 ==========

def register_user(username: str, password: str, nickname: str = "") -> Optional[dict]:
    """注册新用户"""
    conn = get_conn()

    # 检查用户名是否已存在
    existing = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    if existing:
        return None

    salt = secrets.token_hex(16)
    password_hash = hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()
    uid = _uid()
    now = _now()

    conn.execute(
        "INSERT INTO users (id, username, password_hash, salt, nickname, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (uid, username, password_hash, salt, nickname or username, now),
    )
    conn.commit()

    return {"id": uid, "username": username, "nickname": nickname or username, "created_at": now}


def verify_user(username: str, password: str) -> Optional[dict]:
    """验证用户登录，成功返回用户信息"""
    conn = get_conn()
    row = conn.execute(
        "SELECT id, username, password_hash, salt, nickname, avatar FROM users WHERE username=?",
        (username,),
    ).fetchone()
    if not row:
        return None

    user = dict(row)
    password_hash = hashlib.sha256(f"{user['salt']}:{password}".encode()).hexdigest()

    if password_hash != user["password_hash"]:
        return None

    # 更新最后登录时间
    conn.execute("UPDATE users SET last_login=? WHERE id=?", (_now(), user["id"]))
    conn.commit()

    return {"id": user["id"], "username": user["username"], "nickname": user["nickname"], "avatar": user["avatar"]}


def get_user_by_id(user_id: str) -> Optional[dict]:
    """通过 ID 获取用户信息"""
    conn = get_conn()
    row = conn.execute(
        "SELECT id, username, nickname, avatar, created_at, last_login FROM users WHERE id=?",
        (user_id,),
    ).fetchone()
    return dict(row) if row else None


def create_token(user_id: str) -> str:
    """创建登录 token（简化版）"""
    conn = get_conn()
    token = secrets.token_hex(32)
    now = _now()
    expires = (datetime.now() + timedelta(days=7)).isoformat()

    conn.execute(
        "INSERT INTO auth_tokens (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token, user_id, now, expires),
    )
    conn.commit()
    return token


def verify_token(token: str) -> Optional[dict]:
    """验证 token，返回用户信息"""
    if not token:
        return None
    conn = get_conn()
    row = conn.execute(
        "SELECT user_id, expires_at FROM auth_tokens WHERE token=?", (token,),
    ).fetchone()
    if not row:
        return None
    if row["expires_at"] < _now():
        conn.execute("DELETE FROM auth_tokens WHERE token=?", (token,))
        conn.commit()
        return None
    return get_user_by_id(row["user_id"])


# ========== 学习打卡 ==========

def check_in(user_id: str, duration_min: int = 0, note: str = "") -> dict:
    """学习打卡"""
    conn = get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    cid = _uid()
    now = _now()

    # 检查今天是否已打卡
    existing = conn.execute(
        "SELECT id, duration_min FROM check_ins WHERE user_id=? AND check_date=?",
        (user_id, today),
    ).fetchone()

    if existing:
        # 更新时长
        conn.execute(
            "UPDATE check_ins SET duration_min = duration_min + ? WHERE id=?",
            (duration_min, existing["id"]),
        )
        conn.commit()
        return {"id": existing["id"], "check_date": today, "status": "updated"}
    else:
        conn.execute(
            "INSERT INTO check_ins (id, user_id, check_date, duration_min, note) VALUES (?, ?, ?, ?, ?)",
            (cid, user_id, today, duration_min, note),
        )
        conn.commit()
        return {"id": cid, "check_date": today, "status": "created"}


def get_check_in_streak(user_id: str = "default") -> dict:
    """获取打卡连续天数"""
    conn = get_conn()
    rows = conn.execute(
        "SELECT check_date, duration_min FROM check_ins WHERE user_id=? ORDER BY check_date DESC LIMIT 60",
        (user_id,),
    ).fetchall()

    # 计算连续打卡
    streak = 0
    total_days = len(rows)
    total_minutes = sum(r["duration_min"] for r in rows)

    if rows:
        from datetime import date
        today = date.today()
        check_dates = set(r["check_date"] for r in rows)

        # 检查今天或昨天是否打卡
        if today.isoformat() not in check_dates:
            yesterday = (today - timedelta(days=1)).isoformat()
            if yesterday not in check_dates:
                return {
                    "streak": 0,
                    "total_days": total_days,
                    "total_minutes": total_minutes,
                    "checked_in_today": False,
                }

        # 往回数连续天数
        d = today
        while d.isoformat() in check_dates:
            streak += 1
            d -= timedelta(days=1)

    return {
        "streak": streak,
        "total_days": total_days,
        "total_minutes": total_minutes,
        "checked_in_today": rows and rows[0]["check_date"] == datetime.now().strftime("%Y-%m-%d"),
    }
