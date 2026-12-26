/* 公共部分：请求、弹窗、导航、搜索。页面用 data-act 绑定操作，不写内联脚本。 */
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const icon = n => `<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const S = { me: null, desk: null, cid: null, page: '', act: {}, pages: {}, change: {} };
const isMac = /Mac|iPhone|iPad/.test(navigator.platform);

async function api(path, method = 'GET', body, timeout = 60000) {
  const options = { method, headers: {}, signal: AbortSignal.timeout(timeout) };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) { options.headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(body); }
  let r;
  try { r = await fetch('/admin/api' + path, options); }
  catch (e) { throw new Error(e.name === 'TimeoutError' ? '等待超时，请稍后重试' : '连不上服务，请确认程序还在运行'); }
  if (r.status === 401) { location.href = '/login'; throw new Error('登录已过期'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.error) throw new Error(typeof data.error === 'string' ? data.error : r.status === 422 ? '填写的内容不符合要求' : `操作没有成功（${r.status}）`);
  return data;
}

let toastTimer;
function toast(text) {
  const t = $('#toast'); t.textContent = text; t.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), Math.max(2600, text.length * 130));  // 字多就多停一会
}

/* 待办数据。带上手里那份的指纹，没有变化时服务器只回一个标记。 */
async function loadDesk() {
  const d = await api('/crm/desk?v=' + (S.desk?.v || ''));
  if (!d.same) S.desk = d;
  return !d.same;
}
/* 新消息提醒：每台设备自己开关。响一声；浏览器允许时再弹系统通知，只写名字，不写内容。 */
const Bell = {
  seen: null, sound: null,
  on() { try { return localStorage.getItem('bell') === '1'; } catch (e) { return false; } },
  set(on) {
    try { on ? localStorage.setItem('bell', '1') : localStorage.removeItem('bell'); } catch (e) { /* 无痕模式记不住 */ }
    this.seen = null;
    if (!on) return;
    this.ring();
    if ('Notification' in window && window.isSecureContext && Notification.permission === 'default') Notification.requestPermission().catch(() => {});
  },
  ring() {
    try {
      this.sound ||= new (window.AudioContext || window.webkitAudioContext)(); this.sound.resume();
      [[660, 0], [880, .14]].forEach(([hz, at]) => { const o = this.sound.createOscillator(), g = this.sound.createGain(), t = this.sound.currentTime + at; o.frequency.value = hz; g.gain.setValueAtTime(.0001, t); g.gain.exponentialRampToValueAtTime(.16, t + .02); g.gain.exponentialRampToValueAtTime(.0001, t + .3); o.connect(g).connect(this.sound.destination); o.start(t); o.stop(t + .32); });
    } catch (e) { /* 没有声音设备 */ }
  },
  check() {
    if (!S.desk || !this.on()) return;
    const now = new Map(S.desk.rows.filter(r => r.last?.dir === 'inbound').map(r => [r.id, r.last.at])), old = this.seen; this.seen = now;
    if (!old) return;
    const fresh = S.desk.rows.filter(r => now.has(r.id) && now.get(r.id) !== old.get(r.id) && !(r.id === S.cid && S.page === 'desk' && !document.hidden));
    if (!fresh.length) return;
    this.ring();
    if (document.hidden && 'Notification' in window && Notification.permission === 'granted') {
      const n = new Notification(fresh.length > 1 ? `${fresh.length} 位客户发来新消息` : `${fresh[0].name} 发来新消息`, { tag: 'inbox' });
      n.onclick = () => { window.focus(); location.hash = 'desk/' + fresh[0].id; n.close(); };
    }
  },
};
window.addEventListener('pointerdown', () => { if (Bell.on()) { Bell.sound ||= new (window.AudioContext || window.webkitAudioContext)(); Bell.sound.resume(); } }, { once: true });
const few = n => n > 999 ? '999+' : String(n);

/* 只是告诉你一件事，不需要取消按钮 */
function notice(title, body, ok = '知道了', after = () => {}) {
  form(title, body, ok, async () => { await after(); });
  $('#dialog [data-close]').remove(); $('#dialog .foot .btn').focus({ preventScroll: true }); $('#dialog').scrollTop = 0;
}

/* 表单弹窗。submit 抛错时留在原地并显示原因。 */
function form(title, body, ok, submit, danger) {
  const d = $('#dialog'); d.className = '';
  d.innerHTML = `<form><h2>${esc(title)}</h2>${body}<p class="err" role="alert"></p><div class="foot">
    <button type="button" class="btn" data-close>取消</button><button class="btn ${danger ? 'bad' : 'go'}">${esc(ok)}</button></div></form>`;
  $('[data-close]', d).onclick = () => d.close();
  $('form', d).onsubmit = async e => {
    e.preventDefault();
    const b = $('.foot .btn:last-child', d); b.disabled = true;
    try { await submit(Object.fromEntries(new FormData(e.target)), e.target); d.close(); }
    catch (x) { $('.err', d).textContent = x.message; b.disabled = false; }
  };
  d.showModal();
  ($('[autofocus]', d) || $('input,select,textarea', d) || $('.btn:last-child', d)).focus();
}
const confirmBox = (title, text, ok, fn) => form(title, `<p class="muted">${esc(text)}</p>`, ok, fn, true);

const date = v => { const d = new Date(String(v ?? '').replace(' ', 'T')); return isNaN(d) ? null : d; };
const hm = v => { const d = date(v); return d ? d.toTimeString().slice(0, 5) : ''; };
const sameDay = (a, b) => a.toDateString() === b.toDateString();
function dayName(v) {
  const d = date(v), now = new Date(); if (!d) return '';
  if (sameDay(d, now)) return '今天';
  if (sameDay(d, new Date(now - 864e5))) return '昨天';
  if (sameDay(d, new Date(+now + 864e5))) return '明天';
  return `${d.getFullYear() !== now.getFullYear() ? d.getFullYear() + '年' : ''}${d.getMonth() + 1}月${d.getDate()}日`;
}
const when = v => { const n = dayName(v); return n === '今天' ? hm(v) : n; };
function waited(v) {
  const m = Math.max(0, Math.floor((Date.now() - date(v)) / 6e4));
  return m < 1 ? '刚刚' : m < 60 ? `${m} 分钟` : m < 1440 ? `${Math.floor(m / 60)} 小时` : `${Math.floor(m / 1440)} 天`;
}
const initials = n => { // 中文取姓，外文取首字母
  const s = String(n || '?').trim(); return /[一-龥]/.test(s) ? s.slice(0, 1) : s.split(/\s+/).map(x => x[0]).slice(0, 2).join('').toUpperCase(); };
/* WhatsApp 有时只给匿名编号，不能当成电话显示 */
const tel = p => /@lid$/.test(p || '') ? '号码未公开' : p || '';
const money = (v, c = 'USD') => v == null || v === '' ? '未填' : `${c} ${Number(v).toLocaleString('en-US')}`;
const SHORT = { A: '重点', B: '有潜力', C: '先培养', D: '暂不跟进' };
const gradeTag = g => `<span class="g ${esc(g)}">${esc(SHORT[g])}</span>`;
/* 同一位客户在每个页面都是同一种颜色 */
const TINTS = [['#DCE8FC', '#27508F'], ['#E3EBF4', '#3D566F'], ['#DBEEF0', '#225C66'], ['#D3E2F9', '#22488A'], ['#E6EAF6', '#465584']];
const avStyle = n => { let h = 7; for (const ch of String(n)) h = (h * 31 + ch.codePointAt(0)) >>> 0; const t = TINTS[h % TINTS.length]; return `background:${t[0]};color:${t[1]}`; };
const avatar = (n, g, cls = '') => `<span class="av ${cls}" style="${avStyle(n)}">${esc(initials(n))}${g ? `<b class="${esc(g)}" title="${esc(S.me.grades[g])}">${esc(g)}</b>` : ''}</span>`;
const can = (...roles) => roles.includes(S.me.role);
const canEdit = () => can('owner', 'admin', 'sales');
const isAdmin = () => can('owner', 'admin');

const TABS = [['home', '总览', 'home'], ['desk', '处理台', 'desk'], ['customers', '客户', 'people'], ['orders', '订单', 'box'], ['docs', '资料', 'doc'], ['ops', '运营', 'gauge', true], ['settings', '设置', 'gear']];
const tabs = () => TABS.filter(t => !t[3] || isAdmin());
const setTitle = (title, tip) => { $('#title').innerHTML = `<h1 class="cut">${esc(title)}</h1>${tip ? `<p class="cut">${esc(tip)}</p>` : ''}`; };

function drawTop() {
  const n = S.desk ? S.desk.todo.length : 0;
  $('#tabs').innerHTML = tabs().map(([k, label, i]) => `<a href="#${k}" class="t-${k}" ${S.page === k ? 'aria-current="page"' : ''}>${icon(i)}${label}${k === 'desk' && n ? `<span class="count">${n > 99 ? '99+' : n}</span>` : ''}</a>`).join('');
  const on = S.me.bridge.connected, lamp = $('#lamp');
  lamp.className = 'chip' + (on ? ' on' : ' trouble');
  lamp.title = on ? 'WhatsApp 已连接' : 'WhatsApp 未连接，点击处理';
  lamp.setAttribute('aria-label', lamp.title);
  lamp.innerHTML = `<i></i><span class="t">${on ? 'WhatsApp 已连接' : 'WhatsApp 未连接'}</span>`;
  const local = S.me.agent.on, set = S.me.has_key || local, ready = set && !S.me.paused, bot = $('#bot');
  bot.hidden = !isAdmin();
  bot.className = 'chip ' + (ready ? 'on' : 'off trouble');
  bot.setAttribute('aria-pressed', String(ready));
  bot.title = !set ? 'AI 还没有填写 API Key，点击去设置' : S.me.paused ? 'AI 已暂停，点击恢复' : local ? '售前助手会先写好草稿，由你核对后发送。点击暂停' : 'AI 自动回复运行中，点击暂停';
  bot.setAttribute('aria-label', bot.title);
  bot.innerHTML = `<i></i><span class="t">${!set ? 'AI 未配置' : S.me.paused ? 'AI 已暂停' : local ? '售前助手已开' : 'AI 自动回复中'}</span>`;
  $('#me').textContent = initials(S.me.email).slice(0, 1);
  $('#me').title = `设置，${S.me.email}（${S.me.role_label}）`;
  $('#me').setAttribute('aria-label', '设置');
  $('#demo').hidden = !S.me.demo;
  document.title = (n ? `(${n}) ` : '') + '客户处理台';
}

async function drawAlerts() {
  try {
    const { items } = await api('/crm/alerts');
    S.alerts = items;
    // 新用户还没有连接时，处理台会给出引导，不重复报警
    const a = items.filter(x => !(x.key === 'bridge' && S.desk && !S.desk.counts.customers)).find(x => x.level === 'high');
    $('#alerts').innerHTML = a && S.page !== 'desk' && !(S.page === 'home' && a.key === 'late') && !(S.page === 'ops') ? `<div class="alert"><b>${esc(a.title)}</b><span class="muted cut">${esc(a.tip)}</span>${a.go !== S.page && (a.go === 'desk' || isAdmin()) ? `<a class="btn s" href="#${esc(a.go)}">去处理</a>` : ''}</div>` : '';
  } catch (e) { /* 告警拉取失败时，页面本身会提示连接问题 */ }
}

async function route() {
  const [page, arg] = (location.hash.slice(1) || 'home').split('/');
  const known = S.pages[page] && (page !== 'ops' || isAdmin()) ? page : 'home';
  const changed = known !== S.page;
  S.page = known;
  if (known !== 'desk') document.body.classList.remove('in-chat');
  drawTop();
  if (changed) { $('#view').innerHTML = '<div class="loading">正在打开…</div>'; $('#view').scrollTop = 0; }
  try { await S.pages[known](arg, changed); }
  catch (e) {
    if (S.page === known) { setTitle('这一页没有打开'); $('#view').innerHTML = `<div class="block"><p>${esc(e.message)}</p><br><button class="btn go" data-act="reload">重试</button></div>`; }
  }
  drawAlerts();
}
S.act.reload = () => route();

S.act.bot = async () => {
  if (!S.me.has_key && !S.me.agent.on) { location.hash = 'settings'; return; }
  const go = async () => { const r = await api('/bot-state/toggle', 'POST', {}); S.me.paused = r.paused; drawTop(); toast(r.paused ? 'AI 已暂停，消息仍会保存' : 'AI 已恢复'); };
  if (S.me.paused) return go();
  if (S.me.agent.on) confirmBox('暂停售前助手？', '客户消息仍会收进来，但不再提前写好草稿，直到你重新打开。', '暂停', go);
  else confirmBox('暂停 AI 自动回复？', '客户消息仍会收进来，但 AI 不再自动回复，直到你重新打开。', '暂停', go);
};

/* 找客户或功能 */
S.act.palette = () => {
  const d = $('#palette'); let sel = 0, items = [];
  d.innerHTML = '<input placeholder="输入客户、公司、电话或功能" aria-label="搜索"><ul></ul>';
  const input = $('input', d), list = $('ul', d);
  const base = [...tabs().filter(([k]) => k !== 'settings').map(([k, l]) => ({ label: l, tip: '打开页面', go: '#' + k })), { label: '设置', tip: '连接 WhatsApp、模型、团队', go: '#settings' }];
  const draw = () => {
    const q = input.value.trim().toLowerCase();
    const people = (S.all || []).filter(r => q && `${r.name} ${r.company} ${r.phone}`.toLowerCase().includes(q))
      .slice(0, 8).map(r => ({ grade: r.grade, label: r.name, tip: r.company || tel(r.phone), go: '#desk/' + r.id }));
    items = [...people, ...base.filter(b => !q || b.label.includes(q))];
    sel = Math.min(sel, Math.max(items.length - 1, 0));
    list.innerHTML = items.map((x, n) => `<li><button data-n="${n}" class="${n === sel ? 'sel' : ''}">${x.grade ? avatar(x.label, x.grade) : ''}<span>${esc(x.label)}</span><span class="muted small cut">${esc(x.tip)}</span></button></li>`).join('') || '<li class="q-empty">没有找到</li>';
  };
  const open = n => { if (items[n]) { d.close(); location.hash = items[n].go; } };
  input.oninput = () => { sel = 0; draw(); };
  input.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; draw(); $('.sel', d)?.scrollIntoView({ block: 'nearest' }); }
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); open(sel); }
  };
  list.onclick = e => { const b = e.target.closest('[data-n]'); if (b) open(+b.dataset.n); };
  api('/crm/board').then(b => { S.all = b.rows; draw(); }).catch(() => {});
  draw(); d.showModal(); input.focus();
};
$('#palette').onclick = e => { if (e.target.id === 'palette') e.target.close(); };

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-act]');
  if (!b || b.disabled) return;
  const fn = S.act[b.dataset.act]; if (!fn) return;
  const lock = b.tagName === 'BUTTON'; if (lock) b.disabled = true;
  try { await fn(b, e); } catch (x) { toast(x.message); } finally { if (lock) b.disabled = false; }
});
document.addEventListener('change', async e => {
  const b = e.target.closest('[data-change]');
  if (!b) return;
  try { await S.change[b.dataset.change](b); } catch (x) { toast(x.message); route(); }
});
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); if (!$('dialog[open]')) S.act.palette(); }
  if (e.key === 'Escape') $('.card.open')?.classList.remove('open');
});
window.addEventListener('hashchange', () => { $$('dialog[open]').forEach(d => d.close()); route(); });
window.addEventListener('DOMContentLoaded', async () => {
  $('#kbd').textContent = isMac ? '⌘ K' : 'Ctrl K';
  try { [S.me] = await Promise.all([api('/crm/me'), loadDesk()]); }
  catch (e) { setTitle('没有连上服务'); $('#view').innerHTML = `<div class="block">${esc(e.message)}</div>`; return; }
  await route();
  let round = 0;
  setInterval(async () => {
    if (document.hidden && !Bell.on()) return;
    try {
      if (Bell.on() && !['home', 'desk'].includes(S.page)) await loadDesk();
      if (++round % 3 === 0) { S.me = await api('/crm/me'); await drawAlerts(); }
      if (S.refresh) await S.refresh();
      drawTop(); Bell.check();
    } catch (e) { /* 短暂断开时保留当前画面 */ }
  }, 6000);
});
