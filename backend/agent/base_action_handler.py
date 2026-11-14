import logging


from abc import ABC, abstractmethod
from typing import Optional

from backend.agent.orchestrator import Orchestrator
from backend.api.llm_client import LLMClient
from backend.rag.rag import RAGService
from backend.api.db_repository import DBRepository


class BaseActionHandler(ABC):
    _HANDLERS: dict[str, type["BaseActionHandler"]] = {}

    def __init__(self, orchestrator: "Orchestrator", logger: logging.Logger | None = None) -> None:
        self.orchestrator = orchestrator
        self.logger = logger or orchestrator.logger
        self.logger.debug("[HANDLER]: BaseActionHandler initialized")

    @classmethod
    def register(cls, action: str):
        logging.getLogger(__name__).debug("[HANDLER]: BaseActionHandler.register")

        def decorator(handler_cls: type["BaseActionHandler"]):
            logging.getLogger(__name__).debug("[HANDLER]: decorator")
            cls._HANDLERS[action] = handler_cls
            return handler_cls
        return decorator

    @classmethod
    def create(cls, action: str, orchestrator: "Orchestrator") -> Optional["BaseActionHandler"]:
        logging.getLogger(__name__).debug("[HANDLER]: BaseActionHandler.create")
        handler_cls = cls._HANDLERS.get(action)
        if handler_cls:
            return handler_cls(orchestrator)
        return None

    @property
    def llm(self) -> "LLMClient":
        self.logger.debug("[HANDLER]: BaseActionHandler.llm")
        return self.orchestrator.llm_client

    @property
    def rag(self) -> "RAGService":
        self.logger.debug("[HANDLER]: BaseActionHandler.rag")
        return self.orchestrator.rag_service

    @property
    def repo(self) -> "DBRepository":
        self.logger.debug("[HANDLER]: BaseActionHandler.repo")
        return self.orchestrator.repo

    @abstractmethod
    def run(self) -> str:
        self.logger.debug("[HANDLER]: BaseActionHandler.run")
        pass
