from __future__ import annotations

import logging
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
SEARCH_ALIASES = (
    (r"\bорэм\b", "оптовый рынок электроэнергии мощности"),
    (r"\b(?:аскуэ|аиис\s+куэ)\b", "автоматизированная система коммерческого учета электроэнергии"),
    (r"\bсим(?:[- ]?карт\w*|ки|ка)\b", "сим карты операторы связи"),
    (r"\b(?:панел\w+|фотовольтаик\w+|сэс)\b", "солнечная электростанция"),
    (r"\b(?:счетчик\w*|приборы учета)\b", "счетчики приборы учета"),
    (r"\b(?:квтч|квт\s*[·⋅*/-]\s*ч)\b", "киловатт час потребление"),
    (r"\b(?:киловатт\w*|квт)\b", "киловатт мощность"),
    (r"\b(?:расшир\w*|наращ\w*|увелич\w*)\b", "поэтапный ввод наращивание мощности"),
    (r"\b(?:расход|расходы)\s+электрич\w*\b", "потребление электроэнергии"),
    (r"\b(?:кабинет\w*|цех\w*|арендатор\w*)\b", "платформа учета личный кабинет"),
    (r"\b(?:четверта\w*|четвертую|четвертой|четверт\w*\s+ценов\w*\s+категор\w*)\b",
     "четвертая ценовая категория почасовая цена двухставочная передача"),
    (r"\b(?:вечер\w*|ноч\w*)\b", "профиль нагрузки почасовое потребление"),
)


def expand_search_query(query: str) -> str:
    logging.getLogger(__name__).debug("[RAG]: expand_search_query")
    normalized = query.lower().replace("ё", "е")
    expansions = [alias for pattern, alias in SEARCH_ALIASES if re.search(pattern, normalized)]
    return " ".join([query, *expansions])


def format_passage(chunk: dict) -> str:
    logging.getLogger(__name__).debug("[RAG]: format_passage")
    return f"{chunk['heading'] or chunk['title']}\n{chunk['text']}"


def _stem(word: str) -> str:
    logging.getLogger(__name__).debug("[RAG]: _stem")
    if len(word) < 6:
        return word
    for ending in ("иями", "ями", "ами", "овых", "ового", "ение", "ений", "ости", "ость", "ами", "ого", "ому", "ыми", "ими", "ами", "ов", "ев", "ей", "ам", "ям", "ах", "ях", "ую", "ые", "ый", "ий", "ая", "ое", "ом", "ем", "ой", "ы", "и", "а", "я", "е", "у"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def tokenize(text: str) -> list[str]:
    logging.getLogger(__name__).debug("[RAG]: tokenize")
    return [_stem(word) for word in TOKEN.findall(text.lower().replace("ё", "е")) if word not in STOPWORDS]


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RAG]: BM25.__init__")
        self.documents = [Counter(tokenize(text)) for text in texts]
        self.lengths = [sum(doc.values()) for doc in self.documents]
        self.avg_length = sum(self.lengths) / max(len(self.lengths), 1)
        self.k1, self.b = k1, b
        self.df = Counter(word for doc in self.documents for word in doc)

    def _idf(self, term: str) -> float:
        frequency = self.df[term]
        return math.log(1 + (len(self.documents) - frequency + 0.5) / (frequency + 0.5))

    def has_evidence(self, query: str, documents: list[dict]) -> bool:
        terms = {term for term in tokenize(query) if len(term) > 2 and not term.isdecimal()}
        weights = {term: self._idf(term) for term in terms}
        total = sum(weights.values())
        covered = sum(weights[term] for term in terms.intersection(self.df))
        if not total or covered / total < 0.36:
            return False
        for document in documents:
            matched = terms.intersection(tokenize(f"{document['title']} {format_passage(document)}"))
            if sum(weights[term] for term in matched) / total >= 0.10:
                return True
        return False

    def search(self, query: str, limit: int) -> list[tuple[int, float]]:
        self.logger.debug("[RAG]: BM25.search")
        terms = sorted(set(tokenize(query)))
        weights = {term: self._idf(term) for term in terms}
        scores = []
        for i, doc in enumerate(self.documents):
            score = 0.0
            for term in terms:
                frequency = doc.get(term, 0)
                if frequency:
                    denominator = frequency + self.k1 * \
                        (1 - self.b + self.b * self.lengths[i] / max(self.avg_length, 1))
                    score += weights[term] * frequency * (self.k1 + 1) / denominator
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
        encode_query: Callable[[str], np.ndarray | None] | None = None,
        reranker: Callable[[str, list[str]], list[float] | None] | None = None,
        rerank_threshold: float | None = None,
        rerank_top_n: int | None = None,
        cache_size: int = 256,
        dense_matrix: np.ndarray | None = None,
        logger: logging.Logger | None = None,
    ):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RAG]: HybridRetriever.__init__")
        self.index_dir = Path(index_dir)
        payload = json.loads(Path(chunks_path).read_text(encoding="utf-8"))
        self.chunks: list[dict] = payload["chunks"]
        self.corpus_hash: str = payload["corpus_hash"]
        self.bm25 = BM25([f"{c['title']} {c['heading']} {c['text']}" for c in self.chunks], logger=self.logger)
        self.heading_search = BM25([c["heading"].split(" / ")[-1] for c in self.chunks], logger=self.logger)
        self.reranker = reranker
        self.rerank_threshold = rerank_threshold
        self.rerank_top_n = rerank_top_n
        self.cache_size = cache_size
        self._query_cache: OrderedDict[str, object] = OrderedDict()
        self.encode_query = encode_query
        self._matrix = dense_matrix
        matrix_file = self.index_dir / "bge-m3.npy"
        if matrix_file.exists():
            if not embedding_model or encode_query is None:
                raise ValueError("Dense search requires an embedding model and a query encoder")
            self._matrix = np.load(matrix_file)
            meta = json.loads((self.index_dir / "dense-meta.json").read_text(encoding="utf-8"))
            if meta["corpus_hash"] != self.corpus_hash or meta["model"] != embedding_model or len(self._matrix) != len(self.chunks):
                raise ValueError("Dense index does not match corpus or embedding model")

    def _encode_query(self, query: str):
        self.logger.debug("[RAG]: HybridRetriever._encode_query")
        if self.cache_size == 0:
            return self.encode_query(query)
        if query in self._query_cache:
            self._query_cache.move_to_end(query)
            return self._query_cache[query]
        vector = self.encode_query(query)
        if vector is None:
            return None
        self._query_cache[query] = vector
        if len(self._query_cache) > self.cache_size:
            self._query_cache.popitem(last=False)
        return vector

    def search(
        self, query: str, *, limit: int = 4, candidates: int = 12,
        lexical_queries: tuple[tuple[str, float], ...] = (),
        keep_section_parts: bool = False,
        facets: tuple[str, ...] = (),
        preferred_source: str | None = None,
    ) -> dict:
        self.logger.debug("[RAG]: HybridRetriever.search")
        if not query.strip():
            return {"documents": [], "confidence_score": None, "low_confidence": True, "retrieval_mode": "empty", "rerank_status": "skipped"}
        if self.reranker and self.rerank_top_n:
            candidates = max(candidates, self.rerank_top_n)
        bm25 = [
            (self.bm25.search(text, candidates), weight)
            for text, weight in (lexical_queries or ((query, 1.0),))
        ]
        dense: list[tuple[int, float]] = []
        if self._matrix is not None:
            vector = self._encode_query(query)
            if vector is not None and vector.shape == (self._matrix.shape[1],):
                scores = self._matrix @ vector
                indices = scores.argsort()[::-1][:candidates]
                dense = [(int(i), float(scores[i])) for i in indices]

        fused: dict[int, float] = {}
        for results, weight in [*bm25, (dense, 0.75 if lexical_queries else 1.0)]:
            for rank, (index, _) in enumerate(results, 1):
                offset = 12 if lexical_queries else 60
                fused[index] = fused.get(index, 0.0) + weight / (offset + rank)
        ranked = sorted(fused, key=lambda i: fused[i], reverse=True)[:candidates]
        if preferred_source:
            title_scores = dict(self.heading_search.search(query, len(self.chunks)))
            topical = [
                (index, score + title_scores.get(index, 0.0))
                for index, score in self.bm25.search(query, len(self.chunks))
                if self.chunks[index]["source"].split("/")[-1] == preferred_source
            ]
            topical = [index for index, _ in sorted(topical, key=lambda hit: hit[1], reverse=True)[:2]]
            for index in topical:
                fused.setdefault(index, 0.0)
            ranked = list(dict.fromkeys([*ranked[:1], *topical, *ranked]))[:candidates]
        facet_hits = [self.bm25.search(facet, 3) for facet in facets]

        priority = list(dict.fromkeys(hits[0][0] for hits in facet_hits if hits))[:max(0, candidates - 4)]
        for index in priority:
            fused.setdefault(index, 0.0)
        if priority:
            ranked = list(dict.fromkeys([*ranked[:4], *priority, *ranked]))[:candidates]
        rerank_scores: dict[int, float] = {}
        rerank_status = "skipped"
        if self.reranker and ranked:
            selected = ranked[:self.rerank_top_n]
            values = self.reranker(query, [format_passage(self.chunks[i]) for i in selected])
            if values is None:
                rerank_status = "fallback"
            else:
                rerank_scores = dict(zip(selected, map(float, values), strict=True))
                ranked = sorted(selected, key=rerank_scores.__getitem__, reverse=True) + ranked[len(selected):]
                rerank_status = "applied"

        if priority:

            positions = {index: position for position, index in enumerate(ranked)}
            representatives = []
            for hits in facet_hits:
                available = [index for index, _ in hits if index in positions]
                if available:
                    representatives.append(min(available, key=positions.__getitem__))
            ranked = list(dict.fromkeys([*ranked[:2], *representatives, *ranked]))

        documents = []
        seen = set()
        for i in ranked:
            chunk = self.chunks[i]
            key = chunk["doc_id"] if keep_section_parts else (chunk["source"], chunk["heading"])
            if key in seen:
                continue
            seen.add(key)
            documents.append({**chunk, "fusion_score": fused[i], "rerank_score": rerank_scores.get(i)})
            if len(documents) >= limit:
                break
        confidence = max(rerank_scores.values()) if rerank_scores else None
        low = not documents or (
            confidence is not None and self.rerank_threshold is not None and confidence < self.rerank_threshold)
        return {
            "documents": documents,
            "confidence_score": confidence,
            "low_confidence": low,
            "retrieval_mode": "hybrid" if dense else "bm25",
            "rerank_status": rerank_status,
        }
