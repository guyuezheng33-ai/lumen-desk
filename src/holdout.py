# -*- coding: utf-8 -*-
"""T3 holdout 划分：48 张里锁死 12 张，永不参与记忆写入。

为什么不是"随机抽 12 张"就完事
--------------------------------
本项目的复用是按**根因**匹配的（`Pipeline._evidence_agrees` 用分类结果 + 判别信号），
不是按工单 id 匹配。所以随便抽 12 张会出现两种坏情况：

1. 抽走某根因的**全部**工单 → 开发集里没有这个根因的卡，holdout 永远不可能复用，
   测出来的"没有改善"是划分造成的，不是方法造成的；
2. 只抽走重复单却把它的来源单留在开发集（或反过来）→ 开发集的复用结构被破坏，
   主实验的复用率会莫名其妙掉一截。

所以这里的规则是：**按"来源单 + 它的重复单"成对锁**，且每对来自不同根因。
每个富根因（有 2 组重复对的根因）锁 1 对（2 张），6 个根因 × 2 张 = 12 张。
锁完以后：每个被锁的根因在开发集里仍留有工单（→ 卡还在，复用有路可走），
开发集里的其余 10 组重复对完整无损（→ 主实验的复用率不受影响）。

确定性：排序全部基于 `sha256(salt|key)`，同样输入永远得到同样划分，
换机器、换 Python 版本都一样。划分结果落盘到 `outputs/holdout_split.json`，
测试读盘核对，不靠"我记得当时抽了哪 12 张"。
"""
import hashlib
import json
import os

SALT = "lumen-holdout-v1"
N_HOLDOUT = 12


def _h(key, salt=SALT):
    return hashlib.sha256(f"{salt}|{key}".encode("utf-8")).hexdigest()


def _pairs_by_root_cause(tickets):
    """{root_cause: [(source_id, repeat_id), ...]}，只保留有重复对的根因。"""
    by_id = {t["id"]: t for t in tickets}
    out = {}
    for t in tickets:
        if not t.get("is_repeat"):
            continue
        src = t.get("repeat_of")
        if not src or src not in by_id:
            continue
        rc = t["ground_truth_root_cause"]
        out.setdefault(rc, []).append((src, t["id"]))
    return out


def choose(tickets, n=N_HOLDOUT, salt=SALT):
    """返回 (dev_ids, holdout_ids, meta)。纯函数，无副作用。"""
    if n % 2:
        raise ValueError("holdout 必须按成对锁，n 必须是偶数")
    pairs = _pairs_by_root_cause(tickets)
    by_id = {t["id"]: t for t in tickets}
    rc_size = {}
    for t in tickets:
        rc_size[t["ground_truth_root_cause"]] = rc_size.get(t["ground_truth_root_cause"], 0) + 1

    # 只从"锁完还剩至少 1 张"的根因里选：否则该根因在开发集里一张不剩，
    # holdout 的复用它永远测不到（测出来的"没改善"是划分造成的）。
    eligible = {rc: pl for rc, pl in pairs.items() if rc_size.get(rc, 0) >= 3}

    # 根因排序：哈希决定顺序；同一根因内的两组对也按哈希排序
    ranked = sorted(eligible, key=lambda rc: _h(f"rc|{rc}", salt))
    need_pairs = n // 2
    if len(ranked) < need_pairs:
        raise ValueError(f"可锁的根因不足：需要 {need_pairs} 个，只有 {len(ranked)} 个")

    holdout, used_rc = [], []
    for rc in ranked:
        if len(holdout) // 2 >= need_pairs:
            break
        pair = sorted(pairs[rc], key=lambda p: _h(f"pair|{p[0]}|{p[1]}", salt))[0]
        # 陷阱单不进 holdout：陷阱是闸门的演示对象，留在开发集
        if any(by_id[i].get("is_trap") for i in pair):
            continue
        holdout.extend(pair)
        used_rc.append(rc)

    holdout_ids = [i for pair in zip(holdout[0::2], holdout[1::2]) for i in pair]
    holdout_set = set(holdout_ids)
    dev_ids = [t["id"] for t in tickets if t["id"] not in holdout_set]

    # ---- 划分自检（写死在代码里，不靠调用方记得检查）----
    assert len(holdout_ids) == n, f"holdout 应为 {n} 张，实际 {len(holdout_ids)}"
    assert len(holdout_set) == n, "holdout 有重复 id"
    assert not (holdout_set & set(dev_ids)), "holdout 与开发集重叠"
    assert len(dev_ids) + n == len(tickets), "两边加起来必须等于全集"
    for i in holdout_ids:
        assert not by_id[i].get("is_trap"), f"陷阱单 {i} 不应进 holdout"
    dev_rc = {by_id[i]["ground_truth_root_cause"] for i in dev_ids}
    for i in holdout_ids:
        rc = by_id[i]["ground_truth_root_cause"]
        assert rc in dev_rc, f"根因 {rc} 在开发集里一张都不剩，holdout 的复用它永远测不到"

    meta = {
        "salt": salt,
        "n_holdout": n,
        "n_dev": len(dev_ids),
        "n_total": len(tickets),
        "holdout": holdout_ids,
        "dev": dev_ids,
        "pairs": [list(p) for p in zip(holdout_ids[0::2], holdout_ids[1::2])],
        "holdout_root_causes": sorted({by_id[i]["ground_truth_root_cause"] for i in holdout_ids}),
        "holdout_lang": {
            "zh": sum(1 for i in holdout_ids if by_id[i]["lang"] == "zh"),
            "en": sum(1 for i in holdout_ids if by_id[i]["lang"] == "en"),
        },
        "dev_pairs_kept": sum(1 for t in tickets
                              if t.get("is_repeat") and t["id"] in set(dev_ids)
                              and t.get("repeat_of") in set(dev_ids)),
    }
    return dev_ids, holdout_ids, meta


def split(tickets, n=N_HOLDOUT, salt=SALT):
    """返回 (dev_tickets, holdout_tickets, meta)，保持原顺序。"""
    dev_ids, hold_ids, meta = choose(tickets, n=n, salt=salt)
    by_id = {t["id"]: t for t in tickets}
    dev = [by_id[i] for i in dev_ids]
    hold = [by_id[i] for i in hold_ids]
    return dev, hold, meta


def write_meta(root, meta, filename="holdout_split.json"):
    path = os.path.join(root, "outputs", filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return path


def read_meta(root, filename="holdout_split.json"):
    with open(os.path.join(root, "outputs", filename), encoding="utf-8") as f:
        return json.load(f)