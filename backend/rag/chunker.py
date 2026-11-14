from __future__ import annotations

import logging
import argparse
import hashlib
import json
import re
from pathlib import Path

PRODUCTS = {
    "21-orem": "wholesale_market",
    "22-askue": "metering_platform",
    "23-solar": "solar",
    "24-losses": "commercial_losses",
    "25-meter-reading": "photo_meter_reading",
}
SEGMENTS = {
    "снт": "snt",
    "садовод": "snt",
    "товариществ": "snt",
    "сетев": "grid_company",
    "энергосбыт": "retailer",
    "промышлен": "industry",
    "предприяти": "industry",
    "управляющ": "management_company",
    "тсж": "management_company",
    "ретейл": "retail_business",
    "розничн": "retail_business",
}
HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
RULE = re.compile(r"^\s*[-─]{8,}\s*$")


def corpus_hash(root: Path) -> str:
    logging.getLogger(__name__).debug("[CHUNKER]: corpus_hash")
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.md")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _blocks(lines: list[str]) -> list[str]:
    logging.getLogger(__name__).debug("[CHUNKER]: _blocks")
    blocks: list[str] = []
    current: list[str] = []
    for line in lines:
        if RULE.match(line):
            continue
        if not line.strip():
            if current:
                blocks.append("\n".join(current).strip())
                current = []
        else:
            current.append(line.rstrip())
    if current:
        blocks.append("\n".join(current).strip())
    return blocks


def _split_section(lines: list[str], max_chars: int) -> list[str]:
    logging.getLogger(__name__).debug("[CHUNKER]: _split_section")
    parts: list[str] = []
    current = ""
    for block in _blocks(lines):
        if current and len(current) + len(block) + 2 > max_chars:
            parts.append(current)
            current = ""
        current = f"{current}\n\n{block}" if current else block
    if current:
        parts.append(current)
    return parts


class MarkdownChunker:
    def __init__(self, max_chars: int = 2200, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[CHUNKER]: MarkdownChunker.__init__")
        self.max_chars = max_chars

    def parse_file(self, path: Path, root: Path) -> list[dict]:
        self.logger.debug("[CHUNKER]: MarkdownChunker.parse_file")
        relative = path.relative_to(root).as_posix()
        lines = path.read_text(encoding="utf-8").splitlines()
        title = path.stem
        headings: list[str] = []
        section_lines: list[str] = []
        section_start = 1
        sections: list[tuple[list[str], int, list[str]]] = []
        for line_no, line in enumerate(lines, 1):
            match = HEADING.match(line)
            if match:
                if section_lines:
                    sections.append((headings.copy(), section_start, section_lines))
                level, heading = len(match.group(1)), match.group(2)
                if level == 1:
                    title = heading
                headings = headings[: level - 1] + [heading]
                section_lines = []
                section_start = line_no
            else:
                section_lines.append(line)
        if section_lines:
            sections.append((headings.copy(), section_start, section_lines))

        product = PRODUCTS.get(path.stem, "general")
        chunks: list[dict] = []
        for trail, line_no, content in sections:
            heading = " / ".join(trail)
            for part_no, body in enumerate(_split_section(content, self.max_chars)):
                if not body.strip():
                    continue
                segment_text = (" ".join(trail[1:] if len(trail) > 1 else trail) + " " + body[:350]).lower()
                segments = sorted({value for key, value in SEGMENTS.items() if key in segment_text})
                key = f"{relative}:{line_no}:{part_no}"
                chunks.append({
                    "doc_id": hashlib.sha256(key.encode()).hexdigest()[:16],
                    "source": relative,
                    "title": title,
                    "heading": heading,
                    "line": line_no,
                    "product": product,
                    "segments": segments,
                    "text": body,
                })
        return chunks

    def build_chunks(self, root: Path) -> list[dict]:
        self.logger.debug("[CHUNKER]: MarkdownChunker.build_chunks")
        if not root.is_dir():
            raise FileNotFoundError(root)
        files = sorted(root.rglob("*.md"))
        if not files:
            raise ValueError(f"No Markdown documents in {root}")
        return [chunk for path in files for chunk in self.parse_file(path, root)]


def parse_file(path: Path, root: Path, max_chars: int = 2200) -> list[dict]:
    logging.getLogger(__name__).debug("[CHUNKER]: parse_file")
    return MarkdownChunker(max_chars).parse_file(path, root)


def build_chunks(root: Path, max_chars: int = 2200) -> list[dict]:
    logging.getLogger(__name__).debug("[CHUNKER]: build_chunks")
    return MarkdownChunker(max_chars).build_chunks(root)


def main() -> None:
    logging.getLogger(__name__).debug("[CHUNKER]: main")
    parser = argparse.ArgumentParser(description="Build knowledge base chunks")
    parser.add_argument("--source", type=Path, default=Path("data/raw/knowledge-base"))
    parser.add_argument("--output", type=Path, default=Path("data/processed/chunks.json"))
    parser.add_argument("--max-chars", type=int, default=2200)
    args = parser.parse_args()
    chunks = MarkdownChunker(args.max_chars).build_chunks(args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"corpus_hash": corpus_hash(args.source),
                           "chunks": chunks}, ensure_ascii=False), encoding="utf-8")
    print(f"Indexed {len(chunks)} chunks from {len(list(args.source.rglob('*.md')))} files: {args.output}")


if __name__ == "__main__":
    main()
