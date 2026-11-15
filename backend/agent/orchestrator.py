import logging
from dataclasses import replace
from threading import Lock
from time import perf_counter
from uuid import uuid4

from backend.agent.engine import ConsultantEngine
from backend.agent.lead import build_lead
from backend.agent.models import Contacts, DependencyError, TurnInput, TurnResult
from backend.api.db_repository import DBRepository


class Orchestrator:
    def __init__(self, engine: ConsultantEngine, repo: DBRepository, history_limit: int = 10, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[ORCHESTRATOR]: Orchestrator.__init__")
        self.engine = engine
        self.repo = repo
        self.history_limit = history_limit
        self._locks = tuple(Lock() for _ in range(64))

    def process_user_message(self, user_text: str, session_id: str, user_id: str) -> str:
        return self.chat_turn(user_text, session_id, user_id)["answer"]

    def chat_turn(self, user_text: str, session_id: str, user_id: str, request_id: str | None = None) -> dict:
        self.logger.debug("[ORCHESTRATOR]: Orchestrator.process_user_message")
        with self._locks[hash(session_id) % len(self._locks)]:
            owner = self.repo.get_session_owner(session_id)
            if owner is None or owner["user_id"] != user_id or owner["status"] == "deleted":
                raise LookupError("Session not found")
            prior = self.repo.get_chat_response(user_id, request_id)
            if prior is not None:
                return prior
            turn = TurnInput(
                session_id=session_id,
                turn_id=str(uuid4()),
                text=user_text,
                history=tuple(self.repo.get_history(session_id, self.history_limit)),
                state=self.repo.get_dialog_state(session_id),
            )
            started = perf_counter()
            if request_id is not None and user_text.strip().casefold() == "хочу оставить заявку":
                state = replace(turn.state, draft=turn.state.draft or Contacts(), lead_offered=False)
                result = TurnResult("Для заявки достаточно телефона. Имя и компанию можно не указывать.", state)
            else:
                result = self.engine.process(turn)
            if result.failed and request_id is not None:
                raise DependencyError("Consultant temporarily unavailable")
            return self.repo.save_turn(
                session_id, user_id, user_text, result, round((perf_counter() - started) * 1000), request_id,
            )

    def resolve_lead(
        self, session_id: str, user_id: str, request_id: str, contacts: Contacts | None,
    ) -> dict:
        with self._locks[hash(session_id) % len(self._locks)]:
            lead_id = self.repo.get_lead_id(session_id)
            if contacts is None or lead_id:
                return self.repo.resolve_lead(user_id, session_id, request_id, None)
            state = self.repo.get_dialog_state(session_id)
            if state.draft is None:
                raise ValueError("lead_not_requested")
            history = self.repo.get_history(session_id, self.history_limit)
            text = next((message["content"] for message in reversed(history) if message["role"] == "user"), "")
            turn = TurnInput(session_id, request_id, text, tuple(history), state)
            card = build_lead(self.engine.llm, turn, contacts, self.logger)
            return self.repo.resolve_lead(user_id, session_id, request_id, card)

    def reset_context(self, session_id: str, client_token: str | None = None) -> str:
        self.logger.debug("[ORCHESTRATOR]: Orchestrator.reset_context")
        owner = self.repo.get_session_owner(session_id)
        if owner is None or owner["status"] == "deleted":
            raise LookupError("Session not found")
        if client_token is not None and self.repo.get_user(owner["user_id"])["client_token"] != client_token:
            raise LookupError("Session not found")
        return self.repo.create_session(owner["user_id"])
