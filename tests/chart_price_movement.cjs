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

console.log(JSON.stringify({ok:true}));
