from __future__ import annotations

import json
import math
import re
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Callable

import numpy as np

TOKEN = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
STOPWORDS = {
    "а", "в", "во", "вы", "где", "да", "для", "до", "его", "ее", "есть", "за", "и", "из",
    "или", "как", "когда", "кто", "ли", "мне", "можно", "мы", "на", "нам", "нас", "наш",
    "не", "нет", "но", "о", "об", "он", "она", "они", "от", "по", "под", "при", "про",
    "с", "со", "сколько", "то", "у", "что", "это", "этот", "этой", "этого", "я",
}


def format_passage(chunk: dict) -> str:
    return f"{chunk['heading'] or chunk['title']}\n{chunk['text']}"


def _stem(word: str) -> str:
    if len(word) < 6:
        return word
    for ending in ("иями", "ями", "ами", "овых", "ового", "ение", "ений", "ости", "ость", "ами", "ого", "ому", "ыми", "ими", "ами", "ов", "ев", "ей", "ам", "ям", "ах", "ях", "ую", "ые", "ый", "ий", "ая", "ое", "ом", "ем", "ой", "ы", "и", "а", "я", "е", "у"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def tokenize(text: str) -> list[str]:
    return [_stem(word) for word in TOKEN.findall(text.lower().replace("ё", "е")) if word not in STOPWORDS]


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.documents = [Counter(tokenize(text)) for text in texts]
        self.lengths = [sum(doc.values()) for doc in self.documents]
        self.avg_length = sum(self.lengths) / max(len(self.lengths), 1)
        self.k1, self.b = k1, b
        self.df = Counter(word for doc in self.documents for word in doc)

    def search(self, query: str, limit: int) -> list[tuple[int, float]]:
        terms = set(tokenize(query))
        count = len(self.documents)
        scores = []
        for i, doc in enumerate(self.documents):
            score = 0.0
            for term in terms:
                frequency = doc.get(term, 0)
                if frequency:
                    idf = math.log(1 + (count - self.df[term] + 0.5) / (self.df[term] + 0.5))
                    denominator = frequency + self.k1 * (1 - self.b + self.b * self.lengths[i] / max(self.avg_length, 1))
                    score += idf * frequency * (self.k1 + 1) / denominator
            if score > 0:
                scores.append((i, score))
        return sorted(scores, key=lambda item: item[1], reverse=True)[:limit]


class HybridRetriever:
    def __init__(
        self,
        index_dir: str | Path = "data/index",
        *,
        chunks_path: str | Path = "data/processed/chunks.json",
        embedding_model: str | None = None,
        encode_query: Callable[[str], np.ndarray] | None = None,
        reranker: Callable[[str, list[str]], list[float] | None] | None = None,
        rerank_threshold: float | None = None,
        rerank_top_n: int | None = None,
        cache_size: int = 256,
    ):
        self.index_dir = Path(index_dir)
        payload = json.loads(Path(chunks_path).read_text(encoding="utf-8"))
        self.chunks: list[dict] = payload["chunks"]
        self.corpus_hash: str = payload["corpus_hash"]
        self.bm25 = BM25([f"{c['title']} {c['heading']} {c['text']}" for c in self.chunks])
        self.reranker = reranker
        self.rerank_threshold = rerank_threshold
        self.rerank_top_n = rerank_top_n
        self.cache_size = cache_size
        self._query_cache: OrderedDict[str, object] = OrderedDict()
        self.encode_query = encode_query
        self._matrix = None
        matrix_file = self.index_dir / "bge-m3.npy"
        if matrix_file.exists():
            if not embedding_model or encode_query is None:
                raise ValueError("Dense search requires an embedding model and a query encoder")
            self._matrix = np.load(matrix_file)
            meta = json.loads((self.index_dir / "dense-meta.json").read_text(encoding="utf-8"))
            if meta["corpus_hash"] != self.corpus_hash or meta["model"] != embedding_model or len(self._matrix) != len(self.chunks):
                raise ValueError("Dense index does not match corpus or embedding model")

    def _encode_query(self, query: str):
        if query in self._query_cache:
            self._query_cache.move_to_end(query)
            return self._query_cache[query]
        vector = self.encode_query(query)
        self._query_cache[query] = vector
        if len(self._query_cache) > self.cache_size:
            self._query_cache.popitem(last=False)
        return vector

    def search(self, query: str, *, limit: int = 4, candidates: int = 12) -> dict:
        if not query.strip():
            return {"documents": [], "confidence_score": None, "low_confidence": True, "retrieval_mode": "empty", "rerank_status": "skipped"}
        if self.reranker and self.rerank_top_n:
            candidates = max(candidates, self.rerank_top_n)
        bm25 = self.bm25.search(query, candidates)
        dense: list[tuple[int, float]] = []
        if self._matrix is not None:
            scores = self._matrix @ self._encode_query(query)
            indices = scores.argsort()[::-1][:candidates]
            dense = [(int(i), float(scores[i])) for i in indices]

        fused: dict[int, float] = {}
        for results in (bm25, dense):
            for rank, (index, _) in enumerate(results, 1):
                fused[index] = fused.get(index, 0.0) + 1.0 / (60 + rank)
        ranked = sorted(fused, key=lambda i: fused[i], reverse=True)[:candidates]
        rerank_scores: dict[int, float] = {}
        rerank_status = "skipped"
        if self.reranker and ranked:
            selected = ranked[:self.rerank_top_n]
            values = self.reranker(query, [format_passage(self.chunks[i]) for i in selected])
            if values is None:
                rerank_status = "fallback"
            else:
                rerank_scores = dict(zip(selected, map(float, values), strict=True))
                ranked = sorted(selected, key=rerank_scores.__getitem__, reverse=True)
                rerank_status = "applied"

        documents = []
        seen = set()
        for i in ranked:
            chunk = self.chunks[i]
            key = (chunk["source"], chunk["heading"])
            if key in seen:
                continue
            seen.add(key)
            documents.append({**chunk, "fusion_score": fused[i], "rerank_score": rerank_scores.get(i)})
            if len(documents) >= limit:
                break
        confidence = max(rerank_scores.values()) if rerank_scores else None
        low = not documents or (confidence is not None and self.rerank_threshold is not None and confidence < self.rerank_threshold)
        return {
            "documents": documents,
            "confidence_score": confidence,
            "low_confidence": low,
            "retrieval_mode": "hybrid" if dense else "bm25",
            "rerank_status": rerank_status,
        }
