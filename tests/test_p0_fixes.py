# -*- coding: utf-8 -*-
"""P0 修复的回归测试：每一条都对应一次"看起来能跑、其实是空的"事故。

1. 基线把整条 ticket 塞进 prompt，ground_truth_* 跟着进去了（答案泄漏）
2. Full / RAG 的上下文只累加 est_tokens，没有真的进模型（空对照）
3. 缓存命中记 latency=0，延迟分布被系统性拉低
4. 缺 key 静默退回 stub，报告分不清"真模型"和"桩模型"
5. 步骤覆盖率用"标准答案前 6 字子串"，位置依赖、可被模板复读骗过
6. stats.self_test 把同一组键传两臂，恒为 1，任何 bug 都能通过
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import coverage, stats                       # noqa: E402
from src.ledger import Ledger                          # noqa: E402
from src.llm import ChatLLM, StubLLM, build_llm        # noqa: E402
from src.meko import build_client                      # noqa: E402
from src.pipeline import Pipeline, visible_ticket      # noqa: E402


# ---------------------------------------------------------------- 1. 去泄漏
def test_visible_ticket_has_no_ground_truth(data):
    t = data["tickets"][0]
    v = visible_ticket(t)
    assert not [k for k in v if k.startswith("ground_truth")]
    for k in ("is_repeat", "is_trap", "repeat_of", "trap_note"):
        assert k not in v
    assert {"subject", "body", "lang", "channel", "category", "product_version"} <= set(v)


def test_baseline_context_contains_no_ground_truth(data):
    """基线臂真塞进模型的上下文里，不能出现任何 ground_truth 值。"""
    captured = {}

    class Spy(StubLLM):
        def solve(self, ticket, family="a", memory_hit=None, context=None):
            captured["context"] = context or ""
            return super().solve(ticket, family=family, memory_hit=memory_hit, context=context)

    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    pipe = Pipeline(meko, Ledger(), Spy(os.path.join(ROOT, "data", "root_causes.json")),
                    data["rc"], all_knowledge_text=data["corpus"], approval="gate")
    t = data["tickets"][0]
    pipe.run_ticket(t, arm="baseline", repeat_idx=0)
    ctx = captured["context"]
    assert t["body"] in ctx                       # 工单可见字段在
    assert t["ground_truth_root_cause"] not in ctx
    truth_steps = data["rc"][t["ground_truth_root_cause"]]["steps"]
    assert not any(s in ctx for s in truth_steps)


# ---------------------------------------------------------------- 2. 上下文真进模型
def test_stub_counts_context_tokens(data):
    m = StubLLM(os.path.join(ROOT, "data", "root_causes.json"))
    t = data["tickets"][0]
    bare = m.solve(t, family="a")
    with_ctx = m.solve(t, family="a", context="X" * 4000)
    assert with_ctx["tokens_in"] > bare["tokens_in"]
    assert with_ctx["context_tokens"] > 0


def test_rag_arm_passes_context_to_model(data):
    """RAG 臂必须把命中内容交给 solve(context=...)，而不是只累加 token。"""
    seen = {}

    class Spy(StubLLM):
        def solve(self, ticket, family="a", memory_hit=None, context=None):
            seen.setdefault("ctx", []).append(context)
            return super().solve(ticket, family=family, memory_hit=memory_hit, context=context)

    meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
    pipe = Pipeline(meko, Ledger(), Spy(os.path.join(ROOT, "data", "root_causes.json")),
                    data["rc"], all_knowledge_text=data["corpus"], approval="gate")
    pipe.run_ticket(data["tickets"][0], arm="rag", repeat_idx=0)
    assert seen["ctx"] and seen["ctx"][0], "RAG 臂没有把检索结果传进模型"


# ---------------------------------------------------------------- 3. 缓存命中
def _fake_response(payload):
    class R:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return payload
    return R()


def test_cache_hit_is_flagged_not_zero_latency(tmp_path, monkeypatch):
    import src.llm as llm_mod
    monkeypatch.setattr(llm_mod, "CACHE_DIR", str(tmp_path))
    calls = {"n": 0}

    class FakeRequests:
        @staticmethod
        def post(*a, **k):
            calls["n"] += 1
            return _fake_response({"choices": [{"message": {"content": '{"root_cause": "X"}'}}],
                                   "usage": {"prompt_tokens": 11, "completion_tokens": 7}})

    monkeypatch.setitem(sys.modules, "requests", FakeRequests)

    c = ChatLLM("openai", "gpt-x", "k", use_cache=True)
    text, ti, to, ms, hit = c._chat("sys", "user")
    assert hit is False and isinstance(ms, float)
    text2, ti2, to2, ms2, hit2 = c._chat("sys", "user")
    assert hit2 is True and ms2 is None, "缓存命中必须标 cache_hit 且不产生 0ms 延迟"
    assert calls["n"] == 1
    assert c.cache_hits == 1


def test_cache_off_does_not_reuse(tmp_path, monkeypatch):
    import src.llm as llm_mod
    monkeypatch.setattr(llm_mod, "CACHE_DIR", str(tmp_path))
    calls = {"n": 0}

    class FakeRequests:
        @staticmethod
        def post(*a, **k):
            calls["n"] += 1
            return _fake_response({"choices": [{"message": {"content": "{}"}}],
                                   "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    monkeypatch.setitem(sys.modules, "requests", FakeRequests)
    c = ChatLLM("openai", "gpt-x", "k", use_cache=False)
    c._chat("s", "u")
    c._chat("s", "u")
    assert calls["n"] == 2 and c.cache_hits == 0


# ---------------------------------------------------------------- 4. 不静默降级
def test_dual_without_key_raises(monkeypatch):
    for k in ("FAMILY_A", "FAMILY_B", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        build_llm("dual", os.path.join(ROOT, "data", "root_causes.json"))


def test_stub_mode_is_flagged_not_live(data):
    fam = build_llm("stub", os.path.join(ROOT, "data", "root_causes.json"))
    assert fam.live is False


def test_build_client_live_without_creds_raises(monkeypatch):
    """缺凭据不许静默退回 mock。"""
    for k in ("MEKO_API_KEY", "MEKO_DATAPACK_ID"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        build_client("live")
    assert build_client("mock").live is False


# ---------------------------------------------------------------- 5. 覆盖率规则
def test_coverage_vocab_rejects_shallow_copy(data):
    """把别的根因的标准步骤照抄过来，不能拿到高分。"""
    code = "PAY_DUPLICATE_CHARGE"
    own = data["rc"][code]["steps_zh"]
    other = data["rc"]["SHIP_TRACKING_STALE"]["steps_zh"]
    assert coverage.score_steps(own, code)["coverage"] == 1.0
    assert coverage.score_steps(other, code)["coverage"] <= 0.34


def test_coverage_self_check_passes():
    chk = coverage.self_check()
    assert chk["ok"], chk
    assert chk["canonical_min"] >= 1.0
    assert chk["cross_max"] < 1.0


# ---------------------------------------------------------------- 6. 统计自检
def test_stats_self_test_passes():
    out = stats.self_test()
    assert out["ok"], out["cases"]


def test_stats_self_test_catches_pooling_bug(monkeypatch):
    """把 cluster bootstrap 换成"按决策池化"的错误实现，自检必须失败。"""
    def pooled(rows_a, rows_b, cluster="ticket_id", iters=200, seed=1):
        va = [r["tokens_total"] for r in rows_a]
        vb = [r["tokens_total"] for r in rows_b]
        p = (sum(va) / len(va)) / (sum(vb) / len(vb))
        return round(p, 3), round(p, 3), round(p, 3)

    monkeypatch.setattr(stats, "cluster_bootstrap_ratio", pooled)
    out = stats.self_test()
    assert not out["ok"]
    failed = [c["case"] for c in out["cases"] if not c["passed"]]
    assert "cluster_variance" in failed