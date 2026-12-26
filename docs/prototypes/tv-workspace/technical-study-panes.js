(() => {
  const {definitions,normalize,project}=AplusTechnicalStudies;
  let cache;
  const format=value=>Number.isFinite(value) ? Number(value.toPrecision(5)).toString() : '—';

  function data(settings,rows,latest,market) {
    if (settings.indicators_visible===false || !settings.technical_studies) return [];
    const inputs=Object.keys(definitions).map(kind=>[kind,normalize(kind,settings.technical_studies[kind] || {})])
      .filter(([,options])=>options.enabled).sort((a,b)=>a[1].paneOrder-b[1].paneOrder);
    if (!inputs.length) return [];
    const selected=inputs.map(([,options])=>options.timeframe)
      .filter(unit=>unit!=='chart' && unit!==market.unit);
    const observesClose=selected.length || inputs.some(([kind,options])=>(kind==='rsi' && options.divergence) || kind==='ichimoku' || ['dailyPivots','weeklyPivots','monthlyPivots'].includes(kind));
    const key=JSON.stringify([inputs,market.unit,market.referenceDay,
      observesClose ? market.replayAt || Math.floor(market.now/60000) : null]);
    const refs=[market.calendar,market.external,...selected.flatMap(unit=>{
      const source=market.history?.[unit]?.length ? market.history[unit] : market.series?.[unit];
      return [source,source?.length,source?.[0],source?.at(-1)];
    })];
    const first=rows[0],last=rows[latest];
    if (cache?.key===key && cache.rows===rows && cache.first===first && cache.last===last && cache.latest===latest
        && refs.every((value,index)=>cache.refs[index]===value)) {
      return cache.data;
    }
    const prefix=rows.slice(0,latest+1);
    const calculated=inputs.map(([id,options])=>({id,label:definitions[id].label,collapsed:options.collapsed,scalePct:options.scalePct,...project(id,prefix,options,market)}));
    cache={key,rows,first,last,latest,refs,data:calculated};
    return calculated;
  }

  function domain(study,begin,end) {
    if (study.bounds) return study.bounds;
    let low=Infinity,high=-Infinity;
    for (const plot of study.plots) {
      const values=plot.drawValues||plot.values;
      const extra=study.observed===end && plot.drawValues && typeof RIGHT_MARGIN_BARS==='number'?RIGHT_MARGIN_BARS:0;
      for (let i=begin;i<Math.min(end+extra,values.length);i++) {
        const value=values[i];
        if (!Number.isFinite(value)) continue;
        low=Math.min(low,value);
        high=Math.max(high,value);
      }
    }
    if (study.includeLevels && study.levels?.length) {
      low=Math.min(low,...study.levels);
      high=Math.max(high,...study.levels);
    }
    if (!Number.isFinite(low)) return [0,1];
    if (study.levels?.includes(0)) {low=Math.min(low,0);high=Math.max(high,0);}
    const pad=Math.max(high-low,Math.abs(high)*.1,.00001)*.09;
    return [Math.max(study.floor ?? -Infinity,low-pad),high+pad];
  }

  function layout(settings,rows,latest,visible,top,bottom,market={}) {
    const studies=data(settings,rows,latest,market);
    if (!studies.length) return [];
    const budget=Math.max(0,Math.floor((bottom-top)*.52));
    const header=Math.min(18,Math.floor(budget/studies.length));
    if (header<1) return [];
    const folded=studies.filter(s=>s.collapsed).length;
    const largeHeight=Math.min(96,Math.floor((budget-folded*header)/Math.max(1,studies.length-folded)));
    let cursor=bottom-(folded*header+(studies.length-folded)*largeHeight);
    return studies.map(study=>{
      const height=study.collapsed?header:largeHeight;
      const paneTop=cursor;cursor+=height;
      const [min,max]=domain(study,visible.begin,visible.end);
      const mid=(min+max)/2,span=(max-min)*50/study.scalePct;
      const low=mid-span,high=mid+span;
      const title=height>=29 ? 13 : 2;
      const y=value=>paneTop+height-3-(value-low)/(high-low)*(height-title-4);
      return {...study,top:paneTop,bottom:paneTop+height,height,y,low,high};
    });
  }

  function drawDivergences(ctx,view,pane) {
    if (!pane.divergences?.length) return;
    ctx.save();
    ctx.font='10px Segoe UI';
    ctx.textAlign='center';
    ctx.lineWidth=1.6;
    for (const event of pane.divergences) {
      if (event.pivot>=view.end || event.confirmed<view.begin) continue;
      const x=view.xGlobal(event.pivot),y=pane.y(event.value);
      const bullish=event.side==='bullish';
      ctx.strokeStyle=ctx.fillStyle=bullish ? '#5fc6a2' : '#f58b98';
      if (event.previous>=0) {
        ctx.beginPath();ctx.moveTo(view.xGlobal(event.previous),pane.y(event.previousValue));ctx.lineTo(x,y);ctx.stroke();
      }
      ctx.beginPath();ctx.arc(x,y,2.5,0,Math.PI*2);ctx.fill();
      if (pane.height>=38 && event.pivot>=view.begin) {
        const labelY=Math.max(pane.top+23,Math.min(pane.bottom-3,y+(bullish ? 12 : -6)));
        ctx.fillText(bullish ? '底背离' : '顶背离',x,labelY);
      }
    }
    ctx.restore();
  }

  function drawEnd(pane,view,values){
    if(pane.observed!==view.end)return view.end;
    const room=Math.max(0,Math.ceil((view.width-view.right-view.xGlobal(view.end-1))/view.candleWidth));
    return Math.min(values.length,view.end+room);
  }
  function drawCloud(ctx,view,pane) {
    const a=pane.plots[2].drawValues,b=pane.plots[3].drawValues;
    const patch=(x1,y1,z1,x2,y2,z2,bull)=>{
      ctx.fillStyle=bull?'rgba(77,174,145,.23)':'rgba(212,128,137,.23)';
      ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.lineTo(x2,z2);ctx.lineTo(x1,z1);ctx.closePath();ctx.fill();
    };
    for(let i=Math.max(1,view.begin);i<drawEnd(pane,view,a);i++){
      const q=a[i-1],r=b[i-1],s=a[i],t=b[i];
      if(![q,r,s,t].every(Number.isFinite))continue;
      const x=view.xGlobal(i-1),z=view.xGlobal(i),p=q-r,n=s-t;
      if(p*n<0){
        const f=p/(p-n),m=x+(z-x)*f,y=pane.y(q+(s-q)*f);
        patch(x,pane.y(q),pane.y(r),m,y,y,p>0);patch(m,y,y,z,pane.y(s),pane.y(t),n>0);
      } else patch(x,pane.y(q),pane.y(r),z,pane.y(s),pane.y(t),p+n>=0);
    }
  }

  function draw(ctx,view) {
    const right=view.width-view.right;
    for (const pane of view.technicalPanes || []) {
      ctx.save();
      const titleSize=pane.height<29 ? 9 : 11;
      ctx.font=titleSize+'px Segoe UI';
      ctx.textAlign='left';
      ctx.strokeStyle='#363b47';
      ctx.beginPath();ctx.moveTo(view.left,pane.top+.5);ctx.lineTo(view.width,pane.top+.5);ctx.stroke();
      if (pane.collapsed || pane.height<13) {
        ctx.beginPath();ctx.rect(view.left,pane.top,view.width-view.left,pane.height);ctx.clip();
        ctx.fillStyle='#c8d0df';ctx.fillText((pane.collapsed?'▸ ':'')+pane.label,view.left+5,pane.top+Math.min(12,pane.height-1));
        ctx.restore();continue;
      }
      ctx.save();
      ctx.beginPath();ctx.rect(view.left,pane.top+1,view.plotWidth,pane.height-1);ctx.clip();
      ctx.strokeStyle='#657087';
      ctx.setLineDash([3,3]);
      for (const line of pane.levels || []) {
        const y=pane.y(line);
        ctx.beginPath();ctx.moveTo(view.left,y);ctx.lineTo(right,y);ctx.stroke();
      }
      ctx.setLineDash([]);
      if(pane.cloud)drawCloud(ctx,view,pane);
      for (const plot of pane.plots) {
        let started=false;
        const zero=pane.y(0),width=Math.max(1,view.candleWidth*.64);
        ctx.beginPath();
        const coords=plot.drawValues||plot.values, end=plot.drawValues?drawEnd(pane,view,coords):view.end;
        for (let i=view.begin;i<end;i++) {
          const value=coords[i];
          if (!Number.isFinite(value)) {started=false;continue;}
          const x=view.xGlobal(i),y=pane.y(value);
          if (plot.histogram) {
            ctx.fillStyle=value>=0 ? '#4aa79f' : '#c77d86';
            ctx.fillRect(x-width/2,Math.min(zero,y),width,Math.abs(y-zero));
          } else if(pane.sessionLevels){
            // Separate price levels by session; never connect a missing or new week diagonally.
            ctx.moveTo(x-view.candleWidth/2,y);ctx.lineTo(x+view.candleWidth/2,y);
          } else {
            if (started)ctx.lineTo(x,y);else ctx.moveTo(x,y);
            started=true;
          }
        }
        if(!plot.histogram){ctx.strokeStyle=plot.color;ctx.lineWidth=1.3;ctx.stroke();}
      }
      drawDivergences(ctx,view,pane);
      ctx.restore();
      ctx.fillStyle='#c8d0df';
      const index=view.end-1;
      const values=pane.plots.map(plot=>plot.label+' '+format(plot.values[index])).join('   ');
      const latest=pane.divergences?.findLast(event=>event.confirmed===index);
      const confirmation=latest ? (latest.side==='bullish' ? '底背离确认' : '顶背离确认') : '';
      const title=[pane.label,pane.period,confirmation,pane.notice || (pane.unavailable ? '未载入' : '')].filter(Boolean).join(' · ');
      const legend=pane.height>=29 && !pane.unavailable ? title+'    '+values : title;
      if (pane.height<29) {
        const width=Math.min(view.plotWidth-8,ctx.measureText(legend).width+5);
        ctx.fillStyle='#141924dd';ctx.fillRect(view.left+3,pane.top+1,width,titleSize+2);
        ctx.fillStyle='#c8d0df';
      }
      ctx.fillText(legend,view.left+5,pane.top+titleSize+2,Math.max(1,view.plotWidth-10));
      if (pane.height>=36) {
        ctx.fillStyle='#929caf';
        const ticks=pane.scalePct===100 && pane.bounds ? pane.bounds : [pane.high,...(pane.levels||[]).filter(v=>v>pane.low&&v<pane.high),pane.low];
        let lastY=-Infinity;
        for (const yValue of [...new Set(ticks)].sort((a,b)=>b-a)) {
          const y=pane.y(yValue);
          if (y-lastY<12) continue;
          ctx.fillText(format(yValue),right+5,Math.min(y+4,pane.bottom-2),Math.max(1,view.right-8));
          lastY=y;
        }
      }
      ctx.restore();
    }
  }

  function primary(pane,index) {
    return format(pane.plots.find(plot=>!plot.histogram)?.values[index]);
  }

  function marketContext() {
    return {
      unit:activeTimeframeUnit, series:chartBoot.series, history:chartBoot.minuteHistory,
      closeDates:chartBoot.seriesCloseDates, closeMinute:chartBoot.barClock?.sessions.at(-1)?.[1],
      referenceDay:chartBoot.dailyReference?.date,calendar:chartBoot.studyCalendar,external:chartBoot.externalMarket,
      replayAt: linkedReplayCutoff || (replayActive
        ? replayCutoffDate || bars[replayIndex]?.closeDate || bars[replayIndex]?.date : null),
      now:Date.now()
    };
  }

  function readouts() {
    const last = Math.min(replayIndex, bars.length - 1);
    if (last < 0) return [];
    return data(indicatorSettings, bars, last, marketContext()).flatMap(study =>
      study.plots.map(plot => ({
        label: `${study.label} · ${plot.label}（${study.period}）`,
        values: plot.values,
      })));
  }

  const at=(view,y)=>view.technicalPanes?.find(pane=>y>=pane.top && y<pane.bottom);
  window.aplusTechnicalPanes={layout,draw,primary,at,marketContext,readouts};
})();
