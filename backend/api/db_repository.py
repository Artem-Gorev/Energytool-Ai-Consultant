import logging
import json
import sqlite3
import uuid
import threading
from typing import Optional
from contextlib import closing, contextmanager
from dataclasses import asdict, replace

from backend.agent.models import Consultation, Contacts, DialogState, LeadCard, RequestConflict, Source, TurnResult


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

            cursor.execute(
                "CREATE TABLE IF NOT EXISTS users ( "
                "    id TEXT PRIMARY KEY, "
                "    client_token TEXT UNIQUE NOT NULL, "
                "    fio TEXT, "
                "    phone TEXT, "
                "    company TEXT, "
                "    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP "
                ")",
            )

            cursor.execute(
                "CREATE TABLE IF NOT EXISTS sessions ( "
                "    id TEXT PRIMARY KEY, "
                "    user_id TEXT NOT NULL, "
                "    summary TEXT, "
                "    status TEXT DEFAULT 'active', "
                "    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
                "    FOREIGN KEY ( user_id ) REFERENCES users ( id ) "
                ")",
            )

            cursor.execute(
                "CREATE TABLE IF NOT EXISTS messages ( "
                "    id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "    session_id TEXT NOT NULL, "
                "    role TEXT NOT NULL, "
                "    content TEXT NOT NULL, "
                "    latency_ms INTEGER, "
                "    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
                "    FOREIGN KEY ( session_id ) REFERENCES sessions ( id ) "
                ")",
            )

            cursor.execute(
                "CREATE TABLE IF NOT EXISTS leads ( "
                "    id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "    user_id TEXT NOT NULL, "
                "    session_id TEXT NOT NULL, "
                "    summary TEXT, "
                "    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
                "    FOREIGN KEY ( user_id ) REFERENCES users ( id ), "
                "    FOREIGN KEY ( session_id ) REFERENCES sessions ( id ) "
                ")",
            )
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS dialog_states ( "
                "    session_id TEXT PRIMARY KEY REFERENCES sessions(id), "
                "    state_json TEXT NOT NULL "
                ")",
            )
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS lead_contacts ( "
                "    lead_id INTEGER PRIMARY KEY REFERENCES leads(id), "
                "    fio TEXT, "
                "    phone TEXT, "
                "    company TEXT "
                ")",
            )
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS chat_conversations ("
                "user_id TEXT REFERENCES users(id), conversation_id TEXT, "
                "session_id TEXT NOT NULL REFERENCES sessions(id), PRIMARY KEY (user_id, conversation_id))",
            )
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS chat_turns ("
                "message_id INTEGER PRIMARY KEY REFERENCES messages(id), "
                "user_id TEXT NOT NULL REFERENCES users(id), request_id TEXT, response TEXT NOT NULL, "
                "UNIQUE (user_id, request_id))",
            )
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS lead_cancellations ("
                "session_id TEXT REFERENCES sessions(id), request_id TEXT, "
                "PRIMARY KEY (session_id, request_id))",
            )
            cursor.execute("CREATE INDEX IF NOT EXISTS messages_session_idx ON messages(session_id, id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS leads_session_idx ON leads(session_id, id)")

    def get_or_create_user(self, client_token: str) -> str:
        self.logger.debug("[DB]: DBRepository.get_or_create_user")
        with self._lock, self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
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

            conn.execute(
                "UPDATE users "
                "SET fio     = COALESCE(?, fio), "
                "phone   = COALESCE(?, phone), "
                "company = COALESCE(?, company) "
                "WHERE id = ?",
                (data.get("fio"), data.get("phone"), data.get("company"), user_id),
            )
            conn.commit()

    def create_session(self, user_id: str, conversation_id: str | None = None) -> str:
        self.logger.debug("[DB]: DBRepository.create_session")
        session_id = str(uuid.uuid4())
        with self._lock, self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conversation_id is not None:
                prior = conn.execute(
                    "SELECT session_id FROM chat_conversations WHERE user_id = ? AND conversation_id = ?",
                    (user_id, conversation_id),
                ).fetchone()
                if prior:
                    return prior["session_id"]
            conn.execute("INSERT INTO sessions (id, user_id) VALUES (?, ?)", (session_id, user_id))
            if conversation_id is not None:
                conn.execute(
                    "INSERT INTO chat_conversations VALUES (?, ?, ?)", (user_id, conversation_id, session_id),
                )
        return session_id

    def get_session_owner(self, session_id: str) -> Optional[dict]:
        self.logger.debug("[DB]: DBRepository.get_session_owner")
        with self._get_connection() as conn:
            row = conn.execute("SELECT user_id, status FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def owned_session(self, client_token: str, session_id: str) -> str:
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT s.user_id, s.status FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.id = ? AND u.client_token = ?", (session_id, client_token),
            ).fetchone()
        if row is None or row["status"] == "deleted":
            raise LookupError("Session not found")
        return row["user_id"]

    def delete_session(self, client_token: str, session_id: str) -> None:
        with self._lock, self._get_connection() as conn:
            updated = conn.execute(
                "UPDATE sessions SET status = 'deleted' WHERE id = ? "
                "AND user_id = (SELECT id FROM users WHERE client_token = ?)", (session_id, client_token),
            ).rowcount
            if not updated:
                raise LookupError("Session not found")

    def require_active(self, conn, session_id: str, user_id: str) -> None:
        row = conn.execute(
            "SELECT status FROM sessions WHERE id = ? AND user_id = ?", (session_id, user_id),
        ).fetchone()
        if row is None or row["status"] == "deleted":
            raise LookupError("Session not found")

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
            rows = conn.execute(
                "SELECT role, content "
                "FROM messages "
                "WHERE session_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()

            return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def get_full_history(self, session_id: str) -> list[dict]:
        self.logger.debug("[DB]: DBRepository.get_full_history")
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT role, content, latency_ms, created_at "
                "FROM messages "
                "WHERE session_id = ? "
                "ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_dialog_state(self, session_id: str) -> DialogState:
        self.logger.debug("[DB]: DBRepository.get_dialog_state")
        with self._get_connection() as conn:
            return self._dialog_state(conn, session_id)

    def _dialog_state(self, conn, session_id: str) -> DialogState:
        row = conn.execute("SELECT state_json FROM dialog_states WHERE session_id = ?", (session_id,)).fetchone()
        if row is None:
            return DialogState()
        data = json.loads(row["state_json"])
        return DialogState(
            lead_offered=data["lead_offered"],
            draft=Contacts(**data["draft"]) if data["draft"] is not None else None,
            consultation=Consultation(**data["consultation"]) if data["consultation"] is not None else None,
        )

    def _save_state(self, conn, session_id: str, state: DialogState) -> None:
        conn.execute(
            "INSERT INTO dialog_states (session_id, state_json) VALUES (?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET state_json = excluded.state_json",
            (session_id, json.dumps(asdict(state), ensure_ascii=False)),
        )

    def get_chat_response(
        self, user_id: str, request_id: str | None, *, text: str | None = None,
        session_id: str | None = None, conversation_id: str | None = None,
    ) -> dict | None:
        if request_id is None:
            return None
        with self._get_connection() as conn:
            return self._chat_response(conn, user_id, request_id, text, session_id, conversation_id)

    def _chat_response(
        self, conn, user_id: str, request_id: str | None, text: str | None, session_id: str | None,
        conversation_id: str | None = None,
    ) -> dict | None:
        if request_id is None:
            return None
        row = conn.execute(
            "SELECT t.response, m.session_id, "
            "(SELECT content FROM messages WHERE session_id = m.session_id AND id < m.id AND role = 'user' "
            "ORDER BY id DESC LIMIT 1) AS user_text "
            "FROM chat_turns t JOIN messages m ON m.id = t.message_id WHERE t.user_id = ? AND t.request_id = ?",
            (user_id, request_id),
        ).fetchone()
        if row is None:
            return None
        if conversation_id is not None:
            conversation = conn.execute(
                "SELECT session_id FROM chat_conversations WHERE user_id = ? AND conversation_id = ?",
                (user_id, conversation_id),
            ).fetchone()
            if conversation is None or conversation["session_id"] != row["session_id"]:
                raise RequestConflict("request_id_conflict")
        if (
            (session_id is not None and session_id != row["session_id"])
            or (text is not None and text != row["user_text"])
        ):
            raise RequestConflict("request_id_conflict")
        self.require_active(conn, row["session_id"], user_id)
        return json.loads(row["response"])

    def _lead_id(self, conn, session_id: str) -> str | None:
        row = conn.execute("SELECT id FROM leads WHERE session_id = ? ORDER BY id LIMIT 1", (session_id,)).fetchone()
        return str(row["id"]) if row else None

    def get_lead_id(self, session_id: str) -> str | None:
        with self._get_connection() as conn:
            return self._lead_id(conn, session_id)

    def _save_contact_lead(self, conn, user_id: str, card: LeadCard) -> str:
        contacts = card.contacts
        summary = json.dumps(asdict(card.summary), ensure_ascii=False)
        conn.execute(
            "UPDATE users SET fio = COALESCE(?, fio), phone = COALESCE(?, phone), "
            "company = COALESCE(?, company) WHERE id = ?",
            (contacts.fio, contacts.phone, contacts.company, user_id),
        )
        lead_id = conn.execute(
            "INSERT INTO leads (user_id, session_id, summary) VALUES (?, ?, ?)", (user_id, card.session_id, summary),
        ).lastrowid
        conn.execute(
            "INSERT INTO lead_contacts (lead_id, fio, phone, company) VALUES (?, ?, ?, ?)",
            (lead_id, contacts.fio, contacts.phone, contacts.company),
        )
        conn.execute(
            "UPDATE sessions SET summary = ?, status = 'lead_collected' WHERE id = ?", (summary, card.session_id),
        )
        return str(lead_id)

    def _source_data(self, source: Source) -> dict:
        data = {"title": source.title or source.document, "section": source.section}
        if source.excerpt:
            data["excerpt"] = source.excerpt[:800]
        return data

    def save_turn(
        self, session_id: str, user_id: str, text: str, result: TurnResult, latency_ms: int,
        request_id: str | None = None,
    ) -> dict:
        self.logger.debug("[DB]: DBRepository.save_turn")
        with self._lock, self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self.require_active(conn, session_id, user_id)
            prior = self._chat_response(conn, user_id, request_id, text, session_id)
            if prior is not None:
                return prior
            lead_id = self._lead_id(conn, session_id)
            if result.lead is not None:
                lead_id = lead_id or self._save_contact_lead(conn, user_id, result.lead)
            state = replace(result.state, draft=None, lead_offered=False) if lead_id else result.state
            self._save_state(conn, session_id, state)
            conn.execute(
                "INSERT INTO messages (session_id, role, content) VALUES (?, 'user', ?)", (session_id, text),
            )
            message_id = conn.execute(
                "INSERT INTO messages (session_id, role, content, latency_ms) VALUES (?, 'assistant', ?, ?)",
                (session_id, result.text, latency_ms),
            ).lastrowid
            response = {
                "session_id": session_id, "message_id": str(message_id), "answer": result.text,
                "debug": {
                    "processing_ms": latency_ms, "search": "used" if result.search_used else "not_used",
                    "sources": [self._source_data(source) for source in result.sources],
                    "candidates": [self._source_data(source) for source in result.candidates],
                },
            }
            if lead_id and (result.lead or result.state.draft):
                response["action"] = {"type": "lead_created", "lead_id": lead_id}
            elif result.lead_cancelled:
                response["action"] = {"type": "lead_cancelled"}
            elif state.draft is not None:
                response["action"] = {"type": "open_lead_form"}
            elif state.lead_offered:
                response["action"] = {"type": "offer_lead"}
            conn.execute(
                "INSERT INTO chat_turns VALUES (?, ?, ?, ?)",
                (message_id, user_id, request_id, json.dumps(response, ensure_ascii=False)),
            )
            return response

    def resolve_lead(
        self, user_id: str, session_id: str, request_id: str, card: LeadCard | None,
    ) -> dict:
        with self._lock, self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self.require_active(conn, session_id, user_id)
            lead_id = self._lead_id(conn, session_id)
            if lead_id:
                return {"status": "created", "lead_id": lead_id}
            if card is None:
                inserted = conn.execute(
                    "INSERT OR IGNORE INTO lead_cancellations VALUES (?, ?)", (session_id, request_id),
                ).rowcount
                if not inserted:
                    return {"status": "cancelled"}
            state = self._dialog_state(conn, session_id)
            if state.draft is None:
                raise ValueError("lead_not_requested")
            if card is None:
                answer = "Продолжаем без заявки. Можете задать следующий вопрос."
                response = {"status": "cancelled"}
            else:
                answer = "Заявка оформлена."
                response = {"status": "created", "lead_id": self._save_contact_lead(conn, user_id, card)}
            self._save_state(conn, session_id, replace(state, draft=None, lead_offered=False))
            conn.execute(
                "INSERT INTO messages (session_id, role, content) VALUES (?, 'assistant', ?)", (session_id, answer),
            )
            return response

    def list_sessions(self, client_token: str | None = None) -> list[dict]:
        query = (
            "SELECT s.id, s.created_at, "
            "COALESCE((SELECT MAX(created_at) FROM messages WHERE session_id = s.id), s.created_at) AS updated_at, "
            "(SELECT MIN(id) FROM leads WHERE session_id = s.id) AS lead_id, "
            "(SELECT content FROM messages WHERE session_id = s.id AND role = 'user' ORDER BY id LIMIT 1) AS title "
            "FROM sessions s "
        )
        params = ()
        if client_token is not None:
            query += (
                "JOIN users u ON u.id = s.user_id WHERE u.client_token = ? AND s.status IS NOT 'deleted' "
                "AND EXISTS (SELECT 1 FROM messages WHERE session_id = s.id) "
            )
            params = (client_token,)
        with self._get_connection() as conn:
            rows = conn.execute(query + "ORDER BY updated_at DESC, s.rowid DESC", params)
            return [dict(row) for row in rows]

    def chat_messages(self, session_id: str | None = None) -> list[dict]:
        query = (
            "SELECT m.session_id, m.id, m.role, m.content AS text, m.created_at, t.response "
            "FROM messages m LEFT JOIN chat_turns t ON t.message_id = m.id "
        )
        params = ()
        if session_id is not None:
            query += "WHERE m.session_id = ? "
            params = (session_id,)
        with self._get_connection() as conn:
            rows = conn.execute(query + "ORDER BY m.id", params)
            return [dict(row) for row in rows]

    def save_lead(self, user_id: str, session_id: str, summary: str) -> None:
        self.logger.debug("[DB]: DBRepository.save_lead")
        with self._lock, self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self.require_active(conn, session_id, user_id)
            if self._lead_id(conn, session_id):
                return
            conn.execute(
                "INSERT INTO leads (user_id, session_id, summary) VALUES (?, ?, ?)",
                (user_id, session_id, summary)
            )

            conn.execute(
                "UPDATE sessions SET summary = ?, status = 'lead_collected' WHERE id = ?",
                (summary, session_id)
            )

    def get_leads(self, *, include_session: bool = False) -> list[dict]:
        self.logger.debug("[DB]: DBRepository.get_leads")
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT l.id, l.session_id, "
                "l.created_at, "
                "l.summary, "
                "CASE WHEN c.lead_id IS NULL THEN u.fio ELSE c.fio END AS fio, "
                "CASE WHEN c.lead_id IS NULL THEN u.phone ELSE c.phone END AS phone, "
                "CASE WHEN c.lead_id IS NULL THEN u.company ELSE c.company END AS company "
                "FROM leads l "
                "JOIN users u ON u.id = l.user_id "
                "LEFT JOIN lead_contacts c ON c.lead_id = l.id "
                "ORDER BY l.created_at DESC",
            ).fetchall()
            leads = [dict(row) for row in rows]
            if not include_session:
                for lead in leads:
                    lead.pop("session_id")
            return leads
