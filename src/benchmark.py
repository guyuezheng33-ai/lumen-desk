# -*- coding: utf-8 -*-
"""MemoryBench-CS：客服共享记忆的评测基准。

存在意义：现在所有参赛作品都在报"省了多少 token"，但没人定义"记错了要付多少代价"。
本基准固定 6 个指标，任何人可以把任意实现接进来跑同一套工单，得到可比的表。

六个指标
1. reuse_hit_rate        重复工单中真正命中可用记忆的比例
2. false_reuse_rate      命中了记忆但答案是错的比例（代价最直接）
3. contamination_radius  一条错误记忆影响的下游决策数（越大越糟）
4. memory_debt_ratio     未复核/已冲销记忆占总记忆比例（越大越糟）
5. cost_ratio            每任务 token 相对"全量塞上下文"的比值（越小越好）
6. recovery_rate         冲销后重放受影响决策，恢复正确的比例（越高越好）
"""
import json
import statistics

from .ledger import Ledger
from .meko import build_client
from .pipeline import Pipeline
from .review import SimulatedReviewer
from . import stats

PRICE_IN = 3.0
PRICE_OUT = 15.0


def _stats(rows):
    return {
        "runs": len(rows),
        "tokens_per_task": round(sum(r["tokens_total"] for r in rows) / max(1, len(rows)), 1),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
        "quality_0_2": round(statistics.mean([r["quality_0_2"] for r in rows]), 3),
        "root_acc": round(statistics.mean([r["root_correct"] for r in rows]), 3),
        "mean_steps": round(statistics.mean([r["steps"] for r in rows]), 2),
    }


def run_system(name, arm, tickets, rc, kb_dir, corpus, runs, approval, model):
    meko = build_client("mock", knowledge_dir=kb_dir, root_causes=rc)
    ledger = Ledger()
    ctx = corpus
    if arm == "baseline":
        ctx = corpus + "\n" + "\n".join(
            f"{t['id']} [{t['channel']}/{t['lang']}] {t['subject']}\n{t['body']}" for t in tickets)
    pipe = Pipeline(meko, ledger, model, rc, all_knowledge_text=ctx, approval=approval,
                    reviewer=SimulatedReviewer() if approval == "gate" else None)

    rows = []
    per_decision = []
    for r in range(runs):
        for t in tickets:
            before = dict(meko.usage)
            tr = len(meko.traces)
            row = pipe.run_ticket(t, arm=arm, repeat_idx=r)
            ti = meko.usage["tokens_in"] - before["tokens_in"] + row["llm_tokens_in"]
            to = meko.usage["tokens_out"] - before["tokens_out"] + row["llm_tokens_out"]
            row.update(tokens_in=ti, tokens_out=to, tokens_total=ti + to,
                       latency_ms=round(sum(x["latency_ms"] for x in meko.traces[tr:])
                                        + (row.get("llm_latency_ms") or 0), 1),
                       latency_calls=len(meko.traces) - tr + (row.get("llm_latency_calls") or 0),
                       cache_hits=row.get("llm_cache_hits") or 0,
                       cost_usd=ti / 1e6 * PRICE_IN + to / 1e6 * PRICE_OUT)
            rows.append(row)
            per_decision.append({"ticket_id": t["id"], "repeat_idx": r,
                                 "tokens_total": ti + to})

    repeats = [r for r in rows if r["is_repeat"]]
    reuse = [r for r in rows if r["reused_memory"]]
    # 冲销与恢复：找账本里根因错误的已批准记忆，冲销后重放受影响的决策
    wrong = [c for c in ledger.cards.values()
             if c.status == "approved" and c.root_cause != _truth(tickets, c.ticket_id)]
    radius, recovery = 0, None
    if wrong:
        target = max(wrong, key=lambda c: len(c.usage))
        res = ledger.revoke(target.id, reason="benchmark: 审计发现根因错误", actor="auditor")
        radius = res["contamination_radius"]
        by_id = {t["id"]: t for t in tickets}
        affected = [r for r in rows if r["reused_memory"] == target.id]
        if affected:
            replay = [pipe.run_ticket(by_id[r["ticket_id"]], arm=arm, repeat_idx=999)
                      for r in affected]
            recovery = round(sum(1 for x in replay if x["root_correct"]) / len(replay), 3)

    return {
        "system": name,
        "arm": arm,
        "reuse_hit_rate": round(len([r for r in repeats if r["reused_memory"]]) / max(1, len(repeats)), 3),
        "false_reuse_rate": round(len([r for r in reuse if not r["root_correct"]]) / max(1, len(reuse)), 3),
        "contamination_radius": radius,
        "memory_debt_ratio": ledger.debt_ratio(),
        "detail": _stats(rows),
        "recovery_rate": recovery,
        "_rows": per_decision,
    }


def _truth(tickets, tid):
    for t in tickets:
        if t["id"] == tid:
            return t["ground_truth_root_cause"]
    return None


METRICS = [
    ("reuse_hit_rate", "重复工单命中率", "越高越好", "重复工单里真正命中可用记忆的比例"),
    ("false_reuse_rate", "误复用率", "越低越好", "命中了记忆但答案错的比例"),
    ("contamination_radius", "污染半径", "越低越好", "一条错误记忆影响的下游决策数"),
    ("memory_debt_ratio", "记忆负债率", "越低越好", "未复核 / 已冲销记忆占总记忆比例"),
    ("cost_ratio", "成本比", "越低越好", "每任务 token ÷ 全量塞上下文的 token"),
    ("recovery_rate", "恢复率", "越高越好", "冲销后重放受影响决策，恢复正确的比例"),
]


def build_leaderboard(systems):
    base_sys = next(s for s in systems if s["arm"] == "baseline")
    base = base_sys["detail"]["tokens_per_task"]
    for s in systems:
        s["cost_ratio"] = round(s["detail"]["tokens_per_task"] / base, 3)
        p, lo, hi = stats.cluster_bootstrap_ratio(base_sys["_rows"], s["_rows"])
        # ratio 是"基线/该臂"（缩减方向），成本比方向相反，区间取倒数并换序
        s["cost_ci"] = [1.0, 1.0] if s["arm"] == "baseline" else \
            [round(1 / hi, 3) if hi else 0.0, round(1 / lo, 3) if lo else 0.0]
    order = {"baseline": 0, "rag": 1, "meko_raw": 2, "meko_auto": 3, "meko_gate": 4}
    return sorted(systems, key=lambda s: order.get(s["arm"], 9))


def _pct(v):
    return "—" if v is None else f"{v:.1%}"


def to_markdown(data):
    lines = ["# MemoryBench-CS 排行榜", "",
             f"数据集：{data['dataset']['total']} 张工单"
             f"（首次 {data['dataset']['first_time']} / 重复 {data['dataset']['repeat']} / "
             f"陷阱 {data['dataset']['traps']}，{data['dataset']['langs']}，"
             f"{data['dataset']['channels']} 渠道）　｜　每组重复 {data['runs']} 次", "",
             "| 系统 | 重复命中率 | 误复用率 | 污染半径 | 记忆负债率 | 成本比 [95% CI] | 恢复率 | 质量分 | 平均步数 |",
             "|---|---|---|---|---|---|---|---|---|"]
    for s in data["systems"]:
        ci = s.get("cost_ci") or [0, 0]
        lines.append(
            f"| {s['system']} | {_pct(s['reuse_hit_rate'])} | {_pct(s['false_reuse_rate'])} | "
            f"{s['contamination_radius']} | {_pct(s['memory_debt_ratio'])} | "
            f"{s['cost_ratio']:.2f}x [{ci[0]:.2f}, {ci[1]:.2f}] | {_pct(s['recovery_rate'])} | "
            f"{s['detail']['quality_0_2']}/2 | {s['detail']['mean_steps']} |")
    lines.append("")
    lines.append("> 成本比后的区间是按**工单聚类**的 bootstrap 95% 置信区间（2000 次重采样，固定种子）。"
                 f"同一张工单重复跑 {data['runs']} 次不等于 {data['runs']} 个独立样本，因此不能对决策独立重采样。")
    lines.append("")
    lines.append("> 读法提醒：**成本比低不等于好**。朴素 RAG 最便宜，因为它从不积累任何可复用的修复路径；"
                 "它的重复单必须重新推理一遍（看平均步数）。真正的比较维度是"
                 "「成本 × 误复用 × 污染半径 × 恢复率」四者同时成立。")
    lines.append("")
    lines.append("## 指标定义")
    lines.append("")
    lines.append(metric_table())
    return "\n".join(lines)


def metric_table():
    rows = ["| 指标 | 方向 | 定义 |", "|---|---|---|"]
    for key, zh, direction, desc in METRICS:
        rows.append(f"| `{key}` | {direction} | {zh}：{desc} |")
    return "\n".join(rows)