const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '../docs/prototypes/tv-workspace');
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(root, 'chart-price-movement.js'), 'utf8'), context);
const {build, defaultBox, eligibleCount} = context.AplusPriceMovement;
const bars = prices => prices.map((close, index) => ({
  date: '2026-11-' + String(index+1).padStart(2,'0'),
  close, open: close, high: close+1, low: close-1
}));
const settings = {box:1,lines:3,reversal:3};
const plot = (kind, source, count=source.length) => build(kind,source,count,settings);
const spans = columns => Array.from(columns, col => [col.open,col.close]);

const bricks = bars([10, 11, 13.2, 12, 11, 9.8]);
assert.deepEqual(spans(plot('renko',bricks)), [[10,11],[11,12],[12,13],[12,11],[11,10]]);
assert.deepEqual(spans(plot('renko',bricks,4)), [[10,11],[11,12],[12,13]]);
assert.equal(plot('renko',bricks)[1].date,plot('renko',bricks)[2].date);

const lines = bars([10, 11, 12, 13, 12, 10.5, 10, 9, 8]);
assert.deepEqual(spans(plot('lineBreak',lines)), [[10,11],[11,12],[12,13],[12,9],[9,8]]);

const points = plot('pointFigure',bars([10,11,13,11,10,9,13]));
assert.deepEqual(spans(points), [[11,13],[12,9],[10,13]]);
assert.deepEqual(Array.from(points,col=>col.direction), [1,-1,1]);
assert.equal(plot('pointFigure',bars([10,11,12]))[0].direction,1);

const swings = plot('kagi',bars([10,12,11.5,10,13,11,9]));
assert.deepEqual(spans(swings), [[10,12],[12,10],[10,13],[13,9]]);
assert.deepEqual(Array.from(swings,col=>[col.thick,col.turn]),
  [[false,null],[false,null],[false,12],[true,10]]);

const minutes = [{date:'2026-11-05 10:04'}, {date:'2026-11-05 10:05'}];
const lastMinute = Date.parse('2026-11-05T10:05:00+08:00');
assert.equal(eligibleCount(minutes,'m1',1,null,null,lastMinute-1),1);
assert.equal(eligibleCount(minutes,'m1',1,null,null,lastMinute),2);
assert.equal(eligibleCount(minutes,'m1',1,null,'2026-11-05 10:04',lastMinute),1);
assert.equal(eligibleCount(minutes,'m1',0,null,null,lastMinute),1);
assert.equal(eligibleCount(minutes,'m1',-1,null,null,lastMinute),0);

const dailyClose = Date.parse('2026-11-05T15:00:00+08:00');
assert.equal(eligibleCount([{date:'2026-11-05'}],'daily',0,null,null,dailyClose-1),0);
assert.equal(eligibleCount([{date:'2026-11-05'}],'daily',0,null,null,dailyClose),1);
assert.equal(eligibleCount([{date:'2026-11-07',closeDate:'2026-11-05T07:00:00Z'}],
  'daily',0,null,null,dailyClose),1);
const weekly = [{date:'2026-10-30'}, {date:'2026-11-06'}];
const closes = {'2026-11-06':'2026-11-05'};
assert.equal(eligibleCount(weekly,'weekly',1,closes,'2026-11-05 14:59',dailyClose),1);
assert.equal(eligibleCount(weekly,'weekly',1,closes,'2026-11-05',dailyClose),2);
assert.equal(eligibleCount(weekly,'weekly',1,null,'2026-11-05',dailyClose),1);
assert.equal(defaultBox(bars([2.14]),.001),.021);
assert.throws(()=>build('renko',bars([10,15]),2,{...settings,box:.00001}),/方格过小/);
assert.equal(bricks[1].close,11);

// Use the same reference writer, late history receiver and replay frame builders
// as the production chart. A clock change alone cannot confirm a saved quote.
context.window = {};
context.structuredClone = structuredClone;
context.replayActive = false;
context.activeTimeframeUnit = 'm5';  // the history receiver need not repaint a daily DOM here
context.chartCoordinates = {configure(){}};
context.refreshSeriesTitle = () => {};
vm.runInContext(fs.readFileSync(path.join(root,'chart-indicators.js'),'utf8'),context);
const interaction = fs.readFileSync(path.join(root,'prototype-interactions.js'),'utf8');
for (const [start,stop] of [['function applyDailyReference(', '\n}'],['window.aplusApplyHistory = ', '\n};']]) {
  const at = interaction.indexOf(start);
  assert.notEqual(at,-1);
  vm.runInContext(interaction.slice(at,interaction.indexOf(stop,at)+stop.length),context);
}
const study=context.AplusPriceMovement, indicators=context.AplusChartIndicators;
const ohlc=(date,close)=>({date,open:close,high:close,low:close,close,volume:50});
const units=['daily','weekly','monthly'];
const series=days=>Object.fromEntries(units.map(u=>[u,indicators.aggregate(days,u)]));
const wall=(date,time)=>Date.parse(date+'T'+time+'+08:00');
for (const [unit,prev,last,day,calendarEnd] of [
  ['daily','2026-11-03','2026-11-04','2026-11-05','2026-11-05'],
  ['weekly','2026-10-30','2026-11-05','2026-11-06','2026-11-06'],
  ['monthly','2026-10-30','2026-11-27','2026-11-30','2026-11-30'],
  // End label Friday, but in this synthetic exchange calendar Thursday is final.
  ['weekly','2026-10-30','2026-11-04','2026-11-05','2026-11-06']
]) {
  const days=[ohlc(prev,10),ohlc(last,10)], at=wall(day,'15:00:00');
  const boot=context.chartBoot={identity:'sample',symbol:'sh.600001',source:'test',adjustment:'不复权',
    strategyType:'',contextKind:'watch',series:series(days),axisDates:{daily:[prev,last,day]},
    seriesCloseDates:{[unit]:{[calendarEnd]:day}}};
  const q={code:boot.symbol,date:day,quote_time:day+'T14:45:00+08:00',
    previous_close:10,open:10,low:10,high:13,price:13,volume:100};
  const events=(type,time,cut,linked=false)=>{
    const frame=cut ? (linked ? indicators.linkedReplayFrame : indicators.replayFrame)(
      boot.series,unit,cut,boot.seriesCloseDates) : {rows:boot.series[unit],index:boot.series[unit].length-1};
    const ev=study.closeEvidence(boot,unit);
    const count=eligibleCount(frame.rows,unit,frame.index,boot.seriesCloseDates[unit],cut,time,900,ev);
    return build(type,frame.rows,count,settings,ev);
  };
  // A trailing unconfirmed period must stay excluded even without a live quote.
  if(unit!=='daily') {
    const before=boot.series[unit];
    before.at(-1).close=14;
    assert.equal(events('renko',at+86400000).length,0);
    before.at(-1).close=10;
  }
  boot.live={quote:q};
  assert.equal(context.applyDailyReference(q),true);
  for (const kind of ['renko','lineBreak','kagi','pointFigure']) {
    for (const [time,cut,linked] of [[at-1],[at],[at+86400000],[at+86400000,day,false],
      [at+86400000,day+' 14:59',true],[at+86400000,day+' 15:00',true]]) {
      assert.equal(events(kind,time,cut,linked).length,0,unit+'/'+kind+' quote: '+cut);
    }
  }
  const frozen=indicators.replayFrame(boot.series,unit,day,boot.seriesCloseDates);
  assert.equal(plot('renko',frozen.rows,frozen.index+1).length,0,
    'a frozen replay frame stays unconfirmed even after live history advances to a different period');
  const history={identity:boot.identity,symbol:boot.symbol,source:boot.source,adjustment:boot.adjustment,
    strategyType:'',contextKind:'watch',timeframe:'daily',series:series([...days,ohlc(day,12)]),
    axisDates:boot.axisDates,seriesCloseDates:structuredClone(boot.seriesCloseDates)};
  assert.equal(context.window.aplusApplyHistory(history),true);
  assert.equal(boot.series[unit].at(-1).close,13,'ordinary chart retains its displayed live reference');
  assert.equal(boot.baseDailySeries.at(-1).close,12);
  assert.equal(events('renko',at-1).length,0);
  assert.equal(events('renko',at,day+' 14:59',true).length,0);
  assert.equal(events('renko',at,last).length,0);
  for (const kind of ['renko','lineBreak','kagi','pointFigure']) {
    for (const [cut,linked] of [[null,false],[day,false],[day+' 15:00',true]]) {
      const data=events(kind,at,cut,linked);
      assert.equal(data.at(-1).close,12,unit+'/'+kind+' authoritative close');
      if(kind==='renko') assert.equal(data.length,2);
    }
  }
}
const middle=[ohlc('2026-11-04',10),{...ohlc('2026-11-05',18),forming:true},ohlc('2026-11-06',11)];
assert.deepEqual(spans(plot('renko',middle)),[[10,11]],'an interior reference cannot sneak through a later eligible bar');
assert.equal(study.closeEvidence({externalMarket:true,series:{daily:middle}},'weekly'),null);
assert.equal(study.closeEvidence({series:{daily:middle}},'m5'),null);

// Reconstructing prices from OHLC cannot determine real intrabar paths.
const {readTape,tapeBars,countAt}=study, hdr='symbol,source,adjustment,tick_size,session,time,seq,price';
const expectedTape={symbol:'sh.600010',tick:.01};
const day1='2026-11-03',day2='2026-11-04',time=(date,at)=>date+'T'+at+'+08:00';
const sample=(when,seq,price,session=when.slice(0,10))=>
  [expectedTape.symbol,'"自报,原始"', 'raw','0.01',session,when,seq,price].join(',');
const file=s=>hdr+'\n'+s.join('\n');
const parse=rows=>readTape(file(rows),expectedTape), events=(rows,type,n,end=rows.trades.length,partial=true)=>
  JSON.parse(JSON.stringify(tapeBars(rows,type,n,end,partial)));
const input=[sample(time(day1,'09:30:00.250'),1,10),sample(time(day1,'09:30:00.250'),2,10.02),
  sample(time(day1,'09:30:02'),1,10.01),sample(time(day1,'09:30:05'),1,10.01),
  sample(time(day1,'13:01:00'),1,10.04),sample(time(day2,'09:30:00'),1,12)];
const tape=parse(input);
assert.equal(tape.source,'自报,原始');
assert.equal(countAt(tape.trades,Date.parse(time(day1,'09:30:00.249'))),0);
assert.equal(countAt(tape.trades,Date.parse(time(day1,'09:30:00.250'))),2);
assert.equal(countAt(tape.trades,Date.parse(time(day1,'12:00:00'))),4);
const compact=rows=>rows.map(r=>[r.open,r.high,r.low,r.close,r.count,r.state]);
assert.deepEqual(compact(events(tape,'range',2)),[[10,10.02,10,10.02,2,'closed'],[10.01,10.04,10.01,10.04,3,'closed'],[12,12,12,12,1,'forming']]);
assert.equal(events(tape,'range',2)[1].start,time(day1,'09:30:02'));
assert.deepEqual(compact(events(tape,'tradeTicks',2)),[[10,10.02,10,10.02,2,'closed'],[10.01,10.01,10.01,10.01,2,'closed'],[10.04,10.04,10.04,10.04,1,'session-tail'],[12,12,12,12,1,'forming']]);
assert.deepEqual(compact(events(tape,'tradeSeconds',5)),[[10,10.02,10,10.01,3,'closed'],[10.01,10.01,10.01,10.01,1,'closed'],[10.04,10.04,10.04,10.04,1,'closed'],[12,12,12,12,1,'forming']]);
assert.deepEqual(events(tape,'tradeSeconds',5,3,false),[],'a future real print cannot confirm the current bucket');
for(const k of ['range','tradeTicks','tradeSeconds']){
  assert.deepEqual(Array.from(build(k,bricks,bricks.length,settings)),[],'OHLC must never substitute for trades');
  for(let n=1;n<=input.length;n++)
    assert.deepEqual(events(tape,k,2,n),events(parse(input.slice(0,n)),k,2),'future suffix cannot affect a visible prefix');
  assert.ok(events(tape,k,2,input.length,false).every(c=>c.state==='closed'));
}
const pathTape=arr=>parse(arr.map((v,i)=>sample(time(day1,'10:00:00'),i,String(v))));
const upFirst=pathTape([10,12,9,10]), downFirst=pathTape([10,9,12,10]);
assert.deepEqual(compact(events(upFirst,'tradeTicks',4)),compact(events(downFirst,'tradeTicks',4)));
assert.notDeepEqual(compact(events(upFirst,'range',150)),compact(events(downFirst,'range',150)));
assert.equal(events(pathTape([10,15]),'range',1).length,1,'one jump does not invent hundreds of bars');
assert.deepEqual(compact(events(parse([sample(time(day1,'23:59:58'),1,10,day2),sample(time(day2,'00:00:00'),1,10.03,day2)]),'range',2)),
  [[10,10.03,10,10.03,2,'closed']],'explicit exchange sessions, not machine midnight');
assert.equal(countAt(parse([sample('2026-11-03T01:30:00Z',1,10),sample(time(day1,'09:30:00'),2,10.01)]).trades,Date.parse('2026-11-03T01:30:00Z')),2);
const reject=(first,re,alter=expectedTape)=>assert.throws(()=>readTape(first,alter),re);
reject(file(input).replace('sh.600010','sz.000001'),/标的/);
reject(file(input).replace('0.01,2026','0.001,2026'),/报价/);
reject(file(input).replace(',raw,',',qfq,'),/不复权/);
reject(file([input[0],input[0]]),/同一时间/);
reject(file([input[1],input[0]]),/同一时间/);
reject(file([input[2],input[0]]),/不可逆序/);
reject(file([input[0],input[1].replace('自报,原始','另一个')]),/来源/);
reject(file(input).replace('2026-11-03T09:30:00.250+08:00','2026-11-03 09:30'),/时区/);
reject(file([sample('2026-02-31T08:00:00Z',1,10,day1)]),/时区/);
reject(file([sample(time(day1,'09:00:00'),1,10.001)]),/报价/);
reject(file([sample(time(day1,'09:00:00'),1,'900000000000.001')]),/报价/);
reject(file(input),/报价/,{symbol:'sh.600010',tick:null});
reject(file(input).replace('time,seq','seq,seq'),/表头/);
reject(file([input[0].replace('自报,原始"', '自报,原始')]),/引号/);
reject(file([input[0],input[1].replace(day1,'2026-11-01')]),/交易日/);
reject(hdr+'\n'+'a'.repeat(1026),/过长/);
reject(hdr+'\n'+'\n'.repeat(60002),/60000/);
reject('a'.repeat(8*1024*1024+1),/8 MiB/);
assert.throws(()=>events(tape,'tradeSeconds',3601),/有效/);
assert.throws(()=>events(tape,'range',1.5),/有效/);
const crowded={...tape,trades:Array(20001).fill(tape.trades[0])};
assert.throws(()=>events(crowded,'tradeTicks',1),/柱数过多/);
assert.equal(readTape('\uFEFF'+file(input).replaceAll('\n','\r\n')+'\r\n',expectedTape).trades.length,6);

// Causal, frozen step calibration: no later ATR and no OHLC from a live reference.
const seedRows=[
  {date:'2026-01-01',high:10.1,low:9.9,close:10},
  {date:'2026-01-02',high:11.5,low:10.5,close:11},
  {date:'2026-01-03',high:10.2,low:9.1,close:10},
  {date:'2026-01-04',high:13.8,low:10.7,close:13},
  {date:'2026-01-05',high:55,low:4,close:12}
];
for(const kind of ['renko','kagi','pointFigure']) {
  const step=(mode,rows=seedRows,count=rows.length,extra={},ev=null,tick=.01)=>
    study.priceStep(kind,rows,count,{[kind+'_stepMode']:mode,[kind+'_atrLength']:2,[kind+'_percent']:.25,...extra},tick,ev);
  const atr=step('initialATR'), pct=step('lastPercent');
  assert.equal(step('lastPercent',seedRows,4,{[kind+'_percent']:1}).size,.13);
  assert.equal(step('lastPercent',seedRows,5,{[kind+'_percent']:1},{date:seedRows[4].date,close:9}).size,.09);
  assert.equal(step('lastPercent',seedRows,5,{[kind+'_percent']:1},{date:seedRows[4].date,close:null}).size,.13);
  assert.equal(step('lastPercent',seedRows,1,{[kind+'_percent']:.05}).size,.01,'sub-tick rounds to at least one tick');
  assert.equal(step('lastPercent',seedRows,1,{[kind+'_percent']:.25}).size,.03,'halfway rounds to nearest upper');
  assert.equal(atr.size,1.7); assert.equal(atr.from,2); // (TR1=1.5 + TR2=1.9)/2
  assert.equal(pct.size,.03); assert.equal(pct.from,0); // last close 12 * .25% = .03
  assert.equal(step('initialATR',seedRows,2).size,undefined);
  assert.equal(step('initialATR',seedRows,3).size,atr.size);
  assert.equal(step('initialATR',seedRows,3,{}, {date:seedRows[2].date,close:10}).size,undefined);
  assert.equal(step('initialATR',seedRows,4,{}, {date:seedRows[3].date,close:13}).size,atr.size);
  assert.equal(step('initialATR',seedRows.map((r,i)=>i===1?{...r,forming:true}:r),4).size,undefined);
  assert.equal(step('initialATR',seedRows.map((r,i)=>i===1?{...r,high:0}:r),5).from,4);
  assert.match(step('initialATR',seedRows,4,{},null,0).message,/报价/);
  assert.match(step('initialATR',seedRows,5,{[kind+'_atrLength']:1}).message,/范围/);
  assert.match(step('initialATR',Array.from({length:3},(_,i)=>({date:i,close:10,high:10,low:10}))).message,/波动/);
  assert.equal(step('fixed',seedRows,5,{[kind+'_box']:.12}).size,.12);
  const early=build(kind,seedRows.slice(atr.from,3),1,{...settings,box:atr.size});
  assert.equal(early.length,0,'calibration history receives no hindsight bricks');
}

console.log(JSON.stringify({ok:true}));
