/* 处理台：左边是排好序的待办，中间对话，右边客户卡。 */
'use strict';
const D = { filter: 'todo', q: '', drafts: {}, ai: {}, seq: 0, show: 80, older: {}, redo: {}, tried: {}, pos: 0 };
// 写了一半的回复，刷新页面也不丢；关掉标签页就清空
try { D.drafts = JSON.parse(sessionStorage.getItem('drafts')) || {}; } catch (e) { /* 没有可用的存储时只留在内存里 */ }
const keepDraft = (id, text) => { if (text) D.drafts[id] = text; else delete D.drafts[id]; try { sessionStorage.setItem('drafts', JSON.stringify(D.drafts)); } catch (e) { /* 同上 */ } };

const rowOf = id => S.desk?.rows.find(r => r.id === id);
const visible = () => S.desk.rows.filter(r => {
  const s = r.plan.state, old = !!r.plan.stale;
  if (D.q) return `${r.name} ${r.company} ${r.phone} ${r.last?.text}`.toLowerCase().includes(D.q.toLowerCase());
  if (D.filter === 'all') return true;
  if (D.filter === 'old') return old && (s === 'reply' || s === 'due');
  return !old && (D.filter === 'todo' ? s === 'reply' || s === 'due' : s === D.filter);
});

function whyLine(r) {
  if (r.plan.state === 'reply') { const h = (Date.now() - date(r.plan.since)) / 36e5; return [waited(r.plan.since).replace(/^(\d+ 天)$/, '等了 $1'), h > 4 && !r.plan.stale && 'AB'.includes(r.grade)]; }
  if (r.plan.state === 'due') return ['该跟进', false];
  if (r.plan.state === 'scheduled') return [`${dayName(r.plan.due)}跟进`, false];
  return [r.stage_label, false];
}

function drawQueue() {
  const c = S.desk.counts, list = $('.q-list'); if (!list) return;
  const seg = [['todo', `待办 ${few(S.desk.todo.length)}`], ['reply', `待回复 ${few(c.reply)}`], ['due', `该跟进 ${few(c.due)}`], ['all', '全部']];
  $('.q-head .seg').innerHTML = seg.map(([k, l]) => `<button data-act="filter" data-k="${k}" aria-pressed="${D.filter === k && !D.q}">${l}</button>`).join('');
  const every = visible(), rows = every.slice(0, D.show), old = S.desk.shelved.length;
  const back = D.filter === 'old' && !D.q ? '<button class="q-note" data-act="filter" data-k="todo">← 回到待办</button><p class="q-note muted">等回复超过 7 天，或跟进过期超过 21 天。值得的回一条，不用回的标记掉。</p>' : '';
  const more = every.length > rows.length ? `<button class="q-note" data-act="showmore">再显示一些（还有 ${every.length - rows.length} 位）</button>` : '';
  const shelf = D.filter === 'todo' && !D.q && old ? `<button class="q-note" data-act="shelf">另有 ${old} 位搁置较久，点这里看</button>` : '';
  const html = back + (rows.map(r => {
    const [why, hot] = whyLine(r);
    return `<button class="q-item" data-act="pick" data-id="${r.id}" ${r.id === S.cid ? 'aria-current="true"' : ''}>${avatar(r.name, r.grade)}<span class="grow"><span class="row"><span class="who cut grow">${esc(r.name)}</span><span class="why ${hot ? 'hot' : ''}">${esc(why)}</span></span><span class="msg cut">${r.last.dir === 'outbound' ? '你：' : ''}${esc(r.last.text)}</span></span></button>`;
  }).join('') || `<div class="q-empty">${D.q ? '没有找到这位客户' : D.filter === 'all' ? '还没有对话' : '都处理完了。<br>新消息和到期的跟进会出现在这里。'}</div>`) + more + shelf;
  const at = lineup().indexOf(S.cid); if (at >= 0) D.pos = at; else if (S.shown !== S.cid) D.pos = 0;
  if (html === D.html && list.childElementCount) return;  // 没有变化就不重画，滚动和焦点都不动
  const focus = list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  list.innerHTML = D.html = html;
  if (focus) $(`.q-item[data-id="${focus}"]`, list)?.focus({ preventScroll: true });
}
/* 从别的页面点进来时，让左边的列表也停在这位客户上 */
function revealPicked() {
  const at = visible().findIndex(r => r.id === S.cid);
  if (at < 0) return;
  if (at >= D.show) { D.show = at + 20; drawQueue(); }
  $('.q-item[aria-current]')?.scrollIntoView({ block: 'nearest' });
}

const composerHtml = () => canEdit() ? `<div class="compose"><textarea id="box" placeholder="写回复${matchMedia('(pointer:coarse)').matches ? '' : `，${isMac ? '⌘' : 'Ctrl'} + Enter 发送`}" aria-label="回复内容"></textarea>
  <div class="row wrap"><button class="icon-btn" data-act="attach" aria-label="发送图片或文件" title="发送图片或文件">${icon('clip')}</button><input type="file" id="pickfile" hidden accept=".pdf,.jpg,.jpeg,.png,.webp,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.csv,.txt,.zip,.dwg,.mp4">${S.me.agent.on ? '' : '<button class="btn s" data-act="draft">让 AI 起草</button>'}<button class="btn s plain" data-act="noreply" id="noreply" hidden>不用回复</button><span class="grow"></span><button class="btn s plain hide-m" data-act="next"><span><span class="hide-t">跳过，看</span>下一位</span></button><button class="btn go" data-act="send">${icon('send')}发送</button></div></div>` : '<div class="compose muted">你的角色是只读，不能发送消息。</div>';

S.pages.desk = async (arg, changed) => {
  await loadDesk(); S.all = S.all || S.desk.rows;
  if (S.page !== 'desk') return;
  const wide = innerWidth > 760, id = Number(arg) || null;
  if (!S.desk.rows.length && !id) { S.cid = null; setTitle('处理台'); return welcome(); }
  const target = id || (wide ? (rowOf(S.cid) && S.cid) || S.desk.todo[0] || S.desk.rows[0]?.id : null);
  if (changed || !$('.desk')) {
    $('#view').innerHTML = `<div class="desk"><section class="queue" aria-label="客户队列"><div class="q-head"><input class="in" id="q" type="search" placeholder="搜索客户或消息" aria-label="搜索客户或消息" value="${esc(D.q)}"><div class="seg"></div></div><div class="q-list"></div></section>
      <section class="chat" aria-label="对话"></section><aside class="card" aria-label="客户资料"></aside></div>`;
    D.html = null;
    $('#q').oninput = e => { D.q = e.target.value.trim(); D.show = 80; drawQueue(); };
    S.shown = null;
  }
  const moved = target !== S.cid || !S.shown;
  S.cid = target;
  setTitle('处理台', S.desk.todo.length ? `${S.desk.todo.length} 位等你处理` : '都处理完了');
  $('.desk').classList.toggle('open', !!id);
  document.body.classList.toggle('in-chat', !!id);
  drawQueue(); drawTop(); if (moved) revealPicked();
  if (target && moved) await openChat(target);
};

function welcome() {
  const me = S.me, step = (n, ok, title, tip, btn) => `<div class="step ${ok ? 'done' : ''}"><b>${ok ? '✓' : n}</b><div class="grow"><strong>${title}</strong><p class="muted small">${tip}</p></div>${ok ? '' : btn}</div>`;
  $('#view').innerHTML = `<div class="start"><div><h2 style="font-size:22px">还差几步就能开始</h2><p class="muted">完成后，客户消息会自动出现在这里，并按重要程度排好。</p></div>
    ${step(1, me.bridge.connected, '连接 WhatsApp', '用手机扫一次码', isAdmin() ? '<a class="btn go" href="#settings">去连接</a>' : '')}
    ${step(2, me.has_key, '填写 AI 的 API Key', '用来起草回复，不填也能手动使用', isAdmin() ? '<a class="btn" href="#settings">去填写</a>' : '')}
    ${step(3, S.desk.counts.customers > 0, '导入已有客户', '支持 Excel 和 CSV，也可以等客户来消息自动建档', canEdit() ? '<a class="btn" href="#customers">去导入</a>' : '')}</div>`;
}

const chatUrl = id => `/crm/customers/${id}${D.older[id] ? '?limit=' + D.older[id] : ''}`;
async function openChat(id) {
  const seq = ++D.seq;
  const d = await api(chatUrl(id));
  if (seq !== D.seq || S.page !== 'desk') return;
  S.detail = d; S.shown = id;
  $('.chat').innerHTML = `<div class="c-head"></div><div class="msgs" tabindex="0" aria-label="消息记录"></div><div class="tips"></div>${composerHtml()}`;
  const box = $('#box');
  if (box) {
    box.value = D.drafts[id] || ''; fit(box);
    box.oninput = () => { keepDraft(id, box.value); fit(box); };
    box.onkeydown = e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); $('[data-act=send]').click(); } };
  }
  drawChat(true); drawCard(); freshen(d);
}
const fit = b => { b.style.height = 'auto'; b.style.height = Math.min(b.scrollHeight, 220) + 'px'; };
const sig = d => JSON.stringify([d.agent && [d.agent.trace, d.agent.state, d.agent.held, d.agent.memory, d.agent.result.reason, d.agent.result.draft], d.more, d.messages.map(m => [m.id, m.status]), d.ai_paused_until, d.plan, d.stage, d.grade, d.owner, d.notes, d.order_list]);

function drawChat(first) {
  const d = S.detail, paused = date(d.ai_paused_until) > new Date();
  $('.c-head').innerHTML = `<button class="icon-btn back" data-act="back" aria-label="返回列表">${icon('back')}</button><span class="hide-m">${avatar(d.name, d.grade, 'lg')}</span><div class="grow"><h2 class="cut">${esc(d.name)}</h2>
    <p class="small muted cut">${esc([d.company, d.local && (d.local.time ? `${place(d.local.country)}现在 ${d.local.time}${d.local.night ? '（休息时间）' : ''}` : place(d.local.country))].filter(Boolean).join('，') || tel(d.phone))}</p></div>
    ${S.me.demo && canEdit() ? '<button class="btn s plain" data-act="simulate">模拟来信</button>' : ''}${canEdit() && (paused || !S.me.agent.review_only) ? `<button class="btn s" data-act="takeover">${paused ? '恢复 AI 回复' : '我来回复'}</button>` : ''}<button class="icon-btn open-card" data-act="card" aria-label="查看客户资料">${icon('card')}</button>`;
  if ($('[data-act=takeover]')) $('[data-act=takeover]').title = paused ? `AI 对这位客户暂停到 ${dayName(d.ai_paused_until)} ${hm(d.ai_paused_until)}` : 'AI 暂停回复这位客户 2 小时';
  const box = $('.msgs'), stick = first || box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  let day = '';
  const status = { failed: '没有发出去', unknown: '结果不明，请先看手机', pending: '发送中' };
  box.innerHTML = (d.more ? '<button class="btn s older" data-act="older">看更早的消息</button>' : '') + (d.messages.map(m => {
    const n = dayName(m.sent_at), head = n !== day ? `<div class="day">${esc(day = n)}</div>` : '', out = m.direction === 'outbound';
    return `${head}<div class="m ${out ? 'out' : ''} ${esc(m.status)}" id="m${m.id}">${attached(m)}<small>${hm(m.sent_at)}${out ? (m.ai_generated ? ' AI' : ' 人工') : ''}${out && status[m.status] ? ' ' + status[m.status] : ''}</small></div>`;
  }).join('') || '<div class="q-empty">还没有消息。在下面写第一条，或者等客户先发来。</div>');
  if ($('#noreply')) $('#noreply').hidden = d.plan.state !== 'reply';
  drawTip();
  if (stick) {
    box.scrollTop = box.scrollHeight;
    // 图片加载完会变高，仍然停在最新一条
    $$('img,video', box).forEach(x => x.addEventListener(x.tagName === 'IMG' ? 'load' : 'loadedmetadata', () => { box.scrollTop = box.scrollHeight; }, { once: true }));
  }
}

/* 图片、语音、视频和文件。没下载到的，说明去哪里看。 */
const KIND = { image: '图片', audio: '语音', video: '视频', document: '文件', sticker: '贴纸' };
const bytes = n => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n ? `${Math.max(1, Math.round(n / 1024))} KB` : '';
function attached(m) {
  const kind = KIND[m.message_type], f = m.media, url = `/admin/api/crm/media/${m.id}`;
  if (!kind) return linked(m.content);
  let words = m.content.replace(/^\[[^\]]{1,6}\]\s*/, ''); if (f?.name && words.startsWith(f.name)) words = words.slice(f.name.length).trim();
  const note = words ? `<span class="cap">${linked(words)}</span>` : '';
  if (!f?.ok) return `<b>${kind}</b> ${esc(f?.error === 'too_large' ? '超过 50 MB，请在手机上查看' : '请在手机上查看')}${f?.name ? `<span class="cap">${esc(f.name)}</span>` : ''}${note}`;
  if (f.inline && f.mime.startsWith('image/')) return `<a class="pic" href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="${words ? esc(words) : m.direction === 'outbound' ? '发出的图片' : '客户发来的图片'}" loading="lazy"></a>${note}`;
  if (f.inline && f.mime.startsWith('audio/')) return `<audio controls preload="none" src="${url}" aria-label="语音"></audio>${note}`;
  if (f.inline && f.mime.startsWith('video/')) return `<video controls preload="metadata" playsinline src="${url}" aria-label="视频"></video>${note}`;
  return `<a class="file" href="${url}" ${f.inline ? 'target="_blank" rel="noopener"' : 'download'}>${icon('doc')}<span class="grow"><b>${esc(f.name || kind)}</b><i>${esc([f.mime === 'application/pdf' ? 'PDF' : '', bytes(f.size)].filter(Boolean).join('，'))}</i></span></a>${note}`;
}

/* 网址可以点开。先转义再加链接，客户发来的内容不会变成页面代码。 */
const linked = t => esc(t).replace(/https?:\/\/[^\s<>"'，。；（）]+?(?=(?:[.,;:!?)]|&quot;|&#39;|&gt;)*(?:[\s，。；（）]|$))/g, u => `<a href="${u}" target="_blank" rel="noopener noreferrer nofollow">${u}</a>`);

function drawTip() {
  const d = S.detail, ai = D.ai[d.id], p = d.plan, el = $('.tips'); if (!el) return;
  if (!canEdit()) { el.innerHTML = ''; return; }
  if (D.marked === d.id && p.marked) {
    const n = nextId();
    el.innerHTML = `<div class="hint row wrap"><span class="grow">已标记为不用回复，客户再来消息会重新提醒你。</span><button class="btn s" data-act="unmark">撤销</button>${n ? `<button class="btn go s" data-act="next">处理下一位：${esc(rowOf(n).name)}</button>` : ''}</div>`;
  } else if (D.sent === d.id && p.state !== 'reply') {
    const n = nextId();
    el.innerHTML = `<div class="hint row wrap"><span class="grow">已发送。${p.state === 'scheduled' ? `客户不回的话，${dayName(p.due)}提醒你跟进。` : ''}</span>${n ? `<button class="btn go s" data-act="next">处理下一位：${esc(rowOf(n).name)}</button>` : '<span class="muted">待办已清空</span>'}</div>`;
  } else if (ai) {
    el.innerHTML = ai.draft ? `<div class="hint"><strong>AI 草稿，核对后再发</strong><blockquote>${esc(ai.draft)}</blockquote>${ai.sources?.length ? `<details><summary>依据 ${ai.sources.length} 条资料</summary>${ai.sources.map(s => `<p>${esc(s.title || '')}：${esc(s.text)}</p>`).join('')}</details>` : ''}
      <div class="row"><button class="btn s go" data-act="useai">填入输入框</button><button class="btn s" data-act="dropai">不用</button></div></div>`
      : `<div class="hint row"><span class="grow"><strong>AI 没有起草。</strong>${esc(ai.reason)}</span><button class="btn s" data-act="dropai">知道了</button></div>`;
  } else if (p.state === 'due' && D.drafts[d.id] !== p.draft) {
    el.innerHTML = `<div class="hint"><strong>${esc(p.why)}</strong>${d.local?.night ? ' <span class="tag warn">对方现在是休息时间</span>' : ''}<blockquote>${esc(p.draft)}</blockquote>
      <div class="row wrap"><button class="btn s go" data-act="usefollow">填入输入框</button><button class="btn s" data-act="snooze" data-days="3">3 天后再说</button><button class="btn s" data-act="stopfollow">不再跟进</button></div></div>`;
  } else el.innerHTML = agentTip(d);
}

const STEPS = [['new', '询盘'], ['qualify', '确认'], ['selected', '选型'], ['quoted', '报价'], ['won', '成交']];
function drawCard() {
  const d = S.detail, edit = canEdit(), dis = edit ? '' : 'disabled', f = d.facts;
  const quote = (k, cls, text) => `<button class="${cls}" data-act="quote" data-mid="${f[k].source}" title="看原话：${esc(f[k].quote)}">${esc(text)}</button>`;
  const plan = d.plan, planText = plan.state === 'scheduled' ? `${dayName(plan.due)} ${hm(plan.due)}，第 ${plan.step} 次` : plan.why, at = STEPS.findIndex(s => s[0] === d.stage);
  const others = ['fuel', 'electrical', 'duty', 'site'].filter(k => f[k]);
  $('.card').innerHTML = `<button class="icon-btn close-card" data-act="card" aria-label="关闭">${icon('x')}</button>
  <section class="want"><h3>客户想要</h3>${f.power ? quote('power', 'size', f.power.value + (f.quantity ? ` × ${parseInt(f.quantity.value) || f.quantity.value}` : '')) : `<p class="size">还没说功率</p>`}
    <div class="facts">${others.map(k => quote(k, '', f[k].value)).join('')}${d.missing.filter(k => k !== 'power').map(k => `<span class="no">还差${esc(d.fact_labels[k])}</span>`).join('')}${['altitude', 'load', 'peak', 'voltage'].filter(k => d.agent?.memory[k]).map(k => `<span>${FACT[k]} ${esc(d.agent.memory[k])}</span>`).join('')}</div>${d.agent && Object.keys(d.agent.memory).length ? `<button class="link small" style="margin-top:12px" data-act="evidence">${d.agent.project && d.agent.project !== '默认项目' ? `项目：${esc(d.agent.project)}` : '项目资料'}</button>` : ''}</section>
  <section><div class="score"><span class="dial" style="--p:${d.score}" role="img" aria-label="${d.score} 分">${d.messages.length || d.grade_manual ? d.grade : '–'}</span><div class="grow"><strong style="font-size:17px">${d.messages.length || d.grade_manual ? esc(d.grade_label) : '还没有对话'}</strong><p class="small muted">${!d.messages.length && !d.grade_manual ? '客户来消息后自动判断' : d.grade_manual ? `你改过，系统判断是${esc(SHORT[d.auto_grade])}` : `系统判断，${d.score} 分`}</p>
      ${edit ? `<select class="in s" data-change="grade" aria-label="修改级别"><option value="">${d.grade_manual ? '改回系统判断' : '改级别'}</option>${Object.entries(S.me.grades).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>` : ''}</div></div>
    ${d.veto ? `<p class="tag warn" style="white-space:normal;margin-bottom:14px">${esc(d.veto)}</p>` : ''}
    <dl class="judge">${d.parts.map(p => { const lit = p.max ? (p.points ? Math.max(1, Math.round(p.points / p.max * 5)) : 0) : 0; return `<div><dt>${esc(p.label)}${p.max ? `<span class="dots" role="img" aria-label="${p.points} 分，满分 ${p.max}">${[1, 2, 3, 4, 5].map(n => `<i class="${n <= lit ? 'on' : ''}"></i>`).join('')}</span>` : ''}</dt><dd>${esc(p.key === 'need' && p.points ? `说清了 ${Object.keys(f).length} 项` : p.why)}</dd></div>`; }).join('')}</dl></section>
  <section><h3>进展${edit && d.stage !== 'lost' ? '<button class="btn s plain" data-act="stage" data-k="lost">记为丢单</button>' : ''}</h3>${d.stage === 'lost' ? '<p style="margin-bottom:10px"><span class="tag bad">丢单</span> 点下面的步骤可以重新打开</p>' : ''}
    <div class="steps">${STEPS.map(([k, l], n) => `<button data-act="stage" data-k="${k}" class="${n < at ? 'done' : ''}" ${n === at ? 'aria-current="step"' : ''} ${dis}>${l}</button>`).join('')}</div>
    ${d.log.length ? `<details class="small" style="margin-top:10px"><summary class="muted">进展记录</summary>${d.log.map(l => `<p>${esc(dayName(l.at))} ${esc(d.stages[l.to_stage])}，${esc(l.actor)}${l.reason ? '：' + esc(l.reason) : ''}</p>`).join('')}</details>` : ''}</section>
  <section><h3>下次跟进</h3><p>${esc(planText)}</p>${edit && (plan.state === 'scheduled' || plan.can_resume) ? `<div class="row wrap" style="margin-top:10px">${plan.can_resume ? '<button class="btn s" data-act="resume">恢复跟进</button>' : '<button class="btn s" data-act="snooze" data-days="7">推迟 7 天</button><button class="btn s" data-act="stopfollow">不再跟进</button>'}</div>` : ''}</section>
  <section><h3>负责人</h3><select class="in" id="owner" data-change="owner" ${dis} aria-label="负责人"><option value="">${esc(d.owner || '还没分配')}</option></select></section>
  <section><h3>备注${edit ? '<button class="btn s plain" data-act="edit">编辑资料</button>' : ''}</h3><p style="white-space:pre-wrap">${d.notes ? esc(d.notes) : '<span class="muted">没有备注</span>'}</p><p class="small muted num" style="margin-top:8px">${esc(tel(d.phone))}</p></section>
  <section><h3>订单${edit ? '<button class="btn s plain" data-act="neworder">新建</button>' : ''}</h3>${d.order_list.map(o => `<p class="row"><span class="grow cut">${esc(o.product || o.order_no)}</span><span class="tag">${esc(ORDER[o.status])}</span></p>`).join('') || '<p class="muted">还没有订单</p>'}</section>`;
  if (edit) people().then(list => { const o = $('#owner'); if (o && S.detail.id === d.id) o.innerHTML = `<option value="">还没分配</option>` + list.map(e => `<option ${e === d.owner ? 'selected' : ''}>${esc(e)}</option>`).join(''); });
}
const people = async () => S.people || (S.people = (await api('/crm/people')).items);

/* 重新读取当前客户，输入框里的内容不受影响 */
async function reloadChat(card = true) {
  const id = S.cid; if (!id) return;
  const [, d] = await Promise.all([loadDesk(), api(chatUrl(id))]);
  if (S.page !== 'desk' || S.cid !== id || !$('.msgs')) return;
  const changed = sig(d) !== sig(S.detail);
  S.detail = d; drawQueue(); drawTop();
  if (changed) { drawChat(); if (!D.tried[d.agent?.trace || 'q' + d.agent?.mid]) freshen(d); if (card || !$('.card').contains(document.activeElement)) drawCard(); }
}
S.refresh = async () => {
  if (S.page === 'home') { const box = $('.home'); if (!$('dialog[open]') && !(box && box.contains(document.activeElement)) && !box?.matches(':hover')) await S.pages.home(); else await loadDesk(); return; }
  if (S.page !== 'desk') { await loadDesk(); return; }
  if ($('dialog[open]')) return;
  if (!$('.desk')) { await S.pages.desk(null, true); return; }
  if (S.shown && S.cid) await reloadChat(false); else { await loadDesk(); drawQueue(); }
};

/* 下一位：顺着当前列表往下走，走完再从头开始。处理完的人会从列表消失，这时接着他原来的位置往下 */
function nextAfter(ids, cid, pos) {
  const i = ids.indexOf(cid);
  if (i < 0) return ids[pos < ids.length ? pos : 0];
  return ids.length > 1 ? ids[(i + 1) % ids.length] : undefined;
}
function lineup() {
  const shown = D.q || D.filter === 'all' ? [] : visible().map(r => r.id);
  return shown.some(id => id !== S.cid) ? shown : S.desk.todo;
}
const nextId = () => nextAfter(lineup(), S.cid, D.pos);
const go = id => { D.sent = D.marked = null; if (location.hash === '#desk/' + id) route(); else location.hash = 'desk/' + id; };
Object.assign(S.act, {
  pick: b => go(b.dataset.id),
  back: () => { location.hash = 'desk'; },
  filter: b => { D.filter = b.dataset.k; D.q = ''; D.show = 80; $('#q').value = ''; drawQueue(); $('.q-list').scrollTop = 0; },
  shelf: () => { D.filter = 'old'; D.q = ''; D.show = 80; if (S.page === 'desk') { $('#q').value = ''; drawQueue(); $('.q-list').scrollTop = 0; } else location.hash = 'desk' + (innerWidth > 760 && S.desk.shelved[0] ? '/' + S.desk.shelved[0] : ''); },
  showmore: () => { D.show += 200; drawQueue(); },
  older: async () => {
    const id = S.cid, box = $('.msgs'), from = box.scrollHeight - box.scrollTop;
    D.older[id] = Math.min(5000, (D.older[id] || 200) + 400);
    await reloadChat(false);
    if (S.cid === id) box.scrollTop = box.scrollHeight - from;
  },
  noreply: async () => { const id = S.cid; await api(`/crm/customers/${id}/follow`, 'POST', { action: 'stop' }); D.marked = id; D.sent = null; await reloadChat(); if (S.cid === id) drawTip(); },
  unmark: async () => { D.marked = null; await follow('resume'); },
  card: () => $('.card').classList.toggle('open'),
  next: () => { const ids = lineup(), id = nextId(); if (!id) return toast('没有别的待办了'); if (ids.length > 2 && ids.at(-1) === S.cid) toast('已经看完一遍，从头开始'); go(id); },
  quote: b => { const m = $('#m' + b.dataset.mid); if (!m) return toast('原话在更早的记录里，点对话顶部的“看更早的消息”'); $('.card').classList.remove('open'); m.scrollIntoView({ block: 'center' }); m.animate([{ outline: '3px solid var(--c-blue)' }, { outline: '3px solid transparent' }], 1600); },
  takeover: async () => { const on = date(S.detail.ai_paused_until) > new Date(); await api(`/customers/${S.cid}/ai-pause`, 'POST', { minutes: on ? 0 : 120 }); toast(on ? 'AI 恢复回复这位客户' : 'AI 暂停回复这位客户 2 小时'); await reloadChat(); },
  send: async b => {
    const box = $('#box'), text = box.value.trim(), id = S.cid, d = S.detail;
    if (!text) { box.focus(); return toast('先写点内容再发送'); }
    b.lastChild.textContent = '发送中';
    let r;
    try { r = await fetchSend(d, text); } finally { b.lastChild.textContent = '发送'; }
    if (r.status === 'sent' || r.status === 'unknown') {
      keepDraft(id, ''); delete D.ai[id];
      if (S.cid === id && $('#box')) { $('#box').value = ''; fit($('#box')); }
    }
    if (r.status === 'sent') D.sent = id;
    await reloadChat(); if (S.cid === id) drawTip();
    if (r.status === 'unknown') notice('不确定有没有发出去', '<p class="muted">WhatsApp 没有返回结果。请先在手机上看一眼，确认没有发出再重发，免得客户收到两遍。</p>');
    else if (r.status !== 'sent') {
      const why = `<p class="muted">${esc(/unreachable|auth|connect/i.test(r.error || '') ? 'WhatsApp 没有连上。连接好以后再点发送，内容已经替你留在输入框里。' : r.error || '原因不明，内容已经留在输入框里。')}</p>`;
      if (isAdmin()) form('消息没有发出去', why, '去连接 WhatsApp', () => { location.hash = 'settings'; }); else notice('消息没有发出去', why);
    }
  },
  attach: () => {
    const input = $('#pickfile'), d = S.detail; input.value = '';
    input.onchange = () => {
      const f = input.files[0]; if (!f) return;
      if (f.size > 20 * 1048576) return notice('文件太大', '<p class="muted">最大 20 MB。请压缩后再发，或者发网盘链接。</p>');
      const pic = f.type.startsWith('image/') && /\.(jpe?g|png|webp)$/i.test(f.name), url = pic ? URL.createObjectURL(f) : '';
      form(`发给 ${d.name}`, `${pic ? `<img class="preview" src="${url}" alt="要发送的图片">` : ''}<p class="row">${pic ? '' : icon('doc')}<strong class="cut">${esc(f.name)}</strong><span class="muted small">${bytes(f.size)}</span></p>
        <label class="f" style="margin-top:14px"><span>附一句话（可不填）</span><textarea class="in" name="caption" rows="2" maxlength="900"></textarea></label>`, '发送', async v => {
        const body = new FormData(); body.append('file', f); body.append('caption', v.caption || '');
        let r;
        try { r = await api(`/crm/customers/${d.id}/file`, 'POST', body, 130000); }
        catch (e) { if (S.cid === d.id) reloadChat(); throw e; }
        if (S.cid === d.id) await reloadChat();
        toast('已发送');
      });
      if (url) $('#dialog').addEventListener('close', () => URL.revokeObjectURL(url), { once: true });
    };
    input.click();
  },
  draft: async b => {
    const d = S.detail, last = d.messages.at(-1);
    if (d.plan.state !== 'reply') return toast('客户最后一条已经回过了，等客户来消息再起草');
    b.textContent = '起草中…';
    try {
      // 起草期间暂停自动回复，避免 AI 和人同时回
      if (!(date(d.ai_paused_until) > new Date())) await api(`/customers/${d.id}/ai-pause`, 'POST', { minutes: 120 });
      D.ai[d.id] = { ...(await api(`/agent/draft/${d.id}/${last.id}`, 'POST', {})), mid: last.id };
      if (S.cid === d.id) await reloadChat();
      if (S.cid === d.id) drawTip();
    } finally { b.textContent = '让 AI 起草'; }
  },
  useai: async () => {
    const id = S.cid, a = D.ai[id]; let text = a.draft;
    if (a.review_token) text = (await api(`/agent/review/${id}/${a.mid}`, 'POST', { token: a.review_token, decision: 'approve' })).draft;
    delete D.ai[id]; fill(text);
  },
  dropai: () => { delete D.ai[S.cid]; drawTip(); },
  usefollow: () => fill(S.detail.plan.draft),
  snooze: async b => { await follow('snooze', +b.dataset.days); toast(`${b.dataset.days} 天后再提醒你`); },
  stopfollow: async () => { await follow('stop'); toast('这一轮不再提醒，客户来消息后会重新开始'); },
  resume: async () => { await follow('resume'); toast('已恢复跟进提醒'); },
  stage: b => { if (b.getAttribute('aria-current')) return; return moveStage(S.cid, b.dataset.k, async () => { await reloadChat(); drawCard(); }); },
  edit: () => {
    const d = S.detail;
    form('编辑客户资料', `<label class="f"><span>姓名</span><input class="in" name="name" required value="${esc(d.name)}"></label><label class="f"><span>公司</span><input class="in" name="company" value="${esc(d.company)}"></label>
      <label class="f"><span>备注</span><textarea class="in" name="notes" rows="5">${esc(d.notes)}</textarea></label>
      <label class="f"><span>联系状态</span><select class="in" name="status">${[['active', '正常联系'], ['inactive', '不活跃'], ['opted_out', '客户要求停止联系'], ['blocked', '拉黑']].map(([k, v]) => `<option value="${k}" ${k === d.status ? 'selected' : ''}>${v}</option>`).join('')}</select></label>`,
      '保存', async v => { await api(`/customers/${d.id}/status`, 'POST', v); toast('已保存'); await reloadChat(); });
  },
  neworder: () => orderForm(S.detail, reloadChat),
});
const fetchSend = (d, message) => fetch('/admin/api/send-manual', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ customer_id: d.id, phone: d.phone, message }) })
  .then(async r => { const data = await r.json().catch(() => ({})); if (r.status === 403) throw new Error(data.error); return r.ok ? data : { status: 'unknown' }; })
  .catch(e => { if (e.message.includes('角色')) throw e; return { status: 'unknown' }; });
const fill = text => { const b = $('#box'); b.value = text; keepDraft(S.cid, text); fit(b); b.focus(); drawTip(); };
const follow = async (action, days) => { await api(`/crm/customers/${S.cid}/follow`, 'POST', { action, days }); await reloadChat(); };
Object.assign(S.change, {
  grade: async b => { await api(`/crm/customers/${S.cid}/grade`, 'POST', { grade: b.value || null }); toast(b.value ? `已改为 ${b.value} 级` : '已改回系统判断'); await reloadChat(); drawCard(); },
  owner: async b => { await api(`/crm/customers/${S.cid}/owner`, 'POST', { email: b.value || null }); toast(b.value ? '已分配给 ' + b.value : '已取消分配'); await reloadChat(); },
});
async function moveStage(id, stage, done) {
  const save = async reason => { await api(`/crm/customers/${id}/stage`, 'POST', { stage, reason: reason || '' }); toast('阶段已改为' + S.me.stages[stage]); };
  if (stage !== 'lost') { await save(); return done(); }
  form('为什么丢单？', '<label class="f"><span>写一句原因，以后复盘用得上</span><input class="in" name="reason" required maxlength="200" placeholder="例如：价格比同行高 15%"></label>', '记为丢单', async v => { await save(v.reason); await done(); });
  $('#dialog').addEventListener('close', done, { once: true });
}
