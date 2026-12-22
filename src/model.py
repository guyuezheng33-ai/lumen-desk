# -*- coding: utf-8 -*-
"""模型替身（stub）。

它不调用任何 LLM，目的是让整条流水线在没有 API key 的情况下也能跑通、也能产出
可复现的数字结构。真实模型接进来时，把 solve() 换成你的 LLM 调用即可，pipeline 不用改。

两个"模型家族"用来模拟双模型交叉验证（审批闸门的依据）：
- family="a"：读标题 + 正文，按关键词命中计数，容易被表层措辞带偏；
- family="b"：只读正文，偏好长关键词与版本/等级线索，更容易看穿表层措辞。

family="a" 有 18% 的确定性错误注入（按 ticket id 哈希），用于制造"错误记忆"，
从而让"审批闸门 vs 自动通过"的差异可被量化，而不是讲故事。
"""
import hashlib
import json


def _stable_bucket(text, buckets=100):
    h = hashlib.md5(text.encode("utf-8")).hexdigest()
    return int(h[:8], 16) % buckets


class StubModel:
    def __init__(self, root_causes_path):
        with open(root_causes_path, encoding="utf-8") as f:
            self.rc = json.load(f)

    # ---------------- 打分 ----------------
    def _score(self, text, family, context=None):
        """题干命中为主，检索到的上下文只补题干没给出的证据（权重 0.35）。

        为什么上下文必须有作用：如果桩模型完全无视 context，那"全量塞进去"和
        "RAG 命中三条"产出的东西一模一样，两条对照臂就是空的——省 token 的
        结论也就不成立。这里让上下文带弱证据，既保留确定性，又让两条臂真正不同。
        同一关键词在题干已命中时不再从上下文重复计分（避免把同一句话数两遍）。
        """
        text_l = text.lower()
        ctx_l = (context or "").lower()
        scores = {}
        for rc, spec in self.rc.items():
            # signals = discriminating words (unique to this root cause);
            # keywords = symptom words shared across a category.  Classify on
            # signals when present, fall back to keywords for older datasets.
            # 去重是必须的：像 '688' 这类词同时出现在 en 与 zh 两张表里，
            # 不去重会被数两遍，把"表面线索"的权重凭空放大一倍。
            kws = list(dict.fromkeys(
                (w or "").lower() for w in
                (spec.get("signals_en", []) + spec.get("signals_zh", [])))) \
                or list(dict.fromkeys(
                    (w or "").lower() for w in
                    (spec.get("keywords_en", []) + spec.get("keywords_zh", []))))
            s = 0.0
            for kw in kws:
                k = kw.lower()
                if not k:
                    continue
                # family b 更看重长关键词（更具体的证据）
                w = 2.0 if (family == "b" and len(k) >= 6) else 1.0
                if k in text_l:
                    s += w
                elif ctx_l and k in ctx_l:
                    s += w * 0.35
            scores[rc] = s
        total = sum(scores.values()) or 1.0
        return {k: round(v / total, 4) for k, v in scores.items()}

    def classify(self, ticket):
        """粗分类：用于 triage，只影响路由，不影响最终根因判定。"""
        scores = self._score(ticket["subject"] + " " + ticket["body"], "a")
        best = max(scores, key=scores.get)
        return best, scores[best]

    def solve(self, ticket, family="a", memory_hit=None, context=None):
        """返回根因、修复步骤、置信度。memory_hit 是已批准的账本记忆（可选）。"""
        if memory_hit is not None:
            return {
                "root_cause": memory_hit["root_cause"],
                "steps": list(memory_hit["steps"]),
                "confidence": 0.93,
                "runner_up": None,
                "source": "memory",
                "memory_id": memory_hit["id"],
            }

        text = (ticket["subject"] + " " + ticket["body"]) if family == "a" else ticket["body"]
        scores = self._score(text, family, context=context)
        ranked = sorted(scores.items(), key=lambda x: -x[1])
        best, second = ranked[0], ranked[1]

        # family a 的错误注入：18% 的工单会被第二候选骗到
        if family == "a" and _stable_bucket(ticket["id"], 100) < 18:
            best = second

        rc = best[0]
        spec = self.rc[rc]
        conf = round(min(0.95, 0.45 + best[1] * 1.4), 3)
        return {
            "root_cause": rc,
            "steps": list(spec["steps"]),
            "confidence": conf,
            "runner_up": second[0] if second[1] > 0 else None,
            "runner_up_score": second[1],
            "source": f"model_{family}",
            "memory_id": None,
        }