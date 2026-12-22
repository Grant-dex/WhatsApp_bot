"""Compile linked catalog pages inside the same atomic snapshot as the RAG index."""
from contextlib import closing
import json
import sqlite3


def compile_pages(db):
    db.execute('CREATE TABLE wiki(code TEXT PRIMARY KEY,page TEXT NOT NULL)')
    models = {}
    for code,field,value,file,loc,digest in db.execute('SELECT code,field,value,file,loc,digest FROM facts'):
        item=models.setdefault(code,dict(code=code,source=f'{file} · {loc}',digest=digest,facts={}))
        item['facts'][field]=value
    for code,item in models.items():
        f=item['facts']
        peers=[c for c,o in models.items() if c!=code and o['facts']['Fuel']==f['Fuel']]
        item.update(related=peers,summary=f"{f['Fuel']} · {f['Duty']} · {f['Rated power']} · {f['Frequency']}")
        db.execute('INSERT INTO wiki VALUES(?,?)',(code,json.dumps(item,ensure_ascii=False)))


def page(index, code):
    with closing(sqlite3.connect(index.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wiki'").fetchone():
            return None
        row=db.execute('SELECT page FROM wiki WHERE code=?',(code,)).fetchone()
        return json.loads(row[0]) if row else None
