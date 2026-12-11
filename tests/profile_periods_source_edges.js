(days => {
  // The control uses the intact, already-read public sample. Contrasts below
  // are local cloned rows, never described as corrections supplied by the exchange.
  const data=chartBoot.minuteHistory.m1||chartBoot.series.m1,
    m5=chartBoot.minuteHistory.m5||chartBoot.series.m5, clock=chartBoot.barClock.sessions,
    model=AplusCustomProfiles,src=AplusSessionProfile,minute=AplusVolumeProfile.minuteStamp;
  const cfg=model.config({period:'range',from:days[0],to:days[1],ticks:2,custom:'09:30-09:40,13:00-13:05'},clock,1,5);
  const date=data.find(r=>r.date.slice(0,10)===days[1]&&r.date.slice(11,16)==='09:33'&&r.volume>0)?.date;
  if(!date)throw Error('实验对照需要实际存在的正量 09:33 行');
  const run=(rows,asOf=minute(days[1]+' 15:00'))=>{
    const g=model.periods(rows,rows.length-1,1,asOf,cfg,clock)[0];
    const result=model.build(g,1,[],clock[0][0],cfg,chartBoot.priceStep);
    return {expected:g.expected,count:g.observed,gap:g.missing,volume:result.stats.volume,zero:result.zero,bad:result.bad};
  };
  const cut=data.filter(r=>r.date!==date),zero=data.map(r=>r.date===date?{...r,volume:0}:r),
    partial=data.map(r=>r.date===date?{...r,volumePartial:true}:r);
  const sample=data.find(r=>r.date===date);
  let verified=null,checkedFiner=false;
  const detail=src.sources({m1:data});
  for(const bar of m5){
    if(bar.date.slice(0,10)!==days[1])continue;
    const finer=src.bestFiner([bar],5,detail,clock[0][0]);if(!finer)continue;
    const victim=finer.rows.at(-1).date;
    const missing=src.bestFiner([bar],5,src.sources({m1:data.filter(r=>r.date!==victim)}),clock[0][0]);
    verified=bar.date;checkedFiner=missing===null;break;
  }
  const before=minute(date)-1;
  const pairs=days.map(d=>{
    const same=data.filter(r=>r.date.slice(0,10)===d).map(r=>r.date.slice(11,16));
    return {auction:same.includes('09:30'),lunch:same.includes('11:30')&&same.includes('13:01')&&!same.some(t=>t>'11:30'&&t<'13:01')};
  });
  return {at:date,removed:sample.volume,intact:run(data),gap:run(cut),zero:run(zero),invalid:run(partial),
    restored:run(data),replayAffected:run(data,before).volume!==run(cut,before).volume,
    verified,checkedFiner,pairs};
})
