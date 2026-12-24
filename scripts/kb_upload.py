# -*- coding: utf-8 -*-
"""把 data/knowledge/*.md 真上传进 Meko 知识库（官方两步上传）。

为什么要单独一个脚本而不是塞进 run_all：上传要真 key、真网络，
而且是一次性动作（重复内容官方返回 already_uploaded，不该每次跑批都重传）。
run_all 只跑离线可复算的部分；这个脚本是"接上 key 后按一次"的那一下。

用法：
  python scripts/kb_upload.py --dry-run     # 离线：走 mock，验证去重与清单，不联网
  python scripts/kb_upload.py               # 真上传（需 .env 里 MEKO_API_KEY / MEKO_DATAPACK_ID）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
except Exception:
    pass

from src.meko import build_client  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="用 mock 客户端验证流程与去重")
    ap.add_argument("--knowledge-dir", default=os.path.join(ROOT, "data", "knowledge"))
    args = ap.parse_args()

    if args.dry_run:
        client = build_client("mock", knowledge_dir=args.knowledge_dir)
        mode = "dry-run(mock)"
    else:
        if not (os.environ.get("MEKO_API_KEY") and os.environ.get("MEKO_DATAPACK_ID")):
            print("缺少 MEKO_API_KEY / MEKO_DATAPACK_ID：真上传需要这两把钥匙。")
            print("先跑 --dry-run 验证流程，或在 .env 里补齐后重跑。")
            return 2
        client = build_client("live")
        mode = "live"

    files = sorted(f for f in os.listdir(args.knowledge_dir) if f.endswith(".md"))
    rows = []
    for fn in files:
        p = os.path.join(args.knowledge_dir, fn)
        try:
            res = client.knowledgebase_upload_document(p, agent="resolver")
        except Exception as exc:
            res = {"file": fn, "status": f"error: {type(exc).__name__}", "detail": str(exc)[:200]}
        rows.append(res)
        print(f"{res.get('status', '?'):>16}  {fn}  {res.get('sha256', '')[:12]}")

    # 第二轮：同样内容再传一次，必须全部 already_uploaded —— 证明去重真的生效
    again = [client.knowledgebase_upload_document(os.path.join(args.knowledge_dir, fn),
                                                  agent="resolver") for fn in files]
    dedup_ok = all("already_uploaded" in str(r.get("status", "")) for r in again)
    print(f"重复上传去重：{'全部 already_uploaded' if dedup_ok else '有文件被重复入库（不符预期）'}")

    out = {"mode": mode, "files": len(files), "rows": rows,
           "dedup_ok": dedup_ok, "second_pass": again,
           "usage": client.usage}
    os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
    with open(os.path.join(ROOT, "outputs", "kb_upload.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    with open(os.path.join(ROOT, "outputs", "kb_upload.md"), "w", encoding="utf-8") as f:
        f.write(f"# 知识库上传清单（{mode}）\n\n")
        f.write(f"- 文件数：{len(files)}\n- 去重生效：{'是' if dedup_ok else '否'}\n\n")
        f.write("| 文件 | 状态 | sha256 前 12 位 |\n|---|---|---|\n")
        for r in rows:
            f.write(f"| {r.get('file')} | {r.get('status')} | {r.get('sha256', '')[:12]} |\n")
    print("-> outputs/kb_upload.md / outputs/kb_upload.json")
    return 0 if dedup_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
