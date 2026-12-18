"""Offline comparison. Fit vocabulary and classifiers on development messages only."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from eval_gas500 import read_data, replay
import intent_analyzer
from gas_intent_v2 import STOP, classifier
import numpy as np
from sklearn.metrics import classification_report, confusion_matrix, fbeta_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict


def predict(dev, held):
    x = [r['message'] for r in dev]
    y = np.array([r['primary_intent'] for r in dev])
    test = [r['message'] for r in held]
    cv = StratifiedKFold(5, shuffle=True, random_state=42)
    output = []
    for target in (y, y == 'opt_out'):
        model = classifier()
        oof = cross_val_predict(model, x, target, cv=cv, method='predict_proba')
        model.fit(x, target)
        output.append((model.classes_, np.vstack([oof, model.predict_proba(test)])))
    (labels, scores), (_, binary) = output
    # The threshold affects only the simulated review queue.
    best, threshold = max((fbeta_score(y == 'opt_out', binary[:len(y), 1] >= t, beta=2), t)
                          for t in np.arange(10, 91) / 100)
    result = []
    for probs, p in zip(scores, binary[:, 1]):
        top = labels[probs.argsort()[::-1][:3]].tolist()
        result.append(dict(top3=top, score=float(p), flag=bool(p >= threshold)))
    return result, dict(threshold=float(threshold), development_oof_f2=float(best))


def report(rows):
    gold = [r['primary_intent'] for r in rows]
    pred = [r['top3'][0] for r in rows]
    result = classification_report(gold, pred, output_dict=True, zero_division=0)
    result['top3_hit'] = sum(g in r['top3'] for g, r in zip(gold, rows)) / len(rows)
    result['language_hits'] = {}
    for lang in sorted({r['language'] for r in rows}):
        group = [r for r in rows if r['language'] == lang]
        result['language_hits'][lang] = [sum(r['primary_intent'] == r['top3'][0] for r in group), len(group)]
    for key in ['v1', 'v2_rule', 'flag', 'review_or_stop']:
        tn, fp, fn, tp = confusion_matrix([g == 'opt_out' for g in gold],
                                         [r[key] for r in rows], labels=[False, True]).ravel().tolist()
        result[key] = dict(TP=tp, FN=fn, FP=fp, TN=tn, precision=tp/max(1,tp+fp),
                           recall=tp/max(1,tp+fn), f1=2*tp/max(1,2*tp+fp+fn))
    return result


def run(dest):
    data = read_data()
    dev, held = [[r for r in data if r['split'] == s] for s in ('development', 'holdout')]
    rows = dev + held
    guesses, summary = predict(dev, held)
    old = replay(rows)
    with patch.dict(intent_analyzer.INTENT_PATTERNS, stop_request=STOP):
        new = replay(rows)
    results = []
    for row, guess, a, b in zip(rows, guesses, old, new, strict=True):
        assert row['id'] == a['id'] == b['id']
        stop = not b['followup_active']
        results.append(dict(**row, **guess, v1=not a['followup_active'], v2_rule=stop,
                            review_or_stop=stop or guess['flag'],
                            decision='pause' if stop else 'review' if guess['flag'] else 'unchanged'))
    for key, group in [('development_oof', results[:len(dev)]), ('holdout', results[len(dev):])]:
        summary[key] = report(group)
    dest.mkdir(parents=True, exist_ok=True)
    (dest/'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    for name, subset in [('predictions', results), ('holdout_errors', [
            r for r in results[len(dev):] if r['primary_intent'] != r['top3'][0]
            or r['expected_opt_out'] != r['v2_rule'] or r['expected_opt_out'] != r['review_or_stop']])]:
        (dest/(name+'.jsonl')).write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n'
                                                for r in subset), encoding='utf8')
    print(json.dumps({k:v for k,v in summary['holdout'].items()
                      if k in ('accuracy','macro avg','top3_hit','language_hits','v1','v2_rule','flag','review_or_stop')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    run(parser.parse_args().out)
