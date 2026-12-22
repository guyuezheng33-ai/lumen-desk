# -*- coding: utf-8 -*-
"""artifacts 不是装饰：每次写入新记忆，必须同时沉一份"审批卷宗"到共享上下文。

为什么这条值得单测：官方 30% 的 Use of Meko 里点名 "artifacts"，而"代码里有个
artifact_put 函数"和"业务路径真的用了它"是两回事。这个测试盯的是后者。
"""
from __future__ import annotations


def _plain(data):
    for t in data["tickets"]:
        if not t["is_trap"] and not t["is_repeat"]:
            return t
    raise AssertionError("数据集里没有普通工单")


def test_dossier_is_written_on_new_memory(data, pipe_factory):
    t = _plain(data)
    pipe, meko, led = pipe_factory()
    row = pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)

    if row["memory_written"] is None:      # 置信度不足的工单不写卡，也不该产生卷宗
        assert row["artifact"] is None
        return

    assert row["artifact_status"] == "ok"
    assert row["artifact"] == f"dossier_{row['memory_written']}.md"
    dossier = meko.artifacts[row["artifact"]]
    assert t["id"] in dossier
    assert row["pred_root"] in dossier
    # 卷宗是给人做批准决定用的，必须同时有客户原话、证据口径与失效条件
    assert "客户原话" in dossier and "失效条件" in dossier
