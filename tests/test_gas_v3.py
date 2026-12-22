import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec('sklearn'), 'Install requirements-gas-v2.txt')
class GasV3Tests(unittest.TestCase):
    def test_holdout_separation(self):
        source = """
from eval_gas_v3 import datasets
train, test = datasets()
assert len(train)==400 and len(test)==219
assert all(r['split']=='development' for r in train)
assert not {r['message'] for r in train}.intersection(r['message'] for r in test)
assert sum(r['expected_opt_out'] for r in test[100:])==21
"""
        subprocess.run([sys.executable, '-c', source], cwd=ROOT/'scripts', check=True)

    def test_cache_guard(self):
        source = """
from eval_gas_v3 import datasets, embeddings
import numpy as np
from pathlib import Path
import sys
file = Path(sys.argv[1])/'bad.npz'
np.savez(file, key='outdated')
try:
    embeddings(datasets()[0], None, file, file.parent)
except ValueError as e:
    assert 'Cache does not match' in str(e)
else:
    raise AssertionError('Accepted a stale cache')
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, '-c', source, tmp], cwd=ROOT/'scripts', check=True)

    @unittest.skipUnless((ROOT/'vectors.npz').exists(), 'Use the exported evaluation bundle')
    def test_export_reproduction(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(ROOT/'scripts/eval_gas_v3.py'), '--cache',
                            str(ROOT/'vectors.npz'), '--out', tmp], check=True, capture_output=True)
            rows = list(map(json.loads, (Path(tmp)/'predictions.jsonl').read_text().splitlines()))
            reference = list(map(json.loads, (ROOT/'predictions.jsonl').read_text().splitlines()))
            self.assertEqual(len(rows), 219)
            for actual, expected in zip(rows, reference, strict=True):
                self.assertEqual(actual['id'], expected['id'])
                for name in ['v2','v3']:
                    self.assertEqual(actual[name]['top3'], expected[name]['top3'])
                    self.assertEqual(actual[name]['action'], expected[name]['action'])
                    if actual[name]['action']=='pause':
                        self.assertTrue(actual['v2_rule'])
