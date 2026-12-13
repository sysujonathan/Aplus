/* Three manually chosen, already observed daily pivots; no signal generation. */
(() => {
  'use strict';
  const labels={pitchfork:'安德鲁斯干草叉（标准）',schiffPitchfork:'希夫干草叉 Schiff（纵向折半）',modifiedSchiffPitchfork:'改良希夫干草叉 Modified Schiff（双轴折半）'};
  const isTool=k=>Object.hasOwn(labels,k);
  const K=['a','b','c'];
  const mid=(a,b)=>a/2+b/2;
  const hint='请使用已确认的沪深 A 股日线，依次点击三个从左到右的锚点。';
  // Bar ordinals and prices; only a logarithmic display transforms price before construction.
  // The three rays emerge from different x coordinates but share one slope.
  function geometry(k,[a,b,c],log=false){
    if(!isTool(k)||![a,b,c].every(p=>Number.isInteger(p?.index)&&Number.isFinite(p.value)&&p.value>0)||
        !(a.index<b.index&&b.index<c.index))return null;
    const point=p=>({x:p.index,y:log?Math.log(p.value):p.value});
    const [A,B,C]=[a,b,c].map(point),M={x:mid(B.x,C.x),y:mid(B.y,C.y)};
    const O={x:k==='modifiedSchiffPitchfork'?mid(A.x,B.x):A.x,y:k==='pitchfork'?A.y:mid(A.y,B.y)};
    const slope=(M.y-O.y)/(M.x-O.x);
    if(!Number.isFinite(slope))return null;
    const spread=B.y-(O.y+slope*(B.x-O.x));
    if(!Number.isFinite(spread)||Math.abs(spread)<=Number.EPSILON*Math.max(1,Math.abs(B.y),Math.abs(C.y))*16)return null;
    const ray=t=>t===0?O:{x:M.x+t*(B.x-M.x),y:M.y+t*(B.y-M.y)};
    return {O,M,slope,ray};
  }
  function dayClose(d){
    if(typeof d!=='string'||!/^\d{4}-\d\d-\d\d$/.test(d))return NaN;
    const n=Date.parse(d+'T15:00:00+08:00');
    return Number.isFinite(n)&&new Date(n).toISOString().slice(0,10)===d?n:NaN;
  }
  function cutoff(s){
    if(typeof s!=='string')return NaN;
    if(s.length===10)return dayClose(s);
    if(!/^\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?$/.test(s))return NaN;
    return Date.parse(s.replace(' ','T')+(/Z$|[+-]\d\d:\d\d$/.test(s)?'':'+08:00'));
  }
  function scope(){
    const blind=Boolean(replayActive||linkedReplayCutoff), limit=blind?cutoff(linkedReplayCutoff||replayCutoffDate||bars[replayIndex]?.date):Date.now();
    const unit=activeTimeframeUnit, basis=chartBoot.adjustment, dataset=chartBoot.basisDataset||null;
    const ok=chartBoot.production===true&&!chartBoot.externalMarket&&unit==='daily'&&!window.aplusPriceMovementCanvas?.()&&
      !document.body.classList.contains('linked-replay-pending')&&typeof chartBoot.identity==='string'&&!!chartBoot.identity&&
      /^(?:sh\.(?:60\d|68[89])|sz\.(?:00\d|30[01]))\d{3}$/i.test(chartBoot.symbol||'')&&
      typeof chartBoot.source==='string'&&!!chartBoot.source.trim()&&chartBoot.source!=='unknown'&&
      (['不复权','raw','none'].includes(basis)||(['前复权','后复权','qfq','hfq'].includes(basis)&&!!dataset))&&Number.isFinite(limit);
    return {ok,blind,limit,log:typeof canvas!=='undefined'&&!!canvas._view?.logarithmic,last:Math.min(replayIndex,bars.length-1),rows:bars,identity:chartBoot.identity,source:chartBoot.source,basis,dataset};
  }
  function pointAt(i,value,s){
    if(!s.ok||!Number.isInteger(i)||i<0||i>s.last||!Number.isFinite(value)||value<=0)return null;
    const r=s.rows[i],end=dayClose(r?.date);
    if(!Number.isFinite(end)||end>s.limit||r.forming||r.partial||r.confirmed===false)return null;
    // A stale, unconfirmed last bar is not proof of completion, even after 15:00.
    if(r.confirmed!==true && !(i<s.last&&dayClose(s.rows[i+1]?.date)>end&&dayClose(s.rows[i+1]?.date)<=s.limit))return null;
    return {index:i,value,date:r.date};
  }
  const span=ps=>[ps[1].index-ps[0].index,ps[2].index-ps[1].index];
  function available(o,s){
    if(o.type!=='pitchfork')return true;
    s=s||scope();
    if(!s.ok||!isTool(o.forkVariant)||o.forkIdentity!==s.identity||o.forkSource!==s.source||
       o.priceBasis!==s.basis||(o.priceDataset||null)!==s.dataset||!Array.isArray(o.forkSpan))return false;
    if(s.blind&&(!(cutoff(o.createdAtDate)<=s.limit)||!(cutoff(o.forkEditedAt)<=s.limit)))return false;
    const ps=K.map(k=>o[k]);
    return ps.every(p=>p&&pointAt(p.index,p.value,s)?.date===p.date)&&span(ps).every((x,i)=>x===o.forkSpan[i])&&!!geometry(o.forkVariant,ps)&&(!s.log||!!geometry(o.forkVariant,ps,true));
  }
  const now=s=>s.blind?new Date(s.limit).toISOString():new Date().toISOString();
  function stamp(o,s){const t=now(s);if(!o.forkEditedAt||cutoff(t)>cutoff(o.forkEditedAt))o.forkEditedAt=t;}
  let draftKey=null;
  function key(s){return JSON.stringify([activeDrawingTool,s.identity,s.source,s.basis,s.dataset,s.blind?s.limit:null]);}
  function pick(p,screen){
    const s=scope(),k=activeDrawingTool;
    if(!s.ok||replayPlaying){showToast(hint);return;}
    if(draftKey!==key(s)){draftAnchor=null;draftPoints=[];draftKey=key(s);}
    const v=pointAt(p.index,p.value,s);
    if(!v||(draftPoints.length&&v.index<=draftPoints.at(-1).index)){showToast(hint);return;}
    if(draftPoints.length<2){draftPoints.push(v);draftAnchor=draftPoints[0];draftCursor=v;
      showToast(draftPoints.length===1?'点击第二个锚点 B':'点击第三个锚点 C');renderWorkspace('overlay');return;}
    const ps=[...draftPoints,v];
    if(!geometry(k,ps)||(s.log&&!geometry(k,ps,true))){showToast('三个锚点不能形成零宽度分叉线');return;}
    const o={id:crypto.randomUUID(),type:'pitchfork',name:labels[k],forkVariant:k,a:ps[0],b:ps[1],c:ps[2],
      forkSpan:span(ps),forkIdentity:s.identity,forkSource:s.source,priceBasis:s.basis,priceDataset:s.dataset,
      createdAtDate:new Date(Date.parse(now(s))+8*3600000).toISOString().slice(0,10),createdAtIndex:s.last,forkEditedAt:now(s),visible:true,color:'#29b8b3',width:2,dash:'solid',alpha:1};
    Object.assign(o, globalThis.window?.AplusDrawingStyles?.forTool(k));
    rememberObjects();userObjects.push(o);draftKey=null;
    exitDrawingMode();savePrototypeState();updateObjectTree();selectObject(o.id,screen.x,screen.y);renderWorkspace('overlay');
  }
  function paint(ctx,v,o,draft=false){
    const s=scope(),points=K.map(k=>o[k]), log=!!v.logarithmic;
    const g=geometry(o.forkVariant,points,log);if(!g||(!draft&&!available(o,s)))return;
    const xEnd=v.begin+(v.width-v.right-v.xGlobal(v.begin))/v.candleWidth,xLeft=v.begin+(v.left-v.xGlobal(v.begin))/v.candleWidth;
    const px=q=>{const price=log?Math.exp(q):q;return Number.isFinite(price)?v.y(price):NaN;};
    ctx.save();ctx.strokeStyle=o.color||'#29b8b3';ctx.lineWidth=o.width||2;ctx.globalAlpha=draft ? .6 : (o.strokeAlpha??o.alpha??1);ctx.setLineDash(dashPattern(o.dash));
    for(const t of (o.forkInner?[0,1,-1,.5,-.5]:[0,1,-1])){
      const anchor=g.ray(t),left=o.forkBack?xLeft:Math.max(xLeft,anchor.x);
      if(left>=xEnd)continue;
      const xy=[v.xGlobal(left),px(anchor.y+(left-anchor.x)*g.slope),v.xGlobal(xEnd),px(anchor.y+(xEnd-anchor.x)*g.slope)];
      if(!xy.every(Number.isFinite))continue;
      ctx.beginPath();ctx.moveTo(xy[0],xy[1]);ctx.lineTo(xy[2],xy[3]);ctx.stroke();
      if(!draft)registerSegment(o.id,...xy);
    }
    // Pivot A is not necessarily the origin for a shifted median. Preserve an
    // editable hit target at each original pivot even when its ray starts elsewhere.
    ctx.setLineDash([3,4]);ctx.lineWidth=1;ctx.beginPath();
    points.forEach((p,i)=>{const x=v.xGlobal(p.index),y=v.y(p.value);if(!i)ctx.moveTo(x,y);else ctx.lineTo(x,y);});
    ctx.stroke();
    if(!draft&&o.id===selectedId){ctx.setLineDash([]);ctx.fillStyle='#15191e';
      points.forEach((p,i)=>{const x=v.xGlobal(p.index),y=v.y(p.value);ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.stroke();registerHandle(o.id,K[i],x,y);});}
    ctx.restore();
  }
  function preview(ctx,v){
    const s=scope();if(!s.ok||draftKey!==key(s)||!draftPoints.length||!draftCursor)return;
    const c=pointAt(draftCursor.index,draftCursor.value,s);if(!c)return;
    if(draftPoints.length===2){paint(ctx,v,{forkVariant:activeDrawingTool,a:draftPoints[0],b:draftPoints[1],c},true);return;}
    const a=draftPoints[0];ctx.save();ctx.strokeStyle='#29b8b3';ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(v.xGlobal(a.index),v.y(a.value));ctx.lineTo(v.xGlobal(c.index),v.y(c.value));ctx.stroke();ctx.restore();
  }
  function edit(o,ps,s){
    if(!ps.every(Boolean)||!geometry(o.forkVariant,ps)||(s.log&&!geometry(o.forkVariant,ps,true)))return false;
    K.forEach((k,i)=>o[k]=ps[i]);o.forkSpan=span(ps);stamp(o,s);return true;
  }
  function move(o,orig,start,p,handle){
    const s=scope();if(!available(orig,s)||replayPlaying||orig.locked||indicatorSettings.lock_drawings)return;
    const dx=Math.round(p.index-start.index),step=Number(chartBoot.priceStep)||.01,dy=Math.round((p.value-start.value)/step)*step;
    const snap=handle?snapDrawingPoint(p):null;
    const ps=K.map(k=>{const a=orig[k];return handle?(handle===k?pointAt(snap.index,snap.value,s):a):pointAt(a.index+dx,a.value+dy,s);});
    if(!edit(o,ps,s)){K.forEach(k=>o[k]=structuredClone(orig[k]));o.forkSpan=orig.forkSpan.slice();o.forkEditedAt=orig.forkEditedAt;}
  }
  function release(o,g,p,view){
    if(p.x<view.left||p.x>view.width-view.right||p.y<view.top||p.y>view.top+view.plotHeight||!available(g.original)) {
      Object.assign(o,structuredClone(g.original));
      return;
    }
    move(o,g.original,g.start,p,g.handle);
  }
  function coordinates(o,host){
    host.innerHTML=K.map(k=>'<label>'+k.toUpperCase()+' 柱序 / 价格 <input type="number" step="1" min="1" data-fork-i="'+k+'"><input type="number" min="0.000001" step="any" data-fork-p="'+k+'"></label>').join('');
    for(const k of K){
      const i=host.querySelector('[data-fork-i="'+k+'"]'),v=host.querySelector('[data-fork-p="'+k+'"]');i.value=o[k].index+1;v.value=o[k].value;
      const change=()=>{const s=scope(),ps=K.map(tag=>tag===k?pointAt(Number(i.value)-1,Number(v.value),s):o[tag]);
        if(!available(o,s)||o.locked||indicatorSettings.lock_drawings||replayPlaying||!ps.every(Boolean)||!geometry(o.forkVariant,ps)||(s.log&&!geometry(o.forkVariant,ps,true))){i.value=o[k].index+1;v.value=o[k].value;showToast(hint);return;}
        rememberObjects();edit(o,ps,s);savePrototypeState();renderWorkspace('overlay');};
      i.addEventListener('change',change);v.addEventListener('change',change);
    }
  }
  function style(o,host){
    host.innerHTML='<div class="tool-setting-stack">'+commonLineSettings(o,'中线和两侧平行线')+
      '<label><input type="checkbox" data-fork-opt="forkBack">向左延伸</label><label><input type="checkbox" data-fork-opt="forkInner">显示 ±0.5 内部分线</label>'+
      '<p class="notice">标准原点 A；希夫为 A 的柱序、A/B 价格中点；改良希夫为 A/B 双轴中点。对数轴在对数价格上取中点。</p></div>';
    bindDrawingStyle(host,o);for(const input of host.querySelectorAll('[data-fork-opt]')){
      const k=input.dataset.forkOpt;input.checked=o[k]===true;
      input.addEventListener('change',()=>{if(!available(o)||o.locked||indicatorSettings.lock_drawings)return;rememberObjects();o[k]=input.checked;savePrototypeState();renderWorkspace('overlay');});
    }
  }
  const fingerprints=new Map();
  const forkStyle=new Set(['color','colorIndex','width','dash','alpha','strokeAlpha','forkBack','forkInner']);
  function cleanTemplate(templates){
    if(templates?.pitchfork)for(const key of Object.keys(templates.pitchfork))if(!forkStyle.has(key))delete templates.pitchfork[key];
  }
  function fingerprint(o){
    // Projection may update on-screen bar ordinals without a document edit.
    const data={...o};delete data.forkEditedAt;delete data.createdAtIndex;
    for(const k of K)data[k]=[o[k]?.date,o[k]?.value];
    return JSON.stringify(Object.keys(data).sort().map(k=>[k,data[k]]));
  }
  function beforeSave(objects,templates){
    cleanTemplate(templates);
    const fs=objects.filter(o=>o.type==='pitchfork');if(!fs.length)return;
    const s=scope();
    for(const o of fs){
      const old=fingerprints.get(o.id),value=fingerprint(o);
      if(old&&old.value!==value&&old.time===o.forkEditedAt&&available(o,s))stamp(o,s);
      fingerprints.set(o.id,{value,time:o.forkEditedAt});
    }
  }
  let protectedSnapshot=null;
  function rememberForRemoval(objects){
    const hidden=objects.filter(o=>o.type==='pitchfork'&&!available(o));
    protectedSnapshot=hidden.length?{original:objects,hidden}:null;
  }
  function retainUnavailable(current){
    if(!protectedSnapshot)return current;
    const {original,hidden}=protectedSnapshot;protectedSnapshot=null;
    const keep=new Set([...current,...hidden]);return original.filter(o=>keep.has(o));
  }
  let treeKey='';
  function sync(){
    const fs=userObjects.filter(o=>o.type==='pitchfork');if(!fs.length&&!treeKey)return;
    cleanTemplate(drawingTemplates);
    for(const o of fs)if(!fingerprints.has(o.id))fingerprints.set(o.id,{value:fingerprint(o),time:o.forkEditedAt});
    const s=scope(),ids=fs.filter(o=>available(o,s)).map(o=>o.id),next=ids.join('|');
    if(next!==treeKey){treeKey=next;updateObjectTree();}
    if(fs.some(o=>o.id===selectedId&&!ids.includes(o.id))){
      selectedId=null;selected=false;document.querySelector('#objectModal')?.classList.remove('show');
      document.querySelector('#selectedObject')?.classList.remove('visible');
    }
  }
  globalThis.AplusPitchfork={labels,isTool,hint,geometry,scope,available,pointAt,pick,paint,preview,move,release,coordinates,style,sync,beforeSave,rememberForRemoval,retainUnavailable};
})();
