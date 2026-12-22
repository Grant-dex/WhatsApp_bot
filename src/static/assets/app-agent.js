/* 售前助手（V9–V11）：草稿、机型对比、出处、项目资料和纠错。只准备，不发送。 */
'use strict';
const CN = { 'Natural gas': '天然气', Biogas: '沼气', LPG: '液化石油气', Continuous: '连续运行', Standby: '备用', zh: '中文', en: '英文' };
const PARAM = { 'Rated power': '额定功率', Fuel: '气源', Duty: '工况', Frequency: '频率', Voltage: '电压', 'Dry weight': '干重' };
const FACT = { power: '功率', fuel: '气源', duty: '工况', frequency: '频率', altitude: '海拔', load: '常用负荷', peak: '峰值或启动负荷', voltage: '现场电压', language: '回复语言' };
const TOPIC = { altitude: '高海拔降额', load: '负荷资料', fuel: '气源资料', parallel: '并机', alarm: '报警', offline: '监控离线' };
const TOOL = { guide_search: '检索手册和案例', catalog_check: '核对规格与知识页', site_review: '提取现场条件', engineering: '检查适用条件', request_details: '确认缺少的信息', compare_peers: '比较同气源机组', order_status: '核对订单', lookup_spec: '查询参数', select_set: '初筛型号', wiki: '核对产品资料', policy: '转人工', clarify: '确认需求', mcp: '查询目录' };
// 规则给出的原因偏技术，换成销售能直接照做的话
const HELP = {
  '新旧条件不一致，请确认是否替换原条件': '客户这次说的条件和之前记下的不一样。先问清楚是改原来的项目，还是另一个新项目。',
  '本轮意图不明确，未使用旧条件推测': '助手没看懂这条消息。可以先问客户：是要选机组、查参数，还是问订单？',
  '涉及联系意愿、商务条款、异常或非目录问题，请人工处理': '涉及报价、交期、合同，或者客户不想再被联系，这些要由你来回。',
};
const helpFor = r => HELP[r] || (/^涉及联系意愿/.test(r) ? HELP['涉及联系意愿、商务条款、异常或非目录问题，请人工处理'] : r);
const viaMcp = e => ['select_set', 'lookup_spec'].includes(e.tool);  // 这两步由本地 MCP 目录服务完成
const cn = v => CN[v] || v;
const refsOf = v => (v.sources || []).filter(s => /^[DK]/.test(s.id));

/* 只列出不一样的参数，相同的合成一行 */
const compareTable = pages => {
  const rows = Object.entries(PARAM).map(([k, l]) => [l, pages.map(p => p.facts[k])]), same = rows.filter(([, v]) => new Set(v).size === 1);
  return `<div class="cmp"><table><thead><tr><th>参数</th>${pages.map(p => `<th>${esc(p.code)}</th>`).join('')}</tr></thead><tbody>${rows.filter(r => !same.includes(r)).map(([l, v]) => `<tr><th scope="row">${l}</th>${v.map(x => `<td class="num">${esc(cn(x))}</td>`).join('')}</tr>`).join('')}</tbody></table>${same.length ? `<p>相同：${esc(same.map(([l, v]) => `${l} ${cn(v[0])}`).join('，'))}</p>` : ''}</div>`;
};
/* 出处按文件页码归到一起，字段名换成中文 */
function refsHtml(refs, canFix) {
  const groups = {};
  refs.forEach(s => (groups[s.title] ||= []).push(s));
  return Object.entries(groups).map(([title, list]) => `<div class="src"><p class="small muted">${esc(title)}</p>${list.map(s => {
    const m = s.text.match(/^(.+?) \| ([^:]+): (.+)$/), text = m && PARAM[m[2]] ? `${m[1]}　${PARAM[m[2]]} ${cn(m[3])}` : s.text;
    return `<div class="row"><span class="grow">${esc(text)}</span>${canFix ? `<button type="button" class="link small" data-act="wrong" data-id="${esc(s.id)}" aria-label="${esc(text)}有误">有误？</button>` : ''}</div>`;
  }).join('')}</div>`).join('');
}

/* 对话下方的建议卡。没有可说的就返回空，让位给跟进提醒 */
function agentTip(d) {
  const a = d.agent, last = d.messages.at(-1);
  if (!a || !last || a.mid !== last.id || d.plan.state !== 'reply') return '';
  const v = a.result, refs = refsOf(v);
  const tags = [v.intent !== '人工核对' && v.intent, v.stage && v.stage !== v.intent && v.stage, v.queue && v.queue !== '待人工分流' && !/^涉及联系意愿/.test(v.reason || '') && '建议转' + v.queue].filter(Boolean).map(t => `<span class="tag">${esc(t)}</span>`).join('');
  const by = v.writer ? '<span class="small muted">云端润色，参数已和本地资料核对</span>' : v.flash_error ? `<span class="small muted">本地话术（${esc(v.flash_error)}）</span>` : '';
  const mcp = [...new Set((v.events || []).filter(e => viaMcp(e) && e.outcome === 'verified').map(e => TOOL[e.tool]))];
  const checked = mcp.length ? `<p class="mcp"><span class="tag">MCP</span>已核对：${mcp.join('、')}</p>` : '';
  const more = `${refs.length || v.wiki || Object.keys(a.memory).length ? `<button class="btn s" data-act="evidence">${refs.length ? `看依据（${refs.length}）` : '项目资料'}</button>` : ''}`;
  const again = '<button class="btn s" data-act="redraft">重新起草</button>';
  // 客户在问报价、交期：分流建议帮不上忙，直接告诉销售报价条件齐不齐
  const deal = a.state === 'handoff' && /^涉及联系意愿/.test(v.reason || '') && !d.veto;
  const have = ['power', 'fuel', 'electrical', 'duty'].filter(k => d.facts[k]).map(k => d.facts[k].value + (k === 'power' && d.facts.quantity ? ` × ${parseInt(d.facts.quantity.value) || d.facts.quantity.value}` : ''));
  const next = deal ? `<p class="next"><b>下一步</b>${d.missing.length ? `报价前还差：${esc(d.missing.map(k => d.fact_labels[k]).join('、'))}。可以先问清楚。` : `报价条件已经齐了：${esc(have.join('，'))}。核对型号、价格和交期后就能回。`}</p>` : v.next_step && !v.next_step.startsWith('请核对客户原话') ? `<p class="next"><b>下一步</b>${esc(v.next_step)}</p>` : '';
  const wrap = (title, body, foot) => `<div class="hint agent"><div class="row wrap"><strong class="t">${icon('spark')}${title}</strong>${tags}</div>${body}${checked}<div class="row wrap foot">${foot}</div></div>`;
  const table = v.comparison?.length > 1 ? compareTable(v.comparison) : '';
  if (a.held) return wrap('助手先没有起草', '<p class="say">你最近在手机上回过这位客户，或者机器人暂停中，所以没有自动准备草稿。</p>', '<button class="btn s go" data-act="redraft">现在起草</button>');
  if (a.state === 'queued' || a.state === 'running' || (a.state === 'stale' && D.redo[a.trace])) return '<div class="hint agent"><strong class="t">' + icon('spark') + '正在准备建议…</strong></div>';
  if (a.state === 'review') {
    const lines = table ? v.draft.split('\n').filter(l => !v.comparison.some(p => l.startsWith(p.code + ' · '))).join('\n') : v.draft;
    return wrap('建议回复', `${table}<blockquote>${esc(lines)}</blockquote>${table ? `<details><summary>看会发出去的全文</summary><p style="white-space:pre-wrap">${esc(v.draft)}</p></details>` : ''}${next}${by}`,
      `<button class="btn s go" data-act="useagent"><span>采用<span class="hide-m">，填入输入框</span></span></button>${more}<button class="btn s" data-act="rejectagent">不用</button>`);
  }
  if (a.state === 'stale') return wrap('建议过期了', '<p class="say">草稿只在 10 分钟内有效，避免用到旧资料。</p>', again + more);
  if (a.state === 'waiting' || a.state === 'approve') return D.drafts[d.id] ? '' : wrap('已采用，还没有发送', '', '<button class="btn s go" data-act="refill">再填一次</button>' + more);
  if (a.state === 'reject') return `<div class="hint agent row wrap"><span class="grow muted">这条建议你没有采用。</span>${again}</div>`;
  if (a.state === 'noted') return wrap('已记到项目里', `<p class="say">${esc(v.reason || '')}</p>`, more);
  if (a.state === 'handoff') {
    const why = deal && /询价|交期|下单/.test(d.parts.map(p => p.why).join()) ? '客户在问报价或交期，价格和承诺要由你来定。' : v.advice || helpFor(v.reason || '') || '资料不足以自动起草。';
    return wrap('这条需要你来回', `${table}<p class="say">${esc(why)}</p>${v.suggestion ? `<p class="small muted">可以参考这样说，发之前请核对：</p><blockquote>${esc(v.suggestion)}</blockquote>` : ''}${next}${by}`,
      (v.suggestion ? '<button class="btn s go" data-act="usesuggest">填入参考说法</button>' : '') + more + again);
  }
  return '';
}

/* 打开客户时，草稿过期或还在排队就直接准备好，不用再点一次 */
async function freshen(d) {
  const a = d?.agent, last = d?.messages.at(-1);
  if (!a || !canEdit() || a.held || a.mid !== last?.id || d.plan.state !== 'reply') return;
  const key = a.trace || 'q' + a.mid;
  if (!['stale', 'queued'].includes(a.state) || D.redo[key]) return;
  D.redo[key] = true; drawTip();
  try { await api(`/agent/draft/${d.id}/${a.mid}`, 'POST', {}); } catch (e) { /* 失败时卡片上还有“重新起草” */ }
  delete D.redo[key]; D.tried[key] = true;
  if (S.cid === d.id) { await reloadChat(false); if (S.cid === d.id) drawTip(); }
}

const wikiHtml = w => `<h3>${esc(w.code)}</h3><dl class="kv">${Object.entries(PARAM).map(([k, l]) => `<div><dt>${l}</dt><dd class="num">${esc(cn(w.facts[k]))}</dd></div>`).join('')}</dl><p class="small muted">出处：${esc(w.source)}</p>
  ${w.related?.length ? `<p class="small muted" style="margin-top:12px">同气源的其他型号</p><div class="row wrap" style="margin-top:6px">${w.related.map(c => `<button type="button" class="btn s" data-act="wiki" data-k="${esc(c)}">${esc(c)}</button>`).join('')}</div>` : ''}`;

Object.assign(S.act, {
  useagent: async () => {
    const id = S.cid, a = S.detail.agent;
    try { const r = await api(`/agent/workspace/${id}/${a.mid}`, 'POST', { trace: a.trace, decision: 'approve' }); if (S.cid === id) fill(r.draft); }
    catch (e) { toast('资料或对话刚有变化，正在重新起草'); return S.act.redraft(); }
    await reloadChat(false);
  },
  refill: () => fill(S.detail.agent.result.draft),
  usesuggest: () => fill(S.detail.agent.result.suggestion),
  rejectagent: async () => { const a = S.detail.agent; await api(`/agent/workspace/${S.cid}/${a.mid}`, 'POST', { trace: a.trace, decision: 'reject' }); await reloadChat(false); },
  redraft: async () => {
    const id = S.cid, a = S.detail.agent, key = a.trace || 'q' + a.mid;
    if (a.held) { toast('正在起草…'); }
    D.redo[key] = true; if (a.state !== 'stale') a.state = 'running'; a.held = false; drawTip();
    try { await api(`/agent/draft/${id}/${S.detail.messages.at(-1).id}`, 'POST', {}); } finally { delete D.redo[key]; await reloadChat(false); if (S.cid === id) drawTip(); }
  },
  evidence: () => {
    const d = S.detail, a = d.agent, v = a.result, refs = refsOf(v), facts = Object.entries(a.memory).filter(([k]) => FACT[k]);
    const canFix = canEdit() && v.v11 && a.mid === a.latest;
    notice(a.project && a.project !== '默认项目' ? `项目：${a.project}` : '项目资料和依据', `<div class="evi">
      <h3>客户说过的条件</h3>${facts.length ? `<dl class="kv">${facts.map(([k, x]) => `<div><dt>${FACT[k]}</dt><dd>${esc(cn(x))}</dd></div>`).join('')}</dl>` : '<p class="muted">还没有确认的选型条件。</p>'}
      ${v.comparison?.length > 1 ? '<h3>参数对比</h3>' + compareTable(v.comparison) : v.wiki ? `<div id="wiki">${wikiHtml(v.wiki)}</div>` : ''}
      ${refs.length ? `<h3>这次用到的原文</h3>${refsHtml(refs, canFix)}` : ''}
      ${v.events?.length ? `<details><summary>助手做了哪些检查</summary>${v.events.map(e => `<p class="small check"><b>${esc(TOOL[e.tool] || e.tool)}</b>${viaMcp(e) ? '<span class="tag">MCP</span>' : ''}<span>${esc(e.note)}</span></p>`).join('')}</details>` : ''}
      <p class="small muted" style="margin-top:14px">客户同时有几个项目时，单独记一条“新项目：农场”可以分开，“切换项目：默认项目”可以切回。</p></div>`);
    $('#dialog').classList.add('wide');
  },
  wiki: async b => { const box = $('#wiki'); if (box) box.innerHTML = wikiHtml(await api('/agent/wiki/' + encodeURIComponent(b.dataset.k))); },
  model1: b => { const w = S.assistant.models.find(m => m.code === b.dataset.k); notice('机型资料', `<div id="wiki">${wikiHtml(w)}</div>`); },
  wrong: b => {
    const a = S.detail.agent, id = S.cid, ref = a.result.sources.find(s => s.id === b.dataset.id);
    $('#dialog').close();
    form('这条资料哪里不对？', `<p class="muted" style="margin-bottom:12px">${esc(ref.text)}</p><label class="f"><span>写清楚正确的是什么，依据是什么。不要写客户信息。</span><textarea class="in" name="note" rows="4" required maxlength="400"></textarea></label><p class="small muted">提交后，用到这条资料的草稿会先停用，等管理员在“资料”页审核。</p>`, '提交', async v => {
      await api('/agent/corrections', 'POST', { cid: id, mid: a.mid, trace: a.trace, source: ref.id, note: v.note.trim() }); toast('已提交，这条资料先停用'); await reloadChat(false);
    });
  },
  judge: async b => { await api('/agent/corrections/' + b.dataset.id, 'POST', { decision: b.dataset.k }); toast(b.dataset.k === 'accepted' ? '已采纳，这条资料保持停用。改好源文件后重新上传' : '已驳回，这条资料恢复使用'); await route(); },
  catalog: () => pickFile('.pdf,.xlsx', true, files => confirmBox('更新机型目录？', `会用选中的 ${files.length} 个文件整体替换现有目录。文件有错时，旧目录不会变。`, '替换', () => sendFiles('catalog', files, '个型号'))),
  guides: () => pickFile('.md', true, files => confirmBox('更新售前手册？', `会用选中的 ${files.length} 个文件整体替换现有手册。请把全部手册一起选上。`, '替换', () => sendFiles('guides', files, '节内容'))),
  assistant: async () => { const on = !S.me.agent.v11; await api('/assistant/switch', 'POST', { assistant: on }); S.me = await api('/crm/me'); toast(on ? '售前助手已打开' : '已关闭 V9–V11 的能力'); await route(); },
  flash: async b => {
    const on = b.getAttribute('aria-checked') !== 'true', set = async () => { await api('/assistant/switch', 'POST', { flash: on }); await route(); };
    if (!on) return set();
    form('打开云端润色？', '<p class="muted">草稿会更自然。客户的问题、已知条件和核实过的参数会发给 DeepSeek，按量计费，费用记在“运营”页，并受每日预算限制。</p>', '打开', set);
  },
  mcptest: async b => {
    b.textContent = '测试中…';
    try { const r = await api('/assistant/mcp-test', 'POST', {}, 60000); notice('MCP 运行正常', `<dl class="kv"><div><dt>可用工具</dt><dd>${esc(r.tools.join('、'))}</dd></div><div><dt>目录</dt><dd>${r.models} 个型号</dd></div><div><dt>试查一次</dt><dd>${esc(r.sample)}</dd></div><div><dt>用时</dt><dd>${(r.ms / 1000).toFixed(1)} 秒</dd></div></dl><p class="small muted">这次是真的启动了服务，通过 MCP 协议查出来的。</p>`); }
    finally { b.textContent = '测试 MCP'; }
  },
  claude: () => {
    const cmd = S.mcpCommand;
    form('在 Claude 桌面版里查机型目录', `<p>连好以后，直接在 Claude 里问“150 kW 沼气、60 Hz 选哪个型号”，它会来查你的目录，并给出文件和页码。</p><ol class="steps-list"><li>新开一个终端窗口，粘贴运行下面这一行</li><li>完全退出 Claude（<b>Command + Q</b>），再重新打开</li><li>在 Claude 里提问，第一次会问是否允许使用工具</li></ol><input class="in" readonly value="${esc(cmd)}"><p class="small muted" style="margin-top:12px">只能查询，不能修改。客户资料不会给 Claude，但你的提问和查到的参数会发给它。${S.me.demo ? '演示里连接的是虚构目录。' : ''}想取消时，在后面加 <span style="white-space:nowrap">--remove</span> 再运行一次。</p>`, '复制命令', async () => { await navigator.clipboard.writeText(cmd); toast('已复制'); });
  },
  simulate: () => {
    const v11 = S.me.agent.on, list = v11 ? ['请对比 BG-180 和 BG-320，有哪些差别？', 'BG-180 高海拔项目如何核实降额？', '沼气 150 kW 连续运行，60 Hz', '请给我最终报价，周五能交货吗？'] : ['Can you send me the price for a 300 kW natural gas generator?', 'ok thanks', '你们支持 60Hz 吗？'];
    form(`假装 ${S.detail.name} 发来消息`, `<label class="f"><span>只在演示里有，不会联系任何人</span><textarea class="in" name="text" rows="3" required maxlength="600" autofocus></textarea></label><div class="row wrap">${list.map(t => `<button type="button" class="btn s" data-act="sample" data-k="${esc(t)}">${esc(t)}</button>`).join('')}</div>`, '发来', async v => {
      await api('/crm/demo/inbound', 'POST', { cid: S.cid, text: v.text }); D.sent = null; await reloadChat(); drawTip(); $('.msgs').scrollTop = 1e6;
    });
  },
  sample: b => { $('#dialog [name=text]').value = b.dataset.k; },
});
async function sendFiles(kind, files, unit) {
  const fd = new FormData(); files.forEach(f => fd.append('files', f));
  const r = await api('/assistant/' + kind, 'POST', fd, 300000); toast(`已更新，共 ${r.count} ${unit}`); S.me = await api('/crm/me'); await route();
}

/* “资料”页上半部分 */
function assistantHtml(a, fixes) {
  if (!a.review_only) return '';
  const up = (act, text) => isAdmin() && a.model ? `<button class="btn s" data-act="${act}">${text}</button>` : '';
  const files = [...new Set(a.guides.map(g => g.file))];
  return `${fixes.length ? `<div class="block"><div class="b-head"><h2>资料纠错</h2></div>${fixes.map(f => `<div class="line"><div class="grow"><strong>${esc(f.excerpt)}</strong><p>${esc(f.title)}</p><p style="color:var(--ink)">纠错说明：${esc(f.note)}</p></div>${f.state === 'accepted' ? '<span class="tag">已采纳，保持停用</span>' : isAdmin() ? `<button class="btn s go" data-act="judge" data-id="${f.id}" data-k="accepted">确实有误</button><button class="btn s" data-act="judge" data-id="${f.id}" data-k="rejected">没有问题</button>` : '<span class="tag warn">等待审核</span>'}</div>`).join('')}</div>` : ''}
  <div class="block"><div class="b-head"><h2>机型目录</h2>${up('catalog', '更新目录')}</div>${a.models.length ? `<p class="muted small">${a.models.length} 个型号，${esc(dayName(a.updated))}更新。售前助手只从这里选型和报参数。</p><div class="models">${a.models.map(m => `<button data-act="model1" data-k="${esc(m.code)}"><b>${esc(m.code)}</b><span>${esc([m.facts['Rated power'], cn(m.facts.Fuel), m.facts.Frequency].join('，'))}</span></button>`).join('')}</div>` : '<p class="muted">还没有目录，售前助手不能选型。上传规格书（PDF 或 Excel），每个型号写全：型号、燃料、额定功率、工况、频率、电压、干重。</p>'}</div>
  <div class="block"><div class="b-head"><h2>售前手册和案例</h2>${up('guides', '更新手册')}</div>${files.length ? files.map(f => `<details><summary>${esc(f)}</summary>${a.guides.filter(g => g.file === f).map(g => `<div class="line"><div class="grow"><strong>${esc(g.title)}</strong> <span class="tag">${esc(TOPIC[g.topic] || g.topic)}</span> <span class="tag">${cn(g.lang)}</span><p>${esc(g.body)}</p></div></div>`).join('')}</details>`).join('') : '<p class="muted">还没有手册。客户问高海拔、气源、并机、报警时，助手会转给你。</p>'}</div>`;
}

/* “设置”页里的一块 */
function mcpBlock(a) {
  if (!a.review_only) return '';
  const m = a.mcp; S.mcpCommand = m.command;
  return `<div class="block"><h2>MCP 工具</h2><p>助手报参数前，会通过本地 MCP 服务到机型目录里再核对一遍。只读，在你自己的电脑上运行。</p>
    <div class="line"><div class="grow"><strong>${m.ready ? '已连接本地目录' : '还没有目录可查'}</strong><p>${Object.values(m.tools).join('、')}</p></div><button class="btn s" data-act="mcptest">测试 MCP</button></div>
    <div class="line"><div class="grow"><strong>24 小时内调用 ${m.calls} 次</strong><p>${m.last ? `最近一次：${esc(m.last.tool)}，${esc(when(m.last.at))}，${m.last.ok ? `用时 ${m.last.ms} 毫秒` : '没有成功'}` : '客户问到选型或参数时就会用到'}</p></div></div>
    <div class="line"><div class="grow"><strong>给 Claude 桌面版用</strong><p>让 Claude 也能查你的机型目录</p></div><button class="btn s" data-act="claude">怎么连接</button></div></div>`;
}
function assistantBlock(a) {
  const ok = (yes, name, good, bad) => `<div class="line"><div class="grow"><strong>${name}</strong><p>${yes ? good : bad}</p></div><span class="tag ${yes ? 'ok' : 'warn'}">${yes ? '好了' : '还差'}</span></div>`;
  if (!a.review_only) return `<div class="block"><h2>售前助手</h2><p>没有打开。打开后，客户问机型和参数时，助手会先查资料、写好草稿，由你核对再发。</p><details class="small" style="margin-top:12px"><summary class="muted">怎么打开</summary><p>启动程序前设置 <b>GAS_V8=1</b> 和 <b>WHATSAPP_GAS_V5_MODEL</b>（本地向量模型的文件夹），并安装 requirements-gas-v7.txt。注意：打开后不再自动回复客户，全部改为你核对后发送。</p></details></div>`;
  const sw = (on, act, name, tip) => `<div class="line"><div class="grow"><strong>${name}</strong><p>${tip}</p></div><button class="toggle" role="switch" aria-checked="${on}" aria-label="${name}" data-act="${act}"><span class="sw ${on ? 'on' : ''}"></span></button></div>`;
  return `<div class="block"><h2>售前助手</h2><p>先查资料、写好草稿，由你核对再发。不会自己发给客户。</p>
    ${a.packages.length ? ok(false, '运行组件', '', '还没装：' + esc(a.packages.join('、')) + '。运行 pip install -r requirements-gas-v7.txt') : ''}${ok(a.model, '本地向量模型', '已就绪，在本机运行', '没找到模型文件夹，请检查 WHATSAPP_GAS_V5_MODEL')}${ok(a.models.length > 0, '机型目录', `${a.models.length} 个型号`, '在“资料”页上传规格书')}
    ${sw(Object.values(a.versions).every(Boolean), 'assistant', '多项目、工况核对、机型对比', 'V9 到 V11 的能力。关掉后只保留基础选型和查参数')}${sw(a.flash, 'flash', '云端润色', '用 DeepSeek 把草稿写得更自然，按量计费')}</div>`;
}
