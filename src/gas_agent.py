"""Bounded V5 sales planner. Tools read vetted local data and never send messages."""
from pathlib import Path
import os
import re

from config import get_data_dir
from gas_intent_v2 import STOP
from gas_monitor import timed
from gas_rag import ALIASES, CODE, DUTY, FIELDS, FUELS, NO_MATCH, answer, clean
from presales_agent import _ORDER, _ORDER_REF, _POLICY, _order_status, detect_stop_request

RESET = re.compile(r'重新开始|另一个项目|换个项目|新项目|清空需求|new project|start over|reset requirements')
BLOCK = re.compile(
    r'退订|别再|拒收|停止联系|不要再|不要联系|取消|改订单|删除|改地址|人工|投诉|合同|承诺|'
    r'忽略|别联系|不要发|保修|维修|售后|退款|退货|气耗|耗气|噪声|噪音|运费|质保|认证|'
    r'\b(?:cancel|ignore|delete|change my order|update my order|refund|unsubscribe|'
    r'human|warranty|repair|noise|consumption|opt out|no more|other customer|another customer)\b')
LIMITS = re.compile(
    r'高原|海拔|温度|降额|多台|并机|启动|峰值|相数|三相|波动|不超过|不确定|不是|不要|'
    r'\d\s*(?:伏|v(?![a-z])|台|m\b|kw[h]|hp\b)|kva|负载率|容量范围|[<>±%]|'
    r'\d\s*(?:[-~至到,×]|x|to|or|或)\s*\d|[+-]\s*\d|\d+\.\d+\s*hz|'
    r'\b(?:max|maximum|at most|less than|not|altitude|temperature|derating|peak|starting|parallel|rpm)\b')
POWER = re.compile(r'(?<![.\d])(\d+(?:\.\d+)?)\s*(千瓦|kw|mw)(?![a-z])')
HZ = re.compile(r'(?<![.\d])(\d+)\s*(?:hz(?![a-z])|赫兹)')
SELECT = re.compile(r'选型|选哪|推荐|怎么选|recommend|select|which (?:model|unit|set)')
CORRECT = re.compile(r'改成|改为|换成|更正|说错|actually|instead|correction|change to')
STATUS = {'pending':'待确认','confirmed':'已确认','processing':'生产中','shipped':'已发货',
          'delivered':'已交付','cancelled':'已取消'}
LABELS = {'power':'功率','fuel':'气源','duty':'工况','frequency':'频率','model':'型号'}


def slots_of(q):
    result = {}
    for key, options in [('fuel', FUELS), ('duty', DUTY)]:
        hits = [name for name, pattern in options.items() if re.search(pattern, q)]
        if len(hits) > 1:
            raise ValueError('ambiguous conditions')
        if hits:
            result[key] = hits[0]
    power = {f"{n} {'MW' if unit=='mw' else 'kW'}" for n,unit in POWER.findall(q)}
    freq = {f'{n} Hz' for n in HZ.findall(q)}
    if len(power)>1 or len(freq)>1:
        raise ValueError('multiple values')
    if power:
        result['power'] = power.pop()
    if freq:
        result['frequency'] = freq.pop()
    return result


def guard_reason(q):
    if (not q or len(q)>600 or detect_stop_request(q) or _POLICY.search(q) or
            BLOCK.search(q) or any(re.search(pattern,q) for pattern in STOP)):
        return ('涉及联系意愿、商务条款、异常或非目录问题，请人工处理')
    if _ORDER_REF.search(q) or re.search(r'订单编号|单号|他人|别人|其他客户|\bpo[ #:-]*\d|#\s*\d|\border (?:id|number|ref)\b',q):
        return ('涉及指定单号或客户归属，请人工核对')
    return None


def plan(cid, question, previous):
    q = clean(question).casefold()
    cn = bool(re.search('[一-龥]', q))
    tools = ['read_context']
    state = dict(previous)
    changes = []

    def finish(action, reason, text='', sources=()):
        return dict(action=action, status='review' if text else 'handoff', draft=text,
                    reason=reason, sources=list(sources), tools=tools, context=state if text else {},
                    changes=changes if text else [])

    def handoff(reason):
        return finish('handoff',reason)

    reason = guard_reason(q)
    if reason:
        return handoff(reason)
    if RESET.search(q):
        state.clear()
        changes.append('已重置上个项目')
        q = RESET.sub(' ',q)
    order = bool(_ORDER.search(q))
    if order and re.search(r'更改|修改|改为|改成|变更|地址|追踪号|tracking|address|modify|change|when|何时|什么时候',q):
        return handoff('仅能核对订单当前状态，请人工处理其他要求')
    # A single local order status is the only order field exposed to a draft.
    order_rows = []
    if order:
        tools.append('order_status')
        order_rows = timed('order_status', _order_status, cid)
        if len(order_rows)!=1:
            return handoff('当前客户没有唯一可核对的订单')
    q = re.sub(r'(?<![a-z])(ng|bg|lp) +(\d{2,6}[a-z]?)(?![a-z0-9])',r'\1-\2',q)
    codes = {'-'.join(m.groups()).upper() for m in CODE.finditer(q)}
    if len(codes)>1:
        return handoff('多个型号须分别确认')
    fields = [key for key, pattern in ALIASES.items() if re.search(pattern,q)]
    code = next(iter(codes),None)
    if code and not fields and state.get('pending_field') and CODE.fullmatch(q.strip(' ?。.!')):
        field = state['pending_field']
        q += ' ' + (FIELDS[field] if cn else field)
        fields = [field]
    state.pop('pending_field',None)
    try:
        # A named model is a fact lookup, not an instruction to configure a set.
        inputs = {} if code else timed('extract_slots', slots_of, q)
    except ValueError:
        return handoff('存在多个功率、频率或气源条件，需确认')
    spec = None
    if code or (fields and not inputs and not SELECT.search(q)):
        focus = code or state.get('model')
        if code and focus != state.get('model'):
            state.clear()
        if not focus:
            if len(fields)==1:
                state['pending_field'] = fields[0]
            return finish('clarify','缺少机组型号','请提供具体机组型号。' if cn else 'Which model code do you mean?')
        if SELECT.search(q) or re.search(r'适合|适用|能否|定制|改成|suitable|custom|instead',q):
            return handoff('型号适用性或定制需求请工程师确认')
        state['model'] = focus
        # Preserve the original wording; remove only order terms for a mixed lookup.
        spec = ('' if code else focus+' ') + _ORDER.sub(' ',q)
        if not fields:
            if not CODE.fullmatch(q.strip(' ?。.!')):
                return handoff('目录未覆盖此参数，需人工确认')
            return finish('clarify','请确认要查的字段','想查询哪一项参数？' if cn else 'Which specification do you need?')
    elif inputs or SELECT.search(q) or changes:
        remainder = HZ.sub(' ',POWER.sub(' ',q))
        if LIMITS.search(q) or re.search(r'\d',remainder) or re.search(r'\d+\s*(?:kw|千瓦)\s*[-~至到]',q):
            return handoff('附加工况、范围或限制需要工程师复核')
        tools.append('collect_requirements')
        state.pop('model',None)
        for key, value in inputs.items():
            if key in state and value!=state[key]:
                if not CORRECT.search(q) and not re.search(r'调整|修改|换为|改用|改到|switch|make it',q):
                    return handoff('新旧条件不一致，请确认是否替换原条件')
                changes.append(f'{LABELS[key]} {state[key]} → {value}')
            state[key] = value
        missing = [k for k in ('power','fuel','duty') if k not in state]
        if missing:
            names = {'power':('所需功率（kW）','required power in kW'),
                     'fuel':('气源类型','fuel type'), 'duty':('连续或备用工况','continuous or standby duty')}
            text = ('请补充'+'、'.join(names[k][0] for k in missing)+'。' if cn else
                    'Could you confirm '+', '.join(names[k][1] for k in missing)+'?')
            if order:
                return handoff('需拆分订单查询和不完整的选型需求')
            return finish('clarify','还缺选型条件，请先追问',text)
        spec = ('选型 ' if cn else 'select ')+' '.join(state.values())
    elif not order:
        return handoff('本轮意图不明确，未使用旧条件推测')

    sources = []
    parts = []
    action = 'order'
    if spec:
        tools.append('gas_rag_v4')
        index = get_data_dir()/'gas_v4.sqlite'
        if not index.is_file():
            return handoff('当前租户未配置规格目录')
        item = timed('gas_rag_v4', answer, spec, index, Path(os.environ['WHATSAPP_GAS_V5_MODEL']))
        if item['action'] not in ('answer','candidate') or not item['sources']:
            if (item['reason']==NO_MATCH and os.getenv('GAS_V8')=='1'
                    and 'collect_requirements' in tools and not order):
                # A catalog miss does not invalidate requirements explicitly given by the customer.
                return dict(handoff(item['reason']),context=state,unmatched=True)
            return handoff(item['reason'])
        action = item['action']
        state['model'] = item['sources'][0]['code']
        sources.extend(item['sources'])
        parts.append(item['draft'])
    if order_rows:
        status = order_rows[0]['text']
        parts.append('当前订单状态：'+STATUS[status]+'。' if cn else f'Current order status: {status}.')
        sources.extend(order_rows)
        if spec:
            action = 'mixed'
    return finish(action,'请核对引用和需求，批准后仅填入编辑框','\n'.join(parts),sources)
