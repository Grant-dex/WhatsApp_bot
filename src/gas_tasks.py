"""One current task per customer. Scheduling prepares drafts only, with no send capability."""
from datetime import datetime
import json
import os
import secrets
import time

from bot_state import is_paused, is_proactive_followups_enabled
from database import db_write, get_connection, customer_ai_paused
from gas_review import digest, tenant_ready, STALE
from presales_agent import _snapshot


def review_only():
    return os.getenv('GAS_V8')=='1'


def enabled():
    return review_only() and bool(os.getenv('WHATSAPP_GAS_V5_MODEL'))


def enqueue(cid,mid):
    if not enabled() or not tenant_ready():
        return
    with db_write() as db:
        db.execute("""INSERT INTO gas_tasks(customer_id,mid,state) VALUES(?,?,'queued')
            ON CONFLICT(customer_id) DO UPDATE SET state='queued',mid=excluded.mid,
            result=NULL,trace=NULL,due=NULL WHERE excluded.mid>gas_tasks.mid""",(cid,mid))


def record(db,cid,mid,trace,result):
    db.execute("""INSERT INTO gas_tasks(customer_id,mid,state,result,trace) VALUES(?,?,?,?,?)
        ON CONFLICT(customer_id) DO UPDATE SET mid=excluded.mid,state=excluded.state,
        trace=excluded.trace,result=excluded.result,due=NULL WHERE excluded.mid>=gas_tasks.mid""",
        (cid,mid,result['status'],json.dumps(result,ensure_ascii=False),trace))


def reviewed(db,cid,trace,decision,result):
    state='waiting' if decision=='approve' and result['action'] in ('clarify','candidate') else decision
    db.execute('UPDATE gas_tasks SET state=? WHERE customer_id=? AND trace=? AND state=?',
               (state,cid,trace,'review'))


def review(cid,mid,trace,decision):
    from gas_review import decide
    if not enabled() or not tenant_ready():
        return STALE
    # Only the latest displayed run can be claimed. Never store a reusable cleartext token.
    with db_write() as db:
        row=db.execute("""SELECT pending FROM gas_review r JOIN gas_tasks t USING(customer_id)
                 WHERE t.customer_id=? AND t.mid=? AND t.trace=? AND t.state='review'""",
                 (cid,mid,trace)).fetchone()
        if not row or not row[0]:
            return STALE
        pending=json.loads(row[0])
        if pending.get('trace')!=trace or pending['expires']<=time.time():
            return STALE
        token=secrets.token_urlsafe(24)
        pending['key']=digest(token)
        if not db.execute('UPDATE gas_review SET pending=? WHERE customer_id=? AND pending=?',
                          (json.dumps(pending),cid,row[0])).rowcount:
            return STALE
    return decide(cid,mid,token,decision)


def follow_text(result):
    import re
    cn=bool(re.search('[一-龥]',result['draft']))
    if result['action']=='clarify':
        return ('想跟进一下您的机组需求。' if cn else 'Following up on your generator enquiry. ')+result.get('ask',result['draft'])
    code=result['context']['model']
    return (f'关于之前初筛的 {code}，方便确认现场电压和负载清单吗？' if cn else
            f'Following up on the {code} shortlist. Could you confirm the site voltage and load list?')


def check(db,row,now):
    """Recheck identity, message order, delivery and customer status on every transition."""
    from send_service import is_quiet_hours
    cid=row['customer_id']
    def move(state,due=None):
        if row['state']==state and row['due']==due:
            return state
        db.execute('UPDATE gas_tasks SET state=?,due=? WHERE customer_id=? AND trace=? AND state=?',
                   (state,due,cid,row['trace'],row['state']))
        return state
    customer=db.execute('SELECT * FROM customers WHERE id=?',(cid,)).fetchone()
    if not customer or customer['status']!='active':
        return move('cancelled')
    messages=db.execute('SELECT * FROM conversations WHERE customer_id=? AND id>? ORDER BY id LIMIT 2',
                        (cid,row['mid'])).fetchall()
    if not messages:
        return 'waiting' if row['state']=='waiting' else move('cancelled')
    m=messages[0]
    result=json.loads(row['result'])
    if result.get('v11'):
        import gas_v11
        if gas_v11.flagged(db,result):
            return move('cancelled')
    if (len(messages)!=1 or m['direction']!='outbound' or m['send_kind']!='manual'
            or m['content']!=result['draft'] or m['status']!='sent'):
        if len(messages)==1 and m['status']=='pending' and row['state']=='waiting':
            return 'waiting'
        return move('cancelled')
    due=datetime.fromisoformat(m['sent_at']).timestamp()+48*3600
    dt=datetime.fromtimestamp(now)
    if (now<due or is_paused() or customer_ai_paused(dict(customer),dt)
            or not is_proactive_followups_enabled() or is_quiet_hours(dt)):
        return move('scheduled',due)
    return move('due',due)


def follow_decision(cid,trace,accept):
    if not enabled() or not tenant_ready():
        return STALE
    with db_write() as db:
        r=db.execute("SELECT * FROM gas_tasks WHERE customer_id=? AND trace=? AND state IN ('waiting','scheduled','due')",
                     (cid,trace)).fetchone()
        if not r or (accept and (r['state']!='due' or check(db,r,time.time())!='due')):
            return STALE
        if not db.execute('UPDATE gas_tasks SET state=? WHERE customer_id=? AND trace=? AND state=?',
                          ('completed' if accept else 'cancelled',cid,trace,r['state'])).rowcount:
            return STALE
        return dict(draft=follow_text(json.loads(r['result'])) if accept else '')


def tick(now=None):
    if not enabled() or not tenant_ready():
        return 0
    now=time.time() if now is None else now
    with db_write() as db:
        for r in db.execute("SELECT * FROM gas_tasks WHERE state IN ('waiting','scheduled','due')").fetchall():
            check(db,r,now)
        db.execute("UPDATE gas_tasks SET state='queued' WHERE state='running' AND due<?",(now,))
    if is_paused():
        return 0
    from presales_agent import preview
    count=0
    for row in get_connection().execute("""SELECT t.*,c.ai_paused_until FROM gas_tasks t JOIN customers c
             ON c.id=t.customer_id WHERE state='queued' AND c.status='active' ORDER BY mid""").fetchall():
        if count>=5 or is_paused():
            break
        cid,mid=row['customer_id'],row['mid']
        if customer_ai_paused(dict(row)):
            continue
        with db_write() as db:
            if not db.execute("UPDATE gas_tasks SET state='running',due=? WHERE customer_id=? AND mid=? AND state='queued'",
                              (now+120,cid,mid)).rowcount:
                continue
        count+=1
        try:
            preview(cid,mid)
        finally:
            with db_write() as db:
                db.execute("UPDATE gas_tasks SET state='handoff',due=NULL WHERE customer_id=? AND mid=? AND state='running'",
                           (cid,mid))
    return count


def workspace(cid=None):
    if not enabled() or not tenant_ready():
        return dict(enabled=False,rows=[])
    from gas_project import read
    import gas_flash, gas_v9, gas_v10
    v9=gas_v9.enabled()
    v10=v9 and gas_v10.enabled()
    v11=False
    if v10:
        import gas_v11
        v11=gas_v11.enabled()
    rows=[]
    with db_write() as db:
        data=db.execute("""SELECT t.*,c.name,c.status,m.content,m.direction,r.pending,
            (SELECT MAX(id) FROM conversations WHERE customer_id=t.customer_id) AS latest
            FROM gas_tasks t JOIN customers c ON c.id=t.customer_id
            JOIN conversations m ON m.id=t.mid AND m.customer_id=c.id
            LEFT JOIN gas_review r ON r.customer_id=t.customer_id
            WHERE (? IS NULL OR t.customer_id=?)
            ORDER BY t.mid DESC LIMIT 150""",(cid,cid)).fetchall()
        for r in data:
            if r['status']!='active':
                continue
            state=r['state']
            due=r['due']
            if state in ('waiting','scheduled','due'):
                state=check(db,r,time.time())
                due=db.execute('SELECT due FROM gas_tasks WHERE customer_id=?',(r['customer_id'],)).fetchone()[0]
            if state=='review':
                receipt=json.loads(r['pending'] or '{}')
                current=_snapshot(r['customer_id'])
                if (receipt.get('expires',0)<=time.time() or receipt.get('trace')!=r['trace']
                        or not current or current[0]!=r['mid']):
                    state='stale'
            result=json.loads(r['result'] or '{}')
            if v11 and state in ('review','due','scheduled','waiting','stale','handoff') and gas_v11.flagged(db,result):
                gas_v11.protect(result)
                state='handoff'
            rows.append(dict(cid=r['customer_id'],project=gas_v9.active(db,r['customer_id']) if v9 else None,latest=r['latest'],memory=read(db,r['customer_id']),name=r['name'],message=r['content'],mid=r['mid'],
                trace=r['trace'],state=state,result=result,due=due if state in ('scheduled','due') else None,
                follow=follow_text(result) if state in ('due','completed') else None))
    return dict(enabled=True,rows=rows,v9=v9,v10=v10,v11=v11,flash=gas_flash.enabled(),proactive=is_proactive_followups_enabled(),paused=is_paused())
