# -*- coding: utf-8 -*-
"""把排行榜数据渲染成一个自包含的静态页面（web/appendix.html）。

不用前端框架、不连外网：评委双击就能打开，也能直接托管成 demo 链接。
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run_meta():
    p = os.path.join(ROOT, "outputs", "run_meta.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)

CSS = """
:root{--bg:#0b0e14;--panel:#131823;--line:#232b3a;--fg:#e6edf7;--dim:#8b98ad;
--ok:#3ddc97;--warn:#f2b544;--bad:#ff6b6b;--acc:#6ea8fe;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:56px 24px 80px}
.eyebrow{letter-spacing:.22em;font-size:12px;color:var(--acc);text-transform:uppercase}
h1{font-size:38px;line-height:1.25;margin:14px 0 10px;letter-spacing:-.01em}
h2{font-size:20px;margin:52px 0 14px;padding-bottom:8px;border-bottom:1px solid var(--line)}
p.lead{color:var(--dim);font-size:17px;margin:0 0 8px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:32px 0 8px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.kpi .v{font-size:28px;font-weight:600;letter-spacing:-.02em}
.kpi .l{color:var(--dim);font-size:12px;margin-top:4px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);
border-radius:12px;overflow:hidden;font-size:14px}
th,td{padding:11px 12px;text-align:left;border-bottom:1px solid var(--line)}
th{color:var(--dim);font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.06em}
tr:last-child td{border-bottom:none}
td.num{font-variant-numeric:tabular-nums}
.ci{display:block;font-size:11px;opacity:.55;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px}
.g{background:rgba(61,220,151,.14);color:var(--ok)}
.w{background:rgba(242,181,68,.14);color:var(--warn)}
.b{background:rgba(255,107,107,.14);color:var(--bad)}
.bars{margin-top:18px}
.bar{display:grid;grid-template-columns:270px 1fr 90px;gap:14px;align-items:center;margin:10px 0}
.bar .t{color:var(--dim);font-size:13px}
.track{background:#1b2230;border-radius:6px;height:16px;position:relative}
.fill{height:16px;border-radius:6px;background:linear-gradient(90deg,#3b6fd4,#6ea8fe)}
.fill.alt{background:linear-gradient(90deg,#2f9e6e,#3ddc97)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin-top:16px}
.card ol{margin:8px 0 0;padding-left:20px}
.card li{margin:6px 0}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px}
pre{background:#0e131c;border:1px solid var(--line);border-radius:10px;padding:14px 16px;overflow:auto}
.note{color:var(--dim);font-size:13px;margin-top:10px}
"""


def _pct(v):
    return "—" if v is None else f"{v * 100:.0f}%"


def _kpi(v, label):
    return f'<div class="kpi"><div class="v">{v}</div><div class="l">{label}</div></div>'


def _sys_rows(systems):
    out = []
    for s in systems:
        d = s["detail"]
        false_cls = "g" if s["false_reuse_rate"] < 0.02 else ("w" if s["false_reuse_rate"] < 0.1 else "b")
        rad_cls = "g" if s["contamination_radius"] == 0 else "b"
        out.append(
            f"<tr><td>{s['system']}</td>"
            f"<td class='num'>{_pct(s['reuse_hit_rate'])}</td>"
            f"<td class='num'><span class='tag {false_cls}'>{_pct(s['false_reuse_rate'])}</span></td>"
            f"<td class='num'><span class='tag {rad_cls}'>{s['contamination_radius']}</span></td>"
            f"<td class='num'>{_pct(s['memory_debt_ratio'])}</td>"
            f"<td class='num'>{s['cost_ratio']:.2f}×"
            + (f"<span class='ci'>[{s['cost_ci'][0]:.2f}, {s['cost_ci'][1]:.2f}]</span>"
               if s.get("cost_ci") else "")
            + "</td>"
            f"<td class='num'>{_pct(s['recovery_rate'])}</td>"
            f"<td class='num'>{d['quality_0_2']}/2</td>"
            f"<td class='num'>{d.get('mean_steps', 0)}</td>"
            f"<td class='num'>{d['tokens_per_task']:,.0f}</td></tr>")
    return "\n".join(out)


def _bars(systems):
    mx = max(s["detail"]["tokens_per_task"] for s in systems) or 1
    out = []
    for i, s in enumerate(systems):
        w = s["detail"]["tokens_per_task"] / mx * 100
        cls = "alt" if i == len(systems) - 1 else ""
        out.append(f"<div class='bar'><div class='t'>{s['system']}</div>"
                   f"<div class='track'><div class='fill {cls}' style='width:{w:.1f}%'></div></div>"
                   f"<div class='num'>{s['detail']['tokens_per_task']:,.0f} tok</div></div>")
    return "\n".join(out)


def _fault_rows(faults_data):
    if not faults_data:
        return "<tr><td colspan='4' class='note'>运行 <code>python scripts/run_faults.py</code> 生成</td></tr>"
    out = []
    for f in faults_data:
        cls = "g" if f.get("passed") else "b"
        out.append(f"<tr><td>{f['id']} {f['name']}</td><td>{f['injected']}</td>"
                   f"<td>{f['observed']}</td>"
                   f"<td><span class='tag {cls}'>{'PASS' if f.get('passed') else 'FAIL'}</span></td></tr>")
    return "\n".join(out)


def _explain_items(path, limit=5):
    """从 outputs/explain_card.md 里取五段，页面不再手写任何决策数字。"""
    if not os.path.exists(path):
        return "<li>运行 <code>python scripts/run_experiment.py</code> 生成解释卡后显示</li>"
    marks = ("①", "②", "③", "④", "⑤")
    items = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s.startswith("**") and any(m in s[:4] for m in marks):
                text = s.strip("*").replace("**", "")
                items.append(f"<li>{text}</li>")
    return "\n".join(items[:limit]) or "<li>解释卡为空</li>"


def _mode_note():
    m = _run_meta()
    live = bool(m.get("live"))
    mode = m.get("mode", "mock")
    llm = m.get("llm", "stub")
    if live:
        return (f'<div class="note" style="margin-top:12px">数据性质：'
                f'<strong>实测</strong>（meko={mode}, llm={llm}, live=true）。</div>')
    return (f'<div class="note" style="margin-top:12px;color:#f2b544;border:1px solid rgba(242,181,68,.4);'
            f'border-radius:10px;padding:10px 14px">数据性质：<strong>MOCK / 未实测</strong>'
            f'（meko={mode}, llm={llm}, live=false）—— 本页数字来自桩模型与本地模拟记忆层，'
            f'只说明工程管线跑通与指标定义可用，<strong>不构成模型效果证据</strong>。</div>')


def render(data, faults_data=None):
    systems = data["systems"]
    best = systems[-1]
    base = systems[0]
    d = data["dataset"]
    metrics = "".join(
        f"<tr><td><code>{m['key']}</code></td><td>{m['name']}</td><td>{m['direction']}</td>"
        f"<td>{m['definition']}</td></tr>" for m in data["metrics"])
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>工程附录 — MemoryBench-CS</title>
<style>{CSS}</style></head><body><div class="wrap">

<div class="eyebrow">MemoryBench-CS · ContextCon 2026 · 工程附录</div>
<h1>产品在隔壁那页，<br>这里只放「凭什么相信那些数字」。</h1>
{_mode_note()}
<p class="lead">多智能体共享记忆的真实成本不在检索，而在一条错记忆被复制的次数。
下面所有数字都可由仓库里的脚本一键复现：{d['total']} 张合成工单（首次 {d['first_time']} /
重复 {d['repeat']} / 陷阱 {d['traps']}，{d['langs']}，{d['channels']}），每组重复 {data['runs']} 次。</p>

<div class="kpis">
  {_kpi(f"{best['cost_ratio']:.2f}×", "每任务 token（相对全量上下文）")}
  {_kpi(f"{_pct(best['false_reuse_rate'])}", "误复用率（复用即错答）")}
  {_kpi(f"{best['contamination_radius']}", "污染半径（错误记忆影响决策数）")}
  {_kpi(f"{best['detail']['quality_0_2']}/2", "答案质量分")}
</div>

<h2>排行榜</h2>
<table>
<thead><tr><th>系统</th><th>重复命中率</th><th>误复用率</th><th>污染半径</th>
<th>记忆负债率</th><th>成本比</th><th>恢复率</th><th>质量分</th><th>平均步数</th><th>token/任务</th></tr></thead>
<tbody>{_sys_rows(systems)}</tbody></table>
<div class="note">恢复率 = 冲销一条错误记忆后，重放受影响决策并恢复正确的比例；没有错误记忆的系统显示「—」。
<strong>成本比低不等于好</strong>：朴素 RAG 最便宜，因为它从不积累可复用的修复路径，重复单只能重新推理（看平均步数）。</div>

<h2>成本对照</h2>
<div class="bars">{_bars(systems)}</div>

<h2>两分钟看懂一个决策</h2>
<div class="card">
<ol>
{_explain_items(os.path.join(ROOT, "outputs", "explain_card.md"))}
</ol>
<div class="note">这几段由 <code>outputs/explain_card.md</code> 自动生成，页面不手写任何决策数字。
验收标准来自官方 07：「一个没见过系统的评委，能否在 2 分钟内从 trace 讲清一个决策」。</div>
</div>

<h2>七类记忆事故：真的制造出来，再测代价</h2>
<table>
<thead><tr><th>事故</th><th>注入什么</th><th>实测</th><th>判定</th></tr></thead>
<tbody>{_fault_rows(faults_data)}</tbody></table>

<h2>指标定义</h2>
<table>
<thead><tr><th>key</th><th>指标</th><th>方向</th><th>定义</th></tr></thead>
<tbody>{metrics}</tbody></table>

<h2>复现</h2>
<pre>git clone &lt;repo&gt; &amp;&amp; cd memory-ledger
pip install -r requirements.txt
python -m scripts.build_tickets_v2      # 生成并校验 48 张工单 / 16 个根因
python -m scripts.validate_dataset      # 12 条硬断言
python scripts/run_benchmark.py --runs 5
python scripts/run_faults.py           # 七类事故注入
pwsh -File run_all.ps1                 # 一条命令跑完</pre>

<p class="note">当前页面数据来自 <code>{data['model']}</code>；接入真实 Meko 后由
<code>--mode live</code> 覆盖。所有工单为合成数据，不含任何真实客户信息。</p>
<p class="note"><strong>边界</strong>：① 未连 AMP —— 本机没有 Meko 的 AMP Postgres 端点，
SQL 由 SQLite 执行<em>同一份</em> DDL 与同一份 <code>sql/queries.sql</code>，换端点后查询不用改，
见 <code>outputs/sql_join.md</code> 头部声明；② 跨 agent 复用只证明同一账号、同一 datapack 下的
两个 agent 身份共享记忆，<strong>不证明</strong>跨账号鉴权或多租户隔离（<code>acl_verified=false</code>）。</p>
</div></body></html>"""
