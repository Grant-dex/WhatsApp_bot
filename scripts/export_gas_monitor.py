"""Self-contained, non-networked HTML for synthetic evaluation results only."""
import argparse
import json
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1]/'src/static/assets'


def export(folder, target):
    data = json.loads((folder/'monitor.json').read_text(encoding='utf8'))
    if data.get('synthetic') is not True:
        raise ValueError('Only benchmark data can be exported')
    report = json.loads((folder/'evaluation.json').read_text(encoding='utf8'))
    html = """<!doctype html><html lang="zh-CN"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>海外售前 · Agent 评测</title><style>
body{background:#f2f6f5;margin:0}main{max-width:1200px;margin:auto;padding:26px 22px 44px}
@media(max-width:620px){main{padding:16px 11px}}
""" + (ASSETS/'gas-monitor.css').read_text() + '</style><main></main><script>\n'
    html += (ASSETS/'gas-monitor.js').read_text()
    html += '\nconst initial=' + json.dumps(data).replace('<',r'\u003c') + ';\n'
    html += 'const report=' + json.dumps(report).replace('<',r'\u003c') + ';\n'
    html += """let snapshot=structuredClone(initial),changed=false;
async function query() {
  if(!changed) snapshot=structuredClone(initial);
  changed=false;
  return snapshot;
}
async function save(row,tag){
  row.feedback=tag;
  row.revision++;
  changed=true;
}
renderGasMonitor(document.querySelector('main'),snapshot,query,save,()=>true,report);
</script></html>"""
    target.write_text(html,encoding='utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('target',type=Path)
    args=p.parse_args()
    export(args.folder,args.target)
