# T1 证据：跨 agent 共享记忆（同一 memory_id 被另一个身份的决策复用）

数据源：`outputs/ledger_gate.json`（21 条记忆）+ `outputs/runs.csv`（540 条决策）+ `outputs/audit_report.md`（trace 节选）

> **非成绩**：本次是 `--mode mock --llm stub`（`live=false`）。这里证明的是「共享与复用确实发生了、可核对到 memory_id 与 decision_id」，不是模型效果分。

## 结论

1. 账本臂 21 条记忆里，**19 条被决策复用**，共 **151 次**命中。
2. 其中 **8 条记忆被「另一张工单」的决策复用**，合计 **75 次跨工单命中**——写入身份是 `resolver`，检索身份是 `triage`，所以跨工单即跨 agent。
3. 同一 conversation 内出现两个身份：`conv_d479d08e`（resolver, triage），共 1 条 trace 出现 ≥2 个身份（本节选只展开 1 条）。
4. 口径边界：同账号同 datapack 共享；不声称跨账号隔离（acl_verified=false）。

## 复用最多的记忆（前 10）

| memory_id | 根因 | 写入身份 | 来源工单 | 复用它的工单数 | 跨工单决策数 |
|---|---|---|---|---|---|
| `mem_425e188b` | INV_TAX_ID_MISSING | resolver | TCK-131 | 3 | 15 |
| `mem_ec2897da` | PAY_DUPLICATE_CHARGE | resolver | TCK-107 | 3 | 15 |
| `mem_4a8706b0` | EXPORT_ROW_LIMIT_SILENT | resolver | TCK-145 | 2 | 10 |
| `mem_672539e6` | REFUND_WINDOW_POLICY | resolver | TCK-121 | 2 | 10 |
| `mem_dfd5e746` | PERM_ROLE_SYNC_DELAY | resolver | TCK-137 | 2 | 10 |
| `mem_21ae28df` | PAY_DUPLICATE_CHARGE | resolver | TCK-109 | 1 | 5 |
| `mem_22090f75` | INV_ROUNDING_DRIFT | resolver | TCK-132 | 1 | 5 |
| `mem_aa7b07bf` | SUB_RENEWAL_GRACE | resolver | TCK-125 | 1 | 5 |

## 同一条记忆的两侧回执（举证链）

记忆 `mem_425e188b`（根因 `INV_TAX_ID_MISSING`）由 `resolver` 在 TCK-131 上写入；随后被以下决策以 `triage` 身份检索命中并采用：

| decision_id | 工单 | 命中该卡 | 步数 | token |
|---|---|---|---|---|
| `dec_TCK-133_0` | TCK-133 | `mem_425e188b` | 4 | 1339 |
| `dec_TCK-134_0` | TCK-134 | `mem_425e188b` | 5 | 1305 |
| `dec_TCK-136_0` | TCK-136 | `mem_425e188b` | 5 | 1211 |

对应 usage 记录（账本内，`decision_id` 可回查）：
- `dec_TCK-133_0` @ TCK-133
- `dec_TCK-134_0` @ TCK-134
- `dec_TCK-136_0` @ TCK-136
- `dec_TCK-131_1` @ TCK-131

## 复现

```
python scripts\run_experiment.py --runs 5        # 生成账本与 runs.csv
python scripts\shared_memory.py                 # 生成本表
python -m pytest -q tests\test_shared_memory.py # 断言共享证据自洽
```
