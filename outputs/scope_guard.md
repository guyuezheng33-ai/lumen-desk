# 读作用域（INV-SCOPE）：检索与按 id 直取都要过

不变量：一次检索返回的每条记忆，都必须是发起者在治理策略下有权查看的（INV-SCOPE）。
本表跑三种读路径 × 四个身份，另加一个“不检查 scope”的对照。

| 读路径 | 身份 | 结果 |
|---|---|---|
| 检索 | triage | 返回 1 条（无越权） |
| 检索 | resolver | 返回 1 条（无越权） |
| 检索 | specialist | 返回 2 条（无越权） |
| 检索 | auditor | 返回 3 条（无越权） |
| 按 id 直取 | resolver | 拒绝 |
| 按 id 直取 | auditor | 读到（有权） |
| 按 id 直取 | specialist | 拒绝 |
| 不检查 scope（对照） | 任意 | 泄漏 |

结论：INV-SCOPE 成立（越权返回 0 例，按 id 路径拒绝 2 例）。

作用域语义：`agent` 只有写它的 agent 与租户级身份可读；`fleet` 内部所有 agent 可读；
`tenant` 只有 auditor / human-reviewer / librarian 可读。
生产路径上，检索候选池与 `artifact_get` 两处都调 `Ledger.can_read`，
所以“检索过滤了、按 id 没过滤”这种最常见的泄漏写法在本项目里不成立——
对照行就是那种写法跑出来的结果。
