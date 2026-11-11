import sqlite3
import json
import uuid
from datetime import datetime
from typing import List, Dict, Optional
import threading

class DBRepository:
    def __init__(self, db_path: str = "energy_bot.db"):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self):
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        # Включаем поддержку внешних ключей в SQLite (по умолчанию выключена)
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")

            # 1. Пользователи (по client_token из браузера)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    client_token TEXT UNIQUE NOT NULL,
                    fio TEXT,
                    phone TEXT,
                    company TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # 2. Сессии (диалоги) - привязаны к пользователю
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT DEFAULT 'active',
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            """)

            # 3. Сообщения (история диалога)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                )
            """)

            # 4. Заявки (лиды)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    summary TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id),
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                )
            """)

            # 5. Логи отладки
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS debug_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    message_id INTEGER,
                    latency_ms INTEGER,
                    chunks_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                )
            """)
            conn.commit()

    # --- УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ ---

    def get_or_create_user(self, client_token: str) -> str:
        """Ищет пользователя по токену браузера. Если нет — создает нового."""
        with self._lock, self._get_connection() as conn:
            cursor = conn.execute("SELECT id FROM users WHERE client_token = ?", (client_token,))
            row = cursor.fetchone()
            if row:
                return row["id"]

            user_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO users (id, client_token) VALUES (?, ?)",
                (user_id, client_token)
            )
            conn.commit()
            return user_id

    # --- УПРАВЛЕНИЕ СЕССИЯМИ ---

    def create_session(self, user_id: str) -> str:
        """Создает новый диалог для конкретного пользователя"""
        session_id = str(uuid.uuid4())
        with self._lock, self._get_connection() as conn:
            conn.execute(
                "INSERT INTO sessions (id, user_id) VALUES (?, ?)",
                (session_id, user_id)
            )
            conn.commit()
        return session_id

    def get_history(self, session_id: str, limit: int = 10) -> List[Dict]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit)
            )
            rows = cursor.fetchall()
            return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def add_message(self, session_id: str, role: str, content: str) -> int:
        with self._lock, self._get_connection() as conn:
            cursor = conn.execute(
                "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
                (session_id, role, content)
            )
            conn.commit()
            return cursor.lastrowid

    # --- СБОР ЗАЯВОК ---

    def save_lead_and_update_user(self, user_id: str, session_id: str, lead_data: Dict):
        """
        Сохраняет заявку и обновляет карточку пользователя.
        Это позволяет менеджеру видеть, что Иван Иванов оставил заявку
        в сессии 123, но при этом у него была еще сессия 456.
        """
        with self._lock, self._get_connection() as conn:
            # 1. Обновляем данные пользователя (ФИО, телефон, компания)
            conn.execute("""
                UPDATE users 
                SET fio = COALESCE(?, fio), 
                    phone = COALESCE(?, phone), 
                    company = COALESCE(?, company)
                WHERE id = ?
            """, (
                lead_data.get("fio"),
                lead_data.get("phone"),
                lead_data.get("company"),
                user_id
            ))

            # 2. Создаем заявку
            conn.execute("""
                INSERT INTO leads (user_id, session_id, summary)
                VALUES (?, ?, ?)
            """, (user_id, session_id, lead_data.get("summary")))

            # 3. Меняем статус сессии
            conn.execute("UPDATE sessions SET status = 'lead_collected' WHERE id = ?", (session_id,))
            conn.commit()

    # --- МЕТОДЫ ДЛЯ АДМИНКИ / ОТЛАДКИ ---

    def get_user_profile(self, user_id: str) -> Dict:
        """Возвращает полный профиль пользователя со всеми его сессиями и заявками"""
        with self._get_connection() as conn:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            sessions = conn.execute("SELECT * FROM sessions WHERE user_id = ?", (user_id,)).fetchall()
            leads = conn.execute("SELECT * FROM leads WHERE user_id = ?", (user_id,)).fetchall()

            return {
                "user": dict(user) if user else None,
                "sessions": [dict(s) for s in sessions],
                "leads": [dict(l) for l in leads]
            }