import logging
import json
import sqlite3
import uuid
import threading
from typing import Optional
from contextlib import closing, contextmanager
from dataclasses import asdict

from backend.agent.models import Consultation, Contacts, DialogState, TurnResult


class DBRepository:
    def __init__(self, db_path: str, logger: logging.Logger | None = None) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[DB]: DBRepository.__init__")
        self.db_path = db_path

        self._lock = threading.Lock()
        self._init_db()

    @contextmanager
    def _get_connection(self):
        self.logger.debug("[DB]: DBRepository._get_connection")
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn

    def _init_db(self) -> None:
        self.logger.debug("[DB]: DBRepository._init_db")
        with self._lock, self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")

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
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS dialog_states (
                    session_id TEXT PRIMARY KEY REFERENCES sessions(id),
                    state_json TEXT NOT NULL
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS lead_contacts (
                    lead_id INTEGER PRIMARY KEY REFERENCES leads(id),
                    fio TEXT,
                    phone TEXT,
                    company TEXT
                )
            """)

    def get_or_create_user(self, client_token: str) -> str:
        self.logger.debug("[DB]: DBRepository.get_or_create_user")
        with self._lock, self._get_connection() as conn:
            row = conn.execute("SELECT id FROM users WHERE client_token = ?", (client_token,)).fetchone()
            if row:
                return row["id"]

            user_id = str(uuid.uuid4())
            conn.execute("INSERT INTO users (id, client_token) VALUES (?, ?)", (user_id, client_token))
            conn.commit()
            return user_id

    def get_user(self, user_id: str) -> Optional[dict]:
        self.logger.debug("[DB]: DBRepository.get_user")
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def update_user_data(self, user_id: str, data: dict) -> None:
        self.logger.debug("[DB]: DBRepository.update_user_data")
        with self._lock, self._get_connection() as conn:

            conn.execute("""
                         UPDATE users
                         SET fio     = COALESCE(?, fio),
                             phone   = COALESCE(?, phone),
                             company = COALESCE(?, company)
                         WHERE id = ?
                         """, (data.get("fio"), data.get("phone"), data.get("company"), user_id))
            conn.commit()

    def create_session(self, user_id: str) -> str:
        self.logger.debug("[DB]: DBRepository.create_session")
        session_id = str(uuid.uuid4())
        with self._lock, self._get_connection() as conn:
            conn.execute("INSERT INTO sessions (id, user_id) VALUES (?, ?)", (session_id, user_id))
            conn.commit()
        return session_id

    def get_session_owner(self, session_id: str) -> Optional[dict]:
        self.logger.debug("[DB]: DBRepository.get_session_owner")
        with self._get_connection() as conn:
            row = conn.execute("SELECT user_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def set_session_summary(self, session_id: str, summary: str) -> None:
        self.logger.debug("[DB]: DBRepository.set_session_summary")
        with self._lock, self._get_connection() as conn:
            conn.execute("UPDATE sessions SET summary = ? WHERE id = ?", (summary, session_id))
            conn.commit()

    def close_session(self, session_id: str, status: str = "lead_collected") -> None:
        self.logger.debug("[DB]: DBRepository.close_session")
        with self._lock, self._get_connection() as conn:
            conn.execute("UPDATE sessions SET status = ? WHERE id = ?", (status, session_id))
            conn.commit()

    def add_message(self, session_id: str, role: str, content: str, latency_ms: Optional[int] = None) -> int:
        self.logger.debug("[DB]: DBRepository.add_message")
        with self._lock, self._get_connection() as conn:
            cursor = conn.execute(
                "INSERT INTO messages (session_id, role, content, latency_ms) VALUES (?, ?, ?, ?)",
                (session_id, role, content, latency_ms)
            )
            conn.commit()
            return cursor.lastrowid

    def get_history(self, session_id: str, limit: int = 10) -> list[dict]:
        self.logger.debug("[DB]: DBRepository.get_history")
        with self._get_connection() as conn:
            rows = conn.execute("""
                                SELECT role, content
                                FROM messages
                                WHERE session_id = ?
                                ORDER BY id DESC LIMIT ?
                                """, (session_id, limit)).fetchall()

            return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def get_full_history(self, session_id: str) -> list[dict]:
        self.logger.debug("[DB]: DBRepository.get_full_history")
        with self._get_connection() as conn:
            rows = conn.execute("""
                                SELECT role, content, latency_ms, created_at
                                FROM messages
                                WHERE session_id = ?
                                ORDER BY id ASC
                                """, (session_id,)).fetchall()
            return [dict(r) for r in rows]

    def get_dialog_state(self, session_id: str) -> DialogState:
        self.logger.debug("[DB]: DBRepository.get_dialog_state")
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT state_json FROM dialog_states WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            return DialogState()
        data = json.loads(row["state_json"])
        return DialogState(
            lead_offered=data["lead_offered"],
            draft=Contacts(**data["draft"]) if data["draft"] is not None else None,
            consultation=Consultation(**data["consultation"]) if data["consultation"] is not None else None,
        )

    def save_turn(
        self, session_id: str, user_id: str, text: str, result: TurnResult, latency_ms: int,
    ) -> None:
        self.logger.debug("[DB]: DBRepository.save_turn")
        with self._lock, self._get_connection() as conn:
            conn.executemany(
                "INSERT INTO messages (session_id, role, content, latency_ms) VALUES (?, ?, ?, ?)",
                [(session_id, "user", text, None), (session_id, "assistant", result.text, latency_ms)],
            )
            conn.execute(
                """INSERT INTO dialog_states (session_id, state_json) VALUES (?, ?)
                   ON CONFLICT(session_id) DO UPDATE SET state_json = excluded.state_json""",
                (session_id, json.dumps(asdict(result.state), ensure_ascii=False)),
            )
            if result.lead is not None:
                contacts = result.lead.contacts
                summary = json.dumps(asdict(result.lead.summary), ensure_ascii=False)
                conn.execute(
                    """UPDATE users SET fio = COALESCE(?, fio), phone = COALESCE(?, phone),
                                        company = COALESCE(?, company) WHERE id = ?""",
                    (contacts.fio, contacts.phone, contacts.company, user_id),
                )
                lead_id = conn.execute(
                    "INSERT INTO leads (user_id, session_id, summary) VALUES (?, ?, ?)",
                    (user_id, session_id, summary),
                ).lastrowid
                conn.execute(
                    "INSERT INTO lead_contacts (lead_id, fio, phone, company) VALUES (?, ?, ?, ?)",
                    (lead_id, contacts.fio, contacts.phone, contacts.company),
                )
                conn.execute(
                    "UPDATE sessions SET summary = ?, status = 'lead_collected' WHERE id = ?",
                    (summary, session_id),
                )

    def save_lead(self, user_id: str, session_id: str, summary: str) -> None:
        self.logger.debug("[DB]: DBRepository.save_lead")
        with self._lock, self._get_connection() as conn:

            conn.execute(
                "INSERT INTO leads (user_id, session_id, summary) VALUES (?, ?, ?)",
                (user_id, session_id, summary)
            )

            conn.execute(
                "UPDATE sessions SET summary = ?, status = 'lead_collected' WHERE id = ?",
                (summary, session_id)
            )
            conn.commit()

    def get_leads(self) -> list[dict]:
        self.logger.debug("[DB]: DBRepository.get_leads")
        with self._get_connection() as conn:
            rows = conn.execute("""
                                SELECT l.id,
                                       l.created_at,
                                       l.summary,
                                       CASE WHEN c.lead_id IS NULL THEN u.fio ELSE c.fio END AS fio,
                                       CASE WHEN c.lead_id IS NULL THEN u.phone ELSE c.phone END AS phone,
                                       CASE WHEN c.lead_id IS NULL THEN u.company ELSE c.company END AS company
                                FROM leads l
                                         JOIN users u ON u.id = l.user_id
                                         LEFT JOIN lead_contacts c ON c.lead_id = l.id
                                ORDER BY l.created_at DESC
                                """).fetchall()
            return [dict(r) for r in rows]
