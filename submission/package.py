from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a local submission ZIP")
    parser.add_argument("--output", type=Path, default=Path("dist/rag-solution.zip"))
    parser.add_argument("--index-dir", type=Path, default=Path("data/index"))
    parser.add_argument("--chunks", type=Path, default=Path("data/processed/chunks.json"))
    args = parser.parse_args()
    if not args.chunks.exists():
        raise FileNotFoundError("Run backend.rag.chunker first")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "w", ZIP_DEFLATED) as bundle:
        bundle.write("submission/solution.py", "solution.py")
        for filename in (
            "backend/__init__.py",
            "backend/core/__init__.py",
            "backend/core/engine.py",
            "backend/rag/__init__.py",
            "backend/rag/embeddings.py",
            "backend/rag/retriever.py",
            "backend/rag/reranker.py",
            "backend/agent/__init__.py",
            "backend/agent/prompts.py",
        ):
            bundle.write(filename)
        bundle.write(args.chunks, "data/processed/chunks.json")
        for path in args.index_dir.iterdir():
            if path.is_file() and not path.name.startswith("."):
                bundle.write(path, f"data/index/{path.name}")
    print(f"Created {args.output}. Check organizer archive rules before upload.")


if __name__ == "__main__":
    main()
