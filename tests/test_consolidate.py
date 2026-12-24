# -*- coding: utf-8 -*-
"""值班简令：压缩口径与"按单取条"必须有边界，否则它会悄悄变成一条绕过审批的捷径。"""
from __future__ import annotations

from src.consolidate import build_playbook, select_entry
from src.ledger import Ledger, MemoryCard


def C(tid, rc, steps, symptom="症状"):
    return MemoryCard(ticket_id=tid, agent="resolver", symptom=symptom, root_cause=rc,
                      steps=steps, evidence_conv="c1", evidence_quote="q",
                      product_version="2.4", invalid_if="版本变了")


def _ledger():
    led = Ledger()
    a = led.add(C("T1", "PAY_DUPLICATE_CHARGE", ["查重", "退款", "回复"]))
    led.approve(a.id, by="human-reviewer", note="seed", simulated=True)
    b = led.add(C("T2", "AUTH_TOKEN_CACHE_STALE", ["清缓存", "重登"]))
    led.approve(b.id, by="human-reviewer", note="seed", simulated=True)
    led.add(C("T3", "INV_TAX_ID_MISSING", ["补税号", "重开票"]))   # 未批准：不该进简令
    return led


def test_only_approved_cards_enter_the_brief():
    book = build_playbook(_ledger())
    rcs = {e["root_cause"] for e in book["entries"]}
    assert rcs == {"PAY_DUPLICATE_CHARGE", "AUTH_TOKEN_CACHE_STALE"}
    assert book["cards_used"] == 2
    assert "INV_TAX_ID_MISSING" not in book["text"]


def test_brief_respects_budget_and_is_deterministic():
    led = _ledger()
    small = build_playbook(led, budget=60)
    assert small["tokens"] <= 60
    again = build_playbook(led, budget=60)
    assert again["text"] == small["text"]


def test_canonical_entry_is_the_shortest_procedure():
    led = Ledger()
    long_one = led.add(C("T4", "INV_TAX_ID_MISSING", ["a", "b", "c", "d"]))
    short_one = led.add(C("T5", "INV_TAX_ID_MISSING", ["补税号", "重开票"]))
    for c in (long_one, short_one):
        led.approve(c.id, by="human-reviewer", note="seed", simulated=True)
    book = build_playbook(led)
    assert book["entries"][0]["canonical_card"] == short_one.id
    assert book["entries"][0]["cards"] == 2


def test_select_entry_prefers_lexical_overlap_and_abstains():
    book = build_playbook(_ledger())
    hit = select_entry(book, {"subject": "重复扣款", "body": "客户被扣了两次 查重 退款"})
    assert "PAY_DUPLICATE_CHARGE" in hit
    miss = select_entry(book, {"subject": "zzz", "body": "qqq"})
    assert miss == ""


def test_injected_context_is_prefixed_and_counted():
    from src.pipeline import Pipeline
    p = Pipeline.__new__(Pipeline)          # 只测这一步拼接，不起整条流水线
    p.injected_picks = 0
    p.injected_context = "整页简令"
    assert p._ctx("证据", {"id": "T1"}) == "【值班简令】\n整页简令\n证据"
    p.injected_context = lambda t: ""
    assert p._ctx("证据", {"id": "T1"}) == "证据"      # 没取到条目就不加块、不计数
    assert p.injected_picks == 0
    p.injected_context = lambda t: "一条"
    assert p._ctx("证据", {"id": "T1"}).endswith("一条\n证据")
    assert p.injected_picks == 1
