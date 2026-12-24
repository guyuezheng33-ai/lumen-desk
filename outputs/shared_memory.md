# T1 证据：跨 agent 共享记忆（同一 memory_id 被另一个身份的决策复用）

数据源：`outputs/ledger_gate.json`（21 条记忆）+ `outputs/runs.csv`（540 条决策）+ `outputs/audit_report.md`（trace 节选）

> **非成绩**：本次是 `--mode mock --llm stub`（`live=false`）。这里证明的是「共享与复用确实发生了、可核对到 memory_id 与 decision_id」，不是模型效果分。

## 结论

1. 账本臂 21 条记忆里，**19 条被决策复用**，共 **151 次**命中。
2. 其中 **8 条记忆被「另一张工单」的决策复用**，合计 **75 次跨工单命中**——写入身份是 `resolver`，检索身份是 `triage`，所以跨工单即跨 agent。
3. 同一 conversation 内出现两个身份：`conv_af2859f0`（resolver, triage），共 1 条 trace 出现 ≥2 个身份（本节选只展开 1 条）。
4. 口径边界：同账号同 datapack 共享；不声称跨账号隔离（acl_verified=false）。

## 复用最多的记忆（前 10）

| memory_id | 根因 | 写入身份 | 来源工单 | 复用它的工单数 | 跨工单决策数 |
|---|---|---|---|---|---|
| `mem_2c56b877` | PAY_DUPLICATE_CHARGE | resolver | TCK-107 | 3 | 15 |
| `mem_cacf7edc` | INV_TAX_ID_MISSING | resolver | TCK-131 | 3 | 15 |
| `mem_6227e173` | REFUND_WINDOW_POLICY | resolver | TCK-121 | 2 | 10 |
| `mem_b10125ca` | EXPORT_ROW_LIMIT_SILENT | resolver | TCK-145 | 2 | 10 |
| `mem_bc8bc9f0` | PERM_ROLE_SYNC_DELAY | resolver | TCK-137 | 2 | 10 |
| `mem_0b02b85b` | INV_ROUNDING_DRIFT | resolver | TCK-132 | 1 | 5 |
| `mem_a5e6b47e` | SUB_RENEWAL_GRACE | resolver | TCK-125 | 1 | 5 |
| `mem_b19e93f2` | PAY_DUPLICATE_CHARGE | resolver | TCK-109 | 1 | 5 |

## 同一条记忆的两侧回执（举证链）

记忆 `mem_2c56b877`（根因 `PAY_DUPLICATE_CHARGE`）由 `resolver` 在 TCK-107 上写入；随后被以下决策以 `triage` 身份检索命中并采用：

| decision_id | 工单 | 命中该卡 | 步数 | token |
|---|---|---|---|---|
| `dec_TCK-110_0` | TCK-110 | `mem_2c56b877` | 4 | 1159 |
| `dec_TCK-112_0` | TCK-112 | `mem_2c56b877` | 4 | 1014 |
| `dec_TCK-128_0` | TCK-128 | `mem_2c56b877` | 4 | 1279 |

对应 usage 记录（账本内，`decision_id` 可回查）：
- `dec_TCK-110_0` @ TCK-110
- `dec_TCK-112_0` @ TCK-112
- `dec_TCK-128_0` @ TCK-128
- `dec_TCK-107_1` @ TCK-107

## 复现

```
python scripts\run_experiment.py --runs 5        # 生成账本与 runs.csv
python scripts\shared_memory.py                 # 生成本表
python -m pytest -q tests\test_shared_memory.py # 断言共享证据自洽
```
