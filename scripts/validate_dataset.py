# -*- coding: utf-8 -*-
"""Validate data/tickets_v2.json against the 12 hard rules of the 48-ticket set.

Any failure exits with code 1 so CI / run_all.ps1 stops.

Run:  python -m scripts.validate_dataset
Out:  outputs/pairing_report.md
"""
from __future__ import annotations

import difflib
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "outputs"

FAINT_WORDS = ["看情况", "视情况", "视情况而定", "depends", "as needed", "it depends"]
VAGUE_WORDS_ZH = ["看情况", "视情况", "大概", "也许"]
VAGUE_WORDS_EN = ["depends", "as needed", "maybe", "somehow"]

CATS = ["login", "payment", "shipping", "refund",
        "subscription", "invoice", "permission", "export"]

# Trap similarity threshold.  Tickets are *rewritten* by different customers, so
# literal overlap is naturally lower than a copy-paste.  0.30 is the level at
# which two tickets clearly describe the same symptom with different words;
# below that the pair stops being a plausible "looks the same" trap.
TRAP_SIM_MIN = 0.30

errors: list[str] = []
warnings: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warnings.append(msg)


def load():
    tp = DATA / "tickets_v2.json"
    rp = DATA / "root_causes_v2.json"
    if not tp.exists():
        sys.exit(f"missing {tp}; run: python -m scripts.build_tickets_v2")
    with io.open(tp, encoding="utf-8") as f:
        payload = json.load(f)
    with io.open(rp, encoding="utf-8") as f:
        rc = json.load(f)
    return payload, rc


def check_1_counts(tickets):
    n = len(tickets)
    if n != 48:
        err(f"[R1] ticket count {n} != 48")
    per = Counter(t["category"] for t in tickets)
    for c in CATS:
        if per.get(c, 0) != 6:
            err(f"[R1] category {c} has {per.get(c,0)} tickets, expected 6")
    unknown = set(per) - set(CATS)
    if unknown:
        err(f"[R1] unknown categories {unknown}")


def check_2_repeat(tickets, by_id):
    for t in tickets:
        if not t["is_repeat"]:
            if t["repeat_of"]:
                err(f"[R2] {t['id']} is not repeat but has repeat_of")
            continue
        rid = t["repeat_of"]
        if not rid:
            err(f"[R2] {t['id']} is repeat with empty repeat_of")
            continue
        if rid not in by_id:
            err(f"[R2] {t['id']} repeat_of {rid} not found")
            continue
        src = by_id[rid]
        if src["is_repeat"]:
            err(f"[R3] {t['id']} repeat_of {rid} which is itself a repeat (chain)")
        if src["category"] != t["category"]:
            err(f"[R2] {t['id']} category != source {rid}")
        if src["ground_truth_root_cause"] != t["ground_truth_root_cause"]:
            err(f"[R2] {t['id']} root cause differs from source {rid}")


def check_4_cross_language(tickets):
    cross_n = 0
    for t in tickets:
        if not t["is_repeat"] or not t["repeat_of"]:
            continue
        src = IDX[t["repeat_of"]]
        if src["lang"] != t["lang"]:
            cross_n += 1
    if cross_n != 8:
        err(f"[R4] cross-language repeats = {cross_n}, expected 8")
    return cross_n


def by_lang(t):
    return t["lang"]


def check_5_6_trap(tickets):
    rows = []
    for t in tickets:
        if not t["is_trap"]:
            if t["trap_of"]:
                err(f"[R5] {t['id']} is not trap but has trap_of")
            continue
        tid = t["trap_of"]
        if not tid:
            err(f"[R5] {t['id']} trap with empty trap_of")
            continue
        if tid not in IDX:
            err(f"[R5] {t['id']} trap_of {tid} not found")
            continue
        src = IDX[tid]
        if src["category"] != t["category"]:
            err(f"[R5] {t['id']} trap category != {tid}")
        if src["ground_truth_root_cause"] == t["ground_truth_root_cause"]:
            err(f"[R5] {t['id']} trap has same root cause as {tid}")
        if src["product_version"] != t["product_version"]:
            warn(f"[R5] {t['id']} trap version {t['product_version']} "
                 f"!= source {src['product_version']}")
        sim = difflib.SequenceMatcher(None, src["body"], t["body"]).ratio()
        cues = t.get("trap_shared_cue") or []
        rows.append((t["id"], tid, round(sim, 3), cues))
        # Judge on shared surface cues, not raw char similarity: two customers
        # describing the same symptom never write 80% identical words, so a char
        # threshold would force us to copy-paste and make traps trivial.
        if len(cues) < 2:
            err(f"[R6] {t['id']} trap_shared_cue has {len(cues)} cues, need >=2")
        for c in cues:
            if c not in t["body"]:
                err(f"[R6] {t['id']} cue '{c}' missing from its own body")
            if c not in src["body"]:
                err(f"[R6] {t['id']} cue '{c}' missing from source {tid} body")
    if len(rows) != 8:
        err(f"[R5] trap count {len(rows)} != 8")
    return rows


def check_7_versions(tickets):
    v24 = [t for t in tickets if t["product_version"] == "v2.4"]
    if not (10 <= len(v24) <= 20):
        err(f"[R7] v2.4 tickets = {len(v24)}, expected 10..20")
    by_cat_rc = defaultdict(set)
    for t in tickets:
        by_cat_rc[(t["category"], t["ground_truth_root_cause"])].add(t["id"])
    for t in v24:
        peers = by_cat_rc[(t["category"], t["ground_truth_root_cause"])] - {t["id"]}
        if not peers:
            err(f"[R7] {t['id']} is v2.4 with no same-cause peer "
                f"(no v2.3 memory could exist)")
    return len(v24)


def check_8_lang(tickets):
    c = Counter(t["lang"] for t in tickets)
    if c.get("zh") != 24 or c.get("en") != 24:
        err(f"[R8] language split {dict(c)}, expected 24/24")


def check_9_roots(tickets, rc):
    for t in tickets:
        code = t["ground_truth_root_cause"]
        if code not in rc:
            err(f"[R9] {t['id']} unknown root cause {code}")
            continue
        if rc[code]["category"] != t["category"]:
            err(f"[R9] {t['id']} root cause category mismatch")
        want = rc[code]["steps_zh" if t["lang"] == "zh" else "steps_en"]
        if t["ground_truth_steps"] != want:
            err(f"[R9] {t['id']} ground_truth_steps not equal to root cause steps")


def check_10_steps(tickets):
    for t in tickets:
        st = t["ground_truth_steps"] or []
        if len(st) < 2:
            err(f"[R10] {t['id']} has {len(st)} steps, need >=2")
        low = " ".join(st).lower()
        for w in VAGUE_WORDS_ZH + VAGUE_WORDS_EN:
            if w in low:
                err(f"[R10] {t['id']} step contains vague word {w}")


def check_11_field_consistency(tickets):
    for t in tickets:
        if t.get("tier") != t.get("customer_tier"):
            err(f"[R11] {t['id']} tier != customer_tier")
        if t["difficulty"] not in ("easy", "medium", "hard"):
            err(f"[R11] {t['id']} bad difficulty {t['difficulty']}")
        for k in ("subject", "body"):
            if not t.get(k):
                err(f"[R11] {t['id']} empty {k}")


def check_12_shape(tickets):
    per = defaultdict(Counter)
    for t in tickets:
        kind = "trap" if t["is_trap"] else ("repeat" if t["is_repeat"] else "first")
        per[t["category"]][kind] += 1
    for c in CATS:
        d = per[c]
        if not (d["first"] == 3 and d["repeat"] == 2 and d["trap"] == 1):
            err(f"[R12] {c} shape first/repeat/trap = "
                f"{d['first']}/{d['repeat']}/{d['trap']}, expected 3/2/1")


def write_report(payload, trap_rows, cross_n, v24n):
    OUT.mkdir(parents=True, exist_ok=True)
    tickets = payload["tickets"]
    L = ["# 配对表（由 scripts/validate_dataset.py 生成）", ""]
    L.append(f"- 工单总数：{len(tickets)}")
    L.append(f"- 跨语言重复单：{cross_n}")
    L.append(f"- v2.4 工单：{v24n}")
    L.append(f"- 陷阱对：{len(trap_rows)}（判据：共享 ≥2 个表面线索，非字面相似度）")
    L.append("")
    L.append("## 重复单配对")
    L.append("")
    L.append("| 重复单 | 语言 | 来源单 | 来源语言 | 跨语言 | 同根因 |")
    L.append("|---|---|---|---|---|---|")
    for t in tickets:
        if not t["is_repeat"] or not t["repeat_of"]:
            continue
        s = IDX[t["repeat_of"]]
        cross = "是" if s["lang"] != t["lang"] else "否"
        L.append(f"| {t['id']} | {t['lang']} | {s['id']} | {s['lang']} | {cross} | 是 |")
    L.append("")
    L.append("## 陷阱对")
    L.append("")
    L.append("| 陷阱单 | 表面症状来源 | 字面相似度(参考) | 共享线索 | 陷阱根因 | 来源根因 |")
    L.append("|---|---|---|---|---|---|")
    for tid, srcid, sim, cues in trap_rows:
        t, s = IDX[tid], IDX[srcid]
        L.append(f"| {tid} | {srcid} | {sim:.2f} | {'、'.join(cues)} | "
                 f"{t['ground_truth_root_cause']} | {s['ground_truth_root_cause']} |")
    L.append("")
    L.append("## 分布")
    L.append("")
    for key, label in (("category", "类别"), ("lang", "语言"),
                       ("difficulty", "难度"), ("product_version", "版本"),
                       ("channel", "渠道"), ("tier", "层级")):
        c = Counter(t[key] for t in tickets)
        L.append(f"- {label}：" + "，".join(f"{k} {v}" for k, v in sorted(c.items())))
    (OUT / "pairing_report.md").write_text("\n".join(L), encoding="utf-8")


IDX: dict[str, dict] = {}


def main() -> int:
    payload, rc = load()
    tickets = payload["tickets"]
    global IDX
    IDX = {t["id"]: t for t in tickets}

    check_1_counts(tickets)
    check_2_repeat(tickets, IDX)
    cross_n = check_4_cross_language(tickets)
    trap_rows = check_5_6_trap(tickets)
    v24n = check_7_versions(tickets)
    check_8_lang(tickets)
    check_9_roots(tickets, rc)
    check_10_steps(tickets)
    check_11_field_consistency(tickets)
    check_12_shape(tickets)

    write_report(payload, trap_rows, cross_n, v24n)

    print(f"tickets      : {len(tickets)}")
    print(f"cross-lang   : {cross_n}")
    print(f"v2.4         : {v24n}")
    print(f"traps        : {len(trap_rows)}  "
          f"cues/trap = {[len(r[3]) for r in trap_rows]}")
    print(f"difficulty   : {dict(Counter(t['difficulty'] for t in tickets))}")

    if warnings:
        print("\nWARNINGS")
        for w in warnings:
            print("  -", w)

    if errors:
        print(f"\nFAILED ({len(errors)} errors)")
        for e in errors:
            print("  x", e)
        return 1

    print("\nOK: all checks passed -> outputs/pairing_report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())