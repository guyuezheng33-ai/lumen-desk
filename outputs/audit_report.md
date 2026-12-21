# 审计报告（Challenge 07）

本报告由 trace 数据自动生成，不手工排版。每条决策固定五个字段：谁收到什么、检索到什么、为什么这么判断、做了什么、代价与结果；表格部分给出可比对的结构化视图。

| 决策 id | 工单 | 类型 | 命中记忆 | token | 延迟(ms) | 审批 | 结果 |
|---|---|---|---|---|---|---|---|
| dec_TCK-101_0 | TCK-101 | 首次 | — | 783 | 280 | human-reviewer | 正确 |
| dec_TCK-102_0 | TCK-102 | 首次 | — | 880 | 280 | human-reviewer | 正确 |
| dec_TCK-104_0 | TCK-104 | 首次 | — | 944 | 280 | human-reviewer | 正确 |
| dec_TCK-106_0 | TCK-106 | 复用 | mem_7cc7507f | 834 | 220 | none | 错误 |
| dec_TCK-110_0 | TCK-110 | 复用 | mem_bcf0fe07 | 825 | 220 | none | 正确 |
| dec_TCK-111_0 | TCK-111 | 复用 | mem_e8b64fac | 782 | 220 | none | 正确 |
| dec_TCK-112_0 | TCK-112 | 首次 | — | 902 | 280 | human-reviewer | 错误 |
| dec_TCK-118_0 | TCK-118 | 复用 | mem_f5a29b4e | 820 | 220 | none | 错误 |
| dec_TCK-135_0 | TCK-135 | 升级 | — | 1,004 | 320 | human-reviewer | 正确 |
| dec_TCK-107_0 | TCK-107 | 首次 | — | 928 | 280 | human-reviewer | 正确 |

## trace 原始记录（节选一条完整决策）

```
decision_id = dec_TCK-101_0
conversation_create        triage     conv_7483241a                                         30.0ms      0tok
conversation_add_message   triage     conv_7483241a/user                                    40.0ms     51tok
conversation_add_message   triage     conv_7483241a/assistant                               40.0ms     18tok
conversation_add_message   resolver   conv_7483241a/assistant                               40.0ms     15tok
```

## 账本状态

| 指标 | 值 |
|---|---|
| 记忆总数 | 26 |
| 已批准 | 24 |
| 其中自动批准（mode=auto） | 0 |
| 待审 | 2 |
| 已冲销 | 0 |
| 记忆负债率 | 0.0769 |
| 被决策引用次数 | 146 |