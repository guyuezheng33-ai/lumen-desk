# -*- coding: utf-8 -*-
"""渲染 Lumen Desk（客服工作台）为单文件 HTML：python -m src.desk"""
import json
import os

from src.desk_model import build_payload

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "web", "desk.html")

HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lumen Desk — 一线处理、专家兜底、经验回流</title>
<style>
:root{--bg:#f6f7f9;--panel:#fff;--line:#e5e8ec;--fg:#141a21;--dim:#69737f;--acc:#1f6feb;--acc2:#e8f0fe;
--ok:#1a7f37;--okbg:#e7f6ea;--warn:#9a6700;--warnbg:#fff6dd;--bad:#cf222e;--badbg:#ffebe9;--purple:#6639ba;--purplebg:#f3eefc}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
a{color:var(--acc)}
.top{display:flex;align-items:center;gap:16px;padding:12px 22px;background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:20}
.brand{font-size:16px;font-weight:700;letter-spacing:-.2px}
.brand span{color:var(--acc)}
.tag{font-size:12px;color:var(--dim)}
.spacer{flex:1}
.role{display:flex;background:#eef1f4;border-radius:8px;padding:3px}
.role button{border:0;background:transparent;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:13px;color:var(--dim)}
.role button.on{background:#fff;color:var(--fg);font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,.08)}
.wrap{max-width:1320px;margin:0 auto;padding:18px 22px 40px}
h1{font-size:22px;margin:6px 0 4px;letter-spacing:-.4px}
.lead{color:var(--dim);margin:0 0 16px;font-size:13.5px;max-width:820px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:18px}
.kpi{background:#fff;border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kpi .v{font-size:23px;font-weight:700;letter-spacing:-.6px}
.kpi .l{font-size:12.5px;font-weight:600;margin-top:2px}
.kpi .s{font-size:11.5px;color:var(--dim);margin-top:4px;line-height:1.4}
.app{display:grid;grid-template-columns:290px minmax(0,1fr) 320px;gap:14px;align-items:start}
.panel{background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden}
.phead{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line);font-size:12.5px;font-weight:600;color:var(--dim)}
.filters{display:flex;gap:6px;padding:8px 10px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.chip{font-size:11.5px;padding:4px 9px;border-radius:999px;border:1px solid var(--line);background:#fff;cursor:pointer;color:var(--dim)}
.chip.on{background:var(--acc);border-color:var(--acc);color:#fff}
.list{max-height:620px;overflow:auto}
.item{padding:10px 12px;border-bottom:1px solid #f0f2f5;cursor:pointer}
.item:hover{background:#fafbfc}
.item.on{background:var(--acc2);box-shadow:inset 3px 0 0 var(--acc)}
.item .row1{display:flex;align-items:center;gap:6px}
.item .t{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:1;min-width:0}
.item .m{font-size:11.5px;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:3px}
.item .r{font-size:11px;color:var(--dim);text-align:right;flex:0 0 auto}
.pill{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:999px;font-weight:600}
.p-new{background:#eef1f4;color:#4b5563}
.p-ok{background:var(--okbg);color:var(--ok)}
.p-warn{background:var(--warnbg);color:var(--warn)}
.p-bad{background:var(--badbg);color:var(--bad)}
.p-purple{background:var(--purplebg);color:var(--purple)}
.thread{background:#fff;border:1px solid var(--line);border-radius:12px;display:flex;flex-direction:column;min-height:640px}
.thead{padding:12px 16px;border-bottom:1px solid var(--line)}
.thead .h{display:flex;align-items:flex-start;gap:10px}
.thead h2{font-size:15.5px;margin:0;letter-spacing:-.2px}
.meta{font-size:12px;color:var(--dim);margin-top:3px;display:flex;gap:10px;flex-wrap:wrap}
.msgs{padding:16px;flex:1;overflow:auto;max-height:470px;background:linear-gradient(#fbfcfd,#fff)}
.day{text-align:center;font-size:11px;color:var(--dim);margin:6px 0 12px}
.msg{display:flex;gap:10px;margin-bottom:14px;max-width:96%}
.av{width:28px;height:28px;border-radius:50%;flex:0 0 28px;display:grid;place-items:center;font-size:11.5px;font-weight:700;color:#fff}
.av.c{background:#8b98a5}.av.a{background:var(--acc)}.av.e{background:var(--purple)}
.bub{background:#f4f6f8;border:1px solid #ebeff3;border-radius:12px;padding:10px 13px;font-size:13.5px;white-space:pre-wrap}
.msg.me{flex-direction:row-reverse;margin-left:auto}
.msg.me .bub{background:var(--acc);border-color:var(--acc);color:#fff}
.who{font-size:11.5px;color:var(--dim);margin-bottom:4px}
.note{background:var(--warnbg);border:1px dashed #e5c76b;border-radius:10px;padding:8px 11px;font-size:12.5px;color:#6b4e00;margin:0 0 12px}
.composer{border-top:1px solid var(--line);padding:12px 16px;display:flex;gap:8px;align-items:center;background:#fff}
.btn{border:1px solid var(--line);background:#fff;border-radius:8px;padding:7px 13px;font-size:13px;cursor:pointer;font-weight:600}
.btn:hover{background:#f7f8fa}
.btn.primary{background:var(--acc);border-color:var(--acc);color:#fff}
.btn.primary:hover{filter:brightness(1.06)}
.btn.purple{background:var(--purple);border-color:var(--purple);color:#fff}
.btn.ghost{color:var(--dim);font-weight:500}
.side .sec{padding:12px 14px;border-bottom:1px solid var(--line)}
.side .sec:last-child{border-bottom:0}
.kv{display:flex;justify-content:space-between;font-size:12.5px;padding:3px 0}
.kv b{font-weight:600}
.h{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.h .lab{font-size:11.5px;font-weight:700;letter-spacing:.04em;color:var(--dim);text-transform:uppercase}
.card{border:1px solid #d9e3f5;background:linear-gradient(180deg,#f7faff,#fff);border-radius:10px;padding:10px 11px}
.card .top2{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--dim);margin-bottom:5px}
.card .root{font-size:13px;font-weight:700;letter-spacing:-.1px}
.card .from{font-size:12px;color:#3d4a5c;margin-top:5px}
.card .from b{color:var(--purple)}
.mini{font-size:11.5px;color:var(--dim);margin-top:6px;line-height:1.45}
.src{font-size:11.5px;border:0;background:transparent;color:var(--acc);cursor:pointer;padding:0;text-decoration:underline}
.toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:#1f2937;color:#fff;padding:9px 16px;border-radius:9px;font-size:13px;opacity:0;transition:.25s;pointer-events:none;z-index:60}
.toast.on{opacity:1}
.drawer{position:fixed;inset:0;background:rgba(15,23,42,.34);display:none;z-index:50}
.drawer.on{display:block}
.dbody{position:absolute;right:0;top:0;bottom:0;width:440px;max-width:92vw;background:#fff;padding:18px 20px;overflow:auto}
.dbody h3{margin:0 0 4px;font-size:16px}
.dbody h4{margin:18px 0 6px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--dim)}
.dbody p{font-size:13px;margin:6px 0}
.dbody .row{font-size:12.5px;color:var(--dim);margin:3px 0}
.dbody code{background:#f3f5f7;padding:1px 5px;border-radius:4px;font-size:12px}
.close{float:right;border:0;background:#f1f3f5;border-radius:8px;width:28px;height:28px;cursor:pointer;font-size:15px}
.evidence{margin-top:22px}
.evidence .panel{padding:16px 18px}
.evidence h3{font-size:15px;margin:0 0 10px}
.evidence table{width:100%;border-collapse:collapse;font-size:12.5px}
.evidence th,.evidence td{text-align:left;padding:7px 8px;border-bottom:1px solid #f0f2f5}
.evidence th{color:var(--dim);font-weight:600;font-size:11.5px;text-transform:uppercase;letter-spacing:.04em}
.evidence td.num{font-variant-numeric:tabular-nums}
.badge{margin:10px 0 2px;padding:9px 12px;border-radius:10px;font-size:12.5px;line-height:1.55}
.badge.mock{background:#fff7ed;border:1px solid #fdba74;color:#7c2d12}
.badge.ok{background:#f0fdf4;border:1px solid #86efac;color:#14532d}
.badge b{font-weight:700}
.timeline{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin:6px 0 4px}
.step{background:#fbfcfd;border:1px solid var(--line);border-radius:10px;padding:12px}
.step .n{font-size:11px;color:var(--dim);font-weight:700}
.step .ti{font-size:13px;font-weight:700;margin:4px 0}
.step .d{font-size:12px;color:var(--dim);line-height:1.45}
.foot{font-size:11.5px;color:var(--dim);margin-top:18px;line-height:1.6}
@media(max-width:1080px){.app{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(2,1fr)}.timeline{grid-template-columns:1fr}}
</style></head><body>

<div class="top">
  <div class="brand">Lumen <span>Desk</span></div>
  <div class="tag">一线处理 · 专家兜底 · 经验回流</div>
  <div class="spacer"></div>
  <div class="role">
    <button id="rL1" class="on" onclick="setRole('L1')">一线 · 赵一</button>
    <button id="rL2" onclick="setRole('L2')">专家 · 王敏</button>
  </div>
  <a href="appendix.html" style="font-size:12.5px;color:var(--dim);text-decoration:none;border:1px solid var(--line);border-radius:8px;padding:6px 10px">工程附录 · 横评与事故 ↗</a>
</div>

<div class="wrap">
  <h1>今天的队列，以及它为什么越处理越快</h1>
  <div id="modeBadge"></div>
  <p class="lead">左边是真实进线的工单。点开任意一张：中间是客户原文和已经写好的回复，右边是这张单用到的经验——由哪位专家在哪张单上写过、批没批、被复用过几次。切到「专家」视角，同一张单会多出批准与驳回。</p>
  <div class="kpis" id="kpis"></div>

  <div class="app">
    <aside class="panel">
      <div class="phead"><span>收件箱</span><span class="spacer"></span><span id="cnt"></span></div>
      <div class="filters" id="filters"></div>
      <div class="list" id="list"></div>
    </aside>

    <section class="thread">
      <div class="thead" id="thead"></div>
      <div class="msgs" id="msgs"></div>
      <div class="composer" id="composer"></div>
    </section>

    <aside class="panel side" id="side"></aside>
  </div>

  <div class="evidence">
    <div class="panel" style="margin-bottom:14px">
      <h3>它怎么学会的：一条经验的三段旅程</h3>
      <div id="journey"></div>
    </div>
    <div class="panel">
      <h3>工程证据（评委会想看再往下）</h3>
      <p class="mini" style="margin:0 0 10px">下面两块不是产品界面：左边是七类记忆事故的注入结果，右边是五套系统的横评。它们证明上面那些工单的处理过程是可复跑、可对照的。</p>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:18px" id="evgrid"></div>
    </div>
  </div>

  <div class="foot" id="foot"></div>
</div>

<div class="toast" id="toast"></div>
<div class="drawer" id="drawer" onclick="if(event.target===this)closeDrawer()">
  <div class="dbody" id="dbody"></div>
</div>

<script>
const P = __DATA__;
let role = 'L1', cur = null, filt = 'all';
const state = {};  // ticketId -> {status, approved}

function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function toast(m){const t=document.getElementById('toast');t.textContent=m;t.classList.add('on');setTimeout(()=>t.classList.remove('on'),1900);}
function st(t){return (state[t.id]||{});}
function statusOf(t){
  const s=st(t); if(s.status) return s.status;
  if(t.escalated) return 'escalated';
  if(t.reused) return 'solved'; return 'new';
}
function statusPill(t){
  const s=statusOf(t);
  if(s==='solved') return '<span class="pill p-ok">已解决</span>';
  if(s==='escalated') return '<span class="pill p-purple">已升级 L2</span>';
  if(s==='pending') return '<span class="pill p-warn">待专家批准</span>';
  if(s==='closed') return '<span class="pill p-ok">已归档</span>';
  return '<span class="pill p-new">待处理</span>';
}

function renderKPIs(){
  const measured = P.meta && P.meta.measured;
  document.getElementById('kpis').innerHTML = P.kpi.map(k=>(
    `<div class="kpi"><div class="v">${esc(k.v)}</div><div class="l">${esc(k.l)}</div><div class="s">${esc(k.s)}</div></div>`
  )).join('') + `<div class="mini" style="grid-column:1/-1;margin-top:2px">
    以上四个指标的来源：<code>outputs/runs.csv</code>（本次跑批 ${esc(String((P.meta&&P.meta.runs)||'—'))} 次重复 × ${esc(String((P.meta&&P.meta.n_tickets)||'—'))} 张工单）。
    ${measured?'标注为实测（真 Meko + 真模型）。':'**当前是 MOCK / 未实测**：Mock Meko + 桩模型，数字只验证界面与流程，不代表模型效果。'}</div>`;
}

function renderModeBadge(){
  const m = P.meta || {};
  const el = document.getElementById('modeBadge');
  if(!el) return;
  if(m.measured){
    el.innerHTML = `<div class="badge ok">实测数据 · ${esc(m.mode)} / ${esc(m.llm)} · 缓存 ${esc(m.cache||'off')}</div>`;
  } else {
    el.innerHTML = `<div class="badge mock"><b>MOCK / 未实测</b> · 本次跑批为 ${esc(m.mode||'mock')} Meko + ${esc(m.llm||'stub')} 模型（live=false，缓存 ${esc(m.cache||'off')}）。
      下面的工单、步数、token、批准状态都是这轮跑的产物，用于验证界面与流程，<b>不构成模型效果证据</b>；接上真实 Meko 与真实模型后必须重跑并替换。</div>`;
  }
}

const FILTERS=[['all','全部'],['rep','重复进线'],['trap','陷阱'],['zh','中文'],['en','English']];
function renderFilters(){
  document.getElementById('filters').innerHTML = FILTERS.map(([k,l])=>
    `<span class="chip ${filt===k?'on':''}" onclick="setFilter('${k}')">${l}</span>`).join('');
}
function setFilter(k){filt=k;renderFilters();renderList();}

function visible(){
  return P.tickets.filter(t=>{
    if(filt==='rep') return t.rep;
    if(filt==='trap') return t.trap;
    if(filt==='zh') return t.lang==='zh';
    if(filt==='en') return t.lang==='en';
    return true;
  });
}
function renderList(){
  const ts=visible();
  document.getElementById('cnt').textContent = ts.length+' 张';
  document.getElementById('list').innerHTML = ts.map(t=>{
    const tag = t.rep?'<span class="pill p-ok">复用</span>':(t.trap?'<span class="pill p-bad">陷阱</span>':'');
    return `<div class="item ${cur&&cur.id===t.id?'on':''}" onclick="openTicket('${t.id}')">
      <div class="row1"><span class="t">${esc(t.subj)}</span>${statusPill(t)}</div>
      <div class="m">${tag} ${esc(t.id)} · ${esc(t.cat)} · ${t.lang==='zh'?'中文':'EN'} · ${esc(t.ch)}</div></div>`;
  }).join('');
}

function openTicket(id){
  cur = P.tickets.find(t=>t.id===id) || P.tickets[0];
  renderList(); renderThread(); renderSide();
}

function renderThread(){
  const t=cur; if(!t) return;
  document.getElementById('thead').innerHTML = `
    <div class="h"><div style="flex:1">
      <h2>${esc(t.subj)}</h2>
      <div class="meta"><span>${esc(t.id)}</span><span>${esc(t.cat)}</span><span>${esc(t.tier)}</span>
      <span>${esc(t.ver)}</span><span>${t.lang==='zh'?'中文':'English'}</span><span>${esc(t.ch)}</span>${statusPill(t)}</div>
    </div></div>`;

  let msgs = `<div class="day">客户在 ${esc(t.ch)} 渠道进线</div>`;
  msgs += `<div class="msg"><div class="av c">客</div><div><div class="who">客户 · ${esc(t.tier)}</div>
    <div class="bub">${esc(t.body)}</div></div></div>`;

  if(role==='L2' && t.reused){
    msgs += `<div class="note">专家视角：这张单一线已经处理过（${t.steps} 步 / ${t.tok.toLocaleString()} tokens），
      用的是 ${esc(t.card_expert)} 在 ${esc(t.card_from)} 写下的经验。你不需要重做，只需要决定这条经验批不批。</div>`;
  }
  if(t.trap){
    msgs += `<div class="note">系统提示：检索到一条字面相似的历史经验，但版本与根因证据不匹配，
      系统没有套用它，本单按从零求解处理。</div>`;
  }

  msgs += `<div class="msg me"><div class="av a">${role==='L2'?'专':'一'}</div><div><div class="who" style="text-align:right">
      ${role==='L2'?'王敏（L2）':'赵一（L1）'} · 起草</div>
    <div class="bub">${esc(t.reply)}</div></div></div>`;

  if(t.reused && t.card_from){
    msgs += `<div class="note">这条回复引用了 ${esc(t.card_expert)} 在 ${esc(t.card_from)} 的处置。
      用时 ${t.steps} 步 / ${t.tok.toLocaleString()} tokens（这类单从零处理平均 ${t.base_steps} 步 / ${t.base_tok.toLocaleString()} tokens）。
      <button class="src" onclick="openDrawer('${esc(t.card_id)}')">看来源</button></div>`;
  }
  document.getElementById('msgs').innerHTML = msgs;
  renderComposer();
}

function renderComposer(){
  const t=cur, s=statusOf(t);
  let btns='';
  if(role==='L2'){
    const c = (t.card_id ? P.cards.find(x=>x.id===t.card_id) : null)
           || (t.wrote_id ? P.cards.find(x=>x.id===t.wrote_id) : null);
    if(!t.ok && !(c && c.status==='proposed' && (c.steps||[]).length>=2 && c.quote)){
      btns = `<button class="btn purple" onclick="escalate()">转人工复核</button>
              <button class="btn ghost" onclick="markBlocked()">标记不得入库</button>`;
    } else if(c && (c.status==='proposed' || st(t).status==='pending')){
      btns = `<button class="btn purple" onclick="approve()">批准这条经验入库</button>
              <button class="btn ghost" onclick="reject()">驳回</button>`;
    } else {
      btns = `<button class="btn" onclick="handBack()">转回一线</button>
              <button class="btn ghost" onclick="openDrawer('${esc(t.card_id||t.wrote_id||'')}')">看证据</button>`;
    }
  } else {
    if(!t.ok){
      btns = `<button class="btn" onclick="escalate()">转人工复核（未通过自检）</button>
              <button class="btn ghost" onclick="saveDraft()">存草稿</button>`;
    } else if(s==='solved'||s==='closed'){
      btns = `<button class="btn primary" onclick="markReplied()">标记已回复</button>
              <button class="btn" onclick="archiveTicket()">归档</button>
              <button class="btn ghost" onclick="openDrawer('${esc(t.card_id||'')}')">来源</button>`;
    } else {
      btns = `<button class="btn primary" onclick="markReplied()">标记已回复</button>
              <button class="btn" onclick="escalate()">升级给专家</button>
              <button class="btn ghost" onclick="saveDraft()">存草稿</button>`;
    }
  }
  document.getElementById('composer').innerHTML = btns;
}

/* 下面这些动作只改**当前页面里的状态**，不写回账本、也不对外发消息。
   按钮文案与 toast 都按这个事实写，不假装真的发出去了。 */
function setStatus(s,note){state[cur.id]={...(state[cur.id]||{}),status:s};renderList();renderThread();renderSide();if(note)toast(note);}
function markReplied(){setStatus('solved','页面状态：已标记为已回复（演示，未真实对外发送）');}
function archiveTicket(){setStatus('closed','页面状态：已归档');}
function saveDraft(){toast('页面状态：草稿已存到当前会话（刷新后丢失）');}
function escalate(){setStatus('escalated','页面状态：已转 L2 复核，上下文一并带过去');}
function handBack(){setStatus('new','页面状态：已转回一线（未写回任何系统）');}
function cardOf(){
  return (cur.card_id?P.cards.find(x=>x.id===cur.card_id):null)
      || (cur.wrote_id?P.cards.find(x=>x.id===cur.wrote_id):null);
}
function markBlocked(){
  const c=cardOf(); if(c) c.status='blocked';
  setStatus('pending','页面状态：已标记不得入库（演示，账本不变）');
}
function reject(){
  const c=cardOf(); if(c) c.status='rejected';
  setStatus('new','页面状态：已驳回，卡片在这一页不再对一线开放（演示）');
}
function approve(){
  const c=cardOf();
  if(c) c.status='approved';
  setStatus('closed','页面状态：已批准，本页内后续同类单会命中它（演示，未写回账本）');
}

function renderSide(){
  const t=cur; if(!t) return;
  const card = P.cards.find(x=>x.id===t.card_id)
             || (t.wrote_id?P.cards.find(x=>x.id===t.wrote_id):null);
  let html = `<div class="sec"><div class="h"><span class="lab">客户</span></div>
    <div class="kv"><span>等级</span><b>${esc(t.tier)}</b></div>
    <div class="kv"><span>产品版本</span><b>${esc(t.ver)}</b></div>
    <div class="kv"><span>渠道</span><b>${esc(t.ch)}</b></div>
    <div class="kv"><span>语言</span><b>${t.lang==='zh'?'中文':'English'}</b></div></div>`;

  html += `<div class="sec"><div class="h"><span class="lab">这次处置</span></div>
    <div class="kv"><span>判定根因</span><b>${esc(t.root)}</b></div>
    <div class="kv"><span>根因是否正确</span><b style="color:${t.ok?'var(--ok)':'var(--bad)'}">${t.ok?'正确':'错误'}</b></div>
    <div class="kv"><span>关键动作覆盖</span><b>${(t.coverage*100).toFixed(0)}%</b></div>
    <div class="kv"><span>步数</span><b>${t.steps} 步</b></div>
    <div class="kv"><span>Token</span><b>${t.tok.toLocaleString()}</b></div>
    <div class="kv"><span>无记忆系统（同批，评测口径）</span><b style="color:var(--dim)">${t.base_steps} 步 / ${t.base_tok.toLocaleString()}</b></div>
    ${t.ok?'':`<div class="mini" style="color:var(--bad);margin-top:6px">未通过自检：根因判定与标准答案不一致，这张单不允许自动发送，也不允许把处置写进经验库。</div>`}
    <div class="mini" style="color:var(--dim);margin-top:6px">「是否正确」「覆盖」「无记忆系统」三行是评测口径，来自跑批对照；一线界面上只会看到判定根因。</div></div>`;

  if(card){
    const LBL={approved:'已批准',proposed:'待批准',revoked:'已冲销',rejected:'已驳回',blocked:'已标记不得入库'};
    const CLS={approved:'p-ok',proposed:'p-warn',revoked:'p-bad',rejected:'p-bad',blocked:'p-bad'};
    const label = LBL[card.status] || card.status;
    const cls = CLS[card.status] || 'p-warn';
    html += `<div class="sec"><div class="h"><span class="lab">用到的经验</span>
      <button class="src" onclick="openDrawer('${card.id}')">来源</button></div>
      <div class="card"><div class="top2"><span class="pill ${cls}">${label}</span>
        <span>${esc(card.ver||'')}</span><span>·</span><span>复用 ${card.n_usage} 次</span></div>
        <div class="root">${esc(card.root)}</div>
        <div class="from">由 <b>${esc(card.expert)}</b>（${esc(card.expert_role)}）在 <b>${esc(card.t)}</b> 写下</div>
        <div class="mini">这张单就是靠它，${t.steps} 步出结果；没有它，一线会走 ${t.base_steps} 步、并且有 ${t.trap?'较大概率踩到相邻的陷阱':'更高概率升级人工'}。</div>
      </div></div>`;
  } else {
    html += `<div class="sec"><div class="h"><span class="lab">用到的经验</span></div>
      <div class="mini">${t.trap
        ? '系统检索到一条字面相似的经验，但版本/根因证据不匹配，因此没有套用；本单按从零求解处理。'
        : '这张单没有用别人的经验——它是这个根因第一次进线，从零排查、'+t.steps+' 步出结果（无记忆系统要 '+t.base_steps+' 步）。处理完把步骤写成卡，后面的同类单就能直接用。'}</div></div>`;
  }

  if(t.wrote_id && t.ok){
    const stc = (P.cards.find(c=>c.id===t.wrote_id)||{}).status;
    html += `<div class="sec"><div class="h"><span class="lab">这张单产出了什么</span>
      <span class="pill ${stc==='approved'?'p-ok':'p-warn'}">${stc==='approved'?'已批准':'待批准'}</span></div>
      <div class="mini">已写入经验卡 <code>${esc(t.wrote_id)}</code>（${stc==='approved'?'已批准':'待批准'}）。
      ${stc==='approved'?'它已经被后面 '+t.wrote_usage+' 张同类单复用。':'L2 批准后，一线遇到同类单会直接命中。'}</div></div>`;
  }

  html += `<div class="sec"><div class="h"><span class="lab">下一步</span></div>
    <div class="mini">${role==='L2'
      ? '专家视角：批准后这条经验会进入集体记忆，一线下次遇到同类单直接命中，不必再升级。'
      : '一线视角：如果这张单的判断你没把握，点「升级给专家」；上下文会一起带过去，专家不用重新问客户。'}</div></div>`;

  document.getElementById('side').innerHTML = html;
}

function openDrawer(cardId){
  const c = P.cards.find(x=>x.id===cardId) || null;
  const t = cur;
  let h = `<button class="close" onclick="closeDrawer()">×</button>`;
  if(!c){ h += `<h3>这张单没有命中经验</h3><p>它是一次从零求解，处理过程仍被记录，可随时重放。</p>`;
    document.getElementById('dbody').innerHTML=h; document.getElementById('drawer').classList.add('on'); return; }
  h += `<h3>这条经验是怎么来的</h3><p class="row">卡片 <code>${esc(c.id)}</code> · ${esc(c.root)} · 版本 ${esc(c.ver||'—')} · 状态 ${esc(c.status)}</p>
    <h4>谁写的</h4><p><b>${esc(c.expert)}</b>（${esc(c.expert_role)}）在工单 <b>${esc(c.t)}</b> 上首次处理，写下这张卡，日期 ${esc(c.created||'—')}。</p>
    <h4>依据</h4><p>${esc(c.quote||'证据引用来自原工单会话记录。')}</p>
    <h4>处理步骤</h4><p>${(c.steps||[]).map((s,i)=>`${i+1}. ${esc(s)}`).join('<br>')}</p>
    <h4>被谁用过</h4><p>被 ${c.n_usage} 条决策引用。当前这张单（${esc(t?t.id:'')}）是其中之一。</p>
    <h4>如果这条经验是错的</h4><p class="row">影响半径 <b>${c.n_usage}</b> 条下游决策，其中涉及 <b>${affectedTickets(c)}</b> 张工单；按每条 8 元返工成本估算约 <b>¥${(c.n_usage*8).toLocaleString()}</b>。</p>
    <p style="margin-top:10px"><button class="btn" onclick="revoke('${esc(c.id)}')">冲销这条经验（仅本页）</button>
    <code style="margin-left:8px">python scripts/replay.py --revoke ${esc(c.id)}</code></p>
    <p class="row" style="margin-top:14px">这一段是审计能力，刻意收在第二层：一线不需要看，合规和主管需要时能一次点开。</p>`;
  document.getElementById('dbody').innerHTML=h;
  document.getElementById('drawer').classList.add('on');
}
function affectedTickets(c){
  const ids = new Set();
  (c.usage||[]).forEach(d=>{const m=String(d).match(/TCK-\d+/); if(m) ids.add(m[0]);});
  return ids.size || 0;
}
function revoke(id){
  const c=P.cards.find(x=>x.id===id); if(c) c.status='revoked';
  closeDrawer(); toast('页面状态：该卡在本页对后续工单失效（演示，账本需用 replay.py 冲销）');
  renderThread(); renderSide(); renderList();
}
function closeDrawer(){document.getElementById('drawer').classList.remove('on');}

function renderJourney(){
  const t = P.tickets.find(x=>x.rep && x.reused && x.card_expert && x.card_from);
  if(!t){document.getElementById('journey').innerHTML='<p class="mini">暂无</p>';return;}
  const c = P.cards.find(x=>x.id===t.card_id) || {};
  const first = P.tickets.find(x=>x.id===t.card_from) || {};
  document.getElementById('journey').innerHTML = `
  <div class="timeline">
    <div class="step"><div class="n">STEP 1 · 专家遇到新问题</div><div class="ti">${esc(c.expert||'专家')} 处理 ${esc(t.card_from)}</div>
      <div class="d">${esc(first.subj||'')}<br>首次遇到这个根因，走了 ${first.base_steps||'—'} 步，把处置步骤和证据一起写下。</div></div>
    <div class="step"><div class="n">STEP 2 · 主管批准</div><div class="ti">经验进入集体记忆</div>
      <div class="d">卡片 <code>${esc(c.id||'')}</code> 从 proposed 变为 approved。没批准的经验不会对一线开放——这是 human-in-the-loop 那道闸。</div></div>
    <div class="step"><div class="n">STEP 3 · 一线再遇到同类单</div><div class="ti">${esc(t.id)} 由赵一 ${t.steps} 步解决</div>
      <div class="d">${esc(t.subj)}<br>没有升级、没有重新排查，命中 ${esc(c.expert||'')} 的经验，${t.tok.toLocaleString()} tokens 出结果。</div></div>
  </div>`;
}

function renderEvidence(){
  const f = P.faults.map(x=>`<tr><td>${esc(x.id)}</td><td>${esc(x.name)}</td>
    <td style="color:${x.passed?'var(--ok)':'var(--bad)'};font-weight:600">${x.passed?'PASS':'FAIL'}</td>
    <td style="color:var(--dim)">${esc(x.obs)}</td></tr>`).join('');
  const b = P.board.map(x=>`<tr><td><b>${esc(x.s)}</b></td><td class="num">${(x.cost*100).toFixed(0)}%</td>
    <td class="num">${(x.ci[0]*100).toFixed(0)}–${(x.ci[1]*100).toFixed(0)}%</td>
    <td class="num">${(x.reuse*100).toFixed(0)}%</td><td class="num">${(x.false*100).toFixed(1)}%</td>
    <td class="num">${x.q.toFixed(2)}</td></tr>`).join('');
  document.getElementById('evgrid').innerHTML = `
    <div><table><thead><tr><th>#</th><th>注入的事故</th><th>结果</th><th>观察</th></tr></thead><tbody>${f}</tbody></table>
      <p class="mini">七类事故全部注入并断言，跑 <code>python -m src.faults</code> 可复现。</p></div>
    <div><table><thead><tr><th>系统</th><th>成本</th><th>95% CI</th><th>复用</th><th>误复用</th><th>质量</th></tr></thead><tbody>${b}</tbody></table>
      <p class="mini">成本比 = 相对全量上下文的 token 支出，按工单聚类 bootstrap（2000 次）给区间；单测与 CI 见仓库（<code>python -m pytest -q</code>）。</p></div>`;
}

function renderFoot(){
  const m = P.meta || {};
  const basis = m.measured
    ? '本次为实测跑批（真 Meko + 真模型）'
    : `本次为 <b>MOCK / 未实测</b> 跑批（${esc(m.mode||'mock')} Meko + ${esc(m.llm||'stub')} 模型，live=false）`;
  document.getElementById('foot').innerHTML =
    `演示：<a href="demo.mp4">4 分 42 秒旁白版录屏</a>（画面与数字全部来自本页同一份产物；旁白为合成语音，不出真人）。<br>
     数据：<code>outputs/runs.csv</code>（${P.meta.n_tickets} 张工单 × ${P.meta.runs||'—'} 次重复）· <code>outputs/ledger_gate.json</code>（${P.meta.n_cards} 张经验卡）· <code>outputs/faults.json</code> · <code>outputs/leaderboard.json</code>。页面无手写数字。<br>
     性质：${basis}；数字只用于验证界面与流程，不构成模型效果证据。<br>
     边界：角色名（赵一 / 王敏 / 陈锐 / 李岚）、客户等级与进线日期为演示合成；工单原文、处置步数、token 数、根因判定、经验来源与复用次数均来自跑批产物。页面上的按钮只改当前页面状态，不写回账本、不对外发送消息。<br>
     评分口径：「根因是否正确」「关键动作覆盖」「无记忆系统」三行来自跑批对照，属评测层，不是一线界面上会看到的信息。<br>
     数据口径：<b>未连 AMP</b>；关系型那部分（污染半径 / 类别缺口 / 陷阱暴露 / 版本漂移）用本机 <b>SQLite 跑同一份 <code>sql/schema.sql</code> DDL 与同一份 queries.sql</b>，产物见 <code>outputs/sql_join.md</code>——换了 AMP 端点只换连接串，查询不改，但不要读成「在生产 Postgres 上跑过」。`;
}

function setRole(r){
  role=r;
  document.getElementById('rL1').classList.toggle('on',r==='L1');
  document.getElementById('rL2').classList.toggle('on',r==='L2');
  renderThread(); renderSide();
}

renderModeBadge(); renderKPIs(); renderFilters(); renderList();
openTicket((P.tickets.find(t=>t.rep && t.reused && t.card_from) || P.tickets[0]).id);
renderJourney(); renderEvidence(); renderFoot();
</script></body></html>
"""


def main():
    payload = build_payload()
    html = HTML.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {OUT} ({len(html)/1024:.0f} KB, {len(payload['tickets'])} tickets, {len(payload['cards'])} cards)")


if __name__ == "__main__":
    main()