(() => {
  const panel = document.querySelector('#priceMovementView');
  const canvas = panel.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const movement = window.AplusPriceMovement;
  const number = value => Number(value.toPrecision(8)).toString();
  const clamp = (value,low,high) => Math.min(high,Math.max(low,value));
  let input, cache, data = [], count = 90, offset = 0, hover = null, drag = null, geometry;

  function prepare(dataSource) {
    const {type,settings,rows,unit,lastIndex,dailyEnd,replayAt,closeDates,identity} = dataSource;
    const evidence = movement.closeEvidence(chartBoot,unit);
    const closed = movement.eligibleCount(rows,unit,lastIndex,closeDates,replayAt,Date.now(),dailyEnd,evidence);
    const first = rows[0];
    const box = Number(settings[type+'_box']) || movement.defaultBox(rows,Number(dataSource.tick));
    const lines = clamp(Math.round(Number(settings.lineBreak_lines) || 3),1,20);
    const reversal = clamp(Math.round(Number(settings.pointFigure_reversal) || 3),1,20);
    const key = [identity,unit,type,box,lines,reversal].join(':');
    const tail = rows[closed-1];
    if (cache?.key === key && cache.first === first && cache.tail === tail && cache.closed === closed &&
        cache.evidence?.date === evidence?.date && cache.evidence?.close === evidence?.close) return false;
    if (cache?.key !== key || cache.closed > closed) {offset = 0; hover = null; drag = null;}
    cache = {key,first,tail,closed,box,evidence};
    try {
      data = movement.build(type,rows,closed,{box,lines,reversal},evidence);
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
      if (input.type === 'pointFigure') {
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
    const title = movement.names[input.type]+' · 按 '+input.period+' 收盘生成';
    ctx.fillText(title,10,21,Math.max(20,width-88));
    geometry = null;
    const top = 42, bottom = height-(input.replayAt ? 115 : 45), left = 8, right = width-77;
    if (bottom<=top || right<=left) return;
    if (!data.length) {
      ctx.fillText(cache.message || '已收盘行情尚未达到生成条件',10,54);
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
      const label = columns[i].date.slice(0,16);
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
      ctx.fillText(`${column.date} · ${number(column.open)} → ${number(column.close)}`,10,37);
    }
  }

  window.aplusRenderPriceMovement = options => {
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
