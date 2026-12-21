# -*- coding: utf-8 -*-
""""人"的位置：审批闸门里那个真正按按钮的人。

为什么单独一个文件：审批必须是人工动作，而实验需要一个确定性的替身。
把它写成显式对象，有以下好处：
1. 谁也拿不到"两个模型说一致 = 批准"这条捷径 —— 双模型一致只是**证据**；
2. 每次审批都会在账本里留下 `by=human-reviewer` + `simulated=true` + 策略版本，
   报告里能一眼看出这次是真人还是替身；
3. 换成真人时，只要把这个对象换成一个 UI 回调，流水线一行都不用改。

默认策略（SimulatedReviewer）刻意不是"一致就批"：
- 两个家族判断一致（证据自洽）
- 步骤不少于 2 条（可执行）
- 有证据引用（可追溯）
任何一条不满足就不批，卡片留在 proposed，计入记忆负债。
"""
POLICY_VERSION = "sim-gate-v1"


class SimulatedReviewer:
    """确定性评审替身：模拟一个"按清单逐条核对"的 L2 主管。"""

    def __init__(self, min_steps=2, require_quote=True, policy_version=POLICY_VERSION):
        self.min_steps = min_steps
        self.require_quote = require_quote
        self.policy_version = policy_version
        self.decisions = []            # [{card, approved, note}]

    def __call__(self, card, ticket, agree, second):
        steps = list(getattr(card, "steps", []) or [])
        quote = ((getattr(card, "evidence", None) or {}).get("quote") or "").strip()
        reasons = []
        if not agree:
            reasons.append("两个家族对根因判断不一致")
        if len(steps) < self.min_steps:
            reasons.append(f"步骤只有 {len(steps)} 条（要求 ≥{self.min_steps}）")
        if self.require_quote and not quote:
            reasons.append("没有证据引用")
        approved = not reasons
        note = (f"simulated reviewer {self.policy_version}: "
                + ("通过（双家族一致、步骤与证据齐备）" if approved else "退回待审：" + "；".join(reasons)))
        self.decisions.append({"card": getattr(card, "id", None), "approved": approved, "note": note})
        return approved, note

    def stats(self):
        total = len(self.decisions)
        approved = sum(1 for d in self.decisions if d["approved"])
        return {"policy": self.policy_version, "total": total, "approved": approved,
                "rejected": total - approved}