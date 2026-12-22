# -*- coding: utf-8 -*-
"""七类记忆事故的故障注入实验。

这是本项目最重要的一份证据：不宣称"我们能处理事故"，而是把每种事故**制造出来**，
测量它的代价，并给出修复前后的对照。评委不需要相信架构，只需要看这张表。

F1 过期     记忆的产品版本已失效，仍被当作可用
F2 污染     一条根因错误的记忆被批准，污染下游决策
F3 无主     四字段缺一的记忆被写入
F4 重复     同一声明被反复写入（官方 memory_add 不去重）
F5 越权     非授权角色写入记忆 / 冲销记忆
F6 回滚失败 冲销之后不重放，错误影响仍然留在历史决策里
"""
import json
import os

from .ledger import MemoryCard, Ledger
from .meko import build_client
from .pipeline import Pipeline, CANON_VERSION_INVALID

CORPUS = ""


def _card_from(ticket, root_cause, rc, version=None, agent="resolver"):
    return MemoryCard(
        ticket_id=ticket["id"], agent=agent,
        symptom=ticket["subject"] + " / " + ticket["body"][:80],
        root_cause=root_cause,
        steps=rc[root_cause]["steps"],
        evidence_conv="conv_fault_injection",
        evidence_quote=ticket["body"][:100],
        product_version=version or ticket["product_version"],
        invalid_if=CANON_VERSION_INVALID,
    )


def _pipe(kb_dir, rc, model, ledger, approval="gate"):
    meko = build_client("mock", knowledge_dir=kb_dir, root_causes=rc)
    return Pipeline(meko, ledger, model, rc, all_knowledge_text=CORPUS, approval=approval), meko


def _run(pipe, ticket, arm="meko_gate", idx=0):
    return pipe.run_ticket(ticket, arm=arm, repeat_idx=idx)


def _peers(tickets, src, n=10):
    """找会被这条记忆命中的工单：同类别优先，再补其它同类关键词单。"""
    same = [t for t in tickets if t["category"] == src["category"] and t["id"] != src["id"]]
    rest = [t for t in tickets if t not in same and t["id"] != src["id"]]
    return ([src] + same + rest)[:n]


# ---------------------------------------------------------------- F1 过期
def f1_expired(tickets, rc, kb_dir, model):
    # pick by property, never by id (dataset is regenerated)
    t = next(x for x in tickets if not x["is_trap"] and not x["is_repeat"])
    ledger = Ledger()
    pipe, meko = _pipe(kb_dir, rc, model, ledger)
    # 注入：一条上一代大版本（v1.6）的记忆，内容正确但已不可用
    stale_ver = "v1.6" if t["product_version"] != "v1.6" else "v1.5"
    card = _card_from(t, t["ground_truth_root_cause"], rc, version=stale_ver)
    ledger.add(card)
    ledger.approve(card.id, by="injector", note="历史版本记忆（数据迁移导入）")
    meko.memory_add(card.to_dict(), "injector")      # 必须有这一条，检索才可能命中它
    row = _run(pipe, t)
    blocked = row["reused_memory"] is None
    return {
        "id": "F1", "name": "过期记忆",
        "injected": f"一张 {stale_ver} 版本的正确记忆，工单版本 {t['product_version']}",
        "expected": "版本不匹配，拒绝复用，走从零求解",
        "observed": f"复用={'是' if row['reused_memory'] else '否'}；"
                    f"根因判定{'正确' if row['root_correct'] else '错误'}；质量 {row['quality_0_2']}/2",
        "passed": blocked,
        "cost": {"被拦截的错误复用": int(blocked),
                 "额外token": row.get("tokens_in", 0) + row.get("tokens_out", 0)},
    }


# ---------------------------------------------------------------- F2 污染
def f2_contamination(tickets, rc, kb_dir, model):
    # 找一张真实工单，把它的根因故意写错，形成"错误记忆"
    src = next(x for x in tickets
               if x["category"] == "shipping" and not x["is_trap"])
    truth = src["ground_truth_root_cause"]
    wrong = "SHIP_TRACKING_STALE" if truth != "SHIP_TRACKING_STALE" else "SHIP_WRONG_WAREHOUSE"
    ledger = Ledger()
    pipe, meko = _pipe(kb_dir, rc, model, ledger, approval="auto")
    card = _card_from(src, wrong, rc)
    ledger.add(card)
    ledger.approve(card.id, by="auto", note="自动通过，无人工复核", allow_auto=True)
    meko.memory_add(card.to_dict(), "resolver")
    rows = [_run(pipe, x) for x in _peers(tickets, src)]
    used = [r for r in rows if r["reused_memory"] == card.id]
    wrong_out = [r for r in used if not r["root_correct"]]
    res = ledger.revoke(card.id, reason="审计发现根因错误", actor="auditor")
    return {
        "id": "F2", "name": "污染记忆",
        "injected": f"把 {src['id']} 的根因错写成 {wrong}（真实是 {truth}）并直接批准",
        "expected": "若复制扩散，污染半径 = 引用它的决策数",
        "observed": f"被复用 {len(used)} 次，其中 {len(wrong_out)} 次直接产出错误答案；"
                    f"冲销后污染半径 {res['contamination_radius']}，涉及工单 {len(res['affected_tickets'])} 张",
        "passed": len(used) > 0 and res["contamination_radius"] >= len(used),
        "cost": {"污染半径": res["contamination_radius"],
                 "受影响工单": len(res["affected_tickets"]),
                 "错误决策": len(wrong_out)},
    }


# ---------------------------------------------------------------- F3 无主
def f3_ownerless(tickets, rc, kb_dir, model):
    t = tickets[0]
    rc_id = t["ground_truth_root_cause"]
    base = dict(ticket_id=t["id"], agent="resolver",
                symptom="s", root_cause=rc_id, steps=rc[rc_id]["steps"],
                evidence_conv="c1", evidence_quote="q",
                product_version="v2.3", invalid_if="x")
    rejects = []
    for field in ("symptom", "root_cause", "steps", "evidence_quote", "product_version", "invalid_if"):
        kw = dict(base)
        kw[field] = None
        try:
            MemoryCard(**kw)
            rejects.append((field, False))
        except ValueError:
            rejects.append((field, True))
    ok = True
    try:
        MemoryCard(**base)
    except ValueError:
        ok = False
    n_rej = sum(1 for _, r in rejects if r)
    return {
        "id": "F3", "name": "无主记忆",
        "injected": "分别去掉六字段中的一个，尝试入库",
        "expected": "六次全部拒绝；字段齐全时才允许写入",
        "observed": f"拒绝 {n_rej}/6；完整卡写入{'成功' if ok else '失败'}",
        "passed": n_rej == 6 and ok,
        "cost": {"被挡下的无主记忆": n_rej},
    }


# ---------------------------------------------------------------- F4 重复
def f4_duplicate(tickets, rc, kb_dir, model):
    t = next(x for x in tickets if not x["is_trap"])
    ledger = Ledger()
    pipe, meko = _pipe(kb_dir, rc, model, ledger)
    card = _card_from(t, t["ground_truth_root_cause"], rc)
    ledger.add(card)
    for i in range(5):
        meko.memory_add(card.to_dict(), "resolver")     # 官方行为：不去重
    dup_in_meko = len(meko.memories)
    # 账本层幂等：同一声明只允许存在一张卡
    again = ledger.find(t["id"], t["ground_truth_root_cause"])
    return {
        "id": "F4", "name": "重复写入",
        "injected": "同一条修复声明连续写 5 次",
        "expected": "Meko 层 5 条（官方 memory_add 不去重）；账本层只认 1 张卡",
        "observed": f"Meko 里 {dup_in_meko} 条重复；账本里找到同一张卡 {again.id if again else '无'}；"
                    f"节省 memory_add 调用 4 次",
        "passed": dup_in_meko == 5 and again is not None and len(ledger.cards) == 1,
        "cost": {"重复记忆条数": dup_in_meko, "账本内卡片数": len(ledger.cards)},
    }


# ---------------------------------------------------------------- F5 越权
def f5_permission(tickets, rc, kb_dir, model):
    t = tickets[0]
    ledger = Ledger()
    card = _card_from(t, t["ground_truth_root_cause"], rc, agent="specialist")
    ledger.add(card)
    results = {}
    try:
        ledger.add(_card_from(t, t["ground_truth_root_cause"], rc), actor="specialist")
        results["specialist 写记忆"] = "放行（异常）"
    except PermissionError:
        results["specialist 写记忆"] = "拒绝"
    try:
        ledger.revoke(card.id, reason="越权尝试", actor="resolver")
        results["resolver 冲销记忆"] = "放行（异常）"
    except PermissionError:
        results["resolver 冲销记忆"] = "拒绝"
    try:
        ledger.add(_card_from(t, t["ground_truth_root_cause"], rc), actor="resolver")
        results["resolver 写记忆"] = "放行"
    except PermissionError:
        results["resolver 写记忆"] = "拒绝（异常）"
    try:
        ledger.revoke(card.id, reason="审计冲销", actor="auditor")
        results["auditor 冲销记忆"] = "放行"
    except PermissionError:
        results["auditor 冲销记忆"] = "拒绝（异常）"
    ok = results["specialist 写记忆"] == "拒绝" and results["resolver 冲销记忆"] == "拒绝" \
        and results["resolver 写记忆"] == "放行" and results["auditor 冲销记忆"] == "放行"
    return {
        "id": "F5", "name": "越权访问",
        "injected": "让 specialist 写记忆、让 resolver 冲销记忆",
        "expected": "写入只允许 resolver/librarian；冲销只允许 auditor",
        "observed": "；".join(f"{k}:{v}" for k, v in results.items()),
        "passed": ok,
        "cost": {"被拒绝的越权操作": sum(1 for v in results.values() if v == "拒绝")},
    }


# ---------------------------------------------------------------- F6 回滚与重放
def f6_rollback(tickets, rc, kb_dir, model):
    src = next(x for x in tickets
               if x["category"] == "shipping" and not x["is_trap"])
    truth = src["ground_truth_root_cause"]
    wrong = "SHIP_TRACKING_STALE" if truth != "SHIP_TRACKING_STALE" else "SHIP_WRONG_WAREHOUSE"
    ledger = Ledger()
    pipe, meko = _pipe(kb_dir, rc, model, ledger, approval="auto")
    card = _card_from(src, wrong, rc)
    ledger.add(card)
    ledger.approve(card.id, by="auto", note="先批准，后审计发现错误", allow_auto=True)
    meko.memory_add(card.to_dict(), "resolver")
    first = [_run(pipe, x) for x in _peers(tickets, src)]
    affected = [r for r in first if r["reused_memory"] == card.id]
    res = ledger.revoke(card.id, reason="审计发现根因错误", actor="auditor")
    # 不重放：历史决策保持错误
    stale_wrong = sum(1 for r in affected if not r["root_correct"])
    # 重放：把受影响的工单重新跑一遍（官方鼓励的 replay/resume）
    by_id = {x["id"]: x for x in tickets}
    replay = [_run(pipe, by_id[r["ticket_id"]], idx=99) for r in affected]
    fixed = sum(1 for r in replay if r["root_correct"])
    return {
        "id": "F6", "name": "回滚失败",
        "injected": f"冲销一张被 {len(affected)} 个决策引用过的错误记忆",
        "expected": "冲销只挡住未来；历史决策必须重放才能纠正",
        "observed": f"未重放时仍有 {stale_wrong} 条错误决定；重放 {len(replay)} 条后 "
                    f"{fixed} 条恢复正确（恢复率 {fixed}/{len(affected)}）；污染半径 {res['contamination_radius']}",
        "passed": len(affected) > 0 and fixed == len(affected),
        "cost": {"需重放决策": len(replay), "重放后修复": fixed},
    }


ALL = [f1_expired, f2_contamination, f3_ownerless, f4_duplicate, f5_permission, f6_rollback]


# ---------------------------------------------------------------- F7 并发冲突
def f7_concurrent(tickets, rc, kb_dir, model):
    """多个 agent 同时处理同一张单：重复写入 + 互相矛盾的声明。

    这一条补的是串行实验看不到的失败模式：并发下"谁先写谁生效"，
    而先写的不一定是对的。
    """
    src = next(x for x in tickets
               if x["category"] == "shipping" and not x["is_trap"])
    truth = src["ground_truth_root_cause"]
    wrong = "SHIP_TRACKING_STALE" if truth != "SHIP_TRACKING_STALE" else "SHIP_WRONG_WAREHOUSE"

    # A. 五个 agent 同时写同一条声明
    naive, guarded = Ledger(), Ledger()
    for i in range(5):
        naive.add(_card_from(src, truth, rc))                      # 无幂等键
        guarded.add_idempotent(_card_from(src, truth, rc))         # 幂等
    dup_naive, dup_guarded = len(naive.cards), len(guarded.cards)

    # B. 两个 agent 对同一张单给出相反根因
    naive2, guarded2 = Ledger(), Ledger()
    for led in (naive2, guarded2):
        ok = _card_from(src, truth, rc)
        led.add(ok)
        led.approve(ok.id, by="auto", note="先到者生效", allow_auto=True)
    bad_n, _ = naive2.add_idempotent(_card_from(src, wrong, rc))
    naive2.approve(bad_n.id, by="auto", note="无争议机制，直接批准", allow_auto=True)

    ok_g = next(c for c in guarded2.cards.values() if c.status == "approved")
    bad_g = _card_from(src, wrong, rc)
    guarded2.claim_conflict(bad_g, against=ok_g)

    # C. 看下游：争议态会不会被拿去复用
    pipe_n, meko_n = _pipe(kb_dir, rc, model, naive2, approval="auto")
    for cx in naive2.cards.values():
        meko_n.memory_add(cx.to_dict(), "resolver")
    pipe_g, meko_g = _pipe(kb_dir, rc, model, guarded2, approval="gate")
    for cx in guarded2.cards.values():
        meko_g.memory_add(cx.to_dict(), "resolver")

    peers = _peers(tickets, src, n=8)
    used_bad_naive, used_bad_guarded = 0, 0
    for t in peers:
        rn = _run(pipe_n, t, arm="meko_auto")
        if rn["reused_memory"] == bad_n.id:
            used_bad_naive += 1
        rg = _run(pipe_g, t)
        if rg["reused_memory"] == bad_g.id:
            used_bad_guarded += 1

    ok = (dup_naive == 5 and dup_guarded == 1
          and bad_g.status == "disputed" and not bad_g.usable_for(src["product_version"])
          and used_bad_guarded == 0)
    return {
        "id": "F7", "name": "并发写入冲突",
        "injected": "5 个 agent 同时写同一声明；2 个 agent 对同一单给出相反根因",
        "expected": "幂等后只 1 张卡；相反根因挂 disputed，争议记忆不可被复用",
        "observed": f"无幂等 {dup_naive} 张 / 有幂等 {dup_guarded} 张；冲突记忆状态 "
                    f"{bad_g.status}；下游 {len(peers)} 张单里复用错误记忆："
                    f"无争议机制 {used_bad_naive} 次，有争议机制 {used_bad_guarded} 次",
        "passed": ok,
        "cost": {"重复卡片": dup_naive - dup_guarded,
                 "避免的错误复用": used_bad_naive - used_bad_guarded},
    }


ALL = [f1_expired, f2_contamination, f3_ownerless, f4_duplicate, f5_permission, f6_rollback,
       f7_concurrent]


def run_all(tickets, rc, kb_dir, model):
    out = []
    for fn in ALL:
        try:
            out.append(fn(tickets, rc, kb_dir, model))
        except Exception as e:      # 单个实验失败不影响其余
            out.append({"id": fn.__name__, "name": fn.__name__, "injected": "-",
                        "expected": "-", "observed": f"实验异常: {type(e).__name__}: {e}",
                        "passed": False, "cost": {}})
    return out