// Runs in the real materialized chart page, using only the test's synthetic quotes.
(() => {
  const check=(ok,msg)=>{if(!ok)throw Error(msg);};
  const day='2026-11-05', m1=[], m5=[];
  for (let group=0;group<4;group++) {
    const pair=group===1?[80,800]:group===2?[800,0]:[800,80], parts=[];
    for (let i=0;i<5;i++) {
      const open=i===1?18:10, close=i===0?18:10;
      parts.push({date:day+' 09:'+String(31+group*5+i),open,close,low:Math.min(open,close),
        high:Math.max(open,close),volume:pair[i]||0});
    }
    m1.push(...parts);
    m5.push({date:parts.at(-1).date,open:10,close:10,low:10,high:18,volume:pair[0]+pair[1]});
  }
  const original={series:chartBoot.series,history:chartBoot.minuteHistory,live:chartBoot.live,
    type:indicatorSettings.chart_type,options:indicatorSettings.session_profile,unit:activeTimeframeUnit,
    count:viewCount,offset:viewOffset,margin:RIGHT_MARGIN_BARS};
  const ctx=baseCanvas.getContext('2d'), fill=ctx.fillRect, text=ctx.fillText;
  const strokes=[],notes=[];
  ctx.fillRect=function(x,y,w,h){
    if(['#35dac7','#ff838d'].includes(this.fillStyle))strokes.push([this.fillStyle,x,y,w,h]);
    return fill.call(this,x,y,w,h);
  };
  ctx.fillText=function(v,...rest){notes.push(String(v));return text.call(this,v,...rest);};
  function paint(){strokes.length=0;notes.length=0;renderWorkspace();}
  function paintCounts(up,down,msg){
    paint();check(strokes.filter(s=>s[0]==='#35dac7').length===up &&
      strokes.filter(s=>s[0]==='#ff838d').length===down,msg+': '+JSON.stringify(strokes));
  }
  function form(){
    document.querySelector('[title="技术指标"]').click();
    const item=[...document.querySelectorAll('#chartControlBody button')].find(b=>b.textContent==='会话成交量分布与 TPO');
    check(item,'missing settings entry');item.click();
    return document.querySelector('#chartControlBody form');
  }
  try {
    chartBoot.series={...original.series,m1,m5};chartBoot.minuteHistory={};
    chartBoot.live={source:'腾讯分钟行情',stale:true};
    indicatorSettings.session_profile={bins:8,area:70,imbalance:300};
    indicatorSettings.chart_type='footprint';
    check(switchProductionTimeframe('m5',false),'m5 switch');
    RIGHT_MARGIN_BARS=2;viewCount=4;viewOffset=0;
    paintCounts(0,0,'old settings must default off');
    let f=form();
    check(!f.elements.stacked.checked && f.elements.stack_levels.valueAsNumber===3,'new defaults');
    f.elements.stacked.checked=true;f.elements.stack_levels.value='1';
    check(!f.checkValidity(),'below minimum accepted');f.requestSubmit();
    check(!indicatorSettings.session_profile.stacked,'invalid applied');
    f.elements.stack_levels.value='4';f.requestSubmit();
    paintCounts(2,1,'normal zoom, both sides and zero comparison');
    const view=baseCanvas._view,up=strokes[0],down=strokes[1];
    check(up[1]>view.xGlobal(0) && down[1]<view.xGlobal(1) &&
      up[1]+up[3]<=view.xGlobal(0)+view.candleWidth/2 &&
      down[1]>=view.xGlobal(1)-view.candleWidth/2,'stack was not on its originating side/bar');
    check(Math.abs(up[2]-Math.min(view.y(11),view.y(18)))<.01 &&
      Math.abs(up[4]-Math.abs(view.y(11)-view.y(18)))<.01,'wrong price extent');
    f=form();check(f.elements.stacked.checked && f.elements.stack_levels.valueAsNumber===4 &&
      f.elements.bins.valueAsNumber===8 && f.elements.imbalance.valueAsNumber===300,'settings round trip');
    f.elements.stack_levels.value='8';f.requestSubmit();paintCounts(0,0,'seven < eight');
    f=form();f.elements.stack_levels.value='3';f.requestSubmit();
    viewCount=260;paintCounts(2,1,'compact zoom');
    check(baseCanvas._view.candleWidth<18 && !notes.some(t=>t.startsWith('Δ ')) &&
      notes.some(t=>t.includes('本柱连续失衡 ≥3 档')),'compact legend');
    viewCount=2400;paintCounts(2,1,'subpixel candles');
    const tiny=baseCanvas._view;
    check(strokes.every(r=>r[3]>0 && r[3]<=tiny.candleWidth/2),'compact mark spilled across sides');
    chartBoot.series.m1=[...m1,m1.at(-1)];
    paintCounts(0,0,'duplicate in exposed live source');
    enterReplay(0);
    paintCounts(1,0,'09:35 replay must not see later duplicate or down stack');
    check(replayIndex===0 && notes.some(t=>t.includes('1分行情估算')),'replay provenance');
    chartBoot.series.m1=[...m1,m1[0]];paintCounts(0,0,'exposed duplicate in replay');
    chartBoot.series.m1=m1;leaveReplay(false);
    chartBoot.series.m1=m1.map((r,i)=>i===0?{...r,volume:r.volume+1}:r);
    paintCounts(1,1,'unmatched bar');
    chartBoot.series.m1=m1.map((r,i)=>i===5?{...r,volumePartial:true}:r);
    paintCounts(2,0,'partial lower source');
    chartBoot.series.m1=[];paintCounts(0,0,'no lower samples');
    check(notes.some(t=>t.includes('足迹缺少可核对的低周期数据')),'missing-data notice');
    return true;
  } finally {
    ctx.fillRect=fill;ctx.fillText=text;
    if(replayActive)leaveReplay(false);
    closeWorkspaceModal();chartBoot.series=original.series;chartBoot.minuteHistory=original.history;
    chartBoot.live=original.live;indicatorSettings.chart_type=original.type;indicatorSettings.session_profile=original.options;
    RIGHT_MARGIN_BARS=original.margin;switchProductionTimeframe(original.unit,false);
    viewCount=original.count;viewOffset=original.offset;renderWorkspace();savePrototypeState();
  }
})()
