"""
数据库连接封装 - SQLite 实现
与 MySQL 相同表结构设计，使用 SQLite 便于本地开发
生产环境可无缝切换至 MySQL（pymysql）
"""

import sqlite3
import os
from contextlib import contextmanager

# 数据库文件路径
DB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
DB_PATH = os.path.join(DB_DIR, "kaoyan_helper.db")

os.makedirs(DB_DIR, exist_ok=True)


@contextmanager
def get_db():
    """获取数据库连接（上下文管理器，自动关闭）"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")  # 提高并发性能
    conn.execute("PRAGMA foreign_keys=ON")   # 启用外键
    try:
        yield conn
    finally:
        conn.close()


def get_cursor():
    """快速获取 (conn, cursor) 用于需要手动管理的场景"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn, conn.cursor()
