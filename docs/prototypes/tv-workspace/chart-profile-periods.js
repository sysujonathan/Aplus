/* Bounded, read-only profile periods over actual exchange-local minute bars.
   A price visit is a time block touching a price row, not traded volume at that price. */
(() => {
  const stamp=s=>globalThis.AplusVolumeProfile.minuteStamp(s);
  const dayRE=/^\d{4}-\d{2}-\d{2}$/;
  const timeRE=/^([01]\d|2[0-3]):([0-5]\d)$/;
  const fail=s=>{throw new Error(s)};
  const limits=(n,min,max)=>Number.isInteger(n)&&n>=min&&n<=max;
  function date(s){
    if(!s)return '';
    if(typeof s!=='string'||!dayRE.test(s))fail('日期须为 YYYY-MM-DD');
    const n=Date.parse(s+'T00:00:00Z');
    if(!Number.isFinite(n)||new Date(n).toISOString().slice(0,10)!==s)fail('日期不存在');
    return s;
  }
  function time(s){
    const m=typeof s==='string'?timeRE.exec(s):null;
    if(!m)fail('时段须使用 24 小时制 HH:MM');
    return +m[1]*60 + +m[2];
  }
  function clockText(n){return String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0')}
  function windows(text,venue,size){
    if(!Array.isArray(venue)||!venue.length||venue.some(v=>!Array.isArray(v)||v.length!==2||!limits(v[0],0,1439)||!limits(v[1],1,1440)||v[1]<=v[0]))fail('没有已确认的交易时段');
    if(!text)return venue.map(v=>v.slice());
    if(typeof text!=='string'||text.length>120)fail('自定义时段格式无效');
    const raw=text.split(/[,，;]/).map(s=>s.trim());
    if(!raw.length||raw.length>5)fail('只支持 1–5 个不重叠时段');
    const out=raw.map(s=>{
      const pair=s.split(/[-–]/).map(v=>v.trim());
      if(pair.length!==2)fail('例：09:45-11:00,13:15-14:30');
      const [a,b]=pair.map(time);
      const session=venue.find(([open,close])=>a>=open&&b<=close);
      if(!session||a>=b)fail('时段须完整位于已有交易时段内，不能跨午休或盘外');
      if((a-session[0])%size||(b-session[0])%size)fail('所选时段与当前 K 线不对齐，请切到更细周期');
      return [a,b];
    }).sort((a,b)=>a[0]-b[0]);
    if(out.some((v,i)=>i>0&&v[0]<out[i-1][1]))fail('自定义时段不能重叠');
    return out;
  }
  function config(input,venue,size,block){
    const raw=input||{},period=raw.period??'day';
    if(!limits(size,1,240)||!Array.isArray(venue)||!['day','week','month','range'].includes(period))fail('无效的分钟周期或会话合并方式');
    if(![5,10,15,30,60,120,240].includes(block))fail('无效的 TPO 区块分钟');
    const from=date(raw.from??''),to=date(raw.to??''),cutDay=date(raw.cutDay??'');
    if(from&&to&&from>to)fail('区间起日不能晚于止日');
    if(period==='range'&&(!from||!to))fail('合并选定区间须填首末日期');
    const sets=windows(raw.custom??'',venue,size);
    if(Boolean(cutDay)!==Boolean(raw.cutTime))fail('手动拆分须同时输入日期和时间');
    let cut=null;
    if(cutDay){
      const m=time(raw.cutTime),slot=sets.find(([a,b])=>m>a&&m<b);
      const atEdge=sets.some(([a,b],i)=>i>0&&m===a||i<sets.length-1&&m===b);
      if((from&&cutDay<from)||(to&&cutDay>to)||(!slot&&!atEdge)||
        (slot&&((m-slot[0])%size||(m-slot[0])%block)))fail('拆分须位于所选日期、区块和主图分钟边界或早午盘之间');
      cut={day:cutDay,min:m};
    }
    const tickSpan=Number(raw.ticks??0),ib=Number(raw.ib??1);
    if(!limits(tickSpan,0,100000)||!limits(ib,1,8))fail('每行跳数应为 0–100000，初始平衡区块应为 1–8');
    return {period,from,to,cut,sets,tickSpan,ib,block,style:['both','blocks','letters'].includes(raw.style)?raw.style:'both',
      split:raw.each===true,guides:{poc:raw.poc!==false,high:raw.vah!==false,low:raw.val!==false,ib:raw.initial!==false}};
  }
  function periodKey(d,p){
    if(p==='day')return d;
    if(p==='month')return d.slice(0,7);
    if(p==='range')return '选定区间';
    const ms=Date.parse(d+'T00:00:00Z'),dow=(new Date(ms).getUTCDay()+6)%7;
    return new Date(ms-dow*86400000).toISOString().slice(0,10)+' 当周';
  }
  function eligible(min,size,[a,b],auction){
    return (size===1&&min===auction&&a===auction)||
      (min-size>=a&&min<=b&&(min-a)%size===0);
  }
  // Collect all loaded days in each visible period, even when its left edge is scrolled away.
  function periods(rows,limit,size,cutoff,cfg,venue,begin=0,end=rows.length,calendar=null){
    if(!Number.isFinite(cutoff))return [];
    const days=new Map(),auction=venue[0][0];
    for(let i=0,last=Math.min(limit,rows.length-1);i<=last;i++){
      const r=rows[i],ts=stamp(r?.date);
      if(!Number.isFinite(ts)||ts>cutoff)continue;
      const day=r.date.slice(0,10),min=ts%1440;
      if(calendar?.[day]===false||cfg.from&&day<cfg.from||cfg.to&&day>cfg.to||!venue.some(w=>eligible(min,size,w,auction)))continue;
      if(!days.has(day))days.set(day,[]);
      days.get(day).push({r,i,min});
    }
    const profiles=new Map();
    for(const [day,points] of [...days].sort((a,b)=>a[0].localeCompare(b[0]))){
      const local0=Date.parse(day+'T00:00:00Z')/60000,elapsed=cutoff-local0;
      const pk=periodKey(day,cfg.period);
      for(const [wi,window] of cfg.sets.entries()){
        const [a,b]=window;
        const cuts=(cfg.cut&&day===cfg.cut.day&&a<cfg.cut.min&&cfg.cut.min<b)?[[a,cfg.cut.min],[cfg.cut.min,b]]:[window];
        for(const [lo,hi] of cuts){
          if(elapsed<lo)continue;
          const segment=cfg.cut&&periodKey(cfg.cut.day,cfg.period)===pk?
            (day<cfg.cut.day||day===cfg.cut.day&&hi<=cfg.cut.min?' · 拆分前':' · 拆分后'):'';
          const label=pk+(cfg.split?' '+clockText(a)+'–'+clockText(b):'')+segment;
          if(!profiles.has(label))profiles.set(label,{label,first:Infinity,last:-1,members:[],days:new Set(),expected:0,
            observed:0,missing:false,duplicate:false,forming:false,calDays:[],baseKey:pk,segment,multi:cfg.period!=='day'});
          const g=profiles.get(label);g.days.add(day);
          // Never invent a second auction at a custom boundary or at the afternoon open.
          const selected=points.filter(q=>eligible(q.min,size,[lo,hi],auction)),seen=new Set(selected.map(q=>q.min));
          const expected=Math.max(0,Math.floor((Math.min(elapsed,hi)-lo)/size))+
            Number(size===1&&lo===auction&&seen.has(auction));
          g.expected+=expected;g.observed+=seen.size;g.missing||=seen.size!==expected;
          g.duplicate||=seen.size!==selected.length||selected.some((q,i)=>i&&q.min<selected[i-1].min);
          g.forming||=elapsed<hi;
          for(const q of selected){g.first=Math.min(g.first,q.i);g.last=Math.max(g.last,q.i);}
          g.members.push({day,lo,hi,rows:selected.map(q=>q.r)});
        }
      }
    }
    const visible=[...profiles.values()].filter(g=>g.last>=begin&&g.first<end&&g.last>=g.first);
    if(calendar){
      // Only explicitly confirmed open days already inside this replay may be missing.
      const lastDay=new Date(cutoff*60000).toISOString().slice(0,10);
      for(const [day,open] of Object.entries(calendar)){
        if(open!==true||!dayRE.test(day)||day>lastDay||cfg.from&&day<cfg.from||cfg.to&&day>cfg.to)continue;
        const key=periodKey(day,cfg.period);
        for(const g of visible){
          if(g.baseKey!==key||g.days.has(day))continue;
          if(cfg.cut&&(g.segment===' · 拆分前'&&day>cfg.cut.day||g.segment===' · 拆分后'&&day<cfg.cut.day))continue;
          if(day===lastDay && cutoff%1440<=cfg.sets[0][0])continue;
          g.calDays.push(day);g.missing=true;
        }
      }
    }
    return visible;
  }
  function grid(lo,hi,n,tickSpan,tick){
    if(tickSpan){
      if(!(Number.isFinite(tick)&&tick>0))fail('没有已核实的最小价格跳，不能按跳分行');
      const units=p=>{const v=p/tick,k=Math.round(v);if(!Number.isSafeInteger(k)||Math.abs(v-k)>1e-6)fail('样本价格不在该价格跳，不能按跳分行');return k;};
      const low=Math.floor(units(lo)/tickSpan),high=Math.floor(units(hi)/tickSpan),count=high-low+1;
      if(count>256)fail('固定跳数将超过 256 行，请增大每行跳数');
      const at=p=>Math.floor(units(p)/tickSpan)-low;
      const snap=p=>Number(p.toPrecision(13));
      const rows=Array.from({length:count},(_,i)=>{
        const a=(i+low)*tickSpan,last=a+tickSpan-1;
        return {low:snap((a-.5)*tick),high:snap((last+.5)*tick),min:snap(a*tick),max:snap(last*tick),
          center:snap((a+Math.floor((tickSpan-1)/2))*tick)};
      });
      return {rows,at};
    }
    const count=lo===hi?1:Math.max(8,Math.min(96,Math.round(n)||24)),step=(hi-lo)/count;
    return {rows:Array.from({length:count},(_,i)=>({low:lo+i*step,high:lo+(i+1)*step,
      min:lo+i*step,max:lo+(i+1)*step,center:lo+(i+.5)*step})),
      at:p=>step?Math.max(0,Math.min(count-1,Math.floor((p-lo)/step))):0};
  }
  function valueArea(levels,weights,area,isTpo){
    const total=weights.reduce((a,b)=>a+b,0);
    let peak=0;
    for(let i=1;i<weights.length;i++)
      if(weights[i]>weights[peak]+(isTpo?0:total*1e-12)||(isTpo&&weights[i]===weights[peak]&&Math.abs(i-(weights.length-1)/2)<Math.abs(peak-(weights.length-1)/2)))peak=i;
    let a=peak,b=peak,covered=weights[peak];
    while(covered<total*area/100&&(a||b<weights.length-1)){
      const below=weights[a-1]??-1,above=weights[b+1]??-1,useAbove=above>below||above===below&&b-peak<=peak-a;
      const added=useAbove?above:below;
      // OHLC volume uses the existing non-overshooting VP convention. TPO counts blocks to target.
      if(!isTpo&&covered+added>total*area/100+total*1e-12)break;
      if(useAbove)b++;else a--;covered+=added;
    }
    return {peak,first:a,last:b,covered,total,poc:levels[peak].center,val:levels[a].min,vah:levels[b].max};
  }
  function build(g,size,candidates,auction,cfg,tick,bins=24,area=70){
    if(g.duplicate)fail('成交时刻重复或倒序，无法核对该分布');
    let offset=0,zero=0,bad=0,count=0,low=Infinity,high=-Infinity,volume=0,ibLow=Infinity,ibHigh=-Infinity;
    const all=[],blocks=new Map(),sources=new Set();
    for(const m of g.members){
      let sample=m.rows.length&&globalThis.AplusSessionProfile.bestFiner(m.rows,size,candidates,auction);
      if(!sample)sample={rows:m.rows,size};
      if(cfg.block%sample.size)fail('TPO 区块须能由现有来源分钟完整组成；请选更细主周期');
      const blockCount=Math.ceil((m.hi-m.lo)/cfg.block);
      for(const r of sample.rows){
        const serial=stamp(r?.date),t=serial%1440;
        if(!Number.isFinite(serial)||r.date.slice(0,10)!==m.day||!eligible(t,sample.size,[m.lo,m.hi],auction))continue;
        if(r.volumePartial||![r.open,r.high,r.low,r.close,r.volume].every(Number.isFinite)||r.low<=0||
          r.open<r.low||r.open>r.high||r.close<r.low||r.close>r.high||r.volume<0){bad++;continue;}
        if(!r.volume){zero++;continue;}
        const block=offset+Math.max(0,Math.ceil((t-m.lo)/cfg.block)-1);
        const slot=block-offset,start=m.lo+slot*cfg.block;
        const bin=blocks.get(block)||{low:Infinity,high:-Infinity,day:m.day,start,end:Math.min(m.hi,start+cfg.block)};
        bin.low=Math.min(bin.low,r.low);bin.high=Math.max(bin.high,r.high);blocks.set(block,bin);
        low=Math.min(low,r.low);high=Math.max(high,r.high);
        if(block<cfg.ib&&!g.calDays?.some(d=>d<m.day)){ibLow=Math.min(ibLow,r.low);ibHigh=Math.max(ibHigh,r.high);}
        volume+=r.volume;count++;sources.add(sample.size);all.push([block,r]);
      }
      offset+=blockCount;
    }
    if(!count)return {empty:true,zero,bad,source:[],stats:null};
    const {rows,at}=grid(low,high,bins,cfg.tickSpan,tick),levels=rows.map(r=>({...r,blocks:new Set(),up:0,down:0}));
    for(const [block,r] of all){
      const side=r.close>=r.open?'up':'down',a=at(r.low),b=at(r.high);
      if(r.low===r.high){levels[a].blocks.add(block);levels[a][side]+=r.volume;continue;}
      for(let i=a;i<=b;i++){
        const v=levels[i];v.blocks.add(block);
        const overlap=Math.max(0,Math.min(v.high,r.high)-Math.max(v.low,r.low));
        v[side]+=r.volume*overlap/(r.high-r.low);
      }
    }
    for(const v of levels)v.total=v.up+v.down;
    const counts=levels.map(c=>c.blocks.size),vol=levels.map(c=>c.total),tpo=valueArea(levels,counts,area,true),vp=valueArea(levels,vol,area,false);
    let rotation=0,comparisons=0;
    for(const [k,v] of blocks){const prev=blocks.get(k-1);if(prev&&prev.day===v.day&&prev.end===v.start){rotation+=Math.sign(v.high-prev.high)+Math.sign(v.low-prev.low);comparisons++;}}
    const stats={low,high,range:high-low,vaRange:tpo.vah-tpo.val,volume,total:tpo.total,
      above:counts.slice(tpo.peak+1).reduce((a,b)=>a+b,0),below:counts.slice(0,tpo.peak).reduce((a,b)=>a+b,0),
      point:counts[tpo.peak],occupied:blocks.size,rotation:comparisons?rotation:null,comparisons,
      ibLow:Number.isFinite(ibLow)?ibLow:null,ibHigh:Number.isFinite(ibHigh)?ibHigh:null};
    return {empty:false,zero,bad,count,source:[...sources].sort((a,b)=>a-b),stats,
      tpo:{...tpo,levels,firstLow:ibLow,firstHigh:ibHigh},vp:{...vp,levels}};
  }
  // Mouse motion, zoom and repaint must not recompute up to 8,000 bars. Keep each
  // source's previous scalar values, not just references: delayed backfill can mutate a row in place.
  function calculationCache(){
    let old='',snapshots=[],groups=[],offset=0,results=new Map(),finer=[];
    const columns=['date','open','high','low','close','volume','volumePartial'];
    function same(data,copy){
      if(!copy||data.length*7!==copy.length)return false;
      for(let i=0;i<data.length;i++){
        const r=data[i],j=7*i;
        if(r.date!==copy[j]||r.open!==copy[j+1]||r.high!==copy[j+2]||r.low!==copy[j+3]||
          r.close!==copy[j+4]||r.volume!==copy[j+5]||r.volumePartial!==copy[j+6])return false;
      }
      return true;
    }
    return function(ctx){
      const {rows,history,series,latest,unit,size,asOf,cfg,sessions,area,bins,tick,calendar,identity,begin,end}=ctx;
      const inputs=[...new Set([rows,history?.[unit],history?.m1||series?.m1,history?.m5||series?.m5].filter(Array.isArray))];
      const key=JSON.stringify([identity,latest,unit,size,asOf,cfg,sessions,area,bins,tick,calendar]);
      if(old!==key||inputs.length!==snapshots.length||inputs.some((items,i)=>!same(items,snapshots[i]))){
        const start=stamp(rows[0]?.date);
        const prefix=(history?.[unit]||[]).filter(row=>stamp(row.date)<start);
        offset=prefix.length;
        const observed=offset?prefix.concat(rows):rows;
        groups=periods(observed,latest+offset,size,asOf,cfg,sessions,0,observed.length,calendar);
        finer=globalThis.AplusSessionProfile.sources(series,history,asOf);
        results=new Map();
        snapshots=inputs.map(items=>{const flat=new Array(items.length*7);for(let i=0;i<items.length;i++)for(let j=0;j<7;j++)flat[7*i+j]=items[i][columns[j]];return flat;});
        old=key;
      }
      return groups.filter(g=>g.last>=begin+offset&&g.first<end+offset).map(g=>{
        if(!results.has(g)){
          try{results.set(g,{value:build(g,size,finer,sessions[0][0],cfg,tick,bins,area)})}
          catch(e){results.set(g,{error:e.message})}
        }
        return {group:g,first:Math.max(0,g.first-offset),last:g.last-offset,...results.get(g)};
      });
    };
  }
  globalThis.AplusCustomProfiles={config,periods,build,clockText,calculationCache};
})();

/* The inspector is local to one chart document. Rebuilt by every chart render,
   including a symbol switch or blind replay; the model does not cache hidden data. */
(() => {
  const e=(name,text)=>{const node=document.createElement(name);if(text!=null)node.textContent=text;return node;};
  const format=n=>n==null||!Number.isFinite(n)?'—':new Intl.NumberFormat('zh-CN',{maximumFractionDigits:8}).format(n);
  let reports=[],problem='',receipt='';
  function identity(){
    if(typeof chartBoot==='undefined')return '';
    return JSON.stringify([chartBoot.identity,chartBoot.sessionToken,activeTimeframeUnit,
      typeof linkedReplayCutoff!=='undefined'?linkedReplayCutoff:null,
      typeof replayActive!=='undefined'&&replayActive?replayCutoffDate:null]);
  }
  function inspect(parent){
    parent.replaceChildren();parent.append(e('h4','当前可见分布 · 已载入分钟样本'));
    if(receipt!==identity()){parent.append(e('p','当前图格或回放时刻已切换，旧分布不可用。'));return;}
    if(problem){parent.append(e('p',problem));return;}
    if(!reports.length){parent.append(e('p','本次视图无可核对的分布。请选择有腾讯分钟数据的图格及已覆盖的日期。'));return;}
    const choose=e('select');choose.setAttribute('aria-label','选择分布查看统计');const detail=e('div');
    reports.forEach((r,i)=>choose.add(new Option(r.label,String(i))));
    const update=()=>{
      const r=reports[+choose.value];detail.replaceChildren();if(!r)return;
      const v=r.value;
      detail.append(e('p',r.note));
      if(!v?.stats)return;
      const s=v.stats,t=v.tpo,entries=[['最高 / 最低',format(s.high)+' / '+format(s.low)],['高低价差',s.range],
        ['TPO 价值区上 / 下沿',format(t.vah)+' / '+format(t.val)],['价值区间宽度',s.vaRange],['TPO POC',t.poc],
        ['成交量分布 POC',v.vp.poc],['已见成交量（同分钟行情单位）',s.volume],['实际有成交的区块',s.occupied],
        ['总 TPO 数',s.total],['POC 上 / 本行 / 下',format(s.above)+' / '+format(s.point)+' / '+format(s.below)],
        ['初始平衡高 / 低',format(s.ibHigh)+' / '+format(s.ibLow)],['初始平衡范围',s.ibHigh===null?null:s.ibHigh-s.ibLow],
        ['旋转系数（仅同日连续、有成交的区块）',s.rotation],['实际可比区块对',s.comparisons],
        ['观测到零量的分钟行',v.zero],['无可核对价量的分钟行',v.bad]];
      const table=e('table');table.dataset.profileSummary='';table.style.width='100%';
      for(const [label,n] of entries){const row=e('tr');row.append(e('th',label),e('td',typeof n==='string'?n:format(n)));table.append(row);}
      detail.append(table);
    };
    choose.value=String(reports.length-1);choose.onchange=()=>{if(receipt===identity())update();else inspect(parent);};parent.append(choose,detail);update();
  }
  function open(){
    const body=document.querySelector('#chartControlBody');body.replaceChildren();
    document.querySelector('#chartControlTitle').textContent='会话与 TPO：时段、拆合和统计';
    const basic=indicatorSettings.session_profile||{},raw=basic.advanced||{};
    const form=e('form');form.dataset.advancedProfiles='';
    const fields=[
      ['enabled','启用高级会话（未选择基本指标时自动显示 TPO）','check',false],
      ['period','合并方式','select','day',{day:'逐个交易日',week:'同一自然周',month:'同一自然月',range:'将选定日期范围合为一组'}],
      ['from','可选：区间起日（含）','date',''],['to','可选：区间止日（含）','date',''],
      ['custom','常规时段留空；自定义时段最多 5 个，例 09:45-11:00,13:15-14:30','text',''],
      ['each','各个交易时段分别成组（否则合计）','check',false],
      ['cutDay','可选：在此交易日拆开一份分布','date',''],['cutTime','拆分时刻（交易所北京时间、区块边界）','time',''],
      ['block','每个字母代表的分钟','select',String(basic.block||30),{'5':'5','10':'10','15':'15','30':'30','60':'60','120':'120','240':'240'}],
      ['ticks','每行价格跳数（0 按基本设置的分层行数；固定时最多 256 行）','number',0,[0,100000]],
      ['ib','初始平衡区块数','number',1,[1,8]],
      ['style','TPO 绘制','select','both',{both:'字母与色块',blocks:'只画色块',letters:'优先字母；太密退回色块'}],
      ['poc','标出 POC','check',true],['vah','标出价值区上沿','check',true],['val','标出价值区下沿','check',true],
      ['initial','显示初始平衡范围','check',true]
    ];
    for(const [key,title,kind,defaultValue,choices] of fields){
      const label=e('label',title);label.className='chart-style-setting';const input=e(kind==='select'?'select':'input');
      input.name=key;const value=raw[key]??defaultValue;
      if(kind==='select'){for(const [k,name] of Object.entries(choices))input.add(new Option(name,k));input.value=Object.hasOwn(choices,value)?value:defaultValue;}
      else if(kind==='check'){input.type='checkbox';input.checked=value===true;}
      else{input.type=kind;input.value=value;if(kind==='number'){[input.min,input.max]=choices;input.step='1';input.required=true;}if(kind==='text')input.maxLength=120;}
      label.append(input);form.append(label);
    }
    form.append(e('p','只接受当前交易所已有的数据。盘外、跨午休及越过主周期的自定义边界不会补造；合并多日不把无数据的日子当休市。按当前分钟区间估算价档量，而非逐笔成交方向。'));
    const msg=e('p');msg.setAttribute('role','status');const apply=e('button','应用并查看统计');apply.type='submit';
    const back=e('button','返回会话基本设置');back.type='button';back.onclick=()=>openSessionProfileSettings();
    const pane=e('section');pane.dataset.advancedStats='';
    form.append(msg,apply,back);body.append(form,pane);
    form.onsubmit=evt=>{
      evt.preventDefault();if(!form.reportValidity())return;
      const val=Object.fromEntries(fields.map(([k,,kind])=>{const f=form.elements[k];return [k,kind==='check'?f.checked:kind==='number'?f.valueAsNumber:f.value];}));
      const size=Number(/^m(1|5|15|30|60)$/.exec(activeTimeframeUnit)?.[1]);
      try{if(val.enabled){
        if(!/^腾讯/.test(chartBoot.live?.source||''))throw Error('需要带来源的 A 股腾讯分钟图，不使用示例或其他市场');
        AplusCustomProfiles.config(val,chartBoot.barClock?.sessions,size,Number(val.block));
        if(val.ticks&&!(Number.isFinite(chartBoot.priceStep)&&chartBoot.priceStep>0))throw Error('该品种无已核实的价格跳，请使用自动分层');
      }}catch(e){msg.textContent=e.message;return;}
      rememberObjects();indicatorSettings.session_profile={...basic,advanced:val};
      if(val.enabled&&!basic.tpo&&!basic.volume)indicatorSettings.session_profile.tpo=true;
      savePrototypeState();renderWorkspace();msg.textContent=val.enabled?'已应用到此图格。':'已恢复基础会话。';inspect(pane);
    };
    inspect(pane);openWorkspaceModal('chartControlModal');
  }
  function attach(body){
    const button=e('button','高级会话、TPO 拆分/合并与统计');button.type='button';button.dataset.openProfilePeriods='';
    button.className='remove-option';button.onclick=open;body.append(button);
  }
  globalThis.AplusProfileInspector={clear(){reports=[];problem='';receipt=identity()},error(s){problem=s},
    add(r){reports.push(r)},attach,open};
})();
