/* Manual XABCD. Only canonical price/time anchors determine geometry and ratios. */
window.AplusXabcd = (() => {
  const names = 'XABCD';
  const hint = '请在已知 K 线上按时间从左到右交替选择高低点，不能同柱或同价';
  // Treat an anchor made on a date-only bar as known only at day's end, never
  // at midnight in a minute replay. Parse exchange-local clocks consistently.
  function instant(date) {
    if (typeof date !== 'string') return NaN;
    if (/^\d{4}-\d{2}-\d{2}$/.test(date)) return Date.parse(date+'T23:59:59.999Z');
    const iso = date.replace(' ', 'T');
    return Date.parse(iso + (/(Z|[+-]\d\d:\d\d)$/i.test(iso) ? '' : 'Z'));
  }
  function valid(points, complete=true) {
    if (!Array.isArray(points) || points.length < 1 || points.length > 5 || (complete && points.length !== 5)) return false;
    let lastTime = -Infinity, direction = 0;
    return points.every((p,i) => {
      const time = instant(p?.date), sign = i ? Math.sign(p?.value - points[i-1].value) : 0;
      const ok = Number.isFinite(p?.value) && p.value > 0 && Number.isInteger(p.index) &&
        Number.isFinite(time) && time > lastTime &&
        (!i || (p.index > points[i-1].index && sign !== 0 && sign !== direction));
      lastTime=time; direction=sign;
      return ok;
    });
  }
  function known(points, rows, last, cutoff) {
    return points.every(p => p.index >= 0 && p.index <= last && rows[p.index] &&
      (!cutoff || instant(p.date) <= instant(cutoff)));
  }
  function available(object, rows, last, cutoff) {
    return valid(object.points) && known(object.points,rows,last,cutoff) &&
      (!cutoff || (instant(object.createdAtDate) <= instant(cutoff) &&
        (!object.patternEditedAt || instant(object.patternEditedAt) <= instant(cutoff))));
  }
  function ratios(points) {
    const [x,a,b,c,d]=points.map(p=>p.value);
    const pairs = [[b-a,a-x],[c-b,b-a],[d-c,c-b],[d-a,a-x]];
    return pairs.map(([num,den]) => den && Number.isFinite(num/den) ? Math.abs(num/den) : null);
  }
  function draw(ctx,view,object,draft,segment) {
    const points=object.points, xy=points.map(p=>[view.xGlobal(p.index),view.y(p.value)]);
    ctx.save(); ctx.beginPath();
    for(const [i,[x,y]] of xy.entries()){
      if(i){ctx.lineTo(x,y);if(!draft)segment(object.id,...xy[i-1],x,y);}else ctx.moveTo(x,y);
    }
    ctx.stroke(); ctx.setLineDash([]); ctx.textAlign='center'; ctx.lineWidth=3;
    ctx.strokeStyle='#17191e'; ctx.font='bold 12px Segoe UI, sans-serif';
    const label=(s,x,y)=>{ctx.strokeText(s,x,y);ctx.fillText(s,x,y);};
    for(const [i,[x,y]] of xy.entries()){
      const neighbor=i?points[i-1]:points[1];
      const above=!neighbor || points[i].value>neighbor.value;
      label(names[i],x,y+(above?-8:16));
    }
    if(!draft && object.showRatios!==false){
      ctx.font='11px Segoe UI, sans-serif';
      const labels=['AB/XA','BC/AB','CD/BC','AD/XA'];
      ratios(points).forEach((r,i)=>{
        if(r===null)return;
        const p=xy[i+1],q=xy[Math.min(i+2,4)];
        const offset=i===3?(points[4].value>points[3].value?-24:32):-5;
        label(labels[i]+' '+r.toFixed(3),(p[0]+q[0])/2,(p[1]+q[1])/2+offset);
      });
    }
    ctx.restore();
  }
  return {names,hint,instant,valid,known,available,ratios,draw};
})();
