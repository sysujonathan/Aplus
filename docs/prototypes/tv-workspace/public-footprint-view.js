/* Binance spot REST trades: exact values stay on the Python side. The browser
   converts decimals to Number only to choose screen coordinates, never for CSV. */
(() => {
  const available=()=>typeof chartBoot!=='undefined' && chartBoot.externalMarket &&
    chartBoot.symbol==='binance.btcusdt' && chartBoot.source==='Binance';
  let owner='',key=null,seen=false,inFlight=false,request=0,snapshot=null,error='',holder=null,page=0,bucket='window';
  const element=(tag,content)=>{const elm=document.createElement(tag);if(content!=null)elm.textContent=content;return elm;};
  function options(){
    const raw=indicatorSettings.btc_footprint || {};
    let cutoff=null;
    if(typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff) {
      const stamp=linkedReplayCutoff;
      // Workspace's zone-less linked clock is explicitly Beijing exchange time.
      const local=stamp.length===10?stamp+'T15:00:00':stamp.replace(' ','T');
      cutoff=Date.parse(/(?:Z|[+-]\d\d:\d\d)$/.test(local)?local:local+'+08:00');
    } else if(typeof replayActive!=='undefined' && replayActive){
      const stamp=bars[replayIndex]?.closeDate || replayCutoffDate;
      cutoff=typeof stamp==='string' && /(?:Z|[+-]\d\d:\d\d)$/.test(stamp)?Date.parse(stamp):NaN;
    }
    return {unit:activeTimeframeUnit,cutoff,ticks:raw.ticks??1,ratio:raw.ratio??300,stacks:raw.stacks??0};
  }
  const id=()=>JSON.stringify([chartBoot.identity,chartBoot.sessionToken]);
  const makeKey=o=>JSON.stringify([id(),o.unit,o.cutoff,o.ticks,o.ratio,o.stacks]);
  function resetIfNeeded(){
    if(owner===id())return;
    owner=id();key=null;request++;seen=false;inFlight=false;snapshot=null;error='';page=0;bucket='window';
  }
  function current(){
    if(!available())return null;
    resetIfNeeded();
    const o=options();
    return (o.cutoff===null || Number.isFinite(o.cutoff)) && key===makeKey(o) ? snapshot:null;
  }
  const help='Binance 现货交易所逐笔（BTC，不是涨跌估算）。右键 → 图表样式设置 → 手动读取。';
  function status(s){
    if(!s||!s.count)return error || (inFlight?'正在读取…':s?.state==='empty'?(s.cutoffUTC?'截至该时点没有可见成交。':'本次公开窗口没有成交，不能推定整段零量。'):help);
    const range=s.count+' 笔 · '+s.firstUTC+' 至 '+s.lastUTC+' · 仅此窗口，非整日';
    if(s.cutoffUTC)return range+' · 回放截止 '+s.cutoffUTC;
    const seconds=Math.max(0,Math.floor((Date.now()-Date.parse(s.lastUTC))/1000));
    const age=seconds<120?seconds+'秒':Math.floor(seconds/60)+'分钟';
    const lag=s.ageAtReadMs>120000?' · 源端最近成交在读取时已滞后逾2分钟':'';
    return range+' · 读取于 '+s.fetchedUTC+' · 最新成交距当前 '+age+'（非实时）'+lag;
  }
  function repaint(){
    if(!available())return;
    if(holder?.isConnected)fillTable();
    if(typeof renderWorkspace==='function')renderWorkspace();
  }
  async function load(reload){
    if(!available())return;
    resetIfNeeded();
    const o=options(),idKey=makeKey(o),token=++request;
    if(o.cutoff!==null && (!Number.isFinite(o.cutoff) || reload)){
      key=idKey;snapshot=null;inFlight=false;error='回放不请求实时，且须有明确截止时刻。';return;
    }
    const old=key===idKey?snapshot:null;
    key=idKey;inFlight=true;error='';snapshot=old;
    if(holder?.isConnected)fillTable();
    try{
      const api=window.pywebview?.api;
      if(!api?.read_public_footprint)throw Error('此入口需要支持逐笔来源的桌面客户端。');
      const result=await api.read_public_footprint(reload,o.unit,o.cutoff,o.ticks,o.ratio,o.stacks,chartBoot.sessionToken??null);
      if(!available()||idKey!==makeKey(options())||token!==request)return;
      snapshot=result;seen=result.state!=='unread';page=0;
    }catch(e){
      if(!available()||idKey!==makeKey(options())||token!==request)return;
      snapshot=old;error='未更新：'+(e?.message||e)+(old?'；保留上次成功的窗口。':'');
    }finally{
      if(available() && token===request){
        inFlight=false;
        // A pending live request must not repopulate a newly entered blind replay.
        if(idKey!==makeKey(options())){key=null;snapshot=null;}
        repaint();
      }
    }
  }
  function sync(){
    resetIfNeeded();
    const o=options(),next=makeKey(o);
    if(key===next)return;
    request++;key=next;snapshot=null;inFlight=false;error='';page=0;bucket='window';
    if(o.cutoff!==null&&!Number.isFinite(o.cutoff)){error='无法确认回放截止时刻；不显示实时量。';return;}
    if(seen)void load(false);
  }
  function fillTable(){
    if(!holder?.isConnected)return;
    const s=current(),o=options(),controls=holder.querySelector('.fp-detail-controls');
    const refresh=holder.querySelector('[data-fp-fetch]'),save=holder.querySelector('[data-fp-export]');
    refresh.disabled=inFlight || o.cutoff!==null;save.disabled=!s?.count || inFlight;
    holder.querySelector('[role=status]').textContent=(error&&s?.count?error+' ':'')+status(s);
    controls.replaceChildren();if(!s?.count)return;
    const choice=element('select');choice.setAttribute('aria-label','逐笔显示范围');
    choice.add(new Option('已读取窗口（不等于整根K线）','window'));
    for(const b of s.bars)choice.add(new Option(b.openUTC+' · '+(b.complete?'ID完整覆盖':'部分窗口'),String(b.start)));
    if(![...choice.options].some(it=>it.value===bucket))bucket='window';
    choice.value=bucket;choice.onchange=()=>{bucket=choice.value;page=0;fillTable();};
    controls.append(choice);
    const data=bucket==='window'?s:s.bars.find(b=>String(b.start)===bucket);
    if(!data)return;
    const entries=data.levels,per=30;page=Math.min(page,Math.max(0,Math.ceil(entries.length/per)-1));
    const header=element('p',s.source+' · '+s.firstId+' ～ '+s.lastId+'（连续 ID） · 单位 BTC；所有同量 POC 均标出。');
    const table=element('table');table.style.width='100%';table.style.fontSize='12px';
    const titles=element('tr');for(const col of ['价格档（USDT）','主动买','主动卖','合计','Delta','标记'])titles.append(element('th',col));
    table.append(titles);
    for(const t of entries.slice(page*per,(page+1)*per)){
      const row=element('tr');
      const flags=[t.poc&&'POC',t.up&&'买失衡',t.down&&'卖失衡',t.stackUp&&'连续买',t.stackDown&&'连续卖'].filter(Boolean).join(' / ');
      for(const col of [t.price===t.lastPrice?t.price:t.price+'–'+t.lastPrice,t.buy,t.sell,t.total,t.delta,flags])row.append(element('td',col));
      table.append(row);
    }
    const prev=element('button','上一页'),next=element('button','下一页');
    prev.disabled=page===0;next.disabled=(page+1)*per>=entries.length;
    prev.onclick=()=>{page--;fillTable();};next.onclick=()=>{page++;fillTable();};
    controls.append(header,table,prev,document.createTextNode(' '+(page+1)+' / '+Math.ceil(entries.length/per)+' '),next);
  }
  function settings(){
    sync();
    const body=document.querySelector('#chartControlBody');body.replaceChildren();
    document.querySelector('#chartControlTitle').textContent='BTC/USDT · 交易所逐笔足迹';
    holder=element('section');holder.dataset.publicFootprint='';body.append(holder);
    holder.append(element('p','该入口只请求 Binance 无需密钥的公共成交（至多最近 1000 笔）。不访问账户、不交易、不自动刷新。首末柱默认仅是部分窗口；只在连续成交 ID 覆盖两端时标为完整。'));
    const form=element('form'),o=options(),fields=[['ticks','每档价格跳数',1,100000],['ratio','对角失衡阈值（%）',100,2000],['stacks','连续失衡档数（0 关闭，或 2–96）',0,96]];
    for(const [k,name,min,max] of fields){
      const label=element('label',name),input=element('input');label.className='chart-style-setting';
      Object.assign(input,{name:k,type:'number',min,max,step:1,required:true,value:o[k]});label.append(input);form.append(label);
    }
    const apply=element('button','应用显示设置');apply.type='submit';form.append(apply);
    form.onsubmit=e=>{
      e.preventDefault();if(!form.reportValidity())return;
      const value=Object.fromEntries(fields.map(([k])=>[k,form.elements[k].valueAsNumber]));
      if(value.stacks===1){holder.querySelector('[role=status]').textContent='连续档数须为 0，或 2 到 96。';return;}
      rememberObjects();indicatorSettings.btc_footprint=value;savePrototypeState();sync();repaint();
    };
    const refresh=element('button','读取最近 1000 笔公开成交'),save=element('button','导出此窗口逐笔足迹 CSV…');
    refresh.dataset.fpFetch='';refresh.onclick=()=>void load(true);
    save.dataset.fpExport='';save.onclick=async()=>{
      const currentData=current();if(!currentData?.count)return;
      const cfg=options();
      try{
        const out=await window.pywebview?.api?.save_chart_data({kind:'officialBtcFootprint',...cfg,
          firstId:currentData.firstId,lastId:currentData.lastId},chartBoot.sessionToken??null);
        if(out?.ok)showToast('已导出 '+out.rows+' 档成交所报主动量');
      }catch(e){showToast('未导出：'+(e?.message||e));}
    };
    const note=element('p');note.setAttribute('role','status');
    const detail=element('div');detail.className='fp-detail-controls';
    holder.append(form,refresh,save,note,detail);fillTable();openWorkspaceModal('chartControlModal');
  }
  function draw(ctx,v,options,notice){
    sync();const s=current();notice((error&&s?.count?error+' · ':'')+status(s));
    if(!s?.count)return;
    const map=new Map(s.bars.map(b=>[b.start,b]));
    ctx.save();ctx.beginPath();ctx.rect(v.left,v.top,v.plotWidth,v.plotHeight);ctx.clip();
    for(const [i,row] of v.rows.entries()){
      if(v.begin+i>options.latest)continue;
      const open=Date.parse(row.date.length===10?row.date+'T00:00:00Z':row.date),b=map.get(open);
      if(!b)continue;
      const x=v.xGlobal(v.begin+i),half=v.candleWidth*.42;
      const max=Math.max(...b.levels.map(t=>Number(t.total)));
      for(const t of b.levels){
        const high=Number(t.lastPrice)+Number(s.tick)*.5,low=Number(t.price)-Number(s.tick)*.5;
        const y=Math.min(v.y(low),v.y(high)),h=Math.max(1,Math.abs(v.y(low)-v.y(high)));
        const buy=Number(t.buy)/max*half,sell=Number(t.sell)/max*half;
        ctx.globalAlpha=b.complete?.85:.53;
        ctx.fillStyle='#e17479';if(sell)ctx.fillRect(x-sell,y,sell,h);
        ctx.fillStyle='#2dafa4';if(buy)ctx.fillRect(x,y,buy,h);
        ctx.globalAlpha=1;
        if(t.poc){ctx.fillStyle='#e7b562';ctx.fillRect(x-half,y+h/2,half*2,1);}
        if(t.up||t.stackUp){ctx.fillStyle='#35dac7';ctx.fillRect(x+half-1,y,t.stackUp?2:1,h);}
        if(t.down||t.stackDown){ctx.fillStyle='#ff838d';ctx.fillRect(x-half,y,t.stackDown?2:1,h);}
      }
      if(half>=14){
        ctx.font='10px Segoe UI';ctx.textAlign='center';ctx.fillStyle='#d2d8e4';
        ctx.fillText((b.complete?'全':'局部')+' Δ '+b.delta,x,v.y(Number(b.levels.at(-1).lastPrice))-4,half*2);
      }
    }
    ctx.restore();
  }
  // Refresh the displayed age only, never the market feed. A hidden/closed panel has no work.
  setInterval(()=>{
    if(document.hidden||!holder?.isConnected||!holder.getClientRects().length||!available())return;
    const s=current();if(!s?.count||s.cutoffUTC)return;
    holder.querySelector('[role=status]').textContent=(error?error+' ':'')+status(s);
  },30000);
  window.aplusOfficialFootprint={available,settings,draw};
})();
