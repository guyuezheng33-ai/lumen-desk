# -*- coding: utf-8 -*-
"""把一账本的记忆压成一页"交接简令"（playbook）。

为什么要这一层
--------------
真实的坐席台不是"一个人从入职干到离职"。新 agent 上线、外包轮班、值班交接，
都会遇到同一个问题：**手里没有那 20 张卡，但马上要接单**。
把所有卡原文塞进 prompt 是最笨的做法（我们自己的 Full 臂就是它，7,788 tok/单）。

这一层的做法：按根因聚类 → 每类留**最短的那条已批准流程** + 一句真实工单里的症状原话
+ 版本区间 + 出现次数，总量压到几百 token。相当于给新来的人一张便签，
而不是把整个档案室推给他。

它只能读 `approved` 的卡：未批准的、被冲销的一律不进，这是审批闸门的延伸，
不是绕过它。
"""
from __future__ import annotations

from .meko import est_tokens

DEFAULT_BUDGET = 320


def _shortest(cards):
    return min(cards, key=lambda c: (len(c.steps), len(c.symptom)))


def _symptom_line(card, limit=42):
    s = (card.symptom or "").strip().replace("\n", " ")
    return s[:limit] + ("…" if len(s) > limit else "")


def _version_span(cards):
    vs = sorted({c.product_version for c in cards if c.product_version})
    if not vs:
        return "any"
    return vs[0] if len(vs) == 1 else f"{vs[0]}–{vs[-1]}"


def build_playbook(ledger, budget=DEFAULT_BUDGET):
    """返回 {'text', 'entries', 'tokens', 'cards_used', 'dropped'}。

    确定性：同一账本永远得到同一份简令（不调模型、不打乱顺序），
    这样它在评测和复现里是一个可核对的常量，而不是一次抽奖。
    """
    approved = [c for c in ledger.cards.values() if str(c.status) == "approved"]
    by_rc = {}
    for c in approved:
        by_rc.setdefault(c.root_cause, []).append(c)

    # 先按"被复用次数 + 卡片数"排序：坐席台上最常出现的问题排最前，预算不够时先砍长尾
    rank = []
    for rc, cards in by_rc.items():
        uses = sum(len(getattr(c, "usage", []) or []) for c in cards)
        rank.append((rc, cards, uses))
    rank.sort(key=lambda x: (-x[2], -len(x[1]), x[0]))

    entries, dropped, used = [], [], 0
    head = ("【值班简令】下面是本台已批准的历史处置，按出现频次排序；"
            "命中同一根因可直接照做，但版本超出区间要复核。\n")
    body = ""
    for rc, cards, uses in rank:
        canon = _shortest(cards)
        steps = "；".join(s.strip() for s in canon.steps[:3])
        line = (f"- {rc}（{len(cards)} 卡/{uses} 次复用，{_version_span(cards)}）"
                f" 症状：{_symptom_line(canon)} 处置：{steps}\n")
        if est_tokens(head + body + line) > budget:
            dropped.append(rc)
            continue
        body += line
        used += len(cards)
        entries.append({
            "root_cause": rc, "cards": len(cards), "reuses": uses,
            "version_span": _version_span(cards),
            "canonical_card": canon.id,
            "steps": list(canon.steps[:3]),
            "symptom": _symptom_line(canon),
        })

    text = head + body if entries else ""
    return {"text": text, "entries": entries, "tokens": est_tokens(text),
            "cards_used": used, "dropped": dropped, "budget": budget}


def _grams(text, n=2):
    """中文按二元字组、英文按词切：不引第三方分词器，判断标准才可复算。"""
    t = (text or "").lower()
    words = [w for w in t.replace("，", " ").replace("。", " ").split() if w]
    grams = set(words)
    for w in words:
        if len(w) >= 2 and not w.isascii():
            grams.update(w[i:i + n] for i in range(len(w) - n + 1))
    return grams


def select_entry(book, ticket, floor=2):
    """按单取一条：只注入与本单字面重叠最多的那条简令条目。

    为什么不是整页常驻：整页等于把**所有其他根因的词汇**一起塞进输入，
    在"按关键词打分"的决策里就是噪音。第一版消融里整页注入把根因准确率
    从 0.917 拉到 0.833，正是这个原因。取一条，噪声面积从 N 类降到 1 类。
    """
    q = _grams((ticket.get("subject") or "") + " " + (ticket.get("body") or ""))
    best, best_score = None, 0
    for e in book.get("entries", []):
        e_grams = _grams(e["symptom"] + " " + " ".join(e["steps"]))
        score = len(q & e_grams)
        if score > best_score:
            best, best_score = e, score
    if best is None or best_score < floor:
        return ""
    steps = "；".join(best["steps"])
    return (f"- {best['root_cause']}（{best['version_span']}）"
            f" 症状：{best['symptom']} 处置：{steps}")
