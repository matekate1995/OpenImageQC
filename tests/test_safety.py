"""Report-only mode and optional file sorting. No network or personal data."""
import csv
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from qc_engine import QualityEngine, Settings, files_in


class SafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "QC_results"
        self.path = self.root / "=example.png"
        Image.new("RGB", (128, 128), "orange").save(self.path)
        self.original = self.path.read_bytes()

    def run_job(self, move=False, fail=False):
        settings = Settings(self.root, self.out)
        if move:
            settings.move_originals = True
        engine = QualityEngine(settings, "TEST_ONLY", lambda *_: None, threading.Event())

        def stub(*_):
            if fail:
                raise RuntimeError("sensitive TEST_ONLY")
            return (dict(status="GOOD", category="none", reason="ok", regions=[]),
                    dict(input_tokens=12, output_tokens=8, estimated_usd=.0001))

        engine._call = stub
        mock = types.SimpleNamespace(OpenAI=lambda **kwargs: object())
        with patch.dict(sys.modules, {"openai": mock}):
            engine.run(files_in(self.root, self.out))
        return engine.run_records[0]

    def test_default_is_read_only_for_originals(self):
        rec = self.run_job()
        self.assertEqual(self.original, self.path.read_bytes())
        self.assertEqual(rec["sorted_file"], self.path.name)
        self.assertFalse((self.root / "REVIEW").exists())
        self.assertTrue((self.out / "results.json").exists())
        self.assertEqual(self.run_job()["api_calls"], 0)

    def test_formula_like_paths_escaped_in_csv_only(self):
        self.run_job()
        with (self.out / "results.csv").open(encoding="utf-8-sig") as file:
            self.assertEqual(next(csv.DictReader(file))["file"], "'" + self.path.name)
        result = json.loads((self.out / "results.json").read_text(encoding="utf8"))
        self.assertEqual(result[0]["file"], self.path.name)

    def test_error_does_not_expose_api_details(self):
        self.assertEqual(self.run_job(move=True, fail=True)["status"], "ERROR")
        self.assertEqual(self.path.read_bytes(), self.original)
        for file in self.out.iterdir():
            self.assertNotIn(b"TEST_ONLY", file.read_bytes())

    def test_linked_sort_target_is_rejected(self):
        other = self.root / "other"
        other.mkdir()
        try:
            (self.root / "REVIEW").symlink_to(other, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable")
        self.assertTrue(self.run_job(move=True)["sort_error"])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(list(other.iterdir()), [])

