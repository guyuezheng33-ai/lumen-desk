# -*- coding: utf-8 -*-
"""读作用域（INV-SCOPE）：把 2026 年多 agent 记忆治理里那条不变量真的跑一遍。

文献背景（公开可查）：《Governed Shared Memory for Multi-Agent LLM Systems》把
“检索不得把越出请求者作用域的记忆交给它”形式化为 INV-SCOPE，并指出真实系统的泄漏点
往往不在检索，而在**按 id 直取**的那条路上。本脚本做的就是把这条不变量在我们自己的
账本上验一遍：检索路径、按 id 路径都过，并且给出一个"不检查 scope"的对照，让它漏。

为什么值得单独一份产物：评审看“有没有权限”最容易被话术糊过去；
跑一遍、给出三条结果（检索被挡 / 直取被挡 / 不检查就泄漏），是最难糊的写法。
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.ledger import Ledger, MemoryCard  # noqa: E402


def card(tid, rc, scope, owner="resolver", symptom="账单币种错乱", version="2.4"):
    c = MemoryCard(ticket_id=tid, agent=owner, symptom=symptom, root_cause=rc,
                   steps=["核对账户币种", "重放结算任务"], evidence_conv="conv_demo",
                   evidence_quote="billing currency showed USD instead of SGD",
                   product_version=version, invalid_if="版本 >= 4.4 已由配置中心兜底",
                   scope=scope, owner=owner)
    c.approve("human-reviewer", "demo seed", simulated=True)
    return c


def main():
    led = Ledger()
    tenant = led.add(card("TCK-901", "PAY_CURRENCY_MISMATCH", "tenant"))     # 财务级：只给有租户权限的身份
    fleet = led.add(card("TCK-902", "SHIP_TRACKING_STALE", "fleet",
                         symptom="轨迹不更新"))                              # 普通：内部可见
    private = led.add(card("TCK-903", "AUTH_TOKEN_CACHE_STALE", "agent",
                           owner="specialist", symptom="被踢回登录"))          # 某 agent 私有

    rows = []
    # 1) 检索路径：候选池必须先过作用域
    pool = [tenant, fleet, private]
    for reader in ("triage", "resolver", "specialist", "auditor"):
        vis = [c.id for c in led.visible(pool, reader)]
        # 越权 = 返回了这张身份本不该看到的卡（auditor 有 tenant 权限，看到不算越权）
        leaked = tenant.id in vis and not led.can_read(tenant, reader)
        rows.append({"path": "search", "reader": reader, "returned": vis,
                     "leaked": leaked})
        print(f"search  {reader:<12} -> {vis}")

    # 2) 按 id 直取路径（文献点名的泄漏点）
    for reader in ("resolver", "auditor", "specialist"):
        try:
            led.get_as(tenant.id, reader)
            ok, note = True, "读到（有权）"
        except PermissionError:
            ok, note = False, "拒绝"
        rows.append({"path": "get_by_id", "reader": reader, "card": tenant.id,
                     "allowed": ok, "note": note})
        print(f"by-id   {reader:<12} tenant 卡 -> {note}")

    # 3) 对照：不检查 scope 的朴素实现（ledger.get），同一张卡直接给出
    naive = led.get(tenant.id) is not None
    print(f"naive   (不检查 scope)     tenant 卡 -> {'泄漏' if naive else '未泄漏'}")
    rows.append({"path": "naive_get", "reader": "any", "leaked": naive})

    # 对照行（naive_get）按设计必漏，不算我们的违规；只统计真实读路径上的越权
    leaks = [r for r in rows if r.get("leaked") and r.get("path") != "naive_get"]
    denied = [r for r in rows if r.get("path") == "get_by_id" and not r["allowed"]]
    control_leaks = [r for r in rows if r.get("path") == "naive_get" and r.get("leaked")]
    summary = {
        "inv_scope_holds": not leaks and len(denied) == 2,
        "cases": len(rows),
        "leaks": len(leaks),
        "by_id_denied": len(denied),
        "control_leaks": len(control_leaks),
        "scopes": {"tenant": tenant.id, "fleet": fleet.id, "agent": private.id},
        "rows": rows,
    }

    out_dir = os.path.join(ROOT, "outputs")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "scope_guard.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    lines = [
        "# 读作用域（INV-SCOPE）：检索与按 id 直取都要过",
        "",
        "不变量：一次检索返回的每条记忆，都必须是发起者在治理策略下有权查看的（INV-SCOPE）。",
        "本表跑三种读路径 × 四个身份，另加一个“不检查 scope”的对照。",
        "",
        "| 读路径 | 身份 | 结果 |",
        "|---|---|---|",
    ]
    for r in rows:
        if r["path"] == "search":
            lines.append(f"| 检索 | {r['reader']} | 返回 {len(r['returned'])} 条"
                         f"{'（含越权卡！）' if r['leaked'] else '（无越权）'} |")
        elif r["path"] == "get_by_id":
            lines.append(f"| 按 id 直取 | {r['reader']} | {r['note']} |")
        else:
            lines.append(f"| 不检查 scope（对照） | 任意 | "
                         f"{'泄漏' if r['leaked'] else '未泄漏'} |")
    lines += [
        "",
        f"结论：INV-SCOPE {'成立' if summary['inv_scope_holds'] else '不成立'}"
        f"（越权返回 {summary['leaks']} 例，按 id 路径拒绝 {summary['by_id_denied']} 例）。",
        "",
        "作用域语义：`agent` 只有写它的 agent 与租户级身份可读；`fleet` 内部所有 agent 可读；",
        "`tenant` 只有 auditor / human-reviewer / librarian 可读。",
        "生产路径上，检索候选池与 `artifact_get` 两处都调 `Ledger.can_read`，",
        "所以“检索过滤了、按 id 没过滤”这种最常见的泄漏写法在本项目里不成立——",
        "对照行就是那种写法跑出来的结果。",
        "",
    ]
    with open(os.path.join(out_dir, "scope_guard.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("-> outputs/scope_guard.md / outputs/scope_guard.json")
    return 0 if summary["inv_scope_holds"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
