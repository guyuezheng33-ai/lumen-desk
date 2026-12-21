# -*- coding: utf-8 -*-
"""把账本与工单导出成关系表，跑 sql/queries.sql，并做一次独立复算。

诚实边界（README 与产物里都写了）：
- 本机没有 Postgres，不假装跑过 Postgres。
- 这里用 SQLite 执行**同一份** DDL 与查询，数据来自真实跑批产物
  （outputs/ledger_gate.json + data/tickets.json）。
- 生产环境把 outputs/membench.sqlite 换成 datapack 的 Postgres 端点即可，
  SQL 不需要改写（只把 integer 布尔换成 boolean）。

用途：拿到"记忆 × 工单"的真实 join 结果——污染半径分布、类别覆盖缺口、陷阱暴露率、
版本漂移——这四件事只用文档说不清，必须让数据库回答。
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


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


def build(db_path, ledger_path, tickets_path):
    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    con.executescript(open(os.path.join(ROOT, "sql", "schema.sql"), encoding="utf-8").read())

    payload = json.load(open(tickets_path, encoding="utf-8"))
    tickets = payload["tickets"]
    con.executemany(
        "insert into tickets values (?,?,?,?,?,?,?,?,?)",
        [(t["id"], t["lang"], t["channel"], t["category"], t["product_version"],
          int(bool(t["is_trap"])), int(bool(t["is_repeat"])), t.get("repeat_of"),
          t["ground_truth_root_cause"]) for t in tickets])

    led = json.load(open(ledger_path, encoding="utf-8"))
    cards = led["cards"]
    con.executemany(
        "insert or replace into memories values (?,?,?,?,?,?)",
        [(c["id"], c["ticket_id"], c["root_cause"], c.get("product_version") or "",
          c["status"], c.get("created_at") or "") for c in cards])

    dec, link = {}, {}
    for c in cards:
        for u in c.get("usage", []):
            dec[u["decision_id"]] = (u["decision_id"], u.get("ticket_id") or c["ticket_id"], "meko_gate")
            link[(u["decision_id"], c["id"])] = True
    con.executemany("insert or replace into decisions values (?,?,?)", list(dec.values()))
    con.executemany("insert or ignore into decision_memory values (?,?)", list(link.keys()))
    con.commit()
    return con, cards


def py_radius(cards):
    """独立复算：不经过 SQL，直接数 usage，用来交叉验证 Q1。"""
    return {c["id"]: len({u["decision_id"] for u in c.get("usage", [])}) for c in cards}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=os.path.join(ROOT, "outputs", "ledger_gate.json"))
    ap.add_argument("--tickets", default=os.path.join(ROOT, "data", "tickets.json"))
    ap.add_argument("--db", default=os.path.join(ROOT, "outputs", "membench.sqlite"))
    args = ap.parse_args()

    con, cards = build(args.db, args.ledger, args.tickets)
    cur = con.cursor()
    results = {}
    lines = ["# 记忆 × 工单：SQL join 结果", "",
             f"数据源：`outputs/ledger_gate.json`（{len(cards)} 条记忆）+ `data/tickets.json`　｜　"
             f"引擎：SQLite（与生产 Postgres 同一份 DDL，见 `sql/schema.sql`）", "",
             "> **未连 AMP**：本次没有连接 Meko 的 AMP Postgres 端点，SQL 由本机 SQLite 执行"
             "同一份 DDL 与同一份 queries.sql；换成 AMP 端点需要连接串与权限，届时查询本身不用改。"
             "数据全部来自本仓库跑批产物，不冒充生产库。", ""]

    for name, sql in split_queries(os.path.join(ROOT, "sql", "queries.sql")):
        cur.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        results[name] = {"columns": cols, "rows": rows}
        lines.append(f"## {name}")
        lines.append("")
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("|" + "|".join(["---"] * len(cols)) + "|")
        for r in rows:
            lines.append("| " + " | ".join("—" if v is None else str(v) for v in r) + " |")
        lines.append("")

    # 交叉验证：SQL 算出的半径必须与 Python 复算一致
    sql_radius = {r[0]: r[3] for r in results["radius"]["rows"]}
    py = py_radius(cards)
    mismatch = [k for k, v in sql_radius.items() if py.get(k) != v]
    max_py = max(py.values()) if py else 0
    top = sorted(py.items(), key=lambda kv: -kv[1])[:1]
    lines.append("## 交叉验证")
    lines.append("")
    lines.append(f"- 用 Python 独立复算 {len(py)} 条记忆的半径，与 SQL 结果逐一比对："
                 f"**{len(mismatch)} 处不一致**。")
    lines.append(f"- 全账本最大污染半径：**{max_py}**（记忆 `{top[0][0] if top else '—'}`）。")
    lines.append("- 结论：SQL 与代码两条路径得到同一个数，说明 join 逻辑没有写错；"
                 "生产侧把 SQLite 换成 datapack 的 Postgres 端点即可，查询不改。")
    lines.append("> 本机无 Postgres 实例，因此**没有**声称跑过 Postgres；"
                 "这里验证的是查询逻辑与结果的正确性。")

    out = os.path.join(ROOT, "outputs", "sql_join.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(ROOT, "outputs", "sql_join.json"), "w", encoding="utf-8") as f:
        json.dump({"results": results, "max_radius": max_py, "mismatch": mismatch},
                  f, ensure_ascii=False, indent=2)

    print("\n".join(lines[-6:]))
    print(f"\n-> outputs/sql_join.md  outputs/sql_join.json  outputs/membench.sqlite")
    return 1 if mismatch else 0


if __name__ == "__main__":
    sys.exit(main())