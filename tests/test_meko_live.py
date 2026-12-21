# -*- coding: utf-8 -*-
"""LiveMeko 离线单测：注入假 transport，不联网、不需要 API key。

覆盖：
- 请求头 / 请求体（Authorization、User-Agent、datapack_id、tools/call）
- 200 + application/json 正常返回
- 200 + text/event-stream（多行 data:，取最后一条完整 JSON）
- 错误分支：401 → MekoAuthError；429 / body free_tier / isError free_tier
  → MekoFreeTierLimit；400 → MekoClientError；500 → MekoServerError
- 构造校验：缺 api_key / datapack_id → ValueError
"""
import json

import pytest

from src.meko import (
    LiveMeko,
    MekoAuthError,
    MekoClientError,
    MekoFreeTierLimit,
    MekoServerError,
)


def make_transport(status, content_type, body, captured=None):
    """构造假 transport，可顺带捕获收到的 url / headers / payload。"""
    def transport(url, headers, payload):
        if captured is not None:
            captured.append({"url": url, "headers": dict(headers), "payload": payload})
        return status, content_type, body
    return transport


def jsonrpc_result(payload_obj):
    """把工具结果对象包成 JSON-RPC result.content[0].text 的 JSON 字符串。"""
    return json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [{"type": "text", "text": json.dumps(payload_obj, ensure_ascii=False)}]
        },
    }, ensure_ascii=False)


def test_request_headers_and_datapack():
    captured = []
    meko = LiveMeko(
        "test-key", "dp_test",
        transport=make_transport(200, "application/json",
                                 jsonrpc_result({"memory": [], "knowledge": [],
                                                 "conversations": [], "match_quality": "Low"}),
                                 captured),
    )
    meko.context_search("refund double charge")

    assert len(captured) == 1
    req = captured[0]
    headers = req["headers"]
    assert headers["Authorization"] == "Bearer test-key"
    assert "User-Agent" in headers and headers["User-Agent"]
    assert headers["Content-Type"] == "application/json"
    assert headers["Accept"] == "application/json, text/event-stream"

    payload = req["payload"]
    assert payload["jsonrpc"] == "2.0"
    assert payload["method"] == "tools/call"
    assert payload["params"]["name"] == "context_search"
    assert payload["params"]["arguments"]["datapack_id"] == "dp_test"
    assert payload["params"]["arguments"]["query"] == "refund double charge"


def test_context_search_json_response():
    body = jsonrpc_result({
        "memory": [{"score": 0.9, "card": {"id": "m1", "symptom": "order charged twice"}}],
        "knowledge": [],
        "conversations": [],
        "match_quality": "High",
    })
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(200, "application/json", body))
    out = meko.context_search("double charge")

    assert meko.usage["context_searches"] == 1
    assert len(out["memory"]) == 1
    score, mem = out["memory"][0]
    assert score == 0.9
    assert mem["id"] == "m1"
    assert out["knowledge"] == []
    assert out["conversations"] == []
    assert out["match_quality"] == "High"
    assert out["agent_hint"] == "reuse"


def test_context_search_sse():
    # 多行 data:，取最后一条完整 JSON；第一条应被丢弃。
    first = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": json.dumps({
            "memory": [{"score": 0.1, "card": {"id": "stale"}}],
            "knowledge": [], "conversations": [], "match_quality": "Low",
        })}]},
    }, ensure_ascii=False)
    last = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": json.dumps({
            "memory": [{"score": 0.8, "card": {"id": "m2"}}],
            "knowledge": [], "conversations": [], "match_quality": "Mid",
        })}]},
    }, ensure_ascii=False)
    body = f"event: message\ndata: {first}\n\ndata: {last}\n"

    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(200, "text/event-stream", body))
    out = meko.context_search("refund")

    assert meko.usage["context_searches"] == 1
    assert out["memory"][0][0] == 0.8
    assert out["memory"][0][1]["id"] == "m2"
    assert out["match_quality"] == "Mid"


def test_auth_error_on_401():
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(401, "application/json",
                                             json.dumps({"error": "unauthorized"})))
    with pytest.raises(MekoAuthError):
        meko.context_search("x")


def test_free_tier_limit_on_429():
    body = json.dumps({"error": {"code": "free_tier_limit_reached", "retry_after": 30}})
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(429, "application/json", body))
    with pytest.raises(MekoFreeTierLimit) as exc_info:
        meko.context_search("x")
    assert exc_info.value.retry_after == 30


def test_free_tier_limit_from_body_code():
    # 非 429，但响应体 error.code 含 free_tier_limit_reached。
    body = json.dumps({"error": {"code": "free_tier_limit_reached"}})
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(400, "application/json", body))
    with pytest.raises(MekoFreeTierLimit):
        meko.context_search("x")


def test_client_error_on_400():
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(400, "application/json",
                                             json.dumps({"error": "bad request"})))
    with pytest.raises(MekoClientError) as exc_info:
        meko.context_search("x")
    assert exc_info.value.status == 400


def test_server_error_on_500():
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(500, "application/json", "internal error"))
    with pytest.raises(MekoServerError):
        meko.context_search("x")


def test_free_tier_limit_from_is_error():
    body = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"isError": True,
                   "content": [{"type": "text", "text": "free_tier_limit_reached"}]},
    })
    meko = LiveMeko("test-key", "dp_test",
                    transport=make_transport(200, "application/json", body))
    with pytest.raises(MekoFreeTierLimit):
        meko.context_search("x")


def test_constructor_validation():
    with pytest.raises(ValueError):
        LiveMeko("", "dp_test")
    with pytest.raises(ValueError):
        LiveMeko("test-key", "")
