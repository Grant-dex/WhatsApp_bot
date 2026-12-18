"""Bounded, read-only routing. Model outputs cannot supply record IDs or draft text."""
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from openai import APIConnectionError, APIStatusError

from ai_reply import _get_client
from config import get_config
from gas_agent import guard_reason, plan
from gas_monitor import timed
from gas_rag import ALIASES, CODE, clean
from presales_agent import _ORDER

ACTIONS = {
    'power':'Read rated output for a named model',
    'frequency':'Read generator frequency in Hz',
    'voltage':'Read voltage in volts',
    'fuel':'Look up the fuel used by an existing model',
    'weight':'Read dry weight in kg',
    'duty':'Read duty rating of an existing model',
    'select_set':'Collect or change requirements, ask missing fields, shortlist a set',
    'order_status':'Read status of the current customer’s sole order',
    'combined':'Look up both specifications and the current order status',
    'handoff':'Escalate unsupported or ambiguous requests to a person',
}
FIELDS = dict(zip(list(ACTIONS)[:6], ['Rated power','Frequency','Voltage','Fuel','Dry weight','Duty']))
# Weak cues can corroborate a matching model decision but cannot trigger a lookup alone.
CUES = {
    'power':r'多少瓦|发电量|\bwattage\b',
    'frequency':r'几赫|多少赫|\bcycles? per sec\b',
    'voltage':r'几伏|多少伏|\b(?:potential|in v)\b',
    'fuel':r'烧什么|用什么气|\b(?:gas|burns?)\b',
    'weight':r'公斤|千克|\b(?:kilos?|kilograms?|kg)\b',
    'duty':r'常用还是备用|\bstandby or continuous\b',
}
TOOLS = [dict(type='function',function=dict(name=name,description=desc,
         parameters=dict(type='object',properties={},required=[],additionalProperties=False)))
         for name,desc in ACTIONS.items()]
BASE = Path(__file__).resolve().parent/'prompts'


def prompt(version):
    if version not in ('a','b'):
        raise ValueError('Unknown prompt version')
    return (BASE/f'gas_v7_{version}.txt').read_text(encoding='utf8').strip()


def payload(question, previous):
    # Do not pass identities, order rows, contact identifiers or full histories.
    text = re.sub(r'\S+@\S+|\+?\d[\d ()-]{7,}\d','[redacted]',question)
    known = {k:v for k,v in previous.items() if k in ('power','frequency','model','fuel','duty','pending_field')}
    return json.dumps({'message':text,'known':known},ensure_ascii=False)


def cost(usage):
    if usage['requests']==0:
        return 0
    if not usage['metered']:
        return None
    try:
        rates = [float(os.environ[f'GAS_V7_{key}_USD_PER_M']) for key in ('INPUT','OUTPUT')]
    except (KeyError, ValueError):
        return None
    if any(not math.isfinite(v) or v<0 for v in rates):
        return None
    return round((rates[0]*usage['input']+rates[1]*usage['output'])/1e6,9)


def choose(question, previous, usage):
    client = _get_client().with_options(timeout=8.0,max_retries=0)
    messages = [dict(role='system',content=prompt(usage['version'])),
                dict(role='user',content=payload(question,previous))]
    for attempt in range(2):
        usage['requests'] += 1
        try:
            r = client.chat.completions.create(model=get_config().ai.model,messages=messages,
                    tools=TOOLS,tool_choice='required',temperature=0,max_tokens=100)
            break
        except (APIConnectionError,APIStatusError) as exc:
            usage['metered'] = False
            if attempt or (isinstance(exc,APIStatusError) and exc.status_code!=429 and exc.status_code<500):
                raise
            time.sleep(.25)
    if r.usage:
        usage.update(input=r.usage.prompt_tokens,output=r.usage.completion_tokens)
    else:
        usage['metered'] = False
    calls = r.choices[0].message.tool_calls or []
    if len(calls)!=1 or calls[0].type!='function' or r.choices[0].finish_reason!='tool_calls':
        raise ValueError('Expected one tool')
    fn = calls[0].function
    if fn.name not in ACTIONS or json.loads(fn.arguments)!={}:
        raise ValueError('Unexpected tool or arguments')
    return fn.name


class State(TypedDict, total=False):
    cid: int
    question: str
    previous: dict
    router: object
    usage: dict
    route: str
    result: dict


def guard(state):
    return {'route':'policy' if guard_reason(clean(state['question']).casefold()) else 'plan'}


def propose(state):
    usage = state['usage']
    try:
        name = timed('llm_plan',state['router'],state['question'],state['previous'],usage)
        if name not in ACTIONS:
            raise ValueError('Invalid route')
    except Exception as exc:
        usage['fallback'] = 'invalid' if isinstance(exc,ValueError) else 'unavailable'
        name = 'rules'
    return {'route':name,'usage':usage}


def local(state):
    return {'result':plan(state['cid'],state['question'],state['previous'])}


def dispatch(state):
    route, question, previous = state['route'],state['question'],state['previous']
    if route=='handoff':
        return {'result':dict(action='handoff',status='handoff',reason='模型建议人工核对',
                  tools=['read_context'],draft='',sources=[],context={},changes=[])}
    q = clean(question).casefold()
    order = bool(_ORDER.search(q))
    if order != (route in ('combined','order_status')):
        return {'route':'rules'}
    if route in FIELDS:
        field = FIELDS[route]
        known = [k for k,pattern in ALIASES.items() if re.search(pattern,q)]
        if known and field not in known:
            return {'route':'rules'}
        # Permit a semantic paraphrase only for one explicit model and an existing field.
        if not known and not previous.get('pending_field'):
            from gas_agent import BLOCK, LIMITS, SELECT
            remainder = CODE.sub('',q)
            cues = [key for key,pattern in CUES.items() if re.search(pattern,remainder)]
            if (cues!=[route] or len(CODE.findall(q))!=1 or BLOCK.search(q) or LIMITS.search(remainder)
                    or re.search(r'包装后|毛重|运输|\b(?:gross|packed|shipping|capacity|rate|flow|tank)\b',remainder)
                    or SELECT.search(q) or re.search(r'\d|出厂|尺寸|年份|year|dimension|size|serial|date',remainder)
                    or len(remainder.strip(' ?？。!'))<2):
                return {'route':'rules'}
            question += ' '+field
    result = plan(state['cid'],question,previous)
    expected = {'combined':('mixed',),'order_status':('order',),
                'select_set':('candidate','clarify')}.get(route,('answer','clarify'))
    if result['action'] not in (*expected,'handoff'):
        # The executor already selected the deterministic path for this question.
        return {'route':'rules','result':result}
    return {'result':result}


@lru_cache(maxsize=1)
def workflow():
    graph = StateGraph(State)
    for name,fn in [('guard',guard),('planner',propose),('execute',dispatch),('local',local)]:
        graph.add_node(name,fn)
    graph.add_edge(START,'guard')
    graph.add_conditional_edges('guard',lambda s:'local' if s['route']=='policy' else 'planner')
    graph.add_conditional_edges('planner',lambda s:'local' if s['route']=='rules' else 'execute')
    graph.add_conditional_edges('execute',lambda s:END if s.get('result') else 'local')
    graph.add_edge('local',END)
    return graph.compile()


def run(cid, question, previous, *, router=choose, version='a', replay=None):
    usage = dict(version=version,requests=0,input=0,output=0,metered=True,fallback=None)
    base = dict(cid=cid,question=question,previous=previous)
    if replay is not None:
        if replay not in ACTIONS and replay not in ('rules','policy'):
            raise ValueError('Unknown stored decision')
        if replay in ('rules','policy') or guard(base)['route']=='policy':
            return local(base)['result']
        return dispatch(dict(**base,route=replay)).get('result') or local(base)['result']
    state = workflow().invoke(dict(**base,router=router,usage=usage),config={'recursion_limit':8})
    route = state['route']
    usage = state['usage']
    if route=='rules' and not usage['fallback']:
        usage['fallback']='constraint'
    usage.update(route=route,cost_usd=cost(usage))
    return dict(**state['result'],planner=usage)
