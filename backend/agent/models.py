from dataclasses import dataclass, field
from typing import Literal, NotRequired, Protocol, TypedDict


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class KnowledgeChunk(TypedDict):
    id: str | int
    text: str
    source: str
    title: NotRequired[str]
    section: NotRequired[str]


class DependencyError(RuntimeError):
    pass


class DependencyTimeout(DependencyError):
    pass


class RequestConflict(ValueError):
    pass


class LLM(Protocol):
    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        history: list[Message] | None = None,
    ) -> str: ...


class Retriever(Protocol):
    def retrieve(self, query: str) -> tuple[list[KnowledgeChunk], float]: ...


@dataclass(frozen=True)
class Contacts:
    phone: str | None = None
    fio: str | None = None
    company: str | None = None


@dataclass(frozen=True)
class Consultation:
    user_request: str
    search_query: str
    recommendation: str | None = None


@dataclass(frozen=True)
class DialogState:
    lead_offered: bool = False
    draft: Contacts | None = None
    consultation: Consultation | None = None


@dataclass(frozen=True)
class TurnInput:
    session_id: str
    turn_id: str
    text: str
    history: tuple[Message, ...] = ()
    state: DialogState = field(default_factory=DialogState)


@dataclass(frozen=True)
class Source:
    chunk_id: str | int
    document: str
    title: str | None = None
    section: str | None = None
    excerpt: str | None = None


@dataclass(frozen=True)
class LeadSummary:
    need: str
    details: tuple[str, ...]
    recommendations: tuple[str, ...]
    open_questions: tuple[str, ...]


@dataclass(frozen=True)
class LeadCard:
    id: str
    session_id: str
    contacts: Contacts
    summary: LeadSummary


@dataclass(frozen=True)
class TurnResult:
    text: str
    state: DialogState
    sources: tuple[Source, ...] = ()
    lead: LeadCard | None = None
    search_used: bool = False
    candidates: tuple[Source, ...] = ()
    failed: bool = False
    lead_cancelled: bool = False

    @property
    def word_count(self) -> int:
        return len(self.text.split())
