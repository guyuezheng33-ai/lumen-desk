# -*- coding: utf-8 -*-
"""从 runs.csv 复算步骤覆盖率，核对与跑批时记录的值是否一致。

用法：
    python scripts/rescore_coverage.py                # 用默认 outputs/runs.csv
    python scripts/rescore_coverage.py --rows outputs/runs.csv

为什么需要它：覆盖率是质量分的一半权重，如果它只能由跑批脚本产生，
评委就无法独立复核。词表（data/action_vocab.json）随数据交付、规则写在
`--rules` 里，本脚本用同一份词表把每个决策重算一遍，逐条比对。
"""
import argparse
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src import coverage  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", default=os.path.join(ROOT, "outputs", "runs.csv"))
    ap.add_argument("--limit", type=int, default=10, help="最多打印几条不一致")
    args = ap.parse_args()

    if not os.path.exists(args.rows):
        print(f"找不到 {args.rows}，先跑 python scripts/run_experiment.py", file=sys.stderr)
        return 2

    vocab = coverage.load_vocab()
    with open(args.rows, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    bad, checked, missing_steps = [], 0, 0
    for r in rows:
        if "pred_steps" not in r:
            missing_steps += 1
            continue
        steps = [s for s in (r["pred_steps"] or "").split(" | ") if s.strip()]
        rec = coverage.score_steps(steps, r["truth_root"], vocab)
        checked += 1
        if abs(rec["coverage"] - float(r["step_coverage"] or 0)) > 1e-6:
            bad.append((r["decision_id"], r["truth_root"], r["step_coverage"], rec["coverage"]))

    print(f"词表版本 {vocab.get('version')}；规则见 {os.path.join(ROOT, 'data', 'action_vocab.json')} 的 rules 字段")
    print(f"复核决策数 {checked}，不一致 {len(bad)}，缺少 pred_steps 的行 {missing_steps}")
    for d in bad[:args.limit]:
        print(f"  {d[0]:<22} truth={d[1]:<28} 记录={d[2]} 复算={d[3]}")
    if bad:
        print("存在不一致：runs.csv 与词表版本不匹配，或评分口径被改过。")
        return 1
    print("全部一致：runs.csv 的 step_coverage 可用 data/action_vocab.json 逐条复算。")
    return 0


if __name__ == "__main__":
    sys.exit(main())