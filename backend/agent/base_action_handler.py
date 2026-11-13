# ============================================================
# core/base.py
# ============================================================
from abc import ABC, abstractmethod
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from agent.orchestrator import CommandDispatcher
    from api.llm_client import LLMClient
    from rag.rag import RAGService
    from api.kwl_db_repository import KnwDBRepo


class BaseActionHandler(ABC):
    _HANDLERS: dict[str, type["BaseActionHandler"]] = {}

    def __init__(self, orchestrator: "Orchestrator") -> None:
        self.orchestrator = orchestrator
        self.logger = orchestrator.logger

    @classmethod
    def register(cls, action: str):
        """Декоратор для регистрации класса-обработчика"""
        def decorator(handler_cls: type["BaseActionHandler"]):
            cls._HANDLERS[action] = handler_cls
            return handler_cls
        return decorator

    @classmethod
    def create(cls, action: str, orchestrator: "Orchestrator") -> Optional["BaseActionHandler"]:
        """Фабрика: возвращает экземпляр нужного хэндлера по action"""
        handler_cls = cls._HANDLERS.get(action)
        if handler_cls:
            return handler_cls(orchestrator)
        return None

    # Удобные шорткаты для доступа к сервисам через оркестратор
    @property
    def llm(self) -> "LLMClient":
        return self.orchestrator.llm_client

    @property
    def rag(self) -> "RAGService":
        return self.orchestrator.rag_service

    @property
    def repo(self) -> "DBRepository":
        return self.orchestrator.repo

    @abstractmethod
    def run(self) -> str:
        """Основная логика обработчика. Возвращает ответ пользователю."""
        pass