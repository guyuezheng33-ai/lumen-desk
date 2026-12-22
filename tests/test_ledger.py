# -*- coding: utf-8 -*-
"""账本层不变量：六字段、期限、幂等、争议、权限、冲销半径。"""
import pytest

from src.ledger import Ledger, MemoryCard


def card(**kw):
    base = dict(ticket_id="TCK-001", agent="resolver", symptom="s",
                root_cause="AUTH_TOKEN_CACHE_STALE", steps=["a"],
                evidence_conv="c1", evidence_quote="q",
                product_version="v2.3", invalid_if="x")
    base.update(kw)
    return MemoryCard(**base)


def test_missing_field_rejected():
    with pytest.raises(ValueError):
        card(invalid_if=None)


def test_version_three_state():
    """版本不是布尔：同版本 exact、同主版本 cross_minor、跨主版本 blocked。

    现实里重复工单常常跨一次小版本升级（本项目 16 组重复对里 10 组如此）。
    三态的意义：跨次版本可以复用，但必须走加严路径（pipeline 里证据 2 条 + 记一步复核）；
    跨主版本的修复不能拿来用，直接拒绝。
    """
    c = card()
    assert c.version_match("v2.3") == "blocked"   # 未批准 → 任何版本都不可用
    c.approve("human")
    assert c.version_match("v2.3") == "exact"
    assert c.version_match("v2.4") == "cross_minor"
    assert c.version_match("v1.9") == "blocked"
    assert c.usable_for("v2.3") is True
    assert c.usable_for("v2.4") is True
    assert c.usable_for("v1.9") is False


def test_disputed_is_not_usable():
    c = card()
    c.dispute(against="mem_other", reason="冲突")
    assert c.status == "disputed"
    assert c.usable_for("v2.3") is False


def test_idempotent_add():
    led = Ledger()
    a, created_a = led.add_idempotent(card())
    b, created_b = led.add_idempotent(card())
    assert created_a is True and created_b is False
    assert a.id == b.id and len(led.cards) == 1


def test_claim_conflict_marks_both():
    led = Ledger()
    ok = card()
    led.add(ok)
    led.approve(ok.id, by="human-reviewer")
    bad = led.claim_conflict(card(root_cause="SHIP_WRONG_WAREHOUSE"), against=ok)
    assert bad.status == "disputed"
    assert ok.status == "disputed"
    assert bad.disputes[0]["against"] == ok.id


def test_approval_requires_human_or_explicit_auto():
    """审批是人的动作：模型一致（dual-model）不是审批人。"""
    led = Ledger()
    c = led.add(card())
    with pytest.raises(PermissionError):
        led.approve(c.id, by="dual-model", note="两个模型说一致")
    with pytest.raises(PermissionError):
        led.approve(c.id, by="auto", note="没写 allow_auto")
    assert c.status == "proposed"

    approved = led.approve(c.id, by="human-reviewer", note="人工复核通过", simulated=True)
    assert approved.status == "approved"
    assert approved.approvals[-1]["mode"] == "human"
    assert approved.approvals[-1]["simulated"] is True
    assert led.stats()["auto_approved"] == 0


def test_auto_approval_is_flagged():
    led = Ledger()
    c = led.add(card())
    led.approve(c.id, by="auto", note="自动通道", allow_auto=True)
    assert c.status == "approved"
    assert c.approvals[-1]["mode"] == "auto"
    assert led.stats()["auto_approved"] == 1


def test_permissions():
    led = Ledger()
    with pytest.raises(PermissionError):
        led.add(card(), actor="specialist")
    c = led.add(card(), actor="resolver")
    with pytest.raises(PermissionError):
        led.revoke(c.id, actor="resolver")


def test_revoke_radius():
    led = Ledger()
    c = led.add(card())
    led.approve(c.id)
    for i in range(3):
        c.record_usage(f"dec_{i}", f"TCK-00{i + 2}")
    res = led.revoke(c.id, reason="wrong", actor="auditor")
    assert res["contamination_radius"] == 3
    assert c.status == "revoked"


def test_debt_ratio():
    led = Ledger()
    a = led.add(card())
    led.add(card(root_cause="OTHER_ROOT"))
    led.approve(a.id)
    assert led.debt_ratio() == 0.5