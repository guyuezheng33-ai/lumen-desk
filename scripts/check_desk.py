# -*- coding: utf-8 -*-
"""视觉与交互自检：用 playwright 打开 desk.html，截图并断言关键行为。

Ticket ids are read from the dataset / ledger at runtime — never hard-coded,
because the dataset is regenerated (v2 = 48 tickets).
"""
import json
import os
import sys

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # 没装 playwright：不算失败，但要明确告诉人怎么装
    print("SKIP: 未安装 playwright，跳过了页面行为自检（web/desk.html 本身已生成，可直接打开）。")
    print("      安装后重跑：pip install playwright && python -m playwright install chromium")
    raise SystemExit(3)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "file:///" + os.path.join(ROOT, "web", "desk.html").replace("\\", "/")
SHOT = os.path.join(ROOT, "outputs", "shots")
os.makedirs(SHOT, exist_ok=True)

with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
    TICKETS = json.load(f)["tickets"]

BY_ID = {t["id"]: t for t in TICKETS}
REPEAT_IDS = {t["id"] for t in TICKETS if t["is_repeat"]}
TRAP_IDS = {t["id"] for t in TICKETS if t["is_trap"]}
N_TRAP = len(TRAP_IDS)

# a ticket that owns a *proposed* card -> the composer must offer approve/reject
PROPOSED_TICKETS = set()
led_path = os.path.join(ROOT, "outputs", "ledger_gate.json")
if os.path.exists(led_path):
    with open(led_path, encoding="utf-8") as f:
        led = json.load(f)
    cards = led.get("cards", {})
    cards = cards.values() if isinstance(cards, dict) else cards
    for c in cards:
        tid = c.get("ticket_id")
        # a trap must never be offered for approval, even if a card is proposed
        if c.get("status") == "proposed" and tid not in TRAP_IDS:
            PROPOSED_TICKETS.add(tid)

checks = []


def ck(name, ok, detail=""):
    checks.append({"check": name, "ok": bool(ok), "detail": detail})


def pick(pred):
    return next((t["id"] for t in TICKETS if pred(t)), None)


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 980})
    errs = []
    cerrs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: cerrs.append(m.text) if m.type == "error" else None)
    pg.goto(URL)
    pg.wait_for_timeout(500)

    ck("无 JS 运行时错误", not errs, "; ".join(errs[:3]))
    ck("控制台无 error 级日志", not cerrs, "; ".join(cerrs[:3]))
    ck("KPI 四张", pg.locator(".kpi").count() == 4, str(pg.locator(".kpi").count()))

    # 首屏必须诚实标注数据来源：非实测就必须出现 MOCK
    run_meta_path = os.path.join(ROOT, "outputs", "run_meta.json")
    run_meta = {}
    if os.path.exists(run_meta_path):
        with open(run_meta_path, encoding="utf-8") as f:
            run_meta = json.load(f)
    measured = bool(run_meta.get("live")) and run_meta.get("mode") == "live"
    badge = pg.inner_text("#modeBadge")
    if measured:
        ck("横幅标注实测", "实测" in badge, badge[:80])
    else:
        ck("横幅标注 MOCK/未实测", "MOCK" in badge and "未实测" in badge, badge[:80])
    ck(f"收件箱 {len(TICKETS)} 张", pg.locator(".item").count() == len(TICKETS),
       str(pg.locator(".item").count()))

    foot = pg.inner_text("#foot")
    ck("页脚保留「未连 AMP + SQLite 跑同一份 DDL」声明",
       "未连 AMP" in foot and "SQLite" in foot and "DDL" in foot, foot[-120:])

    thead = pg.inner_text("#thead")
    sel = next((tid for tid in BY_ID if tid in thead), None)
    ck("默认落在重复单", sel in REPEAT_IDS, sel or "none")
    ck("首屏侧栏展示来源信息", "来源" in pg.inner_text("#side") or "谁写的" in pg.inner_text("#side"),
       pg.inner_text("#side").replace("\n", " ")[:60])
    pg.screenshot(path=os.path.join(SHOT, "01-default.png"), full_page=False)

    # 切专家视角
    pg.click("#rL2")
    pg.wait_for_timeout(150)
    ck("专家视角可切换", "专家" in pg.inner_text("#composer") or
       "转回一线" in pg.inner_text("#composer"), pg.inner_text("#composer")[:40])

    # 待批准的单：页面只对"自检通过"的单给出批准入口，所以要逐个试
    approvable = None
    for tid in sorted(PROPOSED_TICKETS):
        pg.click(f".item:has-text('{tid}')")
        pg.wait_for_timeout(180)
        if "批准这条经验入库" in pg.inner_text("#composer"):
            approvable = tid
            break
    ck(f"proposed 单可批准（{approvable or '无'}）", approvable is not None,
       f"proposed={sorted(PROPOSED_TICKETS)[:4]}")
    if approvable:
        pg.screenshot(path=os.path.join(SHOT, "02-expert-approve.png"))
        pg.click("text=批准这条经验入库")
        pg.wait_for_timeout(200)
        ck("批准后卡片转 approved", "已批准" in pg.inner_text("#side"),
           pg.inner_text("#side")[:80])

    # 未过自检的单不允许入库
    other_id = pick(lambda t: t["id"] not in PROPOSED_TICKETS and not t["is_trap"])
    if other_id:
        pg.click("#rL1")
        pg.click(f".item:has-text('{other_id}')")
        pg.wait_for_timeout(200)
        c = pg.inner_text("#composer")
        ck("未过自检的单不出现批准", "批准这条经验入库" not in c, c[:60])

    # 陷阱单
    trap_id = next(iter(TRAP_IDS))
    pg.click(f".item:has-text('{trap_id}')")
    pg.wait_for_timeout(200)
    note = pg.inner_text("#msgs")
    # 页面只说"没有套用"，不得把真实根因写出来（那等于把答案贴给用户）
    ck(f"陷阱单（{trap_id}）给出拦截提示且不泄漏根因",
       ("没有套用" in note or "证据不匹配" in note)
       and "根因不同" not in note and "不要套用" not in note, note[:80])
    pg.screenshot(path=os.path.join(SHOT, "03-trap.png"))

    # 来源抽屉：必须真的找到一个带来源链接的单再点开。
    # 旧写法放在 if 里，一旦这张单没命中记忆就"静默不跑"，用例数从 14 掉到 13 也看不出来。
    drawer = None
    for tid in list(REPEAT_IDS) + list(BY_ID):
        pg.click(f".item:has-text('{tid}')")
        pg.wait_for_timeout(120)
        if pg.locator("#side .src").count():
            drawer = tid
            break
    if drawer:
        pg.click("#side .src")
        pg.wait_for_timeout(200)
        d = pg.inner_text("#dbody")
        ck("来源抽屉含写入人与半径", "谁写的" in d and "影响半径" in d, d[:80])
        pg.screenshot(path=os.path.join(SHOT, "04-drawer.png"))
        pg.click(".close")
    else:
        ck("来源抽屉含写入人与半径", False, "没有任何一张单带来源链接按钮——抽屉检查根本没跑")

    # 筛选
    pg.click(".chip:has-text('陷阱')")
    pg.wait_for_timeout(200)
    ck("陷阱筛选生效", pg.locator(".item").count() == N_TRAP,
       str(pg.locator(".item").count()))
    pg.click(".chip:has-text('全部')")

    # 整页截图
    pg.screenshot(path=os.path.join(SHOT, "05-full.png"), full_page=True)

    # 移动端宽度
    pg2 = b.new_page(viewport={"width": 420, "height": 900})
    m_errs = []
    pg2.on("pageerror", lambda e: m_errs.append(str(e)))
    pg2.on("console", lambda m: m_errs.append(m.text) if m.type == "error" else None)
    pg2.goto(URL)
    pg2.wait_for_timeout(400)
    ck("窄屏无 JS 运行时错误", not m_errs, "; ".join(m_errs[:3]))
    ck("窄屏不横向溢出", pg2.evaluate("() => document.documentElement.scrollWidth <= 430"),
       str(pg2.evaluate("() => document.documentElement.scrollWidth")))
    ck("窄屏底部声明仍在", "未连 AMP" in pg2.inner_text("#foot"),
       pg2.inner_text("#foot")[-80:])
    pg2.screenshot(path=os.path.join(SHOT, "06-mobile.png"), full_page=True)
    b.close()

bad = [c for c in checks if not c["ok"]]
for c in checks:
    print(("PASS " if c["ok"] else "FAIL ") + c["check"] + ("" if c["ok"] else "  -> " + c["detail"]))
print(f"\n{len(checks)-len(bad)}/{len(checks)} passed")
sys.exit(1 if bad else 0)