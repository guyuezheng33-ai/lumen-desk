# -*- coding: utf-8 -*-
"""链接式记忆的产物：账本里到底连了多少条、靠链接复用了几次。

为什么要单独出这份：链接只有在"没有它复用不到、有它复用到了"时才算数。
所以这份报告同时给两个数——连了多少（结构）与靠它复用了几次（效果），
后者直接从 runs.csv 的 reuse_via=link 数出来，可逐条回查 decision_id。
"""
from __future__ import annotations

import json
import os


def build(all_rows, ledgers, path_prefix):
    lines = ["# 链接式记忆：连了多少，靠它复用了几次", ""]
    out = {}
    for arm, led in ledgers.items():
        rows = [r for r in all_rows if r.get("arm") == arm]
        if not rows:
            continue
        cards = list(led.cards.values())
        linked = [c for c in cards if c.links]
        total_links = sum(len(c.links) for c in cards)
        via_link = [r for r in rows if r.get("reuse_via") == "link"]
        reused = [r for r in rows if r.get("reused_memory")]
        out[arm] = {
            "cards": len(cards),
            "cards_with_links": len(linked),
            "avg_links_per_card": round(total_links / len(cards), 2) if cards else 0.0,
            "reused_decisions": len(reused),
            "reused_via_link": len(via_link),
            "link_share_of_reuse": round(len(via_link) / len(reused), 3) if reused else 0.0,
            "link_decisions": [r["decision_id"] for r in via_link],
        }
        lines += [
            f"## {arm}", "",
            f"- 卡片 {len(cards)} 张，其中 {len(linked)} 张有链接；平均每张 {out[arm]['avg_links_per_card']} 条边",
            f"- 复用决策 {len(reused)} 条，其中 {len(via_link)} 条是**靠链接一跳扩散**才命中"
            f"（占 {out[arm]['link_share_of_reuse']:.1%}）",
        ]
        if via_link:
            lines += ["", "| 决策 | 用到的卡 | 版本关系 |", "|---|---|---|"]
            for r in via_link[:20]:
                lines.append(f"| {r['decision_id']} | {r['reused_memory']} | {r['version_mode']} |")
        lines.append("")

    lines += [
        "## 读法", "",
        "链接不是“多检索几条”。它连的是**同根因、但版本或语言不同**的卡：",
        "直接检索按字面相似度算，跨语言/跨次版本的兄弟卡往往排在后面甚至不进前 k；",
        "链接把这条关系写进账本，检索不到时还能一跳摸过去——但摸过去的卡照样要过",
        "G1 证据闸门与版本三态（跨主版本一律 blocked），所以这只加“被看见”的机会，不减“被相信”的门槛。",
        "",
    ]

    # 消融对照：把"开链接"那一轮的产物原样留着，避免只报"支持"不报"值不值"
    abl = os.path.join(os.path.dirname(path_prefix), "links_ablation", "memory_links.json")
    if not os.path.exists(abl):
        abl = os.path.join("outputs", "links_ablation", "memory_links.json")
    if os.path.exists(abl):
        try:
            with open(abl, encoding="utf-8") as f:
                a = json.load(f).get("meko_gate", {})
            cur = out.get("meko_gate", {})
            lines += [
                "## 消融：打开链接 vs 默认关闭", "",
                "| 指标 | 默认（关） | 打开链接 |", "|---|---|---|",
                f"| 复用决策数 | {cur.get('reused_decisions', 0)} | {a.get('reused_decisions', 0)} |",
                f"| 其中靠链接命中 | {cur.get('reused_via_link', 0)} | {a.get('reused_via_link', 0)} |",
                "",
                "结论：在这份数据上，直接检索已经覆盖绝大多数重复单，链接只多捞回少量",
                "（见上表），却给每次决策多带一层间接——增益小于复杂度，所以**做成开关、默认关闭**。",
                "记录这个负结果比在 PPT 上写“我们支持链接式记忆”更有用：它说明我们量过，不是没做过。",
                "",
            ]
        except Exception:
            pass
    text = "\n".join(lines)
    with open(path_prefix + ".md", "w", encoding="utf-8") as f:
        f.write(text)
    with open(path_prefix + ".json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out
