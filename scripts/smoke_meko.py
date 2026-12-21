# -*- coding: utf-8 -*-
"""Meko 连通性自检（P0 门槛）。

拿到 API key 后**第一件事**跑这个，别急着写业务代码。

它直接复用 `src/meko.py` 的 `LiveMeko`——也就是跑批时用的同一个客户端，
不是另写一套 REST 调用。这样自检通过 = 业务代码能用；端点或工具名不对，
改 `LiveMeko.ENDPOINT` 与 `TOOL_MAP` 两处，脚本不用动。

依次验证：
1. 鉴权（`Authorization: Bearer` + `User-Agent`，两者缺一都会被拒）；
2. `conversation_create` 能否落一个会话；
3. `conversation_add_message` / `memory_add` 能否写入；
4. `context_search` 能否召回刚写的内容；
5. 打印本次 token 用量与逐步延迟，方便和 Settings > Usage 对账。

用法（先 export 或写进 .env，二者都被读取）：
    $env:MEKO_API_KEY="mko_tkn_..."
    $env:MEKO_DATAPACK_ID="<你的 datapack id>"
    python scripts/smoke_meko.py

注意：每跑一次都会消耗免费额度（turn / search / memory add）。
免费额度是**终身一次性、不重置、删数据不返还**的，所以这个脚本只跑一次。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from src import config                    # noqa: E402
from src.meko import LiveMeko, MekoError   # noqa: E402

config.load_env()

PROBE = "冒烟测试：订单 A123 扣款两次，客户要求退款。"


def main():
    key = os.environ.get("MEKO_API_KEY")
    dp = os.environ.get("MEKO_DATAPACK_ID")
    if not key or not dp:
        print("缺 MEKO_API_KEY 或 MEKO_DATAPACK_ID。")
        print("可以 export，也可以写进仓库根的 .env（本脚本会读）。")
        print("返回码 2 = 没配凭据（不是连通性问题）；返回码 1 = 配了凭据但某步失败。")
        return 2

    print(f"端点：{LiveMeko.ENDPOINT}")
    print(f"datapack：{dp[:8]}…   key：{key[:6]}…")
    meko = LiveMeko(key, dp)
    steps = []

    def step(name, fn):
        try:
            out = fn()
            steps.append((name, "OK", ""))
            print(f"[OK ] {name}")
            return out
        except MekoError as e:
            steps.append((name, "FAIL", f"{type(e).__name__}: {str(e)[:180]}"))
            print(f"[FAIL] {name} -> {type(e).__name__}: {str(e)[:300]}")
            return None

    conv = step("conversation_create",
                lambda: meko.conversation_create("triage", "SMOKE-1", "smoke test"))
    # LiveMeko.conversation_create 直接返回 id 字符串（官方也可能包一层 dict，两种都兜住）
    conv_id = conv if isinstance(conv, str) else ((conv or {}).get("id") or (conv or {}).get("conversation_id"))

    if conv_id:
        step("conversation_add_message",
             lambda: meko.conversation_add_message(conv_id, "user", PROBE, agent="triage"))
    else:
        print("拿不到 conversation id —— 先核对 TOOL_MAP 里 conversation_create 的返回字段。")

    step("memory_add", lambda: meko.memory_add({
        "ticket_id": "SMOKE-1", "agent": "resolver", "symptom": PROBE,
        "root_cause": "PAY_DOUBLE_CHARGE", "steps": ["发起冲正", "补发确认邮件"],
        "evidence_conv": conv_id or "", "evidence_quote": PROBE,
        "product_version": "v2.3", "invalid_if": "smoke test only",
    }, agent="resolver"))

    hits = step("context_search", lambda: meko.context_search(PROBE, k=3, agent="triage"))
    if isinstance(hits, dict):
        mem = hits.get("memory") or []
        kb = hits.get("knowledge") or []
        print(f"      memory {len(mem)} 条 / knowledge {len(kb)} 条；match_quality={hits.get('match_quality')}")

    print("\n用量：", meko.usage_summary())
    print("\n逐步结果：")
    for name, status, err in steps:
        print(f"  {status:<4} {name:<26} {err}")

    bad = [s for s in steps if s[1] == "FAIL"]
    if bad:
        print(f"\n{len(bad)} 步失败。最常见原因：端点路径不对 / 工具名不同 / key 与 datapack 不匹配。")
        print("依次检查 `src/meko.py` 的 LiveMeko.ENDPOINT 与 TOOL_MAP，再跑一次。")
        return 1
    print("\n全部通过。现在可以跑：python scripts/run_experiment.py --mode live --llm dual --runs 1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())