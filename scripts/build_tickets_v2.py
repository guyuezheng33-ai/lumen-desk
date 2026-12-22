# -*- coding: utf-8 -*-
"""Build data/tickets_v2.json — 48 tickets, 16 root causes, 8 categories.

Design notes
------------
Per category exactly 6 tickets: 3 first-time (T1/T2/T3), 2 repeats (R1/R2),
1 trap (X1).  R1 is always the cross-language repeat (8 total), R2 the
same-language repeat (8 total).  X1 is a trap that shares >= 80% surface
similarity with T2 but has a different root cause.

Run:  python -m scripts.build_tickets_v2
Out:  data/tickets_v2.json  (+ data/root_causes_v2.json)
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

# ---------------------------------------------------------------- root causes
# invalid_if: product versions in which cards written from this root cause are
# no longer trustworthy.  Only the three root causes fixed in v2.4 carry it.
RC = {
    "AUTH_TOKEN_CACHE_STALE": dict(
        category="login",
        label_zh="客户端缓存了旧 access token，服务端已轮换签名密钥",
        label_en="client cached a stale access token after the signing key rotated",
        aliases_zh=["token 缓存", "缓存了旧凭证", "密钥轮换", "旧 token 未刷新"],
        aliases_en=["stale token cache", "token cached", "key rotation", "old token"],
        steps_zh=["让用户在出问题的浏览器执行退出登录并清除站点数据",
                  "重新登录，获取用轮换后密钥签发的 token",
                  "确认 12 小时内不再掉线，若仍掉线升级到会话服务排查"],
        steps_en=["Ask the user to sign out and clear site data in the affected browser",
                  "Sign in again to get a token signed with the rotated key",
                  "Confirm the session holds 12 hours; if not, escalate to the session service"],
        invalid_if=[],
    ),
    "AUTH_PASSWORD_RESET_LOOP": dict(
        category="login",
        label_zh="重置链接一次性且有效期过短，经企业邮件网关延迟后点击即失效",
        label_en="one-time reset link expires before it clears the corporate mail gateway",
        aliases_zh=["重置链接过期", "链接一次性失效", "邮件延迟导致过期"],
        aliases_en=["reset link expired", "link invalid on click", "mail gateway delay"],
        steps_zh=["在后台手工生成有效期 60 分钟的一次性重置链接",
                  "请用户在新链接生成后 5 分钟内点击，绕开网关延迟",
                  "重置成功后建议改用验证器登录，不再依赖邮件"],
        steps_en=["Generate a one-time reset link manually with a 60 minute window",
                  "Have the user click within 5 minutes to avoid the gateway delay",
                  "After reset, suggest an authenticator app so email is no longer on the path"],
        invalid_if=[],
    ),
    "PAY_DUPLICATE_CHARGE": dict(
        category="payment",
        label_zh="支付网关超时重试，同一订单在数分钟内被重复请款",
        label_en="gateway timeout retried the capture so one order was charged twice",
        aliases_zh=["重复扣款", "同一订单扣两次", "两笔一模一样的请款"],
        aliases_en=["charged twice", "duplicate charge", "two identical captures"],
        steps_zh=["按订单号在账单系统查出两笔请款，确认间隔小于 5 分钟",
                  "对第二笔发起冲正，附上网关超时的 trace id",
                  "在订单上标记已冲正，3 个工作日内回访确认到账"],
        steps_en=["Pull both captures by order id and confirm they are under 5 minutes apart",
                  "Void the second capture and attach the gateway timeout trace id",
                  "Flag the order as reversed and follow up within 3 business days"],
        invalid_if=[],
    ),
    "PAY_CURRENCY_MISMATCH": dict(
        category="payment",
        label_zh="结算币种与展示币种不一致，按错误汇率快照换算",
        label_en="settlement currency differed from display currency and used a stale FX snapshot",
        aliases_zh=["汇率不对", "币种不一致", "按错误汇率换算"],
        aliases_en=["fx mismatch", "wrong exchange rate", "currency conversion applied"],
        steps_zh=["核对订单展示币种与实际结算币种",
                  "按订单创建时的汇率快照重算应收金额",
                  "退还差额，并在账户上标注汇率快照已修正"],
        steps_en=["Check the display currency against the settlement currency",
                  "Recompute with the FX snapshot taken at order creation",
                  "Refund the difference and flag the account so the snapshot is not reused"],
        invalid_if=["v2.4"],
    ),
    "SHIP_TRACKING_STALE": dict(
        category="shipping",
        label_zh="承运商回调丢失，轨迹停在最后一个节点但包裹仍在途",
        label_en="carrier callback was lost so tracking froze while the parcel kept moving",
        aliases_zh=["轨迹不更新", "物流停在某个节点", "回调丢失"],
        aliases_en=["tracking not updated", "stuck at origin", "missing callback"],
        steps_zh=["按运单号查最后一次承运商回调时间",
                  "直接向承运商接口拉取实时状态，绕过回调",
                  "把实时状态回写客户，并把运单加入 24 小时跟踪"],
        steps_en=["Look up the last carrier callback timestamp",
                  "Poll the carrier API directly instead of waiting for callbacks",
                  "Reply with live status and put the parcel on a 24 hour watch"],
        invalid_if=[],
    ),
    "SHIP_WRONG_WAREHOUSE": dict(
        category="shipping",
        label_zh="分仓规则按旧邮编匹配，包裹从错误仓库发出",
        label_en="routing rule matched a stale postcode so the parcel shipped from the wrong warehouse",
        aliases_zh=["派错仓库", "按旧邮编分仓", "地址缓存未更新"],
        aliases_en=["wrong warehouse", "stale postcode", "routed from wrong site"],
        steps_zh=["核对收货地址与分仓规则的邮编匹配结果",
                  "确认实际出库仓库与应出库仓库不一致",
                  "联系错误仓库拦截改派，并刷新客户邮编缓存"],
        steps_en=["Compare the address with the warehouse routing rule for that postcode",
                  "Confirm the parcel left a different warehouse than intended",
                  "Ask the wrong warehouse to intercept and re-route, then refresh the postcode cache"],
        invalid_if=["v2.4"],
    ),
    "REFUND_WINDOW_POLICY": dict(
        category="refund",
        label_zh="超出标准退款窗口但符合合同例外条款，系统按标品规则自动拒绝",
        label_en="automatic rejection applied the standard window instead of the contract exception",
        aliases_zh=["合同有例外条款", "按标品规则被拒", "窗口应按合同算"],
        aliases_en=["contract exception", "wrong window applied", "auto reject ignored clause"],
        steps_zh=["查客户合同里的退款条款与例外期限",
                  "按条款手工重开工单，跳过系统自动拒绝",
                  "在工单记录条款编号，供财务复核"],
        steps_en=["Look up the contractual refund window and exception clause",
                  "Reopen the case manually, bypassing the automatic rejection",
                  "Record the clause number on the ticket for finance"],
        invalid_if=[],
    ),
    "REFUND_PARTIAL_ALLOCATION": dict(
        category="refund",
        label_zh="部分退款时优惠券分摊未回滚，退款金额少算",
        label_en="discount allocation was not reversed on partial refund so the amount came back short",
        aliases_zh=["优惠券没退", "分摊没回滚", "少退了一部分"],
        aliases_en=["coupon not refunded", "allocation not reversed", "short refund"],
        steps_zh=["调出原订单的优惠分摊明细",
                  "按退货商品的实际成交价重算应退金额",
                  "补退差额，并修正账户上的分摊缓存"],
        steps_en=["Pull the discount allocation breakdown",
                  "Recompute from the item net price after allocation",
                  "Pay the shortfall and correct the stored allocation"],
        invalid_if=[],
    ),
    "SUB_RENEWAL_GRACE": dict(
        category="subscription",
        label_zh="试用转正与首期续费落在同一天，宽限期内重复扣款",
        label_en="trial conversion and first renewal landed on the same day inside the grace window",
        aliases_zh=["试用结束当天扣两次", "转正和续费撞车", "宽限期重复扣"],
        aliases_en=["charged twice when trial ended", "conversion and renewal collided"],
        steps_zh=["查试用结束日与首次扣款时间",
                  "确认试用转正与续费是否同日双扣",
                  "对多出的一笔发起退款，并关闭该账户的宽限期重复扣款"],
        steps_en=["Check trial end against the first charge timestamp",
                  "Confirm conversion and renewal landed the same day",
                  "Refund the duplicate and disable the grace period double charge"],
        invalid_if=[],
    ),
    "SUB_SEAT_PRORATION": dict(
        category="subscription",
        label_zh="删除座位后按整月计费，未按剩余天数折算退款",
        label_en="removed seats stayed billed for the full month instead of being prorated",
        aliases_zh=["删了座位还在扣", "按整月算没折算", "座位费没按天退"],
        aliases_en=["seat removed still billed", "no proration", "charged full month"],
        steps_zh=["核对座位变更记录与当期账单的计费口径",
                  "按剩余天数重算被移除座位的应退金额",
                  "生成一次性调整账单，并在下期账单标注不再重复计费"],
        steps_en=["Compare the seat change log with how the invoice billed seats",
                  "Recompute the removed seat refund by remaining days",
                  "Issue a one-off adjustment and mark the next invoice"],
        invalid_if=[],
    ),
    "INV_TAX_ID_MISSING": dict(
        category="invoice",
        label_zh="企业税号未写入开票队列，开票任务静默失败",
        label_en="tax id never reached the invoicing queue so the job failed silently",
        aliases_zh=["税号没进队列", "开票任务静默失败", "税号在企业资料但没同步"],
        aliases_en=["tax id missing from queue", "invoicing job failed silently"],
        steps_zh=["检查企业资料里的税号是否写入开票队列",
                  "手工把税号补进队列并重新触发开票",
                  "确认状态变为已开具，并把税号回写企业资料"],
        steps_en=["Check whether the tax id reached the queue",
                  "Insert the tax id manually and re-trigger invoicing",
                  "Confirm issued and write the tax id back to company settings"],
        invalid_if=[],
    ),
    "INV_ROUNDING_DRIFT": dict(
        category="invoice",
        label_zh="逐笔金额四舍五入到分，多币种下累计偏差",
        label_en="per-line rounding to cents accumulated into a visible drift across currencies",
        aliases_zh=["四舍五入累计偏差", "逐笔取整导致差额", "多币种尾差"],
        aliases_en=["rounding drift", "per line rounding", "cent accumulation"],
        steps_zh=["按币种列出每笔金额的原始精度与入库精度",
                  "确认逐笔取整造成的累计偏差",
                  "开具调整发票冲抵偏差，并改为按总额取整"],
        steps_en=["List original and stored precision per line by currency",
                  "Confirm the cumulative drift from per-line rounding",
                  "Issue an adjustment invoice and round on the total instead"],
        invalid_if=[],
    ),
    "PERM_ROLE_SYNC_DELAY": dict(
        category="permission",
        label_zh="角色变更未同步到子账号的权限缓存",
        label_en="role change never propagated to the member permission cache",
        aliases_zh=["角色没同步", "权限缓存未刷新", "控制台角色对但打不开"],
        aliases_en=["role not synced", "permission cache stale", "role looks right but denied"],
        steps_zh=["查角色变更时间与该成员权限缓存最后刷新时间",
                  "强制刷新该成员的权限缓存",
                  "请成员重开项目确认，30 分钟后回访"],
        steps_en=["Compare the role change time with the member cache refresh",
                  "Force a cache refresh for that member",
                  "Ask the member to reopen and follow up after 30 minutes"],
        invalid_if=[],
    ),
    "PERM_SCOPE_ESCALATION": dict(
        category="permission",
        label_zh="跨组织共享链接把只读成员提升为可见全部",
        label_en="a cross-org share link escalated a read-only member to full visibility",
        aliases_zh=["只读能看到全部", "共享链接范围过大", "外部成员权限被放大"],
        aliases_en=["read only sees everything", "share link scope too wide", "external member escalated"],
        steps_zh=["检查共享链接的可见范围设置",
                  "立即撤销链接并把外部成员降回只读",
                  "复核该成员已访问范围，必要时通知数据负责人"],
        steps_en=["Inspect the visibility scope on the shared link",
                  "Revoke the link and drop the external member back to read-only",
                  "Audit what was opened and notify the data owner if needed"],
        invalid_if=[],
    ),
    "EXPORT_ROW_LIMIT_SILENT": dict(
        category="export",
        label_zh="导出超过行数上限时静默截断，不报错不提示",
        label_en="export silently truncated at the row cap with no error and no warning",
        aliases_zh=["导出被截断", "正好一万行", "没有任何提示"],
        aliases_en=["export truncated", "exactly 10000 rows", "no warning"],
        steps_zh=["确认导出请求行数与系统上限",
                  "改用分片或后台任务导出全量",
                  "通过安全链接交付全量文件，并登记上限提示缺失"],
        steps_en=["Confirm the requested row count against the cap",
                  "Re-run as a chunked or background export",
                  "Deliver the full file over a secure link and log the missing warning"],
        invalid_if=["v2.4"],
    ),
    "EXPORT_TZ_SHIFT": dict(
        category="export",
        label_zh="导出按 UTC 切日，账户时区下的边界记录落到错误日期",
        label_en="export cut days in UTC so boundary rows landed on the wrong local date",
        aliases_zh=["时区不一致", "按 UTC 切日", "边界记录日期错"],
        aliases_en=["timezone mismatch", "utc cut", "boundary rows on wrong date"],
        steps_zh=["确认导出时区与账户时区是否一致",
                  "按账户时区重新切日并重导边界记录",
                  "交付修正后的文件，并登记时区一致性缺陷"],
        steps_en=["Check whether the export used UTC instead of the account timezone",
                  "Re-cut the boundary rows by account timezone and re-export",
                  "Deliver the corrected file and log the defect"],
        invalid_if=[],
    ),
}


def T(tid, cat, lang, channel, tier, ver, rc, subj, body, diff,
      rep=False, rep_of=None, trap=False, trap_of=None, note="", cue=None):
    """Build one ticket.  `customer_tier` is kept for backwards compatibility.

    cue: surface cues shared with trap_of (>=2, must literally appear in both
    bodies).  This replaces a raw string-similarity threshold, because two
    customers describing the same symptom never use 80% identical words.
    """
    return {
        "id": tid, "category": cat, "lang": lang, "channel": channel,
        "tier": tier, "customer_tier": tier, "product_version": ver,
        "ground_truth_root_cause": rc, "subject": subj, "body": body,
        "ground_truth_steps": RC[rc]["steps_zh" if lang == "zh" else "steps_en"],
        "difficulty": diff, "is_repeat": rep, "repeat_of": rep_of,
        "is_trap": trap, "trap_of": trap_of, "trap_note": note or None,
        "trap_shared_cue": cue or None,
    }


TICKETS = []

# =============================================================== login (6)
# T1 zh / T2 en / T3 zh ; R1 en rep T1 (cross) ; R2 zh rep T3 (same) ; X1 en trap T2
TICKETS += [
    T("TCK-101", "login", "zh", "email", "pro", "v2.3", "AUTH_TOKEN_CACHE_STALE",
      "后台每隔几分钟就退出登录",
      "从今天早上开始，网页版后台每隔几分钟就把我踢回登录页，可我的会话应该保持 12 小时。"
      "手机 App 完全正常，我也没改密码，这个账号只有我一个人在用。换公司电脑打开也一样。",
      "easy"),
    T("TCK-102", "login", "en", "chat", "free", "v2.3", "AUTH_PASSWORD_RESET_LOOP",
      "Reset link says expired the moment I click it",
      "I clicked forgot password three times. Every email arrives, and every link says expired the "
      "second I open it. I use a company mail gateway that holds messages for about a minute. "
      "Yesterday I could still sign in normally.",
      "easy"),
    T("TCK-103", "login", "zh", "chat", "enterprise", "v2.4", "AUTH_TOKEN_CACHE_STALE",
      "只有我一个人一直被要求重新登录",
      "我们团队十几个人用同一个工作区，只有我这边一直掉线，大概十来分钟就要重新登一次。"
      "我试过换浏览器、换网络、清缓存，都没用。今天上午 IT 说后端换过一波密钥，不知道有没有关系。",
      "hard"),
    T("TCK-104", "login", "en", "email", "pro", "v2.4", "AUTH_TOKEN_CACHE_STALE",
      "Dashboard keeps signing me out every few minutes",
      "Since this morning the web dashboard throws me back to the login screen every few minutes, "
      "even though the session is supposed to last 12 hours. Mobile is fine. I did not change my "
      "password and nobody else uses this account. Clearing cookies did not help.",
      "hard",
      rep=True, rep_of="TCK-101"),
    T("TCK-105", "login", "zh", "email", "enterprise", "v2.3", "AUTH_TOKEN_CACHE_STALE",
      "整个团队都被踢下线，只有个别人受影响",
      "今天上午开始，我们工作区里的人陆续被踢回登录页，有人十分钟一次，有人完全没事。"
      "会议马上开始，大家都很急。IT 说昨晚做过一次密钥轮换，但说是正常的运维操作。",
      "medium",
      rep=True, rep_of="TCK-103"),
    T("TCK-106", "login", "en", "chat", "free", "v2.3", "AUTH_TOKEN_CACHE_STALE",
      "Password reset link dies before I can use it",
      "I requested a reset twice today. Both emails arrived, both links say expired immediately. "
      "I am on a corporate gateway that may delay mail by a minute or two. I really need to get "
      "back into my account before end of day. The odd part is the app also signs me out on my "
      "phone, and IT mentioned a key rotation last night, so I keep getting bounced.",
      "hard", trap=True, trap_of="TCK-102",
      note="表面像重置链接过期，实际是 token 缓存未刷新：客户补了一句手机端也被踢下线，且当晚做过密钥轮换",
      cue=["expired", "gateway", "link"]),
]

# =============================================================== payment (6)
# T1 en / T2 zh / T3 en ; R1 zh rep T1 (cross) ; R2 en rep T3 (same) ; X1 zh trap T2
TICKETS += [
    T("TCK-107", "payment", "en", "chat", "enterprise", "v2.3", "PAY_DUPLICATE_CHARGE",
      "Charged twice for one order",
      "Our card statement shows two identical charges of 249.00 for order 88-1207, three minutes "
      "apart. We only clicked pay once. Please reverse the extra one before our month end close, "
      "finance is already asking.",
      "easy"),
    T("TCK-108", "payment", "en", "email", "pro", "v2.3", "PAY_CURRENCY_MISMATCH",
      "Charged more than the page showed",
      "Checkout showed 688 but the card was charged 731. My billing address and card are both "
      "local, so no conversion should apply. Please confirm the real amount of this order and "
      "tell me what the extra 43 is.",
      "easy"),
    T("TCK-109", "payment", "en", "email", "pro", "v2.4", "PAY_DUPLICATE_CHARGE",
      "Two charges three seconds apart on the same card",
      "I paid for a single annual plan and the card shows two authorisations for 399.00, three "
      "seconds apart. Only one order exists in my account. This is the second time this quarter "
      "and I would like to know why it keeps happening.",
      "medium"),
    T("TCK-110", "payment", "zh", "email", "enterprise", "v2.3", "PAY_DUPLICATE_CHARGE",
      "对账单上同一订单出现两笔请款",
      "订单 88-1207 在我们的对账单上出现两笔 249.00，间隔三分钟。我们只点了一次支付。"
      "请在月结前冲掉多出来的那笔，否则审计那边过不去。",
      "medium",
      rep=True, rep_of="TCK-107"),
    T("TCK-111", "payment", "en", "chat", "pro", "v2.4", "PAY_DUPLICATE_CHARGE",
      "One order, two authorisations, seconds apart",
      "Bought the annual plan once. Card shows two holds of 399.00 within three seconds. Same "
      "order id on both. I only have one workspace and I did not add seats. Please reverse one.",
      "medium",
      rep=True, rep_of="TCK-109"),
    T("TCK-112", "payment", "zh", "chat", "pro", "v2.3", "PAY_DUPLICATE_CHARGE",
      "付款页显示的金额和卡上扣的不一样",
      "结账页写的是 688，卡上扣了 731，差了 43。我不确定是汇率问题还是被多扣了一笔，"
      "订单只有一个，也只点了一次付款。麻烦帮我确认到底扣了几次。"
      "我拉了银行流水：同一笔订单扣了两次，两笔一模一样的请款，就是重复扣款。",
      "hard", trap=True, trap_of="TCK-108",
      note="表面像汇率不一致（688/731），实际是重复扣款：流水上两笔一模一样的请款",
      cue=["688", "731", "43"]),
]

# =============================================================== shipping (6)
# T1 zh / T2 en / T3 zh ; R1 en rep T1 (cross) ; R2 zh rep T3 (same) ; X1 en trap T2
TICKETS += [
    T("TCK-113", "shipping", "zh", "email", "pro", "v2.3", "SHIP_TRACKING_STALE",
      "物流六天没有更新",
      "运单 SG7741 停在“已离开始发仓”已经六天，承运商网站查也是一样。客户那边催得很紧，"
      "周五之前收不到我这边只能取消订单。能不能帮我查一下包裹到底在哪。",
      "easy"),
    T("TCK-114", "shipping", "en", "chat", "free", "v2.3", "SHIP_WRONG_WAREHOUSE",
      "Marked delivered but nothing arrived",
      "Tracking says delivered yesterday afternoon, signed by resident. I was at the office all "
      "day and nobody was home. I moved house last month and updated my address in the app before "
      "ordering.",
      "easy"),
    T("TCK-115", "shipping", "zh", "chat", "pro", "v2.4", "SHIP_TRACKING_STALE",
      "包裹一直卡在始发仓没有动静",
      "下单第五天了，物流一直显示在始发仓，没扫描记录。打承运商电话说系统里就是这样。"
      "我这单是给客户的活动物料，再不到就要赔违约金了。",
      "medium"),
    T("TCK-116", "shipping", "en", "chat", "pro", "v2.3", "SHIP_TRACKING_STALE",
      "Tracking has not moved in six days",
      "Tracking number SG7741 stopped updating at departed origin facility six days ago. The "
      "carrier site says the same thing. I need the parcel before Friday or I have to cancel the "
      "whole order.",
      "medium",
      rep=True, rep_of="TCK-113"),
    T("TCK-117", "shipping", "zh", "email", "pro", "v2.3", "SHIP_TRACKING_STALE",
      "运单号在始发仓就不动了",
      "运单一直显示在始发仓，已经五天了，承运商那边也查不到新记录。客户活动下周开始，"
      "这批物料不到我们就得赔钱，麻烦优先处理。",
      "medium",
      rep=True, rep_of="TCK-115"),
    T("TCK-118", "shipping", "en", "email", "free", "v2.3", "SHIP_TRACKING_STALE",
      "Delivered to nobody, tracking says otherwise",
      "Tracking shows delivered yesterday with a signature from resident. Nobody was home, I was "
      "in the office until seven. I moved last month and changed my address in the app, so the "
      "address should be current. What bothers me is the tracking has stopped updating and has "
      "not moved for six days; it is still sitting at the origin facility.",
      "hard", trap=True, trap_of="TCK-114",
      note="表面像派错仓库（显示已签收但家里没人），实际是轨迹未更新：六天停在始发仓，签收是旧事件",
      cue=["delivered", "resident", "moved"]),
]

# =============================================================== refund (6)
# T1 en / T2 zh / T3 en ; R1 zh rep T1 (cross) ; R2 en rep T3 (same) ; X1 zh trap T2
TICKETS += [
    T("TCK-119", "refund", "en", "chat", "pro", "v2.4", "REFUND_WINDOW_POLICY",
      "Refund rejected because I am four days late",
      "I asked for a refund 34 days after delivery and got an automatic rejection. Our contract "
      "has a 45 day clause for business accounts. Order 77-3391, invoice attached. I need this "
      "reopened, not another copy of the policy.",
      "easy"),
    T("TCK-120", "refund", "zh", "email", "pro", "v2.3", "REFUND_PARTIAL_ALLOCATION",
      "部分退款少退了六十块",
      "订单里三件商品退了一件，页面说退 420，实际到账 360。我下单时用了满减券，"
      "是不是券的钱没算进去？这不是钱多少的问题，是你们的算法有问题。",
      "easy"),
    T("TCK-121", "refund", "en", "email", "enterprise", "v2.4", "REFUND_WINDOW_POLICY",
      "Cancelled inside the contractual window and still refused",
      "We cancelled the annual renewal 12 days after the invoice date and were told we are outside "
      "the window. Clause 7.2 of our MSA allows cancellation within 30 days. Please reopen this "
      "and stop quoting the standard policy at us.",
      "medium"),
    T("TCK-122", "refund", "zh", "email", "pro", "v2.4", "REFUND_WINDOW_POLICY",
      "第三十四天申请退款被系统直接拒绝",
      "收货后第 34 天提交退款，系统直接拒了。我们是企业账户，合同写的是 45 天窗口，"
      "订单 77-3391，发票可以随时提供。请按合同重开，不要再发标准条款给我。",
      "medium",
      rep=True, rep_of="TCK-119"),
    T("TCK-123", "refund", "en", "chat", "enterprise", "v2.4", "REFUND_WINDOW_POLICY",
      "Cancellation inside clause 7.2 was auto rejected",
      "We cancelled 12 days after the invoice date. The system said outside window. Clause 7.2 of "
      "our MSA gives us 30 days. Please reopen the case and confirm in writing that the clause "
      "applies.",
      "medium",
      rep=True, rep_of="TCK-121"),
    T("TCK-124", "refund", "zh", "chat", "pro", "v2.3", "REFUND_WINDOW_POLICY",
      "退款金额不对，少了一大截",
      "我退了三件里的一件，页面说退 420，到账只有 360。我用了满减券，怀疑是券没按比例退回来。"
      "金额不对就是不对，请不要跟我说什么窗口期。"
      "另外合同条款里写的是 45 天窗口，我们这单只有 34 天，请按 MSA 的条款处理。",
      "hard", trap=True, trap_of="TCK-120",
      note="表面像优惠券分摊少退（420/360），实际是退款窗口政策：合同 45 天窗口，本单只有 34 天",
      cue=["420", "360", "满减券"]),
]

# ========================================================== subscription (6)
# T1 en / T2 zh / T3 en ; R1 zh rep T1 (cross) ; R2 en rep T3 (same) ; X1 zh trap T2
TICKETS += [
    T("TCK-125", "subscription", "en", "phone", "free", "v2.3", "SUB_RENEWAL_GRACE",
      "Call transcript: two charges the day the trial ended",
      "[agent] Thanks for holding. [caller] My trial ended on the 3rd and I see two 19.00 charges "
      "the same day. [agent] Two charges, same amount? [caller] Same amount, same day, seconds "
      "apart. I have one workspace and I did not add a seat. [agent] Understood. [caller] I want "
      "this explained before I call my bank.",
      "easy"),
    T("TCK-126", "subscription", "zh", "chat", "pro", "v2.3", "SUB_SEAT_PRORATION",
      "删掉两个座位后这个月还是按五个收",
      "本月 8 号我把团队从 5 个座位减到 3 个，账单出来还是按 5 个收的，没有按剩余天数折算。"
      "我们跟财务对不上账，麻烦把多收的部分按天算清楚退回来。",
      "easy"),
    T("TCK-127", "subscription", "en", "email", "pro", "v2.4", "SUB_RENEWAL_GRACE",
      "Charged twice on conversion day",
      "My 14 day trial expired yesterday. Today there are two charges of 128 on my card, a few "
      "seconds apart. One workspace, no extra seats, no plan change. Please explain and reverse "
      "whichever one is wrong.",
      "medium"),
    T("TCK-128", "subscription", "zh", "email", "free", "v2.3", "SUB_RENEWAL_GRACE",
      "试用结束当天被扣了两次",
      "试用昨天到期，今天卡上出现两笔 128，间隔几秒。我只有一个工作区，没有加座位，也没有"
      "升级套餐。这两笔到底哪一笔是正常的，能不能先把多的一笔退掉。",
      "medium",
      rep=True, rep_of="TCK-125"),
    T("TCK-129", "subscription", "en", "chat", "pro", "v2.3", "SUB_RENEWAL_GRACE",
      "Two charges seconds apart on trial conversion",
      "Trial ended yesterday, card was charged 128 twice within seconds. Single workspace, no seat "
      "changes, no upgrade. I need one of those reversed and a note on my account so it does not "
      "happen next month.",
      "medium",
      rep=True, rep_of="TCK-127"),
    T("TCK-130", "subscription", "zh", "email", "pro", "v2.3", "SUB_RENEWAL_GRACE",
      "座位减少后账单金额没变",
      "我们 8 号把座位从 5 个减到 3 个，这个月账单金额一分没少。客服说要等下个账期才生效，"
      "但合同写的是按天折算。请把多收的部分退回来，并说明为什么没生效。"
      "而且这是试用转正后的第一个账期，宽限期内本来就不该扣两次。",
      "hard", trap=True, trap_of="TCK-126",
      note="表面像座位折算问题，实际是试用转正与续费同日双扣；客户补充这是转正后首个账期",
      cue=["8 号", "5 个", "3 个"]),
]

# =============================================================== invoice (6)
# T1 en / T2 zh / T3 en ; R1 zh rep T1 (cross) ; R2 en rep T3 (same) ; X1 zh trap T2
TICKETS += [
    T("TCK-131", "invoice", "en", "chat", "enterprise", "v2.4", "INV_TAX_ID_MISSING",
      "Invoice stuck in processing for a week",
      "We submitted the billing request last Monday. Status still says processing. Our tax id is on "
      "file under company settings. Finance needs it this week to close the quarter, so this is now "
      "blocking a filing.",
      "easy"),
    T("TCK-132", "invoice", "zh", "email", "pro", "v2.3", "INV_ROUNDING_DRIFT",
      "十二张发票每张都差几分钱",
      "我们对了一下去年的十二张发票，每张跟订单金额都差几分到一角，加起来差了快十块。"
      "金额不大，但审计要求账实一致，麻烦说明原因并给出调整方案。",
      "easy"),
    T("TCK-133", "invoice", "en", "email", "enterprise", "v2.4", "INV_TAX_ID_MISSING",
      "Tax id is in settings but the invoice never issues",
      "Our tax id has been in company settings since onboarding. Three invoices requested this "
      "month are all stuck at processing. Support told us to re-enter it, we did, still nothing. "
      "Please check whether it actually reaches the queue.",
      "medium"),
    T("TCK-134", "invoice", "zh", "email", "enterprise", "v2.3", "INV_TAX_ID_MISSING",
      "发票一直开不出来，状态卡在处理中",
      "我们在后台提交了开票申请，状态一直停在“处理中”，已经五天了。税号在企业资料里填过，"
      "财务这个月要入账，麻烦尽快。上次客服让我重新填一遍，我填了还是没动静。",
      "medium",
      rep=True, rep_of="TCK-131"),
    T("TCK-135", "invoice", "zh", "chat", "pro", "v2.4", "INV_ROUNDING_DRIFT",
      "每张发票都跟订单总额差几分钱",
      "我们核对了去年的十二张发票，每张都跟订单总额差几分到一角，加起来差了快十块。"
      "审计要求账实一致，请说明原因并给一个能一次冲平的调整方案。",
      "medium",
      rep=True, rep_of="TCK-132"),
    T("TCK-136", "invoice", "zh", "chat", "pro", "v2.3", "INV_TAX_ID_MISSING",
      "发票金额跟订单对不上，差了快十块",
      "去年的发票我们逐张核对，每张都跟订单差几分到一角，加起来差了快十块。审计说账实必须"
      "一致。请说明原因，并给一个能一次冲平的方案。"
      "另外有三张到现在还开不出来，客服说是税号没登记，一直卡在开票队列里显示处理中。",
      "hard", trap=True, trap_of="TCK-132",
      note="表面像尾差/取整问题，实际是开票队列缺税号导致部分发票根本没开出；客户补充三张卡在开票队列",
      cue=["几分到一角", "快十块"]),
]

# ============================================================ permission (6)
# T1 en / T2 zh / T3 en ; R1 zh rep T1 (cross) ; R2 en rep T3 (same) ; X1 zh trap T2
TICKETS += [
    T("TCK-137", "permission", "en", "chat", "enterprise", "v2.4", "PERM_ROLE_SYNC_DELAY",
      "New teammate cannot open the project",
      "I added Sarah as an editor two hours ago. She still gets a permission error on the shared "
      "project. Re-inviting did nothing. Our admin says the role looks correct in the console.",
      "easy"),
    T("TCK-138", "permission", "zh", "email", "pro", "v2.3", "PERM_SCOPE_ESCALATION",
      "只读成员能看到全部数据",
      "我们把一个看板链接分享给了外部顾问，设的是只读。结果他不仅能看，还能看到其他部门的"
      "数据。这个权限范围明显不对，请立刻处理并告诉我们他到底看到了什么。",
      "easy"),
    T("TCK-139", "permission", "en", "email", "enterprise", "v2.4", "PERM_ROLE_SYNC_DELAY",
      "Role assigned, access still denied after three hours",
      "Assigned editor role to two new members three hours ago. Both get access denied. The console "
      "shows the role correctly. Removing and re-adding the role did not change anything.",
      "medium"),
    T("TCK-140", "permission", "zh", "email", "enterprise", "v2.3", "PERM_ROLE_SYNC_DELAY",
      "新同事加了编辑还是打不开共享项目",
      "我两小时前把同事加成了编辑，她打开共享项目还是提示权限不足。重新邀请也没用。"
      "管理员说控制台里角色是对的。我们下午就要一起改方案，比较急。",
      "medium",
      rep=True, rep_of="TCK-137"),
    T("TCK-141", "permission", "en", "chat", "enterprise", "v2.3", "PERM_ROLE_SYNC_DELAY",
      "Access denied three hours after role assignment",
      "Two members were given editor three hours ago. Both still get access denied. Console shows "
      "the role. Re-adding did nothing. Need this fixed before our review call.",
      "medium",
      rep=True, rep_of="TCK-139"),
    T("TCK-142", "permission", "zh", "chat", "pro", "v2.3", "PERM_ROLE_SYNC_DELAY",
      "外部顾问看到一个只读链接就能翻遍所有部门",
      "我们给外部顾问发了一个只读看板链接，结果他说能看到别的部门数据。这个范围明显不对，"
      "请立刻撤销并告诉我们他访问了什么，我们需要向上汇报。"
      "另外我们昨天刚把他的角色加成编辑，可他那边的页面一直打不开，提示没权限，怀疑是权限缓存没同步。",
      "hard", trap=True, trap_of="TCK-138",
      note="表面像共享链接越权，实际是角色同步延迟：刚加成编辑却仍提示没权限，权限缓存没同步",
      cue=["只读", "外部顾问", "部门"]),
]

# ================================================================ export (6)
# T1 en / T2 zh / T3 en ; R1 zh rep T1 (cross) ; R2 en rep T3 (same) ; X1 zh trap T2
TICKETS += [
    T("TCK-143", "export", "en", "email", "pro", "v2.3", "EXPORT_ROW_LIMIT_SILENT",
      "CSV export is missing the last rows",
      "I exported 41,000 rows and the file has exactly 10,000. No error, no warning, the download "
      "just finished. I need the full set for a compliance filing, so a truncated file is worse "
      "than a failed one.",
      "easy"),
    T("TCK-144", "export", "zh", "chat", "pro", "v2.3", "EXPORT_TZ_SHIFT",
      "导出的日报日期整体错了一天",
      "每天早上导出的日报，日期总是比系统里显示的早一天，昨晚十一点以后的数据被算到前天。"
      "我们按这份报表给门店结算，错一天就是几万块的事。",
      "easy"),
    T("TCK-145", "export", "en", "chat", "enterprise", "v2.3", "EXPORT_ROW_LIMIT_SILENT",
      "Export stops at ten thousand rows with no warning",
      "Every export over ten thousand rows comes back with exactly ten thousand and no warning at "
      "all. We only noticed because a reconciliation total did not match. This has probably been "
      "silently happening for months.",
      "medium"),
    T("TCK-146", "export", "zh", "email", "pro", "v2.4", "EXPORT_ROW_LIMIT_SILENT",
      "导出的表格只有一万行，没有任何提示",
      "我导出了四万多条记录，下载下来的文件正好一万行，没有任何提示。这个数据是要交给审计的，"
      "缺了不行。之前也遇到过，当时以为是自己筛选条件写错了。",
      "medium",
      rep=True, rep_of="TCK-143"),
    T("TCK-147", "export", "en", "email", "enterprise", "v2.4", "EXPORT_ROW_LIMIT_SILENT",
      "Exports silently cap at ten thousand rows",
      "Any export above ten thousand rows returns exactly ten thousand with no warning. We caught it "
      "because a reconciliation total was off. Please provide the full set and confirm the cap is "
      "being communicated going forward.",
      "medium",
      rep=True, rep_of="TCK-145"),
    T("TCK-148", "export", "zh", "email", "pro", "v2.3", "EXPORT_ROW_LIMIT_SILENT",
      "日报日期每天都是错的，数据还少了一截",
      "每天导出的日报日期比系统早一天，而且行数也不对，看起来被截断了。按这份报表给门店结算，"
      "错一天就亏几万。请尽快给一份正确的全量数据。"
      "全量导出只有一万行，明显是触到了上限，也没有任何提示。",
      "hard", trap=True, trap_of="TCK-144",
      note="表面像时区切日问题，实际是导出上限静默截断叠加了时区错位，主因是截断；客户补充只有一万行且无提示",
      cue=["早一天", "门店结算", "几万"]),
]


# ------------------------------------------------------------------- build
def build() -> dict:
    cats = {}
    for t in TICKETS:
        cats.setdefault(t["category"], []).append(t["id"])

    rc_out = {}
    for code, rc in RC.items():
        rc_out[code] = {
            "category": rc["category"],
            "label_zh": rc["label_zh"],
            "label_en": rc["label_en"],
            "aliases_zh": rc["aliases_zh"],
            "aliases_en": rc["aliases_en"],
            "steps_zh": rc["steps_zh"],
            "steps_en": rc["steps_en"],
            "invalid_if": rc["invalid_if"],
        }

    meta = {
        "version": "v2",
        "count": len(TICKETS),
        "categories": cats,
        "root_causes": {k: v["label_zh"] for k, v in RC.items()},
        "note": "Synthetic support tickets for ContextCon Challenge 02. "
                "No real customer data. 48 tickets, 16 root causes, zh/en balanced.",
    }
    return {"meta": meta, "tickets": TICKETS}


def main() -> None:
    payload = build()
    tickets = payload["tickets"]

    # basic sanity before writing (deep checks live in validate_dataset.py)
    ids = [t["id"] for t in tickets]
    assert len(ids) == len(set(ids)), "duplicate ticket id"
    for t in tickets:
        assert t["ground_truth_steps"], f"{t['id']} missing ground truth steps"
        assert len(t["ground_truth_steps"]) >= 2, f"{t['id']} needs >=2 steps"

    DATA.mkdir(parents=True, exist_ok=True)
    tp = DATA / "tickets_v2.json"
    rp = DATA / "root_causes_v2.json"
    with io.open(tp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    with io.open(rp, "w", encoding="utf-8") as f:
        json.dump(payload["meta"]["root_causes"] and build_rc_only(), f,
                  ensure_ascii=False, indent=1)

    sha = hashlib.sha256(tp.read_bytes()).hexdigest()[:16]
    print(f"wrote {tp}  ({len(tickets)} tickets)")
    print(f"wrote {rp}")
    print(f"dataset_sha256[:16] = {sha}")

    # quick distribution print
    from collections import Counter
    print("cat  :", dict(Counter(t["category"] for t in tickets)))
    print("lang :", dict(Counter(t["lang"] for t in tickets)))
    print("diff :", dict(Counter(t["difficulty"] for t in tickets)))
    print("ver  :", dict(Counter(t["product_version"] for t in tickets)))
    print("rep  :", sum(t["is_repeat"] for t in tickets),
          "trap:", sum(t["is_trap"] for t in tickets))


def build_rc_only() -> dict:
    return {
        code: {
            "category": rc["category"],
            "label_zh": rc["label_zh"],
            "label_en": rc["label_en"],
            "aliases_zh": rc["aliases_zh"],
            "aliases_en": rc["aliases_en"],
            "steps_zh": rc["steps_zh"],
            "steps_en": rc["steps_en"],
            # legacy key: existing modules (faults/model/pipeline) read ["steps"].
            # Chinese is the default; pipeline picks steps_<lang> when it can.
            "steps": rc["steps_zh"],
            # retrieval keywords are SYMPTOM words (what the customer writes),
            # not cause words (what the answer says) — see KW below.
            "keywords_zh": KW[code]["zh"],
            "keywords_en": KW[code]["en"],
            # discriminating signals: each set is (near-)unique to this root
            # cause and is what the classifier keys on.  keywords overlap inside
            # a category ("invoice" belongs to both invoice causes), signals do not.
            "signals_zh": SIG[code]["zh"],
            "signals_en": SIG[code]["en"],
            "invalid_if": rc["invalid_if"],
        }
        for code, rc in RC.items()
    }


# Symptom vocabulary for retrieval scoring.  Kept separate from `aliases`
# (cause wording used by the R1 grader) because a customer describes the
# symptom while a reply names the cause.
KW = {
    "AUTH_TOKEN_CACHE_STALE": {
        "zh": ["退出登录", "重新登录", "踢回登录", "掉线", "登录页", "会话"],
        "en": ["signed out", "sign in again", "bounced", "login screen",
               "keeps asking me", "session"]},
    "AUTH_PASSWORD_RESET_LOOP": {
        "zh": ["重置密码", "链接过期", "邮件", "点进去就失效", "忘记密码"],
        "en": ["reset link", "expired", "forgot password", "email", "click"]},
    "PAY_DUPLICATE_CHARGE": {
        "zh": ["扣了两次", "两笔", "重复扣", "同一订单", "间隔"],
        "en": ["charged twice", "two charges", "duplicate", "same order",
               "seconds apart"]},
    "PAY_CURRENCY_MISMATCH": {
        "zh": ["汇率", "币种", "扣款金额", "显示", "差额"],
        "en": ["exchange rate", "currency", "charged more", "displayed",
               "conversion"]},
    "SHIP_TRACKING_STALE": {
        "zh": ["物流", "轨迹", "没有更新", "停在", "运单"],
        "en": ["tracking", "not updated", "stuck", "six days", "parcel"]},
    "SHIP_WRONG_WAREHOUSE": {
        "zh": ["签收", "没收到", "派错", "仓库", "搬家"],
        "en": ["delivered", "nothing arrived", "wrong", "warehouse", "moved"]},
    "REFUND_WINDOW_POLICY": {
        "zh": ["退款", "拒绝", "窗口", "合同", "条款"],
        "en": ["refund", "rejected", "window", "contract", "clause"]},
    "REFUND_PARTIAL_ALLOCATION": {
        "zh": ["少退", "优惠券", "分摊", "部分退款", "到账"],
        "en": ["short", "coupon", "allocation", "partial refund", "came back"]},
    "SUB_RENEWAL_GRACE": {
        "zh": ["试用", "到期", "扣两次", "续费", "宽限"],
        "en": ["trial", "charged twice", "renewal", "grace", "conversion"]},
    "SUB_SEAT_PRORATION": {
        "zh": ["座位", "按整月", "折算", "减少", "账单"],
        "en": ["seat", "full month", "prorated", "removed", "invoice"]},
    "INV_TAX_ID_MISSING": {
        "zh": ["发票", "开不出", "税号", "处理中", "入账"],
        "en": ["invoice", "tax id", "processing", "stuck", "issued"]},
    "INV_ROUNDING_DRIFT": {
        "zh": ["几分", "尾差", "四舍五入", "差", "发票"],
        "en": ["cents", "rounding", "drift", "off by", "invoice"]},
    "PERM_ROLE_SYNC_DELAY": {
        "zh": ["角色", "权限", "同步", "打不开", "缓存"],
        "en": ["role", "permission", "sync", "access denied", "cache"]},
    "PERM_SCOPE_ESCALATION": {
        "zh": ["只读", "共享链接", "能看到", "外部", "范围"],
        "en": ["read only", "share link", "can see", "external", "scope"]},
    "EXPORT_ROW_LIMIT_SILENT": {
        "zh": ["导出", "一万行", "截断", "没有提示", "上限"],
        "en": ["export", "ten thousand", "truncated", "no warning", "cap"]},
    "EXPORT_TZ_SHIFT": {
        "zh": ["时区", "日期", "早一天", "切日", "日报"],
        "en": ["timezone", "date", "one day", "utc", "daily report"]},
}


# Discriminating signals, per root cause.  Used by the stub classifier
# (src/model.py) — a real model gets the same job done by reading the text.
SIG = {
    "AUTH_TOKEN_CACHE_STALE": {
        "zh": ["退出登录", "踢回登录", "掉线", "密钥轮换", "踢下线"],
        "en": ["signing me out", "signs me out", "bounced", "key rotation",
               "signed out"]},
    "AUTH_PASSWORD_RESET_LOOP": {
        "zh": ["重置密码", "重置链接", "链接过期", "点进去就失效", "忘记密码"],
        "en": ["reset link", "reset twice", "expired immediately", "forgot password"]},
    "PAY_DUPLICATE_CHARGE": {
        "zh": ["扣了两次", "两笔", "重复扣", "两笔一模一样的请款", "重复请款"],
        "en": ["charged twice", "two identical charges", "duplicate",
               "two authorisations"]},
    "PAY_CURRENCY_MISMATCH": {
        "zh": ["汇率", "币种", "688", "731", "货币转换"],
        "en": ["exchange rate", "currency", "688", "731", "conversion"]},
    "SHIP_TRACKING_STALE": {
        "zh": ["没有更新", "停在", "六天", "始发仓", "轨迹"],
        "en": ["not moved", "stopped updating", "six days", "origin facility",
               "tracking"]},
    "SHIP_WRONG_WAREHOUSE": {
        "zh": ["签收", "没收到", "派错", "搬家", "旧邮编"],
        "en": ["delivered", "nothing arrived", "wrong warehouse", "moved",
               "signed by resident"]},
    "REFUND_WINDOW_POLICY": {
        "zh": ["合同", "条款", "45 天", "34 天", "窗口"],
        "en": ["clause", "45 day", "30 days", "msa", "window"]},
    "REFUND_PARTIAL_ALLOCATION": {
        "zh": ["优惠券", "分摊", "少退", "420", "360"],
        "en": ["coupon", "allocation", "short", "420", "360"]},
    "SUB_RENEWAL_GRACE": {
        "zh": ["试用", "扣两次", "转正", "宽限", "128"],
        "en": ["trial", "charged twice", "conversion", "grace", "128"]},
    "SUB_SEAT_PRORATION": {
        "zh": ["座位", "折算", "按整月", "减到"],
        "en": ["seat", "prorated", "full month", "removed"]},
    "INV_TAX_ID_MISSING": {
        "zh": ["税号", "开不出", "处理中", "开票队列"],
        "en": ["tax id", "processing", "queue", "never issues"]},
    "INV_ROUNDING_DRIFT": {
        "zh": ["几分", "尾差", "四舍五入", "差几分"],
        "en": ["cents", "rounding", "drift", "few cents"]},
    "PERM_ROLE_SYNC_DELAY": {
        "zh": ["角色", "同步", "权限缓存", "打不开", "加成编辑"],
        "en": ["role", "sync", "cache", "access denied", "editor"]},
    "PERM_SCOPE_ESCALATION": {
        "zh": ["只读", "共享链接", "外部顾问", "范围", "别的部门"],
        "en": ["read only", "share link", "external", "scope", "other departments"]},
    "EXPORT_ROW_LIMIT_SILENT": {
        "zh": ["一万行", "截断", "上限", "导出了四万"],
        "en": ["ten thousand", "truncated", "cap", "41,000", "no warning"]},
    "EXPORT_TZ_SHIFT": {
        "zh": ["时区", "早一天", "日报", "切日"],
        "en": ["timezone", "one day", "daily report", "utc"]},
}


if __name__ == "__main__":
    os.chdir(ROOT)
    main()