# -*- coding: utf-8 -*-
"""生成「Lumen Desk」——一个会交接、会互相学习的客服工作台（单文件 HTML）。

产品核心不是审计：首页是收件箱 + 对话 + 处置，审计只是每张工单右上角的一个「来源」小按钮。
数字全部来自 outputs/ 下的跑批产物；角色名、SLA、日期为演示合成（页脚有声明）。
"""
import csv
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ROOT_EN = {
    "AUTH_TOKEN_CACHE_STALE": [
        "Clear site storage (cookies + localStorage) in the browser",
        "Force re-issue the access token and confirm the 12-hour session window",
        "Add a token version check that silently refreshes on mismatch",
    ],
    "AUTH_PASSWORD_RESET_LOOP": [
        "Issue a fresh reset link outside the old one's 15-minute window",
        "Confirm the link is single-use and consumed on first load, not on API probe",
        "Whitelist the mail scanner's IP from consuming the token",
    ],
    "PAY_DUPLICATE_CHARGE": [
        "Void the duplicate authorization at the gateway, not the ledger",
        "Refund the second capture in full and issue a receipt for the reversal",
        "Add an idempotency key on retry so a timeout cannot capture twice",
    ],
    "PAY_CURRENCY_MISMATCH": [
        "Reprice the invoice in the settlement currency and re-render the PDF",
        "Backfill the FX rate used at capture time to keep the audit trail consistent",
        "Lock display currency to settlement currency for this account",
    ],
    "SHIP_TRACKING_STALE": [
        "Re-pull the carrier event feed and replay the missing callback",
        "Send the customer the last confirmed scan plus a new ETA",
        "Subscribe to the carrier's push webhook with a 6-hour staleness alert",
    ],
    "SHIP_WRONG_WAREHOUSE": [
        "Re-route the parcel from the correct warehouse and waive the return fee",
        "Refresh the postal-code to warehouse table for this region",
        "Add a pre-dispatch check that compares postal code against warehouse zone",
    ],
    "REFUND_WINDOW_POLICY": [
        "Apply the exception clause for verified service outages and approve manually",
        "Document the exception reason on the case before releasing funds",
        "Add the outage flag to the refund eligibility check",
    ],
    "REFUND_PARTIAL_ALLOCATION": [
        "Recompute the coupon allocation across the remaining line items",
        "Reverse the prorated coupon share together with the partial refund",
        "Store the allocation snapshot on the order so later refunds can reuse it",
    ],
    "SUB_RENEWAL_GRACE": [
        "Cancel the overlapping renewal charge and keep the trial conversion",
        "Align the grace window so trial end and renewal cannot land on one day",
        "Notify the customer 72 hours before the first real charge",
    ],
    "INV_TAX_ID_MISSING": [
        "Write the tax ID into the invoicing queue and re-issue the invoice",
        "Confirm the tax ID format against the local authority's checksum",
        "Add a pre-issue validation that blocks invoices without a valid tax ID",
    ],
    "PERM_ROLE_SYNC_DELAY": [
        "Force a role sync for the sub-account and confirm the cache is invalidated",
        "Shorten the propagation window and surface pending changes in the admin UI",
        "Add a consistency check that compares role state against the identity provider",
    ],
    "PERM_SCOPE_ESCALATION": [
        "Revoke the share link and re-issue it scoped to the intended audience",
        "Recompute visibility for everyone who opened the old link",
        "Default share links to viewer-only unless the owner explicitly widens them",
    ],
    "EXPORT_ROW_LIMIT_SILENT": [
        "Re-run the export with pagination instead of silent truncation",
        "Warn in the UI when the result set exceeds the cap, with a split-file option",
        "Log the truncation event so support can see it without a customer report",
    ],
}

EXPERTS = {
    "PAY_DUPLICATE_CHARGE": ("王敏", "L2 支付专家"),
    "PAY_CURRENCY_MISMATCH": ("王敏", "L2 支付专家"),
    "REFUND_PARTIAL_ALLOCATION": ("王敏", "L2 支付专家"),
    "REFUND_WINDOW_POLICY": ("王敏", "L2 支付专家"),
    "SUB_RENEWAL_GRACE": ("王敏", "L2 支付专家"),
    "INV_TAX_ID_MISSING": ("王敏", "L2 支付专家"),
    "SHIP_TRACKING_STALE": ("陈锐", "L2 物流专家"),
    "SHIP_WRONG_WAREHOUSE": ("陈锐", "L2 物流专家"),
    "AUTH_TOKEN_CACHE_STALE": ("李岚", "L2 账号专家"),
    "AUTH_PASSWORD_RESET_LOOP": ("李岚", "L2 账号专家"),
    "PERM_ROLE_SYNC_DELAY": ("李岚", "L2 账号专家"),
    "PERM_SCOPE_ESCALATION": ("李岚", "L2 账号专家"),
    "EXPORT_ROW_LIMIT_SILENT": ("李岚", "L2 平台专家"),
}


def _read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _reply(ticket, root, steps, lang):
    if lang == "zh":
        body = "；".join(f"{i+1}. {s}" for i, s in enumerate(steps))
        return (f"您好，我看完您这张单了。原因是我们这边：{root}。\n"
                f"接下来我会按这个顺序处理：{body}。\n"
                f"预计 2 小时内完成，处理完我再回来确认一次；期间不用重复发邮件。")
    body = "; ".join(f"{i+1}. {s}" for i, s in enumerate(ROOT_EN.get(root, steps)))
    return (f"Hi — I've read the whole thread. What's happening on our side: {root.lower().replace('_', ' ')}.\n"
            f"Here's what I'm doing now: {body}.\n"
            f"You should see it resolved within about 2 hours, and I'll come back to confirm. No need to resend.")


def build_payload():
    tickets = _read_json(os.path.join(ROOT, "data", "tickets.json"))["tickets"]
    tmap = {t["id"]: t for t in tickets}
    rows = _read_csv(os.path.join(ROOT, "outputs", "runs.csv"))
    led = _read_json(os.path.join(ROOT, "outputs", "ledger_gate.json"), {"cards": []})
    faults = _read_json(os.path.join(ROOT, "outputs", "faults.json"), [])
    board = _read_json(os.path.join(ROOT, "outputs", "leaderboard.json"), {"systems": []})
    run_meta = _read_json(os.path.join(ROOT, "outputs", "run_meta.json"), {})

    def agg(arm):
        by = {}
        for r in rows:
            if r["arm"] != arm:
                continue
            by.setdefault(r["ticket_id"], []).append(r)
        out = {}
        for tid, rs in by.items():
            out[tid] = {
                "steps": statistics.median(int(x["steps"]) for x in rs),
                "tok": statistics.median(float(x["tokens_total"]) for x in rs),
                "ok": rs[0]["root_correct"] == "1",
                "pred_root": rs[0].get("pred_root") or "",
                "coverage": float(rs[0].get("step_coverage") or 0),
                "reused": rs[0]["reused_memory"] or None,
                "escalated": rs[0]["escalated"] == "1",
                "written": rs[0]["memory_written"] or None,
                "mq": rs[0]["match_quality"] or "n/a",
            }
        return out

    gmap = agg("meko_gate")
    bmap = agg("baseline")
    gate_rows = [r for r in rows if r["arm"] == "meko_gate"]
    base_rows = [r for r in rows if r["arm"] == "baseline"]

    cards = []
    card_by_ticket = {}
    for c in led.get("cards", []):
        usage = [u["decision_id"] for u in c.get("usage", [])]
        item = {
            "id": c["id"], "t": c["ticket_id"], "root": c["root_cause"],
            "status": c["status"], "ver": c.get("product_version"),
            "by": c.get("agent"), "usage": usage, "n_usage": len(usage),
            "steps": c.get("steps", []),
            "quote": (c.get("evidence") or {}).get("quote", ""),
            "created": (c.get("created_at") or "")[:10],
            "expert": EXPERTS.get(c["root_cause"], ("专家", "L2"))[0],
            "expert_role": EXPERTS.get(c["root_cause"], ("专家", "L2"))[1],
        }
        cards.append(item)
        card_by_ticket[c["ticket_id"]] = item

    out_tickets = []
    for t in tickets:
        g = gmap.get(t["id"], {})
        b = bmap.get(t["id"], {})
        used = card_by_ticket.get(t["repeat_of"] or "") if t["is_repeat"] else None
        wrote = card_by_ticket.get(t["id"]) if not t["is_repeat"] else None
        root = t["ground_truth_root_cause"]
        pred = g.get("pred_root") or root
        steps = (_read_json_cached().get(pred) or {}).get("steps", [])
        out_tickets.append({
            "id": t["id"], "subj": t["subject"], "body": t["body"],
            "cat": t["category"], "lang": t["lang"], "ch": t["channel"],
            "tier": t["customer_tier"], "ver": t["product_version"],
            "trap": bool(t["is_trap"]), "rep": bool(t["is_repeat"]),
            "rep_of": t.get("repeat_of"), "trap_note": t.get("trap_note"),
            "reply": _reply(t, pred, steps, t["lang"]),
            "root": pred,
            "truth": root,
            "coverage": g.get("coverage") or 0,
            "steps": int(g.get("steps") or 0),
            "tok": int(g.get("tok") or 0),
            "base_steps": int(b.get("steps") or 0),
            "base_tok": int(b.get("tok") or 0),
            "ok": bool(g.get("ok")),
            "reused": g.get("reused"),
            "escalated": bool(g.get("escalated")),
            "written": g.get("written"),
            "mq": g.get("mq"),
            "card_id": (used or {}).get("id"),
            "card_from": (used or {}).get("t"),
            "card_expert": (used or {}).get("expert"),
            "card_ver": (used or {}).get("ver"),
            "card_status": (used or {}).get("status"),
            "card_usage": (used or {}).get("n_usage", 0),
            "wrote_id": (wrote or {}).get("id"),
            "wrote_status": (wrote or {}).get("status"),
            "wrote_usage": (wrote or {}).get("n_usage", 0),
        })

    total_first = [x for x in out_tickets if not x["rep"]]
    total_rep = [x for x in out_tickets if x["rep"]]
    fcr = (sum(1 for r in gate_rows if r["root_correct"] == "1" and r["escalated"] == "0")
           / max(1, len(gate_rows)))
    fcr_base = (sum(1 for r in base_rows if r["root_correct"] == "1" and r["escalated"] == "0")
                / max(1, len(base_rows)))
    # 与 README / metrics 的 headline 同口径：按决策取平均（不是中位数），
    # 否则页面上会出现第二个 ratio（中位数 6,144/824≈7.5×），和 5.82× 打架。
    tok_mean = sum(float(r["tokens_total"]) for r in gate_rows) / max(1, len(gate_rows))
    tok_base = sum(float(r["tokens_total"]) for r in base_rows) / max(1, len(base_rows))
    rep_rows = [r for r in gate_rows if r["is_repeat"] == "True"]
    reuse_rate = sum(1 for r in rep_rows if r["reused_memory"]) / max(1, len(rep_rows))
    false_reuse = (sum(1 for r in rep_rows if r["reused_memory"] and r["root_correct"] != "1")
                   / max(1, sum(1 for r in rep_rows if r["reused_memory"])))
    learn_from_expert = sum(1 for x in total_rep if x["card_expert"] and x["reused"])

    payload = {
        "kpi": [
            {"v": f"{fcr*100:.0f}%", "l": "一次解决率", "s": f"根因判定正确且未升级人工；无记忆系统是 {fcr_base*100:.0f}%", "c": "good"},
            {"v": f"{tok_base/tok_mean:.2f}×", "l": "每单 token 省下的倍数（按决策平均）",
             "s": f"每单 {tok_mean:,.0f} tokens，无记忆系统要 {tok_base:,.0f}", "c": "good"},
            {"v": f"{reuse_rate*100:.0f}%", "l": "重复进线被经验接住",
             "s": f"接住之后误用旧经验的比率 {false_reuse*100:.1f}%", "c": "good"},
            {"v": f"{learn_from_expert}/{len(total_rep)}", "l": "重复单直接由「专家经验」解决",
             "s": "一线没再升级，专家没有被打断", "c": "good"},
        ],
        "tickets": out_tickets,
        "cards": cards,
        "faults": [{"id": f["id"], "name": f["name"], "passed": f["passed"], "obs": f["observed"]} for f in faults],
        "board": [{"s": s["system"], "reuse": s["reuse_hit_rate"], "false": s["false_reuse_rate"],
                   "rad": s["contamination_radius"], "cost": s["cost_ratio"],
                   "ci": s.get("cost_ci") or [s["cost_ratio"], s["cost_ratio"]],
                   "q": s["detail"]["quality_0_2"]} for s in board.get("systems", [])],
        "meta": {"n_tickets": len(out_tickets), "n_cards": len(cards),
                 "n_first": len(total_first), "n_rep": len(total_rep),
                 "mode": run_meta.get("mode", "mock"),
                 "llm": run_meta.get("llm", "stub"),
                 "live": bool(run_meta.get("live", False)),
                 "cache": run_meta.get("cache", "off"),
                 "runs": run_meta.get("runs"),
                 # 页面上所有数字都来自这次跑批；只要不是"真 Meko + 真模型"，就必须标 MOCK
                 "measured": bool(run_meta.get("live", False)) and run_meta.get("mode") == "live",
                 },
    }
    return payload


_CACHE = {}


def _read_json_cached():
    if "rc" not in _CACHE:
        _CACHE["rc"] = _read_json(os.path.join(ROOT, "data", "root_causes.json"), {})
    return _CACHE["rc"]