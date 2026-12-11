/* A readout of the existing Tencent footprint, not a source of exchange trade sides.
   The native bridge rechecks the screen's exact OHLCV inputs before enabling export. */
(() => {
  const method='按低周期涨跌及价格区间估算，不是真实主动成交';
  const fields=['open','high','low','close','volume'];
  const cut=()=>{
    const raw=(typeof linkedReplayCutoff!=='undefined'&&linkedReplayCutoff)||
      (typeof replayActive!=='undefined'&&replayActive?replayCutoffDate:null);
    if(!raw)return null;
    const s=String(raw);return /^\d{4}-\d{2}-\d{2}$/.test(s)?s+' 15:00':
      /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::00)?$/.test(s)?s.slice(0,16).replace('T',' '):'invalid';
  };
  const available=()=>typeof chartBoot!=='undefined'&&!chartBoot.externalMarket&&/^(sh|sz|bj)\.\d{6}$/.test(chartBoot.symbol||'')&&
    /^腾讯/.test(chartBoot.live?.source||'');
  const current=()=>available()&&indicatorSettings.chart_type==='footprint'&&/^m(5|15|30|60)$/.test(activeTimeframeUnit);
  const identity=()=>JSON.stringify([chartBoot.identity,chartBoot.sessionToken,chartBoot.symbol,activeTimeframeUnit,
    indicatorSettings.chart_type,cut(),indicatorSettings.session_profile||{}]);
  const minute=s=>String(s).slice(0,16).replace('T',' ');
  const pack=r=>[minute(r.date),...fields.map(f=>r[f])];
  const elem=(tag,txt)=>{const e=document.createElement(tag);if(txt!=null)e.textContent=txt;return e;};
  const pretty=v=>new Intl.NumberFormat('zh-CN',{maximumSignificantDigits:12}).format(v);
  let box=null,picker,note,panel,save,ctx='',group=new Map(),next=null,checkKey='',pending=0,confirmed=null,monitor,observer;
  let nextCtx='',listKey='';
  const visible=()=>box?.isConnected && document.querySelector('#modalBackdrop')?.classList.contains('show') &&
    document.querySelector('#chartControlModal')?.classList.contains('show');
  function invalidate(message){
    pending++;checkKey='';confirmed=null;if(save)save.disabled=true;
    if(note)note.textContent=message;if(panel)panel.replaceChildren();
  }
  function selected(token){
    return Boolean(visible()&&current()&&ctx===identity()&&confirmed?.snapshot.token===token&&
      confirmed.request.end===picker.value&&(!cut()||picker.value<=cut()));
  }
  function begin(view,o,sourceCutoff){
    if(!visible())return;
    next=new Map();nextCtx=identity();
    if(!current())return;
    const replay=cut(),end=replay?AplusVolumeProfile.minuteStamp(replay):sourceCutoff;
    if(!Number.isFinite(end))return;
    view.rows.forEach((r,i)=>{
      const stamp=AplusVolumeProfile.minuteStamp(r.date);
      if(view.begin+i<=o.latest&&stamp<=Math.min(end,sourceCutoff)&&AplusSessionProfile.sessionIndex(stamp,Number(o.unit.slice(1)),o.clock.sessions)>=0)
        next.set(minute(r.date),null);
    });
  }
  function capture(row,sample,profile,cfg,stackSize){
    if(!next)return;
    const end=minute(row.date);if(!next.has(end))return;
    // Keep the actual object used by drawFootprint. Do not calculate a second browser profile.
    next.set(end,{row,sample,profile,bins:Number(cfg.bins)||24,area:Number(cfg.area)||70,
      ratio:Number(cfg.imbalance)||300,stacks:stackSize||0});
  }
  function finish(){
    if(!visible()||!next)return;
    group=next;next=null;ctx=nextCtx;
    const dates=[...group.keys()],ids=JSON.stringify([ctx,dates]);
    const previous=picker.value;
    if(listKey!==ids){
      listKey=ids;picker.replaceChildren();
      for(const d of dates)picker.add(new Option(d,d));
      if(dates.length)picker.value=group.has(previous)?previous:dates.at(-1);
    }
    update();
  }
  function agrees(s,r){
    const p=r.profile,flags=new Map();
    if(r.stacks)for(const t of AplusSessionProfile.stackedImbalances(p.levels,r.stacks)){
      for(let n=t.first;n<=t.last;n++)flags.set(t.side+n,true);
    }
    const near=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-9*Math.max(1,Math.abs(a),Math.abs(b));
    return s.method===method&&s.finer===r.sample.size&&s.levels?.length===p.levels.length&&
      ['total','delta','poc','val','vah'].every(k=>near(s[k],p[k]))&&s.levels.every((x,i)=>{
        const y=p.levels[i];return ['low','high','up','down','total'].every(k=>near(x[k],y[k]))&&near(x.delta,y.up-y.down)&&
          x.poc===(i===p.peak)&&x.va===(i>=p.first&&i<=p.last)&&x.upImbalance===y.upImbalance&&
          x.downImbalance===y.downImbalance&&x.stackUp===!!flags.get('up'+i)&&x.stackDown===!!flags.get('down'+i);
      });
  }
  function paint(s){
    panel.replaceChildren();
    panel.append(elem('p',s.symbol+' · '+s.source+' · '+s.end+' 北京时间 · '+s.unit.slice(1)+' 分钟收盘柱。'+
      '用 '+s.count+' 根 '+s.finer+' 分钟子柱（其中零量 '+s.zero+'）核对；'+(s.cutoff?'回放截止 '+s.cutoff:'已载入闭合历史柱')+'。'));
    panel.append(elem('p','本柱样本 '+pretty(s.total)+' 股；估算 Delta '+pretty(s.delta)+'；POC '+pretty(s.poc)+
      '；价值区 '+pretty(s.val)+' 至 '+pretty(s.vah)+'。各档按区间重合分配，估算量可为小数。'));
    const table=elem('table');table.dataset.estimatedLevels='';table.style.whiteSpace='nowrap';panel.style.overflowX='auto';
    const head=elem('tr');for(const h of ['档下沿','档上沿','估算涨量','估算跌量','估算合计','估算 Delta','位置 / 失衡'])head.append(elem('th',h));table.append(head);
    s.levels.forEach(v=>{
      const row=elem('tr');for(const k of ['low','high','up','down','total','delta'])row.append(elem('td',pretty(v[k])));
      row.append(elem('td',[v.poc&&'POC',v.va&&'价值区',v.upImbalance&&'涨向对角',v.downImbalance&&'跌向对角',
        v.stackUp&&'涨向连续',v.stackDown&&'跌向连续'].filter(Boolean).join(' / ')));table.append(row);
    });panel.append(table);
  }
  async function update(){
    if(!visible())return;
    const end=picker.value,r=group.get(end);
    if(!current()||ctx!==identity()||!r){
      invalidate('当前收盘柱没有通过父子分钟价量核对（或超出回放时刻、没有正量）；不提供估算或导出。');return;
    }
    const req={kind:'tencentEstimatedFootprint',symbol:chartBoot.symbol,identity:chartBoot.identity,unit:activeTimeframeUnit,end,
      cutoff:cut(),bins:r.bins,area:r.area,ratio:r.ratio,stacks:r.stacks,finer:r.sample.size,parent:pack(r.row),children:r.sample.rows.map(pack)};
    const key=JSON.stringify([ctx,req]);if(key===checkKey)return;
    invalidate('正在用本机同标的腾讯分钟核对画布……');checkKey=key;const my=++pending;
    try{
      const api=window.pywebview?.api;if(!api?.read_estimated_footprint)throw Error('本机不支持核对估算足迹，不能导出。');
      const snap=await api.read_estimated_footprint(req,chartBoot.sessionToken);
      if(my!==pending||!visible()||ctx!==identity())return;
      if(!agrees(snap,r))throw Error('画布与本机分档不一致，已禁用导出。');
      confirmed={request:req,snapshot:snap};note.textContent=method;paint(snap);save.disabled=false;
    }catch(e){if(my===pending){confirmed=null;save.disabled=true;panel.replaceChildren();note.textContent='不能核对该柱：'+(e?.message||e);}}
  }
  function checkContext(){
    if(!visible()){
      clearInterval(monitor);observer?.disconnect();next=null;group.clear();picker?.replaceChildren();
      invalidate('足迹面板已关闭，旧分档不可用。');return;
    }
    if(ctx===identity())return;
    invalidate('图格、周期或回放时刻已切换，旧分档不可用。');
    group.clear();next=null;ctx=identity();listKey='';picker.replaceChildren();
    if(current())renderWorkspace();
  }
  function open(){
    const body=document.querySelector('#chartControlBody');body.replaceChildren();
    document.querySelector('#chartControlTitle').textContent='A 股收盘柱 · 分价估算足迹（非逐笔）';
    box=elem('section');box.dataset.estimatedFootprint='';body.append(box);
    box.append(elem('p',method+'。只选可见、已收盘且有完整更低周期的 K 线。左跌量和右涨量不能写作主动卖出和买入。'));
    const label=elem('label','选择图中收盘时刻（北京时间） ');picker=elem('select');picker.dataset.estimatedBar='';label.append(picker);box.append(label);
    note=elem('p');note.setAttribute('role','status');panel=elem('div');save=elem('button','保存本柱估算逐档 CSV…');save.type='button';save.disabled=true;
    const back=elem('button','返回足迹设置');back.type='button';back.onclick=()=>openSessionProfileSettings();
    box.append(note,panel,save,back);picker.onchange=update;
    save.onclick=async()=>{
      const verified=confirmed;if(!verified||!selected(verified.snapshot.token))return;
      renderWorkspace();if(!selected(verified.snapshot.token))return;
      try{
        const result=await window.pywebview.api.save_chart_data({...verified.request,token:verified.snapshot.token},chartBoot.sessionToken);
        if(selected(verified.snapshot.token))note.textContent=result?.ok?'已导出 '+result.rows+' 个估算价档；'+method+'。':'已取消保存。';
      }catch(e){if(visible()){invalidate('没有导出：'+(e?.message||e));}}
    };
    ctx=identity();next=null;listKey='';group=new Map();invalidate('需要 5/15/30/60 分钟的 A 股成交量足迹图及更低周期数据。');
    clearInterval(monitor);observer?.disconnect();monitor=setInterval(checkContext,150);
    const curtain=document.querySelector('#linkedReplayCurtain');
    if(curtain){observer=new MutationObserver(checkContext);observer.observe(curtain,{attributes:true,childList:true});}
    if(current())renderWorkspace();
  }
  function attach(parent){
    if(!available())return;
    const b=elem('button','查看 / 导出当前图的估算分价足迹');b.type='button';b.dataset.openEstimatedFootprint='';
    b.disabled=!current();if(b.disabled)b.title='请选 A 股「成交量足迹」图型和有更低周期的分钟图。';
    b.onclick=open;parent.append(b);
  }
  window.AplusEstimatedFootprint={attach,begin,capture,finish,selected};
})();
