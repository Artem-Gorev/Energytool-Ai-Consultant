from __future__ import annotations

import logging
import argparse
import io
import json
import re
from importlib import import_module
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent.parent
MAX_ARCHIVE_BYTES = 128_000_000
MAX_INDEX_BYTES = 2_000_000
IMPORT = re.compile(r"^([ \t]*from )([.\w]+)( import )", re.MULTILINE)


class SubmissionPackager:
    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[PACKAGE]: SubmissionPackager initialized")

    def write_module(
        self, bundle: ZipFile, source: Path, destination: str, modules: dict[str, str], *, package: str = "",
    ) -> None:
        self.logger.debug("[PACKAGE]: write_module")

        def flatten(match: re.Match[str]) -> str:
            self.logger.debug("[PACKAGE]: flatten")
            name = match[2]
            if name.startswith("."):
                name = package + name
            if name in modules:
                return f"{match[1]}{modules[name]}{match[3]}"
            if match[2].startswith(".") or name == "backend" or name.startswith("backend."):
                raise ValueError(f"Missing platform module {name} imported by {source}")
            return match[0]

        code = source.read_text(encoding="utf-8")
        code = IMPORT.sub(flatten, code)
        compile(code, destination, "exec")
        bundle.writestr(destination, code)

    def write_index(self, bundle: ZipFile, index_dir: Path, chunks_path: Path) -> None:
        self.logger.debug("[PACKAGE]: write_index")
        np = import_module("numpy")

        meta = json.loads((index_dir / "dense-meta.json").read_text(encoding="utf-8"))
        payload = json.loads(chunks_path.read_text(encoding="utf-8"))
        vectors = np.load(index_dir / "bge-m3.npy", allow_pickle=False)
        doc_ids = [chunk["doc_id"] for chunk in payload["chunks"]]
        if (
            meta["corpus_hash"] != payload["corpus_hash"]
            or meta["model"].casefold() != "baai/bge-m3"
            or (meta["count"], meta["dimension"]) != (len(doc_ids), 1024)
            or vectors.shape != (len(doc_ids), 1024)
            or not np.isfinite(vectors).all()
        ):
            raise ValueError("Dense index does not match BGE-M3 and the chunk manifest")
        packed = io.BytesIO()
        np.savez(
            packed, vectors=vectors.astype(np.float16), doc_ids=np.asarray(doc_ids),
            corpus_hash=meta["corpus_hash"], model=meta["model"],
        )
        if packed.tell() > MAX_INDEX_BYTES:
            raise ValueError("Packed index exceeds 2 MB")
        bundle.writestr("energytool-index.npz", packed.getvalue())


def main() -> None:
    logging.getLogger(__name__).debug("[PACKAGE]: main")
    parser = argparse.ArgumentParser(description="Build a complete backend ZIP for the platform")
    parser.add_argument("--output", type=Path, default=Path("dist/energytool-backend.zip"))
    parser.add_argument("--index-dir", type=Path, help="Include a compatible prebuilt BGE-M3 index")
    parser.add_argument("--chunks", type=Path, default=ROOT / "data/processed/chunks.json")
    args = parser.parse_args()
    packager = SubmissionPackager()
    sources = {}
    for source in sorted((ROOT / "backend").rglob("*.py")):
        parts = source.relative_to(ROOT).with_suffix("").parts
        if any(part.startswith(".") or part == "__pycache__" for part in parts):
            continue
        name = ".".join(parts[:-1] if source.name == "__init__.py" else parts)
        sources[name] = source
    modules = {name: name.replace(".", "_") for name in sources}
    if len(set(modules.values())) != len(modules):
        raise ValueError("Backend modules have conflicting flattened names")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=args.output.parent, suffix=".zip", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        with ZipFile(temporary_path, "w", ZIP_DEFLATED) as bundle:
            packager.write_module(bundle, ROOT / "submission/solution.py", "solution.py", modules)
            for name, source in sources.items():
                package = name if source.name == "__init__.py" else name.rsplit(".", 1)[0]
                packager.write_module(
                    bundle, source, f"{modules[name]}.py", modules, package=package,
                )
            bundle.write(ROOT / "submission/requirements.txt", "requirements.txt")
            if args.index_dir is not None:
                packager.write_index(bundle, args.index_dir, args.chunks)
        if temporary_path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("Submission ZIP exceeds the platform limit of 128 MB")
        temporary_path.replace(args.output)
    finally:
        temporary_path.unlink(missing_ok=True)
    packager.logger.info("[PACKAGE]: Created %s", args.output)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
