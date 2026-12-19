async function loadGasDesk(el, seq, demo=false) {
  const api='/admin/api/agent/';
  let data, selected, busy=false, article=null, pageError='', notice='';
  const stateNames={queued:'待规划',running:'执行中',review:'待审核',waiting:'待确认发送',scheduled:'等待跟进',
    due:'跟进待审',completed:'跟进已采纳',reject:'已驳回',approve:'已批准',handoff:'转人工',stale:'已失效',cancelled:'已取消'};
  const tools={order_status:'核对客户订单',lookup_spec:'MCP · 查询参数',select_set:'MCP · 初筛型号',
    wiki:'核对 Wiki',policy:'转人工',clarify:'追问缺少的条件',mcp:'MCP 目录'};
  const actions={candidate:'机组选型',clarify:'需求澄清',mixed:'规格与订单联查',order:'订单查询',answer:'规格问答',handoff:'人工接管'};
  const labels={model:'型号',power:'功率',fuel:'气源',frequency:'频率',duty:'工况',pending_field:'待查'};
  const current=()=>demo || isCurrentPageSeq(seq);
  async function request(path,body) {
    const r=await fetch(api+path,body===undefined?{cache:'no-store'}:
      {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const j=await r.json();
    if(!r.ok) throw Error(j.error||'请求未成功，刷新后重试');
    return j;
  }
  function node(parent,tag,txt,cls) {
    const n=document.createElement(tag);
    if(cls)n.className=cls;
    if(txt!==undefined)n.textContent=txt;
    parent.append(n);
    return n;
  }
  const box=(p,c)=>node(p,'div',undefined,c);
  function btn(p,txt,fn,cls=''){
    const n=node(p,'button',txt,cls); n.type='button';
    n.onclick=()=>work(fn); return n;
  }
  async function work(fn){
    if(busy||!current())return;
    busy=true;notice='';pageError='';
    const status=el.querySelector('.gd-status');
    if(status)status.textContent='正在处理，请稍候…';
    el.setAttribute('aria-busy','true');
    try{await fn();}
    catch(e){pageError=e.message;}
    finally{busy=false;if(current()){el.removeAttribute('aria-busy');draw();}}
  }
  async function refresh(){data=await request('workspace');article=null;}
  async function decide(r,decision){
    const res=await request('workspace/'+r.cid+'/'+r.mid,{trace:r.trace,decision});
    if(res.draft){
      if(demo){
        await request('demo/confirm',{cid:r.cid,trace:r.trace});
        notice='已模拟人工发送，仅写入本次演示。';
      }else{
        if(current())openConversation(r.cid,{cid:r.cid,latest:r.latest,draft:res.draft});
        return;
      }
    }
    await refresh();
  }
  function draw(){
    el.replaceChildren();
    const root=box(el,'gd'),header=box(root,'gd-head'),title=box(header);
    node(title,'small',demo?'V8   /   本机模拟 · 无外发权限':'V8   /   海外售前');
    node(title,'h1','Agent 工作台');
    const nav=box(header,'gd-line');
    if(!demo)btn(nav,'查看评测',()=>navigate('monitor'));
    btn(nav,'刷新任务',refresh);
    const msg=node(root,'p',pageError||notice||'', 'gd-status');msg.setAttribute('role','status');
    if(!data?.enabled){
      node(root,'p','工作台尚未启用。请配置本地机组目录、WHATSAPP_GAS_V5_MODEL 和 GAS_V8=1。');return;
    }
    if(data.paused||!data.proactive)node(root,'p',data.paused?'自动任务暂停中':'主动跟进已关闭');
    const grid=box(root,'gd-grid'),list=box(grid,'gd-panel gd-list');
    node(list,'h3','客户任务  ·  '+data.rows.length);
    const r=data.rows.find(x=>x.cid===selected)||data.rows[0];
    if(!r){node(list,'p','等待新的客户询盘');return;}
    selected=r.cid;
    for(const x of data.rows){
      const n=btn(list,'',()=>{selected=x.cid;article=null;},x.cid===selected?'gd-row active':'gd-row');
      node(n,'strong',x.name);node(n,'small',stateNames[x.state]);node(n,'p',x.message);
    }
    const body=box(grid,'gd-panel'),v=r.result,top=box(body,'gd-head');
    node(top,'h2',r.name);node(top,'b',stateNames[r.state],'gd-pill');
    node(body,'p',r.message,'gd-msg');
    const tags=box(body,'gd-line');
    Object.entries(v.context||{}).forEach(([k,a])=>node(tags,'span',(labels[k]||k)+' · '+a,'gd-tag'));
    for(const change of v.changes||[])node(body,'p',change);
    node(body,'h3','执行记录  /  '+(actions[v.action]||'等待处理'));
    for(const e of v.events||[]){
      const line=box(body,'gd-step');
      node(line,'b',tools[e.tool]||e.tool);node(line,'p',e.note);
    }
    if(v.planner)node(body,'small','初始路由 · '+v.planner.route);
    const isFollow=r.state==='due'||r.state==='completed';
    if(v.draft){
      node(body,'h3',isFollow?'跟进草稿':'回复草稿');
      node(body,'p',r.follow||v.draft,'gd-reply');
    }else if(v.reason)node(body,'p',v.reason);
    const controls=box(body,'gd-line');
    if(r.state==='review'){
      btn(controls,demo?'批准并模拟发送':'批准并填入收件箱',()=>decide(r,'approve'),'gd-main');
      btn(controls,'驳回',()=>decide(r,'reject'));
    }
    if(['queued','stale','reject','handoff','review'].includes(r.state)){
      btn(controls,'重新规划',async()=>{await request('draft/'+r.cid+'/'+r.mid,{});await refresh();});
    }
    if(!demo)btn(controls,'客户收件箱',()=>openConversation(r.cid));
    if(r.state==='due')btn(controls,demo?'采纳并模拟发送':'采纳并填入收件箱',()=>decide(r,'accept_follow'),'gd-main');
    if(['waiting','scheduled','due'].includes(r.state))btn(controls,'取消跟进',()=>decide(r,'cancel_follow'));
    if(r.due)node(body,'p','跟进时间 · '+new Date(r.due*1000).toLocaleString());
    if(demo&&r.state==='scheduled')btn(controls,'模拟 48 小时未回复',async()=>{
      await request('demo/advance',{cid:r.cid,trace:r.trace});await refresh();
    });
    if(demo){
      node(body,'h3','模拟客户发来新消息');
      const input=node(body,'textarea');input.placeholder='例：项目改成 50Hz，其他不变';input.rows=2;
      const send=async()=>{if(!input.value.trim())return;await request('demo/inbound',{cid:r.cid,text:input.value});await refresh();};
      const line=box(body,'gd-line');
      btn(line,'提交询盘',send,'gd-main');
      for(const q of ['沼气150千瓦，连续运行，60Hz','那它的电压呢？我的订单发货了吗？','请给我最终报价']){
        btn(line,q,async()=>{input.value=q;await send();});
      }
    }
    const aside=box(grid,'gd-panel gd-aside'),wiki=article||v.wiki;
    if(Object.keys(r.memory||{}).length){
      node(aside,'h3','项目记忆');
      for(const [key,f] of Object.entries(r.memory)){
        const line=box(aside,'gd-head');
        node(line,'span',labels[key]);node(line,'b',f.value);node(line,'small','询盘 #'+f.source);
      }
      node(aside,'small','客户发送“新项目”或“清空需求”可重置条件。');
    }
    node(aside,'h3','产品 Wiki');
    if(wiki){
      node(aside,'h2',wiki.code);node(aside,'p',wiki.summary);
      for(const [k,a] of Object.entries(wiki.facts)){
        const line=box(aside,'gd-head');node(line,'span',k);node(line,'b',a);
      }
      node(aside,'small',wiki.source+' · '+wiki.digest.slice(0,10));
      node(aside,'h3','同气源机型');
      const line=box(aside,'gd-line');
      for(const code of wiki.related)btn(line,code,async()=>{article=await request('wiki/'+encodeURIComponent(code));});
      if(article)btn(line,'返回原型号',()=>{article=null;});
    }else node(aside,'p','确定型号后展示知识页。');
    node(aside,'h3','本轮引用  ·  '+(v.sources||[]).length);
    for(const s of v.sources||[]){node(aside,'p',s.text);node(aside,'small',s.title);}
    if(r.trace)node(aside,'p','执行编号 · '+r.trace.slice(0,8));
  }
  await work(refresh);
}
