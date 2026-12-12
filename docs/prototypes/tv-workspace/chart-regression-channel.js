/* A user-selected, settled daily window. No future-date/price projection is read. */
(()=>{
  'use strict';
  const KIND='regressionTrend',fields=['close','open','high','low','hl2','hlc3','ohlc4'];
  const names={close:'收盘',open:'开盘',high:'最高',low:'最低',hl2:'高低均价',hlc3:'高低收均价',ohlc4:'开高低收均价'};
  const raw=new Set(['不复权','raw','none']),adjusted=new Set(['前复权','后复权','qfq','hfq']);
  const own=o=>o?.type===KIND;
  function cn(value){
    if(typeof value!=='string')return NaN;
    const ds=value.slice(0,10),d=Date.parse(ds+'T00:00:00Z');if(!Number.isFinite(d)||new Date(d).toISOString().slice(0,10)!==ds)return NaN;
    if(/^\d{4}-\d\d-\d\d$/.test(value))return Date.parse(value+'T15:00:00+08:00');
    const z=value.replace(' ','T');
    if(!/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?$/i.test(z))return NaN;
    return Date.parse(z+(/Z$|[+-]\d\d:\d\d$/.test(z)?'':'+08:00'));
  }
  const dayOf=value=>new Date(cn(value)+8*3600000).toISOString().slice(0,10);
  const safeTag=t=>t&&typeof t.id==='string'&&t.id&&/^[a-f\d]{64}$/.test(t.sha256)&&Number.isFinite(cn(t.created))&&Number.isFinite(cn(t.end))?
    {id:t.id,sha256:t.sha256,end:t.end,created:t.created}:null;
  const tagKey=t=>t?[t.id,t.sha256,t.end,t.created].join('|'):'';
  const hint='需要普通线性价格轴上的沪深 A 股日线。请选择 3～512 根连续、已收盘且有成交的交易日柱。';
  function scope(){
    const blind=Boolean(replayActive||linkedReplayCutoff),last=Math.min(replayIndex,bars.length-1);
    const at=blind?(linkedReplayCutoff||replayCutoffDate||bars[last]?.date):null;
    const limit=blind?cn(at):Date.now(),basis=chartBoot.adjustment,source=chartBoot.source,id=chartBoot.identity;
    const tag=adjusted.has(basis)?safeTag(chartBoot.regressionRecord):null;
    const key=JSON.stringify([id,activeTimeframeUnit,basis,source,tagKey(tag),blind?at:null,indicatorSettings.price_scale||'linear',
      replayPlaying,document.body.classList.contains('linked-replay-pending'),indicatorSettings.chart_type]);
    let error=(!chartBoot.production||chartBoot.externalMarket||activeTimeframeUnit!=='daily'||
      !/^(?:sh\.(?:60[0-9]|68[89])|sz\.(?:00[0-9]|30[01]))\d{3}$/i.test(chartBoot.symbol||'')||
      !source||source==='unknown'||!id||last<0||!Number.isFinite(limit)||(!raw.has(basis)&&!adjusted.has(basis))||
      (indicatorSettings.price_scale||'linear')!=='linear'||window.aplusPriceMovementCanvas?.()||
      document.body.classList.contains('linked-replay-pending'))?hint:'';
    if(!error&&adjusted.has(basis)&&(!tag||Math.max(cn(tag.end),cn(tag.created))>limit))
      error='复权回归需要当前确认时点之前、可核验的登记快照；不使用事后调整的行情。';
    return {ok:!error,error,key,id,symbol:chartBoot.symbol,basis,source,tag,rows:bars,last,limit,at,blind};
  }
  function exact(rows,last,stamp){
    let l=0,h=last;
    while(l<=h){const m=(l+h)>>1,day=rows[m]?.date;if(day===stamp)return m;if(day<stamp)l=m+1;else h=m-1;}
    return -1;
  }
  function windowAt(s,from,to,field){
    if(!s.ok)return {error:s.error};
    if(!fields.includes(field)||!Number.isFinite(cn(from))||!Number.isFinite(cn(to))||from>=to)return {error:'起止日期或价格源无效。'};
    if(cn(to)>s.limit)return {error:'右端超出已收盘时点。'};
    const i=exact(s.rows,s.last,from),j=exact(s.rows,s.last,to);
    if(i<0||j<=i||j-i<2||j-i>=512)return {error:'找不到精确锚点，或区间不在 3～512 根内。'};
    const samples=[];
    for(let n=i;n<=j;n++){
      const r=s.rows[n],v=[r?.open,r?.high,r?.low,r?.close,r?.volume];
      if(!r||r.forming||r.partial||r.volumePartial||r.confirmed===false||!v.every(x=>Number.isFinite(x)&&x>0)||
        r.high<Math.max(r.open,r.close,r.low)||r.low>Math.min(r.open,r.close,r.high)||
        !/^\d{4}-\d\d-\d\d$/.test(r.date)||r.date<from||r.date>to||(n>i&&s.rows[n-1].date>=r.date))return {error:'区间存在未收盘、无成交、部分或无效的行情。'};
      samples.push([r.date,...v]);
    }
    const req={identity:s.id,symbol:s.symbol,source:s.source,basis:s.basis,record:s.tag,unit:'daily',field,first:from,last:to,cutoff:s.at,rows:samples};
    // Exact source rows stay only in volatile memory. The saved drawing stores
    // their SHA-256, not an exportable copy of market history.
    const key=JSON.stringify([s.id,tagKey(s.tag),field,samples]);
    return {key,req,i,j};
  }
  const cache=new Map();let paintFrame=0,perObject=new WeakMap();
  function wake(){
    if(paintFrame)return;
    paintFrame=requestAnimationFrame(()=>{paintFrame=0;if(typeof renderWorkspace==='function'){renderWorkspace('overlay');updateObjectTree();}});
  }
  function fit(w,s){
    if(w.error)return {state:'bad',error:w.error};
    let item=cache.get(w.key);if(item)return item;
    const api=window.pywebview?.api;
    if(!api?.fit_regression_channel)return {state:'wait',error:'等待本机回归与交易日历接口。'};
    item={state:'wait',error:'正在核验交易日与行情…'};cache.set(w.key,item);
    // Small FIFO of bounded, pane-local samples. No disk or browser storage.
    if(cache.size>24)cache.delete(cache.keys().next().value);
    item.promise=Promise.resolve().then(()=>api.fit_regression_channel(w.req,chartBoot.sessionToken)).then(reply=>{
      if(!reply?.ok||!reply.fit){item.state='bad';item.error=String(reply?.message||'本机未能确认这个区间。');}
      else{item.state='ready';item.fit=reply.fit;}
    },()=>{item.state='bad';item.error='本机回归校验失败；可关闭后重开图格。';}).finally(wake);
    return item;
  }
  function reachable(o,s){
    if(!own(o)||!s.ok)return false;
    const g=o.regression;if(!g||g.unit!=='daily'||g.symbol!==s.symbol||g.source!==s.source||g.basis!==s.basis)return false;
    if(!(cn(g.born)<=s.limit)||!(cn(g.edited||g.born)<=s.limit)||!(cn(o.b?.date)<=s.limit))return false;
    return true;
  }
  let pass=null;
  function beginPaint(){
    if(!userObjects.some(own)){pass=null;return;}
    const current={states:new WeakMap()};pass=current;
    queueMicrotask(()=>{if(pass===current)pass=null;});
  }
  function status(o,s=scope()){
    const hit=pass?.states.get(o);
    if(hit&&hit.key===s.key&&hit.last===s.last&&hit.g===o.regression&&hit.a===o.a&&hit.b===o.b)return hit.status;
    const result=uncachedStatus(o,s);
    if(pass)pass.states.set(o,{key:s.key,last:s.last,g:o.regression,a:o.a,b:o.b,status:result});
    return result;
  }
  function uncachedStatus(o,s){
    if(!reachable(o,s))return {state:'hidden'};
    const g=o.regression;
    if(adjusted.has(g.basis)&&tagKey(safeTag(g.record))!==tagKey(s.tag))return {state:'changed',error:'复权行情快照已变；需手动重新拟合。'};
    const w=windowAt(s,o.a.date,o.b.date,g.field),old=perObject.get(o);
    const item=w.key&&old?.key===w.key?old.item:fit(w,s);
    // Many historical drawings may share a pane: bounded FIFO eviction for a
    // new request must not force every earlier verified drawing to refit again.
    if(w.key&&item.promise)perObject.set(o,{key:w.key,item});
    if(item.state!=='ready')return {...item,w};
    if(item.fit.hash!==g.hash||item.fit.count!==g.count)return {state:'changed',error:'所选区间内的行情已修订；原通道不再显示。',w};
    return {state:'ready',fit:item.fit,w};
  }
  const clock=s=>s.blind?s.at:new Date().toISOString();
  const prefs={field:'close',upper:2,lower:2,showUpper:true,showLower:true,showR:true,extend:false,fill:true};
  let draft=null,generation=0,drag=null,dlg=null,treeMark='',pendingApply=new Map(),guardKey='';
  function begin(){generation++;draft=null;drag=null;}
  function track(s){
    if(guardKey&&s.key!==guardKey){begin();pendingApply.clear();}
    guardKey=s.key;
  }
  function changedSource(){begin();pendingApply.clear();cache.clear();perObject=new WeakMap();pass=null;}
  function samplePoint(point,s){
    const n=Math.round(point.index);if(!Number.isInteger(n)||n<0||n>s.last)return null;
    const r=s.rows[n];if(!r||r.forming||r.partial||r.volumePartial||r.confirmed===false||!(cn(r.date)<=s.limit)||!(r.volume>0))return null;
    return {date:r.date,index:n};
  }
  async function resolved(w,s){
    const item=fit(w,s);if(item.promise)await item.promise;
    if(item.state!=='ready')throw Error(item.error||'当前行情尚未就绪');return item.fit;
  }
  const points=(w,f)=>[{index:w.i,date:f.first,value:f.left},{index:w.j,date:f.last,value:f.right}];
  const options=o=>Object.fromEntries(Object.keys(prefs).map(k=>[k,o.regression[k]]));
  function sourceMatches(w,s,field){return w.key===windowAt(s,w.req.first,w.req.last,field).key;}
  async function pick(point){
    const s=scope();track(s);const p=s.ok?samplePoint(point,s):null;if(!s.ok||!p||replayPlaying){showToast(s.error||'请暂停并点实际已收盘、有成交的日柱。');return;}
    if(!draft||draft.s!==s.key){draft={s:s.key,date:p.date,index:p.index};generation++;showToast('请点第二端：按区间内全部已确认交易日计算。');renderWorkspace('overlay');return;}
    const [l,r]=[draft.date,p.date].sort(),key=++generation,w=windowAt(s,l,r,'close');
    try{
      const f=await resolved(w,s),now=scope();if(key!==generation||activeDrawingTool!==KIND||s.key!==now.key||replayPlaying||!sourceMatches(w,now,'close'))return;
      const [a,b]=points(w,f),born=clock(now);
      const o={id:'reg-'+crypto.randomUUID(),type:KIND,name:'回归趋势通道',a,b,priceBasis:s.basis,color:'#52beb2',width:2,visible:true,
        createdAtIndex:s.last,createdAtDate:dayOf(born),regression:{...prefs,unit:'daily',version:1,
          symbol:s.symbol,source:s.source,basis:s.basis,record:s.tag,count:f.count,hash:f.hash,born}};
      Object.assign(o, window.AplusDrawingStyles?.forTool(KIND));
      rememberObjects();userObjects.push(o);draft=null;exitDrawingMode();savePrototypeState();updateObjectTree();selectObject(o.id,point.x,point.y);renderWorkspace('overlay');
      showToast('回归通道已保存：'+f.count+' 根确认日柱。');
    }catch(err){if(key===generation)showToast('未保存：'+err.message);}
  }
  function geometry(f,w,g,range){
    const end=g.extend?Math.max(w.j,range):w.j;
    const m=f.left+f.slope*(end-w.i),u=f.sigma*g.upper,d=f.sigma*g.lower;
    return {left:w.i,right:end,base:[f.left,m],up:[f.left+u,m+u],down:[f.left-d,m-d]};
  }
  function paint(ctx,v,o,selected){
    const st=status(o);if(st.state!=='ready')return;
    const {fit:f,w}=st,g=o.regression,right=v.width-v.right;
    const end=Math.floor((right-v.xGlobal(w.i))/v.candleWidth)+w.i+1,z=geometry(f,w,g,end);
    const x0=v.xGlobal(z.left),x1=v.xGlobal(z.right),xy=(ys)=>[x0,v.y(ys[0]),x1,v.y(ys[1])];
    const base=xy(z.base),up=xy(z.up),dn=xy(z.down);
    ctx.save();ctx.strokeStyle=o.color||'#52beb2';ctx.fillStyle=ctx.strokeStyle;ctx.lineWidth=o.width||2;
    ctx.globalAlpha *= o.strokeAlpha ?? o.alpha ?? 1;
    if(g.fill&&g.showUpper&&g.showLower){ctx.save();ctx.globalAlpha*=.085;ctx.beginPath();ctx.moveTo(up[0],up[1]);ctx.lineTo(up[2],up[3]);ctx.lineTo(dn[2],dn[3]);ctx.lineTo(dn[0],dn[1]);ctx.closePath();ctx.fill();ctx.restore();}
    const line=(q,dash)=>{if(!q.every(Number.isFinite))return;ctx.setLineDash(dash);ctx.beginPath();ctx.moveTo(q[0],q[1]);ctx.lineTo(q[2],q[3]);ctx.stroke();registerSegment(o.id,...q);};
    line(base,[]);if(g.showUpper)line(up,[5,3]);if(g.showLower)line(dn,[5,3]);
    if(g.showR&&x0<=right){ctx.font='11px Segoe UI,sans-serif';ctx.fillText('|R| '+(f.r==null?'未定义':Math.abs(f.r).toFixed(3))+' · '+f.count+'柱',Math.max(v.left+3,x0+3),Math.max(v.top+13,Math.min(v.top+v.plotHeight-3,base[1]-5)));}
    if(selected)drawSelectionHandles(ctx,o,v.xGlobal(w.i),v.y(f.left),v.xGlobal(w.j),v.y(f.right));
    ctx.restore();
  }
  function validOpt(v){return fields.includes(v.field)&&[v.upper,v.lower].every(n=>Number.isFinite(n)&&n>=0&&n<=10)&&
    ['showUpper','showLower','showR','extend','fill'].every(k=>typeof v[k]==='boolean');}
  function unchanged(ref,saved){
    return userObjects.find(x=>x.id===ref.id)===ref&&JSON.stringify([ref.a?.date,ref.b?.date,ref.regression,ref.color,ref.width])===saved;
  }
  const fingerprint=o=>JSON.stringify([o.a?.date,o.b?.date,o.regression,o.color,o.width]);
  async function refit(o,from,to,opt,consent,appearance){
    const s=scope(),saved=fingerprint(o),ticket=Symbol();track(s);
    if(!reachable(o,s)||replayPlaying||o.locked||indicatorSettings.lock_drawings)throw Error('请先解锁并返回原日线图格和有效回放时点。');
    if(!validOpt(opt)||from>=to)throw Error('价格源、锚点次序或标准差倍数（0～10）无效。');
    pendingApply.set(o.id,ticket);
    try{
      // Inspect the old interval independently; changing a date/field must
      // not silently consent to a provider's revision of the original data.
      const oldW=windowAt(s,o.a.date,o.b.date,o.regression.field),old=fit(oldW,s);if(old.promise)await old.promise;
      const original=status(o,s);if(original.state!=='ready'&&!consent)throw Error('原区间已修订或不可用。请核对后勾选「按当前数据重新拟合」。');
      const w=windowAt(s,from,to,opt.field);if(consent&&w.key&&cache.get(w.key)?.state==='bad')cache.delete(w.key);
      const f=await resolved(w,s),now=scope();
      if(pendingApply.get(o.id)!==ticket||!unchanged(o,saved)||s.key!==now.key||replayPlaying||!sourceMatches(w,now,opt.field)||
        (!consent&&status(o,now).state!=='ready')||o.locked||indicatorSettings.lock_drawings)throw Error('期间图格、行情或标注已变；没有覆盖新的状态。');
      const [a,b]=points(w,f),edit=clock(now);rememberObjects();o.a=a;o.b=b;
      o.regression={...o.regression,...opt,record:now.tag,count:f.count,hash:f.hash,edited:edit};
      if (appearance) {
        const previous = {...o};
        Object.assign(o, appearance);
        window.AplusDrawingStyles?.remember(o, previous);
      }
      savePrototypeState();updateObjectTree();renderWorkspace('overlay');return f;
    }finally{if(pendingApply.get(o.id)===ticket)pendingApply.delete(o.id);}
  }
  function settings(o){
    const s=scope();if(!reachable(o,s)||replayPlaying){showToast('请回到可见、已暂停的原图格后再编辑。');return;}
    if(o.locked||indicatorSettings.lock_drawings){showToast('请先解锁该通道。');return;}
    if(dlg)dlg.close();const box=document.createElement('dialog');
    box.className='reg-channel-dialog';box.dataset.regressionDialog=o.id;box.dataset.key=s.key;box.setAttribute('aria-label','回归趋势通道设置');dlg=box;
    const el=(tag,parent,text)=>{const x=document.createElement(tag);if(text!==undefined)x.textContent=text;parent.append(x);return x;};
    const input=(title,type,value,key)=>{const l=el('label',box,title+' '),x=el('input',l);x.type=type;x.dataset.field=key;
      if(type==='checkbox')x.checked=value;else x.value=value;return x;};
    const g=o.regression,st=status(o,s);el('h3',box,'回归趋势通道');const info=el('p',box);
    info.textContent=st.state==='ready'?'样本 '+st.fit.count+' 柱；斜率 '+Number(st.fit.slope.toPrecision(7))+' / 柱；残差 σ '+Number(st.fit.sigma.toPrecision(7))+
      '；Pearson r '+(st.fit.r==null?'未定义（价格恒定）':st.fit.r.toFixed(5)):st.error||'原通道等待核验。';
    const first=input('左端交易日','text',o.a.date,'first'),last=input('右端交易日','text',o.b.date,'last');
    const label=el('label',box,'价格源 '),source=el('select',label);source.dataset.field='source';
    for(const k of fields){const option=el('option',source,names[k]);option.value=k;}source.value=g.field;
    const upper=input('上轨：标准差倍数','number',g.upper,'upper'),lower=input('下轨：标准差倍数','number',g.lower,'lower');
    for(const x of [upper,lower]){x.min='0';x.max='10';x.step='any';}
    const toggles={};for(const [k,label] of [['showUpper','上轨'],['showLower','下轨'],['fill','填色'],['showR','显示 |R|'],['extend','向右延长（只投影几何，不读未来行情）']])
      toggles[k]=input(label,'checkbox',g[k],k);
    const color=input('通道颜色','color',o.color,'color'),width=input('线宽','number',o.width,'width');width.min='1';width.max='8';width.step='1';
    const confirm=input('已核对，按当前数据重新拟合已修订区间','checkbox',false,'refit');
    const warn=el('p',box);warn.setAttribute('role','alert');const row=el('footer',box),cancel=el('button',row,'取消'),go=el('button',row,'保存');go.dataset.regSave='1';
    cancel.type=go.type='button';cancel.onclick=()=>{pendingApply.delete(o.id);box.close();};
    go.onclick=async()=>{
      const w=Number(width.value),fields={field:source.value,upper:upper.value===''?NaN:Number(upper.value),lower:lower.value===''?NaN:Number(lower.value)};
      for(const k in toggles)fields[k]=toggles[k].checked;
      if(!Number.isInteger(w)||w<1||w>8||!/^#[a-f\d]{6}$/i.test(color.value)){warn.textContent='线宽须为 1～8，颜色须有效。';return;}
      if(scope().key!==s.key){warn.textContent='图格或回放时点已变。';return;}
      go.disabled=true;
      try{const f=await refit(o,first.value.trim(),last.value.trim(),fields,confirm.checked,{color:color.value,width:w});
        if(dlg===box)box.close();showToast('已保存，样本 '+f.count+' 根。');}
      catch(err){warn.textContent=err.message;}finally{go.disabled=false;}
    };
    box.addEventListener('close',()=>{pendingApply.delete(o.id);if(dlg===box)dlg=null;box.remove();},{once:true});
    document.body.append(box);box.showModal();
  }
  function paintPreview(ctx,v){
    if(!drag&&(!draft||activeDrawingTool!==KIND))return;
    const s=scope();
    if(activeDrawingTool===KIND&&draft&&draft.s===s.key){
      const px=v.xGlobal(draft.index);ctx.save();ctx.strokeStyle='#55bbab';ctx.setLineDash([4,4]);ctx.beginPath();ctx.moveTo(px,v.top);ctx.lineTo(px,v.top+v.plotHeight);ctx.stroke();ctx.restore();
    }
    if(drag&&drag.key===s.key){
      ctx.save();ctx.strokeStyle='#71cfbd';ctx.fillStyle='#71cfbd';ctx.setLineDash([2,3]);ctx.font='11px Segoe UI,sans-serif';
      for(const i of [drag.i,drag.j]){const x=v.xGlobal(i);ctx.beginPath();ctx.moveTo(x,v.top);ctx.lineTo(x,v.top+v.plotHeight);ctx.stroke();}
      ctx.fillText('松开后核验并拟合',v.left+6,v.top+14);ctx.restore();
    }
  }
  function dragCandidate(g,point){
    const o=userObjects.find(x=>x.id===g.objectId),s=scope();if(!o||!reachable(o,s)||o.locked||replayPlaying)return null;
    const a=exact(s.rows,s.last,o.a.date),b=exact(s.rows,s.last,o.b.date);if(a<0||b<a)return null;
    const n=Math.round(point.index),delta=Math.round(point.index-g.start.index);
    const i=g.handle==='a'?n:g.handle==='b'?a:a+delta,j=g.handle==='b'?n:g.handle==='a'?b:b+delta;
    if(i<0||i>=j||j>s.last||j-i<2||j-i>=512)return null;
    const p=samplePoint({index:i},s),q=samplePoint({index:j},s);if(!p||!q)return null;
    return {o,i,j,key:s.key,first:p.date,last:q.date};
  }
  function captured(event,release){
    if(typeof gesture==='undefined'||!gesture||!own(gesture.original)||gesture.regPointer!==event.pointerId)return;
    event.preventDefault();event.stopImmediatePropagation();const g=gesture;
    if(event.type==='pointercancel'){drag=null;gesture=null;renderWorkspace('overlay');return;}
    g.moved ||= Math.abs(event.clientX-g.startX)+Math.abs(event.clientY-g.startY)>4;
    if(!g.moved){if(release)gesture=null;return;}
    const candidate=dragCandidate(g,eventPoint(event));drag=candidate;
    if(!release){scheduleWorkspaceRender('overlay');return;}
    gesture=null;drag=null;renderWorkspace('overlay');
    if(!candidate){showToast('未移动：两端须在当前确认范围内，并保留至少三根日柱。');return;}
    const {o,first,last}=candidate;if(first===o.a.date&&last===o.b.date)return;
    refit(o,first,last,options(o),false).then(()=>showToast('已按新锚点重新拟合。'),err=>showToast('未移动：'+err.message));
  }
  function decorate(tree){
    if(!tree)return;const objects=userObjects.filter(own);if(!objects.length)return;
    const items=new Map(objects.map(o=>[o.id,o])),s=scope();
    tree.querySelectorAll('[data-object-id]').forEach(row=>{
      const o=items.get(row.dataset.objectId);if(!o)return;
      const st=status(o,s);
      if(st.state==='hidden'){row.remove();return;}
      if(st.state==='ready')return;
      const label=document.createElement('small');label.textContent=st.state==='wait'?'区间核验中':(st.error||'区间尚不可用');
      row.append(label);
      if(st.state==='changed'||st.state==='bad'){const b=document.createElement('button');b.type='button';b.textContent='重新拟合';b.dataset.regRefit='1';
        b.onclick=e=>{e.stopPropagation();e.preventDefault();settings(o);};row.append(b);}
    });
  }
  function sync(){
    const list=userObjects.filter(own);if(!list.length&&!dlg&&!draft&&!pendingApply.size){treeMark='';guardKey='';return;}
    const s=scope();track(s);const hidden=list.filter(o=>!reachable(o,s)).map(o=>o.id);
    if(dlg&&(dlg.dataset.key!==s.key||!list.some(o=>o.id===dlg.dataset.regressionDialog&&reachable(o,s))))dlg.close();
    const key=JSON.stringify([s.key,hidden,list.map(o=>[o.id,status(o,s).state])]);if(key===treeMark)return;treeMark=key;
    if(hidden.includes(selectedId))selectObject(null);updateObjectTree();
  }
  function absent(objects){const studies=objects.filter(own);if(!studies.length)return [];const s=scope();return studies.filter(o=>!reachable(o,s));}
  const api={KIND,hint,own,scope,exact,windowAt,geometry,reachable,status,beginPaint,begin,changedSource,pick,paint,paintPreview,settings,decorate,sync,absent,refit};
  window.AplusRegression=api;
  document.addEventListener('DOMContentLoaded',()=>{
    document.addEventListener('pointerdown',event=>{
      if(event.target===canvas&&gesture&&own(gesture.original))gesture.regPointer=event.pointerId;
    });
    for(const [name,end] of [['pointermove',false],['pointerup',true],['pointercancel',true]])document.addEventListener(name,e=>captured(e,end),true);
    new MutationObserver(()=>{if(typeof userObjects!=='undefined')sync();}).observe(document.body,{attributes:true,attributeFilter:['class']});
  });
  window.addEventListener('pywebviewready',wake);
})();
