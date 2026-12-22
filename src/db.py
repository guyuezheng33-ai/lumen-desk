# -*- coding: utf-8 -*-
"""双引擎数据库层：Postgres（生产）与 SQLite（离线复算）。

为什么需要两个引擎
------------------
官网评判 "Use of Meko" 占 30%，其明文子项之一是
"Blending the use of data infrastructure, Postgres inside the context"。
Meko 本身建在 YugabyteDB（Postgres 兼容）上，所以这条要求的是：
把**关系型业务数据**和**上下文记忆**放在同一个 Postgres 里做 join，
而不是把记忆做成一个游离的 JSON 文件。

本仓库的做法：两份数据都进 Postgres，`sql/queries.sql` 直接跨表 join；
SQLite 只作为"评委零依赖复跑"的对照引擎，两边执行**同一份** DDL 与查询，
结果集逐行比对（`scripts/sql_join.py --engine both`）。

设计约束（刻意的）
------------------
1. **不静默降级**：设置了 `MEMBENCH_DB_URL` 就必须连上 Postgres，连不上直接抛
   `EngineError`。否则"跑过 Postgres"会变成一句无法核验的假话。
2. 参数占位统一写 `?`，Postgres 侧在执行前改写成 `%s`（跳过字符串字面量与注释）。
3. DDL 只用可移植子集（integer 代替 boolean、无 serial、无 schema 限定），
   一份 `sql/schema.sql` 两个引擎都能建。
"""
import os
import re
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SQLITE = os.path.join(ROOT, "outputs", "membench.sqlite")

POSTGRES_PREFIXES = ("postgres://", "postgresql://")


class EngineError(RuntimeError):
    """引擎不可用。故意不做 fallback，让调用方必须看见。"""


# --------------------------------------------------------------------------
# SQL 小工具：都在字符串/注释边界上做，避免把字面量里的 ? 或 ; 当成语法
# --------------------------------------------------------------------------
def _scan(sql):
    """把 SQL 切成 [(是否代码片段, 文本)]。

    字符串字面量与 -- 注释都记为「非代码」，调用方据此决定能不能在里面做替换。
    """
    out, buf, i, n = [], [], 0, len(sql)
    state = "code"

    def flush(is_code):
        if buf:
            out.append((is_code, "".join(buf)))
            buf.clear()

    while i < n:
        ch = sql[i]
        if state == "str":
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and sql[i + 1] == "'":   # '' 转义
                    buf.append("'")
                    i += 2
                    continue
                state = "code"
                flush(False)
            i += 1
            continue
        if ch == "'":
            flush(True)
            buf.append(ch)
            state = "str"
            i += 1
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            flush(True)
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append((False, sql[i:j]))       # 行注释：到行尾
            i = j
            continue
        buf.append(ch)
        i += 1
    flush(state == "code")
    return out


def to_pg_placeholders(sql):
    """`?` → `%s`，只在代码片段里替换。"""
    parts = []
    for is_code, txt in _scan(sql):
        parts.append(txt.replace("?", "%s") if is_code else txt)
    return "".join(parts)


def split_statements(sql):
    """按分号切多条语句，忽略字符串与注释里的分号，返回去掉纯注释片段后的语句列表。"""
    stmts, buf, i, n = [], [], 0, len(sql)
    in_str = False
    while i < n:
        ch = sql[i]
        if in_str:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == "'":
            in_str = True
            buf.append(ch)
            i += 1
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            j = n if j < 0 else j
            buf.append(sql[i:j])
            i = j
            continue
        if ch == ";":
            buf.append(ch)
            stmts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if "".join(buf).strip():
        stmts.append("".join(buf))
    return [s.strip() for s in stmts if s.strip() and not _only_comments(s)]


def _only_comments(stmt):
    for is_code, txt in _scan(stmt):
        if is_code and txt.strip():
            return False
    return True


# --------------------------------------------------------------------------
# 目标解析
# --------------------------------------------------------------------------
def resolve_target(url=None):
    """返回 (kind, target)。kind ∈ {"postgres", "sqlite"}。"""
    if url is None:
        url = os.environ.get("MEMBENCH_DB_URL")
    if url and str(url).strip():
        return "postgres", str(url).strip()
    return "sqlite", os.environ.get("MEMBENCH_SQLITE") or DEFAULT_SQLITE


# --------------------------------------------------------------------------
# 连接包装：对外只有 execute / executemany / script / commit / close / label
# --------------------------------------------------------------------------
class Conn:
    def __init__(self, kind, raw, target):
        self.kind = kind
        self.raw = raw
        self.target = target

    # -- 执行 --
    def execute(self, sql, params=None):
        cur = self.raw.cursor()
        if self.kind == "postgres":
            cur.execute(to_pg_placeholders(sql), params)
        else:
            cur.execute(sql, params if params is not None else ())
        return cur

    def executemany(self, sql, seq):
        cur = self.raw.cursor()
        if self.kind == "postgres":
            cur.executemany(to_pg_placeholders(sql), seq)
        else:
            cur.executemany(sql, seq)
        return cur

    def script(self, text):
        """执行建表脚本：逐条发送（psycopg3 不接受多语句预处理）。"""
        cur = self.raw.cursor()
        for stmt in split_statements(text):
            if self.kind == "postgres":
                cur.execute(stmt)
            else:
                cur.execute(stmt)
        return cur

    def commit(self):
        self.raw.commit()

    def close(self):
        self.raw.close()

    # -- 描述 --
    def version(self):
        cur = self.execute("select version()" if self.kind == "postgres"
                           else "select sqlite_version()")
        return cur.fetchone()[0]

    def label(self):
        v = self.version()
        if self.kind == "postgres":
            short = v.split(" on ")[0]
            return short
        return "SQLite " + v

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def connect_sqlite(path=None):
    """显式连 SQLite。和 connect() 分开，避免把文件路径误当成连接串。"""
    path = path or os.environ.get("MEMBENCH_SQLITE") or DEFAULT_SQLITE
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return Conn("sqlite", sqlite3.connect(path), path)


def connect(url=None, connect_timeout=5):
    kind, target = resolve_target(url)
    if kind == "sqlite":
        return connect_sqlite(target)
    if kind == "postgres":
        try:
            import psycopg
        except ImportError as e:                       # noqa: F841
            raise EngineError(
                "MEMBENCH_DB_URL 指向 Postgres，但没装驱动。"
                "请执行：pip install \"psycopg[binary]\""
            ) from None
        try:
            raw = psycopg.connect(target, connect_timeout=connect_timeout)
        except Exception as e:
            raise EngineError(
                f"MEMBENCH_DB_URL 已设置但连不上 Postgres（{target.split('@')[-1]}）：{e}"
            ) from e
        return Conn("postgres", raw, target)

    raise EngineError(f"未知引擎：{kind}")


def try_connect(url=None):
    """尝试连接，失败返回 (None, 原因)。只给"可选对照"场景用（例如 CI 没起 PG）。"""
    try:
        return connect(url), ""
    except EngineError as e:
        return None, str(e)


if __name__ == "__main__":
    kind, target = resolve_target()
    print(f"目标引擎：{kind}  ->  {target}")
    conn = connect()
    print(f"服务端版本：{conn.version()}")
    print(f"标签：{conn.label()}")
    conn.close()
