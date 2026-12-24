# -*- coding: utf-8 -*-
"""Meko 客户端：本地 Mock（可离线跑通全流程）+ 真实 REST 客户端（未实测，需对照 openapi 校验）。

设计原则（来自官方 troubleshooting）：
- 绝不依赖模型"自己决定写不写"，持久化由 pipeline 控制流强制发起；
- 每次调用都记 trace（token / 延迟 / 工具名），因为 08 的全部数字来自这里；
- Mock 与 Live 暴露同一套方法签名，切换只改 MEKO_MODE。
"""
import json
import math
import os
import re
import time
import uuid

CJK = re.compile(r"[\u4e00-\u9fff]")


def est_tokens(text: str) -> int:
    """粗糙但稳定的 token 估算：英文 ~3.8 字符/token，中文 ~1.5 字符/token。"""
    if not text:
        return 0
    cjk = len(CJK.findall(text))
    other = len(text) - cjk
    return max(1, int(other / 3.8 + cjk / 1.5) + 1)


def _tokens_of(text: str) -> set:
    """英文按词、中文按二元字组，得到用于相似度的 token 集合。"""
    text = (text or "").lower()
    words = set(re.findall(r"[a-z0-9][a-z0-9\-\.]{1,}", text))
    cjk_chars = CJK.findall(text)
    bigrams = {"".join(cjk_chars[i:i + 2]) for i in range(len(cjk_chars) - 1)}
    return words | bigrams


def cosine(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / math.sqrt(len(a) * len(b))


def quality_bucket(score: float) -> str:
    """Mock 的相似度做了 2.2 倍标定，仅用于把分数映射到官方三档，不代表真实召回率。"""
    q = min(1.0, score * 2.2)
    if q >= 0.75:
        return "High"
    if q >= 0.5:
        return "Mid"
    return "Low"


# ---------------------------------------------------------------------------
# Live 客户端错误分类（基类 MekoError，子类按 HTTP 状态 / 业务错误区分）
# ---------------------------------------------------------------------------
class MekoError(Exception):
    """LiveMeko 客户端错误基类。"""


class MekoAuthError(MekoError):
    """401/403：Authorization 或 User-Agent 缺失/无效。"""


class MekoFreeTierLimit(MekoError):
    """429 或 free_tier_limit_reached：免费额度用尽，带 retry_after（若响应里有）。"""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class MekoClientError(MekoError):
    """其它 4xx：请求本身有问题，带 status 与截断后的 body。"""

    def __init__(self, message, status=None, body=None):
        super().__init__(message)
        self.status = status
        self.body = body


class MekoServerError(MekoError):
    """5xx 或连接/传输异常。"""


# 工具名与参数以官方 MCP schema 为准，首次接入时应保存 schema hash 核对；
# 工具名集中在这张表里，一处修正即可，业务方法不用动。
TOOL_MAP = {
    "conversation_create": "conversation_create",
    "conversation_add_message": "conversation_add_message",
    "memory_add": "memory_add",
    "memory_search": "memory_search",
    "memory_update": "memory_update",
    "memory_promote": "memory_promote",
    "knowledgebase_search": "knowledgebase_search",
    "context_search": "context_search",
    "artifact_put": "artifact_put",
    "artifact_get": "artifact_get",
    "knowledgebase_upload_document": "knowledgebase_upload_document",
    "knowledgebase_document_status": "knowledgebase_document_status",
    "selflearning_status": "selflearning_status",
}


def card_text(card):
    """把一张记忆卡压成官方 memory 工具接受的**一段文本**。

    官方 ``memory_add`` 只收 ``text``（自然语言事实），不是结构化 JSON；
    所以复用时的匹配对象是这段文本，而不是本地账本字段。字段顺序固定，
    这样同一张卡每次序列化都一样，便于按文本去重与对账。
    """
    if isinstance(card, str):
        return card
    steps = card.get("steps") or []
    step_txt = "；".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    ev = card.get("evidence")
    quote = ev.get("quote", "") if isinstance(ev, dict) else (ev or "")
    return "\n".join([
        f"根因：{card.get('root_cause', '')}",
        f"症状：{card.get('symptom', '')}",
        f"适用版本：{card.get('product_version', '')}",
        f"失效条件：{card.get('invalid_if', '')}",
        f"证据：{quote}",
        f"修复步骤：{step_txt}",
    ])



class BaseMeko:
    """所有 Meko 实现的公共部分：计量、trace、artifacts。"""

    live = False        # 只有真实 MCP 客户端才是 True

    def __init__(self):
        self.usage = {"turns": 0, "context_searches": 0, "memory_searches": 0,
                      "kb_searches": 0, "memory_adds": 0, "memory_updates": 0,
                      "memory_promotions": 0, "artifact_gets": 0,
                      "kb_uploads": 0, "selflearning_checks": 0,
                      "tokens_in": 0, "tokens_out": 0}
        self.traces = []

    def _trace(self, tool, agent, detail, latency_ms, tokens):
        rec = {
            "ts": round(time.time(), 4),
            "tool": tool,
            "agent": agent,
            "detail": detail,
            "latency_ms": round(latency_ms, 1),
            "tokens": tokens,
        }
        self.traces.append(rec)
        return rec

    def artifact_put(self, name, content, agent="auditor"):
        raise NotImplementedError

    def usage_summary(self):
        return dict(self.usage)


class MockMeko(BaseMeko):
    """离线可跑的 Meko 模拟器：同样的工具语义，检索用本地相似度，数据落 JSON。"""

    def __init__(self, knowledge_dir=None, state_path=None, root_causes=None):
        super().__init__()
        self.state_path = state_path
        self.conversations = {}
        self.memories = []
        self.artifacts = {}
        self.knowledge = []
        self.kb_hashes = {}      # sha256 -> filename，保证重复上传与官方一样返回 already_uploaded
        self.kb_uploads = []
        # 根因词表用作"假的语义桥"：真实 Meko 用向量，Mock 用关键词覆盖度近似，
        # 否则中英互译的重复工单在纯词面相似度下永远是 0 分（本项目 10 组重复全是跨语言）。
        self.rc_keywords = {}
        for key, val in (root_causes or {}).items():
            self.rc_keywords[key] = {
                "en": [k.lower() for k in val.get("keywords_en", [])],
                "zh": list(val.get("keywords_zh", [])),
            }
        if knowledge_dir and os.path.isdir(knowledge_dir):
            for fn in sorted(os.listdir(knowledge_dir)):
                if fn.endswith(".md"):
                    with open(os.path.join(knowledge_dir, fn), encoding="utf-8") as f:
                        self.knowledge.append({"id": fn, "name": fn, "text": f.read()})

    # ---------------- conversations ----------------
    def conversation_create(self, agent, ticket_id, title=""):
        cid = f"conv_{uuid.uuid4().hex[:8]}"
        self.conversations[cid] = {"id": cid, "agent": agent, "ticket_id": ticket_id,
                                   "title": title, "messages": []}
        self._trace("conversation_create", agent, cid, 30, 0)
        return cid

    def conversation_add_message(self, conv_id, role, content, agent="agent"):
        conv = self.conversations[conv_id]
        # 官方行为：精确重复的消息会被丢弃
        for m in conv["messages"]:
            if m["role"] == role and m["content"] == content:
                return False
        conv["messages"].append({"role": role, "content": content, "tokens": est_tokens(content)})
        self.usage["turns"] += 1
        t = est_tokens(content)
        self.usage["tokens_in" if role == "user" else "tokens_out"] += t
        self._trace("conversation_add_message", agent, f"{conv_id}/{role}", 40, t)
        return True

    # ---------------- 打分：词面 + 根因词表桥 ----------------
    def kw_coverage(self, text, root_cause):
        """工单文本覆盖某根因关键词的比例（0–1），作为"语义"的替身。"""
        spec = self.rc_keywords.get(root_cause)
        if not spec:
            return 0.0
        low = (text or "").lower()
        best = 0.0
        for vocab in (spec["en"], spec["zh"]):
            if not vocab:
                continue
            hit = sum(1 for k in vocab if k and k in low)
            best = max(best, hit / len(vocab))
        return best

    def score_memory(self, query, card):
        """混合分：0.35 词面 + 0.65 根因关键词覆盖。

        关键词覆盖只看**工单文本**，不能把记忆卡自身的 symptom 也算进去，
        否则每张卡都能自己命中自己，分数全变 1.0。
        """
        lex = cosine(_tokens_of(query), _tokens_of(card.get("symptom", "")))
        kw = self.kw_coverage(query, card.get("root_cause", ""))
        return round(0.35 * lex + 0.65 * kw, 3)

    # ---------------- memory ----------------
    def memory_add(self, card, agent="resolver"):
        self.memories.append(dict(card))
        self.usage["memory_adds"] += 1
        self._trace("memory_add", agent, card["id"], 60, est_tokens(card.get("symptom", "")))
        return card["id"]

    def memory_update(self, memory_id, card, agent="resolver"):
        """和官方 memory_update 对齐：按 id 原地改文本，不新增一条。"""
        for i, m in enumerate(self.memories):
            if str(m.get("id")) == str(memory_id):
                merged = dict(m)
                merged.update(dict(card))
                merged["id"] = m.get("id")
                merged["revision"] = int(m.get("revision", 0)) + 1
                self.memories[i] = merged
                self.usage["memory_updates"] += 1
                self._trace("memory_update", agent, str(memory_id), 60,
                            est_tokens(merged.get("symptom", "")))
                return True
        self.usage["memory_updates"] += 1
        self._trace("memory_update", agent, f"miss:{memory_id}", 30, 0)
        return False

    def memory_promote(self, memory_ids, agent="human-reviewer"):
        ids = [str(m) for m in memory_ids]
        for m in self.memories:
            if str(m.get("id")) in ids:
                m["promoted"] = True
        self.usage["memory_promotions"] += len(ids)
        self._trace("memory_promote", agent, ",".join(ids), 50, 0)
        return {"promoted": ids}

    def artifact_get(self, content_hash, agent="auditor"):
        self.usage["artifact_gets"] += 1
        self._trace("artifact_get", agent, str(content_hash), 20, 0)
        return self.artifacts.get(content_hash)

    def knowledgebase_upload_document(self, path, agent="resolver", uploader=None):
        """本地模拟官方两步上传：按 SHA-256 去重，重复内容返回 already_uploaded。

        去重语义必须一致，否则"上传 10 份手册"在 mock 下永远成功、
        在 live 下第二次开始就 silently 不生效，报告里的数字就假了。
        """
        import hashlib
        import os
        with open(path, "rb") as f:
            blob = f.read()
        sha = hashlib.sha256(blob).hexdigest()
        name = os.path.basename(path)
        self.usage["kb_uploads"] = self.usage.get("kb_uploads", 0) + 1
        if sha in self.kb_hashes:
            self._trace("knowledgebase_upload_document", agent, f"{name} already", 10, 0)
            return {"file": name, "sha256": sha, "status": "already_uploaded"}
        self.kb_hashes[sha] = name
        self.kb_uploads.append({"file": name, "sha256": sha, "size": len(blob)})
        self.knowledge.append({"id": f"kb_{sha[:8]}", "source": name,
                               "text": blob.decode("utf-8", "ignore")})
        self._trace("knowledgebase_upload_document", agent, name, 30, est_tokens(name))
        return {"file": name, "sha256": sha, "status": "uploaded", "ingest": "indexed"}

    def knowledgebase_document_status(self, content_hash, agent="resolver"):
        name = self.kb_hashes.get(str(content_hash))
        return {"content_hash": content_hash, "status": "indexed" if name else "unknown",
                "filename": name}

    def selflearning_status(self, agent="auditor"):
        self.usage["selflearning_checks"] = self.usage.get("selflearning_checks", 0) + 1
        return {"status": "idle", "pending": 0, "cards": len(self.memories)}

    def memory_search(self, query, k=5, agent="agent"):
        self.usage["memory_searches"] += 1
        self.usage["context_searches"] += 1
        q = _tokens_of(query)
        scored = []
        for m in self.memories:
            s = self.score_memory(query, m)
            scored.append((s, m))
        scored.sort(key=lambda x: -x[0])
        top = scored[:k]
        self._trace("memory_search", agent, f"hits={len(top)}", 45, est_tokens(query))
        return top

    # ---------------- knowledge ----------------
    def knowledgebase_search(self, query, k=3, agent="agent"):
        self.usage["kb_searches"] += 1
        self.usage["context_searches"] += 1
        q = _tokens_of(query)
        scored = [(cosine(q, _tokens_of(d["text"])), d) for d in self.knowledge]
        scored.sort(key=lambda x: -x[0])
        self._trace("knowledgebase_search", agent, f"hits={len(scored[:k])}", 50, est_tokens(query))
        return scored[:k]

    # ---------------- the one call that matters ----------------
    def context_search(self, query, k=5, agent="agent"):
        """一次并行搜 memory / knowledge / conversation，返回三桶 + match_quality。"""
        self.usage["context_searches"] += 1
        q = _tokens_of(query)

        mem = []
        for m in self.memories:
            s = self.score_memory(query, m)
            mem.append((s, m))
        mem.sort(key=lambda x: -x[0])

        kb = sorted(((cosine(q, _tokens_of(d["text"])), d) for d in self.knowledge), key=lambda x: -x[0])
        conv = sorted(((cosine(q, _tokens_of(" ".join(m["content"] for m in c["messages"]))), c)
                       for c in self.conversations.values()), key=lambda x: -x[0])

        best = max([s for s, _ in mem[:k]] + [s for s, _ in kb[:k]] + [0.0])
        bucket = quality_bucket(best)
        payload_tokens = sum(est_tokens(m["symptom"]) for _, m in mem[:k]) + \
                         sum(est_tokens(d["text"][:600]) for _, d in kb[:k]) + 120
        self.usage["tokens_in"] += payload_tokens
        self._trace("context_search", agent, f"quality={bucket} mem={len(mem[:k])} kb={len(kb[:k])}",
                    70, payload_tokens)
        return {
            "memory": [(round(s, 3), m) for s, m in mem[:k]],
            "knowledge": [(round(s, 3), d) for s, d in kb[:k]],
            "conversations": [(round(s, 3), c) for s, c in conv[:k]],
            "match_quality": bucket,
            "agent_hint": "reuse" if bucket == "High" else ("verify" if bucket == "Mid" else "search"),
            "tokens": payload_tokens,
        }

    def artifact_put(self, name, content, agent="auditor"):
        """本地也按官方语义做内容寻址（sha256），这样 artifact_get 的用法在 mock 下同样成立。"""
        import hashlib
        blob = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        h = hashlib.sha256(blob).hexdigest()
        self.artifacts[name] = content
        self.artifacts[h] = content
        self._trace("artifact_put", agent, name, 40, est_tokens(content))
        return name

    def dump_state(self):
        return {
            "usage": self.usage,
            "memories": self.memories,
            "conversations": list(self.conversations.values()),
            "artifacts": sorted(self.artifacts.keys()),
            "traces": self.traces,
        }


class LiveMeko(BaseMeko):
    """真实 Meko 客户端：JSON-RPC 2.0 over HTTP POST。

    端点：https://mcp.mekodata.ai/mcp
    鉴权：请求头必须同时带 ``Authorization: Bearer <key>`` 与 ``User-Agent``，
    缺 User-Agent 会被官方服务拒绝。

    工具名与参数以官方 MCP schema 为准，首次接入时应保存 schema hash 核对；
    工具名集中在模块级常量 :data:`TOOL_MAP`，一处修正即可。

    transport 可注入：``transport(url, headers, payload) -> (status, content_type, body)``，
    不传时用 requests 走真实 HTTP，这样没有 key 也能离线跑单测。
    """

    ENDPOINT = "https://mcp.mekodata.ai/mcp"

    def __init__(self, api_key, datapack_id, user_agent="contextcon-ledger/0.1",
                 transport=None, timeout=60):
        super().__init__()
        if not api_key or not datapack_id:
            raise ValueError("LiveMeko 需要 api_key 与 datapack_id")
        self.api_key = api_key
        self.dp = datapack_id
        self.user_agent = user_agent
        self.timeout = timeout
        if transport is None:
            def _default_transport(url, headers, payload):
                import requests
                r = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                return r.status_code, r.headers.get("Content-Type", "") or "", r.text
            self._transport = _default_transport
        else:
            self._transport = transport
        self._req_id = 0
        self._conv = ""            # 当前会话 id：官方多数工具接受 conversation_id，带上便于按会话归因
        self._last_artifact_hash = None

    # ---------------- 传输与 JSON-RPC 调用 ----------------
    def _call(self, tool, arguments, agent):
        self._req_id += 1
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": self.user_agent,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        payload = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": "tools/call",
            "params": {"name": TOOL_MAP[tool],
                       "arguments": {"datapack_id": self.dp, **arguments}},
        }
        t0 = time.monotonic()
        try:
            status, content_type, body = self._transport(self.ENDPOINT, headers, payload)
        except Exception as exc:  # 连接异常 / DNS / 超时等 → 服务端错误
            raise MekoServerError(f"连接 Meko 服务失败: {exc}") from exc
        latency_ms = (time.monotonic() - t0) * 1000

        self._classify_http(status, body)

        rpc = self._parse_rpc(status, content_type, body)
        if isinstance(rpc, dict) and rpc.get("error"):
            self._raise_rpc_error(rpc["error"])
        result = rpc.get("result") if isinstance(rpc, dict) else rpc
        tool_out = self._result_to_tool_output(result)
        if isinstance(result, dict) and result.get("isError"):
            self._raise_is_error(result, tool_out)

        usage = tool_out.get("usage") if isinstance(tool_out, dict) else None
        tokens, tokens_unknown = self._tokens_from_usage(usage)
        rec = self._trace(tool, agent, self._trace_detail(tool, tool_out),
                          latency_ms, tokens)
        if tokens_unknown:
            rec["tokens_unknown"] = True
        return tool_out

    # ---------------- 错误分类 ----------------
    @staticmethod
    def _is_free_tier_body(body_str):
        if "free_tier_limit_reached" in (body_str or ""):
            return True
        try:
            data = json.loads(body_str)
        except (json.JSONDecodeError, TypeError):
            return False
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            return "free_tier_limit_reached" in " ".join(str(v) for v in err.values())
        return isinstance(err, str) and "free_tier_limit_reached" in err

    @staticmethod
    def _retry_after(body_str):
        try:
            data = json.loads(body_str)
        except (json.JSONDecodeError, TypeError):
            return None
        err = data.get("error") if isinstance(data, dict) else data
        if isinstance(err, dict):
            for key in ("retry_after", "retryAfter", "Retry-After"):
                if err.get(key) is not None:
                    return err[key]
        if isinstance(data, dict):
            for key in ("retry_after", "retryAfter"):
                if data.get(key) is not None:
                    return data[key]
        return None

    def _classify_http(self, status, body):
        body_str = body if isinstance(body, str) else str(body)
        # body 级 free_tier 优先于普通 4xx 归类
        if self._is_free_tier_body(body_str):
            raise MekoFreeTierLimit("免费额度已用尽 (free_tier_limit_reached)",
                                    retry_after=self._retry_after(body_str))
        if status in (401, 403):
            raise MekoAuthError(
                f"HTTP {status}: 鉴权被拒（请求头必须同时带 Authorization: Bearer <key> 与 User-Agent）")
        if status == 429:
            raise MekoFreeTierLimit("HTTP 429: 请求过于频繁，免费额度已用尽",
                                    retry_after=self._retry_after(body_str))
        if 400 <= status < 500:
            raise MekoClientError(f"HTTP {status}: {body_str[:300]}",
                                  status=status, body=body_str[:300])
        if 500 <= status < 600:
            raise MekoServerError(f"HTTP {status}: 服务端错误")

    @staticmethod
    def _parse_rpc(status, content_type, body):
        body_str = body if isinstance(body, str) else str(body)
        if "text/event-stream" in (content_type or ""):
            data_lines = [ln[5:].strip() for ln in body_str.splitlines()
                          if ln.startswith("data:")]
            if not data_lines:
                raise MekoServerError("SSE 响应里没有 data: 行")
            try:
                return json.loads(data_lines[-1])
            except json.JSONDecodeError as exc:
                raise MekoServerError(f"SSE data 行不是合法 JSON: {exc}") from exc
        try:
            return json.loads(body_str)
        except json.JSONDecodeError as exc:
            raise MekoServerError(f"响应体不是合法 JSON: {exc}") from exc

    @staticmethod
    def _result_to_tool_output(result):
        if not isinstance(result, dict):
            return {"result": result}
        content = result.get("content")
        if isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "text" and c.get("text") is not None:
                    try:
                        return json.loads(c["text"])
                    except json.JSONDecodeError:
                        return {"text": c["text"]}
            return {"content": content}
        if isinstance(content, str):
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                return {"text": content}
        return result

    def _raise_rpc_error(self, err):
        blob = err if isinstance(err, str) else json.dumps(err, ensure_ascii=False)
        if isinstance(err, dict) and "free_tier_limit_reached" in " ".join(
                str(v) for v in err.values()):
            raise MekoFreeTierLimit(f"JSON-RPC error: {blob}",
                                    retry_after=self._retry_after(blob))
        raise MekoClientError(f"JSON-RPC error: {blob}")

    @staticmethod
    def _raise_is_error(result, tool_out):
        content = result.get("content")
        text = ""
        if isinstance(content, list):
            text = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
        if "free_tier_limit_reached" in text:
            raise MekoFreeTierLimit(f"工具返回免费额度错误: {text[:300]}")
        msg = tool_out.get("text") if isinstance(tool_out, dict) else None
        raise MekoClientError(f"工具返回错误: {(msg or text)[:300]}")

    @staticmethod
    def _tokens_from_usage(usage):
        if not isinstance(usage, dict):
            return 0, True
        tin = usage.get("input_tokens") or usage.get("tokens_in") or usage.get("prompt_tokens") or 0
        tout = usage.get("output_tokens") or usage.get("tokens_out") or usage.get("completion_tokens") or 0
        try:
            return int(tin) + int(tout), False
        except (TypeError, ValueError):
            return 0, True

    @staticmethod
    def _trace_detail(tool, tool_out):
        if tool in ("memory_search", "knowledgebase_search", "context_search"):
            bucket = tool_out.get("match_quality") if isinstance(tool_out, dict) else None
            mem = len(tool_out.get("memory", [])) if isinstance(tool_out, dict) else 0
            kb = len(tool_out.get("knowledge", [])) if isinstance(tool_out, dict) else 0
            return f"quality={bucket or '?'} mem={mem} kb={kb}"
        if isinstance(tool_out, dict) and tool_out.get("id"):
            return str(tool_out["id"])
        return ""

    # ---------------- 命中结果归一化：[(score, mem_dict)] ----------------
    @staticmethod
    def _normalize_hits(items):
        hits = []
        if not isinstance(items, list):
            return hits
        for it in items:
            if not isinstance(it, dict):
                hits.append((0.0, it))
                continue
            score = it.get("score", it.get("relevance", it.get("rating", 0)))
            card = it.get("card") or it.get("memory") or it.get("document") or it
            hits.append((score, card))
        return hits

    # ---------------- 业务方法（签名与 MockMeko 对齐） ----------------
    # 参数名一律按官方 MCP schema 逐个对齐（2026-12 核对 docs.mekodata.ai/reference/mcp-server）：
    #   conversation_create      -> agent_id, session_id, title, run_id, metadata
    #   conversation_add_message -> conversation_id, input, output, agent_id, seed
    #   memory_add               -> text, conversation_id, agent_id, run_id, metadata
    #   memory_search            -> query, conversation_id, agent_id, limit
    #   memory_update            -> memory_id, text, conversation_id, agent_id
    #   memory_promote           -> conversation_id, memory_ids, agent_id
    #   knowledgebase_search     -> query, conversation_id, datapack_id, agent_id, limit
    #   context_search           -> query, conversation_id, agent_id, limit, force_source
    #   artifact_put             -> filename, content_base64, content_type, conversation_id, agent_id
    #   artifact_get             -> content_hash, conversation_id, agent_id
    # 早先这里写的是 card= / k= / name= 这类自定义键：mock 下毫无区别，
    # live 下每次调用都会因缺必填字段被拒。参数名错=整条链跑不起来，所以单测直接断言键名。

    def conversation_create(self, agent, ticket_id, title=""):
        out = self._call("conversation_create", {
            "agent_id": agent,
            "session_id": ticket_id,          # 官方去重键：同单据重连同一会话，不新建
            "title": title or ticket_id,
        }, agent)
        conv = out.get("id") or out.get("conversation_id") if isinstance(out, dict) else out
        if conv and not self._conv:
            self._conv = str(conv)
        return conv

    def conversation_add_message(self, conv_id, role, content, agent="agent"):
        """官方一调用存一轮「用户问 + agent 答」，这里按 role 分别填 input / output。"""
        conv = conv_id or self._conv
        args = {"agent_id": agent, "conversation_id": conv}
        if role == "user":
            args["input"] = content
        else:
            args["output"] = content
        out = self._call("conversation_add_message", args, agent)
        self.usage["turns"] += 1
        t = est_tokens(content)
        self.usage["tokens_in" if role == "user" else "tokens_out"] += t
        if isinstance(out, dict):
            return out.get("ok", out.get("added", True))
        return True

    def memory_add(self, card, agent="resolver"):
        args = {"text": card_text(card), "agent_id": agent}
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("memory_add", args, agent)
        self.usage["memory_adds"] += 1
        mid = out.get("id") or out.get("memory_id") if isinstance(out, dict) else None
        # 官方文本存储会生成自己的 id；本地账本记它，才能在修正时精确 update 同一条
        return mid or (card.get("id") if isinstance(card, dict) else card)

    def memory_update(self, memory_id, card, agent="resolver"):
        """把一条已存记忆的文本换成修正后的内容（官方：memory_id + text）。"""
        args = {"memory_id": str(memory_id), "text": card_text(card), "agent_id": agent}
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("memory_update", args, agent)
        return bool(out) if not isinstance(out, dict) else bool(
            out.get("ok", out.get("updated", True)))

    def memory_promote(self, memory_ids, agent="human-reviewer"):
        args = {"memory_ids": [str(m) for m in memory_ids], "agent_id": agent}
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("memory_promote", args, agent)
        return out

    def memory_search(self, query, k=5, agent="agent"):
        args = {"query": query, "agent_id": agent, "limit": k}
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("memory_search", args, agent)
        self.usage["memory_searches"] += 1
        self.usage["context_searches"] += 1
        items = (out.get("results") or out.get("memory")) if isinstance(out, dict) else out
        return self._normalize_hits(items)[:k]

    def knowledgebase_search(self, query, k=3, agent="agent"):
        args = {"query": query, "agent_id": agent, "limit": k}
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("knowledgebase_search", args, agent)
        self.usage["kb_searches"] += 1
        self.usage["context_searches"] += 1
        items = (out.get("results") or out.get("knowledge")) if isinstance(out, dict) else out
        return self._normalize_hits(items)[:k]

    def context_search(self, query, k=5, agent="agent", force_source="auto"):
        args = {"query": query, "agent_id": agent, "limit": k, "force_source": force_source}
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("context_search", args, agent)
        self.usage["context_searches"] += 1
        mem = self._normalize_hits(out.get("memory", [])) if isinstance(out, dict) else []
        kb = self._normalize_hits(out.get("knowledge_base", out.get("knowledge", []))) \
            if isinstance(out, dict) else []
        conv = self._normalize_hits(out.get("conversation", out.get("conversations", []))) \
            if isinstance(out, dict) else []
        best = max([s for s, _ in mem[:k]] + [s for s, _ in kb[:k]] + [0.0])
        bucket = (out.get("match_quality") if isinstance(out, dict) and out.get("match_quality")
                  else quality_bucket(best))
        usage = out.get("usage") if isinstance(out, dict) else None
        tokens, _ = self._tokens_from_usage(usage)
        return {
            "memory": mem[:k],
            "knowledge": kb[:k],
            "conversations": conv[:k],
            "match_quality": bucket,
            "agent_hint": "reuse" if bucket == "High" else ("verify" if bucket == "Mid" else "search"),
            "tokens": tokens,
        }

    def artifact_put(self, name, content, agent="auditor"):
        import base64
        blob = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        args = {
            "filename": name,
            "content_base64": base64.b64encode(blob).decode("ascii"),
            "content_type": "text/markdown; charset=utf-8",
            "agent_id": agent,
        }
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("artifact_put", args, agent)
        self._last_artifact_hash = (out.get("content_hash") if isinstance(out, dict) else None)
        return name

    def artifact_get(self, content_hash, agent="auditor"):
        args = {"content_hash": content_hash, "agent_id": agent}
        if self._conv:
            args["conversation_id"] = self._conv
        return self._call("artifact_get", args, agent)

    # ---------------- 知识库上传（官方两步：要签字 URL → 自己 PUT/POST 字节） ----------------
    def knowledgebase_upload_document(self, path, agent="resolver", uploader=None):
        """把一份文档真上传进官方知识库。

        官方流程是两步：先调工具拿 presigned URL（5 分钟有效、按 SHA-256 校验、
        内容已存在会直接返回 already_uploaded），再由我们自己把字节 POST 过去。
        所以这里既要有 MCP 调用，也要有 HTTP 上传；两步都留痕，失败能说清是哪一步。
        """
        import base64
        import hashlib
        import os
        with open(path, "rb") as f:
            blob = f.read()
        sha = hashlib.sha256(blob).hexdigest()
        args = {
            "filename": os.path.basename(path),
            "size": len(blob),
            "content_hash": sha,
            "content_head_base64": base64.b64encode(blob[:512]).decode("ascii"),
            "agent_id": agent,
        }
        if self._conv:
            args["conversation_id"] = self._conv
        out = self._call("knowledgebase_upload_document", args, agent)
        out = out if isinstance(out, dict) else {}
        status = str(out.get("status") or "")
        if "already_uploaded" in status:
            return {"file": args["filename"], "sha256": sha, "status": "already_uploaded"}

        url = out.get("upload_url") or out.get("url") or out.get("presigned_url")
        if not url:
            return {"file": args["filename"], "sha256": sha,
                    "status": "no_url", "raw": out}

        fields = out.get("fields") or {}
        headers = dict(out.get("headers") or {})
        if uploader is None:
            def uploader(u, data, hdrs, flds):
                import requests
                if flds:                      # S3 风格 multipart：字段在前、文件最后
                    return requests.post(u, data=flds,
                                         files={"file": (args["filename"], data)},
                                         timeout=120).status_code
                return requests.put(u, data=data, headers=hdrs, timeout=120).status_code
        code = uploader(url, blob, headers, fields)
        result = {"file": args["filename"], "sha256": sha, "http": code,
                  "status": "uploaded" if int(code) in (200, 201, 204) else f"http_{code}"}
        # 上传完再问一次状态：官方有独立的状态工具，别拿 HTTP 200 当"已入库"
        try:
            st = self._call("knowledgebase_document_status",
                            {"content_hash": sha, "agent_id": agent}, agent)
            if isinstance(st, dict):
                result["ingest"] = st.get("status") or st.get("state")
        except Exception as exc:
            result["ingest"] = f"unknown: {type(exc).__name__}"
        return result

    def selflearning_status(self, agent="auditor"):
        """官方自学习回路的状态查询：用来证明"记忆会被复盘、不是只写不省"。"""
        return self._call("selflearning_status", {"agent_id": agent}, agent)



def build_client(mode="mock", knowledge_dir=None, state_path=None, root_causes=None,
                 api_key=None, datapack_id=None, transport=None):
    """按 mode 真正构造客户端。

    live 模式缺凭据直接抛错，**不会**静默退回 mock —— 否则"真跑"和"模拟跑"
    在产物里长得一样，是最容易被抓的造假。返回对象带 .live 标记，报告按它标注。
    """
    if mode == "live":
        key = api_key or os.environ.get("MEKO_API_KEY")
        dp = datapack_id or os.environ.get("MEKO_DATAPACK_ID")
        if not key or not dp:
            raise RuntimeError(
                "mode=live 需要 MEKO_API_KEY 与 MEKO_DATAPACK_ID；缺凭据不会退回 mock。"
                "只做结构验证请显式传 --mode mock。")
        c = LiveMeko(key, dp, transport=transport)
        c.live = True
        return c
    c = MockMeko(knowledge_dir=knowledge_dir, state_path=state_path, root_causes=root_causes)
    c.live = False
    return c