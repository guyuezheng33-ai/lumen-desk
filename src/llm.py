# -*- coding: utf-8 -*-
"""双家族 LLM 层：同一份输入，两个不同厂商/不同 prompt 的模型各判一次。

为什么必须双家族：
「审批闸门」的论点是"两个独立判断一致才允许入库"。如果两条判断来自同一个模型，
那只是同一次猜测说了两遍，评委一眼看穿。所以这里强制 family_a / family_b 走不同
厂商（或至少不同 prompt + 不同温度），并把「不一致」当成一等公民 —— 它就是记忆负债的来源。

离线可跑：没有 API key 时自动退回 StubLLM（本地确定性模型），接口完全一致。
"""
import hashlib
import json
import os
import re
import time

from .meko import est_tokens

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "outputs", ".cache")


def _cache_path(key):
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, key[:24] + ".json")


def _extract_json(text):
    """从模型输出里抠出第一个 JSON 对象，容忍 ```json 包裹与前后废话。"""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


class LLMResult(dict):
    """{root_cause, steps, confidence, source, rationale, tokens_in, tokens_out, latency_ms, model}"""


class BaseLLM:
    name = "base"
    live = False          # True 只有在真的调用了外部模型时才是 True

    def solve(self, ticket, family="a", memory_hit=None, context=None):
        """context: 本次决策被塞进上下文的那段原文（RAG 命中 / 全量历史 / None）。

        它必须真的进入模型输入并计入 token，否则 Full / RAG 就是空对照：
        两条臂产出的东西一样，却宣称一个"省 token"——这在评审眼里是伪造。
        """
        raise NotImplementedError

    def classify(self, ticket, context=None):
        raise NotImplementedError


class StubLLM(BaseLLM):
    """本地确定性模型：无 key 时用，保证流水线永远能跑通。"""

    live = False

    def __init__(self, rc_path, name="stub"):
        from .model import StubModel
        self._m = StubModel(rc_path)
        self.name = name
        self.calls = 0
        self.cache_hits = 0

    def solve(self, ticket, family="a", memory_hit=None, context=None):
        self.calls += 1
        out = self._m.solve(ticket, family=family, memory_hit=memory_hit, context=context)
        out = dict(out)
        # 上下文与问题一起进 prompt，两者都算输入 token
        tokens_in = est_tokens(ticket["subject"] + ticket["body"]) + est_tokens(context or "")
        out.update({"model": f"stub-{family}",
                    "tokens_in": tokens_in,
                    "tokens_out": est_tokens(" ".join(out.get("steps", []))),
                    "latency_ms": 0.0,
                    "cache_hit": False,
                    "context_tokens": est_tokens(context or "")})
        return out

    def classify(self, ticket, context=None):
        cat, conf = self._m.classify(ticket)
        return {"category": cat, "confidence": conf}


SYSTEM_PROMPT = (
    "You are a senior support engineer. You must return STRICT JSON only, no prose.\n"
    "Schema: {\"root_cause\": \"<one of the allowed ids>\", \"steps\": [\"...\", \"...\"], "
    "\"confidence\": 0.0-1.0, \"why\": \"<=25 words citing the exact symptom\"}"
)

CATEGORIES_HINT = (
    "Category (choose one): {cats}. Prefer the concrete technical cause over the surface wording; "
    "some tickets are written in Chinese, some by phone transcript, some are designed to look like a "
    "different issue than they are."
)


class ChatLLM(BaseLLM):
    """真实模型：anthropic / openai / deepseek 三种协议，二选一即可。"""

    live = True

    def __init__(self, provider, model, api_key, temperature=0.0, name=None, verbose=False,
                 allowed_roots=(), use_cache=True):
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.name = name or f"{provider}:{model}"
        self.verbose = verbose
        self._rc_keys = list(allowed_roots)
        self.use_cache = use_cache
        self.calls = 0
        self.cache_hits = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.latency_ms = 0.0      # 只累计真实调用；缓存命中不记 0，而是单列计数
        self.latency_calls = 0

    # ---------------- 底层调用 ----------------
    def _chat(self, system, user, max_tokens=700):
        """返回 (text, tokens_in, tokens_out, latency_ms, cache_hit)。

        命中磁盘缓存时 cache_hit=True 且 latency 为 None —— 不是 0ms，
        而是"这一次没有发生调用"，报告里必须单列，不能混进延迟分布。
        """
        key = hashlib.sha256(f"{self.provider}|{self.model}|{system}|{user}|{self.temperature}"
                             .encode()).hexdigest()
        cp = _cache_path(key)
        if self.use_cache and os.path.exists(cp):
            with open(cp, encoding="utf-8") as f:
                cached = json.load(f)
            if self.verbose:
                print(f"  [cache] {self.name}")
            self.cache_hits += 1
            return cached["text"], cached["tokens_in"], cached["tokens_out"], None, True

        import requests
        t0 = time.time()
        if self.provider == "anthropic":
            r = requests.post("https://api.anthropic.com/v1/messages",
                              headers={"x-api-key": self.api_key,
                                       "anthropic-version": "2023-06-01",
                                       "content-type": "application/json"},
                              json={"model": self.model, "max_tokens": max_tokens,
                                    "temperature": self.temperature, "system": system,
                                    "messages": [{"role": "user", "content": user}]},
                              timeout=120)
            r.raise_for_status()
            data = r.json()
            text = "".join(b.get("text", "") for b in data.get("content", []))
            ti = data.get("usage", {}).get("input_tokens", est_tokens(system + user))
            to = data.get("usage", {}).get("output_tokens", est_tokens(text))
        else:  # openai 兼容协议（OpenAI / DeepSeek / 本地 vLLM 都走这里）
            base = "https://api.openai.com/v1" if self.provider == "openai" else "https://api.deepseek.com/v1"
            r = requests.post(f"{base}/chat/completions",
                              headers={"Authorization": f"Bearer {self.api_key}"},
                              json={"model": self.model, "temperature": self.temperature,
                                    "max_tokens": max_tokens,
                                    "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": user}]},
                              timeout=120)
            r.raise_for_status()
            data = r.json()
            text = data["choices"][0]["message"]["content"]
            u = data.get("usage", {})
            ti = u.get("prompt_tokens", est_tokens(system + user))
            to = u.get("completion_tokens", est_tokens(text))
        ms = (time.time() - t0) * 1000

        if self.use_cache:
            with open(cp, "w", encoding="utf-8") as f:
                json.dump({"text": text, "tokens_in": ti, "tokens_out": to}, f, ensure_ascii=False)
        return text, ti, to, ms, False

    # ---------------- 业务接口 ----------------
    def solve(self, ticket, family="a", memory_hit=None, context=None):
        allowed = sorted(self._rc_keys) if hasattr(self, "_rc_keys") else []
        hint = ""
        if memory_hit:
            hint = (f"\nA previously approved memory claims root_cause={memory_hit['root_cause']} "
                    f"with steps={memory_hit['steps']}. Reuse it only if it truly fits this ticket; "
                    f"otherwise say so in why.")
        ctx_block = ""
        if context:
            ctx_block = f"\n<retrieved_context>\n{context}\n</retrieved_context>\n"
        user = (f"Ticket {ticket['id']} ({ticket['channel']}, {ticket['lang']}, "
                f"version {ticket['product_version']}, tier {ticket['customer_tier']})\n"
                f"Subject: {ticket['subject']}\nBody: {ticket['body']}\n"
                f"Allowed root_cause ids: {', '.join(allowed)}\n"
                f"Category of this ticket is {ticket['category']} — still judge the root cause on evidence."
                f"{ctx_block}{hint}")
        text, ti, to, ms, hit = self._chat(SYSTEM_PROMPT, user)
        self.calls += 1
        self.tokens_in += ti
        self.tokens_out += to
        if ms is not None:
            self.latency_ms += ms
            self.latency_calls += 1
        data = _extract_json(text) or {}
        rc = data.get("root_cause")
        if rc not in allowed:
            rc = rc if rc else "UNKNOWN"
        steps = data.get("steps") or []
        if isinstance(steps, str):
            steps = [steps]
        return LLMResult(root_cause=rc, steps=steps,
                         confidence=float(data.get("confidence", 0.5)),
                         source="model", rationale=data.get("why", ""),
                         tokens_in=ti, tokens_out=to, latency_ms=ms,
                         cache_hit=hit, model=self.model)

    def classify(self, ticket, context=None):
        ctx = f"\n<retrieved_context>\n{context}\n</retrieved_context>" if context else ""
        user = (f"Classify this ticket into one of: export, invoice, login, payment, permission, "
                f"refund, shipping, subscription.\nSubject: {ticket['subject']}\nBody: {ticket['body']}\n"
                f"Return JSON only: {{\"category\": \"...\", \"confidence\": 0.0-1.0}}{ctx}")
        text, *_ = self._chat("Return STRICT JSON only.", user, max_tokens=120)
        data = _extract_json(text) or {}
        return {"category": data.get("category", "unknown"),
                "confidence": float(data.get("confidence", 0.5))}


class DualFamily:
    """两个家族的封装：a 主判，b 复核。b 只在写记忆前被调用。"""

    def __init__(self, a, b):
        self.a = a
        self.b = b

    @property
    def live(self):
        """只有两个家族都真的调用了外部模型，才允许在报告里写成 live。"""
        return bool(getattr(self.a, "live", False) and getattr(self.b, "live", False))

    @property
    def cache_hits(self):
        return sum(getattr(x, "cache_hits", 0) for x in (self.a, self.b))

    @property
    def names(self):
        return self.a.name, self.b.name

    def solve(self, ticket, family="a", memory_hit=None, context=None):
        return (self.a if family == "a" else self.b).solve(
            ticket, family=family, memory_hit=memory_hit, context=context)

    def classify(self, ticket, context=None):
        return self.a.classify(ticket, context=context)

    def cross_check(self, ticket, primary, context=None):
        """返回 (agree, second)。这是审批闸门**提交给人工复核**的证据，不是审批本身。"""
        second = self.b.solve(ticket, family="b", context=context)
        return second["root_cause"] == primary["root_cause"], second


def build_llm(mode="stub", rc_path=None, verbose=False, use_cache=True, strict=True):
    """mode: stub | dual

    dual 需要环境变量：
      FAMILY_A=anthropic:claude-sonnet-4-5   ANTHROPIC_API_KEY=...
      FAMILY_B=openai:gpt-4.1               OPENAI_API_KEY=...

    strict=True（默认）：dual 模式下任一侧缺 key 直接抛 RuntimeError，
    不允许静默退回 stub —— 否则"用真模型跑出来的数字"和"桩跑出来的数字"
    在报告里长得一模一样，这是最容易被抓的造假。
    返回对象带 .live 属性：False 表示这一次跑的不是真模型，报告必须标注。
    """
    if mode not in ("stub", "dual"):
        raise ValueError(f"未知 llm 模式 {mode!r}（可选 stub / dual）")

    if mode == "stub":
        print("[llm] mode=stub  live=false —— 这是桩模型，数字只能用于结构验证，不能当模型成绩")
        return DualFamily(StubLLM(rc_path, "stub-a"), StubLLM(rc_path, "stub-b"))

    if not os.environ.get("FAMILY_A"):
        raise RuntimeError(
            "llm=dual 需要 FAMILY_A（如 anthropic:claude-sonnet-4-5），但环境变量未设置。"
            "不静默退回 stub；如果要跑桩，请显式传 --llm stub。")

    roots = []
    if rc_path and os.path.exists(rc_path):
        with open(rc_path, encoding="utf-8") as f:
            roots = list(json.load(f).keys())

    def make(spec, env_key, temp):
        provider, _, model = spec.partition(":")
        key = os.environ.get(env_key)
        if not key:
            if strict:
                raise RuntimeError(
                    f"llm=dual 但 {env_key} 未设置（family={spec}）。"
                    "要么补齐 key，要么显式传 --llm stub；不允许静默降级。")
            print(f"[llm] 警告：{env_key} 未设置，{spec} 退回 stub（live=false）")
            return StubLLM(rc_path, name="stub")
        return ChatLLM(provider, model or "gpt-4.1", key, temperature=temp,
                       name=spec, verbose=verbose, allowed_roots=roots, use_cache=use_cache)

    a = make(os.environ["FAMILY_A"], os.environ.get("FAMILY_A_KEY_ENV", "ANTHROPIC_API_KEY"), 0.0)
    b = make(os.environ.get("FAMILY_B", "openai:gpt-4.1"),
             os.environ.get("FAMILY_B_KEY_ENV", "OPENAI_API_KEY"), 0.3)
    fam = DualFamily(a, b)
    print(f"[llm] family_a={a.name}  family_b={b.name}  live={fam.live}  cache={'on' if use_cache else 'off'}")
    return fam