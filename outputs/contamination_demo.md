# 冲销演示：错误记忆的污染半径

## baseline

| 指标 | 值 |
|---|---|
| 记忆总数 | 0 |
| 其中根因错误 | 0 |
| 已批准的错误记忆 | 0 |
| 记忆负债率 | 0.0 |

本臂没有产生错误记忆，无需冲销。

## meko_gate

| 指标 | 值 |
|---|---|
| 记忆总数 | 21 |
| 其中根因错误 | 1 |
| 已批准的错误记忆 | 0 |
| 记忆负债率 | 0.0476 |

冲销对象：`mem_e222a581`（工单 TCK-108，声称根因 SUB_RENEWAL_GRACE，真实根因 PAY_CURRENCY_MISMATCH）

```json
{
  "card_id": "mem_e222a581",
  "revoked_at": "2026-12-24T16:12:46+00:00",
  "reason": "根因判定错误，经审计发现",
  "contamination_radius": 0,
  "affected_decisions": [],
  "affected_tickets": []
}
```

这一步的意义：冲销不是删一行数据，而是能说出「这一条错了，连带影响 0 个历史决策，涉及工单 无」，并且这些决策可以被重新跑一遍。

## meko_auto

| 指标 | 值 |
|---|---|
| 记忆总数 | 21 |
| 其中根因错误 | 1 |
| 已批准的错误记忆 | 1 |
| 记忆负债率 | 0.0 |

冲销对象：`mem_03c8b4d2`（工单 TCK-108，声称根因 SUB_RENEWAL_GRACE，真实根因 PAY_CURRENCY_MISMATCH）

```json
{
  "card_id": "mem_03c8b4d2",
  "revoked_at": "2026-12-24T16:12:46+00:00",
  "reason": "根因判定错误，经审计发现",
  "contamination_radius": 5,
  "affected_decisions": [
    "dec_TCK-130_0",
    "dec_TCK-130_1",
    "dec_TCK-130_2",
    "dec_TCK-130_3",
    "dec_TCK-130_4"
  ],
  "affected_tickets": [
    "TCK-130"
  ]
}
```

这一步的意义：冲销不是删一行数据，而是能说出「这一条错了，连带影响 5 个历史决策，涉及工单 TCK-130」，并且这些决策可以被重新跑一遍。
