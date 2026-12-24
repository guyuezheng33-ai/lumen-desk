# -*- coding: utf-8 -*-
"""治理动作接进业务路径：批准后 promote 进共享层、未批准时改而不追加。

为什么值得单测：官方 34 个工具里 memory_update / memory_promote 是"记忆会演进"
的关键两件，但"代码里能调"与"业务路径真的调了"是两回事。这里盯后者，
并顺带钉住一条治理边界：已批准的卡不许被 update 悄悄改掉。
"""
from __future__ import annotations

from src.ledger import Ledger
from src.meko import build_client
from src.pipeline import Pipeline


def _plain(data):
    for t in data["tickets"]:
        if not t["is_trap"] and not t["is_repeat"]:
            return t
    raise AssertionError("没有普通工单")


def _pipe(data, ledger, reviewer=None):
    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    for c in ledger.cards.values():
        meko.memory_add(c.to_dict(), c.agent)
    p = Pipeline(meko, ledger, data["model"], data["rc"],
                 all_knowledge_text=data["corpus"], approval="gate", reviewer=reviewer)
    return p, meko


def test_promote_only_after_human_approval(data):
    t = _plain(data)
    led = Ledger()
    approve = lambda card, ticket, agree, second: (True, "看起来对")   # noqa: E731
    pipe, meko = _pipe(data, led, reviewer=approve)
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)

    if row["memory_written"] is None:
        assert meko.usage["memory_promotions"] == 0
        return
    assert meko.usage["memory_promotions"] == 1
    assert any(m.get("promoted") for m in meko.memories)
    assert not pipe.notes, pipe.notes


def test_no_promote_when_rejected(data):
    t = _plain(data)
    led = Ledger()
    reject = lambda card, ticket, agree, second: (False, "证据不足")     # noqa: E731
    pipe, meko = _pipe(data, led, reviewer=reject)
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)
    assert row["memory_written"] is not None
    assert meko.usage["memory_promotions"] == 0
    assert not any(m.get("promoted") for m in meko.memories)


def test_refresh_updates_instead_of_appending(data):
    """同一张单再解一次：未批准的卡被改写，记忆条数不增加。"""
    t = _plain(data)
    led = Ledger()
    reject = lambda card, ticket, agree, second: (False, "证据不足")     # noqa: E731
    pipe, meko = _pipe(data, led, reviewer=reject)

    pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)
    n_before = len(meko.memories)
    pipe.run_ticket(t, arm="meko_gate", repeat_idx=1)

    assert len(meko.memories) == n_before          # 没有堆出第二条几乎一样的记忆
    assert meko.usage["memory_updates"] == 1
    assert meko.usage["memory_adds"] == n_before


def test_approved_card_is_not_silently_rewritten(data):
    t = _plain(data)
    led = Ledger()
    approve = lambda card, ticket, agree, second: (True, "通过")        # noqa: E731
    pipe, meko = _pipe(data, led, reviewer=approve)
    pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)
    pipe.run_ticket(t, arm="meko_gate", repeat_idx=1)
    assert meko.usage["memory_updates"] == 0       # 已生效的记忆要改必须重走审批


def test_reuse_pulls_dossier_back_from_shared_context(data):
    """复用一张卡时，要把它的卷宗从共享上下文取回来——artifacts 不能只写不读。"""
    from src.ledger import MemoryCard

    rep = next(t for t in data["tickets"] if t["is_repeat"])
    led = Ledger()
    card = MemoryCard(
        ticket_id=rep["id"], agent="resolver",
        symptom=rep["subject"] + " / " + rep["body"][:80],
        root_cause=rep["ground_truth_root_cause"],
        steps=["核对账户币种", "重放结算任务"],
        evidence_conv="conv_seed", evidence_quote=rep["body"][:90],
        product_version=rep["product_version"],
        invalid_if="版本 >= 4.4 已由配置中心兜底",
    )
    led.add(card)
    led.approve(card.id, by="human-reviewer", note="seed", simulated=True)

    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    meko.memory_add(card.to_dict(), "resolver")
    meko.artifacts["sha_demo"] = f"# 审批卷宗 {card.id}\n- 客户原话：…"
    pipe = Pipeline(meko, led, data["model"], data["rc"],
                    all_knowledge_text=data["corpus"], approval="gate")
    pipe._artifact_hash[card.id] = "sha_demo"

    row = pipe.run_ticket(rep, arm="meko_gate", repeat_idx=0)
    assert row["reused_memory"] == card.id
    assert meko.usage["artifact_gets"] == 1
    assert card.id in (pipe._dossier_seen or "")
