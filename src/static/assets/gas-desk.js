async function loadGasDesk(el, seq, demo=false) {
  const api='/admin/api/agent/';
  let data, selected, busy=false, pageError='', notice='', search='';
  const inputs=new Map(), recent=new Map();
  const stateNames={noted:'项目记录',queued:'待处理',running:'分析中',review:'待审核',waiting:'待确认发送',scheduled:'等待跟进',
    due:'待跟进',completed:'已采纳',reject:'已驳回',approve:'已批准',handoff:'需人工',stale:'需更新',cancelled:'已取消'};
  const tools={guide_search:'检索手册和案例',catalog_check:'核对规格与知识页',site_review:'提取现场条件',engineering:'检查适用条件',request_details:'确认缺失信息',compare_peers:'比较同气源机组',order_status:'核对订单',lookup_spec:'查询参数',select_set:'初筛型号',
    wiki:'核对产品资料',policy:'人工核对',clarify:'确认需求',mcp:'查询目录'};
  const labels={altitude:'海拔',load:'常用负荷',peak:'峰值或启动负荷',voltage:'现场电压',
    language:'回复语言偏好',stage:'项目阶段',next_step:'下一步',model:'型号',power:'功率',fuel:'气源',frequency:'频率',duty:'工况',
    'Rated power':'额定功率',Fuel:'气源',Voltage:'电压',Duty:'工况',Frequency:'频率','Dry weight':'干重'};
  const cn={'Natural gas':'天然气',Biogas:'沼气',LPG:'液化石油气',Continuous:'连续运行',Standby:'备用'};
  const icons={
    chat:'M20 12a8 8 0 0 1-8 8 9 9 0 0 1-4-.9L3 21l1.7-5A8.5 8.5 0 0 1 4 12a8 8 0 0 1 16 0ZM9 10h6M9 14h4',
    refresh:'M20 11a8 8 0 1 0-2 7M20 5v6h-6',
    book:'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
    star:'M10 4Q11 12 18 13Q11 14 10 22Q9 14 2 13Q9 12 10 4ZM19 2v6M16 5h6',
    copy:'M8 8h12v13H8zM15 5V3H3v13h2',
    check:'M4 12l5 5L20 6',close:'M6 6l12 12M18 6 6 18',arrow:'M12 20V4m-7 7 7-7 7 7',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6',
  };
  const current=()=>demo || isCurrentPageSeq(seq);
  async function request(path,body) {
    const r=await fetch(api+path,body===undefined?{cache:'no-store'}:
      {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const j=await r.json();
    if(!r.ok) throw Error(j.error||'请求未成功，请刷新后重试');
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
  function icon(p,key){
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
    svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
    path.setAttribute('d',icons[key]);svg.append(path);p.prepend(svg);
  }
  function btn(p,txt,fn,cls='',symbol){
    const n=node(p,'button',txt,cls);n.type='button';
    if(symbol)icon(n,symbol);
    n.onclick=fn;return n;
  }
  async function work(fn,progress='正在处理…'){
    if(busy||!current())return;
    busy=true;notice='';pageError='';
    const status=el.querySelector('.gd-status');
    if(status)status.textContent=progress;
    el.setAttribute('aria-busy','true');
    try{await fn();}
    catch(e){pageError=e.message;}
    finally{busy=false;if(current()){el.removeAttribute('aria-busy');draw();}}
  }
  async function refresh(){data=await request('workspace');}
  async function decide(r,decision){
    const res=await request('workspace/'+r.cid+'/'+r.mid,{trace:r.trace,decision});
    if(res.draft){
      if(demo){
        await request('demo/confirm',{cid:r.cid,trace:r.trace});
        notice='已模拟发送，未联系真实客户。';
      }else{
        if(current())openConversation(r.cid,{cid:r.cid,latest:r.latest,draft:res.draft});
        return;
      }
    }
    await refresh();
  }
  function avatar(p,r){
    const a=node(p,'span',Array.from(r.name||'客')[0].toUpperCase(),'gd-avatar gd-color'+r.cid%4);
    a.setAttribute('aria-hidden','true');
  }
  function tag(p,r){node(p,'span',stateNames[r.state]||'待处理','gd-tag gd-'+r.state);}
  function details(p,title){
    const d=node(p,'details');node(d,'summary',title);return d;
  }
  function info(p,key,value){
    const line=box(p,'gd-info');node(line,'span',labels[key]||key);node(line,'b',cn[value]||value);
  }
  function showHistory(root,r){
    const modal=node(root,'dialog',undefined,'gd-dialog gd-history');
    const head=box(modal,'gd-head');
    node(head,'h2',r.name+' · 对话记录');
    btn(head,'关闭',()=>modal.close(),'gd-quiet','close');
    modal.onclose=()=>modal.remove();
    const list=box(modal,'gd-past');
    const older=btn(list,'查看更早消息',load,'gd-quiet');
    let before;
    async function load(){
      older.disabled=true;older.textContent='正在读取…';
      const height=list.scrollHeight;
      try{
        const page=await request('history/'+r.cid+(before?'?before='+before:''));
        const group=document.createDocumentFragment();
        for(const m of page.messages){
          const inbound=m.direction==='inbound';
          const item=box(group,inbound?'gd-in':'gd-out');
          const who=inbound?'客户':m.status==='sent'?(demo?'我方 · 模拟发送':'我方 · 已发送'):'我方 · 未确认发送';
          const time=(m.sent_at||'').replace('T',' ').slice(0,16);
          node(item,'small',[who,m.project,time].filter(Boolean).join(' · '));
          node(item,'p',m.content);
          if(m.preview){
            const hint=box(group,'gd-hint');
            node(hint,'small','当时的建议 · 仅供参考');
            node(hint,'p',m.preview);
          }
        }
        older.after(group);
        older.textContent='查看更早消息';
        if(!page.more)older.remove();
        list.scrollTop=before?list.scrollHeight-height:list.scrollHeight;
        before=page.messages[0]?.id;
      }catch{older.textContent='读取失败，点击重试';}
      finally{older.disabled=false;}
    }
    modal.showModal();load();
  }
  function comparison(parent,pages){
    const frame=box(parent,'gd-compare');
    const table=node(frame,'table');
    const header=node(node(table,'thead'),'tr');
    node(header,'th','目录参数');
    for(const page of pages)node(header,'th',page.code);
    const body=node(table,'tbody');
    for(const k of ['Rated power','Frequency','Voltage','Fuel','Duty','Dry weight']){
      const row=node(body,'tr');
      node(row,'th',labels[k]||k).scope='row';
      const values=pages.map(page=>page.facts[k]);
      if(new Set(values).size>1)row.className='gd-diff';
      for(const value of values)node(row,'td',cn[value]||value);
    }
  }
  async function showCorrections(root){
    const modal=node(root,'dialog',undefined,'gd-dialog');
    const head=box(modal,'gd-head');
    node(head,'h2','资料纠错');
    btn(head,'关闭',()=>modal.close(),'gd-quiet','close');
    modal.onclose=()=>modal.remove();
    node(modal,'small','内部复核记录。采纳后继续停用原引用，待资料修订后重新导入。');
    const status=node(modal,'p','正在读取…');
    modal.showModal();
    try{
      const {items}=await request('corrections');
      status.textContent=items.length?'':'暂无待审或已采纳的记录。';
      for(const item of items){
        node(modal,'h3',item.title);
        node(modal,'small','原文 · '+item.excerpt);
        node(modal,'p','纠错说明 · '+item.note);
        if(item.state==='accepted'){node(modal,'small','已采纳 · 原引用停用');continue;}
        const line=box(modal,'gd-line');
        const decideNote=decision=>{modal.close();work(async()=>{
          await request('corrections/'+item.id,{decision});
          notice=decision==='accepted'?'已采纳并停用原引用。':'已驳回纠错，原资料可重新核对。';
          await refresh();
        });};
        btn(line,'采纳并停用引用',()=>decideNote('accepted'),'gd-main');
        btn(line,'驳回纠错',()=>decideNote('rejected'));
      }
    }catch(e){status.textContent=e.message;}
  }
  function sourceForm(modal,r,refs){
    const panel=details(modal,'提交资料纠错');
    node(panel,'small','选中有误的原文，提交后将暂缓使用。请勿填写客户信息。');
    const select=node(panel,'select',undefined,'gd-source');
    select.setAttribute('aria-label','选择纠错引用');
    for(const ref of refs)node(select,'option',ref.text.slice(0,75)).value=ref.id;
    const note=node(panel,'textarea',undefined,'gd-source');
    note.setAttribute('aria-label','纠错说明');
    note.rows=3;note.maxLength=400;note.placeholder='说明需要核实的字段及依据';
    const warning=node(panel,'small','','gd-warn');
    const submit=btn(panel,'提交审核',async()=>{
      if(!note.value.trim()){warning.textContent='请填写纠错说明。';return;}
      submit.disabled=true;
      try{
        await request('corrections',{cid:r.cid,mid:r.mid,trace:r.trace,source:select.value,note:note.value.trim()});
        modal.close();
        await work(async()=>{notice='已提交，原引用暂缓使用。请在资料纠错中审核。';await refresh();});
      }catch(e){warning.textContent=e.message;submit.disabled=false;}
    },'gd-main');
  }
  function showProject(root,r){
    const v=r.result,modal=node(root,'dialog',undefined,'gd-dialog');
    const head=box(modal,'gd-head');node(head,'h2','项目资料');
    btn(head,'关闭',()=>modal.close(),'gd-quiet','close');
    modal.onclose=()=>modal.remove();
    node(modal,'h3',(r.project||r.name)+' · 已知需求');
    const facts=Object.entries(r.memory||{});
    if(!facts.length)node(modal,'p','尚未确认选型条件。');
    for(const [k,f] of facts)info(modal,k,f.value);
    if(data.v9){
      node(modal,'small','单独输入“新项目：农场”可保留原项目。输入“切换项目：默认项目”可切回。');
      if(v.strategy)info(modal,'意图判断',({flash:'DeepSeek Flash',local:'本地规则',fallback:'模型不可用，采用本地规则'})[v.strategy]);
    }else node(modal,'small','输入“新项目”可重新记录需求。');
    const wiki=box(modal),err=node(modal,'p','','gd-warn');
    async function page(w){
      wiki.replaceChildren();
      if(!w)return;
      node(wiki,'h3','产品资料 · '+w.code);
      for(const [k,a] of Object.entries(w.facts))info(wiki,k,a);
      node(wiki,'small',w.source);
      if(w.related.length)node(wiki,'h3','同气源机型');
      const line=box(wiki,'gd-line');
      for(const code of w.related)btn(line,code,async()=>{
        err.textContent='';
        try{await page(await request('wiki/'+encodeURIComponent(code)));}
        catch(e){err.textContent=e.message;}
      });
      if(w!==v.wiki)btn(line,'返回原型号',()=>page(v.wiki),'gd-quiet');
    }
    if(v.comparison?.length>1)comparison(modal,v.comparison);
    else page(v.wiki);
    const refs=(v.sources||[]).filter(s=>/^[DK]/.test(s.id));
    if(data.v11&&v.v11&&refs.length&&r.mid===r.latest)sourceForm(modal,r,refs);
    if(v.sources?.length){
      node(modal,'h3','回复依据');
      for(const s of v.sources){node(modal,'p',s.text);node(modal,'small',s.title);}
    }
    if(v.events?.length){
      const d=details(modal,'查看执行记录');
      for(const e of v.events){node(d,'b',tools[e.tool]||e.tool);node(d,'p',e.note);}
      for(const [k,f] of facts)node(d,'small',(labels[k]||k)+'来自询盘 #'+f.source);
      if(r.trace)node(d,'small','执行编号 '+r.trace.slice(0,8));
    }
    modal.showModal();
  }
  function customers(grid,r){
    const panel=box(grid,'gd-list'),title=box(panel,'gd-line');
    node(title,'h2','客户会话');node(title,'small',String(data.rows.length));
    const field=box(panel,'gd-search');icon(field,'search');
    const filter=node(field,'input');filter.type='search';filter.placeholder='搜索客户或消息';filter.value=search;
    const rows=box(panel,'gd-rows');
    function render(){
      rows.replaceChildren();
      for(const x of data.rows){
        if(!(x.name+' '+x.message).toLowerCase().includes(search.trim().toLowerCase()))continue;
        const n=btn(rows,'',()=>{if(!busy){selected=x.cid;pageError=notice='';draw();}},'gd-row');
        if(x.cid===r.cid)n.setAttribute('aria-current','true');
        avatar(n,x);
        const content=box(n,'gd-preview'),top=box(content,'gd-head');
        node(top,'strong',x.name);tag(top,x);node(content,'p',x.message);
      }
      if(!rows.children.length)node(rows,'p','没有匹配的客户');
    }
    filter.oninput=()=>{search=filter.value;render();};render();
    const active=rows.querySelector('[aria-current]');
    if(active&&active.offsetTop+active.offsetHeight>rows.clientHeight)rows.scrollTop=active.offsetTop;
    const picker=node(grid,'select',undefined,'gd-picker');
    picker.setAttribute('aria-label','切换客户');
    for(const x of data.rows){
      const opt=node(picker,'option',x.name+' · '+stateNames[x.state]);opt.value=x.cid;opt.selected=x.cid===r.cid;
    }
    picker.onchange=()=>{if(!busy){selected=Number(picker.value);pageError=notice='';draw();}};
  }
  function composer(body,r){
    const panel=box(body,'gd-compose'),line=box(panel,'gd-line');
    node(line,'span','模拟客户提问');
    const field=box(panel,'gd-input'),input=node(field,'textarea');
    input.placeholder=data.flash?'请输入模拟问题，请勿填写敏感信息':'在这里输入客户的问题，按 Enter 提交';input.rows=1;input.maxLength=600;
    input.setAttribute('aria-label','客户问题');
    input.value=inputs.get(r.cid)||'';
    const send=()=>work(async()=>{
      const text=input.value.trim();
      if(!text)return;
      input.readOnly=true;
      await request('demo/inbound',{cid:r.cid,text});
      if(!data.v9)recent.set(r.cid,[...(recent.get(r.cid)||[]),r].slice(-5));
      inputs.delete(r.cid);await refresh();
    },'正在分析客户需求…');
    const submit=btn(field,'提问',send,'gd-main','arrow');
    function resize(){
      input.style.height='auto';input.style.height=Math.min(105,input.scrollHeight)+'px';
      submit.disabled=!input.value.trim();
    }
    input.oninput=()=>{inputs.set(r.cid,input.value);resize();};
    input.onkeydown=e=>{
      if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!submit.disabled)send();}
    };
    resize();
    const examples=data.v11?[['机型对比','请对比 BG-180 和 BG-320，有哪些差别？'],
        ['高海拔','BG-180 高海拔项目如何核实降额？'],['方案初筛','对比 BG-180 和 BG-320，目标 200 kW，50 Hz，现场电压400 V'],['故障案例','出现报警需要收集哪些记录？']]:data.v10?[['工况复核','新项目，沼气150千瓦，连续运行，60Hz，海拔800米，峰值170kW，现场电压440V'],
        ['改电压','现场电压改为400V'],['新建项目','新项目：农场'],['查参数','BG-180 多少伏？']]:[['1 MW 方案','新项目，客户需要燃气机 1mw，你分析有什么方案'],
        ['补充工况','天然气，连续运行，50 Hz'],['查询订单','我的订单发货了吗？']];
    for(const [label,q] of examples){
      btn(line,label,()=>{input.value=q;input.oninput();input.focus();},'gd-example');
    }
  }
  function reply(p,text){
    for(const part of text.split('\n\n')){
      const line=node(p,'p');
      const match=part.match(/^(单机方案|多机并联)：/);
      if(match)node(line,'strong',match[0]);
      line.append(document.createTextNode(part.slice(match?.[0].length||0)));
    }
  }
  function draw(){
    el.replaceChildren();
    const root=box(el,demo?'gd gd-demo':'gd'),header=box(root,'gd-head gd-top'),title=box(header,'gd-line');
    icon(box(title,'gd-logo'),'chat');node(title,'h1',data?.v11?'售前助手 · V11':data?.v10?'售前助手 · V10':data?.v9?'售前助手 · V9':'售前助手');
    if(demo)node(title,'small',data?.flash?'演示 · DeepSeek 云端分析 · 不向客户发送':'本机演示 · 不会发给客户');
    const nav=box(header,'gd-line');
    if(data?.v11)btn(nav,'资料纠错',()=>showCorrections(root),'gd-quiet');
    if(!demo)btn(nav,'查看评测',()=>navigate('monitor'),'gd-quiet');
    btn(nav,'刷新',()=>work(refresh),'gd-quiet','refresh');
    if(!data?.enabled){
      node(root,'p',pageError||'工作台尚未启用。请检查目录、WHATSAPP_GAS_V5_MODEL 和 GAS_V8 配置。');return;
    }
    if(data.paused||!data.proactive)node(root,'p',data.paused?'自动任务暂停中':'主动跟进已关闭');
    const r=data.rows.find(x=>x.cid===selected)||data.rows[0];
    if(!r){node(root,'p','等待新的客户询盘');return;}
    selected=r.cid;
    const grid=box(root,'gd-grid');
    customers(grid,r);
    const body=box(grid,'gd-body'),v=r.result,top=box(body,'gd-head gd-client'),name=box(top,'gd-line');
    avatar(name,r);node(name,'h2',r.name);tag(name,r);
    const tabs=box(top,'gd-line');
    if(data.v9)btn(tabs,'对话记录',()=>showHistory(root,r),'gd-quiet','chat');
    btn(tabs,'项目资料',()=>showProject(root,r),'gd-quiet','book');
    const thread=box(body,'gd-thread');
    if(recent.get(r.cid)?.length){
      const d=details(thread,'查看之前的问答');
      for(const old of recent.get(r.cid)){
        node(d,'b','客户');node(d,'p',old.message);
        node(d,'b',old.result.draft?'当时的建议':'处理提示');node(d,'p',old.result.draft||old.result.advice||old.result.reason);
      }
    }
    node(thread,'small',[r.project,v.intent||'客户提问'].filter(Boolean).join(' · '),'gd-who');node(thread,'p',r.message,'gd-question');
    if(v.v10 && (v.site || v.stage==='目录初筛')){
      const chips=box(thread,'gd-line gd-facts');
      for(const key of ['power','fuel','duty','frequency','altitude','load','peak','voltage']){
        const value=r.memory?.[key]?.value;
        if(value)node(chips,'span',labels[key]+' '+(cn[value]||value));
      }
    }
    if(v.comparison?.length && v.intent!=='资料待核实')comparison(thread,v.comparison);
    const answer=box(thread,'gd-answer'),head=box(answer,'gd-head'),label=box(head,'gd-line');
    const text=r.follow||v.draft;
    const caption={scheduled:demo?'已模拟发送':'已发送的回复',reject:'已驳回的草稿',stale:'草稿已过期，请重新生成',completed:'已采纳的跟进',due:'建议跟进',approve:demo?'已批准 · 模拟模式':'已批准的回复',waiting:'待确认发送',cancelled:'原回复 · 跟进已取消'};
    icon(label,'star');node(label,'b',v.stage&&v.site?v.stage:r.state==='noted'?'项目记录':text?(caption[r.state]||'建议回复'):(r.state==='handoff'?'需要人工处理':'正在准备回复'));
    if(!r.follow && v.writer==='deepseek-flash')node(label,'small','DeepSeek Flash');
    else if(v.flash_error&&!r.follow)node(label,'small','本地兜底 · '+v.flash_error);
    else if(v.strategy==='flash')node(label,'small','DeepSeek 判断意图 · 本地核对');
    else if(data.flash)node(label,'small','本地处理');
    if(v.queue)node(label,'small','建议分流 · '+v.queue);
    if(text){
      if(['review','due'].includes(r.state)){
        node(label,'small','未发送');
        const copy=btn(head,'复制',async()=>{
          try{await navigator.clipboard.writeText(text);copy.textContent='已复制';}
          catch{copy.textContent='请选中文字复制';}
        },'gd-quiet','copy');
      }
      if(v.comparison?.length && !r.follow){
        const lines=text.split('\n').filter(line=>!v.comparison.some(p=>line.startsWith(p.code+' · ')));
        reply(answer,lines.join(' '));
        reply(details(answer,'查看完整回复'),text);
      }else reply(answer,text);
    }else if(v.advice||v.reason){
      let help=v.advice||v.reason;
      if(v.reason==='新旧条件不一致，请确认是否替换原条件'){
        help='这条消息和已记录的条件有冲突。同一个项目可以说“功率改成 1 MW”，不同项目请在问题前加“新项目”。';
      }else if(v.reason==='本轮意图不明确，未使用旧条件推测'){
        help='我还没看懂这条消息。可以告诉我您要选机组、查型号参数，还是查订单进度？';
      }else if(v.reason==='涉及联系意愿、商务条款、异常或非目录问题，请人工处理'){
        help='这条消息需要人工处理。请先确认客户的联系意愿，报价和交货日期需由销售核实。';
      }
      if(v.queue && v.triage && v.queue!=='待人工分流')help='根据消息内容，建议交给对应人员核实。';
      if(!v.suggestion || (v.advice&&!v.writer))node(answer,'p',help);
      if(v.suggestion){
        if(!v.writer)node(answer,'h3','可参考的说法 · 需人工确认');
        reply(answer,v.suggestion);
        node(answer,'small','仅供销售参考，需人工复核。');
      }else if(r.state==='handoff')node(answer,'small','请人工核对后回复。系统不会自动发送。');
    }else node(answer,'p','任务仍在排队或处理中，稍后刷新查看。');
    if(data.v11&&v.sources?.length){
      const refs=[...new Set(v.sources.filter(s=>/^[DK]/.test(s.id)).map(s=>s.title))];
      if(refs.length)btn(thread,'查看依据 · '+refs.join('、'),()=>showProject(root,r),'gd-quiet gd-evidence','book');
    }
    if(v.next_step){
      const next=box(thread,'gd-next');
      node(next,'strong','下一步');
      node(next,'span',v.next_step);
    }
    const controls=box(thread,'gd-line gd-controls');
    if(r.state==='review'){
      btn(controls,demo?'批准并模拟发送':'批准并填入收件箱',()=>work(()=>decide(r,'approve')),'gd-main','check');
      btn(controls,'驳回',()=>work(()=>decide(r,'reject')),'gd-quiet');
    }
    if(['queued','stale','reject','handoff','review'].includes(r.state)){
      btn(controls,'重新生成',()=>work(async()=>{await request('draft/'+r.cid+'/'+r.mid,{});await refresh();}),'gd-quiet','refresh');
    }
    if(!demo)btn(controls,'客户收件箱',()=>openConversation(r.cid));
    if(r.state==='due')btn(controls,demo?'采纳并模拟发送':'采纳并填入收件箱',()=>work(()=>decide(r,'accept_follow')),'gd-main');
    if(['waiting','scheduled','due'].includes(r.state))btn(controls,'取消跟进',()=>work(()=>decide(r,'cancel_follow')));
    if(r.due)node(thread,'small','跟进时间 · '+new Date(r.due*1000).toLocaleString());
    if(demo&&r.state==='scheduled')btn(controls,'模拟 48 小时未回复',()=>work(async()=>{
      await request('demo/advance',{cid:r.cid,trace:r.trace});await refresh();
    }));
    const msg=node(body,'p',pageError||notice,'gd-status');msg.setAttribute('role','status');
    if(demo)composer(body,r);
  }
  await work(refresh);
}
