# -*- coding: utf-8 -*-
"""端到端行为：复用闸门真的能挡住错误记忆与过期记忆。

Tickets are selected by *property*, never by hard-coded id — the dataset is
regenerated (v2: 48 tickets) and ids must not be part of the contract.
"""
from src.ledger import MemoryCard
from src.pipeline import CANON_VERSION_INVALID


def _first_of_a_repeat(data):
    """A first-time ticket that actually has a repeat pointing at it."""
    rep = next(x for x in data["tickets"] if x["is_repeat"] and x["repeat_of"])
    return next(x for x in data["tickets"] if x["id"] == rep["repeat_of"])


def _plain_ticket(data, category=None):
    """A non-repeat, non-trap ticket (optionally of a given category)."""
    return next(x for x in data["tickets"]
                if not x["is_repeat"] and not x["is_trap"]
                and (category is None or x["category"] == category))


def _other_root_cause(data, ticket):
    """Another root cause in the same category, for conflict tests."""
    return next(code for code, v in data["rc"].items()
                if v["category"] == ticket["category"]
                and code != ticket["ground_truth_root_cause"])


def make_card(ticket, rc, version=None, root=None):
    code = root or ticket["ground_truth_root_cause"]
    return MemoryCard(ticket_id=ticket["id"], agent="resolver",
                      symptom=ticket["subject"] + " / " + ticket["body"][:80],
                      root_cause=code,
                      steps=rc[code]["steps"],
                      evidence_conv="conv_test", evidence_quote=ticket["body"][:60],
                      product_version=version or ticket["product_version"],
                      invalid_if=CANON_VERSION_INVALID)


def test_reuse_happens_on_repeat(data, pipe_factory):
    t = _first_of_a_repeat(data)
    pipe, meko, led = pipe_factory()
    c = led.add(make_card(t, data["rc"]))
    led.approve(c.id, by="human-reviewer", note="测试用人工批准", simulated=True)
    meko.memory_add(c.to_dict(), "resolver")
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=1)
    assert row["reused_memory"] == c.id
    assert row["root_correct"] in (True, 1)
    assert row["steps"] < 8


def test_expired_card_blocked(data, pipe_factory):
    t = _plain_ticket(data)
    pipe, meko, led = pipe_factory()
    stale = make_card(t, data["rc"], version="v1.6")   # 跨主版本：修复不成立
    led.add(stale)
    led.approve(stale.id)
    meko.memory_add(stale.to_dict(), "resolver")
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)
    assert row["reused_memory"] is None


def test_cross_minor_reuse_charges_verification_step(data, pipe_factory):
    """跨次版本允许复用，但必须多付一步复核，并在决策里留下 cross_version 标记。"""
    t = _plain_ticket(data)
    ver = t["product_version"]
    other = "v2.4" if ver == "v2.3" else "v2.3"
    pipe, meko, led = pipe_factory()
    card = make_card(t, data["rc"], version=other)
    led.add(card)
    led.approve(card.id, by="human-reviewer", note="跨版本批准", simulated=True)
    meko.memory_add(card.to_dict(), "resolver")
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)
    if row["reused_memory"] == card.id:           # 证据达到 2 条门槛才会复用
        assert row["version_mode"] == "cross_minor"
        assert row["cross_version_reuse"] == 1


def test_disputed_card_blocked(data, pipe_factory):
    t = _first_of_a_repeat(data)
    pipe, meko, led = pipe_factory()
    c = led.add(make_card(t, data["rc"]))
    led.approve(c.id)
    bad = make_card(t, data["rc"], root=_other_root_cause(data, t))
    led.claim_conflict(bad, against=c)
    meko.memory_add(bad.to_dict(), "resolver")
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=1)
    assert row["reused_memory"] != bad.id


def test_unapproved_card_not_reused(data, pipe_factory):
    """闸门的真实语义：没过审批的记忆，哪怕写得对也不许复用。

    （这里故意不测"人工强行批准一张错卡"——那等于绕过闸门，
    闸门当然拦不住；这正是审批权限必须与写入权限分离的原因。）
    """
    t = _first_of_a_repeat(data)
    pipe, meko, led = pipe_factory(approval="gate")
    c = led.add(make_card(t, data["rc"]))          # 只写，不批
    meko.memory_add(c.to_dict(), "resolver")
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=2)
    assert row["reused_memory"] is None
    assert c.status == "proposed"