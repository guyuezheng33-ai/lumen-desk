# -*- coding: utf-8 -*-
"""跑 MemoryBench-CS：三套系统同一批工单，出排行榜 + 静态站点。

用法：python scripts/run_benchmark.py --runs 5 [--llm stub|dual]
产出：outputs/leaderboard.md、outputs/leaderboard.json、web/appendix.html
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src.llm import build_llm          # noqa: E402
from src import benchmark              # noqa: E402
from src import holdout                # noqa: E402
from src import site                   # noqa: E402


def load():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        payload = json.load(f)
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        rc = json.load(f)
    kb = os.path.join(ROOT, "data", "knowledge")
    corpus = ""
    for fn in sorted(os.listdir(kb)):
        if fn.endswith(".md"):
            with open(os.path.join(kb, fn), encoding="utf-8") as f:
                corpus += f.read() + "\n"
    return payload, rc, kb, corpus


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--llm", default="stub", choices=["stub", "dual"])
    ap.add_argument("--holdout", default="on", choices=["on", "off"],
                    help="on（默认）=排行榜在 36 张开发集上比，holdout 留给 T3；off=全 48 张")
    args = ap.parse_args()

    payload, rc, kb, corpus = load()
    tickets = payload["tickets"]
    split_note = "全 48 张（未划分）"
    if args.holdout == "on":
        tickets, _locked, m = holdout.split(tickets)
        split_note = f"开发集 {m['n_dev']} 张（holdout {m['n_holdout']} 张留给 T3，不参与）"
    model_name = "stub (deterministic, no API)"
    model = build_llm(args.llm, os.path.join(ROOT, "data", "root_causes.json"))

    systems = [
        benchmark.run_system("Full context（全量塞入）", "baseline", tickets, rc, kb, corpus,
                             args.runs, "gate", model),
        benchmark.run_system("Naive RAG（只检索文档）", "rag", tickets, rc, kb, corpus,
                             args.runs, "gate", model),
        benchmark.run_system("Raw memory（只看相似度）", "meko_raw", tickets, rc, kb, corpus,
                             args.runs, "auto", model),
        benchmark.run_system("Memory Ledger（自动批准）", "meko_auto", tickets, rc, kb, corpus,
                             args.runs, "auto", model),
        benchmark.run_system("Memory Ledger（审批闸门）", "meko_gate", tickets, rc, kb, corpus,
                             args.runs, "gate", model),
    ]
    dataset = {
            "total": len(tickets),
            "first_time": sum(1 for t in tickets if not t["is_repeat"]),
            "repeat": sum(1 for t in tickets if t["is_repeat"]),
            "traps": sum(1 for t in tickets if t["is_trap"]),
            "langs": "中英双语",
            "channels": "chat / email / phone",
            "split": split_note,
        }
    data = {
        "benchmark": "MemoryBench-CS",
        "runs": args.runs,
        "model": model_name,
        "dataset": dataset,
        "metrics": [{"key": k, "name": zh, "direction": d, "definition": desc}
                    for k, zh, d, desc in benchmark.METRICS],
        "systems": benchmark.build_leaderboard(systems),
    }
    for s in data["systems"]:
        s.pop("_rows", None)  # 逐次记录只用于算置信区间，不进 json

    os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
    with open(os.path.join(ROOT, "outputs", "leaderboard.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    with open(os.path.join(ROOT, "outputs", "leaderboard.md"), "w", encoding="utf-8") as f:
        f.write(benchmark.to_markdown(data))

    faults_path = os.path.join(ROOT, "outputs", "faults.json")
    faults_data = []
    if os.path.exists(faults_path):
        with open(faults_path, encoding="utf-8") as f:
            faults_data = json.load(f)

    page = site.render(data, faults_data)
    os.makedirs(os.path.join(ROOT, "web"), exist_ok=True)
    with open(os.path.join(ROOT, "web", "appendix.html"), "w", encoding="utf-8") as f:
        f.write(page)

    for s in data["systems"]:
        print(f"{s['system']:<26} reuse={s['reuse_hit_rate']:<6} false={s['false_reuse_rate']:<6} "
              f"radius={s['contamination_radius']:<3} debt={s['memory_debt_ratio']:<7} "
              f"cost={s['cost_ratio']}x quality={s['detail']['quality_0_2']}")
    print("\n-> outputs/leaderboard.md  outputs/leaderboard.json  web/appendix.html")


if __name__ == "__main__":
    main()