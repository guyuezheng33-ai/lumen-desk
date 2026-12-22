# -*- coding: utf-8 -*-
"""src/db.py 的单测：占位符改写、语句切分、引擎解析、双引擎结果一致性。

Postgres 断言在没起库时自动 skip —— 不假装跑过。
"""
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import db  # noqa: E402

PG_URL = os.environ.get("MEMBENCH_DB_URL") or ""


# --------------------------- 占位符改写 ---------------------------
def test_placeholder_basic():
    assert db.to_pg_placeholders("select * from t where a=? and b=?") == \
        "select * from t where a=%s and b=%s"


def test_placeholder_skips_string_literal():
    # 字面量里的 ? 不是占位符，改写会把数据改坏
    sql = "select '?' as q, a from t where b=?"
    assert db.to_pg_placeholders(sql) == "select '?' as q, a from t where b=%s"


def test_placeholder_skips_escaped_quote():
    sql = "select 'it''s ?', a from t where b=?"
    assert db.to_pg_placeholders(sql).endswith("b=%s")


def test_placeholder_skips_line_comment():
    sql = "-- is this ? a placeholder\nselect a from t where b=?"
    out = db.to_pg_placeholders(sql)
    assert "-- is this ? a placeholder" in out
    assert out.strip().endswith("b=%s")


# --------------------------- 语句切分 ---------------------------
def test_split_statements_counts():
    sql = "create table a(x int);\ncreate table b(y int);\n"
    assert len(db.split_statements(sql)) == 2


def test_split_statements_ignores_semicolon_in_string():
    sql = "insert into t values ('a;b');\nselect 1;"
    assert len(db.split_statements(sql)) == 2


def test_split_statements_ignores_semicolon_in_comment():
    sql = "-- one; two\nselect 1;"
    assert len(db.split_statements(sql)) == 1


def test_split_statements_drops_comment_only_piece():
    sql = "select 1;\n-- trailing comment only\n"
    assert len(db.split_statements(sql)) == 1


# --------------------------- 引擎解析 ---------------------------
def test_resolve_target_defaults_to_sqlite(monkeypatch):
    monkeypatch.delenv("MEMBENCH_DB_URL", raising=False)
    kind, target = db.resolve_target()
    assert kind == "sqlite"
    assert target.endswith("membench.sqlite")


def test_resolve_target_postgres(monkeypatch):
    monkeypatch.setenv("MEMBENCH_DB_URL", "postgresql://u:p@h:5432/d")
    kind, target = db.resolve_target()
    assert kind == "postgres"
    assert target.startswith("postgresql://")


def test_connect_sqlite_creates_file(tmp_path):
    p = str(tmp_path / "x.sqlite")
    conn = db.connect_sqlite(p)
    conn.script("create table t(a integer);")
    conn.execute("insert into t values (?)", (1,))
    conn.commit()
    assert conn.execute("select count(*) from t").fetchone()[0] == 1
    conn.close()
    assert os.path.exists(p)


def test_unreachable_postgres_raises_not_falls_back():
    """设了连接串但连不上，必须抛错，绝不静默退回 SQLite。"""
    with pytest.raises(db.EngineError):
        db.connect("postgresql://nouser:nopass@127.0.0.1:1/none", connect_timeout=1)


# --------------------------- 双引擎一致性 ---------------------------
@pytest.mark.skipif(not PG_URL, reason="未设置 MEMBENCH_DB_URL，跳过双引擎比对")
def test_same_ddl_same_rows_on_both_engines(tmp_path):
    """同一份 DDL + 同一条查询，两个引擎必须给出同一组行。"""
    ddl = ("create table m(id text primary key, rc text);"
           "insert into m values ('a','X');")
    q = "select id, rc, count(*) as n from m group by id, rc order by id"

    lite = db.connect_sqlite(str(tmp_path / "p.sqlite"))
    lite.script("drop table if exists m;")
    lite.script(ddl)
    lite.commit()
    a = lite.execute(q).fetchall()
    lite.close()

    pg = db.connect(PG_URL)
    try:
        pg.script("drop table if exists m;")
        pg.script(ddl)
        pg.commit()
        b = pg.execute(q).fetchall()
    finally:
        pg.close()

    assert [tuple(map(str, r)) for r in a] == [tuple(map(str, r)) for r in b]
