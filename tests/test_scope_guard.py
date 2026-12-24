# -*- coding: utf-8 -*-
"""INV-SCOPE：读作用域必须同时管住检索路径与按 id 直取路径。

文献里被利用得最多的写法是“检索做了过滤、按 id 取的那条路没做”。
这个文件把两条路各钉一遍，另外钉住“作用域落盘后仍然生效”。
"""
from __future__ import annotations

import pytest

from src.ledger import Ledger, MemoryCard
from src.meko import build_client
from src.pipeline import Pipeline


def C(tid, rc, scope="fleet", owner="resolver", version="2.4"):
    c = MemoryCard(ticket_id=tid, agent=owner, symptom="症状" + tid, root_cause=rc,
                   steps=["a", "b"], evidence_conv="c", evidence_quote="q",
                   product_version=version, invalid_if="x", scope=scope, owner=owner)
    return c


def test_fleet_is_visible_to_everyone():
    led = Ledger()
    card = led.add(C("T1", "PAY_DUPLICATE_CHARGE"))
    for role in ("triage", "resolver", "specialist", "auditor"):
        assert led.can_read(card, role)


def test_agent_scope_is_owner_only():
    led = Ledger()
    card = led.add(C("T2", "AUTH_TOKEN_CACHE_STALE", scope="agent", owner="specialist"))
    assert led.can_read(card, "specialist")
    assert not led.can_read(card, "resolver")
    assert led.can_read(card, "auditor")      # 租户级身份可读，便于审计


def test_tenant_scope_is_tenant_roles_only():
    led = Ledger()
    card = led.add(C("T3", "INV_TAX_ID_MISSING", scope="tenant"))
    assert not led.can_read(card, "resolver")
    assert not led.can_read(card, "specialist")
    assert led.can_read(card, "auditor")
    assert led.can_read(card, "human-reviewer")


def test_get_by_id_enforces_scope_too():
    led = Ledger()
    card = led.add(C("T4", "INV_TAX_ID_MISSING", scope="tenant"))
    with pytest.raises(PermissionError):
        led.get_as(card.id, "resolver")
    assert led.get_as(card.id, "auditor").id == card.id


def test_scope_survives_save_and_load(tmp_path):
    led = Ledger()
    card = led.add(C("T5", "INV_TAX_ID_MISSING", scope="tenant"))
    p = str(tmp_path / "led.json")
    led.save(p)
    again = Ledger().load(p)
    assert again.get(card.id).scope == "tenant"
    with pytest.raises(PermissionError):
        again.get_as(card.id, "resolver")


def test_tenant_card_is_not_even_a_candidate(data):
    """越权的卡连候选池都不该进——否则"没复用"只是运气，不是治理。"""
    rep = next(t for t in data["tickets"] if t["is_repeat"])
    led = Ledger()
    card = led.add(C(rep["id"], rep["ground_truth_root_cause"], scope="tenant"))
    led.approve(card.id, by="human-reviewer", note="seed", simulated=True)

    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    meko.memory_add(card.to_dict(), "resolver")
    pipe = Pipeline(meko, led, data["model"], data["rc"],
                    all_knowledge_text=data["corpus"], approval="gate")
    row = pipe.run_ticket(rep, arm="meko_gate", repeat_idx=0)
    assert row["reused_memory"] is None
