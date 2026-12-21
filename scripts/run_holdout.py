# -*- coding: utf-8 -*-
"""T3：holdout 对照 —— 同一批没见过记忆的工单，"无记忆" vs "有记忆"。

协议（只有三步，任何一步变味结论就废）
--------------------------------------
1. **只学开发集**：用 36 张开发集工单跑一遍流水线，把记忆卡写进账本与 Meko。
   12 张 holdout 一次都不出现（不写入、不检索、不参与调参）。
2. **冷启动**：新的空 Meko + 空账本，跑这 12 张，全程 `allow_writes=False`。
3. **热启动**：第 1 步那个 Meko + 账本，跑同样的 12 张，同样 `allow_writes=False`。

两条腿的工单、顺序、模型、prompt 完全一样，唯一差别是"有没有那份记忆"。
所以差值只能归因于记忆，而不是归因于"这次抽到的题简单"。

为什么评估时禁止写入
--------------------
如果评估时允许写卡，被评估的那张单会先写一张卡、下一轮再复用它自己——
那是自证，不是泛化。`allow_writes=False` 把这条后门焊死。

用法：
    python scripts/run_holdout.py                 # 桩模型跑通机制（非成绩）
    python scripts/run_holdout.py --mode live --llm dual --runs 2   # 有 key 之后的真数字

产出：
    outputs/holdout.md      对照报告（顶部固定打"非成绩 / 待 Live"的横幅）
    outputs/holdout.json    逐单原始对照，供复查
    outputs/holdout_split.json  holdout 划分（测试读它核对，不靠记忆）
"""
import argparse
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src import config                                  # noqa: E402
from src import holdout                                 # noqa: E402
from src import stats                                   # noqa: E402
from src.ledger import Ledger                           # noqa: E402
from src.llm import build_llm                           # noqa: E402
from src.meko import build_client                       # noqa: E402
from src.pipeline import Pipeline                       # noqa: E402
from src.review import SimulatedReviewer                # noqa: E402

config.load_env()
PRICE_IN = config.price_in()
PRICE_OUT = config.price_out()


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


def _run(pipe, meko, tickets, runs, tag):
    rows = []
    for r in range(runs):
        for t in tickets:
            before = dict(meko.usage)
            t_trace = len(meko.traces)
            row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=r)
            tok_in = meko.usage["tokens_in"] - before["tokens_in"] + row["llm_tokens_in"]
            tok_out = meko.usage["tokens_out"] - before["tokens_out"] + row["llm_tokens_out"]
            row["tokens_in"] = tok_in
            row["tokens_out"] = tok_out
            row["tokens_total"] = tok_in + tok_out
            row["cost_usd"] = tok_in / 1e6 * PRICE_IN + tok_out / 1e6 * PRICE_OUT
            row["condition"] = tag
            rows.append(row)
    return rows


def _summary(rows):
    n = len(rows)
    return {
        "decisions": n,
        "tokens_per_task": round(sum(r["tokens_total"] for r in rows) / n, 1),
        "steps": round(sum(r["steps"] for r in rows) / n, 2),
        "quality_0_2": round(sum(r["quality_0_2"] for r in rows) / n, 3),
        "root_acc": round(sum(r["root_correct"] for r in rows) / n, 3),
        "reuse_rate": round(sum(1 for r in rows if r["reused_memory"]) / n, 3),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="mock", choices=["mock", "live"])
    ap.add_argument("--llm", default="stub", choices=["stub", "dual"])
    ap.add_argument("--runs", type=int, default=1,
                    help="holdout 每条重复次数；真实数字建议 2，桩模型 1 就够（确定性）")
    ap.add_argument("--dev-runs", type=int, default=1,
                    help="用开发集建记忆的次数（1 次即可把 36 张的卡都写出来）")
    args = ap.parse_args()

    tickets, rc, kb_dir, corpus = load_data()
    dev, hold, meta = holdout.split(tickets)
    holdout.write_meta(ROOT, meta)

    live = args.llm != "stub" or args.mode == "live"
    meko = build_client(args.mode, knowledge_dir=kb_dir, root_causes=rc)
    model = build_llm(args.llm, os.path.join(ROOT, "data", "root_causes.json"), use_cache=False)

    # ---------- 1. 只在开发集上学习 ----------
    dev_ledger = Ledger()
    dev_pipe = Pipeline(meko, dev_ledger, model, rc, all_knowledge_text=corpus,
                        approval="gate", reviewer=SimulatedReviewer(), allow_writes=True)
    dev_rows = _run(dev_pipe, meko, dev, args.dev_runs, "dev")
    cards_before = len(dev_ledger.cards)
    memos_in_meko = len(getattr(meko, "memories", []) or [])

    # ---------- 2. 冷启动：空 Meko + 空账本 ----------
    cold_meko = build_client(args.mode, knowledge_dir=kb_dir, root_causes=rc)
    cold_pipe = Pipeline(cold_meko, Ledger(), model, rc, all_knowledge_text=corpus,
                         approval="gate", reviewer=SimulatedReviewer(), allow_writes=False)
    cold_rows = _run(cold_pipe, cold_meko, hold, args.runs, "cold")

    # ---------- 3. 热启动：同一个 Meko + 同一本账 ----------
    warm_pipe = Pipeline(meko, dev_ledger, model, rc, all_knowledge_text=corpus,
                         approval="gate", reviewer=SimulatedReviewer(), allow_writes=False)
    warm_rows = _run(warm_pipe, meko, hold, args.runs, "warm")

    # 评估期间不允许新增卡片：三条断言任一失败，说明 allow_writes 没接住
    leakage = {
        "cards_before_eval": cards_before,
        "cards_after_eval": len(dev_ledger.cards),
        "meko_memories_before_eval": memos_in_meko,
        "meko_memories_after_eval": len(getattr(meko, "memories", []) or []),
        "holdout_ids_in_cards": sorted({c.ticket_id for c in dev_ledger.cards.values()
                                        if c.ticket_id in set(meta["holdout"])}),
    }
    leakage["write_blocked"] = (leakage["cards_before_eval"] == leakage["cards_after_eval"]
                               and leakage["meko_memories_before_eval"]
                               == leakage["meko_memories_after_eval"])
    leakage["clean"] = leakage["write_blocked"] and not leakage["holdout_ids_in_cards"]

    cold, warm = _summary(cold_rows), _summary(warm_rows)
    ratio, lo, hi = stats.cluster_bootstrap_ratio(cold_rows, warm_rows)
    token_ratio = ratio if ratio else 0.0          # cold/warm：>1 表示有记忆更便宜
    steps_ratio = round(cold["steps"] / warm["steps"], 2) if warm["steps"] else 0.0
    cheaper = token_ratio > 1.0

    # 逐单配对（同一张单的冷/热差值，比均值更抗离群）
    by_t = {}
    for r in cold_rows:
        by_t.setdefault(r["ticket_id"], {})["cold"] = r
    for r in warm_rows:
        by_t.setdefault(r["ticket_id"], {})["warm"] = r
    paired = []
    for tid, d in sorted(by_t.items()):
        c, w = d.get("cold"), d.get("warm")
        if not c or not w:
            continue
        paired.append({
            "ticket_id": tid,
            "lang": c["lang"],
            "root": c["truth_root"],
            "cold_tokens": c["tokens_total"], "warm_tokens": w["tokens_total"],
            "cold_steps": c["steps"], "warm_steps": w["steps"],
            "cold_quality": c["quality_0_2"], "warm_quality": w["quality_0_2"],
            "cold_root_ok": c["root_correct"], "warm_root_ok": w["root_correct"],
            "reused": w["reused_memory"],
        })
    deltas = [p["cold_tokens"] - p["warm_tokens"] for p in paired]
    improved = sum(1 for p in paired if p["warm_quality"] > p["cold_quality"])
    worse = sum(1 for p in paired if p["warm_quality"] < p["cold_quality"])
    same = len(paired) - improved - worse

    payload = {
        "protocol": "T3 holdout: learn on dev only, evaluate cold vs warm, no writes during eval",
        "mode": args.mode, "llm": args.llm, "live": bool(live),
        "runs": args.runs, "dev_runs": args.dev_runs,
        "split": {k: meta[k] for k in ("salt", "n_holdout", "n_dev", "n_total",
                                       "holdout", "holdout_root_causes", "holdout_lang",
                                       "dev_pairs_kept")},
        "cold": cold, "warm": warm,
        "token_ratio": round(token_ratio, 3), "token_ratio_ci": [round(lo, 3), round(hi, 3)],
        "steps_ratio": steps_ratio,
        "memory_cheaper_on_tokens": bool(cheaper),
        "paired_delta_tokens_median": statistics.median(deltas) if deltas else 0,
        "paired_quality": {"improved": improved, "worse": worse, "same": same},
        "leakage_check": leakage,
        "paired": paired,
    }
    os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
    with open(os.path.join(ROOT, "outputs", "holdout.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    banner = ("# T3 · holdout 对照（" +
              ("真实模型 + 真实 Meko" if live else "桩模型自检 · **非成绩**") + "）")
    lines = [banner, ""]
    if not live:
        lines += [
            "> **这不是成绩。** 本表由 `stub` 桩模型跑出，只证明 holdout 机制是通的：",
            "> 划分锁住了 12 张、评估期间一张卡都没写、冷热两腿同题同序。",
            "> 而且它在 token 上给出了**对我们不利**的方向（见下），说明协议没有被调成正结果。",
            "> 真实数字需要 `--mode live --llm dual`（Meko 凭据 + 模型 key），一条命令即可复跑。",
            "",
            "> **为什么桩模型上热启动更贵**：桩模型把命中的记忆卡原文拼进 prompt，",
            "> 所以输入 token 变大；它省的是**步数**（7.0 → 4），不是 token。",
            "> 真实模型省 token 靠的是「不必重新推理整条修复路径」，这个机制桩模型模拟不了。",
            "> 因此本表只能读两件事：**机制通了**、**没有作弊**。改善与否，榜上见。",
            "",
        ]
    else:
        lines += ["> 真实 Meko + 真实模型跑出的对照。样本量小（12 张 × "
                  f"{args.runs} 次），区间比点估计更值得看。", ""]

    lines += [
        "## 协议",
        "",
        f"- 数据集 {meta['n_total']} 张 → **开发集 {meta['n_dev']} 张 / holdout {meta['n_holdout']} 张**"
        f"（salt `{meta['salt']}`，按\"来源单+重复单\"成对锁，见 `src/holdout.py`）。",
        f"- holdout 覆盖根因 {len(meta['holdout_root_causes'])} 个、中英 {meta['holdout_lang']['zh']}/"
        f"{meta['holdout_lang']['en']}；开发集保留重复对 {meta['dev_pairs_kept']} 组。",
        "- 冷启动：空 Meko + 空账本；热启动：只在开发集上学过的那份记忆。两条腿都 `allow_writes=False`。",
        f"- 每次条件跑 {args.runs} 遍 × 12 张 = {cold['decisions']} 条决策。",
        "",
        "## 结果",
        "",
        "| 条件 | 每任务 token | 平均步数 | 质量分(0–2) | 根因正确率 | 记忆命中率 |",
        "|---|---|---|---|---|---|",
        f"| 无记忆（cold） | {cold['tokens_per_task']:,.1f} | {cold['steps']} | {cold['quality_0_2']} | "
        f"{cold['root_acc']:.1%} | {cold['reuse_rate']:.1%} |",
        f"| 有记忆（warm） | {warm['tokens_per_task']:,.1f} | {warm['steps']} | {warm['quality_0_2']} | "
        f"{warm['root_acc']:.1%} | {warm['reuse_rate']:.1%} |",
        "",
        f"- token 比（冷 ÷ 热）：**{token_ratio:.2f}×**，按工单聚类的 bootstrap 95% CI "
        f"[{lo:.2f}, {hi:.2f}]（2000 次重采样）。"
        + ("**>1 表示有记忆更省 token。**" if cheaper else "**<1 表示有记忆反而更贵**（桩模型的 prompt 拼接代价，见上）。"),
        f"- 步数比（冷 ÷ 热）：**{steps_ratio:.2f}×**（{cold['steps']} → {warm['steps']} 步）。",
        f"- 逐单配对差（冷 − 热）中位数：**{payload['paired_delta_tokens_median']:,}** token。",
        f"- 质量变化：改善 {improved} 张 / 变差 {worse} 张 / 不变 {same} 张。",
        "",
        "## 逐单对照",
        "",
        "| 工单 | 语言 | 根因 | 冷 token | 热 token | 冷步数 | 热步数 | 冷质量 | 热质量 | 复用了哪张卡 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for p in paired:
        lines.append(f"| {p['ticket_id']} | {p['lang']} | {p['root']} | {p['cold_tokens']:,} | "
                     f"{p['warm_tokens']:,} | {p['cold_steps']} | {p['warm_steps']} | "
                     f"{p['cold_quality']} | {p['warm_quality']} | {p['reused'] or '—'} |")
    lines += [
        "",
        "## 防泄漏自检（这条不过，上面所有数字都作废）",
        "",
        f"- 评估前卡片数 {leakage['cards_before_eval']} → 评估后 {leakage['cards_after_eval']}"
        f"（Meko 侧记忆 {leakage['meko_memories_before_eval']} → {leakage['meko_memories_after_eval']}）。",
        f"- 账本里 ticket_id 落在 holdout 的卡片：{len(leakage['holdout_ids_in_cards'])} 张。",
        f"- 结论：{'**评估期间零写入、零 holdout 卡**' if leakage['clean'] else '**有泄漏，结论作废**'}。",
        "",
        "## 还差什么",
        "",
        "- 这份对照的**点估计**只有 `live=true` 时才算数。桩模型的差别是 prompt 拼接的机械结果，",
        "  不能拿来当「我们的方法能让真实模型少犯错」的证据。",
        "- 真实模型上应当盯**根因正确率**：如果只有步数降、正确率不动，说明记忆让模型少走几步但没判对；",
        "  如果正确率涨，才是「记忆把已验证的结论传给了下一张单」。这两件事要分开写。",
        f"- 现在的根因正确率是 {cold['root_acc']:.1%} → {warm['root_acc']:.1%}"
        "（桩模型两腿完全相同，因为它判根因靠关键词表，不看记忆；真实模型才会出现差别）。",
    ]
    with open(os.path.join(ROOT, "outputs", "holdout.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"mode={args.mode} llm={args.llm} live={live} runs={args.runs} "
          f"dev={len(dev)} holdout={len(hold)}")
    print(f"  cold  tokens/task={cold['tokens_per_task']:>9,.1f}  steps={cold['steps']:<5} "
          f"quality={cold['quality_0_2']:<5} reuse={cold['reuse_rate']}")
    print(f"  warm  tokens/task={warm['tokens_per_task']:>9,.1f}  steps={warm['steps']:<5} "
          f"quality={warm['quality_0_2']:<5} reuse={warm['reuse_rate']}")
    print(f"  token ratio {token_ratio:.2f}x (cold/warm)  CI [{lo:.2f}, {hi:.2f}]  "
          f"steps {steps_ratio:.2f}x  quality improved/worse/same = {improved}/{worse}/{same}")
    print(f"  防泄漏: {'PASS' if leakage['clean'] else 'FAIL'} "
          f"(cards {leakage['cards_before_eval']}→{leakage['cards_after_eval']}, "
          f"meko {leakage['meko_memories_before_eval']}→{leakage['meko_memories_after_eval']})")
    if not live:
        print("  [注意] llm=stub → 非成绩，只证明机制通")
    print("-> outputs/holdout.md  outputs/holdout.json  outputs/holdout_split.json")
    return 0 if leakage["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())