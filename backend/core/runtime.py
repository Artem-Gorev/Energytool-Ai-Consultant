from __future__ import annotations

import logging
import json
import math
import os
import time
import urllib.error
from functools import partial
from pathlib import Path
from threading import Event
from zipfile import BadZipFile

import numpy as np

from backend.agent.engine import ConsultantEngine
from backend.api.kwl_db_repository import KWLDBRepository
from backend.api.qwen_client import QwenClient
from backend.core.proxy import CLOUDFLARE_QWEN, ModelProxy
from backend.core.config import env, number
from backend.rag.rag import RAGService
from backend.rag.retriever import HybridRetriever
from backend.rag.evidence import knowledge_rules


class ConsultantRuntime:
    def __init__(self, proxy: ModelProxy, kb_path: Path, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RUNTIME]: ConsultantRuntime.__init__")
        self.proxy = proxy
        self.knowledge = KWLDBRepository(kb_path, logger=self.logger)
        self.embedding_model = proxy.embedding_model
        self.top_k = number("TOP_K", 8, 1, 30)
        reranker_default = "qwen/qwen3-reranker-8b" if proxy.base_url and proxy.api_key else ""
        self.reranker_model = env("RERANKER_MODEL", reranker_default)
        self.reranker_top_n = max(self.top_k, number("RERANKER_TOP_N", 12, 1, 30))
        self.embedding_unavailable = Event()
        self.reranker_unavailable = Event()
        threshold = os.getenv("RERANK_THRESHOLD")
        self.rerank_threshold = float(threshold) if threshold else None
        if self.rerank_threshold is not None and not math.isfinite(self.rerank_threshold):
            raise ValueError("RERANK_THRESHOLD must be finite")

    def _rerank(self, query: str, documents: list[str], *, timeout: float = 15) -> list[float] | None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._rerank")
        if self.reranker_unavailable.is_set():
            return None
        try:
            return self.proxy.rerank(self.reranker_model, query, documents, timeout=timeout)
        except urllib.error.HTTPError as error:
            if error.code in {401, 403, 404, 405, 501}:
                self.reranker_unavailable.set()
            self.logger.warning("[RUNTIME]: Reranker HTTP %s; keeping retrieval order", error.code)
        except (OSError, ValueError):
            self.logger.warning("[RUNTIME]: Reranker unavailable; keeping retrieval order")
        return None

    def _encode(self, texts: list[str], *, quick: bool = False, timeout: float | None = None) -> np.ndarray:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._encode")
        vectors = self.proxy.embed(self.embedding_model, texts, timeout=timeout or 2.0,
                                   attempts=1) if quick else self.proxy.embed(self.embedding_model, texts)
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.ndim != 2 or vectors.shape[0] != len(texts):
            raise ValueError("Invalid embedding matrix returned by proxy")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.isfinite(vectors).all() or not np.isfinite(norms).all() or (norms == 0).any():
            raise ValueError("Invalid embedding values returned by proxy")
        return vectors / norms

    def _encode_query(self, query: str) -> np.ndarray | None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._encode_query")
        try:
            return self._encode([self._query_input(query)], quick=True, timeout=1.0)[0]
        except (OSError, ValueError):
            self.logger.warning("[RUNTIME]: Query embedding unavailable; using BM25")
            return None

    def _query_input(self, query: str) -> str:
        if self.embedding_model == CLOUDFLARE_QWEN:
            return (
                "Instruct: Retrieve relevant passages from an energy knowledge base to answer the question.\n"
                f"Query:{query}"
            )
        return query

    def _build_index(self, workspace: Path, payload: dict, *, budget_seconds: float | None = None) -> None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._build_index")
        chunks = payload["chunks"]
        texts = [f"{chunk['title']} / {chunk['heading']}\n{chunk['text']}" for chunk in chunks]
        deadline = time.monotonic() + budget_seconds if budget_seconds is not None else None
        batches = []
        for start in range(0, len(texts), 32):
            remaining = deadline - time.monotonic() if deadline is not None else None
            if remaining is not None and remaining <= 0:
                raise TimeoutError("Embedding index initialization budget exhausted")
            batches.append(self._encode(texts[start:start + 32], quick=deadline is not None,
                                        timeout=min(8.0, remaining) if remaining is not None else None))
        vectors = np.concatenate(batches)
        np.save(workspace / "bge-m3.npy", vectors)
        meta = {"model": self.embedding_model, "corpus_hash": payload["corpus_hash"], "count": len(
            chunks), "dimension": vectors.shape[1]}
        (workspace / "dense-meta.json").write_text(json.dumps(meta), encoding="utf-8")

    def _prebuilt_matrix(self, file: Path | None, payload: dict) -> np.ndarray | None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._prebuilt_matrix")
        if file is None or not file.is_file() or file.stat().st_size > 2_000_000:
            return None
        try:
            with np.load(file, allow_pickle=False) as data:
                if str(data["model"]).casefold() != self.embedding_model.casefold():
                    return None
                if str(data["corpus_hash"]) != payload["corpus_hash"]:
                    return None
                if data["doc_ids"].tolist() != [chunk["doc_id"] for chunk in payload["chunks"]]:
                    return None
                matrix = data["vectors"].astype(np.float32)
        except (OSError, ValueError, KeyError, BadZipFile):
            return None
        if matrix.shape != (len(payload["chunks"]), 1024) or not np.isfinite(matrix).all():
            return None
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or (norms <= 0).any():
            return None
        return matrix / norms

    def create_retriever(
        self, workspace: Path, *, prebuilt_index: Path | None = None, batch: bool = False,
        batch_rerank: bool = False,
    ) -> HybridRetriever:
        self.logger.debug("[RUNTIME]: ConsultantRuntime.create_retriever")
        payload = self.knowledge.load_chunks(workspace)
        if not payload["chunks"]:
            raise ValueError("The knowledge base contains no nonempty Markdown chunks")
        chunks_path = workspace / "chunks.json"
        chunks_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        matrix = self._prebuilt_matrix(prebuilt_index, payload)
        if matrix is not None:
            self.logger.info("[RUNTIME]: Verified prebuilt index for %s passages", len(payload["chunks"]))
        if not batch or (matrix is None and os.getenv("ENABLE_INDEX_BUILD", "1") == "1"):
            try:
                self._build_index(workspace, payload, budget_seconds=30)
            except urllib.error.HTTPError as error:
                self.logger.warning("Embedding API returned HTTP %s during indexing; using BM25", error.code)
            except (OSError, ValueError):
                self.logger.warning("[RUNTIME]: Proxy embeddings unavailable; using BM25")
        reranker = None
        if self.reranker_model:
            if batch and batch_rerank:
                reranker = partial(self._rerank, timeout=3)
            elif not batch:
                reranker = partial(self._rerank, timeout=1.0)
        return HybridRetriever(
            workspace,
            chunks_path=chunks_path,
            embedding_model=self.embedding_model,
            encode_query=self._encode_query if not batch else self._encode_batch_query,
            reranker=reranker,
            rerank_top_n=max(12, min(16, self.reranker_top_n)) if batch else self.reranker_top_n,
            rerank_threshold=None if batch else self.rerank_threshold,
            cache_size=0,
            dense_matrix=matrix,
            logger=self.logger,
        )

    def _encode_batch_query(self, query: str) -> np.ndarray | None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._encode_batch_query")
        if self.embedding_unavailable.is_set():
            return None
        try:
            return self._encode([self._query_input(query)], quick=True)[0]
        except urllib.error.HTTPError as error:
            if error.code in {401, 403, 404, 405, 501}:
                self.embedding_unavailable.set()
            return None
        except (OSError, ValueError):
            return None

    def create_engine(self, workspace: Path) -> ConsultantEngine:
        self.logger.debug("[RUNTIME]: ConsultantRuntime.create_engine")
        retriever = self.create_retriever(workspace)
        return ConsultantEngine(
            QwenClient(self.proxy, logger=self.logger),
            RAGService(retriever, self.top_k, logger=self.logger),
            knowledge_rules=knowledge_rules(retriever.chunks),
            logger=self.logger,
        )
