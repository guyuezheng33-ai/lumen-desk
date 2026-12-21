# -*- coding: utf-8 -*-
"""故障注入必须全部 PASS；顺带验证统计层与排行榜的数学。"""
import random

from src import faults
from src import stats
from src import benchmark


def test_all_faults_pass(data):
    out = faults.run_all(data["tickets"], data["rc"], data["kb"], data["model"])
    assert len(out) == 7
    failed = [f["id"] for f in out if not f["passed"]]
    assert not failed, f"未通过的故障注入: {failed}"


def _rows(arm, tokens):
    rnd = random.Random(1)
    rows = []
    for i in range(10):
        tid = f"TCK-{i:03d}"
        for r in range(3):
            rows.append({"arm": arm, "ticket_id": tid, "repeat_idx": r,
                         "tokens_total": max(1, int(tokens * (0.9 + rnd.random() * 0.2)))})
    return rows


def test_cluster_bootstrap_self_contains_one():
    rows = _rows("baseline", 1000)
    p, lo, hi = stats.cluster_bootstrap_ratio(rows, rows)
    assert lo <= 1.0 <= hi and p == 1.0


def test_cluster_bootstrap_detects_difference():
    a = _rows("baseline", 1000)
    b = _rows("gate", 300)
    p, lo, hi = stats.cluster_bootstrap_ratio(a, b)
    assert p > 2.5 and lo > 1.0


def test_pair_delta_sign():
    a = _rows("baseline", 1000)
    b = _rows("gate", 300)
    med, lo, hi = stats.paired_delta_ci(a, b)
    assert med > 0 and lo > 0


def test_reproducible_ci():
    a, b = _rows("baseline", 1000), _rows("gate", 300)
    assert stats.cluster_bootstrap_ratio(a, b) == stats.cluster_bootstrap_ratio(a, b)


def test_leaderboard_cost_ratio():
    systems = []
    for arm, tok in (("baseline", 1000), ("meko_gate", 250)):
        systems.append({"system": arm, "arm": arm,
                        "reuse_hit_rate": 1.0, "false_reuse_rate": 0.0,
                        "contamination_radius": 0, "memory_debt_ratio": 0.0,
                        "recovery_rate": None,
                        "detail": {"tokens_per_task": tok, "quality_0_2": 2.0, "mean_steps": 4,
                                   "runs": 30, "cost_usd": 0.1, "root_acc": 1.0},
                        "_rows": _rows(arm, tok)})
    board = benchmark.build_leaderboard(systems)
    gate = next(s for s in board if s["arm"] == "meko_gate")
    assert abs(gate["cost_ratio"] - 0.25) < 1e-6
    assert gate["cost_ci"][0] <= 0.25 <= gate["cost_ci"][1]