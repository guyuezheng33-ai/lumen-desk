# 配对表（由 scripts/validate_dataset.py 生成）

- 工单总数：48
- 跨语言重复单：8
- v2.4 工单：17
- 陷阱对：8（判据：共享 ≥2 个表面线索，非字面相似度）

## 重复单配对

| 重复单 | 语言 | 来源单 | 来源语言 | 跨语言 | 同根因 |
|---|---|---|---|---|---|
| TCK-104 | en | TCK-101 | zh | 是 | 是 |
| TCK-105 | zh | TCK-103 | zh | 否 | 是 |
| TCK-110 | zh | TCK-107 | en | 是 | 是 |
| TCK-111 | en | TCK-109 | en | 否 | 是 |
| TCK-116 | en | TCK-113 | zh | 是 | 是 |
| TCK-117 | zh | TCK-115 | zh | 否 | 是 |
| TCK-122 | zh | TCK-119 | en | 是 | 是 |
| TCK-123 | en | TCK-121 | en | 否 | 是 |
| TCK-128 | zh | TCK-125 | en | 是 | 是 |
| TCK-129 | en | TCK-127 | en | 否 | 是 |
| TCK-134 | zh | TCK-131 | en | 是 | 是 |
| TCK-135 | zh | TCK-132 | zh | 否 | 是 |
| TCK-140 | zh | TCK-137 | en | 是 | 是 |
| TCK-141 | en | TCK-139 | en | 否 | 是 |
| TCK-146 | zh | TCK-143 | en | 是 | 是 |
| TCK-147 | en | TCK-145 | en | 否 | 是 |

## 陷阱对

| 陷阱单 | 表面症状来源 | 字面相似度(参考) | 共享线索 | 陷阱根因 | 来源根因 |
|---|---|---|---|---|---|
| TCK-106 | TCK-102 | 0.05 | expired、gateway、link | AUTH_TOKEN_CACHE_STALE | AUTH_PASSWORD_RESET_LOOP |
| TCK-112 | TCK-108 | 0.07 | 688、731、43 | PAY_DUPLICATE_CHARGE | PAY_CURRENCY_MISMATCH |
| TCK-118 | TCK-114 | 0.17 | delivered、resident、moved | SHIP_TRACKING_STALE | SHIP_WRONG_WAREHOUSE |
| TCK-124 | TCK-120 | 0.36 | 420、360、满减券 | REFUND_WINDOW_POLICY | REFUND_PARTIAL_ALLOCATION |
| TCK-130 | TCK-126 | 0.39 | 8 号、5 个、3 个 | SUB_RENEWAL_GRACE | SUB_SEAT_PRORATION |
| TCK-136 | TCK-132 | 0.49 | 几分到一角、快十块 | INV_TAX_ID_MISSING | INV_ROUNDING_DRIFT |
| TCK-142 | TCK-138 | 0.45 | 只读、外部顾问、部门 | PERM_ROLE_SYNC_DELAY | PERM_SCOPE_ESCALATION |
| TCK-148 | TCK-144 | 0.48 | 早一天、门店结算、几万 | EXPORT_ROW_LIMIT_SILENT | EXPORT_TZ_SHIFT |

## 分布

- 类别：export 6，invoice 6，login 6，payment 6，permission 6，refund 6，shipping 6，subscription 6
- 语言：en 24，zh 24
- 难度：easy 16，hard 10，medium 22
- 版本：v2.3 31，v2.4 17
- 渠道：chat 22，email 25，phone 1
- 层级：enterprise 15，free 6，pro 27