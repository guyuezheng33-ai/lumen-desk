# -*- coding: utf-8 -*-
"""统计层：给所有"省了多少"的数字配上误差棒。

为什么必须按工单聚类：同一张工单重复跑 N 次，不是 N 个独立样本。
对全部决策独立重采样会人为压窄置信区间，得出"精确到小数点后两位"的假精确。
正确做法是重采样**工单**（cluster bootstrap），一个工单被抽中就把它的全部重复一起带上。

固定随机种子，保证同一份 runs.csv 重算两次结果一致（可复算）。
"""
import random
import statistics

SEED = 20270118
ITERS = 2000


def _group(rows, cluster):
    g = {}
    for r in rows:
        g.setdefault(r[cluster], []).append(r)
    return g


def cluster_bootstrap_ratio(rows_a, rows_b, cluster="ticket_id", iters=ITERS, seed=SEED):
    """返回 (point_ratio, lo, hi)：mean(a) / mean(b) 的 95% 置信区间。

    a、b 是两条臂的逐次记录（同批工单、同批重复次数）。
    """
    ga, gb = _group(rows_a, cluster), _group(rows_b, cluster)
    keys = sorted(set(ga) & set(gb))
    if not keys:
        return 0.0, 0.0, 0.0

    def ratio_of(ks):
        va = [r["tokens_total"] for k in ks for r in ga[k]]
        vb = [r["tokens_total"] for k in ks for r in gb[k]]
        if not va or not vb or sum(vb) == 0:
            return None
        return (sum(va) / len(va)) / (sum(vb) / len(vb))

    point = ratio_of(keys) or 0.0
    rnd = random.Random(seed)
    samples = []
    for _ in range(iters):
        ks = [rnd.choice(keys) for _ in keys]
        v = ratio_of(ks)
        if v is not None:
            samples.append(v)
    samples.sort()
    lo = samples[int(0.025 * len(samples))]
    hi = samples[int(0.975 * len(samples)) - 1]
    return round(point, 3), round(lo, 3), round(hi, 3)


def paired_delta_ci(rows_a, rows_b, cluster="ticket_id", field="tokens_total",
                    iters=ITERS, seed=SEED):
    """同一张工单在同一次重复下的配对差（a - b），返回 (中位数, lo, hi)。

    配对能消掉题目难度带来的方差，比两条独立均值更有说服力。
    """
    ia = {(r["ticket_id"], r["repeat_idx"]): r for r in rows_a}
    ib = {(r["ticket_id"], r["repeat_idx"]): r for r in rows_b}
    pairs = [(k, ia[k][field] - ib[k][field]) for k in ia if k in ib]
    if not pairs:
        return 0.0, 0.0, 0.0
    by_ticket = {}
    for (tid, _), d in pairs:
        by_ticket.setdefault(tid, []).append(d)
    keys = sorted(by_ticket)
    point = statistics.median([d for _, d in pairs])
    rnd = random.Random(seed + 1)
    meds = []
    for _ in range(iters):
        ks = [rnd.choice(keys) for _ in keys]
        vals = [d for k in ks for d in by_ticket[k]]
        meds.append(statistics.median(vals))
    meds.sort()
    return (round(point, 1), round(meds[int(0.025 * len(meds))], 1),
            round(meds[int(0.975 * len(meds)) - 1], 1))


def fmt_ci(point, lo, hi, unit=""):
    return f"{point}{unit} [{lo}, {hi}]"


def _fixture(arm, per_cluster, reps=3):
    """造一组"每个 cluster 一个 token 均值"的假数据，用来做自检。"""
    rows = []
    for i, tok in enumerate(per_cluster):
        for r in range(reps):
            rows.append({"arm": arm, "ticket_id": f"T{i:03d}", "repeat_idx": r,
                         "tokens_total": max(1, int(tok))})
    return rows


def self_test(rows_a=None, rows_b=None):
    """有意义的自检：不再是"把同一组键传两臂、比值恒为 1"。

    旧实现的毛病：同一个 dict 传进两个参数，两侧取到同一批行，比值永远是 1.0，
    置信区间也永远是 [1,1]——它测的是 `a == a`，任何真实 bug 都能通过。

    现在跑 4 个用例，每个都能抓到一类具体错误：
      1. identity   同一臂比自身 → 必须恰好 1.0 且区间含 1（抓"分子分母搞反"之外的基线错误）
      2. scale_x2   把一侧 token 翻倍 → 点估计 ≈2.0 且下界 >1（抓"没真的用 tokens_total"）
      3. cluster_variance  各 cluster 比值剧烈相反、总量相同 → 点估计 ≈1 但区间必须宽
                     （抓"按决策池化而不是按工单聚类"：池化实现会给出宽度 0）
      4. null_two_arms  两独立样本同分布 → 区间必须含 1（抓"区间总是排除 1"的过窄实现）
    返回 {ok, cases:[{case, passed, detail}]}。
    """
    cases = []

    def add(name, passed, detail):
        cases.append({"case": name, "passed": bool(passed), "detail": detail})

    # 1. identity（有真实数据就用真实数据，没有就用夹具）
    base = rows_a if rows_a else _fixture("a", [1000, 1200, 900, 1100, 800, 1300, 950, 1050, 1150, 1000])
    p, lo, hi = cluster_bootstrap_ratio(base, base)
    add("identity", p == 1.0 and lo <= 1.0 <= hi, f"ratio={p} ci=[{lo},{hi}]")

    # 2. scale_x2：一侧翻倍，必须测出 2.0
    doubled = [dict(r, tokens_total=r["tokens_total"] * 2) for r in base]
    p2, lo2, hi2 = cluster_bootstrap_ratio(doubled, base)
    add("scale_x2", abs(p2 - 2.0) <= 0.05 and lo2 > 1.0, f"ratio={p2} ci=[{lo2},{hi2}]")

    # 3. cluster_variance：总量相同、逐 cluster 比值相反 → 池化会给 1.0±0，聚类必须给出宽区间
    a = _fixture("a", [100, 5000, 200, 4000, 150, 3000, 180, 2500, 120, 4500])
    b = _fixture("b", [4500, 120, 2500, 180, 3000, 150, 4000, 200, 5000, 100])
    p3, lo3, hi3 = cluster_bootstrap_ratio(a, b)
    width = round(hi3 - lo3, 3)
    add("cluster_variance", width > 0.10 and abs(p3 - 1.0) < 0.35,
        f"ratio={p3} ci=[{lo3},{hi3}] width={width}（>0.10 才算按 cluster 重采样）")

    # 4. null_two_arms：同分布两臂，区间应含 1
    rnd = random.Random(11)
    scale = [1.0, 1.2, 0.8, 1.5, 0.9, 1.1, 1.3, 0.7, 1.4, 1.0]
    a4 = _fixture("a", [1000 * x for x in scale])
    b4 = _fixture("b", [1000 * x * (0.9 + 0.2 * rnd.random()) for x in scale])
    p4, lo4, hi4 = cluster_bootstrap_ratio(a4, b4)
    add("null_two_arms", lo4 <= 1.0 <= hi4, f"ratio={p4} ci=[{lo4},{hi4}]")

    # 真实两臂若给出，再补一条"区间宽度为正"的健壮性检查
    if rows_b:
        pr, lor, hir = cluster_bootstrap_ratio(rows_a, rows_b)
        add("real_arms_ci", hir > lor and pr > 0, f"ratio={pr} ci=[{lor},{hir}]")

    return {"ok": all(c["passed"] for c in cases), "cases": cases}


def self_test_ok(rows_a=None, rows_b=None):
    """兼容旧调用：只要布尔结论。"""
    return self_test(rows_a, rows_b)["ok"]


if __name__ == "__main__":
    res = self_test()
    for c in res["cases"]:
        print(f"  [{'PASS' if c['passed'] else 'FAIL'}] {c['case']}: {c['detail']}")
    print("统计自检:", "PASS" if res["ok"] else "FAIL")
    if not res["ok"]:
        raise SystemExit(1)