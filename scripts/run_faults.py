# -*- coding: utf-8 -*-
"""跑六类故障注入，产出 outputs/faults.md 与 faults.json。

用法：python scripts/run_faults.py [--llm stub|dual]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src.llm import build_llm          # noqa: E402
from src import faults                 # noqa: E402


def load():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        tickets = json.load(f)["tickets"]
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        rc = json.load(f)
    kb = os.path.join(ROOT, "data", "knowledge")
    corpus = ""
    for fn in sorted(os.listdir(kb)):
        if fn.endswith(".md"):
            with open(os.path.join(kb, fn), encoding="utf-8") as f:
                corpus += f.read() + "\n"
    faults.CORPUS = corpus
    return tickets, rc, kb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", default="stub", choices=["stub", "dual"])
    args = ap.parse_args()

    tickets, rc, kb = load()
    model = build_llm(args.llm, os.path.join(ROOT, "data", "root_causes.json"))
    results = faults.run_all(tickets, rc, kb, model)

    os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
    with open(os.path.join(ROOT, "outputs", "faults.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    lines = ["# 七类记忆事故：注入、代价、修复", "",
             "每一项都是**真的制造出来**的实验，不是承诺。判定列 green 表示系统按设计挡住了。", "",
             "| 编号 | 事故 | 注入什么 | 期望 | 实测 | 判定 |",
             "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['id']} | {r['name']} | {r['injected']} | {r['expected']} | "
                     f"{r['observed']} | {'PASS' if r['passed'] else 'FAIL'} |")
    lines.append("")
    lines.append("## 逐项代价")
    lines.append("")
    for r in results:
        lines.append(f"### {r['id']} {r['name']}")
        lines.append("")
        lines.append(f"- 注入：{r['injected']}")
        lines.append(f"- 期望：{r['expected']}")
        lines.append(f"- 实测：{r['observed']}")
        for k, v in (r.get("cost") or {}).items():
            lines.append(f"- {k}：{v}")
        lines.append("")
    npass = sum(1 for r in results if r["passed"])
    lines.append(f"**通过 {npass}/{len(results)}**")
    with open(os.path.join(ROOT, "outputs", "faults.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    for r in results:
        print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} {r['name']}: {r['observed'][:80]}")
    print(f"\n{npass}/{len(results)} passed -> outputs/faults.md")


if __name__ == "__main__":
    main()