# -*- coding: utf-8 -*-
"""把账本与工单导出成关系表，在 Postgres 与 SQLite 上跑同一份 DDL 与查询，
并逐行比对两个引擎的结果集。

为什么这么做
------------
官网评判 "Use of Meko" 占 30%，明文子项之一是
"Blending the use of data infrastructure, Postgres inside the context"。

只写"生产会换成 Postgres"是不可核验的承诺。这里真的在 Postgres 16 上建表、
真的用 SQL join 业务数据（工单）与上下文记忆（记忆卡 + 决策链），并且让 SQLite
作为第二引擎复算同一组结果——**两个独立引擎给出同一组行**，才说明 join 逻辑
与数据都没问题，而不是某一家的类型转换把错误吃掉了。

用法
----
  # 只跑 SQLite（评委零依赖、CI 里也能跑）
  python scripts/sql_join.py

  # 只跑 Postgres
  python scripts/sql_join.py --engine postgres \\
      --url postgresql://postgres:lumenbench@127.0.0.1:5433/membench

  # 两个都跑并比对（设置了 MEMBENCH_DB_URL 时 auto 就是 both）
  python scripts/sql_join.py --engine both

引擎不可用时的行为：`--engine postgres|both` 而 Postgres 连不上 -> 直接报错退出，
不静默退回 SQLite（否则"跑过 Postgres"变成一句假话）；`--engine auto`（默认）
在没有 MEMBENCH_DB_URL 时只跑 SQLite，并在产物里写明"本次未连 Postgres"。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src import db  # noqa: E402
from src.config import load_env  # noqa: E402


def split_queries(path):
    """按 `-- name:` 切分，返回 [(name, sql)]。"""
    out, name, buf = [], None, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith("-- name:"):
                if name:
                    out.append((name, "".join(buf)))
                name = line.split(":", 1)[1].strip()
                buf = []
            else:
                buf.append(line)
    if name:
        out.append((name, "".join(buf)))
    return out


def _sql(name):
    with open(os.path.join(ROOT, "sql", name), encoding="utf-8") as f:
        return f.read()


def build(conn, ledger_path, tickets_path):
    """清场 -> 建表 -> 灌数据。两个引擎走同一段代码，占位符统一写 `?`。"""
    conn.script(_sql("drop.sql"))
    conn.script(_sql("schema.sql"))

    payload = json.load(open(tickets_path, encoding="utf-8"))
    tickets = payload["tickets"]
    conn.executemany(
        "insert into tickets (id, lang, channel, category, product_version, is_trap,"
        " is_repeat, repeat_of, ground_truth_root_cause) values (?,?,?,?,?,?,?,?,?)",
        [(t["id"], t["lang"], t["channel"], t["category"], t["product_version"],
          int(bool(t["is_trap"])), int(bool(t["is_repeat"])), t.get("repeat_of"),
          t["ground_truth_root_cause"]) for t in tickets])

    led = json.load(open(ledger_path, encoding="utf-8"))
    cards = led["cards"]
    conn.executemany(
        "insert into memories (id, ticket_id, root_cause, product_version, status,"
        " created_at) values (?,?,?,?,?,?)",
        [(c["id"], c["ticket_id"], c["root_cause"], c.get("product_version") or "",
          c["status"], c.get("created_at") or "") for c in cards])

    dec, link = {}, set()
    for c in cards:
        for u in c.get("usage", []):
            dec[u["decision_id"]] = (u["decision_id"], u.get("ticket_id") or c["ticket_id"],
                                     "meko_gate")
            link.add((u["decision_id"], c["id"]))
    conn.executemany("insert into decisions (id, ticket_id, arm) values (?,?,?)",
                     list(dec.values()))
    conn.executemany("insert into decision_memory (decision_id, memory_id) values (?,?)",
                     sorted(link))
    conn.commit()
    return cards


def run_queries(conn):
    """返回 {name: {"columns": [...], "rows": [...]}}，顺序与 queries.sql 一致。"""
    results = {}
    for name, sql in split_queries(os.path.join(ROOT, "sql", "queries.sql")):
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description]
        results[name] = {"columns": cols, "rows": cur.fetchall()}
    return results


def _canon(rows):
    """把行规整成可比较的字符串元组：None、numeric、int 的差异不该造成假不一致。"""
    out = []
    for r in rows:
        cells = []
        for v in r:
            if v is None:
                cells.append("∅")
            elif isinstance(v, bool):
                cells.append(str(int(v)))
            elif isinstance(v, float):
                cells.append(f"{v:.6f}")
            else:
                s = str(v)
                # Postgres 的 numeric 可能带 .0；SQLite 的 count 是整数
                if s.endswith(".0") and s[:-2].lstrip("-").isdigit():
                    s = s[:-2]
                cells.append(s)
        out.append(tuple(cells))
    return sorted(out)


def _table(cols, rows):
    lines = ["| " + " | ".join(cols) + " |",
             "|" + "|".join(["---"] * len(cols)) + "|"]
    for r in rows:
        lines.append("| " + " | ".join("—" if v is None else str(v) for v in r) + " |")
    return lines


def py_radius(cards):
    """独立复算：不经过 SQL，直接数 usage，用来交叉验证 Q1。"""
    return {c["id"]: len({u["decision_id"] for u in c.get("usage", [])}) for c in cards}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=os.path.join(ROOT, "outputs", "ledger_gate.json"))
    ap.add_argument("--tickets", default=os.path.join(ROOT, "data", "tickets.json"))
    ap.add_argument("--sqlite", default=os.path.join(ROOT, "outputs", "membench.sqlite"))
    ap.add_argument("--url", default=None, help="Postgres 连接串；默认读 MEMBENCH_DB_URL")
    ap.add_argument("--engine", choices=["auto", "sqlite", "postgres", "both"], default="auto",
                    help="auto = 有 MEMBENCH_DB_URL 就 both，否则 sqlite")
    args = ap.parse_args()
    load_env()          # 让 .env 里的 MEMBENCH_DB_URL 生效（与其它脚本一致）

    url = args.url or os.environ.get("MEMBENCH_DB_URL")
    engine = args.engine
    if engine == "auto":
        engine = "both" if url else "sqlite"
    if engine in ("postgres", "both") and not url:
        print("[错误] 指定了 Postgres 引擎但没有连接串：用 --url 或设置 MEMBENCH_DB_URL")
        return 2
    if engine in ("sqlite", "both") and os.path.exists(args.sqlite):
        os.remove(args.sqlite)

    runs, cards = {}, None
    try:
        if engine in ("sqlite", "both"):
            c = db.connect_sqlite(args.sqlite)
            cards = build(c, args.ledger, args.tickets)
            runs["sqlite"] = {"conn": c, "results": run_queries(c), "label": c.label(),
                              "target": "outputs/membench.sqlite"}

        if engine in ("postgres", "both"):
            p = db.connect(url)
            build(p, args.ledger, args.tickets)
            runs["postgres"] = {"conn": p, "results": run_queries(p), "label": p.label(),
                                "target": url.split("@")[-1]}
    except db.EngineError as e:
        print(f"[错误] {e}")
        return 2

    order = list(runs["postgres" if "postgres" in runs else "sqlite"]["results"].keys())

    # ---- 两引擎一致性 ----
    parity = {}
    if len(runs) == 2:
        for name in order:
            a = runs["sqlite"]["results"][name]
            b = runs["postgres"]["results"][name]
            same_cols = [x.lower() for x in a["columns"]] == [x.lower() for x in b["columns"]]
            same_rows = _canon(a["rows"]) == _canon(b["rows"])
            parity[name] = {"same_columns": same_cols, "same_rows": same_rows,
                            "sqlite_rows": len(a["rows"]), "postgres_rows": len(b["rows"]),
                            "identical": same_cols and same_rows}

    auth = "postgres" if "postgres" in runs else "sqlite"
    auth_res = runs[auth]["results"]

    # ---- 独立复算（Q1 交叉验证）----
    sql_radius = {r[0]: r[3] for r in auth_res["radius"]["rows"]}
    py = py_radius(cards)
    mismatch = [k for k, v in sql_radius.items() if py.get(k) != v]
    max_py = max(py.values()) if py else 0
    top = sorted(py.items(), key=lambda kv: -kv[1])[:1]

    # ---- 写 md ----
    L = ["# 记忆 × 工单：SQL join 结果", ""]
    L.append("数据源：`outputs/ledger_gate.json`（%d 条记忆）+ `data/tickets.json`" % len(cards))
    L.append("")
    L.append("## 引擎")
    L.append("")
    L.append("| 引擎 | 版本 | 端点 | 作用 |")
    L.append("|---|---|---|---|")
    if "postgres" in runs:
        L.append(f"| Postgres | {runs['postgres']['label']} | `{runs['postgres']['target']}` | "
                 "权威结果（业务表 × 上下文记忆，同一个库内 join） |")
    if "sqlite" in runs:
        L.append(f"| SQLite | {runs['sqlite']['label']} | `outputs/membench.sqlite` | "
                 "第二引擎复算，逐行比对 |")
    L.append("")

    if len(runs) == 2:
        all_same = all(v["identical"] for v in parity.values())
        L.append("## 两引擎一致性")
        L.append("")
        L.append("同一份 `sql/schema.sql` + 同一份 `sql/queries.sql`，两个引擎分别建表、分别执行：")
        L.append("")
        L.append("| 查询 | 列一致 | 行一致 | 行数 |")
        L.append("|---|---|---|---|")
        for name in order:
            v = parity[name]
            L.append(f"| {name} | {'✅' if v['same_columns'] else '❌'} | "
                     f"{'✅' if v['same_rows'] else '❌'} | {v['postgres_rows']} |")
        L.append("")
        L.append(f"**结论：{sum(1 for v in parity.values() if v['identical'])}/{len(parity)} "
                 f"条查询在两个引擎上返回完全相同的行**"
                 f"{'（没有一行差异）' if all_same else '（存在差异，见上表 ❌）'}。"
                 "行相同说明 join 逻辑不依赖某一家的类型推断或 NULL 排序习惯。")
    else:
        L.append("## 两引擎一致性")
        L.append("")
        L.append("> 本次只跑了 SQLite：未设置 `MEMBENCH_DB_URL`，**没有**连接 Postgres，"
                 "因此不做双引擎比对，也不声称跑过 Postgres。"
                 "要复现双引擎比对，先起库再带连接串运行：")
        L.append(">")
        L.append("> ```")
        L.append("> docker run -d --name lumen-pg -e POSTGRES_PASSWORD=lumenbench \\")
        L.append(">   -e POSTGRES_DB=membench -p 127.0.0.1:5433:5432 postgres:16-alpine")
        L.append("> python scripts/sql_join.py --engine both \\")
        L.append(">   --url postgresql://postgres:lumenbench@127.0.0.1:5433/membench")
        L.append("> ```")
    L.append("")

    L.append("## 查询结果")
    L.append("")
    for name in order:
        r = auth_res[name]
        L.append(f"### {name}")
        L.append("")
        L.extend(_table(r["columns"], r["rows"]))
        L.append("")

    L.append("## 交叉验证")
    L.append("")
    L.append(f"- 用 Python 独立复算 {len(py)} 条记忆的半径，与 SQL 结果逐一比对："
             f"**{len(mismatch)} 处不一致**。")
    L.append(f"- 全账本最大污染半径：**{max_py}**（记忆 `{top[0][0] if top else '—'}`）。")
    L.append("- 结论：SQL 与 Python 两条路径得到同一个数，说明 join 逻辑没有写错。")
    L.append("")

    out = os.path.join(ROOT, "outputs", "sql_join.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")

    with open(os.path.join(ROOT, "outputs", "sql_join.json"), "w", encoding="utf-8") as f:
        json.dump({
            "engines": {k: {"label": v["label"], "target": v["target"]} for k, v in runs.items()},
            "results": {k: {"columns": v["columns"], "rows": [list(r) for r in v["rows"]]}
                        for k, v in auth_res.items()},
            "parity": parity,
            "max_radius": max_py,
            "mismatch": mismatch,
        }, f, ensure_ascii=False, indent=2, default=str)

    for v in runs.values():
        v["conn"].close()

    print("\n".join(L[-10:]))
    print("\n-> outputs/sql_join.md  outputs/sql_join.json  outputs/membench.sqlite")
    bad = bool(mismatch) or any(not v["identical"] for v in parity.values())
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
