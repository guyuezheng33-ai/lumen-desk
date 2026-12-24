# 审计报告（Challenge 07）

本报告由 trace 数据自动生成，不手工排版。每条决策固定五个字段：谁收到什么、检索到什么、为什么这么判断、做了什么、代价与结果；表格部分给出可比对的结构化视图。

| 决策 id | 工单 | 类型 | 命中记忆 | token | 延迟(ms) | 审批 | 结果 |
|---|---|---|---|---|---|---|---|
| dec_TCK-101_0 | TCK-101 | 首次 | — | 1,297 | 370 | human-reviewer | 正确 |
| dec_TCK-102_0 | TCK-102 | 首次 | — | 1,251 | 370 | human-reviewer | 正确 |
| dec_TCK-104_0 | TCK-104 | 首次 | — | 1,308 | 370 | human-reviewer | 正确 |
| dec_TCK-110_0 | TCK-110 | 复用 | mem_09ba7ccc | 1,159 | 220 | none | 正确 |
| dec_TCK-111_0 | TCK-111 | 复用 | mem_1c939909 | 1,299 | 220 | none | 正确 |
| dec_TCK-112_0 | TCK-112 | 复用 | mem_09ba7ccc | 1,014 | 220 | none | 正确 |
| dec_TCK-106_0 | TCK-106 | 首次 | — | 1,420 | 370 | human-reviewer | 正确 |
| dec_TCK-118_0 | TCK-118 | 首次 | — | 1,390 | 370 | human-reviewer | 正确 |
| dec_TCK-107_0 | TCK-107 | 首次 | — | 1,269 | 370 | human-reviewer | 正确 |
| dec_TCK-108_0 | TCK-108 | 首次 | — | 1,247 | 320 | human-reviewer | 错误 |

## trace 原始记录（节选一条完整决策）

```
decision_id = dec_TCK-101_0
conversation_create        triage     conv_d824b6bd                                         30.0ms      0tok
conversation_add_message   triage     conv_d824b6bd/user                                    40.0ms     51tok
conversation_add_message   triage     conv_d824b6bd/assistant                               40.0ms     18tok
conversation_add_message   resolver   conv_d824b6bd/assistant                               40.0ms     15tok
```

## 账本状态

| 指标 | 值 |
|---|---|
| 记忆总数 | 21 |
| 已批准 | 20 |
| 其中自动批准（mode=auto） | 0 |
| 待审 | 1 |
| 已冲销 | 0 |
| 记忆负债率 | 0.0476 |
| 被决策引用次数 | 151 |