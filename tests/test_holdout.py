# -*- coding: utf-8 -*-
"""T3 holdout 的防泄漏测试。

T3 的结论只有一条腿站着：**12 张 holdout 从没被写过记忆**。
这条腿断了（比如某次改动让主实验顺手把 holdout 也学了），
"有记忆 vs 无记忆"的差值就变成"自己抄自己"，整个 T3 作废。

所以这里不测"结果好不好"，只测**边界有没有被跨过**：
1. 划分本身：12/36、不重叠、陷阱不进、每个被锁根因在开发集里还有留底；
2. 开发集跑完，账本里没有一张卡的 ticket_id 落在 holdout，usage 里也没有；
3. `outputs/ledger_gate.json` / `ledger_auto.json`（主实验产物）同样干净；
4. 评估态（allow_writes=False）跑 holdout，卡片数一张不增、Meko 侧记忆一条不增。
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import holdout                                  # noqa: E402
from src.ledger import Ledger                             # noqa: E402
from src.llm import build_llm                             # noqa: E402
from src.meko import build_client                         # noqa: E402
from src.pipeline import Pipeline                         # noqa: E402
from src.review import SimulatedReviewer                  # noqa: E402


def _tickets():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        return json.load(f)["tickets"]


def _root_causes():
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        return json.load(f)


def _kb_dir():
    return os.path.join(ROOT, "data", "knowledge")


def _corpus():
    out = ""
    for fn in sorted(os.listdir(_kb_dir())):
        if fn.endswith(".md"):
            with open(os.path.join(_kb_dir(), fn), encoding="utf-8") as f:
                out += f.read() + "\n"
    return out


def _build_dev_pipeline(allow_writes=True):
    rc = _root_causes()
    meko = build_client("mock", knowledge_dir=_kb_dir(), root_causes=rc)
    ledger = Ledger()
    model = build_llm("stub", os.path.join(ROOT, "data", "root_causes.json"), use_cache=False)
    pipe = Pipeline(meko, ledger, model, rc, all_knowledge_text=_corpus(),
                    approval="gate", reviewer=SimulatedReviewer(), allow_writes=allow_writes)
    return pipe, meko, ledger


# ---------------------------------------------------------------- 划分本身
def test_split_shape_is_12_and_36():
    tickets = _tickets()
    dev, hold, meta = holdout.split(tickets)
    assert len(hold) == 12 and len(dev) == 36
    assert len({t["id"] for t in hold} | {t["id"] for t in dev}) == 48
    assert not ({t["id"] for t in hold} & {t["id"] for t in dev})
    assert meta["n_holdout"] == 12 and meta["n_dev"] == 36


def test_split_never_puts_a_trap_in_holdout():
    dev, hold, _ = holdout.split(_tickets())
    assert [t["id"] for t in hold if t["is_trap"]] == []
    assert sum(1 for t in dev if t["is_trap"]) == 8      # 8 张陷阱全留在开发集


def test_every_holdout_root_cause_still_has_a_dev_ticket():
    """否则该根因在开发集没有卡，holdout 不可能复用，"没改善"是划分造成的。"""
    dev, hold, _ = holdout.split(_tickets())
    dev_rc = {t["ground_truth_root_cause"] for t in dev}
    for t in hold:
        assert t["ground_truth_root_cause"] in dev_rc


def test_split_is_deterministic_and_salt_sensitive():
    tickets = _tickets()
    _, h1, _ = holdout.split(tickets)
    _, h2, _ = holdout.split(tickets)
    assert [t["id"] for t in h1] == [t["id"] for t in h2]
    _, h3, _ = holdout.split(tickets, salt="another-salt")
    assert [t["id"] for t in h3] != [t["id"] for t in h1]


def test_holdout_pairs_keep_their_source_in_the_same_side():
    """按"来源单+重复单"成对锁：不许出现"重复单被锁、来源单留在开发集"的半对。"""
    dev, hold, meta = holdout.split(_tickets())
    dev_ids = {t["id"] for t in dev}
    for t in hold:
        if t["is_repeat"]:
            assert t["repeat_of"] in {x["id"] for x in hold}, \
                f"{t['id']} 被锁进 holdout，但它的来源 {t['repeat_of']} 留在了开发集"
    for t in dev:
        if t["is_repeat"]:
            assert t["repeat_of"] in dev_ids, \
                f"{t['id']} 留在开发集，但它的来源 {t['repeat_of']} 被锁走了（开发集复用结构被破坏）"


# ---------------------------------------------------------------- 跑起来之后的边界
def test_dev_run_never_writes_a_holdout_card():
    tickets = _tickets()
    dev, hold, _ = holdout.split(tickets)
    hold_ids = {t["id"] for t in hold}
    pipe, meko, ledger = _build_dev_pipeline(allow_writes=True)
    for t in dev:
        pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)

    assert ledger.cards, "开发集应当写出卡片，否则这个测试什么都没证明"
    bad_cards = [c.id for c in ledger.cards.values() if c.ticket_id in hold_ids]
    assert bad_cards == [], f"holdout 工单被写进了账本: {bad_cards}"

    bad_usage = [(c.id, u["ticket_id"]) for c in ledger.cards.values()
                 for u in c.usage if u["ticket_id"] in hold_ids]
    assert bad_usage == [], f"holdout 工单出现在 usage 记录里: {bad_usage}"

    if hasattr(meko, "memories"):        # MockMeko 才有本地记忆列表；LiveMeko 无从检查
        leaked = [m.get("ticket_id") for m in meko.memories if m.get("ticket_id") in hold_ids]
        assert leaked == [], f"holdout 工单被写进了 Meko: {leaked}"


def test_eval_mode_blocks_all_writes():
    """allow_writes=False：跑 holdout 一张卡都不许新增。"""
    _, hold, _ = holdout.split(_tickets())
    pipe, meko, ledger = _build_dev_pipeline(allow_writes=False)
    before_cards, before_memos = len(ledger.cards), len(getattr(meko, "memories", []))
    for t in hold:
        pipe.run_ticket(t, arm="meko_gate", repeat_idx=0)
    assert len(ledger.cards) == before_cards
    assert len(getattr(meko, "memories", [])) == before_memos


@pytest.mark.parametrize("fname", ["ledger_gate.json", "ledger_auto.json"])
def test_shipped_ledgers_contain_no_holdout_ticket(fname):
    """主实验产物（已入库的 ledger_*.json）里不许出现 holdout 工单。

    这份断言是"评委可以自己验"的那种：clone 下来读两个 json 就行。
    """
    path = os.path.join(ROOT, "outputs", fname)
    if not os.path.exists(path):
        pytest.skip(f"{fname} 还没生成（先跑 run_experiment.py）")
    hold_ids = set(holdout.choose(_tickets())[1])
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    cards = data.get("cards") or []
    assert cards, f"{fname} 里没有卡片，说明实验没跑成功"
    bad = [c["id"] for c in cards if c.get("ticket_id") in hold_ids]
    assert bad == [], f"{fname} 里出现了 holdout 工单写的卡: {bad}"
    bad_usage = [(c["id"], u.get("ticket_id")) for c in cards
                 for u in (c.get("usage") or []) if u.get("ticket_id") in hold_ids]
    assert bad_usage == [], f"{fname} 的 usage 里出现了 holdout 工单: {bad_usage}"


def test_holdout_split_file_matches_code():
    """落盘的划分必须等于代码算出来的划分（防止有人手改 json 让 holdout 变简单）。"""
    path = os.path.join(ROOT, "outputs", "holdout_split.json")
    if not os.path.exists(path):
        pytest.skip("holdout_split.json 还没生成")
    with open(path, encoding="utf-8") as f:
        on_disk = json.load(f)
    _, hold_ids, meta = holdout.choose(_tickets())
    assert on_disk["holdout"] == hold_ids, "outputs/holdout_split.json 与代码算出的划分不一致"
    assert on_disk["salt"] == meta["salt"]