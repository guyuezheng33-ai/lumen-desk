# -*- coding: utf-8 -*-
"""修复步骤覆盖率：按"关键动作词表"判定，可复算。

旧实现是拿标准答案每一步的前 6 个字去产出文本里做子串匹配，两个问题：
1. 位置依赖 —— 只要把标准步骤原文背下来，覆盖率必然 1.0，等于在测"抄得像不像"；
2. 语言依赖 —— 中文 6 字截断在英文步骤上直接失效，跨语言工单被系统性低估。

新规则（词表随数据交付，见 data/action_vocab.json 的 rules 字段）：
- 每个根因拆 3 个关键动作组，权重相同；覆盖率 = 命中的组数 / 3；
- 判定对象是工单的真实根因，即"这单真正该做的动作有没有做到"；
- 中文短语做去空格子串匹配（≥3 汉字）；英文按词序列连续匹配、不做词干化；
- 词表不进入任何臂的模型输入，只用于评分。
"""
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VOCAB_PATH = os.path.join(ROOT, "data", "action_vocab.json")

CJK = re.compile(r"[\u4e00-\u9fff]")
_PUNCT = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")

_CACHE = {}


def load_vocab(path=None):
    path = path or VOCAB_PATH
    if path not in _CACHE:
        with open(path, encoding="utf-8") as f:
            _CACHE[path] = json.load(f)
    return _CACHE[path]


def normalize(text):
    """小写、全角转半角、标点统一成空格、压缩空白。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    return _PUNCT.sub(" ", t).strip()


def _has_cjk(s):
    return bool(CJK.search(s))


def match_phrase(text_norm, phrase_norm):
    """中文去空格子串；英文按词序列连续匹配。"""
    if not phrase_norm:
        return False
    if _has_cjk(phrase_norm):
        return phrase_norm.replace(" ", "") in text_norm.replace(" ", "")
    want = phrase_norm.split()
    if not want:
        return False
    have = text_norm.split()
    n = len(want)
    return any(have[i:i + n] == want for i in range(len(have) - n + 1))


def score_steps(steps, root_cause, vocab=None):
    """返回 {coverage, matched, total, missing, detail, vocab_version}。"""
    vocab = vocab or load_vocab()
    groups = (vocab.get("root_causes", {}).get(root_cause) or {}).get("groups", [])
    text_norm = normalize(" ".join(steps or []))
    matched, hits = [], []
    for g in groups:
        for phrase in list(g.get("zh", [])) + list(g.get("en", [])):
            pn = normalize(phrase)
            # 中文最短 3 字，避免单字/双字噪声（英文按整词，不受此限）
            if _has_cjk(pn) and len(pn.replace(" ", "")) < 3:
                continue
            if match_phrase(text_norm, pn):
                matched.append(g["id"])
                hits.append({"group": g["id"], "phrase": phrase})
                break
    total = len(groups)
    coverage = round(len(matched) / total, 3) if total else 0.0
    return {
        "coverage": coverage,
        "matched": matched,
        "total": total,
        "missing": [g["id"] for g in groups if g["id"] not in matched],
        "hits": hits,
        "detail": f"{len(matched)}/{total}:" + ",".join(matched),
        "vocab_version": vocab.get("version", "unknown"),
    }


def self_check(vocab=None):
    """词表自身的可判别性检查：标准答案应 3/3，别人的答案应基本不到 3/3。

    返回 {ok, canonical_min, cross_max, cells}。
    - canonical_min：16 个根因用各自标准步骤打分，最低分（应为 1.0）
    - cross_max：用别的根因的标准步骤去评某根因，最高分（应明显小于 1.0）
    """
    vocab = vocab or load_vocab()
    rc_path = os.path.join(ROOT, "data", "root_causes.json")
    with open(rc_path, encoding="utf-8") as f:
        rc = json.load(f)
    codes = [c for c in vocab["root_causes"] if c in rc]
    canonical = {}
    for code in codes:
        steps = rc[code].get("steps_zh") or rc[code].get("steps") or []
        canonical[code] = score_steps(steps, code, vocab)["coverage"]
    cross_max, worst = 0.0, None
    cells = []
    for target in codes:
        for donor in codes:
            if donor == target:
                continue
            steps = rc[donor].get("steps_zh") or rc[donor].get("steps") or []
            c = score_steps(steps, target, vocab)["coverage"]
            cells.append({"donor": donor, "target": target, "coverage": c})
            if c > cross_max:
                cross_max, worst = c, (donor, target)
    return {
        "ok": min(canonical.values()) >= 1.0 and cross_max < 1.0,
        "canonical_min": min(canonical.values()),
        "cross_max": cross_max,
        "cross_max_pair": worst,
        "n_codes": len(codes),
        "cells": cells,
    }


if __name__ == "__main__":
    chk = self_check()
    print(f"词表版本 {load_vocab()['version']}，根因 {chk['n_codes']} 个")
    print(f"标准答案最低覆盖 {chk['canonical_min']:.2f}（应 >= 1.00）")
    print(f"串根因最高覆盖 {chk['cross_max']:.2f} {chk['cross_max_pair']}（应 < 1.00）")
    print("自检:", "PASS" if chk["ok"] else "FAIL")
    if not chk["ok"]:
        raise SystemExit(1)