from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent.parent
MODULES = {
    "backend.agent.prompts": "prompts",
    "backend.core.engine": "engine",
    "backend.core.proxy": "proxy",
    "backend.rag.chunker": "chunker",
    "backend.rag.retriever": "retriever",
}


def write_module(bundle: ZipFile, source: Path, destination: str) -> None:
    code = source.read_text(encoding="utf-8")
    for original, flat_name in MODULES.items():
        code = code.replace(f"from {original} import ", f"from {flat_name} import ")
    bundle.writestr(destination, code)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a platform submission ZIP")
    parser.add_argument("--output", type=Path, default=Path("dist/rag-solution.zip"))
    args = parser.parse_args()
    numpy_requirement = next(
        line for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.startswith("numpy==")
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "w", ZIP_DEFLATED) as bundle:
        write_module(bundle, ROOT / "submission/solution.py", "solution.py")
        for module, flat_name in MODULES.items():
            write_module(bundle, ROOT / (module.replace(".", "/") + ".py"), f"{flat_name}.py")
        bundle.writestr("requirements.txt", numpy_requirement + "\n")
    print(f"Created {args.output}")


if __name__ == "__main__":
    main()
