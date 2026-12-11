/* A separate, read-only viewer. No native timeframe, saved layout, alert or price-basis changes. */
(() => {
  'use strict';
  const el=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n;};
  const svgEl=(tag,attrs,text)=>{const n=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!=null)n.textContent=text;return n;};
  const boot=()=>window.APLUS_CHART_BOOT || {};
  const blind=()=>Boolean((typeof replayActive!=='undefined' && replayActive) ||
    (typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff));
  const allowed=()=>Boolean(boot().production && !boot().externalMarket && boot().customMinuteView?.length &&
    !blind() && !(typeof closingWorkspace!=='undefined' && closingWorkspace));
  let dialog,period,day,summary,source,graph,detail,exportBtn,stamp=0,current=null,saving=false;
  function invalidate(){stamp++;current=null;if(graph)graph.replaceChildren();if(detail)detail.textContent='';
    if(exportBtn)exportBtn.disabled=true;if(summary)summary.textContent='';if(source)source.textContent='';}
  function close(){invalidate();if(dialog?.open)dialog.close();}
  function stillValid(ticket,id,token){return ticket===stamp && dialog?.open && allowed() &&
    id===boot().identity && token===boot().sessionToken;}
  const format=new Intl.NumberFormat('zh-CN',{maximumFractionDigits:4}),value=x=>format.format(x);
  function describe(slot){
    const b=slot.bar;
    detail.textContent=slot.date+' · '+slot.status+' · 底层 '+slot.observed+'/'+slot.required+' 行'+
      (b?' · 开 '+value(b.open)+' 高 '+value(b.high)+' 低 '+value(b.low)+' 收 '+value(b.close)+' · '+value(b.volume)+' 股':' · 无可核价量');
  }
  function plot(data){
    graph.replaceChildren();const slots=data.slots||[];
    if(!slots.length){detail.textContent='所选交易日尚无已到确认时间的窗口。';return;}
    const w=850,h=238,l=65,r=15,t=18,b=33,body=w-l-r,ph=h-t-b,ns=slots.length;
    const bars=slots.filter(s=>s.bar).map(s=>s.bar),delta=body/ns;
    let low=bars.length?Math.min(...bars.map(s=>s.low)):0,high=bars.length?Math.max(...bars.map(s=>s.high)):1;
    const m=Math.max((high-low)*.08,high*.0002,.005);low-=m;high+=m;
    const y=v=>t+(high-v)/(high-low)*ph;
    const svg=svgEl('svg',{viewBox:'0 0 '+w+' '+h,width:'100%',role:'img','aria-label':data.symbol+' '+data.minutes+'分钟已确认K线'});
    // Workspace toolbar icons use a global 23px svg rule; this is a price plot, not an icon.
    svg.style.cssText='display:block;width:100%;height:auto;aspect-ratio:850 / 238;stroke:none;background:#111a27';
    for(let k=0;k<=3;k++){const yy=t+ph*k/3;svg.append(svgEl('line',{x1:l,x2:w-r,y1:yy,y2:yy,stroke:'#334155'}));
      if(bars.length)svg.append(svgEl('text',{x:l-6,y:yy+4,'text-anchor':'end',fill:'#cbd5e1','font-size':12},value(high-(high-low)*k/3)));}
    const positions=new Set([0,Math.floor(ns/2),ns-1]);
    slots.forEach((slot,i)=>{const x=l+(i+.5)*delta,bar=slot.bar;
      if(positions.has(i))svg.append(svgEl('text',{x,y:h-6,'text-anchor':'middle',fill:'#cbd5e1','font-size':12},slot.date.slice(-5)));
      if(bar){const color=bar.close>=bar.open?'#fb7185':'#34d399',cw=Math.max(1,Math.min(delta*.6,15));
        svg.append(svgEl('line',{x1:x,x2:x,y1:y(bar.high),y2:y(bar.low),stroke:color,'stroke-width':1.6}));
        svg.append(svgEl('rect',{x:x-cw/2,y:Math.min(y(bar.open),y(bar.close)),width:cw,
          height:Math.max(1,Math.abs(y(bar.open)-y(bar.close))),fill:color,'data-candle':slot.date}));
      }else svg.append(svgEl('line',{x1:x-1,x2:x+1,y1:h-b+3,y2:h-b+3,stroke:'#e8ae60','stroke-width':2,'data-gap':slot.date}));
    });
    svg.addEventListener('pointermove',event=>{const rect=svg.getBoundingClientRect();if(!rect.width)return;
      const logicalX=(event.clientX-rect.left)*w/rect.width;const i=Math.min(ns-1,Math.max(0,Math.floor((logicalX-l)/delta)));
      detail.dataset.index=String(i);describe(slots[i]);});
    graph.append(svg);const idx=slots.findLastIndex(s=>s.bar);detail.dataset.index=String(Math.max(0,idx));describe(slots[Math.max(0,idx)]);
  }
  function options(select,values,chosen,suffix=''){
    select.replaceChildren();for(const v of values){const o=el('option',v+suffix);o.value=String(v);select.append(o);}
    if(chosen!=null)select.value=String(chosen);
  }
  async function read(wantDay){
    const id=boot().identity,token=boot().sessionToken,unit=Number(period.value);invalidate();const ticket=stamp;
    if(!allowed()){close();return;}summary.textContent='读取本地已收盘 1 分钟记录…';
    try{const api=window.pywebview?.api;if(!api?.read_custom_minute_view)throw new Error('图表读取接口未就绪');
      const data=await api.read_custom_minute_view(unit,wantDay||null,token??null);
      if(!stillValid(ticket,id,token)||data?.symbol!==boot().symbol||data.minutes!==unit)return;
      options(day,data.sessionDays,data.day);day.disabled=!data.sessionDays.length;
      current={data,id,token};source.textContent='腾讯沪深 A 股 · 不复权 · 上海 UTC+8 · 已缓存 1 分钟 · '+
        (data.rawFirst?data.rawFirst+' 至 '+data.rawLast:'无已确认缓存')+(data.unknownSourceDays?' · '+data.unknownSourceDays+' 个来源日期无可核日历':'');
      summary.textContent=data.day?data.symbol+' · '+unit+' 分钟 · '+data.day+' · '+data.complete+'/'+data.slots.length+
        ' 个到期窗口有完整价量 · 当日来源 '+data.selectedRaw+' 行'+(data.invalidRaw?'（其中 '+data.invalidRaw+' 行不可用）':''):
        '暂无可核的 A 股分钟日期。先查看该股票的普通分钟图，待已收盘数据进入本地缓存。';
      if(data.day)plot(data);exportBtn.disabled=!data.slots.length;
    }catch(err){if(stillValid(ticket,id,token))summary.textContent='暂不能读取：'+(err.message||err);}
  }
  async function exportCsv(){
    const snap=current;if(saving||!snap||!stillValid(stamp,snap.id,snap.token)){if(!allowed())close();return;}
    const {data}=snap;if(!data.slots.length)return;saving=true;exportBtn.disabled=true;
    const rows=data.slots.map(s=>{const b=s.bar;return [s.date,b?.open??null,b?.high??null,b?.low??null,b?.close??null,b?.volume??null,
      '腾讯已收盘1分钟缓存','不复权',s.status,b?'完整（股）':'缺失',s.observed,s.required];});
    try{const saved=await window.pywebview.api.save_chart_data({symbol:data.symbol,period:data.minutes+'min-local-'+data.day,
      indicators:['已核底层分钟行','要求底层分钟行'],rows},snap.token??null);
      if(saved?.ok&&dialog.open&&current===snap&&allowed())summary.textContent+=' · CSV 已导出 '+saved.rows+' 个窗口';}
    catch(e){if(dialog.open&&current===snap&&allowed())summary.textContent+=' · CSV 导出失败：'+(e.message||e);}
    finally{saving=false;if(dialog.open&&current===snap&&allowed())exportBtn.disabled=false;}
  }
  function init(){
    if(dialog)return;dialog=el('dialog');dialog.id='customMinuteDialog';dialog.setAttribute('aria-label','自定义分钟只读图');
    dialog.style.cssText='box-sizing:border-box;width:min(850px,94vw);max-height:90vh;overflow:auto;background:#101722;color:#e2e8f0;border:1px solid #64748b;border-radius:10px;padding:18px;font:14px/1.5 system-ui';
    const hdr=el('div');hdr.style.cssText='display:flex;justify-content:space-between;align-items:center';
    hdr.append(el('strong','自定义分钟 · 只读查看'));const x=el('button','关闭');x.onclick=close;hdr.append(x);
    const controls=el('div');controls.style.cssText='display:flex;flex-wrap:wrap;gap:8px;margin:12px 0;align-items:center';
    period=el('select');period.id='customMinuteSpan';period.setAttribute('aria-label','自定义分钟周期');
    day=el('select');day.id='customMinuteDay';day.setAttribute('aria-label','查看交易日');
    const reload=el('button','重新读取');reload.onclick=()=>read(day.value);
    exportBtn=el('button','导出当日 CSV（含缺口）');exportBtn.id='customMinuteCsv';exportBtn.onclick=exportCsv;exportBtn.disabled=true;
    controls.append(el('span','周期'),period,el('span','交易日'),day,reload,exportBtn);
    summary=el('p');summary.id='customMinuteStatus';summary.setAttribute('aria-live','polite');
    source=el('p');source.style.cssText='color:#a8b7c9;font-size:12px';
    graph=el('div');graph.id='customMinuteChart';graph.tabIndex=0;graph.setAttribute('aria-label','分钟K线，左右方向键逐窗查看');
    detail=el('p');detail.id='customMinuteReadout';detail.style.cssText='min-height:1.5em;font-variant-numeric:tabular-nums';
    graph.onkeydown=e=>{const slots=current?.data.slots;if(!slots?.length||!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();const i=Math.max(0,Math.min(slots.length-1,Number(detail.dataset.index||0)+(e.key==='ArrowLeft'?-1:1)));
      detail.dataset.index=String(i);describe(slots[i]);};
    const note=el('p','橙色短线是缺口，不是零成交。09:30 原始行不足或午后首窗量无法核实，均不画价量。只读，不改主图、收藏、提醒或回放。');
    note.style.cssText='color:#afb9c7;font-size:12px';period.onchange=()=>read(day.value);day.onchange=()=>read(day.value);
    dialog.append(hdr,controls,summary,source,graph,detail,note);document.body.append(dialog);
    // Readout navigation or a select keystroke must not trigger main-chart shortcuts.
    dialog.addEventListener('keydown',e=>e.stopPropagation());
    dialog.addEventListener('keyup',e=>e.stopPropagation());
    dialog.addEventListener('close',invalidate);dialog.addEventListener('cancel',invalidate);
    const observe=new MutationObserver(()=>{if(dialog.open&&!allowed())close();});
    observe.observe(document.body,{attributes:true,attributeFilter:['class']});
    const badge=document.querySelector('#replayModeBadge');if(badge)observe.observe(badge,{attributes:true,attributeFilter:['class']});
  }
  function addChoice(picker,hide){
    if(!boot().production||!boot().customMinuteView?.length||boot().externalMarket)return;
    const b=el('button','自定义分钟图…（只读）');b.id='openCustomMinute';b.disabled=!allowed();
    b.title=b.disabled?'回放中不显示盘后缓存':'按已确认的一分钟来源查看；不会改变主图周期';
    b.onclick=()=>{if(!allowed())return;hide();init();options(period,boot().customMinuteView,3,' 分钟');
      options(day,[],null);dialog.showModal();read(null);};picker.append(b);
  }
  window.AplusCustomMinuteView={addChoice};
})();
