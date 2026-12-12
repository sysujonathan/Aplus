/* Bar-count Fibonacci time drawings, independent of the price retracement tool. */
(() => {
  'use strict';
  const types={fibTimeZone:{n:2,label:'斐波那契时区',defaults:[0,1,2,3,5,8,13,21,34]},
    fibTrendTime:{n:3,label:'斐波那契趋势时间',defaults:[0,.382,.618,1,1.618,2.618,4.236]}};
  const isTool=k=>Object.hasOwn(types,k);
  const objectTool=o=>o?.type==='path' && isTool(o.fibTimeKind) ? o.fibTimeKind : null;
  const units=new Set(['daily','m1','m5','m15','m30','m60']);
  const validBasis=new Set(['不复权','前复权','后复权','qfq','hfq','raw','none']);
  const cnStock=s=>/^(?:sh\.(?:60[0-9]|68[89])|sz\.(?:00[0-9]|30[01]))\d{3}$/i.test(s||'');
  const cnInstant=s=>{
    if(typeof s!=='string'||!/^\d{4}-\d\d-\d\d/.test(s))return NaN;
    const day=s.slice(0,10),utc=Date.parse(day+'T00:00:00Z');
    if(!Number.isFinite(utc)||new Date(utc).toISOString().slice(0,10)!==day)return NaN;
    if(/^\d{4}-\d\d-\d\d$/.test(s))return Date.parse(s+'T15:00:00+08:00');
    const v=s.replace(' ','T');
    if(!/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?$/i.test(v))return NaN;
    return Date.parse(v+(/(Z|[+-]\d\d:\d\d)$/i.test(v)?'':'+08:00'));
  };
  const normalizeLevels=values=>{
    if(!Array.isArray(values)||!values.length||values.length>20)return null;
    if(values.some(v=>typeof v!=='number'||!Number.isFinite(v)||Math.abs(v)>256))return null;
    if(new Set(values).size!==values.length)return null;
    return values.slice();
  };
  function confirmed(p,s){
    if(!p||!Number.isInteger(p.index)||p.index<0||p.index>s.last||!Number.isFinite(p.value)||p.value<=0)return false;
    const row=s.rows[p.index];
    if(!row||row.date!==p.date||row.forming||row.confirmed===false||row.partial===true)return false;
    const stamp=s.unit==='daily'?row.date:s.closes?.[row.date];
    const close=cnInstant(stamp);
    if(!Number.isFinite(close)||close>s.limit)return false;
    // Providers label a still-forming aggregate by its scheduled END. Wall
    // time alone cannot finalize a stale last minute. Require another observed
    // bar inside this very playback prefix; never use the hidden next candle.
    if(s.unit!=='daily'){
      if(p.index>=s.last)return false;
      const next=s.rows[p.index+1],witness=next&&cnInstant(s.closes?.[next.date]);
      if(!Number.isFinite(witness)||witness<=close||witness>s.limit)return false;
    }
    return true;
  }
  function valid(points,kind,s,complete=true) {
    if(!isTool(kind)||!s.ok||!Array.isArray(points)||!points.length||
       (complete?points.length!==types[kind].n:points.length>types[kind].n))return false;
    return points.every(p=>confirmed(p,s)) && (points.length<2||points[0].index!==points[1].index);
  }
  function available(o,s){
    const kind=objectTool(o);
    if(!kind||!s.ok||s.unit!==o.fibTimeUnit||s.source!==o.fibTimeSource||s.basis!==o.fibTimeBasis||
       !valid(o.points,kind,s)||o.points[1].index-o.points[0].index!==o.fibTimeSpan||
       !normalizeLevels(o.fibTimeLevels))return false;
    if(['前复权','后复权','qfq','hfq'].includes(s.basis)&&(!o.priceDataset||o.priceDataset!==s.dataset))return false;
    if(o.priceDataset && o.priceDataset!==s.dataset)return false;
    if(s.blind){
      if(!(cnInstant(o.createdAtDate)<=s.limit))return false;
      if(o.fibTimeEditedAt&&!(cnInstant(o.fibTimeEditedAt)<=s.limit))return false;
    }
    return true;
  }
  function projections(o,s){
    if(!available(o,s))return [];
    const origin=o.points[objectTool(o)==='fibTimeZone'?0:2].index;
    // No lookup of future bars, exchange calendars, prices or timestamps.
    return o.fibTimeLevels.map(k=>({factor:k,index:origin+k*o.fibTimeSpan}));
  }

  function scope(){
    const unit=activeTimeframeUnit,blind=Boolean(replayActive||linkedReplayCutoff);
    const str=blind?(linkedReplayCutoff||replayCutoffDate||bars[replayIndex]?.date):null;
    const limit=blind?cnInstant(str):Date.now();
    const last=Math.min(Number.isInteger(replayIndex)?replayIndex:bars.length-1,bars.length-1);
    const source=String(unit==='daily'?chartBoot.source||'':chartBoot.live?.source||'');
    const basis=String(unit==='daily'?chartBoot.adjustment||'':chartBoot.live?.adjustment||(source==='腾讯分钟行情'?'不复权':''));
    const dataset=(unit==='daily'&&chartBoot.basisDataset)||null;
    const needsDataset=['前复权','后复权','qfq','hfq'].includes(basis);
    const ok=Boolean((!needsDataset||dataset)&&units.has(unit)&&!chartBoot.externalMarket&&!window.aplusPriceMovementCanvas?.()&&
      chartBoot.production===true&&cnStock(chartBoot.symbol)&&source.trim()&&source.length<=160&&source!=='unknown'&&validBasis.has(basis)&&
      (unit==='daily'||chartBoot.seriesCloseDates?.[unit])&&Number.isFinite(limit)&&last>=0&&!document.body.classList.contains('linked-replay-pending'));
    return {ok,unit,blind,clock:str,dataset,limit,last,rows:bars,source,basis,closes:chartBoot.seriesCloseDates?.[unit],
      signature:JSON.stringify([chartBoot.identity,unit,source,basis,dataset,blind?str:null])};
  }
  const hint='仅支持本地沪深 A 股日线及有收盘戳、在当前前缀中已出现后继柱的 1/5/15/30/60 分钟柱；调整价格还须有快照标识；不猜测尾柱或周月聚合。';
  let draftScope=null, dialog=null, dialogKey=null, dialogId=null, exposure='';
  function marketClock(s){return s.blind?s.clock:new Date().toISOString();}
  function stamp(o,s){const d=marketClock(s);if(!o.fibTimeEditedAt||cnInstant(d)>cnInstant(o.fibTimeEditedAt))o.fibTimeEditedAt=d;}
  function identify(p,s){
    const row=Number.isInteger(p?.index)&&p.index>=0&&p.index<=s.last?s.rows[p.index]:null;
    return row?{index:p.index,value:p.value,date:row.date}:null;
  }
  function pick(p,screen){
    const kind=activeDrawingTool,s=scope();
    if(!s.ok||replayPlaying){showToast('请先暂停并选择有确认行情的图格。'+hint);return;}
    if(draftScope!==s.signature){draftPoints=[];draftScope=s.signature;}
    const q=snapAt(p,screen.snapPrice,s),ps=[...draftPoints,q];
    if(!valid(ps,kind,s,false)){showToast('必须选择已确认的实际行情柱；A、B 不得同柱。');return;}
    if(ps.length<types[kind].n){
      draftPoints=ps;renderWorkspace('overlay');showToast(ps.length===1?'点 B：确定基准柱数和方向':'点 C：选投影起点');return;
    }
    const prefs=drawingTemplates[kind]||{},levels=normalizeLevels(prefs.fibTimeLevels)||types[kind].defaults.slice();
    const o={id:kind+'-'+crypto.randomUUID(),type:'path',path_version:1,name:types[kind].label,fibTimeKind:kind,
      fibTimeUnit:s.unit,fibTimeSource:s.source,fibTimeBasis:s.basis,fibTimeSpan:ps[1].index-ps[0].index,
      fibTimeLevels:levels,fibTimeLabels:prefs.fibTimeLabels!==false,fibTimeBase:prefs.fibTimeBase!==false,fibTimeFill:prefs.fibTimeFill===true,
      points:ps,a:ps[0],b:ps.at(-1),priceBasis:s.basis,createdAtIndex:s.last,createdAtDate:marketClock(s),
      color:/^#[a-f\d]{6}$/i.test(prefs.color)?prefs.color:'#4cadbe',width:prefs.width||1,visible:true,
      startStyle:'none',endStyle:'none'};
    Object.assign(o, window.AplusDrawingStyles?.forTool(kind));
    if(s.unit==='daily'&&chartBoot.basisDataset)o.priceDataset=chartBoot.basisDataset;
    rememberObjects();userObjects.push(o);exitDrawingMode();draftScope=null;
    savePrototypeState();updateObjectTree();selectObject(o.id,screen.x,screen.y);renderWorkspace('overlay');
    showToast(o.name+'已保存；竖线是相对柱数投影，不是未来行情。');
  }
  function paint(ctx,v,o,selected,draft=false){
    const s=scope();if(!available(o,s))return;
    ctx.save();ctx.font='11px Segoe UI,sans-serif';ctx.textAlign='left';
    const top=v.top,end=top+v.plotHeight, x0=v.left, x1=v.width-v.right,slot={};
    if(o.fibTimeBase!==false){
      ctx.beginPath();o.points.forEach((p,i)=>{const x=v.xGlobal(p.index),y=v.y(p.value);
        i?ctx.lineTo(x,y):ctx.moveTo(x,y);
        if(i&&!draft){const prev=o.points[i-1];registerSegment(o.id,v.xGlobal(prev.index),v.y(prev.value),x,y);}});
      ctx.stroke();
    }
    const positions=projections(o,s);
    if(o.fibTimeFill===true){
      const px=positions.map(p=>v.xGlobal(p.index)).sort((a,b)=>a-b);
      ctx.save();ctx.globalAlpha*=.09;
      for(let j=0;j+1<px.length;j+=2){
        const left=Math.max(x0,px[j]),right=Math.min(x1,px[j+1]);if(right>left)ctx.fillRect(left,top,right-left,end-top);
      }ctx.restore();
    }
    for(const {factor,index} of positions){
      const x=v.xGlobal(index);
      if(!Number.isFinite(x)||x<x0||x>x1)continue;
      ctx.beginPath();ctx.moveTo(x,top);ctx.lineTo(x,end);ctx.stroke();if(!draft)registerSegment(o.id,x,top,x,end);
      if(o.fibTimeLabels!==false){
        const bin=Math.floor((x-x0)/75),row=slot[bin]||0;slot[bin]=row+1;
        ctx.fillText('×'+factor,x+3,top+12+(row%4)*13);
      }
    }
    ctx.restore();
  }
  function preview(ctx,v){
    const kind=activeDrawingTool;
    if(!isTool(kind)||!draftPoints.length||!v)return;
    const s=scope();
    if(draftScope!==s.signature||!valid(draftPoints,kind,s,false))return;
    ctx.save();ctx.strokeStyle=ctx.fillStyle='#54bdcc';ctx.font='12px Segoe UI,sans-serif';ctx.setLineDash([4,3]);
    ctx.beginPath();draftPoints.forEach((p,i)=>{const x=v.xGlobal(p.index),y=v.y(p.value);
      i?ctx.lineTo(x,y):ctx.moveTo(x,y);ctx.fillText('ABC'[i],x+4,y-6);ctx.fillRect(x-2,y-2,4,4);});ctx.stroke();ctx.restore();
  }
  function rewind(o,orig){
    o.points=orig.points.map(p=>({...p}));o.a=o.points[0];o.b=o.points.at(-1);o.fibTimeSpan=orig.fibTimeSpan;
    if(Object.hasOwn(orig,'fibTimeEditedAt'))o.fibTimeEditedAt=orig.fibTimeEditedAt;
    else delete o.fibTimeEditedAt;
  }
  function move(o,orig,start,point,handle){
    const kind=objectTool(orig),s=scope();if(!available(orig,s)||replayPlaying)return;
    if(handle&&!orig.points.some((_,i)=>handle==='point:'+i))return;
    const snap=handle?snapAt(point,true,s):null;if(handle&&!snap)return;
    const dx=Math.round(point.index-start.index),dy=point.value-start.value;
    const ps=orig.points.map((p,i)=>{
      if(handle&&handle!=='point:'+i)return p;
      return identify({index:snap?snap.index:p.index+dx,value:snap?snap.value:normalizeDrawingPrice(p.value+dy)},s);});
    if(!valid(ps,kind,s))return;
    if(ps.every((p,i)=>p.index===orig.points[i].index&&p.value===orig.points[i].value)){rewind(o,orig);return true;}
    if(ps.every((p,i)=>p.index===o.points[i].index&&p.value===o.points[i].value))return true;
    o.points=ps;o.a=ps[0];o.b=ps.at(-1);o.fibTimeSpan=ps[1].index-ps[0].index;stamp(o,s);return true;
  }
  function finish(o,orig,start,point,handle){
    if(o&&!move(o,orig,start,point,handle))rewind(o,orig);
  }
  function reachable(objects){
    if(!objects.some(o=>o.fibTimeKind))return objects;
    const s=scope();return objects.filter(o=>!o.fibTimeKind||available(o,s));
  }
  function prune(tree){
    if(!tree||!userObjects.some(objectTool))return;
    const s=scope(),hidden=new Set(userObjects.filter(o=>objectTool(o)&&!available(o,s)).map(o=>o.id));
    tree.querySelectorAll('[data-object-id]').forEach(el=>{if(hidden.has(el.dataset.objectId))el.remove();});
  }
  function sync(){
    const items=userObjects.filter(objectTool);if(!items.length&&!dialog){exposure='';return;}
    const s=scope();
    if(dialog&&(dialogKey!==s.signature||!items.some(o=>o.id===dialogId&&available(o,s))))dialog.close();
    const ids=items.filter(o=>available(o,s)).map(o=>o.id);
    const key=JSON.stringify(ids);
    if(key===exposure)return;
    exposure=key;
    if(selectedId&&items.some(o=>o.id===selectedId)&&!ids.includes(selectedId))selectObject(null);
    updateObjectTree();
  }
  // Reuse the host's confirmed clock. Empty linked followers need the object
  // list cleared even though no new series is ready to trigger a full render.
  document.addEventListener('DOMContentLoaded',()=>{
    // A selection may change while the generic template popup is open. Never
    // save this projection's source, coordinates, or levels as an ordinary path.
    document.addEventListener('click',event=>{
      if(!event.target.closest?.('[data-template-action]'))return;
      const o=objectAtSelection();if(!objectTool(o))return;
      event.preventDefault();event.stopImmediatePropagation();
      document.querySelector('#templateMenu')?.classList.remove('show');settings(o);
    },true);
    new MutationObserver(()=>{if(typeof userObjects!=='undefined')sync();}).observe(document.body,
      {attributes:true,attributeFilter:['class']});
  });
    // Only consult the selected, already-confirmed candle for magnet snapping.
  // Generic coordinate bounds can intentionally extend into a future calendar.
  function snapAt(p,doSnap,s){
    const i=Math.round(p.index),row=i>=0&&i<=s.last?s.rows[i]:null;
    if(!row)return null;
    const q={index:i,value:doSnap?normalizeDrawingPrice(p.value):p.value,date:row.date};
    if(!confirmed(q,s))return null;
    if(doSnap&&magnetEnabled&&canvas._view&&Number.isFinite(p.y)){
      const v=canvas._view,candidates=[row.open,row.high,row.low,row.close].filter(Number.isFinite);
      const nearest=candidates.sort((a,b)=>Math.abs(v.y(a)-p.y)-Math.abs(v.y(b)-p.y))[0];
      if(Number.isFinite(nearest)&&Math.abs(v.y(nearest)-p.y)<=8)q.value=nearest;
    }
    return q;
  }
  function edits(o,fields,s){
    const kind=objectTool(o);
    if(!available(o,s)||o.locked||!Array.isArray(fields.anchors)||fields.anchors.length!==types[kind].n)return null;
    const levels=normalizeLevels(fields.levels),w=Number(fields.width);
    if(!levels||!/^#[a-f\d]{6}$/i.test(fields.color)||!Number.isInteger(w)||w<1||w>8)return null;
    const ps=fields.anchors.map(q=>{
      if(typeof q.date!=='string'||!(cnInstant(q.date)<=s.limit)||!Number.isFinite(q.value)||q.value<=0)return null;
      // Do not search beyond the confirmed playback prefix, even when the
      // host already has later candles buffered locally for another pane.
      for(let i=0;i<=s.last;i++)if(s.rows[i].date===q.date)return identify({index:i,value:q.value},s);
      return null;
    });
    if(!valid(ps,kind,s))return null;
    return {points:ps,a:ps[0],b:ps.at(-1),fibTimeSpan:ps[1].index-ps[0].index,fibTimeLevels:levels,
      fibTimeLabels:fields.labels===true,fibTimeBase:fields.base===true,fibTimeFill:fields.fill===true,
      color:fields.color,width:w};
  }
  function prefs(o){
    return {fibTimeLevels:o.fibTimeLevels.slice(),fibTimeLabels:o.fibTimeLabels!==false,
      fibTimeBase:o.fibTimeBase!==false,fibTimeFill:o.fibTimeFill===true,color:o.color,width:o.width};
  }
  function settings(o){
    const s=scope(),kind=objectTool(o);
    if(!available(o,s)||replayPlaying||o.locked||indicatorSettings.lock_drawings){
      showToast('此图形不可编辑。请先解锁，暂停回放，并返回原数据来源和周期。');return;}
    if(dialog)dialog.close();
    const dlg=document.createElement('dialog');dlg.className='fib-time-settings';dlg.dataset.fibTimeSettings=kind;
    dlg.setAttribute('aria-label',types[kind].label+'设置');dialog=dlg;dialogKey=s.signature;dialogId=o.id;
    const add=(tag,parent,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;parent.append(el);return el;};
    add('h3',dlg,types[kind].label+'设置');add('p',dlg,'以确认柱数投影，不折算为具体未来日期。当前口径：'+s.source+' / '+s.basis+' / '+s.unit);
    const field=(parent,title,type,value,key)=>{
      const label=add('label',parent,title+' '),el=add('input',label);el.type=type;el.dataset.field=key;
      if(type==='checkbox')el.checked=value;else el.value=String(value);
      return el;};
    const lev=field(dlg,'时间倍率（以逗号分隔）','text',o.fibTimeLevels.join(', '),'levels');
    const labels=field(dlg,'显示倍率','checkbox',o.fibTimeLabels!==false,'labels');
    const base=field(dlg,'显示锚点连线','checkbox',o.fibTimeBase!==false,'base');
    const fill=field(dlg,'间隔交替填色','checkbox',o.fibTimeFill===true,'fill');
    const color=field(dlg,'线色','color',o.color,'color'),width=field(dlg,'线宽','number',o.width,'width');
    width.min='1';width.max='8';width.step='1';
    const fields=o.points.map((p,i)=>{
      const row=add('fieldset',dlg);add('legend',row,'锚点 '+'ABC'[i]);
      const date=field(row,'原周期柱时间','text',p.date,'date'+i),value=field(row,'价格','number',p.value,'price'+i);value.step='any';
      return {date,value};});
    const asDefault=field(dlg,'存为同一工具默认样式（不存锚点）','checkbox',false,'preset');
    const error=add('p',dlg);error.setAttribute('role','alert');
    const footer=add('footer',dlg),cancel=add('button',footer,'取消'),apply=add('button',footer,'保存');
    cancel.type=apply.type='button';apply.dataset.fibApply='1';cancel.onclick=()=>dlg.close();
    const fingerprint=JSON.stringify(o);
    apply.onclick=()=>{
      const now=scope(),current=userObjects.find(item=>item.id===o.id);
      if(dialog!==dlg||now.signature!==s.signature||!current||JSON.stringify(current)!==fingerprint||replayPlaying||
        indicatorSettings.lock_drawings||!available(current,now)){error.textContent='图格、回放时点或图形已变化，请关闭后重试。';return;}
      const parts=lev.value.split(/[,，]/).map(x=>x.trim()),levels=parts.every(x=>/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(x))?parts.map(Number):[];
      const delta=edits(current,{anchors:fields.map(f=>({date:f.date.value.trim(),value:Number(f.value.value)})),
        levels,color:color.value,width:width.value,base:base.checked,labels:labels.checked,fill:fill.checked},now);
      if(!delta){error.textContent='请输入 1～20 个不重复的有限倍率（绝对值 ≤256），有效线宽及已收盘的精确锚点；A、B 不得同柱。';return;}
      const previous = {...current};
      rememberObjects();Object.assign(current,delta);stamp(current,now);if(asDefault.checked)drawingTemplates[kind]=prefs(current);
      window.AplusDrawingStyles?.remember(current, previous);
      dlg.close();savePrototypeState();updateObjectTree();renderWorkspace('overlay');showToast('时间投影已保存。');
    };
    dlg.addEventListener('close',()=>{if(dialog===dlg){dialog=null;dialogId=null;}dlg.remove();},{once:true});
    document.body.append(dlg);dlg.showModal();
  }
  const api={finish,reachable,settings,snapAt,edits,prefs,isTool,objectTool,units,cnInstant,normalizeLevels,confirmed,valid,available,projections,
    scope,hint,pick,paint,preview,move,prune,sync};
  window.AplusFibTime=api;
})();
