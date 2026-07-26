"""数据持久化 - JSON 文件存储"""

import json
import os
import uuid
from datetime import datetime
from typing import Any, List, Optional

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")

# 确保数据目录存在
os.makedirs(DATA_DIR, exist_ok=True)

# 文件路径配置
FILES_META = os.path.join(DATA_DIR, "files_meta.json")
ERRORS_FILE = os.path.join(DATA_DIR, "errors.json")
EXERCISES_FILE = os.path.join(DATA_DIR, "exercises.json")
DASHBOARD_FILE = os.path.join(DATA_DIR, "dashboard.json")
LEARNING_PATH_FILE = os.path.join(DATA_DIR, "learning_path.json")
SOCIAL_FILE = os.path.join(DATA_DIR, "social.json")
SCORES_FILE = os.path.join(DATA_DIR, "scores.json")


def _read_json(filepath: str, default: Any = None) -> Any:
    """安全读取 JSON 文件"""
    if not os.path.exists(filepath):
        return default if default is not None else ([] if filepath.endswith(".json") else {})
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, FileNotFoundError):
        return default if default is not None else ([] if filepath.endswith(".json") else {})


def _write_json(filepath: str, data: Any) -> None:
    """安全写入 JSON 文件"""
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def generate_id() -> str:
    """生成唯一 ID"""
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    """当前时间 ISO 格式"""
    return datetime.now().isoformat()


# ========== 文件管理 ==========

def save_file_meta(file_id: str, filename: str, size: int, content_type: str) -> dict:
    meta = _read_json(FILES_META, [])
    entry = {
        "file_id": file_id,
        "original_filename": filename,
        "size": size,
        "content_type": content_type,
        "processed": False,
        "upload_time": now_iso(),
    }
    meta.append(entry)
    _write_json(FILES_META, meta)
    return entry


def get_file_meta(file_id: str) -> Optional[dict]:
    meta = _read_json(FILES_META, [])
    for entry in meta:
        if entry["file_id"] == file_id:
            return entry
    return None


def list_files() -> list:
    return _read_json(FILES_META, [])


def mark_file_processed(file_id: str) -> None:
    meta = _read_json(FILES_META, [])
    for entry in meta:
        if entry["file_id"] == file_id:
            entry["processed"] = True
    _write_json(FILES_META, meta)


# ========== 错题管理 ==========

def get_errors() -> list:
    return _read_json(ERRORS_FILE, [])


def save_error(entry: dict) -> dict:
    errors = get_errors()
    entry["id"] = entry.get("id", generate_id())
    entry["created_at"] = entry.get("created_at", now_iso())
    errors.insert(0, entry)
    _write_json(ERRORS_FILE, errors)
    return entry


def delete_error(error_id: str) -> bool:
    errors = get_errors()
    filtered = [e for e in errors if e.get("id") != error_id]
    if len(filtered) == len(errors):
        return False
    _write_json(ERRORS_FILE, filtered)
    return True


# ========== 习题管理 ==========

def get_exercises() -> list:
    return _read_json(EXERCISES_FILE, [])


def save_exercises(exercises: list) -> list:
    for ex in exercises:
        if not ex.get("id"):
            ex["id"] = generate_id()
    _write_json(EXERCISES_FILE, exercises)
    return exercises


def clear_exercises() -> None:
    _write_json(EXERCISES_FILE, [])


# ========== 仪表盘 ==========

def get_dashboard() -> Optional[dict]:
    return _read_json(DASHBOARD_FILE, None)


def save_dashboard(data: dict) -> None:
    _write_json(DASHBOARD_FILE, data)


# ========== 学习路径 ==========

def get_learning_path() -> Optional[list]:
    return _read_json(LEARNING_PATH_FILE, None)


def save_learning_path(path: list) -> None:
    _write_json(LEARNING_PATH_FILE, path)


def update_learning_path_day(day_idx: int, completed: bool) -> Optional[list]:
    path = get_learning_path()
    if path and 0 <= day_idx < len(path):
        path[day_idx]["completed"] = completed
        _write_json(LEARNING_PATH_FILE, path)
        return path
    return None


# ========== 社交数据 ==========

def get_social() -> Optional[dict]:
    return _read_json(SOCIAL_FILE, None)


def save_social(data: dict) -> None:
    _write_json(SOCIAL_FILE, data)


# ========== 成绩历史 ==========

def get_scores() -> list:
    return _read_json(SCORES_FILE, [])


def add_score(score: float, chapter: str = "") -> dict:
    scores = get_scores()
    entry = {
        "score": score,
        "date": now_iso(),
        "chapter": chapter,
        "week_label": f"第{len(scores) + 1}周",
    }
    scores.append(entry)
    _write_json(SCORES_FILE, scores)
    return entry
