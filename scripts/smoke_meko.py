# -*- coding: utf-8 -*-
"""Meko 连通性自检（P0 门槛）

拿到 API key 后**第一件事**跑这个，别急着写业务代码。

它会依次验证：
1. key 能否通过鉴权（记得必须带 User-Agent，否则官方服务会拒）；
2. datapack 能否列出；
3. conversation_create / add_message 能否写入；
4. memory_add 能否写入；
5. context_search 能否召回；
6. 把本次用量打印出来，方便和 Settings > Usage 对账。

用法：
    $env:MEKO_API_KEY="mko_tkn_..."
    $env:MEKO_DATAPACK_ID="<你的 datapack id>"
    python scripts/smoke_meko.py

注意：每跑一次都会消耗免费额度（turn / search / memory add）。
免费额度是**终身一次性、不重置**的，所以这个脚本只跑一遍，通过了就别反复跑。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

BASE = "https://api.mekodata.ai/api/v1"


def main():
    import requests

    key = os.environ.get("MEKO_API_KEY")
    dp = os.environ.get("MEKO_DATAPACK_ID")
    if not key or not dp:
        print("缺 MEKO_API_KEY 或 MEKO_DATAPACK_ID，先设环境变量。")
        return 1

    h = {"Authorization": f"Bearer {key}",
         "User-Agent": "contextcon-ledger/0.1 (smoke test)",
         "Content-Type": "application/json"}
    steps = []

    def call(name, method, path, payload=None):
        url = f"{BASE}{path}"
        t0 = time.time()
        r = requests.request(method, url, json=payload, headers=h, timeout=60) \
            if method != "GET" else requests.get(url, headers=h, timeout=60)
        ms = (time.time() - t0) * 1000
        ok = r.status_code < 400
        steps.append({"step": name, "status": r.status_code, "ok": ok, "ms": round(ms, 1)})
        print(f"[{'OK ' if ok else 'FAIL'}] {name:<22} HTTP {r.status_code}  {ms:.0f}ms")
        if not ok:
            print("      body:", r.text[:400])
            return None
        try:
            return r.json()
        except Exception:
            return {}

    call("list datapacks", "GET", "/datapacks")
    conv = call("conversation_create", "POST", f"/datapacks/{dp}/conversations",
                {"title": "smoke-test", "metadata": {"agent": "triage"}})
    conv_id = (conv or {}).get("id")
    if not conv_id:
        print("\n拿不到 conversation id，后面的写入测试跳过。字段名请对照 openapi.json 核对。")
        print(json.dumps(steps, ensure_ascii=False, indent=2))
        return 1

    call("conversation_add_message", "POST", f"/datapacks/{dp}/conversations/{conv_id}/messages",
         {"role": "user", "content": "冒烟测试：客户说订单 A123 扣款两次。"})
    call("memory_add", "POST", f"/datapacks/{dp}/memory",
         {"content": "冒烟测试记忆：订单重复扣款通常由支付回调重试导致",
          "metadata": {"root_cause": "PAY_DOUBLE_CHARGE", "product_version": "v2.3",
                       "source": "smoke-test"}})
    call("context_search", "POST", f"/datapacks/{dp}/search/context",
         {"query": "订单扣款两次", "limit_per_source": 3})

    print("\n用量核对（拿这个和门户 Settings > Usage 比）：")
    print(json.dumps(steps, ensure_ascii=False, indent=2))
    print("\n全部通过就说明 P0 门槛 G1 达成，可以进 48 张工单的正式跑批。")
    return 0


if __name__ == "__main__":
    sys.exit(main())