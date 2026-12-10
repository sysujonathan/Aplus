/* Manual named paths. Only canonical price/time anchors determine geometry and ratios. */
window.AplusXabcd = (() => {
  // Logical IDs are persisted under the existing versioned path format.
  // Do not infer harmonic thresholds, trend confirmation or trade signals.
  const specs = Object.freeze({
    xabcd: {labels:[...'XABCD'], title:'XABCD 形态'},
    abcd: {labels:[...'ABCD'], title:'ABCD 形态'},
    headShoulders: {labels:['起点','左肩','颈1','头','颈2','右肩','终点'], title:'头肩形态'}
  });
  const isType = key => Object.hasOwn(specs,key);
  const labels = key => specs[key]?.labels || [];
  const names = 'XABCD';
  const hint = '请在已知 K 线上按时间从左到右交替选择高低点，不能同柱或同价';
  // Treat an anchor made on a date-only bar as known only at day's end, never
  // at midnight in a minute replay. Parse exchange-local clocks consistently.
  const hintFor = kind => kind==='headShoulders' ? hint+'；正／反向头部均须严格超出两个肩部' : hint;
  function instant(date) {
    if (typeof date !== 'string') return NaN;
    if (/^\d{4}-\d{2}-\d{2}$/.test(date)) return Date.parse(date+'T23:59:59.999Z');
    const iso = date.replace(' ', 'T');
    return Date.parse(iso + (/(Z|[+-]\d\d:\d\d)$/i.test(iso) ? '' : 'Z'));
  }
  function valid(points, complete=true, kind='xabcd') {
    const count=labels(kind).length;
    if (!Array.isArray(points) || points.length < 1 || points.length > count || (complete && points.length !== count)) return false;
    let lastTime = -Infinity, direction = 0;
    const zigzag=points.every((p,i) => {
      const time = instant(p?.date), sign = i ? Math.sign(p?.value - points[i-1].value) : 0;
      const ok = Number.isFinite(p?.value) && p.value > 0 && Number.isInteger(p.index) &&
        Number.isFinite(time) && time > lastTime &&
        (!i || (p.index > points[i-1].index && sign !== 0 && sign !== direction));
      lastTime=time; direction=sign;
      return ok;
    });
    if(!zigzag || kind!=='headShoulders' || points.length<4)return zigzag;
    // Pivot 1 is a shoulder, 3 the head, and 5 the opposite shoulder.
    // The inverse shape follows from the same signed inequalities. No
    // numerical symmetry threshold or "breakout" is imposed on the last leg.
    const side=Math.sign(points[1].value-points[0].value), head=points[3].value;
    return side*(head-points[1].value)>0 &&
      (points.length<6 || side*(head-points[5].value)>0);
  }
  function known(points, rows, last, cutoff) {
    return points.every(p => p.index >= 0 && p.index <= last && rows[p.index] &&
      (!cutoff || instant(p.date) <= instant(cutoff)));
  }
  function available(object, rows, last, cutoff) {
    return valid(object.points,true,object.path_pattern) && known(object.points,rows,last,cutoff) &&
      (!cutoff || (instant(object.createdAtDate) <= instant(cutoff) &&
        (!object.patternEditedAt || instant(object.patternEditedAt) <= instant(cutoff))));
  }
  function ratios(points) {
    const [x,a,b,c,d]=points.map(p=>p.value);
    const pairs = [[b-a,a-x],[c-b,b-a],[d-c,c-b],[d-a,a-x]];
    return pairs.map(([num,den]) => den && Number.isFinite(num/den) ? Math.abs(num/den) : null);
  }
  function abcdRatios(points) {
    const [a,b,c,d]=points.map(p=>p.value), [ta,tb,tc,td]=points.map(p=>instant(p.date));
    // Durations use canonical elapsed clock time (including non-trading
    // intervals), never the distance in screen pixels or projected bar count.
    return [[c-b,b-a],[d-c,c-b],[d-c,b-a],[td-tc,tb-ta]].map(([n,k])=>
      k && Number.isFinite(n/k) ? Math.abs(n/k) : null);
  }
  function draw(ctx,view,object,draft,segment) {
    const kind=object.path_pattern||'xabcd', letters=labels(kind);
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
      label(letters[i],x,y+(above?-8:16));
    }
    if(!draft && kind==='xabcd' && object.showRatios!==false){
      ctx.font='11px Segoe UI, sans-serif';
      const labels=['AB/XA','BC/AB','CD/BC','AD/XA'];
      ratios(points).forEach((r,i)=>{
        if(r===null)return;
        const p=xy[i+1],q=xy[Math.min(i+2,4)];
        const offset=i===3?(points[4].value>points[3].value?-24:32):-5;
        label(labels[i]+' '+r.toFixed(3),(p[0]+q[0])/2,(p[1]+q[1])/2+offset);
      });
    }
    if(!draft && kind==='abcd' && object.showRatios!==false){
      const rs=abcdRatios(points), tags=['BC/AB','CD/BC','CD/AB','历时 CD/AB'];
      ctx.font='11px Segoe UI, sans-serif';
      // Put the two cross-leg values on different sides of the last pivot.
      const positions=[[1,2,-4],[2,3,-4],[3,3,points[3].value>points[2].value?-22:28],
                       [3,3,points[3].value>points[2].value?-36:42]];
      rs.forEach((r,i)=>{if(r===null)return;const [a,b,dy]=positions[i];
        label(tags[i]+' '+r.toFixed(3),(xy[a][0]+xy[b][0])/2,(xy[a][1]+xy[b][1])/2+dy);});
    }
    if(kind==='headShoulders' && xy.length>=5 && object.showNeckline!==false){
      // Only the observed interval between the two hand-placed neck points:
      // no projection, automatic confirmation, price target, or new trade.
      const [x1,y1]=xy[2],[x2,y2]=xy[4];
      ctx.strokeStyle=object.color||'#39a5b2';ctx.lineWidth=1;ctx.setLineDash([5,4]);
      ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
      if(!draft)segment(object.id,x1,y1,x2,y2);
      ctx.setLineDash([]);ctx.strokeStyle='#17191e';ctx.lineWidth=3;ctx.font='11px Segoe UI, sans-serif';
      label('颈线',(x1+x2)/2,(y1+y2)/2-5);
    }
    ctx.restore();
  }
  return {names,hint,instant,valid,known,available,ratios,abcdRatios,draw,isType,labels,hintFor};
})();
