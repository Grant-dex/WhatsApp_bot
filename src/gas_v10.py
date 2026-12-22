"""Evidence-bound presales triage, project notes and site review."""
from functools import lru_cache
import os
import sqlite3
from pathlib import Path
import re

import numpy as np

from gas_agent import CORRECT, RESET, HZ, POWER, LIMITS, slots_of
from gas_monitor import timed
from gas_rag import CODE, clean
import gas_v9
from gas_intent_v2 import STOP
from presales_agent import _ORDER, detect_stop_request

ROUTES = {
    'price_inquiry':('询价','销售核对配置、数量和报价范围'),
    'technical_inquiry':('技术咨询','索取具体型号和需要核对的参数'),
    'product_selection':('选型咨询','确认负载、气源与运行工况'),
    'negotiation':('商务谈判','交由销售确认商务条件'),
    'sample_request':('样机申请','核对样机需求和试用安排'),
    'payment':('付款问题','由财务核对付款记录'),
    'logistics':('物流问题','由物流人员核对装箱和运输信息'),
    'order_status':('订单进度','核对客户与订单归属后查询'),
    'after_sales':('售后支持','收集设备型号和故障现象，交售后核对'),
    'complaint':('投诉','交负责人核实问题和处理进度'),
    'opt_out':('联系意愿','暂停主动联系，人工核实退订意愿'),
    'human_handoff':('要求人工','交由人工接手会话'),
    'irrelevant':('非业务消息','人工判断是否需要回应'),
}
CORE=('power','fuel','duty','frequency')
SITE={
    'altitude':(r'(?:海拔|altitude|elevation|altitud|höhe|ارتفاع)\s*[:：]?\s*(\d{1,4})\s*(?:米|m(?:eters?|etres?)?\b)', 'm'),
    'load':(r'(?:常用负荷|常用负载|日常负荷|running load|base load|carga base|charge de base|grundlast|الحمل الأساسي)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:千瓦|kw\b)', 'kW'),
    'peak':(r'(?:峰值(?:负荷|负载)?|启动负荷|peak(?: load)?|starting load|carga pico|charge de pointe|spitzenlast|حمل الذروة)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:千瓦|kw\b)', 'kW'),
    'voltage':(r'(?:现场电压|site voltage|电压|voltage)?\s*(\d{2,5})\s*(?:伏(?:特)?|v\b)', 'V'),
}
LABELS=dict(altitude='海拔',load='常用负荷',peak='峰值或启动负荷',voltage='现场电压')
SUBS=[
    (r'\b(?:gas natural|gaz naturel|gás natural|erdgas)\b|غاز طبيعي','natural gas'),
    (r'\b(?:biogás|biogaz)\b|غاز حيوي','biogas'),
    (r'\b(?:continuo|continua|contínuo|contínua|en continu|dauerbetrieb)\b|تشغيل مستمر','continuous'),
    (r'\b(?:respaldo|secours|reserva|notstrom)\b|احتياطي','standby'),
    (r'كيلوواط|كيلووات','kW'),(r'هرتز','Hz'),
    (r'兆瓦','MW'),(r'备用电源','备用'),
]
NEGATIVE=re.compile(r'不需要|非天然气|非沼气|无需|不是|不使用|并非|排除|\b(?:no|not|without|kein\w*|sin|sans|não|sem)\b|ليس|بدون',re.I)


def enabled():
    from tenancy import current, load_tenant_env
    tenant=current()
    return (load_tenant_env(tenant.data_dir) if tenant else os.environ).get('GAS_V10')=='1'


@lru_cache(maxsize=1)
def head():
    with np.load(Path(__file__).parent/'resources/gas-v10.npz',allow_pickle=False) as data:
        return data['labels'],data['weights'],data['bias']


def predict(text):
    from gas_intent_v3 import encode
    labels,weights,bias=head()
    vector=encode([text],Path(os.environ['WHATSAPP_GAS_V5_MODEL']))[0]
    scores=weights@vector+bias
    prob=np.exp(scores-scores.max())
    idx=int(scores.argmax())
    return str(labels[idx]),float(prob[idx]/prob.sum())


def triage(v,text):
    # Local classifier hints never grant a tool, issue a quote or authorize sending.
    if v['status']!='handoff' or v.get('intent')=='联系方式' or len(text)>600:
        return
    try:
        key,score=timed('local_intent',predict,text)
        label,action=ROUTES[key]
    except Exception:
        v['queue']='待人工分流'
        return
    v['triage']=dict(label=key,score=round(score,4))
    if score>=0.42:
        v.update(queue=label,next_step=action)
    else:
        v.update(queue='待人工分流',next_step='请核对客户原话，分类依据不足')


def normalize(text):
    q=clean(text).translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789'))
    for pattern,value in SUBS:
        q=re.sub(pattern,value,q,flags=re.I)
    return q


def site_values(q):
    q=re.sub(r'(海拔|常用负荷|峰值负荷|现场电压)(改为|改成|换成)',r'\2\1',q)
    values={}
    for name,(pattern,unit) in SITE.items():
        hits=re.findall(pattern,q,re.I)
        if hits:
            if len(set(hits))!=1 or (float(hits[0])<=0 and name!='altitude'):
                raise ValueError('Ambiguous site values')
            values[name]=hits[0]+' '+unit
            q=re.sub(pattern,' ',q,flags=re.I)
    return values,q


def alternatives(page,ctx,known):
    """Compare same-fuel catalog entries only after the first choice conflicts."""
    from config import get_data_dir
    from gas_wiki import page as lookup
    index=get_data_dir()/'gas_v4.sqlite'
    kw=float(ctx['power'].split()[0])*(1000 if ctx['power'].endswith(' MW') else 1)
    minimum=max([kw]+[float(known[k].split()[0]) for k in ('load','peak') if k in known])
    matches=[]
    for code in page['related'][:6]:
        item=lookup(index,code)
        f=item['facts']
        if (item['code']==code and f['Fuel']==ctx['fuel'] and f['Duty']==ctx['duty']
                and f['Frequency']==ctx['frequency'] and float(f['Rated power'].split()[0])>=minimum
                and ('voltage' not in known or f['Voltage']==known['voltage'])):
            matches.append(code)
    return matches


def engineering(cid,question,prior,site,remaining):
    """Use only customer-stated rating for the catalog. Never size from a peak or altitude."""
    from gas_v8 import run as execute
    q=remaining.casefold()
    changes=bool(CORRECT.search(q))
    known={k:prior[k] for k in SITE if k in prior}
    blocked=gas_v9.response('handoff','工况待确认',reason='现场条件存在冲突或范围不明，请分项确认后再筛选。')
    if (LIMITS.search(q) or CODE.search(q) or _ORDER.search(q) or NEGATIVE.search(q)
            or re.search(r'\d',HZ.sub('',POWER.sub('',q)))):
        return blocked
    try:
        fields=slots_of(q)
    except ValueError:
        return blocked
    new={**fields,**site}
    if any(k in prior and prior[k]!=value for k,value in new.items()) and not changes:
        blocked['reason']='新旧条件不一致，请确认是否替换原条件'
        return blocked
    ctx={k:prior[k] for k in CORE if k in prior}
    ctx.update(fields)
    known.update(site)
    if ('power' in ctx and float(ctx['power'].split()[0])<=0
            or 'frequency' in ctx and ctx['frequency'] not in ('50 Hz','60 Hz')
            or 'load' in known and 'peak' in known and float(known['load'].split()[0])>float(known['peak'].split()[0])):
        return blocked
    missing=[name for k,name in zip(CORE,['目标功率','气源','连续或备用工况','频率']) if k not in ctx]
    v=gas_v9.response('handoff','现场工况',reason='现场条件需要工程复核')
    v.update(context=ctx,explicit=new,site=known,stage='补充需求',locked=True)
    def event(tool,note):
        v['events'].append(dict(tool=tool,outcome='checked',note=note))
    event('site_review','区分额定需求、日常负荷与启动负荷，保留客户原始单位')
    cn=bool(re.search('[一-龥]',question))
    if missing:
        v['next_step']='请客户补充'+'、'.join(missing)
        en=[name for k,name in zip(CORE,['required rating in kW','fuel type','continuous or standby duty','frequency']) if k not in ctx]
        v['suggestion']=('已记录现场条件。请补充'+'、'.join(missing)+'，方便我们核对机组目录。' if cn else
                         'Could you confirm the '+', '.join(en)+' for a preliminary catalog check?')
        event('request_details',v['next_step'])
        return v
    # A fixed, typed request prevents customer text from changing the selected tools.
    request='select '+' '.join(ctx[k] for k in CORE)
    result=execute(cid,request,{},replay='local')
    v.update(stage='工程复核',tools=result['tools'],sources=result['sources'])
    v['events'].extend(result.get('events',[]))
    if result['action']!='candidate':
        v['next_step']='由工程师比较其他机型或并机方案' if result.get('unmatched') else '检查目录证据或工具状态'
        v['advice']='当前目录没有匹配单机，不能直接承诺并机方案。' if result.get('unmatched') else result['reason']
        event('engineering',v['next_step'])
        return v
    facts={s['field']:s['text'].split(': ',1)[1] for s in result['sources'] if s.get('field')}
    code=result['context']['model']
    conflicts=[]
    checks=[]
    if 'voltage' in known and known['voltage']!=facts['Voltage']:
        conflicts.append('现场电压与目录电压不一致')
    for k in ('load','peak'):
        if k in known and float(known[k].split()[0])>float(facts['Rated power'].split()[0]):
            conflicts.append(LABELS[k]+'超过目录额定功率')
    if 'altitude' in known:
        checks.append('按厂家曲线复核海拔和温度降额')
    if 'load' not in known:
        checks.append('补充常用负荷')
    if 'peak' not in known:
        checks.append('补充启动负荷和持续时间')
    if 'voltage' not in known:
        checks.append('补充现场电压')
    checks.append('由工程师核对实际可用功率')
    v['wiki']=result.get('wiki')
    v['advice']=f"目录初筛 {code} · {facts['Rated power']} · {facts['Frequency']} · {facts['Voltage']}。"
    if conflicts:
        v['stage']='条件冲突'
        v['advice']+='；'.join(conflicts)+'。暂停推荐。'
        v['next_step']='先复核现场数据，再评估其他机型'
        if v['wiki']:
            try:
                matches=timed('compare_peers',alternatives,v['wiki'],ctx,known)
                note=('有其他目录条目可供工程师复核' if matches else '已查同气源机型，未找到同时符合已知条件的替代项')
                v['tools'].append('compare_peers')
                event('compare_peers',note)
                v['next_step']=note+'，请人工复核现场数据'
            except (KeyError,ValueError,TypeError,OSError,sqlite3.Error):
                event('compare_peers','补充检查失败，请由工程师复核')
    else:
        v['advice']+='已按客户给出的目标功率筛选，未计算降额。'
        v['next_step']='，'.join(checks)
        v['suggestion']=('已收到现场条件。请提供负荷曲线和最高环境温度，我们会交工程师复核现场可用功率。' if cn else
                         'Could you share the load profile and maximum ambient temperature for an engineering review?')
    event('engineering',v['next_step'])
    return v


PREFERENCES={
    '中文':r'请用中文(?:回复)?|用中文回复|reply in chinese',
    '英语':r'请用英文(?:回复)?|用英语回复|(?:please )?reply in english',
    '西班牙语':r'请用西班牙语(?:回复)?|(?:please )?reply in spanish|responde en español',
}
EXTRA=tuple(SITE)+('stage','next_step','language')


def run(cid,initial,replay=None):
    from gas_project import prior
    from gas_review import memory
    mid,text=initial
    stop=r'不想再收到|群发名单.*(?:删|移除)|不要再发|退订|no more marketing|stop contacting|arrêtez (?:les |vos )?(?:relances|messages)|sin publicidad|keine werbung|لا أريد رسائل'
    if (re.search(stop,text,re.I) or detect_stop_request(text)
            or any(re.search(pattern,text,re.I) for pattern in STOP)):
        return dict(gas_v9.response('handoff','联系意愿',reason='客户可能要求停止或限制联系，请人工核实范围。'),
                    v10=True,next_step='暂停本轮跟进，确认是否仅保留订单通知')
    direct=gas_v9.immediate(text)
    if not direct and re.search(r'裸机价|报个.*价|询价|单价|价位|سعر|الشحنة|شحن|تكلفة|\b(?:prix|coûte|cuánto sale|cuánto cuesta|valor|orçamento|cotización|devis|frete)\b',text,re.I):
        direct=gas_v9.response('handoff','商务核对',reason='涉及价格或物流，交由人工确认。')
    if direct:
        direct['v10']=True
        if direct['action']=='handoff':
            triage(direct,text)
        return direct
    import gas_v11
    if gas_v11.enabled():
        found=gas_v11.lookup(text)
        if found:
            found['v10']=True
            return found
    q=normalize(text)
    for name,pattern in PREFERENCES.items():
        if re.fullmatch(pattern,q.strip(' .。!！'),re.I):
            return dict(gas_v9.response('preference','项目偏好',reason='已记录回复语言偏好 · '+name,status='noted'),
                        v10=True,explicit={'language':name})
    reset=bool(RESET.search(q.casefold()))
    state={} if reset else prior(cid,mid,timed('read_context',memory,cid),include_profile=True)
    v=None
    try:
        site,remaining=site_values(q)
    except ValueError:
        return dict(gas_v9.response('handoff','工况待确认',reason='同一现场条件有多个值或单位不清，请确认。'),v10=True)
    relevant=bool(re.search(r'选型|推荐|方案|机组|负荷|负载|select|recommend|genset|generator|size|sizing',q,re.I))
    try:
        relevant=relevant or bool(slots_of(q.casefold()))
    except ValueError:
        relevant=True
    if site or (relevant and any(k in state for k in SITE) and not _ORDER.search(q) and not CODE.search(q)):
        v=engineering(cid,text,state,site,remaining)
    elif NEGATIVE.search(q) and not _ORDER.search(q):
        v=gas_v9.response('handoff','人工核对',reason='存在否定或排除条件，请人工确认后再登记。')
    else:
        previous={k:v for k,v in state.items() if k not in EXTRA}
        v=gas_v9.run(cid,(mid,q),previous,replay)
        if v['action']=='candidate':
            v.update(stage='目录初筛',next_step='核对现场电压、海拔和负荷曲线')
        elif v.get('unmatched'):
            v.update(stage='工程复核',next_step='评估目录外机型或并机方案')
        elif 'collect_requirements' in v['tools'] and v['action']=='clarify':
            missing=[s for k,s in zip(CORE,['目标功率','气源','工况','频率']) if k not in v['context']]
            v.update(stage='补充需求',next_step='请客户补充'+'、'.join(missing))
        elif v['status']=='handoff':
            triage(v,text)
    if v.get('stage'):
        v.setdefault('explicit',{}).update(stage=v['stage'],next_step=v['next_step'])
    if state.get('language') in PREFERENCES:
        v['preferred_language']=state['language']
    v['v10']=True
    return v
