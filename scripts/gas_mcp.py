"""Stdio-only catalog tools. The operator binds one catalog before startup."""
import argparse
from pathlib import Path
import sys
from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gas_rag import CODE, answer


def create_server(index, encoder):
    server = FastMCP('gas-catalog', instructions=(
        'Read-only catalog of gas generator sets. Quote values only from tool results and cite the source file and page. '
        'Selections are a first screening and need engineering review. No prices, stock or delivery dates are available.'))

    @server.tool()
    def lookup_spec(model: str, field: Literal['power','voltage','frequency','fuel','duty','weight']) -> dict:
        """Read a single published model specification with evidence."""
        if not CODE.fullmatch(model):
            return {'action':'handoff','reason':'Invalid model'}
        return answer(f'{model} {field}',index,encoder)

    @server.tool()
    def select_set(fuel: Literal['biogas','natural gas','LPG'], duty: Literal['continuous','standby'],
                   kw: float = Field(gt=0,le=100000,allow_inf_nan=False), hz: Literal[50,60] | None = None) -> dict:
        """Filter a fixed catalog by fuel, service, output and frequency. Engineering review required."""
        freq = f' {hz} Hz' if hz else ''
        return answer(f'select {kw} kW {fuel} {duty}{freq}',index,encoder)

    @server.tool()
    def list_models() -> dict:
        """List every catalog model with its published figures and source page. Use it to browse or compare models."""
        import json
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(index.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            pages=[json.loads(r[0]) for r in db.execute('SELECT page FROM wiki ORDER BY code LIMIT 300')]
        return {'count':len(pages),'models':[dict(model=p['code'],source=p['source'],**p['facts']) for p in pages]}

    return server


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--index',required=True,type=Path)
    parser.add_argument('--model',required=True,type=Path)
    args = parser.parse_args()
    create_server(args.index.resolve(strict=True),args.model.resolve(strict=True)).run(transport='stdio')
