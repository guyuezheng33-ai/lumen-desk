# -*- coding: utf-8 -*-
"""跑批入口。

用法：
    python scripts/run_experiment.py --mode mock --runs 3
    python scripts/run_experiment.py --mode live --runs 1   # 需 MEKO_API_KEY / MEKO_DATAPACK_ID

产出（outputs/）：
    runs.csv              每次运行的原始记录，抽查用
    metrics.md            08 的五列结果表
    audit_report.md       07 的审计报告 + 10 条决策走查
    explain_card.md       07 的 2 分钟解释卡
    contamination_demo.md 冲销与污染半径
    ledger_gate.json      审批闸门模式的账本快照
    ledger_auto.json      自动通过模式的账本快照
"""
import argparse
import csv
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src.meko import build_client                      # noqa: E402
from src.ledger import Ledger                          # noqa: E402
from src.model import StubModel                        # noqa: E402
from src.llm import build_llm                          # noqa: E402
from src.pipeline import Pipeline                      # noqa: E402
from src.review import SimulatedReviewer                # noqa: E402
import src.links_report as links_report                 # noqa: E402
from src import config                                 # noqa: E402
from src import holdout                                # noqa: E402
from src import report                                 # noqa: E402

# .env 先加载（不覆盖已有环境变量），否则 `cp .env.example .env` 等于白做
config.load_env()

PRICE_IN = config.price_in()     # $ / 1M input tokens，可用 PRICE_IN_PER_1M 覆盖
PRICE_OUT = config.price_out()   # $ / 1M output tokens，可用 PRICE_OUT_PER_1M 覆盖


def load_data():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        payload = json.load(f)
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        rc = json.load(f)
    kb_dir = os.path.join(ROOT, "data", "knowledge")
    corpus = ""
    for fn in sorted(os.listdir(kb_dir)):
        if fn.endswith(".md"):
            with open(os.path.join(kb_dir, fn), encoding="utf-8") as f:
                corpus += f.read() + "\n"
    return payload["tickets"], rc, kb_dir, corpus


def run_arm(arm, tickets, rc, kb_dir, corpus, runs, ledgers, llm_mode="stub",
            meko_mode="mock", use_cache=True, reviewers=None, links=False):
    """一个臂独立跑一遍：独立客户端、独立账本，避免记忆跨臂污染。"""
    # 客户端按 --mode 真正构造：mock 才用 mock，live 用真 MCP 客户端（缺凭据直接抛错）
    meko = build_client(meko_mode, knowledge_dir=kb_dir, root_causes=rc)
    ledger = Ledger()
    ledgers[arm] = ledger
    approval = "auto" if arm == "meko_auto" else "gate"
    # 基线是把"全部历史 + 全部文档"直接塞进上下文，这才是现实里最常见的做法。
    # 历史只包含工单可见字段（id/渠道/语言/标题/正文），不含任何 ground_truth_*。
    context_text = corpus
    if arm == "baseline":
        context_text = corpus + "\n" + "\n".join(
            f"{t['id']} [{t['channel']}/{t['lang']}] {t['subject']}\n{t['body']}" for t in tickets)
    model = build_llm(llm_mode, os.path.join(ROOT, "data", "root_causes.json"),
                      use_cache=use_cache)
    # 审批闸门需要"人"：实验里用确定性评审替身，账本会记 simulated=true
    reviewer = SimulatedReviewer() if approval == "gate" else None
    if reviewers is not None:
        reviewers[arm] = reviewer
    pipe = Pipeline(meko, ledger, model, rc, all_knowledge_text=context_text,
                    approval=approval, reviewer=reviewer, links=links)

    out = []
    for r in range(runs):
        for t in tickets:
            before = dict(meko.usage)
            t_trace = len(meko.traces)
            row = pipe.run_ticket(t, arm=arm, repeat_idx=r)
            tok_in = meko.usage["tokens_in"] - before["tokens_in"] + row["llm_tokens_in"]
            tok_out = meko.usage["tokens_out"] - before["tokens_out"] + row["llm_tokens_out"]
            meko_latency = sum(x["latency_ms"] for x in meko.traces[t_trace:])
            row["tokens_in"] = tok_in
            row["tokens_out"] = tok_out
            row["tokens_total"] = tok_in + tok_out
            # 延迟只统计"真实发生的调用"：meko trace 条数 + 未命中缓存的 LLM 调用数。
            # 缓存命中的调用不贡献 0ms，而是记进 cache_hits 单列。
            row["latency_ms"] = round(meko_latency + row["llm_latency_ms"], 1)
            row["latency_calls"] = len(meko.traces) - t_trace + row["llm_latency_calls"]
            row["cache_hits"] = row["llm_cache_hits"]
            row["cost_usd"] = tok_in / 1e6 * PRICE_IN + tok_out / 1e6 * PRICE_OUT
            out.append(row)
    return out, meko, ledger


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="mock", choices=["mock", "live"],
                    help="mock=本地 Mock Meko；live=真实 MCP 客户端（需 MEKO_API_KEY / MEKO_DATAPACK_ID）")
    ap.add_argument("--llm", default="stub", choices=["stub", "dual"])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--cache", default="off", choices=["on", "off"],
                    help="off（默认）=关闭磁盘缓存，保证每次重复都是独立调用；on=允许缓存并单列 cache_hits")
    ap.add_argument("--holdout", default="on", choices=["on", "off"],
                    help="on（默认）=只跑 36 张开发集，12 张 holdout 留给 T3；"
                         "off=全 48 张都学都测（会污染 holdout，只用于对照）")
    ap.add_argument("--links", default="off", choices=["on", "off"],
                    help="on=打开记忆链接的一跳扩散（对照实验用；实测增益小，默认 off）")
    args = ap.parse_args()
    use_cache = args.cache == "on"

    tickets, rc, kb_dir, corpus = load_data()
    split_meta = None
    if args.holdout == "on":
        # holdout 协议：主实验只在开发集上学与测，12 张锁起来。
        # 这样 ledger_gate.json / ledger_auto.json 里不会出现任何 holdout 工单的卡，
        # T3 的"没见过"才是真的没见过。
        tickets, holdout_tickets, split_meta = holdout.split(tickets)
        holdout.write_meta(ROOT, split_meta)
    tickets_by_id = {t["id"]: t for t in tickets}
    os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)

    arms = ["baseline", "meko_gate", "meko_auto"] if args.mode == "mock" else ["baseline", "meko_gate"]
    all_rows, ledgers, mekos, reviewers = [], {}, {}, {}
    for arm in arms:
        rows, meko, ledger = run_arm(arm, tickets, rc, kb_dir, corpus, args.runs, ledgers,
                                     args.llm, meko_mode=args.mode, use_cache=use_cache,
                                     reviewers=reviewers, links=(args.links == "on"))
        all_rows.extend(rows)
        mekos[arm] = meko
        ledger.save(os.path.join(ROOT, "outputs", f"ledger_{arm.replace('meko_', '')}.json"))

    # ---- runs.csv ----
    keys = ["decision_id", "ticket_id", "arm", "repeat_idx", "is_repeat", "is_trap", "lang",
            "category", "pred_root", "truth_root", "root_correct", "step_coverage",
            "coverage_detail", "pred_steps",
            "quality", "quality_0_2", "steps", "escalated", "reused_memory", "reuse_via",
            "version_mode",
            "cross_version_reuse", "memory_written",
            "approval_actor", "review_agree", "artifact", "artifact_status", "match_quality",
            "tokens_in", "tokens_out", "tokens_total", "context_tokens",
            "latency_ms", "latency_calls", "cache_hits", "cost_usd"]
    with open(os.path.join(ROOT, "outputs", "runs.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(all_rows)

    # ---- 报告 ----
    meta = {"mode": args.mode, "runs": args.runs,
            "holdout": (args.holdout == "on"),
            "tickets_used": len(tickets),
            "holdout_tickets": (split_meta["n_holdout"] if split_meta else 0),
            "model": ("stub（live=false，桩模型；数字仅用于结构验证）" if args.llm == "stub"
                      else "dual（live=true，双家族真实模型）"),
            "llm": args.llm, "llm_live": args.llm != "stub",
            "cache": "on" if use_cache else "off",
            "price_in": PRICE_IN, "price_out": PRICE_OUT,
            "reviewer": {a: (rev.stats() if rev else None) for a, rev in reviewers.items()},
            "ledgers": {a: l.stats() for a, l in ledgers.items()}}
    metrics, quality_ok, sums = report.build_metrics(all_rows, meta)
    with open(os.path.join(ROOT, "outputs", "metrics.md"), "w", encoding="utf-8") as f:
        f.write(metrics)

    # 链接式记忆的独立报告：连了多少边、靠它复用了几次（后者从 runs.csv 数出来）
    link_stats = links_report.build(all_rows, ledgers,
                                    os.path.join(ROOT, "outputs", "memory_links"))

    # 运行元信息落盘：页面与基准都要能读到"这次到底是 mock 还是 live"
    with open(os.path.join(ROOT, "outputs", "run_meta.json"), "w", encoding="utf-8") as f:
        json.dump({"mode": args.mode, "llm": args.llm, "live": meta["llm_live"],
                   "cache": meta["cache"], "runs": args.runs,
                   "holdout": meta["holdout"], "tickets_used": meta["tickets_used"],
                   "holdout_tickets": meta["holdout_tickets"],
                   "decisions": len(all_rows), "tickets": len(tickets),
                   "price_in": PRICE_IN, "price_out": PRICE_OUT,
                   "reviewer": meta["reviewer"],
                   "meko_usage": {a: m.usage for a, m in mekos.items()},
                   "ledgers": {a: l.stats() for a, l in ledgers.items()}}, f, ensure_ascii=False, indent=2)

    audit, picked = report.build_audit(all_rows, mekos["meko_gate"], ledgers["meko_gate"], tickets_by_id)
    with open(os.path.join(ROOT, "outputs", "audit_report.md"), "w", encoding="utf-8") as f:
        f.write(audit)

    target = next((r for r in picked if r["reused_memory"]), picked[0])
    card = report.build_explain_card(target, mekos["meko_gate"], ledgers["meko_gate"], tickets_by_id)
    with open(os.path.join(ROOT, "outputs", "explain_card.md"), "w", encoding="utf-8") as f:
        f.write(card)

    contam = report.build_contamination(all_rows, ledgers, tickets_by_id)
    with open(os.path.join(ROOT, "outputs", "contamination_demo.md"), "w", encoding="utf-8") as f:
        f.write(contam)

    # ---- 控制台摘要 ----
    print(f"mode={args.mode} llm={args.llm} cache={args.cache} runs={args.runs} "
          f"tickets={len(tickets)} (holdout={meta['holdout']}, "
          f"locked={meta['holdout_tickets']}) decisions={len(all_rows)}")
    if args.llm == "stub":
        print("  [注意] llm=stub → live=false，下列数字是结构验证，不是模型成绩")
    for s in sums:
        print(f"  {s['arm']:<10} tokens/task={s['tokens_per_task']:>9,.0f}  "
              f"quality={s['quality_0_2']:<5} steps={s['mean_steps']:<5} "
              f"reuse={s['reuse_rate']}  cache_hits={s.get('cache_hits', 0)}")
    base, gate = sums[0], sums[1]
    print(f"  reduction vs baseline: {base['total_tokens'] / gate['total_tokens']:.2f}x")
    print(f"  quality gate: {'PASS' if quality_ok else 'FAIL'}")
    st = ledgers['meko_gate'].stats()
    print(f"  ledger(gate) debt_ratio={st['debt_ratio']}  cards={st['total']}  "
          f"auto_approved={st['auto_approved']}  proposed={st['by_status'].get('proposed', 0)}")
    if reviewers.get("meko_gate"):
        print(f"  reviewer(gate) {reviewers['meko_gate'].stats()}")
    print("outputs written to:", os.path.join(ROOT, "outputs"))


if __name__ == "__main__":
    main()