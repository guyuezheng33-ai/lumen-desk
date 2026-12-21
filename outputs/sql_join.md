# 记忆 × 工单：SQL join 结果

数据源：`outputs/ledger_gate.json`（32 条记忆）+ `data/tickets.json`　｜　引擎：SQLite（与生产 Postgres 同一份 DDL，见 `sql/schema.sql`）

> **未连 AMP**：本次没有连接 Meko 的 AMP Postgres 端点，SQL 由本机 SQLite 执行同一份 DDL 与同一份 queries.sql；换成 AMP 端点需要连接串与权限，届时查询本身不用改。数据全部来自本仓库跑批产物，不冒充生产库。

## radius

| memory_id | root_cause | status | downstream_decisions |
|---|---|---|---|
| mem_325d25e4 | REFUND_WINDOW_POLICY | approved | 19 |
| mem_056501dc | EXPORT_ROW_LIMIT_SILENT | approved | 9 |
| mem_0d152c62 | SHIP_WRONG_WAREHOUSE | approved | 9 |
| mem_14527169 | PERM_SCOPE_ESCALATION | approved | 9 |
| mem_1d64b0e6 | PAY_DUPLICATE_CHARGE | approved | 9 |

## category_coverage

| category | tickets | approved_memories | category_uncovered |
|---|---|---|---|
| subscription | 6 | 4 | 0 |
| shipping | 6 | 4 | 0 |
| refund | 6 | 2 | 0 |
| permission | 6 | 4 | 0 |
| payment | 6 | 3 | 0 |
| login | 6 | 5 | 0 |
| invoice | 6 | 4 | 0 |
| export | 6 | 3 | 0 |

## trap_exposure

| is_trap | tickets | decisions_reusing_memory |
|---|---|---|
| 0 | 40 | 162 |
| 1 | 8 | 34 |

## version_drift

| reused_decisions | version_mismatch |
|---|---|
| 196 | 0 |

## 交叉验证

- 用 Python 独立复算 32 条记忆的半径，与 SQL 结果逐一比对：**0 处不一致**。
- 全账本最大污染半径：**19**（记忆 `mem_325d25e4`）。
- 结论：SQL 与代码两条路径得到同一个数，说明 join 逻辑没有写错；生产侧把 SQLite 换成 datapack 的 Postgres 端点即可，查询不改。
> 本机无 Postgres 实例，因此**没有**声称跑过 Postgres；这里验证的是查询逻辑与结果的正确性。
