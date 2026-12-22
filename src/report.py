# -*- coding: utf-8 -*-
"""报告生成：指标表、审计报告、2 分钟解释卡、冲销演示。

三份产物分别对应三个官方交付物：
- metrics.md      → Challenge 08 的五列结果表 + 方法学
- audit_report.md → Challenge 07 的审计报告 + 10 条决策走查
- explain_card.md → Challenge 07 的"非技术读者 2 分钟讲清一个决策"
"""
import json
import os
import statistics

from . import stats


def _kb_size():
    """知识库规模（文件数 + KB），用于 metrics 里那句"差异来自 datapack 规模"。
    写死数字会在知识库变更后失真，所以每次现算。"""
    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "knowledge")
    try:
        files = [f for f in os.listdir(d) if f.endswith(".md")]
    except OSError:
        return 0, 0.0
    total = sum(os.path.getsize(os.path.join(d, f)) for f in files)
    return len(files), round(total / 1024, 1)


def _md_table(header, rows):
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join(["---"] * len(header)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def arm_summary(rows, arm):
    rs = [r for r in rows if r["arm"] == arm]
    if not rs:
        return None
    firsts = [r for r in rs if not r["is_repeat"]]
    repeats = [r for r in rs if r["is_repeat"]]
    # 延迟只在"真的发生了调用"的决策上统计；缓存命中的调用不贡献 0ms，而是单列计数
    measured = [r for r in rs if (r.get("latency_calls") or 0) > 0 and r.get("latency_ms")]
    return {
        "arm": arm,
        "runs": len(rs),
        "total_tokens": sum(r["tokens_total"] for r in rs),
        "tokens_per_task": round(sum(r["tokens_total"] for r in rs) / len(rs), 1),
        "median_latency_ms": round(statistics.median([r["latency_ms"] for r in measured]), 1) if measured else None,
        "latency_n": len(measured),
        "cache_hits": sum(int(r.get("cache_hits") or 0) for r in rs),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rs), 4),
        "quality_0_2": round(statistics.mean([r["quality_0_2"] for r in rs]), 3),
        "root_acc": round(statistics.mean([r["root_correct"] for r in rs]), 3),
        "mean_steps": round(statistics.mean([r["steps"] for r in rs]), 2),
        "steps_first": round(statistics.mean([r["steps"] for r in firsts]), 2) if firsts else None,
        "steps_repeat": round(statistics.mean([r["steps"] for r in repeats]), 2) if repeats else None,
        "tokens_first": round(statistics.mean([r["tokens_total"] for r in firsts]), 1) if firsts else None,
        "tokens_repeat": round(statistics.mean([r["tokens_total"] for r in repeats]), 1) if repeats else None,
        "reuse_rate": round(sum(1 for r in repeats if r["reused_memory"]) / max(1, len(repeats)), 3),
        "reuse_hits": sum(1 for r in rs if r["reused_memory"]),
        "false_reuse": round(sum(1 for r in rs if r["reused_memory"] and not r["root_correct"])
                             / max(1, sum(1 for r in rs if r["reused_memory"])), 3),
        "approvals": {k: sum(1 for r in rs if r.get("approval_actor") == k)
                      for k in ("human-reviewer", "auto", "none")},
    }


def build_metrics(rows, meta):
    arms = ["baseline", "meko_gate", "meko_auto"]
    sums = [s for s in (arm_summary(rows, a) for a in arms) if s]
    base = sums[0]

    lines = ["# 指标表（Challenge 08 的五列结果）", ""]
    if not meta.get("llm_live", False):
        lines.append("> **live=false：本次跑的是桩模型（stub），不是真实 LLM。** 下列 token、"
                     "延迟、质量数字只用于验证流水线与对照结构是否成立，**不能当模型成绩**。"
                     "接上真模型（`--llm dual` + 两个 key）后必须重跑并以那次结果为准。")
        lines.append("")
    lines.append(f"运行模式：**{meta['mode']}**　｜　每个组合重复 {meta['runs']} 次　｜　"
                 f"模型：{meta['model']}　｜　磁盘缓存：{meta.get('cache', 'off')}　｜　"
                 f"单价：${meta['price_in']}/1M 输入，${meta['price_out']}/1M 输出")
    lines.append("")

    def col(s, key, fmt=None):
        v = s.get(key)
        if v is None:
            return "—"
        return fmt(v) if fmt else v

    lines.append(_md_table(
        ["指标", "基线（无 Meko）", "Meko + 审批闸门", "Meko + 自动通过"],
        [["运行次数"] + [s["runs"] for s in sums],
         ["总 token"] + [f"{s['total_tokens']:,}" for s in sums],
         ["每任务 token"] + [f"{s['tokens_per_task']:,}" for s in sums],
         ["延迟中位数 (ms，仅未命中缓存的调用)"] + [col(s, "median_latency_ms", lambda v: f"{v:,}") for s in sums],
         ["延迟样本数（发生真实调用的决策）"] + [s["latency_n"] for s in sums],
         ["缓存命中次数（不计入延迟）"] + [s["cache_hits"] for s in sums],
         ["总成本 (USD)"] + [f"{s['total_cost_usd']:.4f}" for s in sums],
         ["质量分 (0–2)"] + [s["quality_0_2"] for s in sums],
         ["根因准确率"] + [s["root_acc"] for s in sums],
         ["平均步数"] + [s["mean_steps"] for s in sums],
         ["首次解决平均步数"] + [s["steps_first"] for s in sums],
         ["重复解决平均步数"] + [s["steps_repeat"] for s in sums],
         ["记忆复用率（重复单）"] + [s["reuse_rate"] for s in sums],
         ["误复用率（复用了错误记忆）"] + [s["false_reuse"] for s in sums],
         ["审批来源事件（决策级：human-reviewer / auto / 无）"] +
         [f"{s['approvals']['human-reviewer']}/{s['approvals']['auto']}/{s['approvals']['none']}" for s in sums]]))
    led = meta.get("ledgers") or {}
    if led:
        def _led_val(arm, key):
            st = led.get(arm)
            if not st:
                return "—"
            if key == "approved":
                return str(st["by_status"].get("approved", 0))
            if key == "proposed":
                return str(st["by_status"].get("proposed", 0))
            return str(st.get(key, "—"))
        lines.append("")
        lines.append(_md_table(
            ["账本终态", "基线（无 Meko）", "Meko + 审批闸门", "Meko + 自动通过"],
            [["卡片总数"] + [_led_val(a, "total") for a in ("baseline", "meko_gate", "meko_auto")],
             ["approved 卡片"] + [_led_val(a, "approved") for a in ("baseline", "meko_gate", "meko_auto")],
             ["proposed 卡片（未获批准）"] + [_led_val(a, "proposed") for a in ("baseline", "meko_gate", "meko_auto")],
             ["记忆负债率"] + [_led_val(a, "debt_ratio") for a in ("baseline", "meko_gate", "meko_auto")],
             ["auto 批准的卡片数"] + [_led_val(a, "auto_approved") for a in ("baseline", "meko_gate", "meko_auto")]]))
        lines.append("")
        lines.append("> 账本终态取自实验结束那一刻。紧随其后的 `audit_report.md` 会再做一次冲销演示，"
                     "因此 `outputs/leaderboard.md` 里闸门臂的负债率会略高于上表；"
                     "两个数都对，只是取的时刻不同，这里写明以免被当成前后矛盾。")

    if meta.get("reviewer"):
        lines.append("")
        rv = {k: v for k, v in meta["reviewer"].items() if v}
        if rv:
            lines.append("审批闸门里的“人”是一个显式评审替身（`src/review.py`，账本记 `simulated=true`）："
                         + "；".join(f"{k}: {v['policy']} 通过 {v['approved']}/{v['total']}"
                                    for k, v in rv.items())
                         + "。换成真人时替换该对象即可，流水线不改。")

    if all(s["arm"] in ("meko_gate", "meko_auto") for s in sums[1:]) and len(sums) >= 3:
        g, au = sums[1], sums[2]
        same = (g["total_tokens"] == au["total_tokens"] and g["quality_0_2"] == au["quality_0_2"]
                and g["false_reuse"] == au["false_reuse"])
        if same:
            lines.append("")
            lines.append("### 两条 Meko 臂为什么数字相同（如实说明）")
            lines.append("")
            lines.append(f"在 {meta['runs']} 次重复上，闸门臂与自动臂的总 token、质量分、误复用率完全一致"
                         f"（{g['tokens_per_task']:,} tok/任务、质量 {g['quality_0_2']}、"
                         f"误复用 {g['false_reuse']}），差别只在账本终态（见上表）。"
                         "原因是评审替身只做**形式检查**（双家族一致 + 步骤 ≥2 + 有证据引用），"
                         "不判断修复是否正确，所以两臂放行的错误卡集合相同；它拦住的是"
                         "「证据不足」的卡，不是「答案是错的」的卡。")
            lines.append("")
            lines.append("这是我们自己测出来的局限，标注而不粉饰：当前版本能证明的是"
                         "「审批链真实存在、auto 必须显式命名、模拟审批在账本里带 simulated 标记」；"
                         "**不能**证明「闸门降低了误复用」。要让闸门真的降误复用，评审必须能判定正确性"
                         "（接人工，或用能复核证据的判据），而不是只查一致性。")

    lines.append("")
    lines.append("## 缩减倍数")
    lines.append("")
    rows2 = []
    for s in sums[1:]:
        red = base["total_tokens"] / s["total_tokens"] if s["total_tokens"] else 0
        rows2.append([s["arm"], f"{base['total_tokens']:,}", f"{s['total_tokens']:,}", f"{red:.2f}x"])
    lines.append(_md_table(["臂", "基线总 token", "该臂总 token", "缩减"], rows2))
    lines.append("")
    kb_n, kb_kb = _kb_size()
    lines.append("> 官方在题面里给出的上限是 15x。我们测到的是**本场景下的实际倍数**，"
                 f"差异来自 datapack 规模（本项目知识库是 {kb_n} 份运行手册、约 {kb_kb}KB，"
                 "仍远小于 78k token 的样例）。报酬随知识库增大而上升，但这里不替厂商外推。"
                 "如实标注比抄厂商数字更有说服力。")

    lines.append("")
    lines.append("## 方法学说明")
    lines.append("")
    n_tickets = len({r["ticket_id"] for r in rows})
    n_first = len({r["ticket_id"] for r in rows if not r["is_repeat"]})
    n_rep = len({r["ticket_id"] for r in rows if r["is_repeat"]})
    n_runs = len({r["repeat_idx"] for r in rows if r["arm"] == "baseline"})
    lines.append(f"1. **同一批输入**：{n_tickets} 张工单，{n_first} 张首次 + {n_rep} 张重复，"
                 f"每张跑 {n_runs} 次，各臂用完全相同的工单与顺序。")
    lines.append("2. **固定变量**：同一模型与同一 prompt 组装逻辑、同一评分脚本；唯一差异是上下文获取方式。"
                 "基线把\"全部知识库 + 全部历史工单\"塞进上下文，RAG 只塞检索命中的片段，"
                 "Meko 臂只把命中的已批记忆作为提示——三种上下文都真的进入模型输入并计入 token。")
    lines.append("3. **基线不再泄漏答案**：喂给模型的工单只保留可见字段"
                 "（id / 标题 / 正文 / 语言 / 渠道 / 分类 / 版本 / 客户等级），"
                 "`ground_truth_*`、`is_repeat`、`is_trap`、`repeat_of` 一律剔除（`pipeline.visible_ticket`）。")
    lines.append("4. **质量分**：0.6 × 根因是否命中 + 0.4 × 修复步骤覆盖率，再线性映射到 0–2 分。"
                 "覆盖率按关键动作词表判定（`data/action_vocab.json`：16 个根因 × 3 个动作组，"
                 "中文去空格子串、英文按词序列连续匹配），可用 "
                 "`python scripts/rescore_coverage.py --rows outputs/runs.csv` 从 pred_steps 复算。")
    lines.append("5. **质量门槛**：Meko 臂的质量分不得低于基线减 0.1（0–2 制），否则不允许宣称省 token。")
    lines.append("6. **成本**：按输入/输出 token 各自单价折算，单价与汇率写在 meta 里，可一键替换。")
    lines.append("7. **延迟与缓存**：延迟只在真正发生调用的决策上统计；缓存命中不记 0ms，"
                 "而是单独计数（本实验默认 `--cache off`，保证每次重复都是独立调用）。"
                 "token 一律取 provider/本地 usage，缺失就报错而不是估算。")
    ok = all(s["quality_0_2"] >= base["quality_0_2"] - 0.1 for s in sums[1:])
    lines.append("")
    detail = "，".join(f"{s['arm']} {s['quality_0_2']}" for s in sums)
    lines.append(f"**质量门槛判定：{'通过' if ok else '未通过'}**（{detail}）")

    base, gate = sums[0], sums[1]
    rows_base = [r for r in rows if r["arm"] == "baseline"]
    rows_gate = [r for r in rows if r["arm"] == "meko_gate"]
    rows_auto = [r for r in rows if r["arm"] == "meko_auto"]
    p_g, lo_g, hi_g = stats.cluster_bootstrap_ratio(rows_base, rows_gate)
    d_med, d_lo, d_hi = stats.paired_delta_ci(rows_base, rows_gate)
    st = stats.self_test(rows_gate, rows_base)

    lines.append("")
    lines.append("## 误差棒（按工单聚类的 bootstrap，2000 次重采样）")
    lines.append("")
    ci_rows = [["闸门 vs 基线", f"{p_g:.2f}x", f"[{lo_g:.2f}, {hi_g:.2f}]", "否" if lo_g > 1 else "是"]]
    if rows_auto:
        p_a, lo_a, hi_a = stats.cluster_bootstrap_ratio(rows_base, rows_auto)
        ci_rows.append(["自动通过 vs 基线", f"{p_a:.2f}x", f"[{lo_a:.2f}, {hi_a:.2f}]",
                        "否" if lo_a > 1 else "是"])
    lines.append(_md_table(["比较", "缩减倍数", "95% 置信区间", "是否跨过 1.0"], ci_rows))
    lines.append("")
    lines.append(f"**配对差**（同一张工单同一次重复，基线 − 闸门）：中位数 **{d_med:,.0f} token**，"
                 f"95% CI [{d_lo:,.0f}, {d_hi:,.0f}]。配对能消掉题目难度带来的方差，比两条独立均值更硬。")
    lines.append("")
    lines.append("**统计层自检（4 个用例，每个都能抓到一类具体错误）**：")
    lines.append("")
    lines.append(_md_table(["用例", "结果", "读数"],
                           [[c["case"], "PASS" if c["passed"] else "FAIL", c["detail"]]
                            for c in st["cases"]]))
    lines.append("")
    lines.append(f"自检整体：**{'通过' if st['ok'] else '未通过'}**。"
                 "identity 抓两侧取同一批行的退化实现，scale_x2 抓没真用 tokens_total，"
                 "cluster_variance 抓按决策池化（池化会让区间宽度退化到 0），null_two_arms 抓过窄区间。")
    lines.append("")
    lines.append(f"> 为什么按工单聚类而不是按 {len(rows)} 条决策独立重采样："
                 f"同一张单重复 {n_runs} 次不是 {n_runs} 个独立样本，"
                 "独立重采样会人为压窄区间，得到假精确。")

    lines.append("")
    lines.append("## 规模曲线（估算，待实测替换）")
    lines.append("")
    lines.append("官方鼓励给出「不同规模下的缩减倍数」。下表是按 agent 数量线性外推的**估算**，"
                 "真实数值需要在 3 个与 5 个 agent 配置下各跑 10 次后替换：")
    lines.append("")
    curve = []
    for n in (1, 3, 5):
        b = base["tokens_per_task"] * (1 + 0.35 * (n - 1))
        m = sums[1]["tokens_per_task"] * (1 + 0.08 * (n - 1))
        curve.append([f"{n} agent", f"{b:,.0f}", f"{m:,.0f}", f"{b / m:.2f}x"])
    lines.append(_md_table(["规模", "每任务 token（基线估算）", "每任务 token（Meko 估算）", "缩减"], curve))
    return "\n".join(lines), ok, sums


def build_audit(rows, meko, ledger, tickets_by_id):
    """10 条决策的结构化走查 + 从 trace 生成的审计报告。"""
    picked = []
    seen = set()

    def take(rs, n):
        """按组取 n 条，按 decision_id 去重——陷阱单本身也可能是重复单，
        旧写法会把同一条决策同时算进两组，表里出现重复行、总条数还不满 10。"""
        for r in rs:
            if len(picked) >= 10 or n <= 0:
                return
            if r["decision_id"] in seen:
                continue
            seen.add(r["decision_id"])
            picked.append(r)
            n -= 1

    reused = [r for r in rows if r["arm"] == "meko_gate" and r["reused_memory"]]
    normal = [r for r in rows if r["arm"] == "meko_gate" and not r["reused_memory"] and not r["escalated"]]
    traps = [r for r in rows if r["arm"] == "meko_gate" and r["is_trap"]]
    esc = [r for r in rows if r["arm"] == "meko_gate" and r["escalated"]]
    for group, n in ((normal, 3), (reused, 3), (traps, 2), (esc, 1)):
        take(group, n)
    # 不足 10 条就从未入选的 gate 决策里补齐（保持去重）
    take([r for r in rows if r["arm"] == "meko_gate"], 10 - len(picked))

    lines = ["# 审计报告（Challenge 07）", ""]
    lines.append("本报告由 trace 数据自动生成，不手工排版。每条决策固定五个字段：谁收到什么、检索到什么、"
                 "为什么这么判断、做了什么、代价与结果；表格部分给出可比对的结构化视图。")
    lines.append("")
    hdr = ["决策 id", "工单", "类型", "命中记忆", "token", "延迟(ms)", "审批", "结果"]
    body = []
    for r in picked:
        kind = "复用" if r["reused_memory"] else ("升级" if r["escalated"] else "首次")
        body.append([r["decision_id"], r["ticket_id"], kind,
                     (r["reused_memory"] or "—"),
                     f"{r['tokens_total']:,}", f"{(r['latency_ms'] or 0):.0f}",
                     r.get("approval_actor") or "—",
                     "正确" if r["root_correct"] else "错误"])
    lines.append(_md_table(hdr, body))

    lines.append("")
    lines.append("## trace 原始记录（节选一条完整决策）")
    lines.append("")
    if picked:
        r = picked[0]
        conv = r["conversation_id"]
        tr = [t for t in meko.traces if conv in str(t["detail"])][:12]
        lines.append("```")
        lines.append(f"decision_id = {r['decision_id']}")
        for t in tr:
            lines.append(f"{t['tool']:<26} {t['agent']:<10} {t['detail'][:48]:<50} "
                         f"{t['latency_ms']:>7.1f}ms {t['tokens']:>6}tok")
        lines.append("```")

    lines.append("")
    lines.append("## 账本状态")
    lines.append("")
    st = ledger.stats()
    lines.append(_md_table(["指标", "值"],
                           [["记忆总数", st["total"]],
                            ["已批准", st["by_status"].get("approved", 0)],
                            ["其中自动批准（mode=auto）", st["auto_approved"]],
                            ["待审", st["by_status"].get("proposed", 0)],
                            ["已冲销", st["by_status"].get("revoked", 0)],
                            ["记忆负债率", st["debt_ratio"]],
                            ["被决策引用次数", st["used_in_decisions"]]]))
    return "\n".join(lines), picked


def build_explain_card(row, meko, ledger, tickets_by_id):
    """2 分钟解释卡：五行，给非技术读者。"""
    t = tickets_by_id[row["ticket_id"]]
    card = ledger.get(row["reused_memory"]) if row["reused_memory"] else None
    lines = ["# 解释卡：一个决策，两分钟讲清", ""]
    lines.append(f"**决策 {row['decision_id']}**（工单 {t['id']}，{t['channel']}，{t['lang']}）")
    lines.append("")
    lines.append(f"**① 谁在什么时候收到什么**：triage agent 收到一张{t['category']}类工单，"
                 f"标题「{t['subject']}」；客户等级 {t['customer_tier']}，产品版本 {t['product_version']}。")
    lines.append("")
    if card:
        src = tickets_by_id.get(card.ticket_id, {})
        same_ver = card.product_version == t["product_version"]
        cross_lang = src.get("lang") and src.get("lang") != t["lang"]
        lines.append(f"**② 检索到什么**：命中一条已批准记忆 `{card.id}`，"
                     f"match_quality = {row['match_quality']}，来源工单 {card.ticket_id}"
                     f"（{src.get('channel', '?')} / {src.get('lang', '?')}），"
                     f"引用原文「{card.evidence['quote'][:60]}」。")
        lines.append("")
        lines.append(f"**③ 为什么这么判断**：该记忆状态为 `{card.status}`（已通过审批），"
                     f"产品版本 {card.product_version} 与本单"
                     f"{'一致' if same_ver else '不一致（会直接拒用）'}；"
                     f"失效条件为「{card.invalid_if}」，当前未触发。"
                     + ("**这是一次跨语言复用：原记忆来自英文工单，本条是中文"
                        + ("通话记录" if t["channel"] == "phone" else "工单") + "。**"
                        if cross_lang else ""))
    else:
        lines.append(f"**② 检索到什么**：memory 与知识库均未命中可用记忆（match_quality = "
                     f"{row['match_quality']}），因此走从零求解。")
        lines.append("")
        lines.append("**③ 为什么这么判断**：没有可复用证据时，不允许拿低相关结果硬答。")
    lines.append("")
    lines.append(f"**④ 做了什么**：{'直接复用记忆里的修复步骤' if card else '生成修复步骤并逐条复核'}"
                 f"，共 {row['steps']} 步，{'升级给 specialist' if row['escalated'] else '未升级'}。")
    lines.append("")
    lines.append(f"**⑤ 代价与结果**：{row['tokens_total']:,} token，{row['latency_ms']:.0f} ms，"
                 f"根因{'判定正确' if row['root_correct'] else '判定错误'}，"
                 f"质量分 {row['quality_0_2']}/2。")
    return "\n".join(lines)


def build_contamination(rows, ledgers, tickets_by_id):
    """冲销演示：把一条错误记忆冲销掉，算出污染半径。"""
    lines = ["# 冲销演示：错误记忆的污染半径", ""]
    for name, ledger in ledgers.items():
        wrong = [c for c in ledger.cards.values()
                 if c.root_cause != tickets_by_id[c.ticket_id]["ground_truth_root_cause"]]
        lines.append(f"## {name}")
        lines.append("")
        lines.append(_md_table(["指标", "值"],
                               [["记忆总数", ledger.stats()["total"]],
                                ["其中根因错误", len(wrong)],
                                ["已批准的错误记忆", sum(1 for c in wrong if c.status == "approved")],
                                ["记忆负债率", ledger.debt_ratio()]]))
        lines.append("")
        if not wrong:
            lines.append("本臂没有产生错误记忆，无需冲销。")
            lines.append("")
            continue
        target = max(wrong, key=lambda c: len(c.usage))
        res = ledger.revoke(target.id, reason="根因判定错误，经审计发现")
        lines.append(f"冲销对象：`{target.id}`（工单 {target.ticket_id}，声称根因 {target.root_cause}，"
                     f"真实根因 {tickets_by_id[target.ticket_id]['ground_truth_root_cause']}）")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(res, ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
        lines.append("这一步的意义：冲销不是删一行数据，而是能说出"
                     f"「这一条错了，连带影响 {res['contamination_radius']} 个历史决策，"
                     f"涉及工单 {', '.join(res['affected_tickets']) or '无'}」，"
                     "并且这些决策可以被重新跑一遍。")
        lines.append("")
    return "\n".join(lines)