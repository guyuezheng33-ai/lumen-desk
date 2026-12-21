"""T1 证据：跨 agent 共享记忆（同一 memory_id 被另一个 agent 身份的决策复用）。

读三份已有产物，不重跑实验：
  outputs/ledger_gate.json  卡片（含 writer agent）+ usage（含 decision_id / ticket_id）
  outputs/runs.csv          决策级明细（含 reused_memory，用于核对命中）
  outputs/audit_report.md   trace 节选（同一 conversation 里出现 triage / resolver 两个身份）

产出：
  outputs/shared_memory.md
  outputs/shared_memory.json

口径（写进产物，别改口径讲故事）：
  * 本仓库里写入身份固定是 resolver（pipeline.py 的 memory_add），检索身份固定是 triage
    （context_search）。所以「卡片写入后，被另一张工单的决策复用」在物理上就是跨 agent 复用。
  * 这是同账号同 datapack 的共享，不声称跨账号隔离（acl_verified=false）。
"""
import csv
import json
import os
import re
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "outputs")


def load_json(name):
    with open(os.path.join(OUT, name), encoding="utf-8") as f:
        return json.load(f)


def load_runs():
    path = os.path.join(OUT, "runs.csv")
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def trace_agents():
    """从审计报告的 trace 节选里抽 (decision_id, conversation_id, 身份集合)。"""
    path = os.path.join(OUT, "audit_report.md")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    block = text.split("## trace 原始记录", 1)[-1].split("```", 2)
    body = block[1] if len(block) > 1 else ""
    decision = None
    conv = None
    agents = set()
    rows = []
    for line in body.splitlines():
        m = re.match(r"decision_id\s*=\s*(\S+)", line.strip())
        if m:
            decision = m.group(1)
            continue
        parts = line.split()
        if len(parts) >= 4 and parts[0] in ("conversation_create", "conversation_add_message"):
            agents.add(parts[1])
            if len(parts) >= 3 and parts[2].startswith("conv_"):
                conv = parts[2].split("/")[0]
    if decision:
        rows.append({"decision_id": decision, "conversation_id": conv, "agents": sorted(agents)})
    return rows


def main():
    ledger = load_json("ledger_gate.json")
    runs = load_runs()
    meta = load_json("run_meta.json")

    by_decision = {r["decision_id"]: r for r in runs}
    cards = {c["id"]: c for c in ledger["cards"]}

    # 决策级命中：只取账本闸门臂（ledger_gate.json 与之一一对应；auto 臂的卡 id 独立生成）
    hits = [r for r in runs if r.get("arm") == "meko_gate" and r.get("reused_memory")]

    per_card = defaultdict(lambda: {"writer": None, "source_ticket": None,
                                    "decisions": set(), "tickets": set(),
                                    "agents": set()})
    for r in hits:
        mid = r["reused_memory"]
        card = cards.get(mid)
        rec = per_card[mid]
        rec["writer"] = card.get("agent") if card else None
        rec["source_ticket"] = card.get("ticket_id") if card else None
        rec["decisions"].add(r["decision_id"])
        rec["tickets"].add(r["ticket_id"])
        rec["agents"].add("triage")  # 检索侧身份（context_search 固定用 triage）
        if rec["writer"]:
            rec["agents"].add(rec["writer"])  # 写入侧身份

    # 跨 agent = 复用它的决策所在工单 != 它来源的工单（写入在 resolver，检索在 triage）
    cross = {}
    cross_hits = 0
    for mid, rec in per_card.items():
        other = sorted(t for t in rec["tickets"] if t != rec["source_ticket"])
        if other:
            n_dec = sum(1 for r in hits
                        if r["reused_memory"] == mid and r["ticket_id"] != rec["source_ticket"])
            cross[mid] = {"memory_id": mid,
                          "source_ticket": rec["source_ticket"],
                          "writer_agent": rec["writer"],
                          "retrieval_agent": "triage",
                          "reuse_tickets": other,
                          "n_reuse_tickets": len(other),
                          "n_cross_ticket_decisions": n_dec,
                          "root_cause": cards[mid].get("root_cause") if mid in cards else None}
            cross_hits += n_dec

    ranked = sorted(cross.values(),
                    key=lambda x: (-x["n_reuse_tickets"], -x["n_cross_ticket_decisions"], x["memory_id"]))
    traces = trace_agents()
    multi_agent_traces = [t for t in traces if len(t["agents"]) > 1]

    result = {
        "arm": "meko_gate",
        "holdout": bool(meta.get("holdout")),
        "tickets_used": meta.get("tickets_used"),
        "live": bool(meta.get("live")),
        "cards": len(cards),
        "cards_with_hits": len(per_card),
        "cards_reused_across_tickets": len(cross),
        "cross_ticket_decision_hits": cross_hits,
        "total_reuse_hits": len(hits),
        "caveat_scope": "同账号同 datapack 共享；不声称跨账号隔离（acl_verified=false）",
        "top": ranked[:10],
        "trace_agents": traces,
    }
    with open(os.path.join(OUT, "shared_memory.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    L = []
    L.append("# T1 证据：跨 agent 共享记忆（同一 memory_id 被另一个身份的决策复用）\n")
    L.append(f"数据源：`outputs/ledger_gate.json`（{len(cards)} 条记忆）+ `outputs/runs.csv`"
             f"（{len(runs)} 条决策）+ `outputs/audit_report.md`（trace 节选）\n")
    if not result["live"]:
        L.append("> **非成绩**：本次是 `--mode mock --llm stub`（`live=false`）。"
                 "这里证明的是「共享与复用确实发生了、可核对到 memory_id 与 decision_id」，"
                 "不是模型效果分。\n")
    L.append("## 结论\n")
    L.append(f"1. 账本臂 {len(cards)} 条记忆里，**{len(per_card)} 条被决策复用**，"
             f"共 **{len(hits)} 次**命中。")
    L.append(f"2. 其中 **{len(cross)} 条记忆被「另一张工单」的决策复用**，"
             f"合计 **{cross_hits} 次跨工单命中**——写入身份是 `resolver`，"
             f"检索身份是 `triage`，所以跨工单即跨 agent。")
    L.append(f"3. 同一 conversation 内出现两个身份：`{traces[0]['conversation_id'] if traces else '—'}`"
             f"（{', '.join(traces[0]['agents']) if traces else '—'}），"
             f"共 {len(multi_agent_traces)} 条 trace 出现 ≥2 个身份（本节选只展开 1 条）。")
    L.append(f"4. 口径边界：{result['caveat_scope']}。\n")

    L.append("## 复用最多的记忆（前 10）\n")
    L.append("| memory_id | 根因 | 写入身份 | 来源工单 | 复用它的工单数 | 跨工单决策数 |")
    L.append("|---|---|---|---|---|---|")
    for x in ranked[:10]:
        L.append(f"| `{x['memory_id']}` | {x['root_cause']} | {x['writer_agent']} | "
                 f"{x['source_ticket']} | {x['n_reuse_tickets']} | {x['n_cross_ticket_decisions']} |")

    L.append("\n## 同一条记忆的两侧回执（举证链）\n")
    if ranked:
        mid = ranked[0]["memory_id"]
        src = ranked[0]["source_ticket"]
        sel = [r for r in hits if r["reused_memory"] == mid and r["ticket_id"] != src][:3]
        L.append(f"记忆 `{mid}`（根因 `{ranked[0]['root_cause']}`）由 `resolver` 在 {src} 上写入；"
                 f"随后被以下决策以 `triage` 身份检索命中并采用：\n")
        L.append("| decision_id | 工单 | 命中该卡 | 步数 | token |")
        L.append("|---|---|---|---|---|")
        for r in sel:
            L.append(f"| `{r['decision_id']}` | {r['ticket_id']} | `{mid}` | "
                     f"{r['steps']} | {r['tokens_total']} |")
        L.append("\n对应 usage 记录（账本内，`decision_id` 可回查）：")
        for u in cards[mid].get("usage", [])[:4]:
            L.append(f"- `{u['decision_id']}` @ {u['ticket_id']}")
    L.append("\n## 复现\n")
    L.append("```")
    L.append("python scripts\\run_experiment.py --runs 5        # 生成账本与 runs.csv")
    L.append("python scripts\\shared_memory.py                 # 生成本表")
    L.append("python -m pytest -q tests\\test_shared_memory.py # 断言共享证据自洽")
    L.append("```")

    with open(os.path.join(OUT, "shared_memory.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")

    print(f"cards={len(cards)} reused={len(per_card)} hits={len(hits)} "
          f"cross_ticket_cards={len(cross)} cross_ticket_hits={cross_hits} "
          f"trace_multi_agent={len(multi_agent_traces)}")
    print("wrote outputs/shared_memory.md + outputs/shared_memory.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())