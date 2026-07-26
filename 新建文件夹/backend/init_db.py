"""
数据库初始化 - 创建所有表结构
运行方式: python init_db.py
"""

from db import get_db


def init_database():
    """创建所有数据库表"""
    with get_db() as conn:
        cursor = conn.cursor()

        # 1. 用户表（支持多用户与上线）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                email TEXT,
                avatar TEXT DEFAULT '😊',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_login TIMESTAMP
            )
        """)

        # 2. 试卷表（3年真题）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                year TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                total_score INTEGER DEFAULT 100,
                question_count INTEGER DEFAULT 47,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 3. 题目表（核心：存储解析、知识点）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                q_number INTEGER NOT NULL,
                q_type TEXT DEFAULT 'single',
                content TEXT NOT NULL,
                options TEXT COMMENT 'JSON格式 {A: "xxx", B: "xxx"}',
                correct_answer TEXT NOT NULL,
                explanation TEXT NOT NULL,
                knowledge_point TEXT NOT NULL DEFAULT '未分类',
                difficulty INTEGER DEFAULT 3,
                score INTEGER DEFAULT 2,
                FOREIGN KEY (exam_id) REFERENCES exams(id),
                UNIQUE(exam_id, q_number)
            )
        """)

        # 4. 答题记录表（每次交卷生成一条）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS exam_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                exam_id INTEGER NOT NULL,
                score INTEGER NOT NULL,
                correct_count INTEGER NOT NULL,
                total_count INTEGER NOT NULL,
                duration_seconds INTEGER,
                submit_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (exam_id) REFERENCES exams(id)
            )
        """)

        # 5. 答题详情表（每道题的对错、用户答案）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS answer_details (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                record_id INTEGER NOT NULL,
                question_id INTEGER NOT NULL,
                user_answer TEXT NOT NULL,
                is_correct INTEGER NOT NULL,
                FOREIGN KEY (record_id) REFERENCES exam_records(id) ON DELETE CASCADE,
                FOREIGN KEY (question_id) REFERENCES questions(id)
            )
        """)

        # 6. 错题本表（自动同步，支持标记掌握）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS error_book (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                question_id INTEGER NOT NULL,
                wrong_count INTEGER DEFAULT 1,
                last_wrong_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_mastered INTEGER DEFAULT 0,
                notes TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (question_id) REFERENCES questions(id),
                UNIQUE(user_id, question_id)
            )
        """)

        # 7. 用户学习统计表（知识点掌握度）
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                knowledge_point TEXT NOT NULL,
                total_attempts INTEGER DEFAULT 0,
                correct_count INTEGER DEFAULT 0,
                accuracy_rate REAL DEFAULT 0.0,
                last_practice_time TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                UNIQUE(user_id, knowledge_point)
            )
        """)

        # 索引优化
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_exam_records_user ON exam_records(user_id, submit_time)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_answer_details_record ON answer_details(record_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_error_book_user ON error_book(user_id, is_mastered)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_questions_kp ON questions(knowledge_point)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_questions_exam ON questions(exam_id)")

        conn.commit()
        print("✅ 数据库表创建完成！")


def seed_default_user():
    """创建默认演示用户"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as cnt FROM users")
        if cursor.fetchone()["cnt"] == 0:
            cursor.execute("""
                INSERT INTO users (username, password_hash, email, avatar)
                VALUES (?, ?, ?, ?)
            """, ("demo", "demo123", "demo@example.com", "😊"))
            conn.commit()
            print("✅ 默认用户已创建 (demo / demo123)")


if __name__ == "__main__":
    init_database()
    seed_default_user()
    print("🎉 数据库初始化完成！")
