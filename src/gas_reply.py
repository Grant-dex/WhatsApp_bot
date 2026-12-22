"""Customer wording for V8. Only describe options; never size an installation."""
from contextlib import closing
from decimal import Decimal
import re
import sqlite3

from gas_rag import result as catalog_result

CN = {'Natural gas':'天然气','Biogas':'沼气','LPG':'液化石油气',
      'Continuous':'连续运行','Standby':'备用'}
QUESTIONS = {
    'power': ('需要多大的发电功率（kW）？','What output do you need in kW?'),
    'fuel': ('现场用的是天然气、沼气，还是其他气源？','Will you use natural gas, biogas or another fuel?'),
    'duty': ('机组平时持续供电，还是只在停电时备用？','Is this for continuous duty or standby during outages?'),
}


def ceiling(index, kw):
    if not index.is_file():
        return None
    with closing(sqlite3.connect(index.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        row=db.execute("""SELECT rowid,* FROM facts WHERE field='Rated power'
                         ORDER BY CAST(value AS REAL) DESC,code LIMIT 1""").fetchone()
    if row and Decimal(row['value'].split()[0])<kw:
        return row


def clarify(v,cn,index):
    ctx=v['context']
    missing=[k for k in QUESTIONS if k not in ctx]
    questions=''.join(QUESTIONS[k][0] for k in missing) if cn else ' '.join(QUESTIONS[k][1] for k in missing)
    v['ask']=questions
    power=ctx.get('power')
    if not ctx:
        v['draft']=('新项目可以先从用电需求开始。' if cn else 'Let’s start with the load. ')+questions
        return
    if not power:
        v['draft']=('选机组要先看实际用电负荷。' if cn else 'Let’s start with the electrical load. ')+questions
        return
    n,unit=power.split()
    kw=Decimal(n)*(1000 if unit=='MW' else 1)
    if not 0<kw<10000000:
        v.update(action='handoff',status='handoff',draft='',context={},reason='请核实功率数值和单位')
        return
    size=f'{power}（{kw.normalize():f} kW）' if unit=='MW' and cn else power
    row=ceiling(index,kw)
    if row:
        v['tools'].append('catalog_ceiling')
        v['sources']=catalog_result('answer','',facts=[row])['sources']
        maximum=row['value']
        v['reason']=f'当前目录中单机最大为 {maximum}。需要工程师确认更大机型或并机可行性。'
        if cn:
            lines=[f'您需要 {size}。现有目录中单机最大为 {maximum}，可以从两个方向评估：',
                   '单机方案：核实是否有更大功率的机型。设备较少，但停机检修时需要另备电源。',
                   '多机并联：用电量起伏大时可以分台运行。需要核实并机控制，以及检修时剩余机组能带多少负荷。']
        else:
            lines=[f'For {size}, the largest single set in our current catalog is {maximum}. We can explore two options:',
                   'One larger set would mean fewer units to manage. We need to check availability and backup during maintenance.',
                   'Multiple sets could run in stages as demand changes. An engineer would need to check parallel operation and remaining capacity during maintenance.']
    elif cn:
        lines=[f'按 {size} 的需求，'+('连续供电时，要核对机组能否长时间带动常用负荷。' if ctx.get('duty')=='Continuous'
               else '备用供电时，建议先列出停电后必须运行的设备和启动负荷。' if ctx.get('duty')=='Standby'
               else '如果每天持续发电，先按常用负荷筛选；如果仅作备用，先核对停电时必须带动的设备和启动负荷。')]
    else:
        lines=[f'For {size}, '+('we need the sustained load for continuous operation.' if ctx.get('duty')=='Continuous'
               else 'we need the essential loads and starting demand for standby duty.' if ctx.get('duty')=='Standby'
               else 'we would check sustained loads for daily use, or essential loads and starting demand for backup.')]
    v['draft']='\n\n'.join(lines+[questions])


def compose(v,question,index):
    cn=bool(re.search('[一-龥]',question))
    if v.get('unmatched'):
        ctx=v['context']
        target=' · '.join(CN.get(ctx[k],ctx[k]) for k in ('power','fuel','duty','frequency') if k in ctx)
        v['advice']=(f"按 {target} 筛选，现有目录没有匹配的单机。"
                     "可请工程师对比目录外机型和多机并联。先向客户要一份日常负荷表，确认检修时哪些设备必须继续运行。")
        v['suggestion']=('现有目录里没有同时满足这些条件的单机。方便发一下平时和高峰时的用电量吗？我们可以据此比较更大机型和多机并联两种方案。' if cn else
                         'Our current catalog has no single unit matching all these requirements. Could you share your typical and peak loads so we can compare a larger set with several units running in parallel?')
    elif v['action']=='clarify' and 'collect_requirements' in v['tools']:
        clarify(v,cn,index)
    elif v['action']=='candidate':
        f={s['field']:s['text'].split(': ',1)[1] for s in v['sources']}
        code=v['context']['model']
        if cn:
            v['draft']=(f"可以先评估 {code}。这款机组使用{CN[f['Fuel']]}，额定功率 {f['Rated power']}，"
                        f"适用于{CN[f['Duty']]}，目录频率 {f['Frequency']}，电压 {f['Voltage']}。\n\n"
                        "现场电压和频率与这款机组一致吗？也请发一下用电设备清单，方便工程师核对启动负荷。")
        else:
            v['draft']=(f"A possible match is {code}, rated at {f['Rated power']} for {f['Duty'].lower()} duty "
                        f"on {f['Fuel'].lower()} ({f['Frequency']}, {f['Voltage']}).\n\n"
                        "Do the voltage and frequency match your site? Could you share a load list so our engineer can check starting demand?")
    elif v['action'] in ('mixed','answer','order'):
        v['draft']=v['draft'].replace(' | ',' 的 ' if cn else ' — ').replace('; ','，' if cn else ', ')
        if cn:
            v['draft']=v['draft'].replace(': ','为 ').replace('当前订单状态：生产中。','您的订单还在生产中，尚未标记为已发货。')
            for term,translated in CN.items():
                v['draft']=v['draft'].replace(term,translated)
        else:
            v['draft']=v['draft'].replace('Current order status: processing.','Your order is still processing. It has not been marked as shipped.')
