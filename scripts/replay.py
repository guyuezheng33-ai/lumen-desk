# -*- coding: utf-8 -*-
"""replay / resume：从落盘账本恢复状态，重放一条历史决策，打印前后对照。

官方在 Challenge 07 里明确鼓励 replay / resume。这个脚本证明的是三件事：
1. 账本可以脱离进程恢复（`Ledger.load`），不是内存里的临时对象；
2. 同一条决策重放后，复用来源、根因判定、步数可以逐字段对照；
3. 冲销/争议之后再重放，结果会变——说明"治理动作"真的作用在了决策上。

用法：
  python scripts/replay.py --decision dec_TCK-006_0
  python scripts/replay.py --decision dec_TCK-006_0 --revoke mem_xxx   # 冲销后再重放
"""
import argparse
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src.ledger import Ledger              # noqa: E402
from src.llm import build_llm              # noqa: E402
from src.pipeline import Pipeline          # noqa: E402
from src.meko import build_client          # noqa: E402


def load_env():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        tickets = json.load(f)["tickets"]
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        rc = json.load(f)
    kb = os.path.join(ROOT, "data", "knowledge")
    corpus = ""
    for fn in sorted(os.listdir(kb)):
        if fn.endswith(".md"):
            corpus += open(os.path.join(kb, fn), encoding="utf-8").read() + "\n"
    return tickets, rc, kb, corpus


def find_record(decision_id):
    path = os.path.join(ROOT, "outputs", "runs.csv")
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["decision_id"] == decision_id:
                return r
    return None


def first_reused_decision():
    """No hard-coded ticket id: take the first decision that actually reused a card."""
    p = os.path.join(ROOT, "outputs", "runs.csv")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r.get("reused_memory"):
            return r["decision_id"]
    return rows[0]["decision_id"] if rows else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--decision", default=None,
                    help="例如 dec_TCK-101_0；省略则自动取第一条复用成功的决策")
    ap.add_argument("--ledger", default=os.path.join(ROOT, "outputs", "ledger_gate.json"))
    ap.add_argument("--revoke", default=None, help="先冲销这条记忆，再重放")
    args = ap.parse_args()

    if not args.decision:
        args.decision = first_reused_decision()
        if not args.decision:
            print("runs.csv 里没有可用决策（先跑 scripts/run_experiment.py）")
            return 2

    rec = find_record(args.decision)
    if not rec:
        print(f"找不到决策 {args.decision}（先跑 scripts/run_experiment.py）")
        return 2

    tickets, rc, kb, corpus = load_env()
    ticket = next(t for t in tickets if t["id"] == rec["ticket_id"])
    ledger = Ledger().load(args.ledger if os.path.exists(args.ledger)
                           else os.path.join(ROOT, "outputs", "ledger_gate.json"))
    model = build_llm("stub", os.path.join(ROOT, "data", "root_causes.json"))
    meko = build_client("mock", knowledge_dir=kb, root_causes=rc)
    for c in ledger.cards.values():
        meko.memory_add(c.to_dict(), c.agent)
    pipe = Pipeline(meko, ledger, model, rc, all_knowledge_text=corpus, approval="gate")

    print(f"决策 {args.decision}　工单 {ticket['id']}　[{ticket['category']}] {ticket['subject']}")
    print(f"原始记录：复用={rec['reused_memory'] or '无'}　根因={rec['pred_root']}"
          f"（{'正确' if rec['root_correct'] == '1' else '错误'}）　步数={rec['steps']}　"
          f"token={rec['tokens_total']}")

    if args.revoke:
        res = ledger.revoke(args.revoke, reason="replay 演示：人工冲销", actor="auditor")
        print(f"\n先冲销 {args.revoke}：污染半径 {res['contamination_radius']}"
              f"，受影响决策 {len(res['affected_decisions'])} 条，"
              f"受影响工单 {len(res['affected_tickets'])} 张")

    before = dict(meko.usage)
    row = pipe.run_ticket(ticket, arm="meko_gate", repeat_idx=999)
    row["tokens_total"] = ((meko.usage["tokens_in"] - before["tokens_in"] + row["llm_tokens_in"])
                           + (meko.usage["tokens_out"] - before["tokens_out"] + row["llm_tokens_out"]))
    total = row["tokens_total"]
    total = row.get("tokens_total") or (row["tokens_in"] + row["tokens_out"])
    print(f"\n重放结果：复用={row['reused_memory'] or '无'}　根因={row['pred_root']}"
          f"（{'正确' if row['root_correct'] else '错误'}）　步数={row['steps']}　"
          f"token={total}")
    same_root = row["pred_root"] == rec["pred_root"]
    print(f"\n对照：根因判定{'一致' if same_root else '改变'}；"
          f"复用来源{'一致' if (row['reused_memory'] or '') == rec['reused_memory'] else '改变'}")

    out = {
        "decision_id": args.decision, "ticket_id": ticket["id"],
        "before": {k: rec[k] for k in ("reused_memory", "pred_root", "root_correct", "steps",
                                       "tokens_total")},
        "after": {k: (total if k == "tokens_total" else row[k])
                  for k in ("reused_memory", "pred_root", "root_correct", "steps",
                            "tokens_total")},
        "revoked": args.revoke,
    }
    path = os.path.join(ROOT, "outputs", f"replay_{args.decision}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n-> {os.path.relpath(path, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())