# 审计报告（Challenge 07）

本报告由 trace 数据自动生成，不手工排版。每条决策固定五个字段：谁收到什么、检索到什么、为什么这么判断、做了什么、代价与结果；表格部分给出可比对的结构化视图。

| 决策 id | 工单 | 类型 | 命中记忆 | token | 延迟(ms) | 审批 | 结果 |
|---|---|---|---|---|---|---|---|
| dec_TCK-101_0 | TCK-101 | 首次 | — | 783 | 280 | human-reviewer | 正确 |
| dec_TCK-102_0 | TCK-102 | 首次 | — | 880 | 280 | human-reviewer | 正确 |
| dec_TCK-103_0 | TCK-103 | 首次 | — | 895 | 280 | human-reviewer | 正确 |
| dec_TCK-106_0 | TCK-106 | 复用 | mem_e8f2da65 | 837 | 220 | none | 错误 |
| dec_TCK-110_0 | TCK-110 | 复用 | mem_1d64b0e6 | 828 | 220 | none | 正确 |
| dec_TCK-111_0 | TCK-111 | 复用 | mem_be93196b | 782 | 220 | none | 正确 |
| dec_TCK-112_0 | TCK-112 | 首次 | — | 957 | 280 | human-reviewer | 错误 |
| dec_TCK-118_0 | TCK-118 | 复用 | mem_0d152c62 | 826 | 220 | none | 错误 |
| dec_TCK-135_0 | TCK-135 | 升级 | — | 1,004 | 320 | human-reviewer | 正确 |
| dec_TCK-104_0 | TCK-104 | 首次 | — | 1,004 | 280 | human-reviewer | 正确 |

## trace 原始记录（节选一条完整决策）

```
decision_id = dec_TCK-101_0
conversation_create        triage     conv_79b3abcf                                         30.0ms      0tok
conversation_add_message   triage     conv_79b3abcf/user                                    40.0ms     51tok
conversation_add_message   triage     conv_79b3abcf/assistant                               40.0ms     18tok
conversation_add_message   resolver   conv_79b3abcf/assistant                               40.0ms     15tok
```

## 账本状态

| 指标 | 值 |
|---|---|
| 记忆总数 | 32 |
| 已批准 | 29 |
| 其中自动批准（mode=auto） | 0 |
| 待审 | 3 |
| 已冲销 | 0 |
| 记忆负债率 | 0.0938 |
| 被决策引用次数 | 196 |