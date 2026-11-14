from __future__ import annotations

import logging
from importlib import import_module
import argparse
import json
from pathlib import Path

import numpy as np


class BgeEmbedder:
    def __init__(self, model: str = "BAAI/bge-m3", logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[EMBEDDINGS]: BgeEmbedder.__init__")
        self.model = import_module("sentence_transformers").SentenceTransformer(model)

    def encode(
        self, texts: list[str], *, batch_size: int = 16, show_progress_bar: bool = False
    ):
        self.logger.debug("[EMBEDDINGS]: BgeEmbedder.encode")
        return self.model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=show_progress_bar,
        )


def main() -> None:
    logging.getLogger(__name__).debug("[EMBEDDINGS]: main")
    parser = argparse.ArgumentParser(description="Build the BGE-M3 index")
    parser.add_argument("--index-dir", type=Path, default=Path("data/index"))
    parser.add_argument("--chunks", type=Path, default=Path("data/processed/chunks.json"))
    parser.add_argument("--model", default="BAAI/bge-m3")
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()

    payload = json.loads(args.chunks.read_text(encoding="utf-8"))
    args.index_dir.mkdir(parents=True, exist_ok=True)
    embedder = BgeEmbedder(args.model)
    texts = [f"{item['title']} / {item['heading']}\n{item['text']}" for item in payload["chunks"]]
    vectors = embedder.encode(texts, batch_size=args.batch_size, show_progress_bar=True)
    np.save(args.index_dir / "bge-m3.npy", vectors.astype("float32"))
    (args.index_dir / "dense-meta.json").write_text(json.dumps({
        "model": args.model,
        "corpus_hash": payload["corpus_hash"],
        "count": len(texts),
        "dimension": int(vectors.shape[1]),
    }, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(texts)} dense vectors ({vectors.shape[1]} dimensions)")


if __name__ == "__main__":
    main()
