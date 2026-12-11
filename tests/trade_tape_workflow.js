// Runs in the real isolated WebView2 fixture, entered via the Tk menu.
(async()=>{
  const check=(ok,msg)=>{if(!ok)throw Error(msg);};
  const panel=document.querySelector('#priceMovementView'), surface=panel.querySelector('canvas');
  const dom=()=>document.querySelector('#chartControlBody');
  const canvasTitle=()=>surface.getAttribute('aria-label')||'';
  const status=()=>dom().querySelector('[data-tape-status]').textContent;
  const choose=async(text,expected)=>{
    const f=dom().querySelector('input[type=file]'),dt=new DataTransfer();
    dt.items.add(new File([text],'isolated-trades.csv',{type:'text/csv'}));
    f.files=dt.files;f.dispatchEvent(new Event('change',{bubbles:true}));
    for(let k=0;k<80&&!status().includes(expected);k++)await new Promise(r=>setTimeout(r,20));
    check(status().includes(expected),'import status: '+status());
  };
  const count=n=>check(canvasTitle().endsWith('；'+n+' 柱'),canvasTitle()+' expected '+n);
  const set=(selector,value)=>{
    const box=dom().querySelector(selector);
    if(box.type==='checkbox')box.checked=value;else box.value=value;
    box.dispatchEvent(new Event('change',{bubbles:true}));
  };
  const drawState=JSON.stringify(userObjects),baseClose=bars.at(-1).close;
  const sym=chartBoot.symbol,day=chartBoot.series.daily.at(-3).date;
  const h='symbol,source,adjustment,tick_size,session,time,seq,price\n';
  const make=(seq,sec,price)=>[sym,'synthetic-review','raw',chartBoot.priceStep,day,day+'T10:00:'+sec+'+08:00',seq,price].join(',');
  const raw=h+[make(1,'00',10),make(2,'00',10.02),make(3,'02',10.01),make(4,'05',10.05),make(5,'09',10.06)].join('\n');
  check(!panel.hidden&&surface.width>100,'production event canvas');
  check(chartBoot.adjustment!=='不复权','vary underlying adjustment');
  if(indicatorSettings.chart_type==='range'){
    check(canvasTitle().includes('没有逐笔明细'),'no OHLC substitution');
    panel.querySelector('button').click();set('input[type=number]',2);
    await choose(raw,'用户标注来源');count(3);
    check(canvasTitle().includes('不复权')&&canvasTitle().includes('synthetic-review'),'raw provenance on snapshot');
    const good=surface.toDataURL('image/png');
    await choose(raw.replace(sym,'wrong-symbol'),'未导入');count(3);
    check(status().includes('保留此前')&&surface.toDataURL('image/png')===good,'bad import is not destructive');
    set('input[type=checkbox]',false);count(2);set('input[type=checkbox]',true);
    closeWorkspaceModal();
    const snapshot=cleanSnapshotCanvas();check(snapshot.width===surface.width,'snapshot uses independent layer');
    setLinkedReplayClock(day+' 09:59');
    check(canvasTitle().includes('当前时点没有可见成交'),'no future samples or count before tape');
    setLinkedReplayClock(day+' 10:00:00');count(1);check(!canvasTitle().includes('3 柱'),'same-time replay prefix');
    setLinkedReplayClock(day+' 10:00:03');count(2);
    setLinkedReplayClock(null);count(3);
  }else if(indicatorSettings.chart_type==='tradeTicks'){
    panel.querySelector('button').click();set('input[type=number]',2);count(3);
    set('input[type=checkbox]',false);count(2);
    set('input[type=checkbox]',true);closeWorkspaceModal();
  }else if(indicatorSettings.chart_type==='tradeSeconds'){
    panel.querySelector('button').click();set('input[type=number]',5);count(2);
    set('input[type=checkbox]',false);count(1);
    set('input[type=checkbox]',true);count(2);
    const forget=[...dom().querySelectorAll('button')].find(b=>b.textContent.includes('清除本图格'));
    forget.click();check(canvasTitle().includes('没有逐笔明细')&&forget.disabled,'clear local tape');
    closeWorkspaceModal();
  }else throw Error('wrong native type');
  check(drawState===JSON.stringify(userObjects)&&bars.at(-1).close===baseClose,'underlying bars/drawings unmodified');
  return true;
})().then(()=>{window.aplusTestTapeResult={ok:true};},err=>{window.aplusTestTapeResult={error:String(err.stack||err)};}); true
