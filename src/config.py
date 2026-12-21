# -*- coding: utf-8 -*-
"""最小 .env 加载器 + 价格口径。

为什么需要它：README 让评委 `cp .env.example .env` 再跑 live 模式，但 Python 侧
没有任何代码读这个文件——不加载，`.env` 就是一张纸。这里用 20 行手工解析补上，
不引入 python-dotenv 依赖（评委 clone 后 `pip install -r requirements.txt` 就能跑）。

规则：
- 只设置「当前进程里还不存在」的键，不覆盖真实环境变量（export 优先于 .env）。
- 支持 `KEY=value`、`KEY=` 空值、`#` 注释、值两侧单/双引号。
- 缺文件不报错（mock 模式不需要它）。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, ".env")


def parse_env_text(text):
    """把 .env 文本解析成 dict，不碰 os.environ（便于单测）。"""
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            out[key] = val
    return out


def load_env(path=None, override=False):
    """加载 .env 到 os.environ，返回本次真正设置的键列表（便于打印与测试）。"""
    p = path or DEFAULT_PATH
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        pairs = parse_env_text(f.read())
    applied = []
    for k, v in pairs.items():
        if not override and k in os.environ:
            continue
        os.environ[k] = v
        applied.append(k)
    return applied


def price_in():
    return float(os.environ.get("PRICE_IN_PER_1M") or 3.0)


def price_out():
    return float(os.environ.get("PRICE_OUT_PER_1M") or 15.0)


if __name__ == "__main__":
    applied = load_env()
    print(f".env 路径：{DEFAULT_PATH}")
    print(f"本次生效的键（不覆盖已有环境变量）：{applied or '（无）'}")
    print(f"单价：输入 ${price_in()}/1M 输出 ${price_out()}/1M")
    for k in ("MEKO_API_KEY", "MEKO_DATAPACK_ID", "FAMILY_A", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        v = os.environ.get(k)
        shown = "（未设置）" if not v else (v[:6] + "…" if len(v) > 6 else "已设置")
        print(f"  {k:<18} {shown}")