"""Tenant-local operational metrics. Never persist tool inputs, chat text or tokens."""
from collections import Counter
from contextvars import ContextVar
import json
from math import ceil
import time

from database import db_write, get_connection

_steps = ContextVar('gas_steps', default=None)
FEEDBACK = {'correct':'处理正确', 'intent':'意图误判', 'memory':'上下文错误',
            'retrieval':'检索错误', 'selection':'选型错误', 'order':'订单错误',
            'handoff':'转人工不当', 'wording':'话术需调整'}


def timed(name, fn, *args):
    steps = _steps.get()
    if steps is None:
        return fn(*args)
    start = time.perf_counter()
    success = False
    try:
        value = fn(*args)
        success = True
        return value
    finally:
        steps.append(dict(tool=name, ok=success, ms=elapsed(start)))


def elapsed(start):
    return round((time.perf_counter()-start)*1000, 3)


def observe(fn, *args):
    steps = []
    token = _steps.set(steps)
    start = time.perf_counter()
    try:
        result = fn(*args)
        return result, steps, elapsed(start)
    finally:
        _steps.reset(token)


def category(result):
    if result['action'] != 'handoff':
        return 'normal'
    reason = result['reason']
    for code, words in [
        ('exception', ('工具异常',)), ('policy', ('商务','联系意愿')),
        ('order', ('订单','单号')), ('conflict', ('多个','不一致','冲突')),
        ('catalog', ('目录','参数','型号','配置')), ('engineering', ('工况','工程师')),
    ]:
        if any(word in reason for word in words):
            return code
    return 'other'


def record(db, trace, cid, mid, result, steps, ms, expires):
    now = time.time()
    db.execute("""UPDATE gas_runs SET outcome=CASE WHEN expires<=? THEN 'expired' ELSE 'replaced' END
                  WHERE customer_id=? AND outcome='pending'""", (now,cid))
    db.execute("""INSERT INTO gas_runs
        (trace,customer_id,inbound_id,started,expires,action,outcome,reason,steps,ms,docs,orders_count)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (trace,cid,mid,now,expires,result['action'],
         'pending' if result['status']=='review' else result['status'],category(result),
         json.dumps(steps),ms,sum(s['id'].startswith('D') for s in result['sources']),
         sum(s['id'].startswith('O') for s in result['sources'])))


def finish(db, trace, decision):
    if trace:
        db.execute("UPDATE gas_runs SET outcome=?,reviewed=? WHERE trace=? AND outcome='pending'",
                   (decision,time.time(),trace))


def feedback(trace, tag, revision):
    from gas_review import tenant_ready
    if not tenant_ready() or tag not in FEEDBACK:
        return False
    with db_write() as db:
        return db.execute("""UPDATE gas_runs SET feedback=?,revision=revision+1
                             WHERE trace=? AND revision=?""",(tag,trace,revision)).rowcount == 1


def summary(rows):
    outcomes = Counter(r['outcome'] for r in rows)
    reviewed = outcomes['approve']+outcomes['reject']
    times = sorted(r['ms'] for r in rows)
    return dict(total=len(rows), reviewed=reviewed, outcomes=dict(outcomes),
                approval=round(100*outcomes['approve']/reviewed,1) if reviewed else None,
                p95=times[ceil(.95*len(times))-1] if times else None,
                feedback=dict(Counter(r['feedback'] for r in rows if r['feedback'])),
                reasons=dict(Counter(r['reason'] for r in rows if r['action']=='handoff')))


def dashboard(limit=200):
    from gas_review import tenant_ready
    if not tenant_ready():
        return None
    now = time.time()
    data = get_connection().execute("""
        SELECT r.trace,r.started,r.action,r.outcome,r.reason,r.steps,r.ms,r.docs,
               r.orders_count,r.reviewed,r.feedback,r.revision,r.expires,
               CASE WHEN r.outcome='pending' THEN
                 (SELECT id FROM conversations WHERE customer_id=r.customer_id
                  ORDER BY sent_at DESC,id DESC LIMIT 1) IS NOT r.inbound_id
               ELSE 0 END AS changed
        FROM gas_runs r ORDER BY r.rowid DESC LIMIT ?""",(limit,)).fetchall()
    rows = []
    for raw in data:
        r = dict(raw)
        changed, expires = r.pop('changed'),r.pop('expires')
        if r['outcome']=='pending':
            if changed:
                r['outcome']='stale'
            elif expires<=now:
                r['outcome']='expired'
        r['steps'] = json.loads(r['steps'])
        rows.append(r)
    return dict(rows=rows, labels=FEEDBACK, summary=summary(rows), limit=limit)
