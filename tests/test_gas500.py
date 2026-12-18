"""Fixture integrity and integration smoke tests. Do not enshrine current misses."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Gas500Tests(unittest.TestCase):
    def test_replay_and_partition(self):
        # The CLI keeps the application configuration and connection pool out of this process.
        with tempfile.TemporaryDirectory() as dest:
            subprocess.run([sys.executable, str(ROOT / "scripts/eval_gas500.py"),
                            "--out", dest], check=True, capture_output=True, text=True)
            rows = json.loads((Path(dest) / "replay.json").read_text(encoding="utf8"))
        self.assertEqual(len(rows), 500)
        self.assertEqual(len({r["id"] for r in rows}), 500)
        total = Counter(r['primary_intent'] for r in rows)
        held = Counter(r['primary_intent'] for r in rows if r['split'] == 'holdout')
        self.assertEqual(held, {k: v // 5 for k, v in total.items()})
        self.assertEqual([r['opt_result'] for r in rows if r['message'] == '退订'], ['TP'])
        self.assertEqual([r['opt_result'] for r in rows if r['message'] == 'GX-300 not working since power cut. can you open a ticket?'], ['TN'])
        for r in rows:
            self.assertEqual(r['status'] == 'opted_out', not r['followup_active'])
            self.assertEqual(r['expected_opt_out'], r['opt_result'] in ('TP', 'FN'))
