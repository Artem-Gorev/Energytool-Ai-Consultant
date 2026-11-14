import logging
from threading import Lock
from time import perf_counter
from uuid import uuid4

from backend.agent.engine import ConsultantEngine
from backend.agent.models import TurnInput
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
        self.logger.debug("[ORCHESTRATOR]: Orchestrator.process_user_message")
        with self._locks[hash(session_id) % len(self._locks)]:
            owner = self.repo.get_session_owner(session_id)
            if owner is None or owner["user_id"] != user_id:
                raise LookupError("Session not found")
            turn = TurnInput(
                session_id=session_id,
                turn_id=str(uuid4()),
                text=user_text,
                history=tuple(self.repo.get_history(session_id, self.history_limit)),
                state=self.repo.get_dialog_state(session_id),
            )
            started = perf_counter()
            result = self.engine.process(turn)
            self.repo.save_turn(session_id, user_id, user_text, result, round((perf_counter() - started) * 1000))
            return result.text

    def reset_context(self, session_id: str, client_token: str | None = None) -> str:
        self.logger.debug("[ORCHESTRATOR]: Orchestrator.reset_context")
        owner = self.repo.get_session_owner(session_id)
        if owner is None:
            raise LookupError("Session not found")
        if client_token is not None and self.repo.get_user(owner["user_id"])["client_token"] != client_token:
            raise LookupError("Session not found")
        return self.repo.create_session(owner["user_id"])
