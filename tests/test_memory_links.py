# -*- coding: utf-8 -*-
"""链接式记忆：同根因的卡互链，检索时一跳扩散。

为什么要这条：单卡只能回答"这单见过没有"，链接才能回答"这单在别的版本/别的语言里
出现过吗、上次的做法还成立吗"。但扩散必须仍然受 G1 证据闸门与版本三态约束，
否则"多一条链接"就成了绕过治理的后门——这个测试把两件事一起钉住。
"""
from __future__ import annotations

import pytest

from src.ledger import Ledger, MemoryCard
from src.meko import build_client
from src.pipeline import Pipeline


def _card(ticket_id, rc, version, symptom, steps=("核对账户币种", "重放结算任务")):
    return MemoryCard(ticket_id=ticket_id, agent="resolver", symptom=symptom,
                      root_cause=rc, steps=list(steps), evidence_conv="conv_x",
                      evidence_quote="billing currency showed USD instead of SGD",
                      product_version=version,
                      invalid_if="版本 >= 4.4 已由配置中心兜底")


def test_links_are_built_both_ways_across_versions():
    led = Ledger()
    a = led.add(_card("T1", "PAY_CURRENCY_MISMATCH", "2.3", "billing currency wrong after upgrade"))
    b = led.add(_card("T2", "PAY_CURRENCY_MISMATCH", "2.4", "账单币种错乱"))
    assert a.id in b.links and b.id in a.links


def test_no_link_for_same_version_and_same_wording():
    led = Ledger()
    a = led.add(_card("T1", "PAY_CURRENCY_MISMATCH", "2.4", "账单币种错乱"))
    b = led.add(_card("T2", "PAY_CURRENCY_MISMATCH", "2.4", "账单币种错乱"))
    assert b.id not in a.links


def test_no_link_across_different_root_causes():
    led = Ledger()
    a = led.add(_card("T1", "PAY_CURRENCY_MISMATCH", "2.3", "billing currency wrong"))
    b = led.add(_card("T2", "SUB_RENEWAL_GRACE", "2.4", "续费宽限期失效"))
    assert b.id not in a.links


def test_links_survive_save_and_load(tmp_path):
    led = Ledger()
    a = led.add(_card("T1", "PAY_CURRENCY_MISMATCH", "2.3", "billing currency wrong"))
    b = led.add(_card("T2", "PAY_CURRENCY_MISMATCH", "2.4", "账单币种错乱"))
    p = str(tmp_path / "led.json")
    led.save(p)
    again = Ledger().load(p)
    assert b.id in again.get(a.id).links and a.id in again.get(b.id).links


def test_link_expansion_reaches_sibling_and_respects_version(data):
    """一跳扩散能选中兄弟卡；但跨主版本的兄弟卡一律不选。"""
    rep = next(t for t in data["tickets"] if t["is_repeat"])
    rc = rep["ground_truth_root_cause"]
    led = Ledger()
    bridge = led.add(_card("TCK-999", rc, "2.3", "看起来完全无关的一句症状描述"))
    good = led.add(_card(rep["id"], rc, rep["product_version"], "另一个说法"))
    bad = led.add(_card("TCK-997", rc, "1.0", "跨主版本的老卡"))
    for c in (bridge, good, bad):
        led.approve(c.id, by="human-reviewer", note="seed", simulated=True)
    assert good.id in bridge.links and bad.id in bridge.links

    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    pipe = Pipeline(meko, led, data["model"], data["rc"],
                    all_knowledge_text=data["corpus"], approval="gate")

    hit = pipe._expand_by_links(rep, [bridge], rc)
    assert hit is not None
    card, vm = hit
    assert card.id in (good.id, bad.id)
    if card.id == bad.id:                     # 若选中老卡，说明没有卡住跨主版本
        raise AssertionError("跨主版本的老卡不该被链接扩散选中")
    assert vm in ("exact", "cross_minor")
    assert pipe.link_reuse == 1


def test_blocked_sibling_only_yields_none(data):
    rep = next(t for t in data["tickets"] if t["is_repeat"])
    rc = rep["ground_truth_root_cause"]
    led = Ledger()
    bridge = led.add(_card("TCK-996", rc, "2.3", "无关症状"))
    old = led.add(_card("TCK-995", rc, "1.0", "跨主版本"))
    led.approve(bridge.id, by="human-reviewer", note="seed", simulated=True)
    led.approve(old.id, by="human-reviewer", note="seed", simulated=True)
    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    pipe = Pipeline(meko, led, data["model"], data["rc"],
                    all_knowledge_text=data["corpus"], approval="gate")
    assert pipe._expand_by_links(rep, [bridge], rc) is None



def test_trap_is_not_rescued_by_links(data):
    """陷阱单：就算账本里有链接指过去，证据闸门照样拒。"""
    trap = next(t for t in data["tickets"] if t["is_trap"])
    led = Ledger()
    look = led.add(_card("TCK-888", trap["ground_truth_root_cause"], trap["product_version"],
                         "看起来一样的症状"))
    other = led.add(_card("TCK-887", trap["ground_truth_root_cause"], "2.3", "另一种说法"))
    led.approve(look.id, by="human-reviewer", note="seed", simulated=True)
    led.approve(other.id, by="human-reviewer", note="seed", simulated=True)

    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    meko.memory_add(look.to_dict(), "resolver")
    pipe = Pipeline(meko, led, data["model"], data["rc"],
                    all_knowledge_text=data["corpus"], approval="gate")
    row = pipe.run_ticket(trap, arm="meko_gate", repeat_idx=0)
    assert row["reused_memory"] is None
