# 记忆 × 工单：SQL join 结果

数据源：`outputs/ledger_gate.json`（21 条记忆）+ `data/tickets.json`

## 引擎

| 引擎 | 版本 | 端点 | 作用 |
|---|---|---|---|
| Postgres | PostgreSQL 16.16 | `127.0.0.1:5433/membench` | 权威结果（业务表 × 上下文记忆，同一个库内 join） |
| SQLite | SQLite 3.53.1 | `outputs/membench.sqlite` | 第二引擎复算，逐行比对 |

## 两引擎一致性

同一份 `sql/schema.sql` + 同一份 `sql/queries.sql`，两个引擎分别建表、分别执行：

| 查询 | 列一致 | 行一致 | 行数 |
|---|---|---|---|
| radius | ✅ | ✅ | 5 |
| category_coverage | ✅ | ✅ | 8 |
| trap_reuse | ✅ | ✅ | 2 |
| version_drift | ✅ | ✅ | 1 |
| cross_language_reuse | ✅ | ✅ | 3 |

**结论：5/5 条查询在两个引擎上返回完全相同的行**（没有一行差异）。行相同说明 join 逻辑不依赖某一家的类型推断或 NULL 排序习惯。

## 查询结果

### radius

| memory_id | root_cause | status | downstream_decisions |
|---|---|---|---|
| mem_2027cce5 | INV_TAX_ID_MISSING | approved | 19 |
| mem_5ce2e157 | PAY_DUPLICATE_CHARGE | approved | 19 |
| mem_659f1a42 | EXPORT_ROW_LIMIT_SILENT | approved | 14 |
| mem_b079cf54 | PERM_ROLE_SYNC_DELAY | approved | 14 |
| mem_f8c56ef9 | REFUND_WINDOW_POLICY | approved | 14 |

### category_coverage

| category | tickets | approved_memories | category_uncovered |
|---|---|---|---|
| export | 6 | 2 | 0 |
| invoice | 6 | 2 | 0 |
| login | 6 | 4 | 0 |
| payment | 6 | 2 | 0 |
| permission | 6 | 2 | 0 |
| refund | 6 | 2 | 0 |
| shipping | 6 | 4 | 0 |
| subscription | 6 | 2 | 0 |

### trap_reuse

| is_trap | tickets | reuse_correct | reuse_wrong |
|---|---|---|---|
| 0 | 40 | 112 | 5 |
| 1 | 8 | 34 | 0 |

### version_drift

| reused_decisions | same_version | cross_minor | cross_major |
|---|---|---|---|
| 151 | 116 | 35 | 0 |

### cross_language_reuse

| source_lang | reused_lang | same_ticket | cross_ticket |
|---|---|---|---|
| en | en | 44 | 20 |
| en | zh | 0 | 50 |
| zh | zh | 32 | 5 |

## 交叉验证

- 用 Python 独立复算 21 条记忆的半径，与 SQL 结果逐一比对：**0 处不一致**。
- 全账本最大污染半径：**19**（记忆 `mem_5ce2e157`）。
- 结论：SQL 与 Python 两条路径得到同一个数，说明 join 逻辑没有写错。

