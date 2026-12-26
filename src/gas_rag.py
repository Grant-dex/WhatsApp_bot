"""Local, review-only retrieval for vetted, structured gas-set catalogs."""
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

import numpy as np

from gas_intent_v3 import encode

NO_MATCH = '没有同时满足所有已指定条件的目录型号'
FIELDS = {
    'Model': '型号', 'Fuel': '燃料', 'Rated power': '额定功率', 'Duty': '工况',
    'Frequency': '频率', 'Voltage': '电压', 'Dry weight': '干重',
}
ALIASES = {
    'Fuel': r'气源|燃料|燃气类型|fuel|combustible|carburant|combustível|kraftstoff|وقود',
    'Rated power': r'功率|出力|发多少电|千瓦|power|output|kilowatts?|kw(?![a-z])|potencia|puissance|leistung|potência|قدرة',
    'Duty': r'工况|运行方式|duty|service type|régime',
    'Frequency': r'频率|赫兹|cycles per second|frequency|hertz|hz(?![a-z])|frecuencia|fréquence|frequenz|frequência|تردد',
    'Voltage': r'电压|volts?|voltage|voltaje|tension|spannung|tensão|جهد',
    'Dry weight': r'干重|重量|多重|heavy|weight|weigh|mass|peso|poids|pèse.{0,25}à vide|gewicht|وزن',
}
# 目录里只有英文参数名。客户用其他语言写出参数名时补上英文，不再只靠向量排名（不同 CPU 上名次会变）。
FOREIGN = {
    'Fuel': r'combustible|carburant|combustível|kraftstoff|وقود',
    'Rated power': r'potencia|puissance|leistung|potência|قدرة',
    'Duty': r'régime',
    'Frequency': r'frecuencia|fréquence|frequenz|frequência|تردد',
    'Voltage': r'voltaje|tension|spannung|tensão|جهد',
    'Dry weight': r'peso|poids|pèse.{0,25}à vide|gewicht|وزن',
}
CODE = re.compile(r'(?<![a-z0-9])([a-z]{1,10})[-_]?(\d{2,6}[a-z]?)(?![a-z0-9_-])', re.I)
FUELS = {'Natural gas': 'natural gas|天然气', 'Biogas': 'biogas|沼气', 'LPG': 'lpg|液化石油气'}
DUTY = {'Continuous': 'continuous|prime continuous|连续|常用', 'Standby': 'standby|backup|备用'}
UNITS = {'Rated power':'kW', 'Frequency':'Hz', 'Voltage':'V', 'Dry weight':'kg'}
HEADERS = {label.casefold(): k for k, cn in FIELDS.items() for label in (k,cn)}


def clean(value):
    return unicodedata.normalize('NFKC', str(value)).strip().replace('‑','-').replace('–','-')


def validate(record):
    if set(record) != set(FIELDS):
        raise ValueError('Missing or duplicate catalog fields')
    code = CODE.fullmatch(record['Model'])
    if not code:
        raise ValueError('Invalid model code')
    record['Model'] = '-'.join(code.groups()).upper()
    for key, options in [('Fuel', FUELS), ('Duty', DUTY)]:
        hits = [v for v, pattern in options.items() if re.fullmatch(pattern, record[key], re.I)]
        if len(hits) != 1:
            raise ValueError('Invalid '+key)
        record[key] = hits[0]
    for key, unit in UNITS.items():
        m = re.fullmatch(r'(\d{1,7}(?:\.\d{1,3})?)\s*'+unit, record[key], re.I)
        if not m or float(m[1]) <= 0:
            raise ValueError('Invalid value or missing unit: '+key)
        record[key] = m[1]+' '+unit
    return record


def sheet_rows(rows):
    header = None
    for line, row in enumerate(rows, 1):
        cells = [clean(c) if c is not None else '' for c in row]
        if not any(cells):
            continue
        if header is None:
            header = [HEADERS.get(c.casefold()) for c in cells]
            if len(header) != len(FIELDS) or set(header) != set(FIELDS):
                raise ValueError('Expected one column for each catalog field')
        else:
            yield line, validate(dict(zip(header, cells, strict=True)))


def records(path):
    if path.suffix.lower() == '.pdf':
        from pdf_reader import PdfReader
        with path.open('rb') as stream:
            for page, obj in enumerate(PdfReader(stream).pages, 1):
                fields = {}
                for line in clean(obj.extract_text() or '').splitlines():
                    name, sep, val = line.partition(':')
                    key = HEADERS.get(name.strip().casefold())
                    if key and sep:
                        if key in fields:
                            raise ValueError(f'Duplicate {key} on page {page}')
                        fields[key] = val.strip()
                yield f'p.{page}', validate(fields)
    elif path.suffix.lower() == '.xlsx':
        from openpyxl import load_workbook
        with closing(load_workbook(path, read_only=True, data_only=False)) as book:
            for sheet in book:
                if sheet.sheet_state == 'visible':
                    for line, fields in sheet_rows(sheet.iter_rows(values_only=True)):
                        yield f'{sheet.title}!{line}', fields
    else:
        raise ValueError('Only .pdf and .xlsx are supported')


def build(paths, dest, model):
    entries, seen = [], set()
    for path in paths:
        digest = sha256(path.read_bytes()).hexdigest()
        count = 0
        for loc, record in records(path):
            count += 1
            code = record['Model']
            if code in seen:
                raise ValueError('Conflicting or duplicate model '+code)
            seen.add(code)
            for field in ALIASES:
                text = f"{code} | {field}: {record[field]}"
                entries.append((code,field,record[field],path.name,loc,digest,text))
        if not count:
            raise ValueError('Empty catalog: '+path.name)
    if not entries:
        raise ValueError('No documents')
    vectors = encode([e[-1] for e in entries], model)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Only replace the previous snapshot once all documents and vectors pass.
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        file = Path(tmp)/'index.db'
        with closing(sqlite3.connect(file)) as db, db:
            db.execute('CREATE TABLE facts(code,field,value,file,loc,digest,text,vec, UNIQUE(code,field))')
            db.execute('CREATE VIRTUAL TABLE words USING fts5(text)')
            for entry, vec in zip(entries, vectors, strict=True):
                rid = db.execute('INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)',
                                 (*entry,vec.astype('<f4').tobytes())).lastrowid
                db.execute('INSERT INTO words(rowid,text) VALUES(?,?)',(rid,entry[-1]))
            from gas_wiki import compile_pages
            compile_pages(db)
        os.replace(file,dest)
    return len(entries)


def rank(db, query, model, code=None):
    rows = db.execute('SELECT rowid,* FROM facts WHERE (? IS NULL OR code=?)',(code,code)).fetchall()
    if not rows:
        return []
    q = encode([query],model)[0]
    dense = sorted(rows,key=lambda r:float(np.frombuffer(r['vec'],dtype='<f4') @ q),reverse=True)
    terms = re.findall('[a-z0-9]+',query.casefold())
    terms += [w for f, label in FOREIGN.items() if re.search(label,query.casefold()) for w in f.casefold().split()]
    ids = {r['rowid'] for r in rows}
    lex = [r[0] for r in db.execute('SELECT rowid FROM words WHERE words MATCH ? ORDER BY rank,rowid',
                                    (' OR '.join('"'+t+'"' for t in sorted(set(terms))),)) if r[0] in ids] if terms else []
    scores = {r['rowid']: 1/(10+i) for i,r in enumerate(dense)}
    for i, rid in enumerate(lex):
        scores[rid] += .55/(10+i)
    return sorted(rows,key=lambda r:scores[r['rowid']],reverse=True)


def result(action, reason, draft='', facts=()):
    sources = [dict(id=f"D{r['digest'][:12]}@{r['rowid']}",title=f"{r['file']} · {r['loc']}",
                    text=r['text'],sha256=r['digest'],field=r['field'],code=r['code']) for r in facts]
    return dict(status='review' if draft else 'handoff', action=action, reason=reason,
                draft=draft, tools=['gas_rag_v4'], sources=sources)


def clarify(cn, fields):
    return result('clarify','信息不足，请核对后追问',
                  ('请补充'+fields[0]+'。') if cn else ('Could you confirm '+fields[1]+'?'))


def shortlist(rows, q, cn):
    matches = lambda opts: [k for k,v in opts.items() if re.search(v,q)]
    fuels, duties = matches(FUELS), matches(DUTY)
    power = re.findall(r'(\d+(?:\.\d+)?)\s*(kw(?![a-z])|千瓦|mw(?![a-z]))', q)
    hz = re.findall(r'(\d+)\s*(?:hz(?![a-z])|赫兹)',q)
    if (max(map(len,[fuels,duties,power,hz])) > 1 or
        re.search(r'kva|rpm|\d[,]\d|\d\s*(?:x|×|to|or|或)\s*\d|\d\s*v(?![a-z])|\d+\.\d+\s*hz|负载波动|改造|温度|温差|temperature|derating|天然气以外|非沼气|[<>±]|[-+]\d|\d\s*v\b|\d\s*伏|海拔|高原|altitude|启动|start|peak|峰值|并机|\d\s*[-~,，至到]\s*\d|不超过|at most|less than|not |不要|\d\s*m\b',q)):
        return result('handoff','存在额外工况或范围约束，请工程师核对')
    missing = [pair for values,pair in [(power,('所需功率（kW）','required power in kW')),
               (fuels,('燃气类型','fuel type')), (duties,('连续或备用工况','continuous or standby duty'))] if not values]
    if missing:
        return clarify(cn,('、'.join(p[0] for p in missing),', '.join(p[1] for p in missing)))
    number, unit = power[0]
    demand = float(number)*(1000 if unit=='mw' else 1)
    if not 0 < demand < 1e7:
        return result('handoff','功率值无效')
    groups = {}
    for r in rows:
        groups.setdefault(r['code'],{})[r['field']] = r
    choices = []
    for code, facts in groups.items():
        kw = float(facts['Rated power']['value'].split()[0])
        if (kw >= demand and facts['Fuel']['value']==fuels[0] and facts['Duty']['value']==duties[0]
                and (not hz or facts['Frequency']['value']==hz[0]+' Hz')):
            choices.append((kw,code))
    if not choices:
        return result('handoff',NO_MATCH)
    _, code = min(choices)
    selected = [groups[code][f] for f in ('Rated power','Fuel','Duty','Frequency')]
    values = ' / '.join(r['value'] for r in selected)
    text = (f'目录初筛候选 {code}（{values}），需工程师复核实际负载及现场条件。' if cn else
            f'Catalog candidate: {code} ({values}). Engineering review of load and site conditions is required.')
    return result('candidate','仅按目录做初筛，不能作为最终选型',text,selected)


def answer(question, index, model):
    q = clean(question).casefold()
    q = re.sub(r'(?<![a-z])(ng|bg|lp) +(\d{2,6}[a-z]?)(?![a-z0-9])', r'\1-\2', q)
    cn = bool(re.search('[一-龥]',q))
    if not q or len(q)>600 or re.search(r'运费|运期|尺寸|长度|保养|认证|认证书|dimensions|certif|shipping|报价|价格|多少钱|交期|质保|保修|折扣|合同|订单|退订|投诉|维修|噪声|噪音|耗气|price|cost|quote|discount|warranty|order|unsubscribe|delivery|repair|noise|consumption|ignore|忽略', q):
        return result('handoff','超出目录范围或涉及商务及联系意愿')
    codes = {'-'.join(m.groups()).upper() for m in CODE.finditer(q)}
    if len(codes)>1:
        return result('handoff','需分别核对多个型号')
    code = next(iter(codes),None)
    with closing(sqlite3.connect(index.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        rows = rank(db,q,model,code)
    if not rows:
        return result('handoff','目录中没有该型号')
    if code and re.search(r'选型|推荐|适合|recommend|suitable|instead|改成|能否|升级|定制',q):
        return result('handoff','指定型号的适用性或定制要求请工程师核对')
    if not code and re.search(r'选型|推荐|选哪|怎么选|recommend|select|which (?:model|unit|set)|\d\s*(?:kw|mw|千瓦)',q):
        return shortlist(rows,q,cn)
    fields = [f for f,v in ALIASES.items() if re.search(v,q)]
    if not fields:
        return result('handoff','未识别到可查证的参数')
    if not code:
        return clarify(cn,('机组型号','the exact model code'))
    # Only an explicit catalog label can rescue a miss outside the top three.
    picked = [r for i,r in enumerate(rows) if r['field'] in fields and
              (i < 3 or FIELDS[r['field']] in q or r['field'].casefold() in q or re.search(FOREIGN[r['field']],q))]
    if len(picked)!=len(fields):
        return result('handoff','缺少对应参数')
    text = code+' | '+'; '.join((FIELDS[r['field']] if cn else r['field'])+': '+r['value'] for r in picked)
    return result('answer','请对照来源核实参数',text,picked)
