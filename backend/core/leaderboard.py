from __future__ import annotations

import logging
import json
import re
from collections.abc import Callable

from backend.agent.model_output import InvalidModelOutput, normalize_content
from backend.agent.models import Message
from backend.agent.prompts import ANSWER_COMPLETENESS, LEADERBOARD
from backend.core.proxy import EmptyCompletion, TruncatedCompletion
from backend.rag.retriever import HybridRetriever, expand_search_query

FOLLOW_UP = re.compile(
    r"^(?:а\s+)?(?:сколько\b|можно\b|как\b|что\b|какие?\b|таких?\b|да\b|нет\b)|"
    r"\b(?:это|этого|этой|такой|таких|сначала|пока)\b",
    re.IGNORECASE,
)
NEW_TOPIC = re.compile(r"^(?:а\s+)?(?:что такое|что значит|расшифруйте)\b", re.IGNORECASE)
RULES_NAME = re.compile(
    r"(?:^\s*#.*\b(?:rules|правила\s+(?:ответов|консультации))\b)|(?:^|[/ _-])(?:rules|правила)(?:[._ -]|$)", re.IGNORECASE)
SOURCE_REFERENCE = re.compile(
    r"\[[^\]\n]+\]\(https?://[^)\s]+\)|https?://[^\s<>]+|"
    r"\b[\w-]+(?:/[\w-]+)*\.(?:md|txt)\b",
    re.IGNORECASE,
)
CONTEXT_BUDGET = 11_500
SOLAR = re.compile(r"солнеч|\bсэс\b|панел", re.IGNORECASE)
PAYBACK = re.compile(r"окуп|за сколько\s+(?:лет\s+)?верн", re.IGNORECASE)
PAYBACK_HEADING = " / Как считается эффект"
PAYBACK_SOURCE = "23-solar.md"
TOPIC_SWITCH = re.compile(r"\b(?:другой вопрос|сменим тему|перейд[её]м к|теперь (?:про|о|об))\b", re.IGNORECASE)
PRODUCT_TOPICS = {
    "21-orem.md": re.compile(r"\bорэм\b|оптов\w+\s+рын", re.IGNORECASE),
    "22-askue.md": re.compile(r"\bаскуэ\b|платформ\w*\s+(?:уч[её]та|прибор)|автоматиз\w*\s+уч[её]т|автоматическ\w+\s+уч[её]т|(?:одном|личном|нашем|вашем)\s+кабинете", re.IGNORECASE),
    PAYBACK_SOURCE: SOLAR,
    "24-losses.md": re.compile(r"поиск\w*\s+(?:коммерческих\s+)?потер|искать\s+потер|находить\s+потер|сетев\w+ компан\w+.{0,100}потер", re.IGNORECASE),
    "25-meter-reading.md": re.compile(r"(?:распозна\w*|показани\w*).{0,50}(?:фото|снимк)|(?:фото|снимк).{0,50}(?:показани|сч[её]тчик)", re.IGNORECASE),
}
ASSESSMENT = re.compile(r"оценк|расч[её]т|\b(?:какие|что)\b.{0,60}\b(?:нужн\w*|понадоб\w*)", re.IGNORECASE)
LOSS_DATA = re.compile(r"архив|суточн|почасов|данн\w*\s+хватит|хватит\s+данн", re.IGNORECASE)
ASSESSMENT_SOURCE = "03-calculation-and-requests.md"
ASSESSMENT_HEADINGS = {
    "21-orem.md": "Для анализа затрат и выхода на оптовый рынок",
    "22-askue.md": "Для платформы учёта",
    PAYBACK_SOURCE: "Для солнечной станции",
    "24-losses.md": "Для поиска коммерческих потерь",
    "25-meter-reading.md": "Для распознавания показаний",
}
TOPIC_QUERIES = {
    "21-orem.md": "оптовый рынок электроэнергии",
    "22-askue.md": "облачная платформа учета",
    PAYBACK_SOURCE: "солнечная электростанция",
    "24-losses.md": "поиск коммерческих потерь",
    "25-meter-reading.md": "распознавание показаний по фотографии",
}
FACET_BOUNDARY = re.compile(
    r"(?<=[?;])\s+|[,;.!]\s+(?:а\s+)?(?=(?:можно|нужно|поддерживается|сколько|какие|как|есть ли|будет|что)\b)"
    r"|\s+и\s+(?=(?:можно|нужно|поддерживается|сколько|какие|как|есть ли|будет|что)\b)",
    re.IGNORECASE,
)


class LeaderboardConsultant:
    def __init__(
        self, retriever: HybridRetriever, generate: Callable[[list[dict]], str], top_k: int,
        *, full_answers: bool = True, focused_search: bool = True,
        logger: logging.Logger | None = None,
    ):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.__init__")
        self.retriever = retriever
        self.generate = generate
        self.top_k = max(8, min(12, top_k))
        self.rules = self._rules_context()
        self.full_answers = full_answers
        self.focused_search = focused_search
        self.payback_sections = [
            doc for doc in retriever.chunks
            if doc["source"].split("/")[-1] == PAYBACK_SOURCE and doc["heading"].endswith(PAYBACK_HEADING)
        ]
        self.assessment_sections = {
            topic: [
                doc for doc in retriever.chunks
                if doc["source"].endswith(ASSESSMENT_SOURCE)
                and doc["heading"].endswith(" / " + heading)
            ]
            for topic, heading in ASSESSMENT_HEADINGS.items()
        }

    def _topic(self, text: str) -> str | None:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant._topic")
        topics = [source for source, pattern in PRODUCT_TOPICS.items() if pattern.search(text)]
        return topics[0] if len(topics) == 1 else None

    def _context_documents(self, messages: list[Message], documents: list[dict]) -> list[dict]:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant._context_documents")
        if not self.full_answers:
            return documents
        latest = messages[-1]["content"]
        previous_users = [msg["content"] for msg in messages[:-1] if msg["role"] == "user"]
        previous = previous_users[-1] if previous_users else ""
        topic = self._topic(latest)
        if self.focused_search and topic is None and not (TOPIC_SWITCH.search(latest) or NEW_TOPIC.match(latest)):
            topic = next((value for text in reversed(previous_users) if (value := self._topic(text))), None)
        required_sections = []
        if PAYBACK.search(latest):
            relevant = documents and documents[0]["source"].split("/")[-1] == PAYBACK_SOURCE
            solar = topic == PAYBACK_SOURCE if self.focused_search else (
                SOLAR.search(latest) or (relevant and SOLAR.search(previous))
            )
            if solar:
                required_sections.extend(self.payback_sections)
        if self.focused_search and (
            ASSESSMENT.search(latest) or (topic == "24-losses.md" and LOSS_DATA.search(latest))
        ):
            required_sections.extend(self.assessment_sections.get(topic, []))
        known = {doc["doc_id"] for doc in required_sections}
        ranked = [doc for doc in documents if doc["doc_id"] not in known]
        return [*required_sections, *ranked]

    def _rules_context(self) -> str:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant._rules_context")
        rules = []
        for doc in self.retriever.chunks:
            if RULES_NAME.search(doc["source"]) or RULES_NAME.search(f"# {doc['title']}"):
                rules.append(doc["text"])
            elif doc["source"].endswith("02-product-scope-and-limits.md") and doc["heading"].endswith("Общие границы"):
                rules.append(doc["text"])
        return "\n\n".join(rules)[:6500]

    def retrieve(self, messages: list[Message]) -> list[dict]:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.retrieve")
        return self.search(messages)["documents"]

    def search(self, messages: list[Message]) -> dict:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.search")
        latest = messages[-1]["content"].strip()
        prior_users = [message["content"] for message in messages[:-1] if message["role"] == "user"]
        facets = ()
        topic = None
        if self.focused_search:
            switch = TOPIC_SWITCH.search(latest)
            topic = self._topic(latest)
            old_topic = next((value for text in reversed(prior_users) if (value := self._topic(text))), None)
            if switch or (topic and old_topic and topic != old_topic):
                prior_users = []
            elif topic is None and prior_users and not NEW_TOPIC.match(latest):
                topic = old_topic
            parts = [part.strip() for part in FACET_BOUNDARY.split(latest) if len(part.split()) >= 3]
            if len(parts) > 1:

                anchor_topic = topic or (old_topic if prior_users else None)
                anchor = TOPIC_QUERIES.get(anchor_topic, "")
                facets = tuple(expand_search_query(f"{part} {anchor}".strip()) for part in parts[:3])
        expanded = expand_search_query(latest)
        lexical = [(latest, 0.7), (expanded, 0.55)]
        if NEW_TOPIC.match(latest):
            lexical = [(expanded, 1.0)]
        semantic = latest
        if prior_users and not NEW_TOPIC.match(latest):
            recent = "\n".join(message[:500] for message in prior_users[-3:])
            semantic = f"{recent}\n{latest}"
            weight = 1.15 if FOLLOW_UP.search(latest) or len(latest.split()) <= 12 else 0.6
            lexical.append((expand_search_query(semantic), weight))
        return self.retriever.search(
            semantic, limit=self.top_k, candidates=24,
            lexical_queries=tuple(lexical), keep_section_parts=True, facets=facets,
            preferred_source=topic,
        )

    def answer(self, messages: list[Message], *, trace: dict | None = None) -> str:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.answer")
        remaining = CONTEXT_BUDGET
        passages = []
        sources = []
        result = self.search(messages)
        for doc in self._context_documents(messages, result["documents"]):
            passage = f"{doc['heading'] or doc['title']}\n{doc['text']}"
            if len(passage) > remaining:
                continue
            passages.append(passage)
            sources.append({"id": doc["doc_id"], "source": doc["source"], "text": passage})
            remaining -= len(passage)
        if trace is not None:
            trace.update(
                sources=sources, rules=self.rules, retrieval_mode=result["retrieval_mode"],
                rerank_status=result["rerank_status"],
            )
        payload = {
            "history": messages[:-1],
            "question": messages[-1]["content"],
            "rules": self.rules,
            "passages": passages,
        }
        system = LEADERBOARD + ANSWER_COMPLETENESS if self.full_answers else LEADERBOARD
        try:
            return self._generate_answer(system, payload)
        except (EmptyCompletion, TruncatedCompletion, InvalidModelOutput) as error:
            if not self.focused_search:
                raise
            if trace is not None:
                trace["generation_retry"] = type(error).__name__
            return self._generate_answer(
                system + "\nДай короткий финальный ответ обычным текстом, до 90 слов.",
                payload,
            )

    def _generate_answer(self, system: str, payload: dict) -> str:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant._generate_answer")
        raw = self.generate([
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ])
        reply = normalize_content(raw)
        if reply.startswith("{"):
            try:
                response = json.loads(reply)
            except ValueError as error:
                raise InvalidModelOutput("invalid_answer") from error
            if not isinstance(response, dict) or not isinstance(response.get("answer"), str):
                raise InvalidModelOutput("invalid_answer")
            reply = normalize_content(response["answer"])
        cleaned = SOURCE_REFERENCE.sub("", reply).strip()
        if not cleaned:
            raise InvalidModelOutput("empty_after_source_removal")
        return cleaned
