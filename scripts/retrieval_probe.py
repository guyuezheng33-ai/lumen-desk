# -*- coding: utf-8 -*-
"""检索探针：跨语言记忆到底能不能被检索到？

为什么需要这个脚本：跑批里的 `cross_language_reuse` 统计的是"实际发生的复用"，
而实际复用会被自卡（同一张单第 0 轮写的卡）占位——一张单第 1 轮起最像的永远是它自己。
所以"zh→en 复用 0 次"既可能是检索失效，也可能是自卡挡在前面。两者必须分开测。

本探针不看历史，只问一个问题：**把配对单的正文当查询，它的源卡能不能排进 top-3 且过闸门？**
产物：outputs/retrieval_probe.md|json
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import meko as meko_mod  # noqa: E402
from src.ledger import MemoryCard  # noqa: E402
from src.pipeline import Pipeline  # noqa: E402
from src.llm import build_llm  # noqa: E402


def load_env():
    p = os.path.join(ROOT, ".env")
    if not os.path.exists(p):
        return
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def main():
    load_env()
    data = json.load(open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8"))
    tickets = data["tickets"]
    by_id = {t["id"]: t for t in tickets}
    rc = json.load(open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8"))

    meko = meko_mod.build_client("mock", knowledge_dir=os.path.join(ROOT, "data", "knowledge"),
                                 root_causes=rc)
    pipe = Pipeline(meko, ledger=None, model=build_llm("stub", os.path.join(ROOT, "data", "root_causes.json")), root_causes=rc, approval="gate")

    pairs = [t for t in tickets if t.get("repeat_of") and not t.get("is_trap")]
    rows = []
    for rep in pairs:
        src = by_id.get(rep["repeat_of"])
        if not src:
            continue
        # 把源单的卡放进记忆层（与跑批里"第一轮写入"等价）
        card = MemoryCard(ticket_id=src["id"], agent="resolver",
                          symptom=src["subject"] + " / " + src["body"][:80],
                          root_cause=src["ground_truth_root_cause"],
                          steps=src["ground_truth_steps"],
                          evidence_conv="conv_probe", evidence_quote=src["body"][:100],
                          product_version=src["product_version"],
                          invalid_if="产品版本升级或接口变更时失效")
        card.status = "approved"
        meko.memory_add(card.to_dict(), "resolver")

        q = rep["subject"] + " " + rep["body"]
        hits = meko.memory_search(q, k=5, agent="triage")
        rank = None
        score = 0.0
        for i, (s, m) in enumerate(hits, 1):
            if m["id"] == card.id:
                rank, score = i, s
                break
        # 闸门是否放行（分类 + 证据）
        cls = pipe.model.classify(rep)
        category = cls[0] if isinstance(cls, tuple) else cls["category"]
        gate = pipe._evidence_agrees(rep, card, category)
        usable = card.usable_for(rep["product_version"])
        rows.append({
            "repeat_ticket": rep["id"], "repeat_lang": rep["lang"],
            "source_ticket": src["id"], "source_lang": src["lang"],
            "direction": f"{src['lang']}->{rep['lang']}",
            "rank": rank, "score": score, "gate_pass": bool(gate), "version_ok": bool(usable),
            "retrievable": bool(rank and rank <= 3 and gate and usable),
        })
        meko.memories = []      # 每对独立，避免互相干扰排序

    os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
    total = len(rows)
    ok = sum(1 for r in rows if r["retrievable"])
    by_dir = {}
    for r in rows:
        d = by_dir.setdefault(r["direction"], [0, 0])
        d[0] += 1
        d[1] += 1 if r["retrievable"] else 0

    lines = ["# 检索探针：跨语言记忆的可检索性（与「实际复用」分开测）", "",
             "数据源：`data/tickets.json` 的 16 组重复对（排除陷阱单）+ `data/root_causes.json` 词表。",
             "口径：把**源单的卡**放进记忆层，用**配对单的正文**当查询，看它是否排进 top-3、过证据闸门、版本匹配。",
             "本探针不写记忆、不跑模型解题，只测检索 + 闸门，因此不受自卡占位影响。", "",
             f"**结论：{ok}/{total} 组配对单能检索到自己源单的卡（top-3 + 闸门 + 版本）**", "",
             "| 复用工单 | 语言方向 | 源工单 | 排名 | 分数 | 过闸门 | 版本匹配 | 可检索 |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['repeat_ticket']} | {r['source_lang']}→{r['repeat_lang']} | {r['source_ticket']} | "
                     f"{r['rank'] or '未进 top-5'} | {r['score']:.3f} | "
                     f"{'是' if r['gate_pass'] else '否'} | {'是' if r['version_ok'] else '否'} | "
                     f"{'✅' if r['retrievable'] else '❌'} |")
    lines += ["", "按方向汇总：", "", "| 方向 | 组数 | 可检索 |", "|---|---|---|"]
    for d, (n, k) in sorted(by_dir.items()):
        lines.append(f"| {d} | {n} | {k} |")
    lines += ["", "> 读法：这一格测的是**记忆层有没有能力**把跨语言的对子接上；`outputs/sql_join.md` 的 "
              "`cross_language_reuse` 测的是**跑批里实际发生了没有**。前者为 1 而后者为 0 时，"
              "原因通常是同一张单在第 1 轮已经写下自己的卡，词面更近，跨单的卡排在后面——那是排序偏好，不是检索失效。"]

    with open(os.path.join(ROOT, "outputs", "retrieval_probe.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(ROOT, "outputs", "retrieval_probe.json"), "w", encoding="utf-8") as f:
        json.dump({"total": total, "retrievable": ok, "by_direction": by_dir, "rows": rows},
                  f, ensure_ascii=False, indent=2)
    print(f"retrievable {ok}/{total}")
    for d, (n, k) in sorted(by_dir.items()):
        print(f"  {d}: {k}/{n}")


if __name__ == "__main__":
    main()


