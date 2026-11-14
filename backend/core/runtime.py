from __future__ import annotations

import logging
import json
import math
import os
import urllib.error
from functools import partial
from pathlib import Path
from zipfile import BadZipFile

import numpy as np

from backend.agent.engine import ConsultantEngine
from backend.api.kwl_db_repository import KWLDBRepository
from backend.api.qwen_client import QwenClient
from backend.core.proxy import ModelProxy
from backend.rag.rag import RAGService
from backend.rag.retriever import HybridRetriever


class ConsultantRuntime:
    def __init__(self, proxy: ModelProxy, kb_path: Path, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[RUNTIME]: ConsultantRuntime.__init__")
        self.proxy = proxy
        self.knowledge = KWLDBRepository(kb_path, logger=self.logger)
        self.embedding_model = os.getenv("EMB_MODEL") or "baai/bge-m3"
        self.top_k = min(30, max(1, int(os.getenv("TOP_K") or 4)))
        self.reranker_model = os.getenv("RERANKER_MODEL", "qwen/qwen3-reranker-8b").strip()
        self.reranker_top_n = max(self.top_k, min(30, int(os.getenv("RERANKER_TOP_N") or 12)))
        threshold = os.getenv("RERANK_THRESHOLD")
        self.rerank_threshold = float(threshold) if threshold else None
        if self.rerank_threshold is not None and not math.isfinite(self.rerank_threshold):
            raise ValueError("RERANK_THRESHOLD must be finite")

    def _rerank(self, query: str, documents: list[str], *, timeout: float = 15) -> list[float] | None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._rerank")
        try:
            return self.proxy.rerank(self.reranker_model, query, documents, timeout=timeout)
        except urllib.error.HTTPError as error:
            self.logger.warning("[RUNTIME]: Reranker HTTP %s; keeping retrieval order", error.code)
        except (OSError, ValueError):
            self.logger.warning("[RUNTIME]: Reranker unavailable; keeping retrieval order")
        return None

    def _encode(self, texts: list[str], *, quick: bool = False) -> np.ndarray:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._encode")
        vectors = self.proxy.embed(self.embedding_model, texts, timeout=2.0,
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
            return self._encode([query])[0]
        except (OSError, ValueError):
            self.logger.warning("[RUNTIME]: Query embedding unavailable; using BM25")
            return None

    def _build_index(self, workspace: Path, payload: dict) -> None:
        self.logger.debug("[RUNTIME]: ConsultantRuntime._build_index")
        chunks = payload["chunks"]
        texts = [f"{chunk['title']} / {chunk['heading']}\n{chunk['text']}" for chunk in chunks]
        vectors = np.concatenate([self._encode(texts[start:start + 32]) for start in range(0, len(texts), 32)])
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
        return matrix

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
        if not batch:
            try:
                self._build_index(workspace, payload)
            except (OSError, ValueError):
                self.logger.warning("[RUNTIME]: Proxy embeddings unavailable; using BM25")
        reranker = None
        if self.reranker_model:
            if batch and batch_rerank:
                reranker = partial(self._rerank, timeout=3)
            elif not batch:
                reranker = self._rerank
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
        try:
            return self._encode([query], quick=True)[0]
        except (OSError, ValueError):
            return None

    def create_engine(self, workspace: Path) -> ConsultantEngine:
        self.logger.debug("[RUNTIME]: ConsultantRuntime.create_engine")
        return ConsultantEngine(
            QwenClient(self.proxy, logger=self.logger),
            RAGService(self.create_retriever(workspace), self.top_k, logger=self.logger),
            logger=self.logger,
        )
