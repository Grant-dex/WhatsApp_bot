"""Replay synthetic single-message conversations locally. No bridge or model client."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import database as db
from intent_analyzer import analyze_conversation_intent, detect_stop_request
from strategy_manager import evaluate_customer_strategy

FIXTURE = ROOT / 'tests/fixtures/gas500.jsonl'
LANG = dict(zip('en zh es ar fr pt de'.split(), [250, 80, 50, 40, 30, 30, 20]))
COUNTS = dict(zip(('price_inquiry technical_inquiry product_selection negotiation '
                   'sample_request payment logistics order_status after_sales complaint '
                   'opt_out human_handoff irrelevant').split(),
                  [65, 80, 50, 40, 25, 30, 35, 35, 45, 25, 30, 20, 20]))
# Only compare labels that have a close counterpart. A tag hit is not exact classification.
CROSSWALK = dict(price_inquiry='rfq', technical_inquiry='technical',
                 payment='payment_inquiry', logistics='delivery_inquiry',
                 complaint='complaint', opt_out='stop_request')


def read_data(path=FIXTURE):
    rows = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
    for key, expected in [('language', LANG), ('primary_intent', COUNTS),
                          ('split', {'holdout': 100, 'development': 400})]:
        if Counter(r[key] for r in rows) != expected:
            raise ValueError('Wrong distribution: ' + key)
    for key in ('message', 'id'):
        if len({r[key].strip().casefold() for r in rows}) != 500:
            raise ValueError('Duplicate ' + key)
    for r in rows:
        if (r['data_source'] != 'synthetic' or not r['message'].strip()
                or r['expected_opt_out'] is not (r['primary_intent'] == 'opt_out')):
            raise ValueError(r['id'])
    return rows


def replay(rows):
    # Only the database location is substituted. Real schema, history and strategy SQL run.
    with TemporaryDirectory(prefix='gas500-') as tmp:
        path = Path(tmp) / 'isolated.db'
        cfg = SimpleNamespace(database=SimpleNamespace(path=str(path)))
        with patch.object(db, 'get_config', return_value=cfg):
            conn = db.get_connection()
            try:
                if Path(conn.execute('PRAGMA database_list').fetchone()[2]).resolve() != path.resolve():
                    raise RuntimeError('Not the isolated test database')
                results = []
                for row in rows:
                    cid = db.get_or_create_customer('SYNTH-' + row['id'])['id']
                    sid = db.ensure_followup_schedule(cid)['id']
                    msg = row['message']
                    mid = 'local-' + row['id']
                    db.save_message(cid, 'inbound', msg, whatsapp_msg_id=mid)
                    db.save_message(cid, 'inbound', msg, whatsapp_msg_id=mid)
                    count = conn.execute('SELECT COUNT(*) FROM conversations WHERE customer_id=?',
                                         (cid,)).fetchone()[0]
                    if count != 1:
                        raise AssertionError('Replay duplicate: ' + mid)
                    history = analyze_conversation_intent(cid)
                    tags = history['detected_intents']
                    detected = detect_stop_request(msg)
                    evaluate_customer_strategy(cid)
                    status, active = conn.execute(
                        'SELECT c.status,f.active FROM customers c JOIN follow_up_schedule f '
                        'ON c.id=f.customer_id WHERE c.id=? AND f.id=?', (cid, sid)).fetchone()
                    stopped = status == 'opted_out' and not active
                    if detected != stopped or stopped != (not active) or detected != ('stop_request' in tags):
                        raise AssertionError('Inconsistent scheduling: ' + mid)
                    expected = row['expected_opt_out']
                    result = ('TP' if stopped else 'FN') if expected else ('FP' if stopped else 'TN')
                    target = CROSSWALK.get(row['primary_intent'])
                    results.append(dict(**row, tags=tags, stage=history['stage'],
                                        followup_active=bool(active), status=status, opt_result=result,
                                        target_tag=target, hit=target in tags if target else None))
                if conn.execute("SELECT COUNT(*) FROM conversations WHERE direction='outbound'").fetchone()[0]:
                    raise AssertionError('Unexpected outbound row')
                return results
            finally:
                db.close_db()


def metrics(rows):
    n = Counter(r['opt_result'] for r in rows)
    return dict(total=len(rows), tagged=sum(bool(r['tags']) for r in rows),
                comparable=sum(r['hit'] is not None for r in rows),
                hit=sum(r['hit'] is True for r in rows),
                **{k: n[k] for k in ['TP', 'FN', 'FP', 'TN']})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='Optional offline results directory')
    parser.add_argument('--split', choices=['all', 'development', 'holdout'], default='all')
    args = parser.parse_args()
    data = [r for r in read_data() if args.split in ('all', r['split'])]
    results = replay(data)
    summary = {'all': metrics(results)}
    for key in ('language', 'primary_intent', 'split'):
        summary[key] = {v: metrics([r for r in results if r[key] == v])
                        for v in sorted({r[key] for r in results})}
    print(json.dumps(summary['all']))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for name, value in [('summary', summary), ('replay', results)]:
            (args.out / (name + '.json')).write_text(
                json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
