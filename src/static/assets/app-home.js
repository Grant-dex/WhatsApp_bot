/* 总览：先看谁要紧，再看来信走势、客户当地时间和级别分布。 */
'use strict';
const needText = r => { const n = r.needs; return [n.power, n.fuel, n.quantity].filter(Boolean).join(' ') || n.site || '还没说清需求'; };
const personRow = (r, right, first, tip) => `<button class="p-row ${first ? 'first' : ''}" data-act="open" data-id="${r.id}">${avatar(r.name, r.grade)}<span class="grow"><strong class="cut">${esc(r.name)}</strong><span class="muted small cut" style="display:block">${esc(tip || needText(r))}</span></span>${right}</button>`;
const isLate = r => (Date.now() - date(r.plan.since)) / 36e5 > 4 && 'AB'.includes(r.grade);

S.pages.home = async () => {
  const [o] = await Promise.all([api('/crm/overview'), loadDesk()]);
  S.all = S.all || S.desk.rows;
  if (S.page !== 'home') return;
  drawTop();
  const h = new Date().getHours(), c = o.counts;
  setTitle(h < 5 ? '夜深了' : h < 11 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好',
    c.todo ? `${c.todo} 位等你处理${c.key ? `，${c.key} 位是重点` : ''}` : '待办都处理完了');
  if (!c.customers) { setTitle('欢迎', '按下面几步做一遍就能用'); return welcome(); }
  const stat = (i, n, l, go) => `<a class="stat" href="#${go}"><span>${icon(i)}</span><span><strong class="num">${n}</strong><span class="muted">${l}</span></span></a>`;
  const top = o.reply[0], more = o.reply.slice(1);
  $('#view').innerHTML = `<div class="home"><div>
    <section class="stats" aria-label="今日数字">${stat('desk', c.todo, '等你处理', 'desk')}${stat('mail', c.today, '今天来信', 'desk')}${stat('star', o.grades.A, '重点客户', 'customers/A')}${stat('box', c.orders, '进行中订单', 'orders')}</section>
    <div class="mid"><section class="block"><div class="b-head"><h2>来信和回复</h2><span class="grow"></span><span class="key"><i style="background:var(--c-blue)"></i>客户来信</span><span class="key"><i style="background:var(--c-green)"></i>我们回复</span></div><div class="plot">${chart(o.series)}<div class="tip" hidden></div></div></section>
    <section class="block" style="padding-inline:16px"><div class="b-head" style="margin-left:8px"><h2>该跟进了</h2></div>${o.follow.slice(0, 4).map((r, n) => personRow(r, `<span class="when">第 ${r.plan.step} 次</span>`, !n, r.missing.length && r.stage !== 'quoted' ? `还差${S.me.facts[r.missing[0]]}没说` : r.stage_label)).join('') || '<p class="q-empty">今天没有要跟进的客户</p>'}</section></div>
    ${sky(o.clock)}
    <section class="block" style="padding:20px 14px 12px"><div class="b-head" style="margin-inline:10px"><h2>最近的客户</h2><a href="#customers">查看全部</a></div><div style="overflow-x:auto"><table><thead><tr><th>客户</th><th class="hide-m">想要什么</th><th>级别</th><th class="hide-m">进展</th></tr></thead><tbody>${o.recent.map(r => `<tr><td><button class="link row" data-act="open" data-id="${r.id}">${avatar(r.name)}<span class="cut">${esc(r.name)}</span></button></td><td class="hide-m">${esc(needText(r))}</td><td>${gradeTag(r.grade)}</td><td class="hide-m">${esc(r.stage_label)}</td></tr>`).join('')}</tbody></table></div></section>
  </div><div>
    <section class="block first-up" style="padding:20px 16px"><div class="b-head" style="margin-inline:8px"><h2>先回这几位</h2><a href="#desk">去处理台</a></div>
      ${top ? `<div class="hero"><div class="row">${avatar(top.name, top.grade, 'lg')}<div class="grow"><strong class="cut" style="display:block;font-size:17px">${esc(top.name)}</strong><span class="small">${esc(S.me.grades[top.grade])}，等了 ${esc(waited(top.plan.since))}</span></div></div><p>${esc(snip(top.last.text, 110))}</p><button class="btn go" data-act="open" data-id="${top.id}">回复 ${esc(top.name.split(' ')[0])}</button></div>` : '<p class="q-empty">没有客户在等回复</p>'}
      ${more.map(r => personRow(r, `<span class="when ${isLate(r) ? 'hot' : ''}">${esc(waited(r.plan.since))}</span>`)).join('')}${c.shelved ? `<button class="p-row old" data-act="shelf"><span class="grow muted">另有 ${c.shelved} 位搁置较久</span><b>看看</b></button>` : ''}</section>
    <section class="block"><h2>客户级别</h2>${ring(o.grades)}</section>
  </div></div>`;
  bindChart(o.series);
  // 手机上时间条可以左右滑，先滑到有客户的位置
  const strip = $('.sky'), z = $('.sky .z'); if (strip && z) strip.scrollLeft = Math.max(0, z.offsetLeft - z.offsetWidth / 2 - 24);
};
const snip = (t, n) => { const s = String(t || ''); return s.length > n ? s.slice(0, n) + '…' : s; };

/* 平滑折线，纵轴从 0 开始 */
const PLOT = { w: 560, h: 236, l: 36, r: 24, t: 16, b: 200 };
const nice = v => [4, 6, 8, 10, 20, 30, 40, 60, 80, 100, 200, 400, 600, 1000, 2000, 5000].find(n => n >= v) || Math.ceil(v / 1000) * 1000;
const xAt = (i, n) => PLOT.l + 12 + i * (PLOT.w - PLOT.l - PLOT.r - 12) / (n - 1);
function chart(days) {
  const max = nice(Math.max(...days.flatMap(d => [d.in, d.out]), 1)), y = v => PLOT.b - v / max * (PLOT.b - PLOT.t), n = days.length;
  const path = k => days.map((d, i) => { if (!i) return `M${xAt(0, n)},${y(d[k])}`; const m = (xAt(i - 1, n) + xAt(i, n)) / 2; return `C${m},${y(days[i - 1][k])} ${m},${y(d[k])} ${xAt(i, n)},${y(d[k])}`; }).join(' ');
  const area = k => `${path(k)} L${xAt(n - 1, n)},${PLOT.b} L${xAt(0, n)},${PLOT.b} Z`, last = days[n - 1], step = (PLOT.w - PLOT.l - PLOT.r) / n;
  const day = d => '周' + '日一二三四五六'[new Date(d + 'T00:00').getDay()];
  return `<svg class="chart" viewBox="0 0 ${PLOT.w} ${PLOT.h}" role="img" aria-label="最近七天：${days.map(d => `${d.day.slice(5)} 来信 ${d.in} 回复 ${d.out}`).join('，')}"><defs>${[['f1', 'blue'], ['f2', 'green']].map(([id, c]) => `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--c-${c})" stop-opacity=".16"/><stop offset="1" stop-color="var(--c-${c})" stop-opacity="0"/></linearGradient>`).join('')}</defs>
    ${[0, .5, 1].map(f => `<path d="M${PLOT.l} ${y(max * f)}H${PLOT.w - 8}" stroke="var(--line)"/><text x="${PLOT.l - 10}" y="${y(max * f) + 5}" text-anchor="end">${max * f}</text>`).join('')}
    <path d="${area('in')}" fill="url(#f1)"/><path d="${area('out')}" fill="url(#f2)"/>
    ${[['out', 'green'], ['in', 'blue']].map(([k, c]) => `<path d="${path(k)}" fill="none" stroke="var(--c-${c})" stroke-width="2.5" stroke-linecap="round"/><circle class="dot" data-k="${k}" cx="${xAt(n - 1, n)}" cy="${y(last[k])}" r="6" fill="var(--c-${c})" stroke="var(--solid)" stroke-width="3"/>`).join('')}
    ${days.map((d, i) => `<text x="${xAt(i, n)}" y="228" text-anchor="middle" class="${i === n - 1 ? 'now' : ''}">${i === n - 1 ? '今天' : day(d.day)}</text><rect class="hit" data-i="${i}" x="${xAt(i, n) - step / 2}" y="0" width="${step}" height="${PLOT.h}"/>`).join('')}</svg>`;
}
function bindChart(days) {
  const svg = $('.chart'), tip = $('.plot .tip'); if (!svg) return;
  const max = nice(Math.max(...days.flatMap(d => [d.in, d.out]), 1)), y = v => PLOT.b - v / max * (PLOT.b - PLOT.t), n = days.length;
  const show = i => {
    const d = days[i], x = xAt(i, n);
    $$('.dot', svg).forEach(c => { c.setAttribute('cx', x); c.setAttribute('cy', y(d[c.dataset.k])); });
    tip.innerHTML = `<strong>${esc(dayName(d.day + 'T12:00'))}</strong>　来信 ${d.in}　回复 ${d.out}`;
    tip.hidden = false; tip.style.left = Math.min(76, Math.max(24, x / PLOT.w * 100)) + '%'; tip.style.top = (y(Math.max(d.in, d.out)) - 14) / PLOT.h * 100 + '%';
  };
  svg.onpointermove = e => { const r = e.target.closest('.hit'); if (r) show(+r.dataset.i); };
  svg.onpointerdown = svg.onpointermove;
  svg.onpointerleave = () => { show(n - 1); tip.hidden = true; };
}

/* 横轴是对方当地 0 点到 24 点。时间相近的合成一组，放不下就合得更粗，保证标签不重叠。 */
function sky(clock) {
  if (!clock.length) return '';
  const W = 820, people = clock.map(p => ({ ...p, at: +p.time.slice(0, 2) + +p.time.slice(3) / 60 })).sort((a, b) => a.at - b.at);
  const textWidth = s => [...s].reduce((n, c) => n + (c > '⺀' ? 15 : 8.5), 0);
  const layout = near => {
    const groups = [];
    people.forEach(p => { const g = groups.at(-1); if (g && p.at - g[0].at <= near) g.push(p); else groups.push([p]); });
    const lanes = [0, 0];
    return groups.map(g => {
      const places = [...new Set(g.map(p => place(p.country)))], from = g[0].time, to = g.at(-1).time;
      const label = `${places.length > 2 ? places.slice(0, 2).join('、') + `等 ${places.length} 地` : places.join('、')} ${from === to ? from : from + ' 到 ' + to}`;
      const half = Math.max(textWidth(label), Math.min(g.length, 5) * 34 + 14) / 2, x = Math.min(W - half - 14, Math.max(half + 14, (g[0].at + g.at(-1).at) / 48 * W));
      const lane = [0, 1].find(n => x - half >= lanes[n] + 12);
      if (lane === undefined) return null;
      lanes[lane] = x + half;
      return { g, label, x, lane };
    });
  };
  const groups = [.4, .8, 1.2, 1.7, 2.4, 3.5, 24].map(layout).find(l => l.every(Boolean)) || [];
  const awake = clock.filter(p => !p.night).length;
  return `<section class="block" style="padding:20px 14px 14px"><div class="b-head" style="margin-inline:10px"><h2>客户现在几点</h2><span class="muted">${awake ? `${awake} 位醒着，适合联系` : '都在休息，晚点再联系更合适'}</span></div>
    <div class="sky"><div class="in-sky">${groups.map(({ g, label, x, lane }) => `<div class="z" style="left:${x / W * 100}%;top:${lane ? 84 : 10}px"><span class="people">${g.slice(0, 5).map(p => `<button class="av" data-act="open" data-id="${p.id}" title="${esc(p.name)}，当地 ${p.time}" aria-label="${esc(p.name)}，当地 ${p.time}" style="${avStyle(p.name)}">${esc(initials(p.name))}</button>`).join('')}</span>${esc(label)}</div>`).join('')}
    <div class="hours">${['半夜 0 点', '早上 6 点', '中午 12 点', '傍晚 18 点', '24 点'].map(t => `<span>${t}</span>`).join('')}</div></div></div></section>`;
}
const place = c => PLACE[c] || c;
const PLACE = { 'United Arab Emirates': '阿联酋', 'Saudi Arabia': '沙特', Qatar: '卡塔尔', Kuwait: '科威特', Oman: '阿曼', Bahrain: '巴林', Iraq: '伊拉克', Iran: '伊朗', Jordan: '约旦', Turkey: '土耳其', Thailand: '泰国', Vietnam: '越南', Malaysia: '马来西亚', Singapore: '新加坡', Philippines: '菲律宾', Myanmar: '缅甸', Cambodia: '柬埔寨', India: '印度', Pakistan: '巴基斯坦', Bangladesh: '孟加拉', 'Sri Lanka': '斯里兰卡', Nepal: '尼泊尔', China: '中国', Japan: '日本', 'South Korea': '韩国', Nigeria: '尼日利亚', Kenya: '肯尼亚', Tanzania: '坦桑尼亚', Egypt: '埃及', 'South Africa': '南非', Ethiopia: '埃塞俄比亚', Ghana: '加纳', Mali: '马里', Morocco: '摩洛哥', Algeria: '阿尔及利亚', 'United Kingdom': '英国', Germany: '德国', France: '法国', Italy: '意大利', Colombia: '哥伦比亚', Peru: '秘鲁', Argentina: '阿根廷', Chile: '智利', Indonesia: '印尼' };

function ring(g) {
  const total = Object.values(g).reduce((a, b) => a + b, 0), C = { A: 'g1', B: 'g2', C: 'g3', D: 'g4' }; let at = 0;
  const arcs = Object.entries(g).filter(([, n]) => n).map(([k, n]) => { const p = n / total * 100, gap = n === total ? 0 : 1; const s = `<circle cx="95" cy="95" r="72" pathLength="100" stroke="var(--${C[k]})" stroke-dasharray="${p - gap} ${100 - p + gap}" stroke-dashoffset="${-at}"/>`; at += p; return s; }).join('');
  return `<svg class="ring" width="190" height="190" viewBox="0 0 190 190" role="img" aria-label="共 ${total} 位客户"><g fill="none" stroke-width="18" transform="rotate(-90 95 95)">${arcs}</g><text x="95" y="100" text-anchor="middle" font-size="36" font-weight="700">${total}</text><text x="95" y="122" text-anchor="middle" font-size="14">位客户</text></svg>
    <div class="legend">${Object.entries(g).map(([k, n]) => `<span><i style="background:var(--${C[k]})"></i>${esc(SHORT[k])}<strong class="num">${n}</strong></span>`).join('')}</div>`;
}
