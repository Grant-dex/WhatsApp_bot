"""Start an ephemeral catalog MCP server and validate stdio RPC with the MCP client."""
import argparse
import asyncio
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from gas_rag import build


async def check(model):
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp)/'gas_v4.sqlite'
        build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],index,model)
        params = StdioServerParameters(command=sys.executable,
                 args=[str(ROOT/'scripts/gas_mcp.py'),'--index',str(index),'--model',str(model)],
                 env={k:os.environ[k] for k in ('PYTHONPATH','PYTHONDONTWRITEBYTECODE') if k in os.environ})
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize()
                names = {t.name for t in (await client.list_tools()).tools}
                if names!={'lookup_spec','select_set','list_models'}:
                    raise AssertionError(names)
                for name,args,expected in [
                    ('lookup_spec',dict(model='NG-210S',field='voltage'),'480 V'),
                    ('select_set',dict(fuel='biogas',duty='continuous',kw=150,hz=60),'BG-180'),
                    ('list_models',{},'BG-320'),
                    ('lookup_spec',dict(model='NG-999',field='frequency'),'handoff')]:
                    r=await client.call_tool(name,args)
                    if r.isError or expected not in str(r.content):
                        raise AssertionError(r)
                    print(name,expected,'OK')
                invalid = await client.call_tool('select_set',dict(fuel='biogas',kw=-1,duty='continuous',hz=60))
                if not invalid.isError:
                    raise AssertionError('Negative power accepted')
                print('Invalid power rejected')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',type=Path,required=True)
    asyncio.run(asyncio.wait_for(check(parser.parse_args().model),timeout=45))
