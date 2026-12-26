/* 客户、订单、资料、运营、设置。 */
'use strict';
const ORDER = { pending: '待确认', confirmed: '已确认', processing: '生产中', shipped: '已发货', delivered: '已交付', cancelled: '已取消' };
const head = (title, tip, acts = '') => { setTitle(title, tip); return acts ? `<div class="acts">${acts}</div>` : ''; };
const empty = (cols, text) => `<tr><td colspan="${cols}" class="q-empty">${text}</td></tr>`;

/* ── 客户 ── */
const C = { view: 'board', q: '', grade: '', mine: false };
S.pages.customers = async (arg, changed) => {
  if (changed && arg && S.me.grades[arg]) C.grade = arg;
  S.board = await api('/crm/board'); S.all = S.board.rows;
  if (S.page !== 'customers') return;
  $('#view').innerHTML = `<div>${head('客户', `共 ${S.board.rows.length} 位`)}
    <div class="filters"><input class="in" id="cq" type="search" placeholder="搜索姓名、公司、电话" aria-label="搜索客户" value="${esc(C.q)}"><div class="seg" id="gseg"></div>
    <div class="seg"><button data-act="mine" aria-pressed="${C.mine}">只看分给我的</button></div><div class="seg hide-m" id="vseg"></div><div class="acts">${canEdit() ? `${isAdmin() ? '<button class="btn" data-act="import">导入表格</button>' : ''}<button class="btn go" data-act="newcustomer">添加客户</button>` : ''}</div></div><div id="cbody"></div></div>`;
  if (!S.board.rows.length) {
    $$('.filters > .in, .filters > .seg').forEach(x => x.remove());
    $('#cbody').innerHTML = `<div class="start"><div class="block" style="text-align:center;padding:44px 24px"><h2>还没有客户</h2><p class="muted" style="margin:8px 0 0">客户发来消息会自动出现在这里。${canEdit() ? '也可以用右上角的按钮导入表格，或手动添加。' : ''}</p></div></div>`;
    return;
  }
  $('#cq').oninput = e => { C.q = e.target.value; drawCustomers(); };
  drawCustomers();
};
const asBoard = () => C.view === 'board' && innerWidth > 760;  // 手机上看板放不下，用列表
function drawCustomers() {
  $('#gseg').innerHTML = [['', '全部'], ...Object.keys(S.me.grades).map(g => [g, SHORT[g]])].map(([k, l]) => `<button data-act="gfilter" data-k="${k}" aria-pressed="${C.grade === k}">${esc(l)}</button>`).join('');
  $('#vseg').innerHTML = [['board', '看板'], ['list', '列表']].map(([k, l]) => `<button data-act="cview" data-k="${k}" aria-pressed="${C.view === k}">${l}</button>`).join('');
  const q = C.q.trim().toLowerCase();
  const rows = S.board.rows.filter(r => (!C.grade || r.grade === C.grade) && (!C.mine || r.owner === S.me.email) && (!q || `${r.name} ${r.company} ${r.phone}`.toLowerCase().includes(q)));
  const need = needText;
  const next = r => r.plan.stale ? '<span class="tag">搁置较久</span>' : r.plan.state === 'reply' ? '<span class="tag bad">等你回复</span>' : r.plan.state === 'due' ? '<span class="tag warn">该跟进</span>' : r.plan.state === 'scheduled' ? `<span class="tag">${esc(dayName(r.plan.due))}跟进</span>` : '';
  $('#cbody').innerHTML = asBoard() ? `<div class="board">${S.board.stages.map(s => { const mine = rows.filter(r => r.stage === s.key); return `<div class="col" data-stage="${s.key}"><h3>${esc(s.label)}<span class="muted num">${mine.length}</span></h3>${mine.slice(0, 60).map(r => `<button class="deal" draggable="${canEdit()}" data-id="${r.id}" data-act="open"><span class="row">${avatar(r.name, r.grade)}<strong class="cut">${esc(r.name)}</strong></span><span class="need cut">${esc(need(r))}</span>${next(r)}</button>`).join('')}${mine.length > 60 ? `<p class="small muted">还有 ${mine.length - 60} 位，用搜索或列表查看</p>` : ''}</div>`; }).join('')}</div>${canEdit() ? '<p class="small muted" style="margin-top:6px">拖动卡片可以改阶段。阶段也会随聊天和订单自动往前走。</p>' : ''}`
    : `<div class="sheet"><table class="cards"><thead><tr><th>客户</th><th>级别</th><th class="hide-m">需求</th><th>阶段</th><th class="hide-m">负责人</th><th>下一步</th></tr></thead><tbody>${rows.slice(0, 300).map(r => `<tr><td><button class="link row" data-act="open" data-id="${r.id}">${avatar(r.name)}<span>${esc(r.name)}<span class="small muted" style="display:block;font-weight:400">${esc(r.company || tel(r.phone))}</span></span></button></td><td>${gradeTag(r.grade)}</td><td class="hide-m">${esc(need(r))}</td><td class="l">${esc(r.stage_label)}</td><td class="hide-m muted">${esc(r.owner || '未分配')}</td><td>${next(r)}</td></tr>`).join('') || empty(6, '没有符合条件的客户')}</tbody></table>${rows.length > 300 ? `<p class="small muted" style="padding:10px 14px">先显示前 300 位，还有 ${rows.length - 300} 位。用上面的搜索或级别筛选缩小范围。</p>` : ''}</div>`;
  if (asBoard() && canEdit()) $$('.col').forEach(col => {
    col.ondragover = e => { e.preventDefault(); col.classList.add('over'); };
    col.ondragleave = e => { if (!col.contains(e.relatedTarget)) col.classList.remove('over'); };
    col.ondrop = async e => {
      e.preventDefault(); col.classList.remove('over');
      const id = Number(e.dataTransfer.getData('text/plain')), r = S.board.rows.find(x => x.id === id);
      if (!r || r.stage === col.dataset.stage) return;
      try { await moveStage(id, col.dataset.stage, async () => { if (S.page === 'customers') { S.board = await api('/crm/board'); drawCustomers(); } }); } catch (x) { toast(x.message); }
    };
  });
  $$('.deal').forEach(d => { d.ondragstart = e => e.dataTransfer.setData('text/plain', d.dataset.id); });
}
const pickFile = (accept, multiple, fn) => { const i = document.createElement('input'); i.type = 'file'; i.accept = accept; i.multiple = multiple; i.onchange = () => Promise.resolve(fn([...i.files])).catch(e => toast(e.message)); i.click(); };
Object.assign(S.act, {
  open: b => { location.hash = 'desk/' + b.dataset.id; },
  gfilter: b => { C.grade = b.dataset.k; drawCustomers(); }, cview: b => { C.view = b.dataset.k; drawCustomers(); },
  mine: b => { C.mine = !C.mine; b.setAttribute('aria-pressed', C.mine); drawCustomers(); },
  newcustomer: () => form('添加客户', `<label class="f"><span>姓名</span><input class="in" name="name" required maxlength="80"></label><label class="f"><span>WhatsApp 电话，要带国家区号</span><input class="in" name="phone" type="tel" required placeholder="例如 971501234567"></label>
    <label class="f"><span>公司（选填）</span><input class="in" name="company"></label><label class="f"><span>备注（选填）</span><textarea class="in" name="notes" rows="3"></textarea></label>`, '添加', async v => { await api('/crm/customers', 'POST', v); toast('已添加'); await S.pages.customers(); }),
  import: () => pickFile('.xlsx,.csv', false, async ([f]) => {
    const fd = new FormData(); fd.append('file', f); toast('正在导入…');
    const r = await api('/customers/import', 'POST', fd, 180000), bad = r.skipped || [];
    await S.pages.customers();
    notice('导入完成', `<p>导入 ${Number(r.imported)} 位客户${bad.length ? `，跳过 ${bad.length} 行：` : '。'}</p>${bad.slice(0, 10).map(s => `<p class="small muted">第 ${esc(s.row)} 行：${esc(s.reason)}</p>`).join('')}`);
  }),
});

/* ── 订单 ── */
const O = { q: '', status: '' };
S.pages.orders = async () => {
  const d = await api(`/orders?per_page=100&search=${encodeURIComponent(O.q)}&status=${O.status}`);
  if (S.page !== 'orders') return;
  S.orders = d.items;
  $('#view').innerHTML = `<div>${head('订单', d.total > 100 ? `共 ${d.total} 个，显示最近 100 个` : `共 ${d.total} 个`, '')}
    <div class="filters"><input class="in" id="oq" type="search" placeholder="订单号、产品或客户" aria-label="搜索订单" value="${esc(O.q)}"><select class="in s" data-change="ofilter" aria-label="按状态筛选"><option value="">全部状态</option>${Object.entries(ORDER).map(([k, v]) => `<option value="${k}" ${k === O.status ? 'selected' : ''}>${v}</option>`).join('')}</select><div class="acts">${canEdit() ? '<button class="btn go" data-act="addorder">新建订单</button>' : ''}</div></div>
    <div class="sheet"><table class="cards"><thead><tr><th>产品</th><th>客户</th><th class="r hide-m">金额</th><th class="hide-m">交付日期</th><th>状态</th>${isAdmin() ? '<th></th>' : ''}</tr></thead><tbody>${d.items.map(o => `<tr><td><strong>${esc(o.product || '未填产品')}</strong> <span class="muted">${o.quantity} 台</span><div class="small muted">${esc(o.order_no)}</div></td><td><button class="link row" data-act="open" data-id="${o.customer_id}"><span class="hide-m">${avatar(o.customer_name)}</span>${esc(o.customer_name)}</button></td><td class="r num hide-m">${esc(money(o.total_amount, o.currency))}</td><td class="hide-m num">${esc(o.delivery_date || '未定')}</td>
      <td>${canEdit() ? `<select class="in s" data-change="ostatus" data-id="${o.id}" aria-label="订单状态">${Object.entries(ORDER).map(([k, v]) => `<option value="${k}" ${k === o.status ? 'selected' : ''}>${v}</option>`).join('')}</select>` : esc(ORDER[o.status])}</td>${isAdmin() ? `<td class="r"><button class="btn s plain bad" data-act="delorder" data-id="${o.id}">删除</button></td>` : ''}</tr>`).join('') || empty(6, O.q || O.status ? '没有符合条件的订单' : '还没有订单。客户确认后，点右上角“新建订单”。')}</tbody></table></div></div>`;
  $('#oq').onchange = e => { O.q = e.target.value.trim(); route(); };
};
const pick = r => [r.name, r.company, tel(r.phone)].filter(Boolean).join('，');
function orderForm(customer, done) {
  const who = customer ? `<p class="muted" style="margin-bottom:14px">客户：${esc(customer.name)}</p>` : `<label class="f"><span>客户，输入姓名、公司或电话来找</span><input class="in" name="who" list="wholist" required autocomplete="off"><datalist id="wholist">${(S.all || []).map(r => `<option value="${esc(pick(r))}"></option>`).join('')}</datalist></label>`;
  form('新建订单', `${who}<label class="f"><span>产品</span><input class="in" name="product" required placeholder="例如 500 kW 天然气机组"></label><div class="row"><label class="f grow"><span>数量</span><input class="in" name="quantity" type="number" min="1" value="1" required></label><label class="f grow"><span>单价（USD）</span><input class="in" name="unit_price" type="number" min="0" step="0.01"></label></div>
    <label class="f"><span>交付日期</span><input class="in" name="delivery_date" type="date"></label>`, '创建订单', async v => {
    const buyer = customer || S.all.find(r => pick(r) === v.who.trim());
    if (!buyer) throw new Error('请从弹出的名单里选一位客户');
    const qty = Number(v.quantity), price = v.unit_price === '' ? null : Number(v.unit_price), now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
    await api('/orders', 'POST', { customer_id: buyer.id, product: v.product, quantity: qty, unit_price: price, total_amount: price === null ? null : Math.round(qty * price * 100) / 100, order_date: today, delivery_date: v.delivery_date });
    toast('订单已创建'); await done();
  });
}
S.act.addorder = async () => { S.all = (await api('/crm/board')).rows; orderForm(null, route); };
S.act.delorder = b => { const o = S.orders.find(x => x.id === +b.dataset.id); confirmBox('删除这个订单？', `${o.order_no}，${o.customer_name}。删除后不能恢复。`, '删除', async () => { await api('/orders/' + o.id, 'DELETE'); toast('已删除'); await route(); }); };
S.change.ofilter = b => { O.status = b.value; return route(); };
S.change.ostatus = async b => { await api('/orders/' + b.dataset.id, 'PUT', { status: b.value }); toast('状态已改为' + ORDER[b.value]); };

/* ── 资料 ── */
S.pages.docs = async () => {
  const [d, a] = await Promise.all([api('/product-docs'), api('/assistant')]);
  const fixes = a.v11 ? (await api('/agent/corrections')).items : [];
  if (S.page !== 'docs') return;
  S.docs = d.items; S.assistant = a;
  const acts = '<button class="btn s" data-act="writedoc">手动填写</button><button class="btn go s" data-act="upload">上传文件</button>';
  $('#view').innerHTML = `<div class="stack">${head('产品资料', a.review_only ? '售前助手选型、报参数时用到的资料' : 'AI 回答客户时只参考这里的内容', isAdmin() && !a.review_only ? acts : '')}
    ${assistantHtml(a, fixes)}<div>${a.review_only ? `<div class="b-head" style="margin:4px 10px 12px"><h2>其他资料</h2>${isAdmin() ? `<span class="acts" style="margin:0 0 0 auto">${acts}</span>` : ''}</div>` : ''}<div class="sheet"><table class="cards"><thead><tr><th>资料</th><th class="hide-m">字数</th><th class="hide-m">更新时间</th>${isAdmin() ? '<th></th>' : ''}</tr></thead><tbody>${d.items.map(x => `<tr><td><button class="link" data-act="viewdoc" data-id="${x.id}">${esc(x.title)}</button><div class="small muted cut" style="max-width:52ch">${esc((x.content || '').slice(0, 90)) || '<span class="tag warn">没有读到文字</span>'}</div></td><td class="hide-m num">${(x.content || '').length}</td><td class="hide-m">${esc(dayName(x.updated_at))}</td>${isAdmin() ? `<td class="r"><button class="btn s plain bad" data-act="deldoc" data-id="${x.id}">删除</button></td>` : ''}</tr>`).join('') || empty(4, '还没有资料。上传产品手册或参数表，AI 才能准确回答。')}</tbody></table></div><p class="small muted" style="margin-top:12px">支持 PDF、Word、Excel、CSV、TXT。${a.review_only ? '这些文件供你查阅，售前助手选型只看上面的机型目录和手册。' : '内容更新后立即生效。'}</p></div></div>`;
};
const docForm = x => form(x ? x.title : '填写资料', `<label class="f"><span>标题</span><input class="in" name="title" required value="${esc(x?.title)}" ${isAdmin() ? '' : 'readonly'}></label><label class="f"><span>内容</span><textarea class="in" name="content" rows="14" ${isAdmin() ? '' : 'readonly'}>${esc(x?.content)}</textarea></label>`, isAdmin() ? '保存' : '关闭', async v => {
  if (!isAdmin()) return; await api('/product-docs' + (x ? '/' + x.id : ''), x ? 'PUT' : 'POST', v); toast('已保存'); await route(); });
Object.assign(S.act, {
  writedoc: () => docForm(), viewdoc: b => docForm(S.docs.find(x => x.id === +b.dataset.id)),
  deldoc: b => { const x = S.docs.find(y => y.id === +b.dataset.id); confirmBox('删除这份资料？', `“${x.title}”删除后，AI 不会再参考它。`, '删除', async () => { await api('/product-docs/' + x.id, 'DELETE'); toast('已删除'); await route(); }); },
  upload: () => pickFile('.pdf,.docx,.xlsx,.xls,.csv,.txt,.md,.png,.jpg,.jpeg', true, async files => {
    const fd = new FormData(); files.forEach(f => fd.append('files', f)); toast('正在读取文件…');
    const r = await api('/product-docs/upload', 'POST', fd, 300000), bad = r.failed || [];
    await route(); toast(`已导入 ${(r.imported || []).length} 份`);
    if (bad.length) form('有文件没读出来', bad.map(f => `<p>${esc(f.filename)}：${esc(f.reason)}</p>`).join(''), '知道了', () => {});
  }),
});

/* ── 运营 ── */
const pct = v => Math.round(v * 100) + '%';
const usd = v => '$' + (v >= 1 ? v.toFixed(2) : v >= .01 ? v.toFixed(3) : v > 0 ? v.toFixed(4) : '0');
S.pages.ops = async () => {
  const [d, al] = await Promise.all([api('/ops/summary'), api('/crm/alerts')]);
  if (S.page !== 'ops') return;
  S.ops = d;
  const c = d.costs, s = c.settings, used = s.daily_budget ? c.today / s.daily_budget : 0, max = Math.max(...c.days.map(x => x.cost));
  const run = d.evals[0], old = d.baseline, h = run?.splits.holdout, ag = d.agreement;
  $('#view').innerHTML = `<div>${head('运营', '系统是否正常，AI 花了多少钱，分级准不准')}
  <div class="block" style="margin-bottom:20px"><h2>${al.items.length ? `${al.items.length} 件事需要留意` : '一切正常'}</h2>${al.items.map(a => `<div class="line"><span class="tag ${a.level === 'high' ? 'bad' : 'warn'}">${a.level === 'high' ? '尽快处理' : '留意'}</span><div class="grow"><strong>${esc(a.title)}</strong><p>${esc(a.tip)}</p></div>${a.go !== 'ops' ? `<a class="btn s" href="#${esc(a.go)}">去处理</a>` : ''}</div>`).join('') || '<p>连接、消息发送、AI 调用、评测和备份都没有发现问题。</p>'}</div>
  <div class="two"><div class="block"><h2>AI 费用</h2><p>按你填写的单价估算，以模型平台账单为准</p>
    <div class="big">${usd(c.today)}</div><p class="muted">今天，${s.daily_budget ? `预算 ${usd(s.daily_budget)}` : '没有设预算'}</p>
    ${s.daily_budget ? `<div class="meter ${used >= 1 ? 'bad' : used >= .8 ? 'warn' : ''}"><i style="width:${Math.min(100, used * 100)}%"></i></div>` : ''}
    ${max ? `<div class="bars">${c.days.map(x => `<button aria-label="${x.day}，${usd(x.cost)}，${x.calls} 次"><i style="height:${max ? Math.max(x.cost / max * 100, x.cost ? 2 : 0) : 0}%"></i><span class="tip">${x.day.slice(5)}　${usd(x.cost)}　${x.calls} 次${x.failed ? `　失败 ${x.failed}` : ''}</span></button>`).join('')}</div>
    <div class="axis"><span>${c.days[0].day.slice(5)}</span><span>14 天共 ${usd(c.total)}</span><span>今天</span></div>` : '<br>'}
    ${c.features.length ? `<table style="margin-top:16px"><thead><tr><th style="">用在哪</th><th class="r">次数</th><th class="r">平均耗时</th><th class="r">费用</th></tr></thead><tbody>${c.features.map(f => `<tr><td style="">${esc(f.feature)}${f.failed ? ` <span class="tag bad">失败 ${f.failed}</span>` : ''}</td><td class="r num">${f.calls}</td><td class="r num">${f.ms ? (f.ms / 1000).toFixed(1) + ' 秒' : '无'}</td><td class="r num">${usd(f.cost)}</td></tr>`).join('')}</tbody></table>` : '<p class="muted" style="margin-top:14px">还没有 AI 调用记录。</p>'}
    <br><button class="btn" data-act="budget">设置预算和单价</button></div>
  <div class="stack"><div class="block"><h2>客户分级准确率</h2><p>用 ${run ? run.splits.dev.total + h.total : 48} 段模拟询盘自动测，改规则后先看这里</p>
    ${run ? `<div class="big">${h.right} / ${h.total}</div><p class="muted">没参与调规则的题。上次运行：${esc(dayName(run.at))} ${hm(run.at)} <span class="tag ${run.passed ? 'ok' : 'bad'}">${run.passed ? '通过' : '没通过'}</span></p>
      ${old ? `<div class="compare" style="margin-top:16px"><span>新规则</span><div class="meter"><i style="width:${h.accuracy * 100}%"></i></div><span class="num">${pct(h.accuracy)}</span><span>旧打分</span><div class="meter old"><i style="width:${old.holdout.accuracy * 100}%"></i></div><span class="num">${pct(old.holdout.accuracy)}</span></div>` : ''}
      ${run.misses.length ? `<details style="margin-top:14px"><summary>答错的 ${run.misses.length} 题</summary>${run.misses.map(m => `<div class="line"><div class="grow"><p>${esc(m.text)}</p></div><span class="small">应为 ${gradeTag(m.want)}，判为 ${gradeTag(m.got)}</span></div>`).join('')}</details>` : ''}` : '<p class="muted">还没有运行过。</p>'}
    <br><button class="btn" data-act="eval">运行评测</button>
    <div class="line" style="margin-top:18px"><div class="grow"><strong>真实客户：${ag.checked ? `${ag.agree} / ${ag.checked} 与你一致` : '还没有数据'}</strong><p>在客户卡里改过级别的客户会计入这里。改得越多，这个数字越可信。</p></div></div></div>
  <div class="block"><h2>备份</h2><p>每晚自动备份，保留最近 14 份。不含密钥和 WhatsApp 登录状态</p>${d.backups.map(b => `<div class="line"><span class="grow">${esc(dayName(b.at))} ${hm(b.at)}</span><span class="muted num">${(b.size / 1024).toFixed(0)} KB</span><a class="btn s" href="/admin/api/ops/backup/${encodeURIComponent(b.name)}">下载</a></div>`).join('') || '<p class="muted">还没有备份。</p>'}<br><button class="btn" data-act="backup">立即备份</button></div></div></div></div>`;
};
Object.assign(S.act, {
  eval: async () => { const r = await api('/ops/eval', 'POST', {}); toast(r.passed ? '评测通过' : '评测没有通过'); await route(); },
  backup: async () => { const r = await api('/ops/backup', 'POST', {}); toast(`备份完成并已校验，${r.customers} 位客户、${r.messages} 条消息`); await route(); },
  budget: () => { const s = S.ops.costs.settings, f = (n, l, st = '0.001') => `<label class="f"><span>${l}</span><input class="in" name="${n}" type="number" min="0" step="${st}" value="${s[n]}" required></label>`;
    form('预算和单价', `${f('daily_budget', '每天最多花多少（美元），0 表示不限')}<label class="row" style="margin-bottom:16px"><input type="checkbox" name="hard_stop" ${s.hard_stop ? 'checked' : ''}> 用完后停止调用 AI</label>${f('price_in', '输入单价，每百万 token')}${f('price_cached', '缓存命中的输入单价')}${f('price_out', '输出单价')}
      <p class="small muted">默认按 DeepSeek 官网 deepseek-flash 的高峰价填写。换了模型请按平台价格修改。</p>`, '保存', async v => { await api('/ops/budget', 'POST', { ...v, hard_stop: !!v.hard_stop }); toast('已保存'); await route(); }); },
});

/* ── 设置 ── */
let qrTimer;
S.pages.settings = async () => {
  const mine = await api('/account/sessions').catch(() => ({ items: [] })), others = mine.items.filter(x => !x.here).length;
  const [bridge, model, tm, log, helper, lan] = isAdmin() ? await Promise.all([
    api('/bridge').catch(() => ({ online: false })),  // 连接程序没启动时，设置页必须照样能打开
    api('/ops/summary'), api('/team/members'), api('/audit'), api('/assistant'), api('/ops/access')]) : [];
  if (S.page !== 'settings') return;
  clearInterval(qrTimer);
  let theme = ''; try { theme = localStorage.getItem('theme') || ''; } catch (e) {}
  const on = bridge?.online && bridge?.authenticated, owner = S.me.role === 'owner';
  $('#view').innerHTML = `<div>${head('设置', `${S.me.email}，${S.me.role_label}`)}<div class="two"><div class="stack">
  ${isAdmin() ? `<div class="block"><h2>WhatsApp</h2><p>${on ? `已连接${bridge.phone ? '：' + esc(bridge.phone) : ''}` : bridge.online ? '等待扫码。手机打开 WhatsApp，进入“已关联的设备”扫描下面的二维码' : '还没有启动连接'}</p><div class="qr" id="qr" hidden><div></div><span class="muted small">二维码会自动刷新</span></div>
    <div class="row wrap">${bridge.online ? '<button class="btn" data-act="bridge" data-k="restart">重新连接</button><button class="btn bad" data-act="bridge" data-k="stop">断开</button>' : '<button class="btn go" data-act="bridge" data-k="start">开始连接</button>'}<button class="btn plain" data-act="proxy">网络代理</button></div></div>
  <div class="block"><h2>AI 模型</h2><p>现在使用 ${esc(model.model)}</p><div class="line"><div class="grow"><strong>API Key</strong><p>${S.me.has_key ? '已填写，出于安全不显示' : S.me.agent.on ? '还没填写。售前助手在本机运行，不填也能用' : '还没填写，AI 不能回复'}</p></div><button class="btn s" data-act="key">${S.me.has_key ? '更换' : '填写'}</button></div>
    <div class="line"><div class="grow"><strong>模型和接口地址</strong><p>${esc(model.base_url)}</p></div><button class="btn s" data-act="model">修改</button></div><div class="line"><div class="grow"><strong>测试一下</strong><p>发一条很短的请求，看能不能用</p></div><button class="btn s" data-act="test">测试</button></div></div>
  ${assistantBlock(helper)}${mcpBlock(helper)}
  <div class="block"><h2>自动化</h2><div class="line"><div class="grow"><strong>${helper.review_only ? '自动准备草稿' : '自动回复客户'}</strong><p>${helper.review_only ? '关闭后，消息照常保存，打开对话时再起草' : '关闭后，消息照常保存，只是不自动回'}</p></div><button class="toggle" role="switch" aria-checked="${!S.me.paused}" aria-label="${helper.review_only ? '自动准备草稿' : '自动回复客户'}" data-act="bot2"><span class="sw ${S.me.paused ? '' : 'on'}"></span></button></div>
    <div class="line"><div class="grow"><strong>自动发送旧版跟进</strong><p>到期后不经你确认直接发出。建议关闭，用处理台里的跟进提醒</p></div><button class="toggle" role="switch" aria-checked="${S.me.auto_follow}" aria-label="自动发送旧版跟进" data-act="autofollow"><span class="sw ${S.me.auto_follow ? 'on' : ''}"></span></button></div></div>` : ''}
  <div class="block"><h2>外观和账号</h2><br><div class="seg">${[['light', '浅色'], ['dark', '深色']].map(([k, l]) => `<button data-act="theme" data-k="${k}" aria-pressed="${(theme || 'light') === k}">${l}</button>`).join('')}</div><div class="line" style="margin-top:16px"><div class="grow"><strong>${esc(S.me.email)}</strong><p>${esc(S.me.role_label)}</p></div><button class="btn s" data-act="logout">退出登录</button></div>
    <div class="line"><div class="grow"><strong>新消息提醒</strong><p>只影响这台设备。页面开着时响一声</p></div><button class="toggle" role="switch" aria-checked="${Bell.on()}" aria-label="新消息提醒" data-act="bell"><span class="sw ${Bell.on() ? 'on' : ''}"></span></button></div>
    <div class="line"><div class="grow"><strong>密码</strong><p>修改后，其他设备要重新登录</p></div><button class="btn s" data-act="password">修改</button></div>
    <div class="line"><div class="grow"><strong>登录的设备</strong><p>${others ? `还有 ${others} 台：${esc([...new Set(mine.items.filter(x => !x.here).map(x => device(x.ua)))].slice(0, 3).join('、'))}` : '只有这一台'}</p></div>${others ? '<button class="btn s" data-act="signout">退出其他设备</button>' : ''}</div></div>
  ${isAdmin() ? `<div class="block"><h2>用 iPad 或手机打开</h2>${lan.open ? `<p>连同一个 Wi-Fi，用相机扫码或输入地址，再登录</p>${lan.urls.map(u => `<div class="qr" data-url="${esc(u)}"><div></div><strong class="num">${esc(u)}</strong></div>`).join('') || '<p class="muted">没有找到局域网地址，请检查 Wi-Fi。</p>'}<p class="small muted">地址没有加密，只在家里或公司的 Wi-Fi 下用。</p>` : '<p>现在只有这台电脑能打开。想用 iPad 看，先关掉程序，再双击程序文件夹里的 start-for-ipad.command。</p>'}</div>` : ''}</div>
  ${isAdmin() ? `<div class="stack"><div class="block"><h2>团队</h2><p>同事用自己的账号登录，看到同一份客户数据</p>${tm.items.map(m => `<div class="line"><span class="av" style="${avStyle(m.email)}">${esc(initials(m.email).slice(0, 1))}</span><div class="grow"><strong class="cut" style="display:block">${esc(m.email)}</strong><p>${m.active ? (m.seen ? '最近使用：' + esc(dayName(m.seen)) : esc(S.me.email === m.email ? '你' : '')) : '已移除'}</p></div>${owner && m.role !== 'owner' && m.active ? `<select class="in s" data-change="role" data-id="${esc(m.id)}" aria-label="角色">${Object.entries(tm.roles).filter(([k]) => k !== 'owner').map(([k, v]) => `<option value="${k}" ${k === m.role ? 'selected' : ''}>${v}</option>`).join('')}</select><button class="btn s plain bad" data-act="kick" data-id="${esc(m.id)}" data-email="${esc(m.email)}">移除</button>` : `<span class="tag">${esc(tm.roles[m.role])}</span>`}</div>`).join('')}
    ${owner ? '<br><button class="btn go" data-act="invite">邀请同事</button>' : ''}<details style="margin-top:14px" class="small"><summary class="muted">各角色能做什么</summary><p>管理员：除了增减成员，其他都可以。</p><p>销售：回复客户、改阶段和级别、管理订单。不能删除客户，也看不到密钥和费用。</p><p>只读：只能看。</p></details></div>
  <div class="block"><h2>操作记录</h2><p>谁在什么时候做了什么，不含消息内容</p>${log.items.slice(0, 12).map(l => `<div class="line small"><span class="grow">${esc(l.action)} ${esc(l.target || '')}${l.ok ? '' : ' <span class="tag bad">没成功</span>'}</span><span class="muted cut">${esc(l.actor)}</span><span class="muted">${esc(when(l.at))}</span></div>`).join('') || '<p class="muted">还没有记录。</p>'}</div>
  <div class="block"><h2>旧版后台</h2><p>批量推送、联系人清理和运行日志暂时还在旧版里</p><a class="btn" href="/classic">打开旧版</a></div></div>` : ''}</div></div>`;
  $$('[data-url]').forEach(el => new QRCode($('div', el), { text: el.dataset.url, width: 168, height: 168 }));
  if (isAdmin() && !on) { showQr(); qrTimer = setInterval(showQr, 4000); }
};
const device = ua => /iPad/.test(ua) ? 'iPad' : /iPhone/.test(ua) ? 'iPhone' : /Android/.test(ua) ? '安卓手机' : /Mac OS X/.test(ua) ? 'Mac' : /Windows/.test(ua) ? 'Windows 电脑' : '其他设备';
const bridgeHelp = m => /依赖|npm/.test(m) ? '<p>连接 WhatsApp 要用的组件还没有安装。在程序文件夹里打开终端，运行下面这一行，装好后再点“开始连接”：</p><input class="in" readonly style="margin-top:12px" value="npm --prefix bridge install">'
  : /node/i.test(m) ? '<p>这台电脑还没有安装 Node.js。到 nodejs.org 下载安装长期支持版，再点“开始连接”。</p>' : `<p>${esc(m)}</p><p class="muted small" style="margin-top:8px">如果所在网络连不上 WhatsApp，先填“网络代理”再试。</p>`;
async function showQr() {
  if (S.page !== 'settings') return clearInterval(qrTimer);
  try {
    const me = await api('/crm/me');
    if (me.bridge.connected) { clearInterval(qrTimer); S.me = me; toast('WhatsApp 已连接'); return route(); }
    const q = await api('/qr'), box = $('#qr'); if (!box) return;
    box.hidden = q.status !== 'pending';
    if (q.status === 'pending' && box.dataset.t !== q.qr_text) { box.dataset.t = q.qr_text; const el = $('div', box); el.innerHTML = ''; new QRCode(el, { text: q.qr_text, width: 232, height: 232 }); }
  } catch (e) { /* 下一次再试 */ }
}
Object.assign(S.act, {
  bridge: async b => { const k = b.dataset.k, go = async () => {
    try { await api('/bridge/' + k, 'POST', {}, 90000); } catch (e) { if (k === 'stop') throw e; return notice('WhatsApp 连接没有启动', bridgeHelp(e.message)); }
    toast({ start: '已启动，等二维码出现', restart: '正在重新连接', stop: '已断开' }[k]); S.me = await api('/crm/me'); await route(); }; if (k === 'stop') confirmBox('断开 WhatsApp？', '断开后收不到新消息，也不能发送。', '断开', go); else await go(); },
  proxy: async () => { const p = await api('/proxy'); form('网络代理', `<label class="f"><span>连不上 WhatsApp 时填写，留空表示不用代理</span><input class="in" name="proxy" value="${esc(p.proxy)}" placeholder="http://127.0.0.1:7890"></label>`, '保存', async v => { const r = await api('/proxy', 'POST', v, 90000); toast(r.note || '已保存'); }); },
  key: () => form('填写 API Key', '<label class="f"><span>只保存在你自己的服务器上</span><input class="in" name="api_key" type="password" autocomplete="off" required></label>', '保存', async v => { await api('/setup', 'POST', v); S.me.has_key = true; toast('已保存，可以点“测试”确认'); await route(); }),
  model: async () => { const o = await api('/ops/summary'); form('模型和接口地址', `<label class="f"><span>模型名称</span><input class="in" name="model" required value="${esc(o.model)}"></label><label class="f"><span>接口地址</span><input class="in" name="base_url" required value="${esc(o.base_url)}"></label><p class="small muted">DeepSeek 官网 2026 年 12 月列出的名称是 deepseek-flash 和 deepseek-v4-pro。换模型后记得更新单价。</p>`, '保存', async v => { await api('/ops/model', 'POST', v); toast('已保存，可以点“测试”确认'); await route(); }); },
  test: async b => { b.textContent = '测试中…'; try { const r = await api('/ops/test', 'POST', {}); toast(`可以使用，用时 ${(r.ms / 1000).toFixed(1)} 秒`); } finally { b.textContent = '测试'; } },
  bot2: async () => { const r = await api('/bot-state/toggle', 'POST', {}); S.me.paused = r.paused; toast(r.paused ? '已关闭' : '已打开'); await route(); },
  autofollow: async () => { const set = async v => { await api('/settings/proactive-followups', 'PUT', { enabled: v }); S.me.auto_follow = v; await route(); }; if (S.me.auto_follow) await set(false); else confirmBox('打开自动发送？', '到期的旧版跟进会不经你确认直接发给客户。', '打开', () => set(true)); },
  theme: b => { const t = b.dataset.k; try { t ? localStorage.setItem('theme', t) : localStorage.removeItem('theme'); } catch (e) {} if (t === 'dark') document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; $$('[data-act=theme]').forEach(x => x.setAttribute('aria-pressed', x === b)); },
  invite: () => form('邀请同事', `<label class="f"><span>给什么角色</span><select class="in" name="role"><option value="sales">销售：回复客户、管理订单</option><option value="admin">管理员：可以改设置</option><option value="viewer">只读：只能看</option></select></label>`, '生成邀请链接', async v => {
    const r = await api('/team/invite', 'POST', v), url = location.origin + r.path;
    setTimeout(() => { form('把链接发给同事', `<p class="muted" style="margin-bottom:10px">只能用一次，7 天内有效。有链接的人就能加入，请单独发给本人。</p><input class="in" readonly value="${esc(url)}">${/localhost|127\.0\.0\.1/.test(location.hostname) ? '<p class="small" style="margin-top:10px">现在是本机地址，只有这台电脑能打开。部署到服务器后，同事才能从别处加入。</p>' : ''}`, '复制链接', async () => { await navigator.clipboard.writeText(url); toast('已复制'); }); $('#dialog input').select(); }, 0);
  }),
  kick: b => confirmBox('移除这位同事？', `${b.dataset.email} 会立即退出，不能再登录。客户数据不受影响。`, '移除', async () => { await api('/team/members/' + b.dataset.id, 'POST', { remove: true }); S.people = null; toast('已移除'); await route(); }),
  bell: async () => { const v = !Bell.on(); Bell.set(v); toast(v ? '已打开，刚才那一声就是提示音' : '已关闭'); await route(); },
  password: () => form('修改密码', `<label class="f"><span>现在的密码</span><input class="in" name="current" type="password" autocomplete="current-password" required></label><label class="f"><span>新密码，至少 8 位</span><input class="in" name="new" type="password" autocomplete="new-password" minlength="8" required></label><label class="f"><span>再输一次新密码</span><input class="in" name="again" type="password" autocomplete="new-password" minlength="8" required></label>`, '修改', async v => {
    if (v.new !== v.again) throw new Error('两次输入的新密码不一样');
    await api('/account/password', 'POST', { current: v.current, new: v.new }); toast('密码已修改，其他设备要重新登录'); await route();
  }),
  signout: () => confirmBox('退出其他设备？', '那些设备要重新输入密码才能打开。这台不受影响。', '退出', async () => { await api('/account/sign-out-others', 'POST', {}); toast('已退出其他设备'); await route(); }),
  logout: async () => { await fetch('/api/auth/logout', { method: 'POST' }); location.href = '/login'; },
});
S.change.role = async b => { await api('/team/members/' + b.dataset.id, 'POST', { role: b.value }); toast('角色已修改'); };
