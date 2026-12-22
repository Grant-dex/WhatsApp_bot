"""Read-only comparisons with grounded references and tenant-scoped editorial review."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

from config import get_data_dir
from database import get_connection,db_write
from gas_monitor import timed
from gas_rag import CODE, FIELDS, clean, rank, result
from gas_reply import CN
from gas_v9 import response
from gas_knowledge import TOPICS,search
from presales_agent import _ORDER

COLUMNS=('Rated power','Fuel','Duty','Frequency','Voltage','Dry weight')
SHEET=re.compile(r'参数表|规格书|技术资料|规格表|datasheet|data sheet|spec sheet|specifications',re.I)
COMPARE=re.compile(r'对比|比较|区别|差别|相比|versus|\bvs\b|compar|differ',re.I)


def enabled():
    from tenancy import current,load_tenant_env
    tenant=current()
    return (load_tenant_env(tenant.data_dir) if tenant else os.environ).get('GAS_V11')=='1'


def catalog(codes,query,model):
    path=get_data_dir()/'gas_v4.sqlite'
    pages=[]
    evidence=[]
    # A single reader pins the same snapshot for all models, wiki rows and ranked facts.
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        for code in codes:
            entry=db.execute('SELECT page FROM wiki WHERE code=?',(code,)).fetchone()
            if not entry:
                raise ValueError('Unknown model')
            page=json.loads(entry[0])
            rows=rank(db,query,model,code)
            by_field={r['field']:r for r in rows}
            if len(rows)!=len(COLUMNS) or page['code']!=code:
                raise ValueError('Incomplete evidence')
            for field in COLUMNS:
                row=by_field[field]
                if (page['digest']!=row['digest'] or page['facts'][field]!=row['value']
                        or row['text']!=f"{code} | {field}: {row['value']}"):
                    raise ValueError('Conflicting evidence')
                evidence.append(row)
            pages.append(page)
    return pages,result('answer','',facts=evidence)['sources']


def compare_text(pages,cn):
    lines=[]
    for page in pages:
        f=page['facts']
        values=[CN.get(f[k],f[k]) if cn else f[k] for k in COLUMNS]
        lines.append(page['code']+' · '+' / '.join(values))
    if len(pages)>1:
        diff=[FIELDS[k] if cn else k for k in COLUMNS if len({p['facts'][k] for p in pages})>1]
        if diff:
            lines.insert(0,('主要差异为'+'、'.join(diff)+'。') if cn else 'Differences include '+', '.join(diff)+'.')
    lines.append('请确认现场频率、电压和负荷曲线，再由工程师核对适用性。' if cn else
                 'Please confirm the site frequency, voltage and load profile for engineering review.')
    return '\n'.join(lines)


def screen(pages,extra):
    from gas_agent import slots_of,LIMITS
    from gas_v10 import site_values,normalize,NEGATIVE
    try:
        site,rest=site_values(normalize(extra))
        rest=rest.casefold()
        req=slots_of(rest)
    except ValueError:
        return '存在多组条件，请拆分项目并确认各项需求。'
    if NEGATIVE.search(rest) or LIMITS.search(rest) or not any([req,site]):
        return '已核对目录参数。请由工程师确认实际适用性。'
    lines=[]
    for page in pages:
        f=page['facts']
        reasons=[]
        for k,label in [('fuel','Fuel'),('duty','Duty'),('frequency','Frequency'),('voltage','Voltage')]:
            value=site.get(k) or req.get(k)
            if value and value!=f[label]:
                reasons.append(FIELDS[label]+'不符')
        if 'power' in req:
            n,unit=req['power'].split()
            if float(n)*(1000 if unit=='MW' else 1)>float(f['Rated power'].split()[0]):
                reasons.append('额定功率低于目标')
        for k,label in [('load','常用负荷'),('peak','峰值或启动负荷')]:
            if k in site and float(site[k].split()[0])>float(f['Rated power'].split()[0]):
                reasons.append(label+'高于目录额定功率')
        lines.append(page['code']+' · '+('、'.join(reasons) or '已给条件中未发现目录参数冲突，仍需工程复核'))
    lines.append('仅对照本条消息中的明确参数。需核对持续负荷、启动负荷和厂家降额曲线。')
    return '\n'.join(lines)


def lookup(text):
    q=clean(text)
    if re.search(r'燃气泄漏|漏气|燃气报警|气体报警|紧急|急需|起火|gas (?:leak|detector alarm)|emergency|alarm[ae]? (?:de |di )?gas|fuga de gas|fuite de gaz|gasleck|تسرب الغاز',q,re.I):
        return response('handoff','紧急求助',reason='疑似紧急求助，请人工优先接手。未生成处置建议。')
    if _ORDER.search(q):
        return None
    cn=bool(re.search('[一-龥]',q))
    codes=list(dict.fromkeys('-'.join(m.groups()).upper() for m in CODE.finditer(q)))
    topics=[t for t,p in TOPICS.items() if re.search(p,q,re.I)]
    compare=bool(COMPARE.search(q))
    sheet=bool(SHEET.search(q))
    if topics and re.search(r'同行|比你低|让价|能跟吗|match their|competitor|cheaper',q,re.I):
        return response('handoff','商务核对',reason='涉及商务条件，请销售核对。')
    if not (topics or compare or sheet or len(codes)>1):
        return None
    if compare and len(codes)<2 and not topics:
        return response('handoff','机型对比',reason='请给出要比较的两个或三个完整型号。')
    if sheet and not codes and not topics:
        return response('clarify_intent','确认型号','请提供完整型号，我会按规格书核对参数。' if cn else 'Which model code should I check?')
    if len(codes)>3 or len(topics)>2:
        return response('handoff','拆分问题',reason='请分次核对，每次最多三个型号、两个资料主题。')
    model=Path(os.environ['WHATSAPP_GAS_V5_MODEL'])
    pages,sources=[],[]
    if codes:
        try:
            pages,sources=timed('catalog_check',catalog,codes,q,model)
        except (ValueError,KeyError,TypeError,sqlite3.Error):
            return response('handoff','资料待核实',reason='型号不存在、资料缺失或 Wiki 与规格不一致，请人工核对。')
    notes=[]
    if topics:
        notes=timed('guide_search',search,q,topics,'zh' if cn else 'en',get_data_dir()/'gas_guides.sqlite',model)
        if len(notes)!=len(topics):
            return response('handoff','资料待核实',reason='缺少对应语言或主题的已审核资料，请交人工核实。')
    # Only plain catalog requests can produce reviewable drafts. Never send case text as an answer.
    extra=CODE.sub(' ',q)
    limited=bool(topics or re.search(r'\d|适合|可否|能否|推荐|替代|可以用|怎么选|并网|安装|选型|suitable|should|recommend|replace|install|compatible|can\b',extra,re.I))
    if re.search(r'燃料选择|备用|连续运行|天然气|沼气|standby|continuous|natural gas|biogas',extra,re.I):
        limited=True
    if len(codes)>1 and not (compare or sheet):
        limited=True
    label='机型对比' if len(codes)>1 else '资料查询' if topics else '规格查询'
    draft=compare_text(pages,cn) if pages and not limited else ''
    if (len(notes)==1 and not pages and topics[0] in ('load','fuel','parallel')
            and re.search(r'哪些|资料清单|如何准备|怎么准备|what (?:records|documents|information)|what do you need',q,re.I)
            and not re.search(r'\d|能否|适合|推荐|安全|repair|safe|recommend',q,re.I)):
        draft=notes[0]['text']
        limited=False
    v=response('answer' if draft else 'handoff',label,draft)
    v.update(locked=True,sources=sources+notes,comparison=pages)
    if pages:
        v['wiki']=pages[0]
        if len(pages)==1 and draft:
            v['context']={'model':codes[0]}
        v['tools'].append('catalog_check')
        v['events'].append(dict(tool='catalog_check',outcome='verified',note='逐项比对规格库、知识页和文件摘要'))
    if notes:
        v['tools'].append('guide_search')
        v['events'].append(dict(tool='guide_search',outcome='verified',note='按关键词与语义联合检索资料章节'))
    if limited:
        v['advice']='\n\n'.join(n['text'] for n in notes) or screen(pages,extra)
        v['next_step']='核对现场记录，交售后工程师处理' if set(topics)&{'alarm','offline'} else '补齐现场条件，交工程师复核'
    return v


def keys(v):
    return [s['id'] for s in v.get('sources',[]) if s['id'].startswith(('D','K'))]


def flagged(db,v):
    ids=keys(v)
    if not ids:
        return []
    marks=','.join('?' for _ in ids)
    return [dict(r) for r in db.execute(f"""SELECT id,source,title,note,state FROM gas_corrections
        WHERE source IN ({marks}) AND state IN ('pending','accepted') ORDER BY id DESC""",ids)]


def protect(v):
    v['v11']=True
    flags=flagged(get_connection(),v)
    if flags:
        v.update(action='handoff',status='handoff',locked=True,draft='',intent='资料待核实',
                 reason='引用资料有纠错记录，暂缓使用原回复。',next_step='查看纠错记录，核实后重新导入资料')
        for key in ('advice','suggestion','ask'):
            v.pop(key,None)
    return v


def allowed():
    from gas_tasks import enabled as running
    from gas_review import tenant_ready
    import gas_v9,gas_v10
    return running() and tenant_ready() and gas_v9.enabled() and gas_v10.enabled() and enabled()


def corrections():
    if not allowed():
        return []
    return [dict(r) for r in get_connection().execute("""SELECT id,title,source,excerpt,note,state
        FROM gas_corrections WHERE state!='rejected' ORDER BY state='pending' DESC,id DESC LIMIT 100""")]


def submit(cid,mid,trace,source,note):
    from gas_v9 import PRIVATE
    if not allowed() or not note.strip() or PRIVATE.search(note):
        return {'error':'请检查服务状态，仅提交不含联系方式的纠错说明。'}
    with db_write() as db:
        row=db.execute("""SELECT result FROM gas_tasks WHERE customer_id=? AND mid=? AND trace=?
            AND mid=(SELECT MAX(id) FROM conversations WHERE customer_id=?)""",(cid,mid,trace,cid)).fetchone()
        v=json.loads(row[0]) if row and row[0] else {}
        if not v.get('v11') or source not in keys(v):
            return {'error':'该引用已失效，请刷新后重试。'}
        ref=next(s for s in v['sources'] if s['id']==source)
        saved=db.execute("""INSERT OR IGNORE INTO gas_corrections(source,title,excerpt,note,state)
                            VALUES(?,?,?,?,'pending')""",(source,ref['title'],ref['text'],note.strip()))
        if not saved.rowcount:
            return {'error':'该引用已有纠错，请先查看审核记录。'}
        return {'ok':True,'id':saved.lastrowid}


def review(note_id,decision):
    if not allowed() or decision not in ('accepted','rejected'):
        return {'error':'无法审核'}
    with db_write() as db:
        changed=db.execute("""UPDATE gas_corrections SET state=? WHERE id=? AND state='pending'""",
                           (decision,note_id))
        return {'ok':True} if changed.rowcount else {'error':'该纠错已处理或不存在。'}
