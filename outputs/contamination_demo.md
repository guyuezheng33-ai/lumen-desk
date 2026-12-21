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
| 记忆总数 | 32 |
| 其中根因错误 | 3 |
| 已批准的错误记忆 | 1 |
| 记忆负债率 | 0.0938 |

冲销对象：`mem_edb3ad43`（工单 TCK-112，声称根因 PAY_CURRENCY_MISMATCH，真实根因 PAY_DUPLICATE_CHARGE）

```json
{
  "card_id": "mem_edb3ad43",
  "revoked_at": "2026-12-21T02:11:07+00:00",
  "reason": "根因判定错误，经审计发现",
  "contamination_radius": 4,
  "affected_decisions": [
    "dec_TCK-112_1",
    "dec_TCK-112_2",
    "dec_TCK-112_3",
    "dec_TCK-112_4"
  ],
  "affected_tickets": [
    "TCK-112"
  ]
}
```

这一步的意义：冲销不是删一行数据，而是能说出「这一条错了，连带影响 4 个历史决策，涉及工单 TCK-112」，并且这些决策可以被重新跑一遍。

## meko_auto

| 指标 | 值 |
|---|---|
| 记忆总数 | 32 |
| 其中根因错误 | 3 |
| 已批准的错误记忆 | 3 |
| 记忆负债率 | 0.0 |

冲销对象：`mem_5dca35f1`（工单 TCK-112，声称根因 PAY_CURRENCY_MISMATCH，真实根因 PAY_DUPLICATE_CHARGE）

```json
{
  "card_id": "mem_5dca35f1",
  "revoked_at": "2026-12-21T02:11:07+00:00",
  "reason": "根因判定错误，经审计发现",
  "contamination_radius": 4,
  "affected_decisions": [
    "dec_TCK-112_1",
    "dec_TCK-112_2",
    "dec_TCK-112_3",
    "dec_TCK-112_4"
  ],
  "affected_tickets": [
    "TCK-112"
  ]
}
```

这一步的意义：冲销不是删一行数据，而是能说出「这一条错了，连带影响 4 个历史决策，涉及工单 TCK-112」，并且这些决策可以被重新跑一遍。
