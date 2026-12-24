# -*- coding: utf-8 -*-
"""记忆账本：把"记忆"当资产管，而不是当只增不减的向量库。

四个强制字段（缺一不可入库）：source / evidence / expiry / usage。
两个自造指标：记忆负债率 debt_ratio、污染半径 contamination_radius。
"""
import json
import os
import uuid
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _major(version):
    """'v2.3' -> 'v2'；解析不了就返回空串（宁可判 blocked，也不猜）。"""
    if not version or not isinstance(version, str):
        return ""
    return version.split(".")[0].strip().lower()


class MemoryCard:
    """一条修复记忆。字段设计对应官方 30% 里的 memory + artifacts + traces 三块。"""

    FIELDS = ("symptom", "root_cause", "steps", "evidence_quote",
              "product_version", "invalid_if")

    def __init__(self, ticket_id, agent, symptom, root_cause, steps,
                 evidence_conv, evidence_quote, product_version, invalid_if,
                 status="proposed", card_id=None, scope="fleet", owner=None):
        missing = [f for f, v in (("symptom", symptom), ("root_cause", root_cause),
                                  ("steps", steps), ("evidence_quote", evidence_quote),
                                  ("product_version", product_version),
                                  ("invalid_if", invalid_if)) if not v]
        if missing:
            raise ValueError(f"记忆卡缺字段，不允许入库: {missing}")
        self.id = card_id or f"mem_{uuid.uuid4().hex[:8]}"
        self.ticket_id = ticket_id
        self.agent = agent
        self.created_at = now_iso()
        self.symptom = symptom
        self.root_cause = root_cause
        self.steps = list(steps)
        self.evidence = {"conversation_id": evidence_conv, "quote": evidence_quote}
        self.product_version = product_version
        self.invalid_if = invalid_if
        self.status = status          # proposed | approved | disputed | revoked
        # 可见作用域（ACL）：agent=只有写它的 agent 能读；fleet=内部所有 agent 能读；
        # tenant=需要租户级权限（auditor / human-reviewer / librarian）才能读。
        # 依据：2026 年《Governed Shared Memory for Multi-Agent LLM Systems》把"检索不得越出
        # 请求者作用域"形式化为 INV-SCOPE，并指出真实系统的泄漏点常在"按 id 直取"那条路上。
        self.scope = scope
        self.owner = owner or agent
        self.approvals = []           # [{by, at, note}]
        self.usage = []               # [{decision_id, ticket_id, at}]
        self.revocations = []         # [{at, reason, affected}]
        self.disputes = []            # [{at, by, against, reason}] 两条互相矛盾的声明
        # 链接式记忆（A-MEM / Graphiti 的做法）：同根因但不同版本、或不同语言的卡互链。
        # 单独一张卡只能回答"这单见过没有"；有链接才能回答"这类问题在别的版本/语言里长什么样"。
        self.links = []

    # ---- 生命周期 ----
    def approve(self, by, note="", mode="human", simulated=False):
        """by 是审批动作的发起人；mode=human|auto 由 ledger 层判定后传入（见 Ledger.approve）。"""
        self.status = "approved"
        self.approvals.append({"by": by, "at": now_iso(), "note": note,
                               "mode": mode, "simulated": bool(simulated)})

    def dispute(self, against, reason, by="auditor"):
        """两条 agent 对同一工单给出不同根因：谁都不许直接生效，先挂争议。"""
        self.status = "disputed"
        self.disputes.append({"at": now_iso(), "by": by, "against": against, "reason": reason})
        return self

    def revoke(self, reason, actor="auditor"):
        self.status = "revoked"
        self.revocations.append({"at": now_iso(), "reason": reason, "actor": actor})

    def is_auto_approved(self):
        return any(a.get("mode") == "auto" for a in self.approvals)

    def usable_for(self, product_version):
        """过期判断：版本不符直接不可用，这一条挡掉最常见的复用事故。"""
        return self.version_match(product_version) in ("exact", "cross_minor")

    def version_match(self, product_version):
        """版本关系三态，而不是布尔。

        现实里的重复工单经常发生在一次小版本升级之后（本项目 16 组重复对里 10 组跨 v2.3/v2.4）。
        一刀切"版本不符不可用"会把这类真实重复全部拒掉，等于宣称系统只在大版本不变时才有用；
        反过来无条件放行，则是拿 v2.3 的修复去回答 v2.4 的客户。

        所以这里分三态：
          exact       —— 版本完全一致，正常复用；
          cross_minor —— 同一主版本、次版本不同，允许复用但**必须加严**（见 pipeline：证据门槛翻倍 + 记一步复核）；
          blocked     —— 跨主版本，或卡片未批准，直接拒绝。
        """
        if self.status != "approved":
            return "blocked"
        if product_version == self.product_version:
            return "exact"
        if _major(product_version) and _major(product_version) == _major(self.product_version):
            return "cross_minor"
        return "blocked"

    def record_usage(self, decision_id, ticket_id):
        self.usage.append({"decision_id": decision_id, "ticket_id": ticket_id, "at": now_iso()})

    def to_dict(self):
        return {
            "id": self.id, "ticket_id": self.ticket_id, "agent": self.agent,
            "created_at": self.created_at, "symptom": self.symptom,
            "root_cause": self.root_cause, "steps": self.steps,
            "evidence": self.evidence, "product_version": self.product_version,
            "invalid_if": self.invalid_if, "status": self.status,
            "approvals": self.approvals, "usage": self.usage, "revocations": self.revocations,
            "disputes": self.disputes, "links": self.links,
            "scope": self.scope, "owner": self.owner,
        }


class Ledger:
    """权限矩阵：写记忆与冲销记忆不是同一个权限。

    现实里"谁能改知识库"和"谁能删知识库"必须是两拨人，否则一次误操作就能
    把整库的正确知识清空。这里把它写成代码里的硬约束，而不是文档里的建议。
    """
    WRITE_ROLES = {"resolver", "librarian", "human-reviewer", "injector"}
    REVOKE_ROLES = {"auditor", "human-reviewer", "injector"}
    # 审批（promote）只能由人完成；模型一致不是审批人。
    # injector 是数据迁移/导入的运维角色，走同一条审计记录，不代表模型可以自批。
    APPROVE_ROLES = {"human-reviewer", "librarian", "injector"}
    AUTO_ACTOR = "auto"

    def __init__(self, path=None):
        self.path = path
        self.cards = {}

    # ---- 写入 ----
    def add(self, card: MemoryCard, actor="resolver"):
        if actor not in self.WRITE_ROLES:
            raise PermissionError(f"{actor} 无写记忆权限（需要 {sorted(self.WRITE_ROLES)}）")
        self.cards[card.id] = card
        self._link(card)
        return card

    def _link(self, card, cap=8):
        """写入时建链：同根因、但版本或症状表述不同的卡互链（双向、去重、限量）。

        为什么要链接而不是只扩充候选池：客服现场真正难的不是"这单见过没有"，
        而是"这单在 v2.3 上出现过、现在升到 v2.4 了，上次的做法还成立吗"。
        链接把这类关系显式写进账本，检索时才能一跳扩散；而且扩散出去的卡
        仍然要过 G1 证据闸门与版本三态，所以链接只增加"被看见"的机会，不降低"被相信"的门槛。
        """
        for other in self.cards.values():
            if other.id == card.id or other.root_cause != card.root_cause:
                continue
            same_wording = other.symptom[:12] == card.symptom[:12]
            if other.product_version == card.product_version and same_wording:
                continue
            if len(card.links) >= cap or len(other.links) >= cap:
                continue
            if other.id not in card.links:
                card.links.append(other.id)
            if card.id not in other.links:
                other.links.append(card.id)
        return card.links

    def get(self, card_id):
        return self.cards.get(card_id)

    def add_idempotent(self, card, actor="resolver"):
        """并发安全写入：同一 (ticket, root_cause) 只落一张卡。

        多个 agent 同时处理同一张单时，没有这条约束就会写出 N 张重复卡；
        官方 `memory_add` 本身不去重（见 F4），所以幂等必须在账本层做。
        返回 (card, created)。
        """
        if actor not in self.WRITE_ROLES:
            raise PermissionError(f"{actor} 无写记忆权限（需要 {sorted(self.WRITE_ROLES)}）")
        existing = self.find(card.ticket_id, card.root_cause)
        if existing:
            return existing, False
        self.cards[card.id] = card
        return card, True

    def claim_conflict(self, card, against, reason="两个 agent 给出不同根因", by="auditor"):
        """写入一条与已有声明矛盾的记忆：不覆盖、不合并，挂 disputed 等人工裁决。"""
        self.add(card)
        card.dispute(against=against.id, reason=reason, by=by)
        if against.status == "approved":
            against.dispute(against=card.id, reason=reason, by=by)
        return card

    def load(self, path=None):
        """从落盘文件恢复账本（replay 用）。没有它就谈不上"断点续跑"。"""
        path = path or self.path
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for d in data.get("cards", []):
            c = MemoryCard(ticket_id=d["ticket_id"], agent=d["agent"], symptom=d["symptom"],
                           root_cause=d["root_cause"], steps=d["steps"],
                           evidence_conv=d["evidence"]["conversation_id"],
                           evidence_quote=d["evidence"]["quote"],
                           product_version=d["product_version"], invalid_if=d["invalid_if"],
                           status=d["status"], card_id=d["id"],
                           scope=d.get("scope", "fleet"), owner=d.get("owner"))
            c.created_at = d.get("created_at", c.created_at)
            c.approvals = d.get("approvals", [])
            c.usage = d.get("usage", [])
            c.revocations = d.get("revocations", [])
            c.disputes = d.get("disputes", [])
            c.links = d.get("links", [])
            self.cards[c.id] = c
        return self

    # ---- 读作用域（INV-SCOPE） ----
    LINE_ROLES = {"triage", "resolver", "specialist"}      # 一线 agent
    TENANT_ROLES = {"auditor", "human-reviewer", "librarian"}  # 有租户级读权限

    def can_read(self, card, reader="triage"):
        """这张卡该不该给这个身份的 agent 看。

        检索路径与"按 id 直取"路径都必须走这里：文献里被利用的泄漏点正是
        检索做了过滤、而按 id 取的那条路没做过滤。
        """
        if card is None:
            return False
        scope = getattr(card, "scope", "fleet") or "fleet"
        if scope == "tenant":
            return reader in self.TENANT_ROLES
        if scope == "agent":
            return reader == getattr(card, "owner", card.agent) or reader in self.TENANT_ROLES
        return True                                        # fleet：内部所有 agent 可见

    def visible(self, cards, reader="triage"):
        return [c for c in cards if self.can_read(c, reader)]

    def get_as(self, card_id, reader="triage"):
        """按 id 直取——和 get() 的区别就是这里会拒绝越权读，供业务路径统一使用。"""
        card = self.cards.get(card_id)
        if card is None:
            raise KeyError(f"账本里没有这张卡: {card_id}")
        if not self.can_read(card, reader):
            raise PermissionError(
                f"{reader} 无权读取 {card_id}（scope={getattr(card, 'scope', 'fleet')}，"
                f"owner={getattr(card, 'owner', '')}）")
        return card

    def find(self, ticket_id, root_cause):
        """幂等查找：官方 memory_add 不去重，重复写入由账本层挡住。

        同一条工单 + 同一个根因的声明只应存在一张卡；
        被拒（proposed）的声明再次出现时也不新建，避免负债率被重复计数。
        """
        for c in self.cards.values():
            if c.ticket_id == ticket_id and c.root_cause == root_cause:
                return c
        return None

    def approve(self, card_id, by="human-reviewer", note="", allow_auto=False, simulated=False):
        """审批是人的动作。

        - by ∈ APPROVE_ROLES：正常人工审批（mode=human）；simulated=True 表示这是
          实验里代替真人的评审策略，报告必须把这个标记带出来。
        - by == "auto"：自动通道，必须显式 allow_auto=True，账本记 mode=auto。
        - 其它（包括旧代码里的 "dual-model"）：直接拒绝。两个模型说一致只是证据，
          不是批准 —— 这条如果不卡死，审批闸门就退化成了"模型自己批自己"。
        """
        c = self.cards.get(card_id)
        if c is None:
            raise KeyError(f"账本里没有这张卡: {card_id}")
        if by in self.APPROVE_ROLES:
            mode = "human"
        elif by == self.AUTO_ACTOR:
            if not allow_auto:
                raise PermissionError(
                    "自动审批必须显式 allow_auto=True（并在报告里标 mode=auto）；"
                    "默认路径只能是人来 promote。")
            mode = "auto"
        else:
            raise PermissionError(
                f"{by!r} 无审批权限：审批只能由 {sorted(self.APPROVE_ROLES)} 完成；"
                f"自动通道必须显式用 actor={self.AUTO_ACTOR!r} 且 allow_auto=True。")
        c.approve(by, note, mode=mode, simulated=simulated)
        return c

    # ---- 冲销 ----
    def revoke(self, card_id, reason="wrong fix promoted", actor="auditor"):
        """冲销不是删记录：保留卡片、标记 revoked、算出污染半径。"""
        if actor not in self.REVOKE_ROLES:
            raise PermissionError(f"{actor} 无冲销权限（需要 {sorted(self.REVOKE_ROLES)}）")
        c = self.cards.get(card_id)
        if c is None:
            raise KeyError(f"账本里没有这张卡: {card_id}")
        c.revoke(reason, actor=actor)
        affected = [u for u in c.usage]
        return {
            "card_id": card_id,
            "revoked_at": now_iso(),
            "reason": reason,
            "contamination_radius": len(affected),
            "affected_decisions": [u["decision_id"] for u in affected],
            "affected_tickets": sorted({u["ticket_id"] for u in affected}),
        }

    # ---- 指标 ----
    def debt_ratio(self):
        """记忆负债率：未验证（proposed）或被冲销（revoked）的记忆占比。"""
        if not self.cards:
            return 0.0
        bad = sum(1 for c in self.cards.values() if c.status != "approved")
        return round(bad / len(self.cards), 4)

    def stats(self):
        vals = list(self.cards.values())
        by = {"approved": 0, "proposed": 0, "revoked": 0}
        for c in vals:
            by[c.status] = by.get(c.status, 0) + 1
        return {
            "total": len(vals),
            "by_status": by,
            "debt_ratio": self.debt_ratio(),
            "auto_approved": sum(1 for c in vals if c.is_auto_approved()),
            "used_in_decisions": sum(len(c.usage) for c in vals),
        }

    # ---- 落盘 ----
    def save(self, path=None):
        path = path or self.path
        if not path:
            return None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"stats": self.stats(),
                       "cards": [c.to_dict() for c in self.cards.values()]},
                      f, ensure_ascii=False, indent=2)
        return path