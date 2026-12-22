"""Read-only graph. Each new observation changes the remaining tool choices."""
import asyncio
from contextlib import asynccontextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import sys
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import gas_v7
import gas_wiki
import gas_reply
from config import get_data_dir, get_config
from gas_agent import plan
from gas_monitor import timed
from gas_rag import answer
from presales_agent import _order_status

SERVER = Path(__file__).resolve().parents[1]/'scripts/gas_mcp.py'
FIELDS = {field:key for key,field in gas_v7.FIELDS.items()}


@asynccontextmanager
async def catalog(index, model):
    params = StdioServerParameters(command=sys.executable,
        args=[str(SERVER),'--index',str(index),'--model',str(model)],
        env={k:os.environ[k] for k in ('PYTHONPATH','PYTHONDONTWRITEBYTECODE') if k in os.environ})
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as client:
            await client.initialize()
            yield client


async def rpc(client, name, args):
    response = await client.call_tool(name,args)
    value=response.structuredContent
    if value is None and len(response.content)==1 and response.content[0].type=='text':
        value=json.loads(response.content[0].text)
    if response.isError or not isinstance(value,dict):
        raise ValueError('Invalid MCP reply')
    return value


def selection(ctx):
    n,unit=ctx['power'].split()
    return dict(kw=float(n)*(1000 if unit=='MW' else 1),
                fuel=ctx['fuel'] if ctx['fuel']=='LPG' else ctx['fuel'].lower(),
                duty=ctx['duty'].lower(),hz=int(ctx['frequency'].split()[0]) if ctx.get('frequency') else None)


def next_step(choices, history):
    # The model may change the order or stop. Tool parameters come only from local validators.
    options=list(dict.fromkeys(choices+['handoff']))
    tools=[dict(type='function',function=dict(name=name,parameters=dict(type='object',
           properties={},additionalProperties=False))) for name in options]
    r=gas_v7._get_client().with_options(timeout=4,max_retries=0).chat.completions.create(
        model=get_config().ai.model,tools=tools,tool_choice='required',temperature=0,max_tokens=80,
        messages=[dict(role='system',content='Choose one outstanding evidence check. After selection verify voltage. Use handoff on conflicts.'),
                  dict(role='user',content=json.dumps(dict(remaining=choices,observations=history)))])
    calls=r.choices[0].message.tool_calls or []
    if (len(calls)!=1 or calls[0].type!='function' or calls[0].function.name not in options
            or json.loads(calls[0].function.arguments)!={} or r.choices[0].finish_reason!='tool_calls'):
        raise ValueError('Invalid plan')
    return calls[0].function.name


class State(TypedDict,total=False):
    tasks: list
    log: list
    task: dict
    observation: dict
    done: bool
    failed: str
    retry: int
    context: dict


def decide(s):
    choices=[t['name'] for t in s['tasks']]
    if len(s['log'])>=9:
        return {'failed':'达到工具调用上限'}
    name=choices[0]
    if s['context']['model_plan'] and not s.get('retry') and len(s['log'])<3:
        try:
            name=timed('agent_next',next_step,choices,[dict(tool=e['tool'],outcome=e['outcome'],note=e['note']) for e in s['log']])
        except Exception:
            return {'failed':'规划服务不可用或返回非法动作'}
        if name=='handoff':
            return {'failed':'规划器请求人工核对'}
    return {'task':next(t for t in s['tasks'] if t['name']==name)}


def execute(s):
    c,t=s['context'],s['task']
    name=t['name']
    try:
        if name=='order_status':
            value=timed(name,_order_status,c['cid'])
        elif name=='wiki':
            value=timed('wiki',gas_wiki.page,c['index'],t['code'])
        else:
            value=timed('mcp_'+name,c['call'],name,t['args'])
        return {'observation':{'value':value}}
    except Exception:
        return {'observation':{}}


def reflect(s):
    c,t=s['context'],s['task']
    name=t['name']
    remaining=s['tasks'].copy()
    remaining.remove(t)
    def record(outcome,note,**extra):
        event=dict(tool=name,outcome=outcome,note=note)
        return dict(log=s['log']+[event],**extra)
    if 'value' not in s['observation']:
        if not s.get('retry') and name in ('select_set','lookup_spec'):
            return record('retry','工具异常，仅重试一次',retry=1)
        return record('stop','停止自动处理',failed='工具不可用，请人工核对')
    v=s['observation']['value']
    ok=False
    if name=='order_status':
        ok=v==t['expected']
        note='订单仍唯一，状态与本轮查询一致'
    elif name=='wiki':
        ok=v is None or (v['code']==t['code'] and all(
            v['digest']==x['sha256'] and x['text']==f"{v['code']} | {x['field']}: {v['facts'][x['field']]}"
            for x in t['expected']+c.get('extra',[])))
        note='知识页与原文一致' if v else '旧目录无 Wiki，沿用原始证据'
        c['page']=v
    else:
        rows=v.get('sources',[])
        ok=rows==t['expected'] and v.get('action')==('candidate' if name=='select_set' else 'answer')
        note='字段、型号、文件摘要和页码匹配'
        if ok and name=='select_set':
            code=rows[0]['code']
            follow=answer(code+' voltage',c['index'],c['model'])
            ok=follow['action']=='answer' and len(follow['sources'])==1
            if ok:
                c['extra']=follow['sources']
                remaining.insert(0,dict(name='lookup_spec',args=dict(model=code,field='voltage'),
                                        expected=c['extra']))
                note=f'初筛 {code}，追加查询目录电压供工程复核'
    if not ok:
        return record('stop','证据冲突，撤回草稿',failed='查询结果与原始依据不一致')
    return record('verified',note,tasks=remaining,retry=0,done=not remaining,context=c)


@lru_cache(maxsize=1)
def graph():
    g=StateGraph(State)
    for name,fn in [('plan',decide),('execute',execute),('reflect',reflect)]:
        g.add_node(name,fn)
    g.add_edge(START,'plan')
    g.add_conditional_edges('plan',lambda s:END if s.get('failed') else 'execute')
    g.add_edge('execute','reflect')
    g.add_conditional_edges('reflect',lambda s:END if s.get('failed') or s.get('done') else 'plan')
    return g.compile()


def run(cid,question,previous,*,replay=None,call=None):
    version=os.getenv('GAS_V7_PROMPT','off')
    if replay=='local' or (replay is None and version not in ('a','b')):
        result=plan(cid,question,previous)
    else:
        result=gas_v7.run(cid,question,previous,version=version,replay=replay)
    result['engine']='v8'
    docs=[x for x in result['sources'] if x['id'].startswith('D')]
    orders=[x for x in result['sources'] if x['id'].startswith('O')]
    tasks=[]
    if docs:
        code=docs[0]['code']
        if 'collect_requirements' in result['tools']:
            tasks.append(dict(name='select_set',args=selection(result['context']),expected=docs))
        else:
            tasks.extend(dict(name='lookup_spec',args=dict(model=code,field=FIELDS[d['field']]),
                              expected=[d]) for d in docs)
        tasks.append(dict(name='wiki',code=code,expected=docs))
    if orders:
        tasks.append(dict(name='order_status',expected=orders))
    index=get_data_dir()/'gas_v4.sqlite'
    if not tasks:
        gas_reply.compose(result,question,index)
        result['events']=[dict(tool='policy' if not result['draft'] else 'clarify',
                              outcome=result['action'],note=result['reason'])]
        return result
    model=Path(os.environ['WHATSAPP_GAS_V5_MODEL'])
    def invoke(fn):
        context=dict(index=index,model=model,cid=cid,call=fn,
                     model_plan=replay is None and os.getenv('GAS_V8_MODEL_PLAN')=='1')
        return graph().invoke(dict(context=context,log=[],tasks=tasks),config={'recursion_limit':32})
    # Keep one stdio session per preview. The graph runs off the client's event loop.
    async def connected():
        loop=asyncio.get_running_loop()
        async with catalog(index,model) as client:
            def request(name,args):
                f=asyncio.run_coroutine_threadsafe(rpc(client,name,args),loop)
                try:
                    return f.result(timeout=5)
                finally:
                    if not f.done():
                        f.cancel()
            return await asyncio.to_thread(invoke,request)
    try:
        state=invoke(call) if call or not docs else asyncio.run(asyncio.wait_for(connected(),30))
    except Exception:
        state={'failed':'目录 MCP 连接或执行异常','log':[dict(tool='mcp',outcome='stop',note='工具不可用')]}
    events=state['log']
    result['tools'] += [e['tool'] if e['tool'] in ('wiki','order_status') else 'mcp_'+e['tool'] for e in events]
    if state.get('failed'):
        if not events or events[-1]['outcome']!='stop':
            events.append(dict(tool='policy',outcome='stop',note=state['failed']))
        result.update(action='handoff',status='handoff',reason=state['failed'],draft='',sources=[],
                      context={},changes=[])
    else:
        result['wiki']=state['context'].get('page')
        result['sources']+=state['context'].get('extra',[])
        gas_reply.compose(result,question,index)
    result['events']=events
    return result
