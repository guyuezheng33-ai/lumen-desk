# 值班简令（由已批准记忆压缩而成）

- 预算：320 token
- 实际：**286 token**
- 收入根因：4 类 / 覆盖 5 张已批准卡
- 预算外未收入：REFUND_WINDOW_POLICY, INV_ROUNDING_DRIFT, SUB_RENEWAL_GRACE, AUTH_TOKEN_CACHE_STALE, SHIP_TRACKING_STALE, AUTH_PASSWORD_RESET_LOOP, EXPORT_TZ_SHIFT, PERM_SCOPE_ESCALATION, REFUND_PARTIAL_ALLOCATION, SHIP_WRONG_WAREHOUSE, SUB_SEAT_PRORATION

```
【值班简令】下面是本台已批准的历史处置，按出现频次排序；命中同一根因可直接照做，但版本超出区间要复核。
- PAY_DUPLICATE_CHARGE（2 卡/4 次复用，v2.3–v2.4） 症状：Charged twice for one order / Our card sta… 处置：按订单号在账单系统查出两笔请款，确认间隔小于 5 分钟；对第二笔发起冲正，附上网关超时的 trace id；在订单上标记已冲正，3 个工作日内回访确认到账
- INV_TAX_ID_MISSING（1 卡/3 次复用，v2.4） 症状：Invoice stuck in processing for a week / W… 处置：检查企业资料里的税号是否写入开票队列；手工把税号补进队列并重新触发开票；确认状态变为已开具，并把税号回写企业资料
- EXPORT_ROW_LIMIT_SILENT（1 卡/2 次复用，v2.3） 症状：Export stops at ten thousand rows with no … 处置：确认导出请求行数与系统上限；改用分片或后台任务导出全量；通过安全链接交付全量文件，并登记上限提示缺失
- PERM_ROLE_SYNC_DELAY（1 卡/2 次复用，v2.4） 症状：New teammate cannot open the project / I a… 处置：查角色变更时间与该成员权限缓存最后刷新时间；强制刷新该成员的权限缓存；请成员重开项目确认，30 分钟后回访
```
