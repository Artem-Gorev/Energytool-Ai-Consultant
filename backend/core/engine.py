from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Callable

from backend.agent.prompts import SYSTEM_PROMPT
from backend.rag.retriever import HybridRetriever

TECHNICAL_SETUP = re.compile(r"(как\s+)?(настроить|прошить|распиновать|подключить\s+провод|схема\s+подключения|инструкция\s+по\s+монтажу)", re.IGNORECASE)


def openai_compatible_generate(messages: list[dict]) -> str:
    base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "")
    if not base or not key or not model:
        raise RuntimeError("Set LLM_BASE_URL, LLM_API_KEY and LLM_MODEL for generation")
    data = json.dumps({"model": model, "messages": messages, "temperature": 0.1, "max_tokens": 450}).encode("utf-8")
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=data,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                payload = json.load(response)
            break
        except urllib.error.HTTPError as error:
            if error.code not in {429, 502, 503, 504} or attempt:
                raise
            time.sleep(0.5)
    return payload["choices"][0]["message"]["content"].strip()


def query_from_history(messages: list[dict]) -> str:
    users = [str(item.get("content", "")) for item in messages if item.get("role") == "user"]
    if not users:
        return ""
    latest = users[-1]
    if len(latest.split()) <= 8 and len(users) > 1:
        return f"{users[-2]}\n{latest}"
    return latest


class CoreEngine:
    def __init__(self, retriever: HybridRetriever, generate: Callable[[list[dict]], str] = openai_compatible_generate):
        self.retriever = retriever
        self.generate = generate

    def answer(self, messages: list[dict]) -> dict:
        started = time.perf_counter()
        query = query_from_history(messages)
        latest_user = next((str(m.get("content", "")) for m in reversed(messages) if m.get("role") == "user"), "")
        if TECHNICAL_SETUP.search(latest_user):
            reply = "С настройкой и технической документацией приборов я не консультирую. Могу помочь подобрать решение EnergyTool или предложить обратиться к специалисту."
            return {
                "reply_text": reply,
                "word_count": len(reply.split()),
                "debug_info": {"total_latency_ms": round((time.perf_counter() - started) * 1000), "retrieval_latency_ms": 0, "llm_latency_ms": 0, "rewritten_query": query, "confidence_score": None, "low_confidence": True, "retrieval_mode": "out_of_scope", "retrieved_documents": []},
            }
        found = self.retriever.search(query)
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
                *[{"role": m["role"], "content": str(m["content"])} for m in messages if m.get("role") in {"user", "assistant"} and "content" in m],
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
                "retrieved_documents": found["documents"],
            },
        }
