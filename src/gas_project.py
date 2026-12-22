"""One active project per tenant customer. Keep explicit requirements, never generated facts."""
import json
import re

from database import get_connection
from gas_agent import RESET, CORRECT, LIMITS, HZ, POWER, guard_reason, slots_of
from gas_rag import CODE, clean
from presales_agent import _ORDER


def read(db,cid):
    row=db.execute('SELECT * FROM gas_project WHERE customer_id=?',(cid,)).fetchone()
    return json.loads(row['facts']) if row else {}


def turn(db,cid,mid):
    row=db.execute('SELECT mid,previous_mid FROM gas_project WHERE customer_id=?',(cid,)).fetchone()
    if not row:
        return 0
    return row['previous_mid'] if row['mid']==mid else row['mid']


def prior(cid,mid,short_term,*,include_profile=False):
    row=get_connection().execute('SELECT * FROM gas_project WHERE customer_id=?',(cid,)).fetchone()
    if not row:
        return short_term
    # Approval and re-planning see the same pre-turn data as the first preview.
    facts=json.loads(row['prior'] if row['mid']==mid else row['facts'])
    state={k:f['value'] for k,f in facts.items()}
    core={k:v for k,v in state.items() if k in ('power','frequency','fuel','duty')}
    if not include_profile:
        state=core
    if all(short_term.get(k)==v for k,v in core.items()):
        state.update({k:v for k,v in short_term.items() if k in ('pending_field','model')})
    return state


def remember(db,cid,mid,question,result):
    old=db.execute('SELECT mid,facts FROM gas_project WHERE customer_id=?',(cid,)).fetchone()
    if old and old['mid']>=mid:
        return
    facts=json.loads(old['facts']) if old else {}
    q=clean(question).casefold()
    if RESET.search(q):
        facts={}
        q=RESET.split(q)[-1]
        db.execute('UPDATE gas_review SET approved=NULL WHERE customer_id=?',(cid,))
    before=json.dumps(facts,ensure_ascii=False)
    if ((result['action'] in ('clarify','candidate') or result.get('unmatched')) and 'collect_requirements' in result['tools']
            and not guard_reason(q) and not CODE.search(q) and not LIMITS.search(q)
            and not _ORDER.search(q) and not re.search(r'\d',HZ.sub('',POWER.sub('',q)))):
        try:
            values=slots_of(q)
        except ValueError:
            values={}
        for key,value in values.items():
            if result['context'].get(key)!=value:
                continue
            if key in facts and facts[key]['value']!=value and not (
                CORRECT.search(q) or re.search(r'调整|修改|换为|改用|改到|switch|make it',q)
            ):
                continue
            facts[key]=dict(value=value,source=mid)
    if result.get('v10'):
        for key,value in result.get('explicit',{}).items():
            if facts.get(key,{}).get('value')!=value:
                facts[key]=dict(value=value,source=mid)
    db.execute("""INSERT INTO gas_project(customer_id,mid,previous_mid,prior,facts) VALUES(?,?,?,?,?)
        ON CONFLICT(customer_id) DO UPDATE SET mid=excluded.mid,previous_mid=excluded.previous_mid,prior=excluded.prior,
        facts=excluded.facts WHERE excluded.mid>gas_project.mid""",
        (cid,mid,old[0] if old else 0,before,json.dumps(facts,ensure_ascii=False)))
