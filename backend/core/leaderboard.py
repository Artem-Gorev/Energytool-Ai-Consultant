from __future__ import annotations

import logging
import json
import re
from collections.abc import Callable

from backend.agent.model_output import InvalidModelOutput, normalize_content, parse_object, required_text
from backend.agent.models import Message
from backend.agent.prompts import ANSWER_COMPLETENESS, LEADERBOARD
from backend.core.proxy import EmptyCompletion, TruncatedCompletion
from backend.rag.retriever import HybridRetriever, expand_search_query
from backend.rag.evidence import EvidenceAssembler, is_policy, knowledge_rules, topics as evidence_topics
from backend.rag.selection import SectionSelector
from backend.agent.review import REVIEW
from backend.agent.search_plan import SEARCH_PLAN

FOLLOW_UP = re.compile(
    r"^(?:а\s+)?(?:сколько\b|можно\b|как\b|что\b|какие?\b|таких?\b|да\b|нет\b)|"
    r"\b(?:это|этого|этой|такой|таких|сначала|пока)\b",
    re.IGNORECASE,
)
NEW_TOPIC = re.compile(r"^(?:а\s+)?(?:что такое|что значит|расшифруйте)\b", re.IGNORECASE)
RULES_NAME = re.compile(
    r"(?:^\s*#.*\b(?:rules|правила\s+(?:ответов|консультации))\b)|(?:^|[/ _-])(?:rules|правила)(?:[._ -]|$)", re.IGNORECASE)
SOURCE_REFERENCE = re.compile(
    r"<?https?://[^\s<>]+>?|\b[\w-]+(?:/[\w-]+)*\.(?:md|txt)\b"
    r"|\[\s*источник\s*№?\s*\d+\s*\]|\bисточник\s*№\s*\d+",
    re.IGNORECASE,
)
MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]*)\]\((?:https?://[^)\s]+|[^)\s]+\.(?:md|txt)(?:#[^)\s]*)?)\)", re.I)
STANDARD = re.compile(r"\b(?:mqtt|saml|oauth2?|opc[ -]?ua)(?:\s+\d+(?:\.\d+)*)?|\biso[ -]?\d+(?::\d+)?", re.I)
CONTEXT_BUDGET = 11_500
SOLAR = re.compile(r"солнеч|\bсэс\b|панел", re.IGNORECASE)
PAYBACK = re.compile(r"окуп|за сколько\s+(?:лет\s+)?верн", re.IGNORECASE)
PAYBACK_HEADING = " / Как считается эффект"
PAYBACK_SOURCE = "23-solar.md"
TOPIC_SWITCH = re.compile(r"\b(?:другой вопрос|сменим тему|перейд[её]м к|теперь (?:про|о|об))\b", re.IGNORECASE)
PRODUCT_TOPICS = {
    "21-orem.md": re.compile(r"\bорэм\b|оптов\w+\s+рын", re.IGNORECASE),
    "22-askue.md": re.compile(r"\bаскуэ\b|платформ\w*.{0,14}(?:уч[её]т|прибор)|автоматиз\w*\s+уч[её]т|автоматическ\w+\s+уч[её]т|(?:одном|личном|нашем|вашем)\s+кабинете|по цехам|\b(?:sim|сим[- ]?(?:карт|к\w+))\b", re.IGNORECASE),
    PAYBACK_SOURCE: SOLAR,
    "24-losses.md": re.compile(r"поиск\w*\s+(?:коммерческих\s+)?потер|искать\s+потер|находить\s+потер|сетев\w+ компан\w+.{0,100}потер", re.IGNORECASE),
    "25-meter-reading.md": re.compile(r"(?:распозна\w*|показани\w*|сч[её]тчик\w*).{0,65}(?:фото|снимк)|(?:фото\w*|сним\w*).{0,65}(?:показани|сч[её]тчик|табло)", re.IGNORECASE),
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
        logger: logging.Logger | None = None, complete_evidence: bool = True, verify_answers: bool = False,
        plan_search: bool = False,
        plan_generate: Callable[[list[dict]], str] | None = None,
        allow_auxiliary: Callable[[], bool] | None = None,
    ):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.__init__")
        self.retriever = retriever
        self.generate = generate
        self.top_k = max(8, min(12, top_k))
        self.rules = self._rules_context()
        self.full_answers = full_answers
        self.focused_search = focused_search
        self.complete_evidence = complete_evidence
        self.verify_answers = verify_answers
        self.plan_search = plan_search
        self.plan_generate = plan_generate or generate
        self.allow_auxiliary = allow_auxiliary or (lambda: True)
        self.evidence = EvidenceAssembler(retriever.chunks)
        self.sections = SectionSelector(retriever.chunks)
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

    @staticmethod
    def _prior_users(messages: list[Message]) -> list[str]:
        recent = []
        for message in reversed(messages[:-1]):
            if message["role"] != "user":
                continue
            recent.append(message["content"])
            if TOPIC_SWITCH.search(message["content"]) or NEW_TOPIC.match(message["content"]):
                break
        return list(reversed(recent))

    def _context_documents(self, messages: list[Message], documents: list[dict]) -> list[dict]:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant._context_documents")
        if not self.full_answers:
            return documents
        latest = messages[-1]["content"]
        previous_users = self._prior_users(messages)
        previous = previous_users[-1] if previous_users else ""
        topic = self._topic(latest)
        if self.focused_search and topic is None and not (TOPIC_SWITCH.search(latest) or NEW_TOPIC.match(latest)):
            topic = next((value for text in reversed(previous_users) if (value := self._topic(text))), None)
        if topic is None:
            sources = [doc["source"].rsplit("/", 1)[-1] for doc in documents[:3]]
            topic = next((source for source in PRODUCT_TOPICS if sources.count(source) >= 2), None)
        active = tuple(source for source, pattern in PRODUCT_TOPICS.items() if pattern.search(latest))
        if not active and topic:
            active = (topic,)
        if "22-askue.md" in active and re.search(r"фото|сним", latest, re.I) and re.search(
            r"техник|вручную|с чего|нача", latest, re.I
        ):
            active = (*active, "25-meter-reading.md")
        required_sections = self.sections.required(latest, "\n".join([*previous_users, latest]), active)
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
        return [*({**doc, "required_evidence": True} for doc in required_sections), *ranked]

    def _rules_context(self) -> str:
        return knowledge_rules(self.retriever.chunks)

    def retrieve(self, messages: list[Message]) -> list[dict]:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.retrieve")
        return self.search(messages)["documents"]

    def _planned_documents(self, messages: list[Message], documents: list[dict], trace: dict | None) -> list[dict]:
        if not self.plan_search or not self.allow_auxiliary():
            return documents
        latest = messages[-1]["content"]
        # Resolve dialogue references and compound requests; simple standalone
        # questions keep the single-generation fast path.
        if len(messages) == 1 and len(latest.split()) < 24 and not FACET_BOUNDARY.search(latest):
            return documents
        try:
            raw = self.plan_generate([
                {"role": "system", "content": SEARCH_PLAN},
                {"role": "user", "content": json.dumps(
                    {"history": messages[:-1], "question": latest}, ensure_ascii=False)},
            ])
            queries = parse_object(raw).get("queries")
            if not isinstance(queries, list) or not 1 <= len(queries) <= 3:
                raise InvalidModelOutput("invalid_search_plan")
            queries = list(dict.fromkeys(required_text(query) for query in queries))
            if any(len(query) > 700 for query in queries):
                raise InvalidModelOutput("oversized_search_query")
            groups = []
            for query in queries:
                # These supplementary lookups are local: no additional embedding
                # or reranking calls per facet, and no invented model facts enter
                # the answer context. Only original corpus passages are returned.
                hits = self.retriever.bm25.search(expand_search_query(query), 4)
                groups.append([self.retriever.chunks[index] for index, _ in hits])
            merged, seen = [], set()
            for rank in range(2):
                for group in groups:
                    if rank < len(group):
                        doc = group[rank]
                        if doc["doc_id"] not in seen:
                            merged.append({**doc, "facet_evidence": True})
                            seen.add(doc["doc_id"])
            if trace is not None:
                trace.update(search_plan=queries, search_plan_status="applied")
            return [*merged, *(doc for doc in documents if doc["doc_id"] not in seen)]
        except (OSError, ValueError, RuntimeError) as error:
            if trace is not None:
                trace["search_plan_status"] = "fallback:" + type(error).__name__
            return documents

    def search(self, messages: list[Message]) -> dict:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant.search")
        latest = messages[-1]["content"].strip()
        prior_users = self._prior_users(messages)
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
        if not messages or not messages[-1]["content"].strip():
            return "Расскажите, пожалуйста, с какой задачей по электроэнергии вам нужна помощь."
        remaining = self.evidence.budget if self.complete_evidence else CONTEXT_BUDGET
        passages = []
        policies = [self.rules]
        sources = []
        result = self.search(messages)
        documents = self._context_documents(messages, result["documents"])
        documents = self._planned_documents(messages, documents, trace)
        unsupported, standards = [], []
        for term in dict.fromkeys(match.group() for match in STANDARD.finditer(messages[-1]["content"])):
            pattern = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w|\.\d)", re.I)
            found = [doc for doc in self.retriever.chunks if pattern.search(doc["text"])]
            if found:
                standards.extend({**doc, "required_evidence": True} for doc in found[:2])
            else:
                unsupported.append(term)
        if standards:
            known = {doc["doc_id"] for doc in standards}
            documents = [*standards, *(doc for doc in documents if doc["doc_id"] not in known)]
        if self.complete_evidence:
            current = messages[-1]["content"]
            active = evidence_topics(current)
            if not active and not (TOPIC_SWITCH.search(current) or NEW_TOPIC.match(current)):
                for message in reversed(messages[:-1]):
                    if message["role"] == "user":
                        active = evidence_topics(message["content"])
                        if active or TOPIC_SWITCH.search(message["content"]):
                            break
            documents = self.evidence.assemble(documents, current, active)
        for doc in documents:
            passage = f"{doc['heading'] or doc['title']}\n{doc['text']}"
            if len(passage) > remaining:
                continue
            if is_policy(doc):
                policies.append(passage)
            else:
                passages.append(passage)
            sources.append({"id": doc["doc_id"], "source": doc["source"], "text": passage})
            remaining -= len(passage)
        if trace is not None:
            trace.update(
                sources=sources, rules="\n\n".join(policies), retrieval_mode=result["retrieval_mode"],
                rerank_status=result["rerank_status"],
                context_chars=sum(len(passage) for passage in passages),
            )
        payload = {
            "history": messages[:-1],
            "question": messages[-1]["content"],
            "rules": "\n\n".join(policies),
            "passages": passages,
            "unconfirmed_terms": unsupported,
        }
        system = LEADERBOARD + ANSWER_COMPLETENESS if self.full_answers else LEADERBOARD
        try:
            answer = self._generate_answer(system, payload)
        except (EmptyCompletion, TruncatedCompletion, InvalidModelOutput) as error:
            if not self.focused_search:
                raise
            if trace is not None:
                trace["generation_retry"] = type(error).__name__
            answer = self._generate_answer(
                system + "\nДай короткий финальный ответ обычным текстом, до 90 слов.",
                payload,
            )
        if self.verify_answers and passages and self.allow_auxiliary():
            try:
                reviewed = self._generate_answer(REVIEW, {**payload, "draft": answer})
                if trace is not None:
                    trace.update(review_status="applied", draft=answer, review_changed=reviewed != answer)
                return reviewed
            except (OSError, ValueError, RuntimeError) as error:
                # A failed optional review must not discard an already usable answer.
                if trace is not None:
                    trace["review_status"] = "fallback:" + type(error).__name__
        return answer

    def _generate_answer(self, system: str, payload: dict) -> str:
        self.logger.debug("[LEADERBOARD]: LeaderboardConsultant._generate_answer")
        raw = self.generate([
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ])
        return self._clean_answer(raw)

    @staticmethod
    def _clean_answer(raw: str) -> str:
        reply = normalize_content(raw)
        if reply.startswith(("{", "```")):
            reply = normalize_content(required_text(parse_object(reply).get("answer")))
        reply = MARKDOWN_LINK.sub(r"\1", reply)
        cleaned = SOURCE_REFERENCE.sub("", reply).strip()
        if not any(character.isalnum() for character in cleaned):
            raise InvalidModelOutput("empty_after_source_removal")
        return cleaned
