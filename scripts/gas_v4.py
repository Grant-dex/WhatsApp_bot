"""Build an isolated, reviewed catalog or generate a local preview."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from gas_rag import answer, build


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--index', type=Path, required=True)
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument('--build', nargs='+', type=Path)
    op.add_argument('--ask')
    args = parser.parse_args()
    if args.index.name != 'gas_v4.sqlite':
        parser.error('Use a dedicated gas_v4.sqlite file')
    if args.build:
        print('Indexed facts:', build(args.build,args.index,args.model))
    else:
        print(json.dumps(answer(args.ask,args.index,args.model),ensure_ascii=False,indent=2))
