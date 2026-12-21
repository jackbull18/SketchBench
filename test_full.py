import gzip
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import zstandard

from full_replay import candidate, process
from pack_replay import compact


class TestFull(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(
            candidate({"constraints": []}, "001-9999"), "inactive_empty_or_large"
        )
        self.assertEqual(
            candidate({"constraints": [1], "entities": [{}] * 61}, "001-251"),
            "inactive_empty_or_large",
        )

    def test_repack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = {
                "source": {
                    "id": "001-251",
                    "types": "PP",
                    "reference": [0.0, 0.0, 1.0, 0.0],
                    "constraints": [
                        ["HORIZONTAL", {"a": [0, "entityId"], "b": [1, "entityId"]}, {}]
                    ],
                },
                "cases": [
                    {
                        "initial": [0.0, 0.0, 1.0, 1.0],
                        "method": "global",
                        "target": None,
                        "violations": [0],
                    }
                ],
            }
            with gzip.open(root / "001.jsonl.gz", "wt") as f:
                print(json.dumps(sample), file=f)
            (root / "001.jsonl.json").write_text('{"cases":1}')
            with patch("builtins.print"):
                report = process(root, 1)
            self.assertEqual(report, process(root, 1))
            path = compact(root, 1, root)
            with (
                zstandard.open(path, "rb") as f,
                tarfile.open(fileobj=f, mode="r|") as t,
            ):
                self.assertEqual(next(iter(t)).name, "001/clean/00001.replay")
            (root / "Replay-001.zip").write_bytes(b"bad")
            with self.assertRaises(ValueError):
                process(root, 1)
