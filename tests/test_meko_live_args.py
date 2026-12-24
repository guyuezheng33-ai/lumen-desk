# -*- coding: utf-8 -*-
"""LiveMeko 发给官方 MCP 的参数名必须逐字等于官方 schema。

为什么这条值得单测：mock 只认自家参数名，写错了本地 80 个测试全绿，
一旦换上真 key，每次工具调用都会被官方按"缺必填字段"拒掉——整条链路根本跑不起来。
所以这里用假 transport 截获 payload，逐个断言键名，且断言旧的自定义键不许出现。
官方 schema 依据：docs.mekodata.ai/reference/mcp-server（2026-12 核对）。
"""
from __future__ import annotations

import base64
import json

import pytest

from src.meko import LiveMeko, card_text


class Recorder:
    """假 transport：记下 (工具名, 参数)，返回最小合法响应。"""

    def __init__(self, replies=None):
        self.calls = []
        self.replies = replies or {}

    def __call__(self, url, headers, payload):
        name = payload["params"]["name"]
        args = payload["params"]["arguments"]
        self.calls.append((name, args))
        body = self.replies.get(name, {"ok": True})
        return 200, "application/json", json.dumps(
            {"jsonrpc": "2.0", "id": payload.get("id"), "result": {"content": [
                {"type": "text", "text": json.dumps(body)}]}})

    def last(self, name=None):
        for n, a in reversed(self.calls):
            if name is None or n == name:
                return n, a
        raise AssertionError(f"没有调用过 {name}")


CARD = {    "id": "mem_test_1",
    "root_cause": "PAY_CURRENCY_MISMATCH",
    "symptom": "升级后账单币种错乱",
    "product_version": "4.2.1",
    "invalid_if": "版本 >= 4.4 已由配置中心兜底",
    "evidence": {"quote": "billing currency showed USD instead of SGD"},
    "steps": ["确认账户币种", "重放结算任务"],
}


@pytest.fixture
def live():
    rec = Recorder({"conversation_create": {"conversation_id": "conv_1"},
                    "memory_add": {"memory_id": "m_1"},
                    "memory_search": {"results": []},
                    "context_search": {"memory": [], "knowledge_base": [], "conversation": []},
                    "artifact_put": {"content_hash": "sha_1"}})
    m = LiveMeko(api_key="mko_tkn_test", datapack_id="dp_test", transport=rec)
    m.recorder = rec
    return m


def keys(args):
    """去掉每次调用都自动带的 datapack_id，只留业务参数名。"""
    return set(args) - {"datapack_id"}


def test_conversation_create_uses_session_id(live):
    live.conversation_create("resolver", "TCK-001", title="t")
    _, args = live.recorder.last("conversation_create")
    assert args["agent_id"] == "resolver"
    assert args["session_id"] == "TCK-001"       # 官方去重键
    assert args["title"] == "t"
    assert "agent" not in args and "ticket_id" not in args


def test_add_message_splits_input_output(live):
    live.conversation_add_message("conv_1", "user", "我升级后账单币种不对")
    _, a1 = live.recorder.last("conversation_add_message")
    assert a1["conversation_id"] == "conv_1"
    assert a1["input"].startswith("我升级后") and "output" not in a1
    live.conversation_add_message("conv_1", "assistant", "先确认账户币种")
    _, a2 = live.recorder.last("conversation_add_message")
    assert a2["output"].startswith("先确认") and "input" not in a2
    assert "conv_id" not in a2 and "role" not in a2


def test_memory_add_sends_text_only(live):
    mid = live.memory_add(CARD, agent="resolver")
    _, args = live.recorder.last("memory_add")
    assert keys(args) <= {"text", "conversation_id", "agent_id", "run_id", "metadata"}
    assert "card" not in args
    assert "PAY_CURRENCY_MISMATCH" in args["text"]
    assert mid == "m_1"


def test_memory_update_and_promote_keys(live):
    live.memory_update("m_1", CARD)
    _, u = live.recorder.last("memory_update")
    assert keys(u) <= {"memory_id", "text", "conversation_id", "agent_id"}
    assert u["memory_id"] == "m_1" and "根因" in u["text"]

    live.memory_promote(["m_1", "m_2"])
    _, p = live.recorder.last("memory_promote")
    assert p["memory_ids"] == ["m_1", "m_2"] and "agent_id" in p


def test_searches_use_limit_not_k(live):
    live.memory_search("币种错乱", k=7, agent="resolver")
    _, m = live.recorder.last("memory_search")
    assert m["limit"] == 7 and "k" not in m and m["agent_id"] == "resolver"

    live.knowledgebase_search("结算", k=4)
    _, kb = live.recorder.last("knowledgebase_search")
    assert kb["limit"] == 4 and "k" not in kb

    live.context_search("结算", k=5, force_source="memory")
    _, cs = live.recorder.last("context_search")
    assert cs["force_source"] == "memory" and cs["limit"] == 5 and "k" not in cs


def test_artifact_put_is_content_addressed(live):
    live.artifact_put("dossier_TCK-001.md", "# 卷宗\n正文")
    _, a = live.recorder.last("artifact_put")
    assert keys(a) <= {"filename", "content_base64", "content_type",
                       "conversation_id", "agent_id"}
    assert base64.b64decode(a["content_base64"]).decode("utf-8") == "# 卷宗\n正文"
    assert "name" not in a and "content" not in a
    assert live._last_artifact_hash == "sha_1"

    live.artifact_get("sha_1")
    _, g = live.recorder.last("artifact_get")
    assert g["content_hash"] == "sha_1"


def test_card_text_is_stable_and_bounded():
    a, b = card_text(CARD), card_text(dict(CARD))
    assert a == b
    for key in ("根因", "症状", "适用版本", "失效条件", "证据", "修复步骤"):
        assert key in a
    assert card_text("已经是文本") == "已经是文本"
