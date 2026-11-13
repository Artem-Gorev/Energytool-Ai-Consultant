import sqlite3
import uuid
import threading
from typing import Optional
from datetime import datetime


class DBRepository:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        # Блокировка для потокобезопасности (FastAPI работает в разных потоках)
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")

            # Таблица пользователей
            cursor.execute("""
                           CREATE TABLE IF NOT EXISTS users
                           (
                               id
                               TEXT
                               PRIMARY
                               KEY,
                               client_token
                               TEXT
                               UNIQUE
                               NOT
                               NULL,
                               fio
                               TEXT,
                               phone
                               TEXT,
                               company
                               TEXT,
                               created_at
                               TIMESTAMP
                               DEFAULT
                               CURRENT_TIMESTAMP
                           )
                           """)

            # Таблица сессий (диалогов)
            cursor.execute("""
                           CREATE TABLE IF NOT EXISTS sessions
                           (
                               id
                               TEXT
                               PRIMARY
                               KEY,
                               user_id
                               TEXT
                               NOT
                               NULL,
                               summary
                               TEXT,
                               status
                               TEXT
                               DEFAULT
                               'active',
                               created_at
                               TIMESTAMP
                               DEFAULT
                               CURRENT_TIMESTAMP,
                               FOREIGN
                               KEY
                           (
                               user_id
                           ) REFERENCES users
                           (
                               id
                           )
                               )
                           """)

            # Таблица сообщений (история)
            cursor.execute("""
                           CREATE TABLE IF NOT EXISTS messages
                           (
                               id
                               INTEGER
                               PRIMARY
                               KEY
                               AUTOINCREMENT,
                               session_id
                               TEXT
                               NOT
                               NULL,
                               role
                               TEXT
                               NOT
                               NULL,
                               content
                               TEXT
                               NOT
                               NULL,
                               latency_ms
                               INTEGER,
                               created_at
                               TIMESTAMP
                               DEFAULT
                               CURRENT_TIMESTAMP,
                               FOREIGN
                               KEY
                           (
                               session_id
                           ) REFERENCES sessions
                           (
                               id
                           )
                               )
                           """)

            # Таблица заявок (лидов)
            cursor.execute("""
                           CREATE TABLE IF NOT EXISTS leads
                           (
                               id
                               INTEGER
                               PRIMARY
                               KEY
                               AUTOINCREMENT,
                               user_id
                               TEXT
                               NOT
                               NULL,
                               session_id
                               TEXT
                               NOT
                               NULL,
                               summary
                               TEXT,
                               created_at
                               TIMESTAMP
                               DEFAULT
                               CURRENT_TIMESTAMP,
                               FOREIGN
                               KEY
                           (
                               user_id
                           ) REFERENCES users
                           (
                               id
                           ),
                               FOREIGN KEY
                           (
                               session_id
                           ) REFERENCES sessions
                           (
                               id
                           )
                               )
                           """)
            conn.commit()

    # ==================== USERS ====================

    def get_or_create_user(self, client_token: str) -> str:
        with self._lock, self._get_connection() as conn:
            row = conn.execute("SELECT id FROM users WHERE client_token = ?", (client_token,)).fetchone()
            if row:
                return row["id"]

            user_id = str(uuid.uuid4())
            conn.execute("INSERT INTO users (id, client_token) VALUES (?, ?)", (user_id, client_token))
            conn.commit()
            return user_id

    def get_user(self, user_id: str) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def update_user_data(self, user_id: str, data: dict) -> None:
        with self._lock, self._get_connection() as conn:
            # COALESCE обновляет только те поля, которые не None
            conn.execute("""
                         UPDATE users
                         SET fio     = COALESCE(?, fio),
                             phone   = COALESCE(?, phone),
                             company = COALESCE(?, company)
                         WHERE id = ?
                         """, (data.get("fio"), data.get("phone"), data.get("company"), user_id))
            conn.commit()

    # ==================== SESSIONS ====================

    def create_session(self, user_id: str) -> str:
        session_id = str(uuid.uuid4())
        with self._lock, self._get_connection() as conn:
            conn.execute("INSERT INTO sessions (id, user_id) VALUES (?, ?)", (session_id, user_id))
            conn.commit()
        return session_id

    def get_session_owner(self, session_id: str) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT user_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def set_session_summary(self, session_id: str, summary: str) -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute("UPDATE sessions SET summary = ? WHERE id = ?", (summary, session_id))
            conn.commit()

    def close_session(self, session_id: str, status: str = "lead_collected") -> None:
        with self._lock, self._get_connection() as conn:
            conn.execute("UPDATE sessions SET status = ? WHERE id = ?", (status, session_id))
            conn.commit()

    # ==================== MESSAGES ====================

    def add_message(self, session_id: str, role: str, content: str, latency_ms: Optional[int] = None) -> int:
        with self._lock, self._get_connection() as conn:
            cursor = conn.execute(
                "INSERT INTO messages (session_id, role, content, latency_ms) VALUES (?, ?, ?, ?)",
                (session_id, role, content, latency_ms)
            )
            conn.commit()
            return cursor.lastrowid

    def get_history(self, session_id: str, limit: int = 10) -> list[dict]:
        """Возвращает последние N сообщений (для контекста LLM)"""
        with self._get_connection() as conn:
            rows = conn.execute("""
                                SELECT role, content
                                FROM messages
                                WHERE session_id = ?
                                ORDER BY id DESC LIMIT ?
                                """, (session_id, limit)).fetchall()
            # Разворачиваем, чтобы было от старых к новым
            return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def get_full_history(self, session_id: str) -> list[dict]:
        """Возвращает всю историю диалога (для выжимки)"""
        with self._get_connection() as conn:
            rows = conn.execute("""
                                SELECT role, content, latency_ms, created_at
                                FROM messages
                                WHERE session_id = ?
                                ORDER BY id ASC
                                """, (session_id,)).fetchall()
            return [dict(r) for r in rows]

    # ==================== LEADS ====================

    def save_lead(self, user_id: str, session_id: str, summary: str) -> None:
        with self._lock, self._get_connection() as conn:
            # 1. Сохраняем сам лид
            conn.execute(
                "INSERT INTO leads (user_id, session_id, summary) VALUES (?, ?, ?)",
                (user_id, session_id, summary)
            )
            # 2. Обновляем выжимку в сессии
            conn.execute(
                "UPDATE sessions SET summary = ?, status = 'lead_collected' WHERE id = ?",
                (summary, session_id)
            )
            conn.commit()

    def get_leads(self) -> list[dict]:
        """Для админ-панели менеджера"""
        with self._get_connection() as conn:
            rows = conn.execute("""
                                SELECT l.id,
                                       l.created_at,
                                       l.summary,
                                       u.fio,
                                       u.phone,
                                       u.company
                                FROM leads l
                                         JOIN users u ON u.id = l.user_id
                                ORDER BY l.created_at DESC
                                """).fetchall()
            return [dict(r) for r in rows]