from __future__ import annotations

import logging
import re
import time
from typing import Callable

from backend.agent.prompts import SYSTEM_PROMPT
from backend.core.proxy import ModelProxy
from backend.rag.retriever import HybridRetriever

TECHNICAL_SETUP = re.compile(
    r"(как\s+)?(настроить|прошить|распиновать|подключить\s+провод|схема\s+подключения|инструкция\s+по\s+монтажу)", re.IGNORECASE)
FOLLOW_UP = re.compile(
    r"^(?:а\s+)?(?:сколько\s+(?:это\s+)?стоит|какой\s+ориентир|"
    r"можно\s+(?:ли\s+)?(?:сначала\s+попробовать|напрямую)|"
    r"(?:газ|вода|тепло)\s+поддерживается)\s*[?!.]*$",
    re.IGNORECASE,
)
CONTEXT_REFERENCE = re.compile(r"\b(?:это|этого|этому|этом|этот|эта|эту|эти|такой|такая|такую)\b", re.IGNORECASE)


def openai_compatible_generate(messages: list[dict]) -> str:
    logging.getLogger(__name__).debug("[ENGINE]: openai_compatible_generate")
    return ModelProxy().generate(messages)


def query_from_history(messages: list[dict]) -> str:
    logging.getLogger(__name__).debug("[ENGINE]: query_from_history")
    users = [str(item.get("content", "")) for item in messages if item.get("role") == "user"]
    if not users:
        return ""
    latest = users[-1]
    if len(users) > 1 and (FOLLOW_UP.fullmatch(latest.strip()) or CONTEXT_REFERENCE.search(latest)):
        return f"{users[-2]}\n{latest}"
    return latest


class CoreEngine:
    def __init__(self, retriever: HybridRetriever, generate: Callable[[list[dict]], str] = openai_compatible_generate, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[ENGINE]: CoreEngine.__init__")
        self.retriever = retriever
        self.generate = generate

    def answer(self, messages: list[dict], *, top_k: int = 4) -> dict:
        self.logger.debug("[ENGINE]: CoreEngine.answer")
        started = time.perf_counter()
        query = query_from_history(messages)
        latest_user = next((str(m.get("content", "")) for m in reversed(messages) if m.get("role") == "user"), "")
        if TECHNICAL_SETUP.search(latest_user):
            reply = "С настройкой и технической документацией приборов я не консультирую. Могу помочь подобрать решение EnergyTool или предложить обратиться к специалисту."
            return {
                "reply_text": reply,
                "word_count": len(reply.split()),
                "debug_info": {"total_latency_ms": round((time.perf_counter() - started) * 1000), "retrieval_latency_ms": 0, "llm_latency_ms": 0, "rewritten_query": query, "confidence_score": None, "low_confidence": True, "retrieval_mode": "out_of_scope", "rerank_status": "skipped", "retrieved_documents": []},
            }
        found = self.retriever.search(query, limit=top_k, candidates=max(12, top_k))
        retrieval_ms = round((time.perf_counter() - started) * 1000)
        if found["low_confidence"]:
            reply = "В базе знаний нет достаточной информации для точного ответа. Уточните, пожалуйста, вашу задачу или оставьте заявку специалисту."
            llm_ms = 0
        else:
            context = "\n\n".join(
                f"[Источник {i}: {doc['source']} / {doc['heading']}]\n{doc['text']}"
                for i, doc in enumerate(found["documents"], 1)
            )
            prompt = [
                {"role": "system", "content": SYSTEM_PROMPT},
                *[
                    {"role": m["role"], "content": str(m["content"])}
                    for m in messages if m.get("role") in {"user", "assistant"} and "content" in m
                ],
                {"role": "system", "content": f"Фрагменты базы знаний для ответа на последний вопрос:\n{context}"},
            ]
            llm_start = time.perf_counter()
            reply = self.generate(prompt)
            llm_ms = round((time.perf_counter() - llm_start) * 1000)
        return {
            "reply_text": reply,
            "word_count": len(reply.split()),
            "debug_info": {
                "total_latency_ms": round((time.perf_counter() - started) * 1000),
                "retrieval_latency_ms": retrieval_ms,
                "llm_latency_ms": llm_ms,
                "rewritten_query": query,
                "confidence_score": found["confidence_score"],
                "low_confidence": found["low_confidence"],
                "retrieval_mode": found["retrieval_mode"],
                "rerank_status": found["rerank_status"],
                "retrieved_documents": found["documents"],
            },
        }
