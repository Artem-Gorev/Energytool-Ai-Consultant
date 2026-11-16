import csv
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
ANSWER = 'Для СНТ рассмотрите сбор показаний, например по схеме «Учёт».'


class SubmissionPackageTests(unittest.TestCase):
    def test_packaged_entry_point_preserves_csv_ids_and_escaping(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            archive_path = workspace / "submission.zip"
            subprocess.run([sys.executable, "-m", "submission.package", "--output", str(archive_path)],
                           cwd=ROOT, check=True)
            with ZipFile(archive_path) as archive:
                names = archive.namelist()
                self.assertIn("solution.py", names)
                self.assertIn("requirements.txt", names)
                self.assertTrue(all("/" not in name and (name == "requirements.txt" or name.endswith(".py"))
                                    for name in names))
                archive.extractall(workspace)
            data = workspace / "data"
            data.mkdir()
            with ZipFile(data / "knowledge-base.zip", "w") as archive:
                archive.writestr("22-askue.md", "# Платформа учёта\n\nПлатформа собирает показания в СНТ.\n")
            with (data / "questions.csv").open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows([
                    ("id", "question"),
                    ("test,1", "Как собрать показания в СНТ?"),
                    ('test"2', "Как устроен учёт показаний в СНТ?"),
                ])
            fixture = f"""
from backend_core_proxy import ModelProxy
from solution import Submission
proxy = ModelProxy()
proxy.generate = lambda *args, **kwargs: {ANSWER!r}
def reject_network(*args, **kwargs):
    raise AssertionError("The package smoke test must run offline")
proxy.request = reject_network
Submission(proxy).run()
"""
            env = dict(os.environ, DATA_DIR=str(data), LLM_BASE_URL="http://127.0.0.1:1/v1", LLM_API_KEY="test",
                       LLM_MODEL="stub", ENABLE_INDEX_BUILD="0", ENABLE_BATCH_RERANK="0", PLAN_SEARCH="0",
                       VERIFY_ANSWERS="0")
            subprocess.run([sys.executable, "-c", fixture], cwd=workspace, env=env, check=True)
            with (workspace / "submission.csv").open(encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, ["id", "answer"])
                self.assertEqual(list(reader), [
                    {"id": "test,1", "answer": ANSWER},
                    {"id": 'test"2', "answer": ANSWER},
                ])
