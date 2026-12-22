"""Single-use, tenant-local review receipts for V5. No bridge or outbound imports."""
from hashlib import sha256
import json
import logging
import gas_monitor
import os
import secrets
import time

from config import get_config
from database import db_write, get_connection
from pathlib import Path
from tenancy import current
from presales_agent import _snapshot

logger = logging.getLogger(__name__)
STALE = {'error':'草稿已失效、已审核或依据已变化，请重新生成'}
REVIEW_SECONDS = 600
MEMORY_SECONDS = 86400


def tenant_ready():
    tenant = current()
    if not tenant:
        return True
    # The general configuration loader can fall back to a global database.
    return (tenant.config_path.is_file() and
            Path(get_config().database.path).resolve().is_relative_to(tenant.data_dir.resolve()))


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def memory(cid):
    db = get_connection()
    saved = db.execute('SELECT approved FROM gas_review WHERE customer_id=?',(cid,)).fetchone()
    if not saved or not saved[0]:
        return {}
    receipt = json.loads(saved[0])
    if receipt['expires'] <= time.time():
        return {}
    # Require an exact, confirmed manual answer immediately after the approved inbound.
    rows = db.execute('SELECT id,direction,status,send_kind,content FROM conversations '
                      'WHERE customer_id=? AND id>? ORDER BY id LIMIT 12',
                      (cid,receipt['inbound'])).fetchall()
    if (len(rows)<2 or rows[0]['direction']!='outbound' or rows[0]['send_kind']!='manual'
            or rows[0]['status']!='sent' or digest(rows[0]['content'])!=receipt['body']
            or any(r['direction']!='inbound' for r in rows[1:])):
        return {}
    return receipt['state']


def recompute(cid, initial, replay=None):
    try:
        from gas_agent import plan
        from gas_tasks import enabled
        if enabled():
            import gas_v9
            if gas_v9.enabled():
                import gas_v10
                if gas_v10.enabled():
                    import gas_v11
                    result=gas_v10.run(cid,initial,replay)
                    return gas_v11.protect(result) if gas_v11.enabled() else result
                direct=gas_v9.immediate(initial[1])
                if direct:
                    return direct
                from gas_project import prior
                previous=prior(cid,initial[0],gas_monitor.timed('read_context', memory, cid))
                return gas_v9.run(cid,initial,previous,replay)
        previous = gas_monitor.timed('read_context', memory, cid)
        if enabled():
            from gas_v8 import run
            from gas_project import prior
            previous=prior(cid,initial[0],previous)
            return run(cid,initial[1],previous,replay=replay)
        version = os.getenv('GAS_V7_PROMPT','off')
        if replay is not None or version in ('a','b'):
            from gas_v7 import run
            return run(cid, initial[1], previous, version=version, replay=replay)
        return plan(cid, initial[1], previous)
    except Exception as exc:
        logger.warning('Local planner unavailable: %s',type(exc).__name__)
        return dict(action='handoff',status='handoff',reason='本地工具异常，请人工核对',
                    draft='',sources=[],context={},changes=[],tools=[])


def audit(db, cid, mid, event, result):
    context = dict(inbound_id=mid, action=result['action'], tools=result['tools'],
                   sources=[s['id'] for s in result['sources']])
    db.execute('INSERT INTO agent_decisions(customer_id,decision_type,reasoning,context) '
               'VALUES(?,?,?,?)',(cid,'gas_v5_'+event,event,json.dumps(context)))


def fingerprint(result):
    if result.get('engine')=='v8':
        # Tool order and retry count may differ during replay. Bind every presented fact.
        return digest({k:v for k,v in result.items() if k not in ('tools','events')})
    return digest(result)


def prepare(cid, initial):
    result, steps, ms = gas_monitor.observe(recompute,cid,initial)
    planner = result.pop('planner', None)
    if planner:
        for step in steps:
            if step['tool'] in ('llm_plan','v9_intent'):
                step['usage'] = planner
    baseline = None
    if result.get('engine')=='v8':
        import gas_flash
        if gas_flash.enabled() and not result.get('locked') and (not result.get('v9') or result['action'] in ('candidate','clarify','answer')
                                    or result.get('consult') or result.get('unmatched')):
            from gas_project import prior
            baseline = fingerprint(result)
            previous = prior(cid,initial[0],memory(cid))
            usage={} if result.get('v9') else None
            _, extra, elapsed = gas_monitor.observe(gas_flash.enhance,result,initial[1],previous,usage)
            if usage and extra:
                extra[-1]['usage']=dict(version='v9',route='reply',**usage)
            steps.extend(extra)
            ms += elapsed
    trace = secrets.token_hex(16)
    expires = time.time()+REVIEW_SECONDS
    mid = initial[0]
    token = secrets.token_urlsafe(24)
    pending = None
    if result['status']=='review':
        pending = json.dumps(dict(key=digest(token), inbound=mid, fingerprint=fingerprint(result),baseline=baseline,
                                  expires=expires,trace=trace,engine=result.get('engine'),
                                  v11=result.get('v11',False),v10=result.get('v10',False),v9=result.get('v9',False),route=result.get('decision') or (
                                      planner['route'] if planner else ('local' if result.get('engine')=='v8' else None))))
    with db_write() as db:
        if _snapshot(cid)!=initial:
            return STALE
        db.execute('INSERT INTO gas_review(customer_id,pending) VALUES(?,?) '
                   'ON CONFLICT(customer_id) DO UPDATE SET pending=excluded.pending',(cid,pending))
        from gas_tasks import enabled,record
        if enabled():
            if result.get('v9'):
                from gas_v9 import remember
            else:
                from gas_project import remember
            remember(db,cid,mid,initial[1],result)
            record(db,cid,mid,trace,result)
        gas_monitor.record(db,trace,cid,mid,result,steps,ms,expires)
        audit(db,cid,mid,result['status'],result)
    return dict(**result,inbound_id=mid,trace_id=trace,review_token=token if pending else None,
                planner=planner)


def decide(cid, mid, token, decision):
    if not tenant_ready() or not os.environ.get('WHATSAPP_GAS_V5_MODEL') or decision not in ('approve','reject'):
        return STALE
    initial = _snapshot(cid)
    if not initial or initial[0]!=mid:
        return STALE
    saved = get_connection().execute('SELECT pending FROM gas_review WHERE customer_id=?',(cid,)).fetchone()
    if not saved or not saved[0]:
        return STALE
    pending = json.loads(saved[0])
    if (pending['inbound']!=mid or pending['expires']<=time.time()
            or not secrets.compare_digest(pending['key'], digest(token))):
        return STALE
    from gas_tasks import enabled,reviewed
    if (pending.get('engine')=='v8')!=enabled():
        return STALE
    if enabled():
        import gas_v9
        import gas_v10
        if pending.get('v10'):
            import gas_v11
            if bool(pending.get('v11'))!=gas_v11.enabled():
                return STALE
        if bool(pending.get('v10'))!=(gas_v9.enabled() and gas_v10.enabled()):
            return STALE
        if bool(pending.get('v9'))!=gas_v9.enabled():
            return STALE
    # Never ask the model twice. Re-run only local reads bound to the preview.
    if pending.get('route'):
        result = recompute(cid,initial,replay=pending['route'])
    elif os.getenv('GAS_V7_PROMPT') in ('a','b'):
        return STALE
    else:
        result = recompute(cid,initial)
    with db_write() as db:
        if _snapshot(cid)!=initial or pending['expires']<=time.time():
            return STALE
        # Compare-and-swap prevents duplicate acceptance across tabs or competing reviews.
        cursor = db.execute('UPDATE gas_review SET pending=NULL WHERE customer_id=? AND pending=?',
                            (cid,saved[0]))
        if not cursor.rowcount:
            return STALE
        if decision=='approve':
            if pending.get('baseline'):
                # Recheck the original local evidence and the exact text shown in this tenant.
                stored=db.execute("SELECT result FROM gas_tasks WHERE customer_id=? AND mid=? AND trace=? AND state='review'",
                                  (cid,mid,pending['trace'])).fetchone()
                if not stored or fingerprint(result)!=pending['baseline']:
                    gas_monitor.finish(db,pending['trace'],'stale')
                    return STALE
                result=json.loads(stored[0])
            if fingerprint(result)!=pending['fingerprint'] or result['status']!='review':
                gas_monitor.finish(db,pending.get('trace'),'stale')
                audit(db,cid,mid,'stale',result)
                return STALE
            if pending.get('v11') and gas_v11.flagged(db,result):
                gas_monitor.finish(db,pending['trace'],'stale')
                return STALE
            for source in result['sources']:
                if source['id'].startswith('O'):
                    orders = db.execute('SELECT id,status,updated_at FROM orders WHERE customer_id=? LIMIT 2',
                                        (cid,)).fetchall()
                    if len(orders)!=1 or tuple(orders[0])!=(int(source['id'][1:]),source['text'],source['updated_at']):
                        gas_monitor.finish(db,pending.get('trace'),'stale')
                        audit(db,cid,mid,'stale',result)
                        return STALE
            approved = dict(inbound=mid,body=digest(result['draft']),state=result['context'],
                            expires=time.time()+MEMORY_SECONDS*(7 if enabled() else 1))
            db.execute('UPDATE gas_review SET approved=? WHERE customer_id=?',(json.dumps(approved),cid))
        if enabled():
            reviewed(db,cid,pending['trace'],decision,result)
        gas_monitor.finish(db,pending.get('trace'),decision)
        audit(db,cid,mid,decision,result)
    return dict(decision=decision,draft=result['draft'] if decision=='approve' else '')
