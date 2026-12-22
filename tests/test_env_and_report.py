# -*- coding: utf-8 -*-
"""开源前体检的回归测试：.env 对齐、价格口径、审计表去重。

这几条都是“评委 clone 下来会踩”的问题，所以固化成测试，别再漂回去。
单个文件可独立跑：pytest tests/test_env_and_report.py -q
"""
import os
import re

import pytest

from src import config
from src import report


# --------------------------- .env 解析与加载 ---------------------------
def test_parse_env_text_handles_comments_quotes_export():
    text = """
# 注释
MEKO_API_KEY=abc
export FAMILY_A="anthropic:claude-sonnet-4-5"
PRICE_IN_PER_1M= 3.5
EMPTY=
没有等号的行
"""
    d = config.parse_env_text(text)
    assert d["MEKO_API_KEY"] == "abc"
    assert d["FAMILY_A"] == "anthropic:claude-sonnet-4-5"
    assert d["PRICE_IN_PER_1M"] == "3.5"
    assert d["EMPTY"] == ""


def test_load_env_does_not_override_existing(tmp_path, monkeypatch):
    p = tmp_path / ".env"
    p.write_text("MEKO_API_KEY=from_file\nMEKO_DATAPACK_ID=dp_file\n", encoding="utf-8")
    monkeypatch.setenv("MEKO_API_KEY", "from_shell")
    monkeypatch.delenv("MEKO_DATAPACK_ID", raising=False)
    applied = config.load_env(str(p))
    # 已有的不覆盖，缺的补上
    assert os.environ["MEKO_API_KEY"] == "from_shell"
    assert os.environ["MEKO_DATAPACK_ID"] == "dp_file"
    assert applied == ["MEKO_DATAPACK_ID"]


def test_load_env_missing_file_is_noop(tmp_path):
    assert config.load_env(str(tmp_path / "nope.env")) == []


def test_price_override_by_env(monkeypatch):
    monkeypatch.setenv("PRICE_IN_PER_1M", "1.25")
    monkeypatch.setenv("PRICE_OUT_PER_1M", "9.5")
    assert config.price_in() == 1.25
    assert config.price_out() == 9.5
    monkeypatch.delenv("PRICE_IN_PER_1M")
    monkeypatch.delenv("PRICE_OUT_PER_1M")
    assert config.price_in() == 3.0 and config.price_out() == 15.0


def test_env_example_only_declares_vars_the_code_reads():
    """`.env.example` 里每个键都必须真的被代码读，否则就是给评委挖坑。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, ".env.example")
    text = open(path, encoding="utf-8").read()
    # 只看未被注释的赋值行
    keys = set()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        keys.add(s.split("=", 1)[0].strip())

    read = {
        "MEKO_API_KEY", "MEKO_DATAPACK_ID",
        "FAMILY_A", "FAMILY_B", "FAMILY_A_KEY_ENV", "FAMILY_B_KEY_ENV",
        "PRICE_IN_PER_1M", "PRICE_OUT_PER_1M",
        "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
        # src/db.py::resolve_target 会读；不设就只用 SQLite
        "MEMBENCH_DB_URL",
    }
    extra = keys - read
    assert not extra, f".env.example 声明了代码不读的变量：{sorted(extra)}"
    missing = {"MEKO_API_KEY", "MEKO_DATAPACK_ID"} - keys
    assert not missing, f".env.example 缺了 live 模式必需的变量：{sorted(missing)}"


# --------------------------- 审计表去重 ---------------------------
class _FakeMeko:
    traces = []


class _FakeLedger:
    def stats(self):
        return {"total": 1, "by_status": {"approved": 1, "proposed": 0, "revoked": 0},
                "auto_approved": 0, "debt_ratio": 0.0, "used_in_decisions": 1}


def _row(i, *, reused=None, trap=False, esc=False, correct=True):
    return {
        "decision_id": f"dec_TCK-{100 + i}_0", "ticket_id": f"TCK-{100 + i}",
        "arm": "meko_gate", "reused_memory": reused, "is_trap": trap,
        "escalated": esc, "tokens_total": 800 + i, "latency_ms": 220.0,
        "approval_actor": "none", "root_correct": correct,
        "conversation_id": f"conv_{i}",
    }


def test_audit_table_has_no_duplicate_rows_and_fills_ten():
    # 陷阱单同时也是重复单——旧实现会把同一条决策塞进两组，表里出现重复行
    rows = [_row(i, reused="mem_x", trap=True) for i in range(4)]
    rows += [_row(i, reused="mem_y") for i in range(4, 8)]
    rows += [_row(i, esc=True) for i in range(8, 11)]
    text, picked = report.build_audit(rows, _FakeMeko(), _FakeLedger(), {})
    ids = [r["decision_id"] for r in picked]
    assert len(ids) == len(set(ids)), f"审计表出现重复决策：{ids}"
    assert len(ids) == 10, f"应凑满 10 条，实际 {len(ids)}"
    # 表格行数 = 表头 2 行 + 10 条数据
    table_lines = [l for l in text.splitlines() if l.startswith("| dec_")]
    assert len(table_lines) == 10


def test_audit_survives_fewer_than_ten_rows():
    rows = [_row(1, reused="mem_x")]
    text, picked = report.build_audit(rows, _FakeMeko(), _FakeLedger(), {})
    assert len(picked) == 1
    assert "审计报告" in text