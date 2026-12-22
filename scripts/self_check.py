#!/usr/bin/env python3
"""V1–V14 自检：按版本运行全部测试，用你电脑上的真模型。不联网、不发消息、不碰真实数据。

    python scripts/self_check.py
"""
import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
PLAN = [
    ("V1  收发消息、跟进、订单、资料", ["test_reliability", "test_backend_fixes", "test_takeover_and_batching", "test_admin_assets"]),
    ("V1  账号、多租户、部署", ["test_auth", "test_multitenant_bridge", "test_multitenant_e2e", "test_signup_code", "test_cf_access", "test_deploy_assets"]),
    ("V2  意图识别", ["test_gas_v2", "test_gas500"]),
    ("V3  多语言意图", ["test_gas_v3"]),
    ("V4  规格书检索", ["test_gas_v4"]),
    ("V5  售前草稿和审批", ["test_gas_v5", "test_presales_agent"]),
    ("V6  运行监控", ["test_gas_v6"]),
    ("V7  工具调用", ["test_gas_v7"]),
    ("V7  MCP 目录服务", "mcp"),
    ("V8  工作台、项目记忆", ["test_gas_v8"]),
    ("V9  多轮对话、多项目", ["test_gas_v9"]),
    ("V10 分流、现场工况", ["test_gas_v10"]),
    ("V11 机型对比、手册、纠错", ["test_gas_v11"]),
    ("V12–V14 分级、运营、团队", ["test_v14"]),
]


def run(cmd, env):
    try:
        p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        return 1, "超过 10 分钟没有完成"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", type=Path, help="本地向量模型文件夹。不填时自动查找")
    args = ap.parse_args()
    from demo_v14 import agent_ready, find_model
    model = args.model or find_model()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LLM_", "GAS_", "WHATSAPP_", "WA_", "DEEPSEEK", "BRIDGE_"))}
    env.update(NO_PROXY="127.0.0.1,localhost", PYTHONWARNINGS="ignore", PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT / "src"), str(ROOT / "tests"), os.environ.get("PYTHONPATH")])))
    ready = bool(model) and agent_ready()
    if ready:
        env["GAS_TEST_MODEL"] = str(Path(model).resolve())
        print(f"向量模型：{model}\n")
    else:
        print("没有找到向量模型，或者售前助手的组件没装好，V3–V11 会有很多项跳过。\n")
    log, bad, skipped, total = [], 0, 0, 0
    for name, tests in PLAN:
        print(f"{name} …", end="", flush=True)
        start, ok, ran, skip = time.time(), True, 0, 0
        if tests == "mcp":
            if ready:
                code, out = run([sys.executable, "scripts/check_gas_mcp.py", "--model", env["GAS_TEST_MODEL"]], env)
                ok, ran = code == 0, 1
                log.append(f"===== {name}\n{out}")
            else:
                skip = 1
        else:
            for t in tests:
                code, out = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", t + ".py"], env)
                n, k = re.search(r"Ran (\d+) test", out), re.search(r"skipped=(\d+)", out)
                ran += int(n[1]) if n else 0
                skip += int(k[1]) if k else 0
                # 3.12 起，全部跳过时 unittest 的退出码是 5
                ok = ok and (code == 0 or (code == 5 and bool(n)))
                log.append(f"===== {name} · {t}\n{out}")
        bad, skipped, total = bad + (not ok), skipped + skip, total + ran
        state = "没通过" if not ok else "跳过" if skip and skip >= ran else "通过"
        print(f"\r{'✓' if state == '通过' else '–' if state == '跳过' else '✗'} {name}：{state}，{ran} 项{f'，其中跳过 {skip} 项' if skip else ''}（{time.time() - start:.0f} 秒）")
    path = ROOT / "self-check.log"
    path.write_text("\n".join(log), encoding="utf-8")
    print(f"\n{'全部通过' if not bad else f'有 {bad} 组没通过'}，共 {total} 项{f'，跳过 {skipped} 项' if skipped else ''}。")
    if bad:
        print(f"把这个文件发给我就能看出原因：{path}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
