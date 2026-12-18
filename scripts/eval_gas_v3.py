"""Compare V2 and V3 using the exact same messages and simulated follow-up actions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import eval_gas_v2 as v2
from eval_gas500 import COUNTS, LANG, FIXTURE, read_data, replay
import gas_intent_v3 as v3
from gas_intent_v2 import STOP

FRESH = FIXTURE.with_name('gas119.jsonl')


def datasets():
    for path, digest in [(FIXTURE, '4b2d9c2b825a51d77109adaa0954ab781e33a2e37983328da956943170d96136'),
                         (FRESH, '3de404688859b314e9f5234316d686fef091f16ea71581068cecb8733268c3d2')]:
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Fixture changed: ' + path.name)
    original = read_data()
    new = list(map(json.loads, FRESH.read_text(encoding='utf8').splitlines()))
    rows = original + new
    if any(len({r[key].casefold().strip() for r in rows}) != 619 for key in ['message', 'id']):
        raise ValueError('Duplicate fixture')
    pairs = Counter((r['language'], r['primary_intent']) for r in new if r['split']=='balanced')
    if pairs != Counter((lang, label) for lang in LANG for label in COUNTS):
        raise ValueError('Missing test pair')
    return ([r for r in original if r['split']=='development'],
            [r for r in original if r['split']=='holdout'] + new)


def embeddings(rows, model, cache, out):
    messages = [r['message'] for r in rows]
    key = sha256(json.dumps(messages).encode()).hexdigest()
    if model:
        x = v3.encode(messages, model)
        np.savez_compressed(out/'vectors.npz', vectors=x, key=key)
    else:
        with np.load(cache, allow_pickle=False) as f:
            if str(f['key']) != key:
                raise ValueError('Cache does not match ordered messages')
            x = f['vectors']
    if x.shape != (619,384) or not np.allclose(np.linalg.norm(x, axis=1), 1, atol=1e-5):
        raise ValueError('Invalid embeddings')
    return x


def run(out, model, cache):
    dev, test = datasets()
    out.mkdir(exist_ok=True, parents=True)
    x = embeddings(dev + test, model, cache, out)
    n = len(dev)
    base, old_meta = v2.predict(dev, test)
    new, new_meta = v3.predict(x[:n], [r['primary_intent'] for r in dev], x[n:])
    original = replay(test)
    with patch.dict(v2.intent_analyzer.INTENT_PATTERNS, stop_request=STOP):
        revised = replay(test)
    summary = dict(training=n, v2=old_meta, v3=new_meta)
    results = []
    for row, a, b, old, rev in zip(test, base[n:], new, original, revised, strict=True):
        assert row['id'] == old['id'] == rev['id']
        stop = not rev['followup_active']
        item = dict(**row, v1=not old['followup_active'], v2_rule=stop)
        for name, guess in [('v2', a), ('v3', b)]:
            item[name] = dict(**guess, review_or_stop=stop or guess['flag'],
                              action='pause' if stop else 'review' if guess['flag'] else 'unchanged')
        results.append(item)
    for split in ['holdout', 'balanced', 'stress', 'fresh']:
        group = [r for r in results if (r['split'] != 'holdout' if split == 'fresh' else r['split']==split)]
        summary[split] = {}
        for name in ['v2', 'v3']:
            report = v2.report([{**r, **r[name]} for r in group])
            summary[split][name] = report
            print(split, name, report['accuracy'], report['macro avg']['f1-score'],
                  report['top3_hit'], report['review_or_stop'])
    (out/'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    (out/'predictions.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n'
                                                 for r in results), encoding='utf8')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, required=True)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--model', type=Path)
    source.add_argument('--cache', type=Path)
    args = p.parse_args()
    run(args.out, args.model, args.cache)
