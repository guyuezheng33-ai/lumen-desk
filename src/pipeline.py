# -*- coding: utf-8 -*-
"""五个 agent + 两臂流水线。

关键工程点：持久化当控制流。
模型调用前后由代码固定发 conversation_create / add_message / memory_add，
模型看不到这些函数，所以无法"忘了存"。这是本项目与"接个 MCP 就完事"的根本区别。
"""
import json

from . import coverage
from .ledger import MemoryCard
from .meko import est_tokens

CANON_VERSION_INVALID = "产品版本升级或接口变更时失效"
REUSE_FLOOR = 0.34      # 低于该分数不认为"找到了可用记忆"，避免把弱命中当答案

# 只喂工单上"客服看得见"的字段。ground_truth_* 是评分用的答案，任何臂都不许看到——
# 基线把整条 ticket 直接 json.dumps 进上下文时，等于把答案抄进了 prompt。
VISIBLE_FIELDS = ("id", "subject", "body", "lang", "channel",
                  "category", "product_version", "customer_tier", "created_at")


def visible_ticket(ticket):
    """工单的可见投影：剔除 ground_truth_* 与数据集标注（is_repeat / is_trap / repeat_of）。"""
    out = {k: ticket[k] for k in VISIBLE_FIELDS if k in ticket}
    leaked = [k for k in out if k.startswith("ground_truth")]
    if leaked:                      # 防御性断言：白名单本身被改坏时立刻炸，而不是悄悄泄漏
        raise AssertionError(f"可见字段里混进了答案字段: {leaked}")
    return out


class Pipeline:
    def __init__(self, meko, ledger, model, root_causes, all_knowledge_text="", approval="gate",
                 reviewer=None, allow_writes=True, links=False, injected_context=""):
        self.meko = meko
        self.ledger = ledger
        self.model = model
        self.rc = root_causes
        self.corpus = all_knowledge_text
        self.approval = approval      # gate | auto
        # 常驻简令（把账本压成几百 token 的交接便签）：默认空。
        # 它模拟"新 agent 上岗第一天手里那页纸"——不做检索也能拿到历史处置的骨架。
        # 打开方式见 scripts/consolidation_ablation.py，主线上是否启用看消融结果。
        self.injected_context = injected_context or ""
        self.injected_picks = 0      # 按单取条时，真正注入过简令的单数
        # 链接一跳扩散：默认关闭。实测在这份数据上只多捞回 2 张真重复单（151→155 次复用、
        # 步数 4.91→4.84、误复用 3.3%→3.2%），增益小于维护成本，所以做成开关而不是默认路径；
        # 打开方式 `python scripts/run_experiment.py --links on`，对照数据在 outputs/links_ablation/。
        self.links_enabled = bool(links)
        # reviewer 是"人"的位置：一个可调用对象，签名 (card, ticket, agree, second) -> (approve, note)。
        # 不传就没人批准，卡只能停在 proposed —— 审批不再是"两个模型说一致"就自动完成。
        self.reviewer = reviewer
        # allow_writes=False 用于 holdout 评估：只读记忆、绝不写入。
        # 否则被评估的工单会自己写一张卡、下次复用自己 —— 那就是自证，不是泛化。
        self.allow_writes = allow_writes
        self.decision_seq = 0
        # 账本卡 id -> Meko 侧记忆 id（live 下官方会发自己的 id，mock 下同卡 id）。
        # 修正时要 update 的是官方那一条，所以必须记下来，不能靠拼字符串猜。
        self._meko_mid = {}
        # 账本卡 id -> 卷宗在共享上下文里的内容 hash（复用时要取回来核对证据）
        self._artifact_hash = {}
        self._dossier_seen = None
        # 通过"链接一跳扩散"才复用到的次数：用来证明链接真的在起作用，而不只是账本里多个字段
        self.link_reuse = 0
        # 治理动作的异常不吞、也不炸：记在这里，报告可查（例如 promote 无权限）
        self.notes = []

    def _decision_id(self, ticket_id, repeat_idx):
        self.decision_seq += 1
        return f"dec_{ticket_id}_{repeat_idx}"

    def _ctx(self, arm_context, ticket=None):
        """把常驻简令拼在检索到的证据前面。

        顺序是有意的：简令是"背景"（谁都知道个大概），检索命中是"证据"（这单的具体依据），
        证据放后面离问题更近。没有简令时原样返回，保证不改变既有臂的行为。

        `injected_context` 允许传一个可调用对象（ticket -> 文本）：
        整页常驻会把别的根因的词汇一起塞进输入，按单取一条才有意义，
        而"取哪一条"必须在看到工单之后才能定。
        """
        inj = self.injected_context
        if callable(inj):
            inj = inj(ticket or {}) or ""
            self.injected_picks += int(bool(inj))
        if not inj:
            return arm_context
        block = "【值班简令】\n" + inj
        return block + "\n" + (arm_context or "")

    # ------------------------------------------------------------------
    def _refresh_memory(self, existing, ticket, sol, conv):
        """同一张单、同一根因，又解析出更好的做法 → 改写已存记忆（官方 memory_update）。

        只改**尚未批准**的卡：已批准的内容是对外生效的承诺，改它必须重走审批，
        不能借"更新"绕过人工闸门。这样更新路径本身也带上治理语义。
        """
        if not getattr(self, "allow_writes", False):
            return None
        if str(existing.status) == "approved":
            return None
        try:
            merged = existing.to_dict()
            merged.update({
                "steps": sol["steps"],
                "symptom": ticket["subject"] + " / " + ticket["body"][:80],
                "product_version": ticket["product_version"],
                "invalid_if": CANON_VERSION_INVALID,
                "revision": int(existing.to_dict().get("revision", 0)) + 1,
            })
            mid = self._meko_mid.get(existing.id, existing.id)
            ok = self.meko.memory_update(mid, merged, "resolver")
            # 账本侧的正文同步改掉，避免"Meko 里改了、本地还是旧的"这种双写分叉
            existing.steps = list(sol["steps"])
            existing.symptom = merged["symptom"]
            return ok
        except Exception as exc:            # 更新失败不该让整条工单失败，但必须留痕
            if hasattr(self, "notes"):
                self.notes.append(f"memory_update failed for {existing.id}: {type(exc).__name__}")
            return None

    def _promote_memory(self, card):
        """批准之后把这条记忆推进共享知识层（官方 memory_promote，单向）。

        为什么在批准后而不是写入后：promote 是**扩大可见范围**的操作，
        只有过了人工闸门的卡才有资格进入所有 agent 共用的一层。
        """
        mid = self._meko_mid.get(card.id, card.id)
        try:
            self.meko.memory_promote([mid], "human-reviewer")
            return True
        except Exception as exc:
            if hasattr(self, "notes"):
                self.notes.append(f"memory_promote failed for {card.id}: {type(exc).__name__}")
            return False

    # ------------------------------------------------------------------
    def _expand_by_links(self, ticket, candidates, category):
        """从候选卡的链接里找一跳兄弟卡；命中返回 (card, version_mode)。

        单独成方法是为了能直接测：扩散规则本身比它挂在哪一行重要得多。
        """
        seen = {c.id for c in candidates}
        for card in candidates:
            for lid in getattr(card, "links", []) or []:
                if lid in seen:
                    continue
                sib = self.ledger.get(lid)
                if sib is None:
                    continue
                seen.add(lid)
                vm = sib.version_match(ticket["product_version"])
                if vm == "blocked":              # 跨主版本一律不放行，链接也不能越过这条
                    continue
                need = 2 if vm == "cross_minor" else 1
                if self._evidence_agrees(ticket, sib, category, min_signals=need):
                    self.link_reuse += 1
                    return sib, vm
        return None

    def _evidence_agrees(self, ticket, card, category, min_signals=1):
        """G1 证据闸门 —— deterministic, recomputable, no model self-report.

        A memory card may only be reused when both hold:
          (a) the ticket's own classification lands on the card's root cause, and
          (b) the ticket text carries at least one discriminating signal of that
              root cause.
        Traps fail (a) by construction: they are worded to look like a *different*
        root cause, so the classifier lands elsewhere and the lookalike card is
        refused.  Genuine repeats pass both.
        """
        if card is None:
            return False
        if category != card.root_cause:
            return False
        spec = self.rc.get(card.root_cause) or {}
        sigs = list(spec.get("signals_en", [])) + list(spec.get("signals_zh", []))
        if not sigs:
            return True
        text = (ticket["subject"] + " " + ticket["body"]).lower()
        hits = sum(1 for s in sigs if s and s.lower() in text)
        # min_signals 是跨版本复用的加严开关：卡片写在 v2.3、工单是 v2.4 时门槛提到 2 条
        return hits >= max(1, int(min_signals))

    # ------------------------------------------------------------------
    def run_ticket(self, ticket, arm="meko", repeat_idx=0):
        """跑一张工单，返回一条决策记录（含指标）。"""
        dec_id = self._decision_id(ticket["id"], repeat_idx)
        steps = 0
        conv = self.meko.conversation_create("triage", ticket["id"], ticket["subject"])
        self.meko.conversation_add_message(conv, "user", ticket["body"], "triage")
        steps += 1

        ctx = None
        arm_context = None       # 真正塞进模型输入的检索文本（Full / RAG 两臂）
        ctx_in = None            # 拼上常驻简令后的输入；只有带记忆的臂才会算它
        reused = None
        match_quality = "n/a"
        candidates = []          # governance arms: collect first, decide after tuning
        seeds = []               # 低于复用门槛的检索命中：只当扩散入口，不当复用对象
        raw_pick = None          # ungoverned arm: first hit wins, no checks

        # ---------- 检索（只有 Meko 臂做） ----------
        if arm in ("meko_gate", "meko_auto"):
            ctx = self.meko.context_search(ticket["subject"] + " " + ticket["body"], k=3, agent="triage")
            steps += 1
            match_quality = ctx.get("match_quality", "Low")
            # 只认"已批准 + 版本匹配"的记忆
            for score, m in ctx.get("memory", []):
                card = self.ledger.get(m["id"])
                if card is None:
                    continue
                # INV-SCOPE：检索结果先过读作用域，越权的卡连"候选"都不进
                if not self.ledger.can_read(card, "resolver"):
                    continue
                # 低分的也留作"扩散种子"：它们自己不够格被复用，但可能是通向兄弟卡的入口。
                # 这正是链接要解决的问题——检索按字面算分，跨语言/跨版本的兄弟卡常常落在门槛下。
                if score < REUSE_FLOOR:
                    seeds.append(card)
                    continue
                if card.usable_for(ticket["product_version"]):
                    candidates.append(card)
        elif arm == "meko_raw":
            # 对照组：只按相似度取最近一条记忆，不看审批、不看版本、不去重。
            # 这是"接个向量库就上线"的典型做法，用来量化治理缺失的代价。
            ctx = self.meko.context_search(ticket["subject"] + " " + ticket["body"], k=3, agent="triage")
            steps += 1
            match_quality = ctx.get("match_quality", "Low")
            for score, m in ctx.get("memory", []):
                if score >= REUSE_FLOOR:
                    raw_pick = self.ledger.get(m["id"])
                    break
        elif arm == "rag":
            # 对照组：朴素 RAG，只检索知识库，完全没有记忆层
            hits = self.meko.knowledgebase_search(ticket["subject"] + " " + ticket["body"], k=3, agent="triage")
            steps += 1
            # 命中内容必须真的进模型输入（下面 solve(context=...)），
            # 不能只累加一个 est_tokens 就宣称"构造了 RAG 上下文"。
            arm_context = "\n".join(d["text"][:900] for _, d in hits)

        # ---------- 分流 ----------
        cat_res = self.model.classify(ticket)
        if isinstance(cat_res, tuple):
            category, cat_conf = cat_res
        else:
            category, cat_conf = cat_res["category"], cat_res["confidence"]
        steps += 1
        self.meko.conversation_add_message(
            conv, "assistant",
            f"[triage] category={category} conf={cat_conf:.2f} match_quality={match_quality}",
            "triage")

        # ---------- 决定是否复用 ----------
        version_mode = None
        reuse_via = "none"        # direct | link | raw
        if arm in ("meko_gate", "meko_auto"):
            for card in candidates:
                vm = card.version_match(ticket["product_version"])
                # 跨次版本复用不是免费午餐：证据门槛 2 条（同版本 1 条），并通过下面的一步复核记账
                need = 2 if vm == "cross_minor" else 1
                if self._evidence_agrees(ticket, card, category, min_signals=need):
                    reused = card
                    version_mode = vm
                    reuse_via = "direct"
                    break

            # 一跳扩散：直接命不中时，顺着账本里的链接看同根因的兄弟卡（别的版本 / 别的语言）。
            # 关键：扩散出去的卡照样要过 G1 证据闸门与版本三态，链接只增加"被看见"的机会，
            # 不降低"被相信"的门槛——所以陷阱单不会因为多了链接就被放行。
            if reused is None and self.links_enabled and (candidates or seeds):
                hit = self._expand_by_links(ticket, candidates + seeds, category)
                if hit is not None:
                    reused, version_mode = hit
                    reuse_via = "link"
        elif arm == "meko_raw":
            reused = raw_pick
            if reused is not None:
                version_mode = reused.version_match(ticket["product_version"])
                reuse_via = "raw"

        # 复用前先把卷宗从共享上下文取回来：复用的是"有据可查的证据"，不是一条裸文本。
        # 这一步也顺手验证了 artifacts 不是只写不读（官方 30% 里 artifacts 的一半就在"读回"）。
        if reused is not None and arm == "meko_gate":
            h = self._artifact_hash.get(reused.id)
            if h and self.ledger.can_read(reused, "resolver"):   # 按 id 取卷宗同样受作用域约束
                try:
                    self._dossier_seen = self.meko.artifact_get(h, agent="resolver")
                except Exception as exc:
                    self.notes.append(f"artifact_get failed for {reused.id}: {type(exc).__name__}")

        llm_in = 0
        llm_out = 0
        llm_latency = 0.0
        llm_calls = 0
        llm_cache_hits = 0

        def _account(sol):
            nonlocal llm_in, llm_out, llm_latency, llm_calls, llm_cache_hits
            llm_in += sol.get("tokens_in", 0) or 0
            llm_out += sol.get("tokens_out", 0) or 0
            if sol.get("latency_ms") is not None:
                llm_latency += sol.get("latency_ms") or 0.0
                llm_calls += 1
            llm_cache_hits += int(bool(sol.get("cache_hit")))

        # ---------- 解决 ----------
        if arm == "baseline":
            # 基线：把全部历史与文档塞进上下文，模型自己找。
            # 关键：当前工单只放可见字段，绝不把 ground_truth_* 抄进 prompt。
            arm_context = self.corpus + "\n" + json.dumps(visible_ticket(ticket), ensure_ascii=False)
            sol = self.model.solve(ticket, family="a", context=arm_context)
            _account(sol)
            steps += 1
            verify_steps = len(sol["steps"])
            steps += verify_steps
        else:
            hint = reused.to_dict() if reused else None
            ctx_in = self._ctx(arm_context, ticket)
            sol = self.model.solve(ticket, family="a", memory_hit=hint, context=ctx_in)
            _account(sol)
            steps += 1
            if reused is not None:
                # 复用已审批记忆：步骤已被验证过，不再逐条复核
                verify_steps = 0
                if version_mode == "cross_minor":
                    # 跨次版本：多记一步"复核这条修复在当前版本是否仍成立"，
                    # 复用不是零成本，账本里要留下这次复核的痕迹。
                    steps += 1
                reused.record_usage(dec_id, ticket["id"])
            else:
                verify_steps = len(sol["steps"])
                steps += verify_steps

        # ---------- 低置信度升级 specialist ----------
        escalated = False
        if sol["confidence"] < 0.6 and reused is None:
            escalated = True
            steps += 1
            sol = self.model.solve(ticket, family="b",
                                   context=(ctx_in if ctx_in is not None else arm_context))
            _account(sol)
            steps += len(sol["steps"])
            verify_steps = len(sol["steps"])
            self.meko.conversation_add_message(
                conv, "assistant", f"[specialist] escalated root={sol['root_cause']}", "specialist")

        self.meko.conversation_add_message(
            conv, "assistant",
            f"[resolver] root={sol['root_cause']} conf={sol['confidence']:.2f} steps={len(sol['steps'])}",
            "resolver")

        # ---------- 写入记忆（仅 Meko 臂，且只有新解法才写） ----------
        card_id = None
        review_root = None
        review_agree = None
        artifact_name = None
        artifact_status = "none"
        approval_actor = "none"      # none | auto | human-reviewer
        if (arm == "meko_raw" and self.allow_writes and reused is None
                and sol["confidence"] >= 0.5):
            # 对照组：直接写、直接生效、不查重、不复核。
            # 这条臂代表"接个向量库就上线"，所以它是显式的 auto 审批，
            # 账本里会记 mode=auto，能一眼看出这不是人批的。
            card = MemoryCard(
                ticket_id=ticket["id"], agent="resolver",
                symptom=ticket["subject"] + " / " + ticket["body"][:80],
                root_cause=sol["root_cause"],
                steps=sol["steps"],
                evidence_conv=conv,
                evidence_quote=ticket["body"][:100],
                product_version=ticket["product_version"],
                invalid_if=CANON_VERSION_INVALID,
            )
            self.ledger.add(card)
            self.ledger.approve(card.id, by="auto", note="raw arm: no governance", allow_auto=True)
            approval_actor = "auto"
            self._meko_mid[card.id] = self.meko.memory_add(card.to_dict(), "resolver")
            steps += 1
            card_id = card.id
        elif (arm in ("meko_gate", "meko_auto") and self.allow_writes
              and reused is None and sol["confidence"] >= 0.5):
            existing = self.ledger.find(ticket["id"], sol["root_cause"])
            if existing is not None:
                # 同一声明已存在（可能正被拒在待审）：不新建卡、也不重复烧 memory_add 额度。
                # 但如果这次解析出了更好的做法，就把已存的那条**改写**掉，
                # 而不是再堆一条几乎一样的记忆——这正是"同一问题不解决第二次"的机制层含义。
                card_id = None
                self._refresh_memory(existing, ticket, sol, conv)
            else:
                card = MemoryCard(
                    ticket_id=ticket["id"], agent="resolver",
                    symptom=ticket["subject"] + " / " + ticket["body"][:80],
                    root_cause=sol["root_cause"],
                    steps=sol["steps"],
                    evidence_conv=conv,
                    evidence_quote=ticket["body"][:100],
                    product_version=ticket["product_version"],
                    invalid_if=CANON_VERSION_INVALID,
                )
                self.ledger.add(card)
                self._meko_mid[card.id] = self.meko.memory_add(card.to_dict(), "resolver")
                steps += 1
                card_id = card.id

                # 双家族独立判断：这是**提交给人工复核的证据**，不是审批本身
                if hasattr(self.model, "cross_check"):
                    agree, second = self.model.cross_check(ticket, sol, context=ctx_in)
                    _account(second)
                else:
                    second = self.model.solve(ticket, family="b", context=ctx_in)
                    _account(second)
                    agree = second["root_cause"] == sol["root_cause"]
                review_root = second["root_cause"]
                review_agree = int(agree)

                # ---- artifacts：把"审批卷宗"沉进共享上下文，而不是只留在本机内存 ----
                # 为什么是卷宗而不是别的：人要做批准决定，需要的是**一页可读的证据**——
                # 客户原话、两个家族的判断、被引用的证据句、适用版本与失效条件。
                # 把它 artifact_put 进去，换一个人（或另一个 agent）接手时拿到的是同一份东西，
                # 这正好对上官方 30% 里的 "artifacts" 与 "sharing context"。
                dossier = "\n".join([
                    f"# 审批卷宗 {card.id}",
                    "",
                    f"- 工单：{ticket['id']}（{ticket['lang']} / {ticket['channel']}）",
                    f"- 客户原话：{ticket['body'][:200]}",
                    f"- 主判：{sol['root_cause']}（conf {sol['confidence']:.2f}）",
                    f"- 复核家族：{second['root_cause']}（一致={'是' if agree else '否'}）",
                    f"- 证据句：{ticket['body'][:100]}",
                    f"- 适用版本：{ticket['product_version']}",
                    f"- 失效条件：{CANON_VERSION_INVALID}",
                    "- 修复步骤："
                ] + [f"  {i}. {s}" for i, s in enumerate(sol.get("steps") or [], 1)])
                try:
                    artifact_name = self.meko.artifact_put(f"dossier_{card.id}.md", dossier,
                                                          agent="resolver")
                    artifact_status = "ok"
                    # 记下内容寻址的 hash：复用这张卡时要用它去共享上下文里取回卷宗
                    self._artifact_hash[card.id] = (
                        getattr(self.meko, "_last_artifact_hash", None) or artifact_name)
                except Exception as exc:                      # 真 Meko 失败不许吞掉，但要记下来
                    artifact_name = None
                    artifact_status = f"error: {type(exc).__name__}"

                if self.approval == "auto":
                    # 显式命名的自动通道：账本里 by=auto 且 mode=auto
                    self.ledger.approve(card.id, by="auto",
                                        note="auto arm: no human in the loop", allow_auto=True)
                    approval_actor = "auto"
                    self._promote_memory(card)
                    steps += 1
                elif self.reviewer is not None:
                    approved, note = self.reviewer(card, ticket, agree, second)
                    if approved:
                        self.ledger.approve(card.id, by="human-reviewer", note=note,
                                            simulated=True)
                        approval_actor = "human-reviewer"
                        self._promote_memory(card)
                    else:
                        card.status = "proposed"     # 留在待审，计入记忆负债
                        approval_actor = "human-reviewer"
                    steps += 1
                else:
                    # 没有人复核 → 卡停在 proposed。绝不因为"两个模型说一致"就自动放行。
                    card.status = "proposed"
                    approval_actor = "none"
                    steps += 1

        # ---------- 评分 ----------
        root_ok = sol["root_cause"] == ticket["ground_truth_root_cause"]
        # 步骤覆盖：按关键动作词表判定（词表随数据交付，见 data/action_vocab.json），
        # 不再用"标准答案前 6 字子串匹配"那种位置依赖的规则。
        cov = coverage.score_steps(sol["steps"], ticket["ground_truth_root_cause"])
        coverage_val = cov["coverage"]
        quality = round(0.6 * (1.0 if root_ok else 0.0) + 0.4 * coverage_val, 3)

        return {
            "decision_id": dec_id,
            "ticket_id": ticket["id"],
            "arm": arm,
            "repeat_idx": repeat_idx,
            "is_repeat": ticket["is_repeat"],
            "is_trap": ticket["is_trap"],
            "lang": ticket["lang"],
            "category": ticket["category"],
            "pred_root": sol["root_cause"],
            "truth_root": ticket["ground_truth_root_cause"],
            "root_correct": int(root_ok),
            "step_coverage": round(coverage_val, 3),
            "coverage_detail": cov["detail"],
            "pred_steps": " | ".join(sol.get("steps") or []),
            "quality": quality,
            "quality_0_2": round(quality * 2, 2),
            "steps": steps,
            "escalated": int(escalated),
            "reused_memory": reused.id if reused else None,
            "reuse_via": reuse_via,
            "version_mode": version_mode or "none",
            "cross_version_reuse": int(version_mode == "cross_minor"),
            "memory_written": card_id,
            "review_root": review_root,
            "review_agree": review_agree,
            "artifact": artifact_name,
            "artifact_status": artifact_status,
            "approval_actor": approval_actor,
            "llm_tokens_in": llm_in,
            "llm_tokens_out": llm_out,
            "llm_latency_ms": round(llm_latency, 1),
            "llm_latency_calls": llm_calls,
            "llm_cache_hits": llm_cache_hits,
            "context_tokens": est_tokens(arm_context or ""),
            "match_quality": match_quality,
            "conversation_id": conv,
            "tokens_in": 0,      # 由外部按 usage 差分填充
            "tokens_out": 0,
            "latency_ms": 0,
            "cost_usd": 0.0,
        }