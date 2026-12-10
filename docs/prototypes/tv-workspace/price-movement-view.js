(() => {
  const panel = document.querySelector('#priceMovementView');
  const canvas = panel.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const movement = window.AplusPriceMovement;
  const number = value => Number(value.toPrecision(8)).toString();
  const clamp = (value,low,high) => Math.min(high,Math.max(low,value));
  let input, cache, data = [], count = 90, offset = 0, hover = null, drag = null, geometry;

  let tape=null,owner=null,importId=0;
  const currentOwner=()=>JSON.stringify([chartBoot.identity,chartBoot.symbol,Number(chartBoot.priceStep)]);
  const fromTape=type=>Object.hasOwn(movement.tapeTypes,type);
  const parameter={
    range:['range_ticks',10,'跳'],tradeTicks:['tradeTicks_count',10,'笔'],
    tradeSeconds:['tradeSeconds_seconds',5,'秒']
  };
  const stateNames={closed:'已完成',forming:'形成中', 'session-tail':'日末未满'};
  // Only the supplied prints may form these bars. Never use an OHLC row to infer their order.
  function tapePrefix(options) {
    const stamp=options.tapeReplayAt;
    let cut=Date.now();
    if (stamp!==null && stamp!==undefined) {
      // Foreign date-only/zone-less bars cannot stand in for a verified exchange close.
      const zoned=/(?:Z|[+-]\d\d:\d\d)$/.test(String(stamp));
      const ms=chartBoot.externalMarket && !zoned ? NaN : movement.closeTime(stamp,String(stamp).length>10,options.dailyEnd??900);
      if (!Number.isFinite(ms)) return {count:0,message:'当前回放没有可核实的交易所截止时刻，不显示逐笔明细'};
      cut=Math.min(cut,ms);
    }
    return {count:tape?movement.countAt(tape.trades,cut):0};
  }
  function prepareTape(options) {
    const [setting,initial,label]=parameter[options.type], n=options.settings[setting]??initial;
    const partial=options.settings.trade_tape_partial!==false;
    const prefix=tapePrefix(options), cutoff=prefix.count;
    const key=[currentOwner(),options.type,n,partial,importId].join(':');
    if(cache?.key===key && cache.closed===cutoff && cache.cutMessage===prefix.message)return false;
    if(cache?.key!==key || cache.closed>cutoff){offset=0;hover=null;drag=null;}
    cache={key,closed:cutoff,amount:String(n)+' '+label,cutMessage:prefix.message};
    data=[];
    if(!tape)cache.message='没有逐笔明细；打开图表设置，导入本标的有权使用的原始成交 CSV。';
    else if(!cutoff)cache.message=prefix.message||'当前时点没有可见成交；不会展示未来明细。';
    else {
      try {data=movement.tapeBars(tape,options.type,n,cutoff,partial);}
      catch(error){if(!(error instanceof RangeError))throw error;cache.message=error.message;}
      if(!data.length&&!cache.message)cache.message='当前还没有完成的柱；可在设置中显示未完成柱。';
    }
    return true;
  }
  function fileInfo(){
    if(!tape || owner!==currentOwner())return '未加载。内置日线/分钟 OHLC 不含逐笔次序，不会代替成交明细。';
    return '用户标注来源：'+tape.source+'；本标的 '+tape.symbol+'，未复权，仅保存在当前图格内存。';
  }
  function importControls(body) {
    const help=document.createElement('p'),label=document.createElement('label'),file=document.createElement('input');
    const status=document.createElement('p'),forget=document.createElement('button');
    help.textContent='导入有权使用的 UTF-8 逐笔 CSV（不联网）：symbol,source,adjustment,tick_size,session,time,seq,price。'
      +'标的 '+chartBoot.symbol+'；adjustment=raw；tick_size='+(Number(chartBoot.priceStep)>0?chartBoot.priceStep:'未知，不能导入')
      +'；session=交易日，time=带时区 ISO 成交时间，同刻按 seq 升序。最多 8 MiB / 60000 笔。';
    label.className='chart-style-setting';label.textContent='导入成交明细';
    file.type='file';file.accept='.csv,text/csv';file.setAttribute('aria-label','选择逐笔成交 CSV');
    file.disabled=!(Number(chartBoot.priceStep)>0);
    status.setAttribute('role','status');status.dataset.tapeStatus='';status.textContent=fileInfo();
    forget.type='button';forget.textContent='清除本图格明细';forget.disabled=!tape;
    label.append(file);body.append(help,label,status,forget);
    forget.addEventListener('click',()=>{
      ++importId;tape=null;forget.disabled=true;status.textContent=fileInfo();renderWorkspace();
    });
    file.addEventListener('change',async()=>{
      const selected=file.files?.[0];file.value='';if(!selected)return;
      const id=++importId,identity=currentOwner(),expected={symbol:chartBoot.symbol,tick:Number(chartBoot.priceStep)};
      const current=()=>id===importId && identity===currentOwner() && input && fromTape(input.type);
      try {
        if(selected.size>movement.tapeMaxBytes)throw Error('明细文件最多 8 MiB');
        const bytes=await selected.arrayBuffer();
        if(!current())return;
        const next=movement.readTape(new TextDecoder('utf-8',{fatal:true}).decode(bytes),expected);
        tape=next;
        forget.disabled=false;status.textContent=fileInfo();renderWorkspace();
      } catch(error) {
        if(current())status.textContent='未导入：'+error.message+'。'+(tape?'保留此前的明细。':'未改变图表。');
      }
    });
  }
  function prepare(dataSource) {
    if(fromTape(dataSource.type))return prepareTape(dataSource);
    const {type,settings,rows,unit,lastIndex,dailyEnd,replayAt,closeDates,identity} = dataSource;
    const evidence = movement.closeEvidence(chartBoot,unit);
    const closed = movement.eligibleCount(rows,unit,lastIndex,closeDates,replayAt,Date.now(),dailyEnd,evidence);
    const first = rows[0];
    const step=type==='lineBreak'?{size:1,from:0,label:null}
      :movement.priceStep(type,rows,closed,settings,Number(dataSource.tick),evidence);
    const box=step.size;
    const lines = clamp(Math.round(Number(settings.lineBreak_lines) || 3),1,20);
    const reversal = clamp(Math.round(Number(settings.pointFigure_reversal) || 3),1,20);
    const key = [identity,unit,type,box,step.from,step.label,step.message,lines,reversal].join(':');
    const tail = rows[closed-1];
    if (cache?.key === key && cache.first === first && cache.tail === tail && cache.closed === closed &&
        cache.evidence?.date === evidence?.date && cache.evidence?.close === evidence?.close) return false;
    if (cache?.key !== key || cache.closed > closed) {offset = 0; hover = null; drag = null;}
    cache = {key,first,tail,closed,box,evidence,stepLabel:step.label};
    if(step.message){data=[];cache.message=step.message;return true;}
    try {
      data = movement.build(type,step.from ? rows.slice(step.from,closed) : rows,closed-step.from,{box,lines,reversal},evidence);
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
      data = [];
      cache.message = error.message;
    }
    return true;
  }

  function segment(x1,y1,x2,y2) {
    ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
  }

  function drawPrices(view) {
    const {columns,x,y,step} = view;
    for (const [index,column] of columns.entries()) {
      const center = x(index);
      const color = column.direction > 0 ? '#f1f3f7' : '#548aff';
      ctx.strokeStyle = ctx.fillStyle = color;
      ctx.lineWidth = 1;
      if(fromTape(input.type)){
        const width=Math.max(1,step*.7),top=Math.min(y(column.open),y(column.close));
        const height=Math.max(1,Math.abs(y(column.open)-y(column.close)));
        ctx.strokeStyle=ctx.fillStyle=column.direction===0?'#b5bdc9':color;
        segment(center,y(column.low),center,y(column.high));
        if(column.state==='closed')ctx.fillRect(center-width/2,top,width,height);
        else {ctx.setLineDash([3,2]);ctx.strokeRect(center-width/2,top,width,height);ctx.setLineDash([]);}
      } else if (input.type === 'pointFigure') {
        const amount = Math.abs(column.endBox-column.startBox)+1;
        const radius = Math.max(1,Math.min(5,step*.26,Math.abs(y(column.low+cache.box)-y(column.low))*.32));
        if (amount > 80 || (amount > 1 && radius <= 1)) {
          ctx.lineWidth = Math.max(1,Math.min(5,step*.5));
          segment(center,y(column.low),center,y(column.high));
        } else for (let i=0;i<amount;i++) {
          const py=y((column.startBox+i*column.direction)*cache.box);
          if (column.direction > 0) {
            segment(center-radius,py-radius,center+radius,py+radius);
            segment(center+radius,py-radius,center-radius,py+radius);
          } else {
            ctx.beginPath();ctx.arc(center,py,radius,0,Math.PI*2);ctx.stroke();
          }
        }
      } else if (input.type === 'kagi') {
        const draw = (from,to,thick) => {
          ctx.lineWidth = thick ? 3 : 1;
          segment(center,y(from),center,y(to));
        };
        ctx.lineWidth = column.thick ? 3 : 1;
        if (index) segment(x(index-1),y(column.open),center,y(column.open));
        draw(column.open,column.turn ?? column.close,column.thick);
        if (column.turn !== null) draw(column.turn,column.close,!column.thick);
      } else {
        const width = Math.max(1,step*.72);
        ctx.fillRect(center-width/2,y(column.high),width,Math.max(1,y(column.low)-y(column.high)));
      }
    }
  }

  function paint() {
    const {width,height} = panel.getBoundingClientRect();
    if (width <= 0 || height <= 0) return;
    const ratio = window.devicePixelRatio || 1;
    const w = Math.max(1,Math.round(width*ratio)), h = Math.max(1,Math.round(height*ratio));
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
    ctx.setTransform(ratio,0,0,ratio,0,0);
    ctx.fillStyle='#111317';ctx.fillRect(0,0,width,height);
    ctx.fillStyle='#d2d8e4';ctx.font='12px Segoe UI';ctx.textAlign='left';
    const title = fromTape(input.type)
      ? [movement.names[input.type],cache.amount,chartBoot.symbol,'不复权',tape?'本地：'+tape.source:'无逐笔源'].join(' · ')
       : movement.names[input.type]+' · 按 '+input.period+' 收盘生成'+(cache.stepLabel?' · '+cache.stepLabel:'');
    canvas.setAttribute('aria-label',title+'；'+(cache.message||data.length+' 柱'));
    ctx.fillText(title,10,21,Math.max(20,width-88));
    geometry = null;
    const top = 42, bottom = height-(input.replayAt ? 115 : 45), left = 8, right = width-77;
    if (bottom<=top || right<=left) return;
    if (!data.length) {
      ctx.fillText(cache.message || '已收盘行情尚未达到生成条件',10,54,Math.max(30,width-20));
      return;
    }
    const visible = Math.min(count,data.length);
    offset = clamp(offset,0,data.length-visible);
    const end = data.length-offset;
    const columns = data.slice(end-visible,end);
    const min = Math.min(...columns.map(column=>column.low));
    const max = Math.max(...columns.map(column=>column.high));
    const pad = Math.max(max-min,Math.abs(max)*.015)*.08;
    const low = min-pad, high = max+pad, step = (right-left)/columns.length;
    const y = price => bottom-(price-low)/(high-low)*(bottom-top);
    const x = index => left+(index+.5)*step;
    geometry = {columns,x,y,step,top,bottom,left,right};
    ctx.lineWidth = 1;
    for (let i=0;i<=5;i++) {
      const price = low+(high-low)*i/5, py=y(price);
      ctx.strokeStyle='#282c34';segment(left,py,right,py);
      ctx.fillStyle='#a4adbb';ctx.fillText(number(price),right+5,py+4);
    }
    drawPrices(geometry);
    ctx.fillStyle='#a4adbb';ctx.font='11px Segoe UI';
    const stride = Math.max(1,Math.ceil(90/step));
    let lastLabel;
    for (let i=0;i<columns.length;i+=stride) {
      const label = fromTape(input.type)?columns[i].date.slice(5,19).replace('T',' '):columns[i].date.slice(0,16);
      if (lastLabel === label || x(i)+84>right) continue;
      ctx.fillText(label,x(i),bottom+17);
      lastLabel = label;
    }
    if (hover && hover.x>=left && hover.x<right && hover.y>=top && hover.y<=bottom) {
      const index = clamp(Math.floor((hover.x-left)/step),0,columns.length-1);
      const column = columns[index];
      ctx.strokeStyle='#687285';
      segment(x(index),top,x(index),bottom);
      segment(left,hover.y,right,hover.y);
      ctx.fillStyle='#b9c6db';
      const label=fromTape(input.type)
        ? `${column.start} ～ ${column.date} · ${column.count} 笔 · ${stateNames[column.state]} · O ${number(column.open)} H ${number(column.high)} L ${number(column.low)} C ${number(column.close)}`
        : `${column.date} · ${number(column.open)} → ${number(column.close)}`;
      ctx.fillText(label,10,37,Math.max(20,width-20));
    }
  }

  window.aplusRenderPriceMovement = options => {
    if(owner!==currentOwner()){owner=currentOwner();tape=null;++importId;cache=null;}
    if (!Object.hasOwn(movement.names,options.type)) {
      panel.hidden = true;
      input = null;
      geometry = null;
      return;
    }
    input = options;
    panel.hidden = false;
    prepare(options);
    paint();
  };
  window.aplusTradeTapeSettings=importControls;
  window.aplusRefreshPriceMovement = () => {if (input && prepare(input)) paint();};
  window.aplusPriceMovementCanvas = () => panel.hidden ? null : canvas;

  canvas.addEventListener('wheel',event=>{
    if (!geometry) return;
    event.preventDefault();
    const next = clamp(Math.round(count*(event.deltaY > 0 ? 1.2 : .82)),5,600);
    const ratio = clamp((event.offsetX-geometry.left)/(geometry.right-geometry.left),0,1);
    const relativeShift = (Math.min(count,data.length)-Math.min(next,data.length))*(1-ratio);
    if (offset > 0) offset += Math.round(relativeShift);
    count = next;
    paint();
  },{passive:false});
  canvas.addEventListener('pointerdown',event=>{
    if (!geometry || event.button !== 0) return;
    drag={x:event.clientX,offset,step:geometry.step};
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener('pointermove',event=>{
    if (!input) return;
    hover={x:event.offsetX,y:event.offsetY};
    if (drag) offset=drag.offset+Math.round((event.clientX-drag.x)/drag.step);
    paint();
  });
  for (const name of ['pointerup','pointercancel','lostpointercapture']) {
    canvas.addEventListener(name,()=>{drag=null;});
  }
  canvas.addEventListener('pointerleave',()=>{hover=null;if(input)paint();});
  canvas.addEventListener('dblclick',()=>{if(input){offset=0;count=90;paint();}});
  panel.querySelector('button').addEventListener('click',()=>openChartStyleSettings());
})();
