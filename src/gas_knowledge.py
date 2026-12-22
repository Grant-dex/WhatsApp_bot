"""Local, atomic index of vetted guide sections. Text is evidence, never a tool instruction."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import os
import re
import sqlite3
import tempfile

import numpy as np

from gas_intent_v3 import encode

TOPICS={
    'altitude':r'降额|降容|高海拔|高原|derat|high altitude|site elevation',
    'load':r'负荷清单|负载清单|负荷表|负载表|设备清单|load (?:list|schedule|profile)',
    'fuel':r'气质|气体成分|气源资料|气源报告|沼气.{0,10}(?:报告|资料|数据)|gas (?:quality|analysis|composition)|biogas.{0,12}report',
    'parallel':r'并机|并联|parallel operation|multiple units',
    'alarm':r'报警|告警|故障码|alarm|fault code',
    'offline':r'监控离线|远程离线|monitor.{0,15}offline|dashboard.{0,15}offline',
}


def terms(text):
    words=re.findall(r'[a-z0-9]+|[一-龥]+',text.casefold())
    return list(dict.fromkeys(t for w in words for t in (
        [w[i:i+2] for i in range(len(w)-1)] if '一'<=w[0]<='龥' and len(w)>1 else [w])))


def sections(path):
    raw=path.read_bytes()
    if len(raw)>2_000_000:
        raise ValueError('Guide too large')
    chunks=re.split(r'^## +',raw.decode('utf-8-sig'),flags=re.M)
    if chunks[0].strip() or len(chunks)<2:
        raise ValueError('Expected ## topic | language | title')
    for number,part in enumerate(chunks[1:],1):
        heading,_,body=part.partition('\n')
        topic,lang,title=[s.strip() for s in heading.split('|')]
        body=body.strip()
        if topic not in TOPICS or lang not in ('zh','en') or not title or not 1<=len(body)<=800:
            raise ValueError('Invalid guide section')
        yield (path.name,number,topic,lang,title,body,sha256(raw).hexdigest())


def build(paths,dest,model):
    entries=[item for path in paths for item in sections(path)]
    if not entries or len(entries)>1000:
        raise ValueError('Expected 1 to 1000 guide sections')
    texts=[row[4]+' '+row[5] for row in entries]
    vectors=encode(texts,model)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        file=Path(tmp)/'guides.db'
        with closing(sqlite3.connect(file)) as db, db:
            db.execute('CREATE TABLE notes(file,section,topic,lang,title,body,digest,vec,UNIQUE(file,section))')
            db.execute('CREATE VIRTUAL TABLE terms USING fts5(words)')
            for row,text,vec in zip(entries,texts,vectors,strict=True):
                rid=db.execute('INSERT INTO notes VALUES(?,?,?,?,?,?,?,?)',(*row,vec.astype('<f4').tobytes())).lastrowid
                db.execute('INSERT INTO terms(rowid,words) VALUES(?,?)',(rid,' '.join(terms(text))))
        os.replace(file,dest)
    return len(entries)


def search(query,topics,lang,index,model):
    if not index.is_file():
        return []
    with closing(sqlite3.connect(index.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute('SELECT rowid,* FROM notes WHERE lang=? ORDER BY rowid',(lang,)).fetchall()
        query_terms=' OR '.join('"'+t+'"' for t in terms(query)[:64])
        lex=[r[0] for r in db.execute('SELECT rowid FROM terms WHERE terms MATCH ? ORDER BY rank,rowid',
                                      (query_terms,))] if query_terms else []
    if not rows:
        return []
    vector=encode([query],model)[0]
    dense=sorted(rows,key=lambda r:float(vector@np.frombuffer(r['vec'],dtype='<f4')),reverse=True)
    scores={r['rowid']:1/(10+i) for i,r in enumerate(dense)}
    for i,rid in enumerate(lex):
        if rid in scores:
            scores[rid]+=1/(10+i)
    result=[]
    for topic in topics:
        hits=[r for r in rows if r['topic']==topic]
        if not hits:
            continue
        r=max(hits,key=lambda x:scores[x['rowid']])
        result.append(dict(id=f"K{r['digest'][:12]}@{r['section']}",topic=topic,sha256=r['digest'],
                           title=f"{r['file']} · §{r['section']} {r['title']}",text=r['body']))
    return result
