import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("sklearn"), "Install requirements-gas-v2.txt")
class GasV2Tests(unittest.TestCase):
    def test_isolated_replay(self):
        with tempfile.TemporaryDirectory() as dest:
            subprocess.run([sys.executable, str(ROOT/'scripts/eval_gas_v2.py'),
                            '--out', dest], check=True)
            rows = list(map(json.loads, (Path(dest)/'predictions.jsonl').read_text().splitlines()))
            summary = json.loads((Path(dest)/'summary.json').read_text())
        self.assertEqual(len({r['id'] for r in rows}), 500)
        self.assertEqual(sum(r['split'] == 'holdout' for r in rows), 100)
        self.assertEqual(summary['holdout']['v1']['FN'], 5)
        for r in rows:
            self.assertEqual(len(set(r['top3'])), 3)
            self.assertEqual(r['decision'] == 'pause', r['v2_rule'])
            self.assertEqual(r['flag'], r['score'] >= summary['threshold'])
            self.assertEqual(r['review_or_stop'], r['flag'] or r['v2_rule'])

    def test_stop_context(self):
        import re
        sys.path.insert(0, str(ROOT/'src'))
        try:
            from gas_intent_v2 import STOP
        finally:
            sys.path.pop(0)
        for msg in ['Emergency stop button?', 'Remove VAT please', 'Can you stop the engine?']:
            self.assertFalse(any(re.search(p, msg.lower()) for p in STOP))
        for msg in ['STOP', '请不要再联系我', 'unsubscribe', 'Do not contact us']:
            self.assertTrue(any(re.search(p, msg.lower()) for p in STOP))
