/* Same renderer for tenant monitoring and the standalone synthetic snapshot. */
async function loadGasMonitor(el, seq) {
  const query = () => get('/agent/monitor?limit=200');
  const save = (row, tag) => post('/agent/monitor/' + encodeURIComponent(row.trace) + '/feedback',
    {tag, revision:row.revision});
  const data = await query();
  if (isCurrentPageSeq(seq)) renderGasMonitor(el, data, query, save, () => isCurrentPageSeq(seq));
}

function renderGasMonitor(el, initial, query, save, current, benchmark) {
  const names = {noted:'已记录',project:'项目管理',reset:'清空当前需求',social:'日常交流',clarify_intent:'确认意图',
    v9_intent:'意图判断',deepseek_flash:'起草回复',mcp_lookup_spec:'查询规格',approve:'已批准',reject:'已驳回',handoff:'转人工',pending:'待审核',expired:'已过期',
    replaced:'被新稿替换',stale:'已失效',clarify:'补问条件',candidate:'机组选型',answer:'规格问答',
    order:'订单查询',mixed:'规格与订单联查',read_context:'读取会话记忆',extract_slots:'提取需求',
    llm_plan:'模型规划',gas_rag_v4:'检索规格库',order_status:'查询客户订单',normal:'正常生成',exception:'工具异常',
    policy:'联系意愿或商务边界',conflict:'需求冲突',catalog:'目录或参数不足',engineering:'需工程复核',other:'其他'};
  let data = initial, selected = null, busy = false;
  const node = (parent, tag, text, cls) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    parent.append(n);
    return n;
  };
  const box = (p,c) => node(p,'div',undefined,c);
  const select = (p,label,options) => {
    const n=node(p,'select');
    n.setAttribute('aria-label',label);
    Object.entries(options).forEach(([key,title])=>n.add(new Option(title,key)));
    return n;
  };
  const time = stamp => new Date(stamp*1000).toLocaleTimeString('zh-CN',{hour12:false});
  const ms = t => t < 0.01 ? '<0.01 ms' : t.toFixed(2)+' ms';
  const reason = r => r.reason==='order' ? '订单归属或数量' : names[r.reason];
  el.replaceChildren();
  const root=box(el,'gm'), head=box(root,'gm-line'), title=box(head);
  node(title,'small',data.synthetic?'WHATSAPP    /    V6    ·    离线模拟':'WHATSAPP    /    V6');
  node(title,'h1','Agent 运行与评测');
  node(title,'p',data.synthetic?'模拟审批与反馈 · 修改只在本页生效，刷新数据可还原':'当前租户最近 '+data.limit+' 次预览 · 按生成时间倒序');
  const refresh=node(head,'button','刷新数据','gm-primary');
  const cards=box(root,'gm-cards'), breakdown=box(root,'gm-grid');
  const report=box(root,'gm-report');
  const toolbar=box(root,'gm-line gm-toolbar'), filters=box(toolbar,'gm-filters');
  const outcome=select(filters,'审核状态',{'':'全部状态',...Object.fromEntries(
    ['approve','reject','handoff','pending','expired','stale','replaced','noted'].map(k=>[k,names[k]]))});
  const tag=select(filters,'反馈筛选',{'':'全部反馈',unrated:'未标注',incorrect:'问题反馈',...data.labels});
  const search=node(filters,'input');
  search.placeholder='搜索编号或动作';search.setAttribute('aria-label',search.placeholder);
  const status=node(toolbar,'span','');status.setAttribute('role','status');
  const main=box(root,'gm-main'), list=box(main,'gm-list'), detail=box(main,'gm-detail');
  const count=(rows,key)=>rows.reduce((m,r)=>{const k=r[key];if(k)m[k]=(m[k]||0)+1;return m;},{});
  function bars(label,values,total,labels) {
    const panel=box(breakdown,'gm-panel');
    node(panel,'h3',label);
    const pairs=Object.entries(values).sort((a,b)=>b[1]-a[1]);
    if (!pairs.length) node(panel,'p','暂无记录');
    pairs.forEach(([k,v])=>{
      const line=box(panel,'gm-bar');
      node(line,'span',labels[k]||k);
      const bar=box(line,'gm-track');box(bar,'gm-fill').style.width=100*v/total+'%';
      node(line,'b',v);
    });
  }
  function overview(){
    cards.replaceChildren();breakdown.replaceChildren();report.replaceChildren();
    const {summary:s,rows}=data, o=s.outcomes;
    const metric=(title,value,info)=>{
      const panel=box(cards,'gm-panel');
      node(panel,'small',title);node(panel,'strong',value);node(panel,'p',info);
    };
    metric('草稿预览',s.total,'待审核 '+(o.pending||0)+' · 已驳回 '+(o.reject||0));
    metric('审核批准率',s.approval===null?'—':s.approval+'%',(o.approve||0)+' 批准 / '+s.reviewed+' 已审核');
    metric('转人工',o.handoff||0,'其中工具异常 '+(s.reasons.exception||0));
    metric('生成耗时 P95',s.p95===null?'—':ms(s.p95),'仅统计本地规划与工具调用');
    bars('动作分布',count(rows,'action'),s.total,names);
    bars('转人工原因',s.reasons,o.handoff,{...names,order:'订单归属或数量'});
    const graded=rows.filter(r=>r.feedback);
    bars('人工反馈 · '+graded.length+' 条',count(graded,'feedback'),graded.length,data.labels);
    if (benchmark) {
      node(report,'b','离线回归');
      for (const [key,txt] of [['agent','多轮决策'],['queries','规格回归'],['fresh','补充题']]) {
        const g=benchmark.groups[key];node(report,'span',txt+'  '+g.passed+' / '+g.total);
      }
      node(report,'small','固定合成样本 · 与审批指标分开计算');
    } else report.hidden=true;
  }
  function draw(message=''){
    const q=search.value.trim().toLowerCase();
    const rows=data.rows.filter(r=>(!outcome.value||r.outcome===outcome.value)&&
      (!tag.value||(tag.value==='unrated'?!r.feedback:tag.value==='incorrect'?r.feedback&&r.feedback!=='correct':r.feedback===tag.value))&&
      (r.trace+' '+names[r.action]+' '+reason(r)).toLowerCase().includes(q));
    status.textContent=(message?message+' · ':'')+rows.length+' 条';
    const r=rows.find(x=>x.trace===selected)||rows[0]; selected=r?.trace;
    list.replaceChildren();detail.replaceChildren();
    const header=box(list,'gm-row gm-header');
    ['时间 / 编号','动作','状态','耗时'].forEach(t=>node(header,'span',t));
    if(!r){node(detail,'p',data.rows.length?'无匹配记录':'暂无 V6 预览记录。启用 V5 后生成一份草稿即可开始记录。');return;}
    for(const x of rows){
      const row=node(list,'button',undefined,'gm-row');
      row.setAttribute('aria-pressed',x===r?'true':'false');
      const t=box(row);node(t,'span',time(x.started));node(t,'small',x.trace.slice(0,8));
      node(row,'span',names[x.action]);node(row,'span',names[x.outcome],'gm-state gm-'+x.outcome);
      node(row,'span',ms(x.ms));
      row.onclick=()=>{const pos=list.scrollTop;selected=x.trace;draw();list.scrollTop=pos;};
    }
    const top=box(detail,'gm-line');node(top,'h3','执行轨迹');node(top,'small',r.trace.slice(0,8));
    node(detail,'p',new Date(r.started*1000).toLocaleString('zh-CN',{hour12:false})+' · '+reason(r));
    r.steps.forEach((step,i)=>{
      const line=box(detail,'gm-step');node(line,'b',String(i+1).padStart(2,'0'));
      node(line,'span',(names[step.tool]||step.tool)+(step.ok?'':' · 异常'));
      node(line,'small',ms(step.ms));
      if (step.usage) {
        const u=step.usage, cost=u.cost_usd==null?'未计价':'$'+u.cost_usd;
        const tokens=u.metered ? u.input+' 输入 / '+u.output+' 输出 Token' : '用量不完整';
        node(detail,'p','Prompt '+(u.version||'v9').toUpperCase()+' · '+(u.route||'回复')+' · '+u.requests+' 次请求');
        node(detail,'p',tokens+' · '+cost+(u.fallback?' · 规则回退 '+u.fallback:''));
      }
    });
    node(detail,'p','规格引用 '+r.docs+' 条 · 订单引用 '+r.orders_count+' 条');
    node(detail,'p',names[r.outcome]+(r.reviewed?' · '+time(r.reviewed):''));
    node(detail,'h3','标注反馈');
    const controls=box(detail,'gm-filters');
    const choice=select(controls,'反馈标签',{'':'选择标签',...data.labels});
    choice.value=r.feedback||'';
    const btn=node(controls,'button','保存反馈','gm-primary');
    btn.disabled=true;choice.onchange=()=>{btn.disabled=!choice.value||choice.value===r.feedback;};
    btn.onclick=()=>update(r,choice.value);
    node(detail,'small','标注不影响审批或发送。点击编号可切换记录。');
  }
  async function update(row,value){
    if (busy) return;
    busy=true;root.setAttribute('aria-busy','true');status.textContent='处理中…';
    try{
      if(row) await save(row,value);
      const next=await query();
      if(!current())return;
      data=next;overview();draw(row?'反馈已保存':'已刷新');
    }catch(err){if(current())status.textContent=err.message||'请刷新后重试';}
    finally{busy=false;root.removeAttribute('aria-busy');}
  }
  refresh.onclick=()=>update();outcome.onchange=tag.onchange=search.oninput=()=>{list.scrollTop=0;draw();};
  overview();draw();
}
