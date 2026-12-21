# T1 证据：跨 agent 共享记忆（同一 memory_id 被另一个身份的决策复用）

数据源：`outputs/ledger_gate.json`（26 条记忆）+ `outputs/runs.csv`（540 条决策）+ `outputs/audit_report.md`（trace 节选）

> **非成绩**：本次是 `--mode mock --llm stub`（`live=false`）。这里证明的是「共享与复用确实发生了、可核对到 memory_id 与 decision_id」，不是模型效果分。

## 结论

1. 账本臂 26 条记忆里，**24 条被决策复用**，共 **146 次**命中。
2. 其中 **10 条记忆被「另一张工单」的决策复用**，合计 **50 次跨工单命中**——写入身份是 `resolver`，检索身份是 `triage`，所以跨工单即跨 agent。
3. 同一 conversation 内出现两个身份：`conv_7483241a`（resolver, triage），共 1 条 trace 出现 ≥2 个身份（本节选只展开 1 条）。
4. 口径边界：同账号同 datapack 共享；不声称跨账号隔离（acl_verified=false）。

## 复用最多的记忆（前 10）

| memory_id | 根因 | 写入身份 | 来源工单 | 复用它的工单数 | 跨工单决策数 |
|---|---|---|---|---|---|
| `mem_0a250693` | INV_TAX_ID_MISSING | resolver | TCK-131 | 1 | 5 |
| `mem_1d092ab2` | INV_ROUNDING_DRIFT | resolver | TCK-132 | 1 | 5 |
| `mem_6d2ea9b0` | SUB_SEAT_PRORATION | resolver | TCK-126 | 1 | 5 |
| `mem_7cc7507f` | AUTH_PASSWORD_RESET_LOOP | resolver | TCK-102 | 1 | 5 |
| `mem_b037f6ac` | REFUND_WINDOW_POLICY | resolver | TCK-121 | 1 | 5 |
| `mem_bcf0fe07` | PAY_DUPLICATE_CHARGE | resolver | TCK-107 | 1 | 5 |
| `mem_bef495bc` | PERM_SCOPE_ESCALATION | resolver | TCK-138 | 1 | 5 |
| `mem_e0324926` | EXPORT_TZ_SHIFT | resolver | TCK-144 | 1 | 5 |
| `mem_e8b64fac` | PAY_DUPLICATE_CHARGE | resolver | TCK-109 | 1 | 5 |
| `mem_f5a29b4e` | SHIP_WRONG_WAREHOUSE | resolver | TCK-114 | 1 | 5 |

## 同一条记忆的两侧回执（举证链）

记忆 `mem_0a250693`（根因 `INV_TAX_ID_MISSING`）由 `resolver` 在 TCK-131 上写入；随后被以下决策以 `triage` 身份检索命中并采用：

| decision_id | 工单 | 命中该卡 | 步数 | token |
|---|---|---|---|---|
| `dec_TCK-133_0` | TCK-133 | `mem_0a250693` | 4 | 834 |
| `dec_TCK-133_1` | TCK-133 | `mem_0a250693` | 4 | 847 |
| `dec_TCK-133_2` | TCK-133 | `mem_0a250693` | 4 | 847 |

对应 usage 记录（账本内，`decision_id` 可回查）：
- `dec_TCK-133_0` @ TCK-133
- `dec_TCK-131_1` @ TCK-131
- `dec_TCK-133_1` @ TCK-133
- `dec_TCK-131_2` @ TCK-131

## 复现

```
python scripts\run_experiment.py --runs 5        # 生成账本与 runs.csv
python scripts\shared_memory.py                 # 生成本表
python -m pytest -q tests\test_shared_memory.py # 断言共享证据自洽
```
