import logging
from pathlib import Path
from zipfile import ZipFile

from backend.rag.chunker import MarkdownChunker, corpus_hash


class KWLDBRepository:
    def __init__(self, kb_path: Path, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[KB]: KWLDBRepository.__init__")
        self.kb_path = kb_path

    def load_chunks(self, workspace: Path) -> dict:
        self.logger.debug("[KB]: KWLDBRepository.load_chunks")
        source = self.kb_path if self.kb_path.is_dir() else self._extract_archive(workspace)
        return {"corpus_hash": corpus_hash(source), "chunks": MarkdownChunker(logger=self.logger).build_chunks(source)}

    def _extract_archive(self, workspace: Path) -> Path:
        source = workspace / "knowledge-base"
        source.mkdir()
        with ZipFile(self.kb_path) as archive:
            for member in archive.infolist():
                relative = Path(member.filename)
                if relative.suffix.lower() != ".md" or member.is_dir():
                    continue
                if relative.is_absolute() or any(part.startswith(".") or part == "__MACOSX" for part in relative.parts):
                    continue
                archive.extract(member, source)
        entries = list(source.iterdir())
        if len(entries) == 1 and entries[0].is_dir():
            return entries[0]
        return source
