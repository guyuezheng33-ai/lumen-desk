# -*- coding: utf-8 -*-
"""T1「共享记忆」证据的自洽性：产物里的数必须能从账本与 runs.csv 重新算出来。

这条测试存在的理由：P11 打的是独立赛道 Best use of shared memory，
评委只会看「同一个 memory_id 是不是真被另一个 agent 身份的决策用上了」。
如果 shared_memory.md 里的数不能复算，那一页就是自述，不是证据。
"""
import csv
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "outputs")
LEDGER = os.path.join(OUT, "ledger_gate.json")
RUNS = os.path.join(OUT, "runs.csv")
SHARED = os.path.join(OUT, "shared_memory.json")
AUDIT = os.path.join(OUT, "audit_report.md")

pytestmark = pytest.mark.skipif(
    not (os.path.exists(LEDGER) and os.path.exists(RUNS)),
    reason="需要 outputs/ledger_gate.json 与 outputs/runs.csv（先跑 run_experiment.py）",
)


def _ledger():
    with open(LEDGER, encoding="utf-8") as f:
        return json.load(f)


def _runs():
    with open(RUNS, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _gate_hits():
    return [r for r in _runs() if r.get("arm") == "meko_gate" and r.get("reused_memory")]


def test_每条被复用的记忆都在账本里():
    """runs.csv 里出现过的 memory_id 必须能在账本里查到卡片，否则归因链断了。"""
    ids = {c["id"] for c in _ledger()["cards"]}
    missing = {r["reused_memory"] for r in _gate_hits()} - ids
    assert not missing, f"账本里没有这些被复用的卡：{sorted(missing)[:5]}"


def test_写入身份只有_resolver():
    """写入侧身份固定 resolver；检索侧固定 triage（见 src/pipeline.py），
    这条断言保证「跨工单 = 跨 agent」这个推论成立的前提没被改掉。"""
    agents = {c.get("agent") for c in _ledger()["cards"]}
    assert agents == {"resolver"}, agents


def test_存在跨工单复用_且每次复用都来自另一张工单():
    hits = _gate_hits()
    cards = {c["id"]: c for c in _ledger()["cards"]}
    cross = [r for r in hits if cards[r["reused_memory"]]["ticket_id"] != r["ticket_id"]]
    assert len(cross) > 0, "没有任何跨工单命中，P11 的共享记忆主张就没有证据"
    for r in cross:
        assert r["reused_memory"] in cards


def test_usage_记录与命中一致():
    """账本 usage 里每条 decision_id 都要能在 runs.csv 找到对应决策。"""
    ids = {r["decision_id"] for r in _runs()}
    for c in _ledger()["cards"]:
        for u in c.get("usage", []):
            assert u["decision_id"] in ids, f"{c['id']} 的 usage 指向不存在的决策 {u['decision_id']}"


def test_trace_里同一会话出现两个身份():
    with open(AUDIT, encoding="utf-8") as f:
        text = f.read()
    block = text.split("## trace 原始记录", 1)[-1]
    agents = set(re.findall(r"^\s*(?:conversation_create|conversation_add_message)\s+(\w+)",
                            block, flags=re.M))
    assert {"triage", "resolver"} <= agents, agents


@pytest.mark.skipif(not os.path.exists(SHARED), reason="先跑 python scripts/shared_memory.py")
def test_落盘证据与重算结果一致():
    with open(SHARED, encoding="utf-8") as f:
        api = json.load(f)
    hits = _gate_hits()
    cards = {c["id"]: c for c in _ledger()["cards"]}
    cross = [r for r in hits if cards[r["reused_memory"]]["ticket_id"] != r["ticket_id"]]
    assert api["total_reuse_hits"] == len(hits)
    assert api["cross_ticket_decision_hits"] == len(cross)
    assert api["cards_reused_across_tickets"] == len({r["reused_memory"] for r in cross})
    assert api["cards"] == len(cards)
    assert "acl_verified" not in api["caveat_scope"] or "不声称" in api["caveat_scope"]