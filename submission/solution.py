from __future__ import annotations

import logging
import csv
import os
import re
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if not __package__ and SCRIPT_DIR.name == "submission" and (SCRIPT_DIR.parent / "backend").is_dir():
    sys.path.insert(0, str(SCRIPT_DIR.parent))

from backend.agent.models import Message
from backend.core.leaderboard import LeaderboardConsultant
from backend.core.proxy import ModelProxy
from backend.core.runtime import ConsultantRuntime


TURN = re.compile(
    r"^[ \t]*(пользователь|клиент|user|ассистент|консультант|бот|assistant)[ \t]*:[ \t]*",
    re.IGNORECASE | re.MULTILINE,
)
USER_LABELS = {"пользователь", "клиент", "user"}
FALLBACK = "Не удалось подготовить ответ. Уточните вопрос или обратитесь к специалисту."


def question_messages(question: str) -> list[Message]:
    logging.getLogger(__name__).debug("[SUBMISSION]: question_messages")
    turns = list(TURN.finditer(question))
    if not turns or question[:turns[0].start()].strip():
        return [{"role": "user", "content": question}]
    messages: list[Message] = []
    for index, turn in enumerate(turns):
        end = turns[index + 1].start() if index + 1 < len(turns) else len(question)
        role = "user" if turn[1].lower() in USER_LABELS else "assistant"
        messages.append({"role": role, "content": question[turn.end():end].strip()})
    for index in range(len(messages) - 1, -1, -1):
        if messages[index]["role"] == "user":
            return messages[:index + 1]
    return [{"role": "user", "content": question}]


def find_input(data_dir: Path, *names: str) -> Path:
    logging.getLogger(__name__).debug("[SUBMISSION]: find_input")
    cwd = Path.cwd()
    roots = dict.fromkeys((cwd / data_dir, SCRIPT_DIR / data_dir, cwd, SCRIPT_DIR))
    for name in names:
        for root in roots:
            path = root / name
            if path.is_file():
                return path
    searched = ", ".join(str(root) for root in roots)
    raise FileNotFoundError(f"Missing platform input {' or '.join(names)}; searched: {searched}")


class Submission:
    def __init__(self, proxy: ModelProxy, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)
        self.logger.debug("[SUBMISSION]: Submission.__init__")
        self.proxy = proxy
        data_dir = os.getenv("DATA_DIR", "").strip()
        self.data_dir = Path(data_dir if data_dir and data_dir != "DATA_DIR" else "data")
        self.workers = min(8, max(1, int(os.getenv("MAX_WORKERS") or 3)))

    def create_engine(self, workspace: Path, kb_path: Path) -> LeaderboardConsultant:
        self.logger.debug("[SUBMISSION]: Submission.create_engine")
        runtime = ConsultantRuntime(self.proxy, kb_path, logger=self.logger)
        retriever = runtime.create_retriever(
            workspace, prebuilt_index=SCRIPT_DIR / "energytool-index.npz", batch=True,
            batch_rerank=os.getenv("ENABLE_BATCH_RERANK", "1") == "1",
        )
        return LeaderboardConsultant(retriever, self.proxy.generate, runtime.top_k, logger=self.logger)

    def run(self) -> None:
        self.logger.debug("[SUBMISSION]: Submission.run")
        started = time.monotonic()
        questions_path = find_input(self.data_dir, "questions.csv", "train.csv")
        kb_path = find_input(self.data_dir, "knowledge-base.zip", "knowledge_base.zip", "kb.zip")
        if not all((self.proxy.base_url, self.proxy.api_key, self.proxy.model)):
            raise RuntimeError("Set the platform's proxy URL, API key, and generation model")

        with questions_path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not {"id", "question"}.issubset(reader.fieldnames or []):
                raise ValueError("questions.csv must contain id and question")
            questions = [(row["id"], row["question"] or "") for row in reader]
        if any(not identifier or not identifier.strip() for identifier, _ in questions):
            raise ValueError("questions.csv contains a blank ID")
        if len({identifier for identifier, _ in questions}) != len(questions):
            raise ValueError("questions.csv contains duplicate IDs")

        with tempfile.TemporaryDirectory() as folder:
            engine = self.create_engine(Path(folder), kb_path)
            output = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", dir=".", prefix=".submission-", delete=False,
            )
            output_path = Path(output.name)
            try:
                with output, ThreadPoolExecutor(max_workers=self.workers) as executor:
                    writer = csv.writer(output)
                    writer.writerow(["id", "answer"])
                    statuses = Counter()
                    for identifier, answer, status in executor.map(lambda case: self._answer(engine, case), questions):
                        statuses[status] += 1
                        writer.writerow((identifier, answer))
                output_path.replace("submission.csv")
                elapsed = time.monotonic() - started
                self.logger.info("[SUBMISSION]: submission.csv written with %s answers in %.1fs, %s",
                                 len(questions), elapsed, dict(statuses))
            finally:
                output_path.unlink(missing_ok=True)

    def _answer(self, engine: LeaderboardConsultant, case: tuple[str, str], *, trace: dict | None = None) -> tuple[str, str, str]:
        self.logger.debug("[SUBMISSION]: Submission._answer")
        identifier, question = case
        status = "ok"
        diagnostics = {} if trace is None else trace
        try:
            answer = engine.answer(question_messages(question), trace=diagnostics).strip()
            if retry := diagnostics.get("generation_retry"):
                status = f"recovered:{retry}"
        except (OSError, ValueError) as error:
            code = getattr(error, "code", None)
            status = f"HTTP {code}" if code is not None else type(error).__name__
            answer = ""
        if len(answer) > 10000:
            status = "csv_truncated"
        if not answer:
            status = f"fallback:{status if status != 'ok' else 'empty_answer'}"
        return identifier, answer[:10000].rstrip() or FALLBACK, status


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s")
    logger = logging.getLogger(__name__)
    Submission(ModelProxy(logger=logger), logger=logger).run()
