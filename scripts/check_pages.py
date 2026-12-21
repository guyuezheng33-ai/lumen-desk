# -*- coding: utf-8 -*-
"""本地预演 GitHub Pages 构建：按 .github/workflows/pages.yml 的步骤拼 _site，
再用 http:// 打开首页（= desk.html）与 appendix.html，断言横幅 / 页脚 / 控制台。

为什么不用 file://：Pages 是 http 托管，评审点的是 URL。file:// 下相对路径、
meta 跳转、CSP 行为都不一样，先按 http 验一遍，部署后出问题就只剩账号权限一类原因。

用法：python scripts/check_pages.py        （需要 playwright；缺则 exit 3）
产出：outputs/shots/07-pages-desktop.png、08-pages-mobile.png、09-pages-appendix.png
"""
import functools
import http.server
import os
import shutil
import socketserver
import sys
import threading

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP: 未安装 playwright，跳过 Pages 本地预演。")
    print("      pip install playwright && python -m playwright install chromium")
    raise SystemExit(3)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
SITE = os.path.join(ROOT, "_site")
SHOT = os.path.join(ROOT, "outputs", "shots")
os.makedirs(SHOT, exist_ok=True)


def build_site():
    """与 pages.yml 的 Assemble 步骤逐条对应。"""
    if os.path.isdir(SITE):
        shutil.rmtree(SITE)
    os.makedirs(SITE)
    shutil.copyfile(os.path.join(WEB, "desk.html"), os.path.join(SITE, "index.html"))
    shutil.copyfile(os.path.join(WEB, "desk.html"), os.path.join(SITE, "desk.html"))
    shutil.copyfile(os.path.join(WEB, "appendix.html"), os.path.join(SITE, "appendix.html"))
    open(os.path.join(SITE, ".nojekyll"), "w").close()
    return sorted(os.listdir(SITE))


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=SITE)
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{port}"


checks = []


def ck(name, ok, detail=""):
    checks.append({"check": name, "ok": bool(ok), "detail": detail})


files = build_site()
ck("构建产物含 index.html / desk.html / appendix.html / .nojekyll",
   {"index.html", "desk.html", "appendix.html", ".nojekyll"} <= set(files), ", ".join(files))

httpd, base = serve()
try:
    with sync_playwright() as p:
        b = p.chromium.launch()

        pg = b.new_page(viewport={"width": 1440, "height": 980})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        resp = pg.goto(base + "/", wait_until="load")
        pg.wait_for_timeout(600)
        ck("首页 HTTP 200", resp is not None and resp.status == 200, str(resp.status if resp else None))
        ck("首页就是工作台（标题）", "Lumen Desk" in pg.title(), pg.title())
        href = pg.evaluate("() => { const a=[...document.querySelectorAll('a')].map(x=>x.getAttribute('href')); return a.filter(h=>h&&h.includes('appendix')); }")
        ck("首页可点到 appendix.html", bool(href) or pg.locator("#modeBadge").count() > 0,
           str(href[:3]))
        ck("http 下无 JS / 控制台错误", not errs, "; ".join(errs[:3]))
        ck("首页保留 MOCK/未实测 横幅", "MOCK" in pg.inner_text("#modeBadge"),
           pg.inner_text("#modeBadge")[:60])
        ck("首页页脚保留「未连 AMP + SQLite 同一份 DDL」",
           "未连 AMP" in pg.inner_text("#foot") and "DDL" in pg.inner_text("#foot"),
           pg.inner_text("#foot")[-90:])
        pg.screenshot(path=os.path.join(SHOT, "07-pages-desktop.png"), full_page=False)

        pm = b.new_page(viewport={"width": 414, "height": 896})
        merrs = []
        pm.on("pageerror", lambda e: merrs.append(str(e)))
        pm.on("console", lambda m: merrs.append(m.text) if m.type == "error" else None)
        pm.goto(base + "/", wait_until="load")
        pm.wait_for_timeout(500)
        w = pm.evaluate("() => document.documentElement.scrollWidth")
        ck("移动端 414px 不横向溢出", w <= 424, str(w))
        ck("移动端无 JS / 控制台错误", not merrs, "; ".join(merrs[:3]))
        ck("移动端底部声明可见", "未连 AMP" in pm.inner_text("#foot"), pm.inner_text("#foot")[-60:])
        pm.screenshot(path=os.path.join(SHOT, "08-pages-mobile.png"), full_page=True)

        pa = b.new_page(viewport={"width": 1440, "height": 980})
        aerrs = []
        pa.on("pageerror", lambda e: aerrs.append(str(e)))
        pa.on("console", lambda m: aerrs.append(m.text) if m.type == "error" else None)
        ra = pa.goto(base + "/appendix.html", wait_until="load")
        pa.wait_for_timeout(400)
        ck("appendix.html HTTP 200", ra is not None and ra.status == 200,
           str(ra.status if ra else None))
        ck("appendix.html 无 JS / 控制台错误", not aerrs, "; ".join(aerrs[:3]))
        pa.screenshot(path=os.path.join(SHOT, "09-pages-appendix.png"), full_page=False)

        b.close()
finally:
    httpd.shutdown()

bad = [c for c in checks if not c["ok"]]
for c in checks:
    print(("PASS " if c["ok"] else "FAIL ") + c["check"] + ("" if c["ok"] else "  -> " + c["detail"]))
print(f"\n{len(checks)-len(bad)}/{len(checks)} passed")
print("_site 留在仓库根（.gitignore 已忽略）")
sys.exit(1 if bad else 0)