import json
import logging
import re
from collections.abc import Iterable
from dataclasses import replace
from urllib.parse import unquote

from .lead import build_lead, merge_contacts
from .model_output import InvalidModelOutput, parse_object, required_text
from .models import Consultation, Contacts, DependencyTimeout, LLM, Retriever, Source, TurnInput, TurnResult
from .prompts import CONSULTANT, ROUTER


ROUTE_FIELDS = {
    "clarify": {"reply"},
    "consult": {"query"},
    "out_of_scope": set(),
    "start_lead": {"phone", "fio", "company"},
    "collect_lead": {"phone", "fio", "company"},
    "cancel_lead": set(),
}
CONSULTATION_FIELDS = {"status", "answer", "source_ids", "offer_contact"}
TEMPORARY_ERROR = "Возникла временная ошибка. Пожалуйста, попробуйте ещё раз."
OFFER = "Хотите, чтобы с вами связался специалист Energytool?"
ASK_CONTACT = "Напишите номер телефона. ФИО и название компании можно указать по желанию."
LEAD_READY = "Контакт получен."
BARE_YES = re.compile(r"(?:да|ага|угу|согласен|согласна)[.! ]*", re.IGNORECASE)
TOPIC_SWITCH = re.compile(r"\b(?:другой вопрос|сменим тему|перейд[её]м к|теперь (?:про|о|об))\b", re.IGNORECASE)
SOURCE_REFERENCE = re.compile(r"https?://|\b[\w-]+\.(?:md|txt|pdf|docx|xlsx|csv)\b")


class ConsultantEngine:
    def __init__(
        self, llm: LLM, retriever: Retriever, *, knowledge_rules: str = "",
        logger: logging.Logger | None = None,
    ) -> None:
        self.llm = llm
        self.retriever = retriever
        self.knowledge_rules = knowledge_rules
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[CONSULTANT]: ConsultantEngine initialized")

    def process(self, turn: TurnInput) -> TurnResult:
        self.logger.debug("[CONSULTANT]: ConsultantEngine.process")
        if not turn.text.strip():
            return TurnResult("Напишите, пожалуйста, чем я могу помочь.", turn.state)

        try:
            route = self._route(turn)
            action = route["action"]
            if action == "consult":
                return self._consult(turn, required_text(route["query"]))
            if action == "clarify":
                topic = route.get("need")
                current = turn.state.consultation
                if topic is not None or TOPIC_SWITCH.search(turn.text):
                    need = required_text(topic) if topic is not None else turn.text.strip()
                    current = Consultation(turn.text, need)
                return TurnResult(
                    _client_text(route["reply"]), replace(turn.state, consultation=current, lead_offered=False),
                )
            if action == "out_of_scope":
                return TurnResult(
                    f"Этот вопрос вне моей компетенции. Я консультирую по решениям Energytool. {OFFER}",
                    replace(turn.state, lead_offered=True),
                )
            if action == "cancel_lead":
                return TurnResult(
                    "Хорошо. Чем ещё могу помочь?",
                    replace(turn.state, draft=None, lead_offered=False),
                    lead_cancelled=True,
                )
            return self._collect(turn, route)
        except DependencyTimeout:
            raise
        except (ValueError, RuntimeError, OSError) as exc:
            self.logger.warning("[CONSULTANT]: Turn failed (%s)", type(exc).__name__)
            return TurnResult(TEMPORARY_ERROR, turn.state, failed=True)

    def _route(self, turn: TurnInput) -> dict[str, object]:

        self.logger.debug("[CONSULTANT]: ConsultantEngine._route")
        if turn.state.lead_offered and BARE_YES.fullmatch(turn.text.strip()):
            return dict(action="start_lead", phone=None, fio=None, company=None)
        payload = {
            "message": turn.text,
            "contact_offered": turn.state.lead_offered,
            "collecting_contact": turn.state.draft is not None,
        }
        route = parse_object(self.llm.generate(ROUTER, json.dumps(payload, ensure_ascii=False), list(turn.history)))
        action = required_text(route.get("action"))
        fields = route.keys() - {"action"}
        if action == "clarify":
            fields -= {"need"}
        if action not in ROUTE_FIELDS or fields != ROUTE_FIELDS[action]:
            raise InvalidModelOutput("invalid_route")
        if action == "collect_lead" and turn.state.draft is None:
            raise InvalidModelOutput("missing_contact_draft")
        if action == "start_lead" and not turn.state.lead_offered and BARE_YES.fullmatch(turn.text.strip()):
            raise InvalidModelOutput("unexpected_contact_assent")
        route["action"] = action
        return route

    def _consult(self, turn: TurnInput, query: str) -> TurnResult:
        self.logger.debug("[CONSULTANT]: ConsultantEngine._consult")
        chunks, _ = self.retriever.retrieve(query)
        state = replace(turn.state, consultation=Consultation(turn.text, query), lead_offered=False)
        if not chunks:
            return TurnResult(
                f"В базе Energytool нет сведений, чтобы ответить на этот вопрос. {OFFER}",
                replace(state, lead_offered=True),
                search_used=True,
            )

        payload = {
            "question": turn.text,
            "search_query": query,
            "rules": self.knowledge_rules,
            "chunks": [{"id": str(chunk["id"]), "text": chunk["text"]} for chunk in chunks],
        }
        result = parse_object(
            self.llm.generate(CONSULTANT, json.dumps(payload, ensure_ascii=False), list(turn.history))
        )
        if result.keys() != CONSULTATION_FIELDS:
            raise InvalidModelOutput("invalid_consultation_fields")
        status = required_text(result["status"])
        if status not in {"answered", "clarify", "unavailable"}:
            raise InvalidModelOutput("invalid_consultation_status")
        answer = _client_text(result["answer"], (chunk["source"] for chunk in chunks))

        ids = result["source_ids"]
        offer = result["offer_contact"]
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids) or type(offer) is not bool:
            raise InvalidModelOutput("invalid_consultation_metadata")
        known = {
            str(chunk["id"]): Source(chunk["id"], chunk["source"], chunk.get("title"), chunk.get("section"))
            for chunk in chunks
        }
        sources = tuple(known[item] for item in dict.fromkeys(ids) if item in known)
        excerpts = {str(chunk["id"]): chunk["text"] for chunk in chunks}
        sources = tuple(replace(source, excerpt=excerpts[str(source.chunk_id)]) for source in sources)
        if status == "answered":
            if not sources:
                raise InvalidModelOutput("answer_without_sources")
            state = replace(state, consultation=Consultation(turn.text, query, answer))
        if status == "unavailable" or (status == "answered" and offer):
            answer = f"{answer} {OFFER}"
            state = replace(state, lead_offered=True)
        return TurnResult(answer, state, sources, search_used=True, candidates=tuple(known.values()))

    def _collect(self, turn: TurnInput, route: dict[str, object]) -> TurnResult:
        self.logger.debug("[CONSULTANT]: ConsultantEngine._collect")
        contacts = merge_contacts(route, turn.text, turn.state.draft or Contacts())
        if contacts.phone is None:
            text = ASK_CONTACT if route["phone"] is None else "Проверьте номер телефона и напишите его ещё раз."
            return TurnResult(text, replace(turn.state, draft=contacts, lead_offered=False))
        card = build_lead(self.llm, turn, contacts, self.logger)
        return TurnResult(LEAD_READY, replace(turn.state, draft=None, lead_offered=False), lead=card)


def _client_text(value: object, sources: Iterable[str] = ()) -> str:
    answer = required_text(value)
    decoded = unquote(answer).casefold()
    if SOURCE_REFERENCE.search(decoded) or any("/" in source and source.casefold() in decoded for source in sources):
        raise InvalidModelOutput("source_in_client_text")
    return answer
