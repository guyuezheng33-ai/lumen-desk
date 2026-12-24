# -*- coding: utf-8 -*-
"""消融：把账本压成一页"值班简令"，给新上岗的 agent 当常驻上下文，值不值？

场景（这就是它的唯一用途）
--------------------------
不是给老手用。老手有卡、有检索。这页纸是给**第一天上班的人**：
手里没有任何记忆卡、也没权限翻档案，只有一张便签。

协议
----
1. 只在 36 张开发集上学习（gate 臂，允许写入），得到账本与已批准卡。
2. 用批准卡生成简令（`src/consolidate.py`），预算 320 token。
3. 在 12 张 holdout 上跑四条腿，全程 `allow_writes=False`：
   - `cold`：空账本、无简令（= outputs/holdout.md 的 cold 腿）
   - `brief`：整页常驻注入
   - `brief1`：按单只取一条，命中才注入
   - `warm`：有账本、无简令（参照上限）
4. 逐单配对比差值。

判据（先写死，免得看到数字再编理由）
----------------------------------
任何一条腿相对 `cold` 值得进主线，须同时满足：
  - 根因准确率不下降，且
  - 每单 token 增幅 < 12%，且
  - 步数下降 ≥ 0.3，或质量分上升 ≥ 0.05
否则只作负结果留档，主线不动。

用法：
    python scripts/consolidation_ablation.py
产出：
    outputs/consolidation_ablation/metrics.md|json|runs.csv
    outputs/playbook.md      真正的那页纸（含 token 数）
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

from src import config                    # noqa: E402
from src import holdout                   # noqa: E402
from src.consolidate import build_playbook, select_entry  # noqa: E402
from src.ledger import Ledger             # noqa: E402
from src.llm import build_llm             # noqa: E402
from src.meko import build_client         # noqa: E402
from src.pipeline import Pipeline         # noqa: E402
from src.review import SimulatedReviewer  # noqa: E402

config.load_env()
PRICE_IN = config.price_in()
PRICE_OUT = config.price_out()
OUT = os.path.join(ROOT, "outputs", "consolidation_ablation")


def load_data():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        tickets = json.load(f)["tickets"]
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        rc = json.load(f)
    kb_dir = os.path.join(ROOT, "data", "knowledge")
    corpus = ""
    for fn in sorted(os.listdir(kb_dir)):
        if fn.endswith(".md"):
            with open(os.path.join(kb_dir, fn), encoding="utf-8") as f:
                corpus += f.read() + "\n"
    return tickets, rc, kb_dir, corpus


def run_arm(meko, ledger, model, rc, corpus, tickets, tag, injected="", runs=1):
    pipe = Pipeline(meko, ledger, model, rc, all_knowledge_text=corpus, approval="gate",
                    reviewer=SimulatedReviewer(), allow_writes=False,
                    injected_context=injected)
    rows = []
    for r in range(runs):
        for t in tickets:
            before = dict(meko.usage)
            row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=r)
            tok_in = (meko.usage["tokens_in"] - before["tokens_in"]
                      + row["llm_tokens_in"])
            tok_out = (meko.usage["tokens_out"] - before["tokens_out"]
                       + row["llm_tokens_out"])
            row.update({"tokens_in": tok_in, "tokens_out": tok_out,
                        "tokens_total": tok_in + tok_out,
                        "cost_usd": tok_in / 1e6 * PRICE_IN + tok_out / 1e6 * PRICE_OUT,
                        "condition": tag})
            rows.append(row)
    return rows, pipe


def summarize(rows):
    n = len(rows)
    return {
        "decisions": n,
        "tokens_per_task": round(sum(r["tokens_total"] for r in rows) / n, 1),
        "steps": round(sum(r["steps"] for r in rows) / n, 2),
        "quality_0_2": round(sum(r["quality_0_2"] for r in rows) / n, 3),
        "root_acc": round(sum(r["root_correct"] for r in rows) / n, 3),
        "reuse_rate": round(sum(1 for r in rows if r["reused_memory"]) / n, 3),
    }


def compare(cold_rows, rows, tag):
    by_t = {}
    for r in cold_rows:
        by_t.setdefault(r["ticket_id"], {})["cold"] = r
    for r in rows:
        by_t.setdefault(r["ticket_id"], {})[tag] = r
    d_tok, d_stp = [], []
    for tid, d in sorted(by_t.items()):
        a, b = d.get("cold"), d.get(tag)
        if not a or not b:
            continue
        d_tok.append(b["tokens_total"] - a["tokens_total"])
        d_stp.append(a["steps"] - b["steps"])
    return {
        "tokens_mean": round(statistics.mean(d_tok), 1) if d_tok else 0.0,
        "steps_mean_drop": round(statistics.mean(d_stp), 2) if d_stp else 0.0,
        "n_pairs": len(d_tok),
    }


def judge(s_cold, s_arm, cmp_):
    pct = cmp_["tokens_mean"] / s_cold["tokens_per_task"] if s_cold["tokens_per_task"] else 0
    ok_acc = s_arm["root_acc"] >= s_cold["root_acc"]
    ok_tok = pct < 0.12
    ok_eff = (cmp_["steps_mean_drop"] >= 0.3
              or (s_arm["quality_0_2"] - s_cold["quality_0_2"]) >= 0.05)
    return {"tokens_pct": round(pct, 3), "acc_not_worse": ok_acc,
            "token_uplift_lt_12pct": ok_tok, "efficiency_gain": ok_eff,
            "verdict": "SHIP" if (ok_acc and ok_tok and ok_eff) else "KEEP-OFF"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="mock", choices=["mock", "live"])
    ap.add_argument("--llm", default="stub", choices=["stub", "dual"])
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--budget", type=int, default=320)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    tickets, rc, kb_dir, corpus = load_data()
    dev, hold, meta = holdout.split(tickets)
    holdout.write_meta(ROOT, meta)

    meko = build_client(args.mode, knowledge_dir=kb_dir, root_causes=rc)
    model = build_llm(args.llm, os.path.join(ROOT, "data", "root_causes.json"), use_cache=False)

    # ---------- 1. 学习（只在开发集） ----------
    led = Ledger()
    dev_pipe = Pipeline(meko, led, model, rc, all_knowledge_text=corpus, approval="gate",
                        reviewer=SimulatedReviewer(), allow_writes=True)
    for t in dev:
        dev_pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)

    # ---------- 2. 压成一页 ----------
    book = build_playbook(led, budget=args.budget)
    with open(os.path.join(ROOT, "outputs", "playbook.md"), "w", encoding="utf-8") as f:
        f.write("# 值班简令（由已批准记忆压缩而成）\n\n")
        f.write(f"- 预算：{book['budget']} token\n- 实际：**{book['tokens']} token**\n")
        f.write(f"- 收入根因：{len(book['entries'])} 类 / 覆盖 {book['cards_used']} 张已批准卡\n")
        if book["dropped"]:
            f.write(f"- 预算外未收入：{', '.join(book['dropped'])}\n")
        f.write("\n```\n" + book["text"].strip() + "\n```\n")

    # ---------- 3. 四条腿（holdout，全部禁写） ----------
    cold_meko, cold_led = build_client(args.mode, knowledge_dir=kb_dir,
                                       root_causes=rc), Ledger()
    cold, _ = run_arm(cold_meko, cold_led, model, rc, corpus, hold, "cold", runs=args.runs)

    brief_meko, brief_led = build_client(args.mode, knowledge_dir=kb_dir,
                                         root_causes=rc), Ledger()
    brief, _ = run_arm(brief_meko, brief_led, model, rc, corpus, hold, "brief",
                       injected=book["text"], runs=args.runs)

    # brief1：整页太吵 → 按单只取一条，命中才注入
    brief1_meko, brief1_led = build_client(args.mode, knowledge_dir=kb_dir,
                                           root_causes=rc), Ledger()

    def _pick(ticket):
        return select_entry(book, ticket)

    brief1, pipe1 = run_arm(brief1_meko, brief1_led, model, rc, corpus, hold, "brief1",
                            injected=_pick, runs=args.runs)
    picks = pipe1.injected_picks

    warm, _ = run_arm(meko, led, model, rc, corpus, hold, "warm", runs=args.runs)

    s_cold, s_brief, s_brief1, s_warm = (summarize(cold), summarize(brief),
                                         summarize(brief1), summarize(warm))
    c_brief, c_brief1 = compare(cold, brief, "brief"), compare(cold, brief1, "brief1")
    j_brief, j_brief1 = judge(s_cold, s_brief, c_brief), judge(s_cold, s_brief1, c_brief1)
    best = "brief1" if j_brief1["verdict"] == "SHIP" else (
        "brief" if j_brief["verdict"] == "SHIP" else "none")

    payload = {
        "protocol": ("learn on 36 dev tickets -> compress to one brief (budget %d tok) -> "
                     "evaluate on 12 holdout, allow_writes=False" % args.budget),
        "playbook": {k: book[k] for k in ("tokens", "cards_used", "dropped", "budget")},
        "arms": {"cold": s_cold, "brief": s_brief, "brief1": s_brief1, "warm": s_warm},
        "brief1_coverage": picks,
        "vs_cold": {"brief": c_brief, "brief1": c_brief1},
        "criteria": {"brief": j_brief, "brief1": j_brief1},
        "verdict": best,
        "rows": len(cold) + len(brief) + len(brief1) + len(warm),
    }
    with open(os.path.join(OUT, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    with open(os.path.join(OUT, "runs.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        cols = ["condition", "ticket_id", "lang", "steps", "tokens_total", "quality_0_2",
                "root_correct", "reused_memory"]
        w.writerow(cols)
        for r in cold + brief + brief1 + warm:
            w.writerow([r.get(c) for c in cols])

    def row(name, s):
        return (f"| {name} | {s['tokens_per_task']} | {s['steps']} | {s['quality_0_2']} "
                f"| {s['root_acc']} | {s['reuse_rate']} |")

    lines = [
        "# 消融：一页值班简令，给新上岗的 agent 值不值",
        "",
        "> 场景只有一个：**没有记忆卡、没有检索权限的第一天**。对照的是 cold 腿，不是 warm 腿。",
        "",
        f"简令 **{book['tokens']} token**（预算 {book['budget']}），覆盖 "
        f"{len(book['entries'])} 类根因 / {book['cards_used']} 张已批准卡；"
        f"按单取条命中 {picks}/{len(cold)} 单。",
        "",
        "| 腿 | 每单 token | 步数 | 质量 0–2 | 根因准确率 | 复用率 |",
        "|---|---|---|---|---|---|",
        row("cold（空手）", s_cold),
        row("brief（整页常驻）", s_brief),
        row("brief1（按单取一条）", s_brief1),
        row("warm（有账本，上限）", s_warm),
        "",
        f"逐单配对（vs cold）：整页 token {c_brief['tokens_mean']:+.1f}/单"
        f"（{j_brief['tokens_pct']:+.1%}）、步数 {c_brief['steps_mean_drop']:+.2f}；"
        f"按单取条 token {c_brief1['tokens_mean']:+.1f}/单"
        f"（{j_brief1['tokens_pct']:+.1%}）、步数 {c_brief1['steps_mean_drop']:+.2f}。",
        "",
        "## 判据（先写死再看数）",
        "",
        "| 判据 | brief | brief1 |",
        "|---|---|---|",
        f"| 根因准确率不下降 | {'通过' if j_brief['acc_not_worse'] else '未通过'} "
        f"| {'通过' if j_brief1['acc_not_worse'] else '未通过'} |",
        f"| token 增幅 < 12% | {'通过' if j_brief['token_uplift_lt_12pct'] else '未通过'} "
        f"| {'通过' if j_brief1['token_uplift_lt_12pct'] else '未通过'} |",
        f"| 步数 −0.3 或质量 +0.05 | {'通过' if j_brief['efficiency_gain'] else '未通过'} "
        f"| {'通过' if j_brief1['efficiency_gain'] else '未通过'} |",
        f"| 结论 | {j_brief['verdict']} | {j_brief1['verdict']} |",
        "",
        f"**最终：{ '进主线 = ' + best if best != 'none' else '两条腿都不进主线，主线不动' }**",
        "",
        "> 口径：stub 模型、mock Meko，数字用于机制比对，不是线上成绩。",
    ]
    with open(os.path.join(OUT, "metrics.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(json.dumps({"verdict": best, "playbook_tokens": book["tokens"],
                      "coverage": picks, "cold": s_cold, "brief": s_brief,
                      "brief1": s_brief1, "warm": s_warm,
                      "j_brief": j_brief, "j_brief1": j_brief1},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
