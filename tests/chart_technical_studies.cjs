const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '../docs/prototypes/tv-workspace');
const context = vm.createContext({});
context.window = context;
for (const name of ['chart-indicators.js','chart-technical-studies.js','technical-study-panes.js']) {
  vm.runInContext(fs.readFileSync(path.join(root,name),'utf8'),context);
}
const {normalize,compute,project} = context.AplusTechnicalStudies;
const {layout,primary,at} = context.aplusTechnicalPanes;
const rows = prices => prices.map(close=>({open:close,high:close+1,low:close-1,close}));
const study = (kind,source,options) => compute(kind,source,normalize(kind,options));
const values = (data,label) => Array.from(data.plots.find(plot=>plot.label===label).values);
const rounded = values => values.map(value=>value===null ? null : Number(value.toFixed(6)));

assert.deepEqual(rounded(values(study('rsi',rows([1,2,1,3,2]),{length:2}),'RSI')),
  [null,null,50,83.333333,50]);
assert.deepEqual(values(study('rsi',rows([5,5,5]),{length:2}),'RSI'),[null,null,50]);
assert.deepEqual(values(study('rsi',rows([5,4,3]),{length:2}),'RSI'),[null,null,0]);
assert.deepEqual(values(study('rsi',rows([5,6,7]),{length:2}),'RSI'),[null,null,100]);
assert.deepEqual(values(study('rsi',rows([1,null,2,3]),{length:1}),'RSI'),[null,null,null,100]);

const macd = study('macd',rows([1,2,3,4,8]),{fast:2,slow:3,signal:2,method:'sma',signalMethod:'sma'});
assert.deepEqual(values(macd,'MACD'),[null,null,.5,.5,1]);
assert.deepEqual(values(macd,'信号'),[null,null,null,.5,.75]);
assert.deepEqual(values(macd,'柱'),[null,null,null,0,.25]);
assert.equal(values(study('macd',rows([3,3]),{}),'柱')[1],0);
assert.equal(normalize('macd',{fast:5,slow:3}).fast,12);

const gaps = [{high:3,low:1,close:2},{high:9,low:8,close:9},{high:9,low:7,close:8}];
assert.deepEqual(values(study('atr',gaps,{length:2}),'ATR'),[null,4.5,3.25]);
assert.deepEqual(values(study('atr',gaps,{length:2,method:'sma'}),'ATR'),[null,4.5,4.5]);
const stochastic = study('stochastic',rows([2,3,4,3]),{length:2,smooth:1,signal:2});
assert.deepEqual(rounded(values(stochastic,'%K')),[null,66.666667,66.666667,33.333333]);
assert.deepEqual(rounded(values(stochastic,'%D')),[null,null,66.666667,50]);
assert.deepEqual(values(study('stochastic',[{high:2,low:2,close:2}],{length:1,smooth:1}),'%K'),[null]);

const all = rows([2,3,2,4,3,4,50000]);
const settings={technical_studies:{rsi:{length:2,enabled:true},macd:{enabled:true}}};
assert.equal(context.AplusTechnicalStudies.enabledCount(settings),2);
const visible={begin:0,end:6};
const replay=layout(settings,all,5,visible,12,410);
assert.equal(replay.length,2);
assert.equal(replay[1].bottom,410);
assert.equal(replay[1].top,replay[0].bottom);
assert.ok(replay[1].high<10);
assert.ok(replay.every(pane=>pane.plots.every(plot=>plot.values.length===6)));
assert.equal(at({technicalPanes:replay},replay[0].top+1).id,'rsi');
assert.equal(primary(replay[0],6),'—');
assert.ok(layout(settings,all,6,{begin:0,end:7},12,410)[1].high>1000);
assert.equal(layout({...settings,indicators_visible:false},all,6,visible,12,410).length,0);
assert.equal(layout(settings,all,5,visible,12,410)[0].plots[0].values[5],replay[0].plots[0].values[5]);

const candle=(date,range,dates={})=>({date,open:10,close:10,low:10,high:10+range,...dates});
const daily = ['2026-10-30','2026-11-02','2026-11-03','2026-11-05','2026-11-06'].map(date=>candle(date,1));
const weekly = [candle('2026-10-30',2),candle('2026-11-06',99)];
const holiday = {weekly:{'2026-11-06':'2026-11-05'}};
const market = {unit:'daily',series:{weekly},closeDates:holiday,
  now:Date.parse('2026-11-06T16:00:00+08:00')};
const weeklyAtr = normalize('atr',{timeframe:'weekly',length:1});
const weeklyChart = ['2026-08-28','2026-09-04','2026-09-11','2026-09-25','2026-10-02',
  '2026-10-09','2026-10-30','2026-11-06','2026-11-27','2026-12-04'].map(date=>candle(date,1));
const monthly = [['2026-08-31',11],['2026-09-30',22],['2026-10-30',33],['2026-11-30',44]]
  .map(([date,range])=>candle(date,range));
const monthlyAtr = normalize('atr',{timeframe:'monthly',length:1});
const monthlyMarket = {unit:'weekly',series:{monthly},now:Date.parse('2026-12-04T16:00:00+08:00')};
assert.deepEqual(values(project('atr',weeklyChart,monthlyAtr,monthlyMarket),'ATR'),
  [null,11,11,11,22,22,33,33,33,44]);

const weekOfMonthEnd = weeklyChart.slice(0,5);
assert.deepEqual(values(project('atr',weekOfMonthEnd,monthlyAtr,{...monthlyMarket,replayAt:'2026-09-29'}),'ATR'),
  [null,11,11,11,11]);
assert.deepEqual(values(project('atr',weekOfMonthEnd,monthlyAtr,{...monthlyMarket,replayAt:'2026-09-30'}),'ATR'),
  [null,11,11,11,22]);

const missingFriday = ['2026-11-05','2026-11-09','2026-11-10'].map(date=>candle(date,1));
const incompleteCalendar = {unit:'daily',series:{weekly:[weekly[1]]},now:Date.parse('2026-11-10T16:00:00+08:00')};
assert.deepEqual(values(project('atr',missingFriday,weeklyAtr,incompleteCalendar),'ATR'),[null,99,99]);
assert.deepEqual(values(project('atr',daily,weeklyAtr,market),'ATR'),[2,2,2,99,99]);
assert.deepEqual(values(project('atr',daily,weeklyAtr,{...market,referenceDay:'2026-11-05'}),'ATR'),
  [2,2,2,2,2]);
assert.deepEqual(values(project('atr',daily,{...weeklyAtr,waitClose:false},market),'ATR'),[2,2,2,99,99]);
const replayMarket={...market,replayAt:'2026-11-03'};
assert.deepEqual(values(project('atr',daily.slice(0,3),weeklyAtr,replayMarket),'ATR'),[2,2,2]);
assert.deepEqual(values(project('atr',daily.slice(0,3),{...weeklyAtr,waitClose:false},replayMarket),'ATR'),[2,2,2]);
assert.equal(project('atr',daily,weeklyAtr,{...market,series:{}}).unavailable,true);

const frames = ['10:00','10:05','10:10','10:15'].map(t=>candle('2026-11-05 '+t,1));
const m15 = [candle('2026-11-05 10:00',3),candle('2026-11-05 10:15',7)];
const m15Atr=normalize('atr',{timeframe:'m15',length:1});
const live = {unit:'m5',series:{m15},now:Date.parse('2026-11-05T10:08:00+08:00')};
assert.deepEqual(values(project('atr',frames.slice(0,3),m15Atr,live),'ATR'),[3,3,3]);
assert.deepEqual(values(project('atr',frames.slice(0,3),{...m15Atr,waitClose:false},live),'ATR'),[3,3,7]);
assert.deepEqual(values(project('atr',frames.slice(0,2),{...m15Atr,waitClose:false},
  {...live,replayAt:'2026-11-05 10:05'}),'ATR'),[3,3]);

const external = (opened,closed,range) => candle(opened,range,{closeDate:closed});
const closes = [
  external('2026-11-05T09:30:00+08:00','2026-11-05T09:31:00+08:00',1),
  external('2026-11-05T09:34:00+08:00','2026-11-05T09:35:00+08:00',5),
  external('2026-11-05T09:35:00+08:00','2026-11-05T09:36:00+08:00',6),
];
const coarse = [
  external('2026-11-05T09:30:00+08:00','2026-11-05T09:35:00+08:00',1),
  external('2026-11-05T09:35:00+08:00','2026-11-05T09:40:00+08:00',1),
  external('2026-11-05T09:40:00+08:00','2026-11-05T09:45:00+08:00',1),
];
const lowerAtr=normalize('atr',{timeframe:'m1',length:1});
assert.deepEqual(values(project('atr',coarse,lowerAtr,{unit:'m5',series:{m1:closes},now:market.now}),'ATR'),[5,6,null]);

const cciRows=rows([1,2,3,2,1,null,3,3,3,4]);
const cciLine=items=>values(study('cci',items,{length:3}),'CCI');
assert.deepEqual(rounded(cciLine(cciRows)),[null,null,100,-50,-100,null,null,null,null,100]);
assert.deepEqual(cciLine(cciRows.slice(0,5)),cciLine(cciRows).slice(0,5));
assert.deepEqual(cciLine(rows([.1,.1,.1])),[null,null,null]);
assert.equal(normalize('cci',{}).length,20);
assert.equal(normalize('cci',{}).source,'close');

const parityRows=rows([10,11,10,12,12,9,10,13,11,10,10,13]).map((row,i)=>({
  ...row,open:row.close+(i%2 ? .35 : -.2),high:row.high+i*.15,volume:i===5?0:100+13*i
}));
const parity = [
  ['rsi','value','RSI',{length:3,source:'hlc3'}],
  ['macd','main','MACD',{fast:2,slow:4,signal:3}],
  ['macd','signal','信号',{fast:2,slow:4,signal:3,signalMethod:'sma'}],
  ['macd','histogram','柱',{fast:2,slow:4,signal:3,method:'sma'}],
  ...['rma','ema','sma','wma'].map(method=>['atr','value','ATR',{length:3,method}]),
  ['stochastic','k','%K',{length:4,smooth:2,signal:2}],
  ['stochastic','d','%D',{length:4,smooth:2,signal:2}],
  ['cci','value','CCI',{length:3,source:'hlc3'}],
  ...[['conversion','转换线'],['base','基准线'],['a','先行 A（所在柱）'],['b','先行 B（所在柱）'],['lag','迟行线（原柱收盘）']]
    .map(([id,label])=>['ichimoku',id,label,{conversion:2,base:3,spanB:4,displacement:2}]),
  ['sma','value','SMA',{length:3,source:'hl2'}],['wma','value','WMA',{length:3}],
  ...[['basis','中轨'],['upper','上轨'],['lower','下轨']].map(([key,label])=>['bollinger',key,label,{length:3,factor:1.5}]),
  ['obv','value','OBV',{}],['mfi','value','MFI',{length:3}],['williams','value','%R',{length:2}],
  ...[['adx','ADX'],['plus','+DI'],['minus','-DI']].map(([key,label])=>['dmi',key,label,{length:2,smooth:3}]),
  ...[['k','%K'],['d','%D']].map(([key,label])=>['stochRsi',key,label,{length:2,window:3,smooth:2,signal:2}]),
  ...[['up','上行'],['down','下行']].map(([key,label])=>['supertrend',key,label,{length:2,factor:.5}]),
].map(([kind,plot,label,options])=>({
  study:{kind,plot,settings:normalize(kind,options)},
  values:values(study(kind,parityRows,options),label)
}));

// Independent hand-computed examples; replay must never borrow later rows.
const points=rows([1,2,3,2,2]).map((r,i)=>({...r,volume:[10,20,30,40,50][i]}));
assert.deepEqual(rounded(values(study('sma',points,{length:3}),'SMA')),[null,null,2,2.333333,2.333333]);
assert.deepEqual(rounded(values(study('wma',points,{length:3}),'WMA')),[null,null,2.333333,2.333333,2.166667]);
assert.equal(rounded(values(study('bollinger',points,{length:3,factor:2}),'上轨'))[2],3.632993);
assert.deepEqual(values(study('obv',points,{}),'OBV'),[0,20,50,10,10]);
const missingVol=points.map((r,i)=>({...r,volumePartial:i===2}));
assert.deepEqual(values(study('obv',missingVol,{}),'OBV'),[0,20,null,null,null]);
assert.deepEqual(rounded(values(study('mfi',points,{length:2}),'MFI')),[null,null,100,52.941176,0]);
assert.deepEqual(values(study('mfi',missingVol,{length:2}),'MFI'),[null,null,null,null,0]);
assert.deepEqual(values(study('mfi',points.map(r=>({...r,volume:0})),{length:2}),'MFI'),[null,null,null,null,null]);
assert.deepEqual(rounded(values(study('williams',points,{length:2}),'%R')),[null,-33.333333,-33.333333,-66.666667,-50]);
assert.deepEqual(rounded(values(study('dmi',points,{length:2,smooth:1}),'+DI')),[null,null,50,25,12.5]);
assert.deepEqual(rounded(values(study('dmi',points,{length:2,smooth:1}),'ADX')),[null,null,100,0,0]);
const rise=rows([10,11,12,13,14,15]);
assert.deepEqual(values(study('stochRsi',rise,{length:2,window:2,smooth:1,signal:1}),'%K'),rise.map(()=>null));
const trend=study('supertrend',rows([10,10,14,16,9]),{length:2,factor:1});
assert.deepEqual(values(trend,'上行'),[null,null,10.5,12.75,null]);
assert.deepEqual(values(trend,'下行'),[null,12,null,null,14.625]);
for (const entry of parity) {
  const {kind,settings}=entry.study;
  for (const n of [0,1,4,8]) {
    const exposed=compute(kind,parityRows.slice(0,n),settings).plots;
    const full=compute(kind,parityRows,settings).plots;
    for (let i=0;i<full.length;i++) assert.deepEqual(exposed[i].values,full[i].values.slice(0,n),kind);
  }
}
const foldedLayout=layout({technical_studies:{rsi:{enabled:true,paneOrder:8,length:2,scalePct:200},
  dmi:{enabled:true,paneOrder:1,collapsed:true,length:2,smooth:1}}},points,4,{begin:0,end:5},0,400);
assert.deepEqual(Array.from(foldedLayout,p=>p.id),['dmi','rsi']);
assert.equal(foldedLayout[0].height,18);assert.deepEqual([foldedLayout[1].low,foldedLayout[1].high],[25,75]);
assert.ok(foldedLayout[0].plots[0].values.some(Number.isFinite));

const divergenceConfig=normalize('rsi',{length:2,divergence:true,pivotLeft:1,pivotRight:1,pivotMin:1,pivotMax:60});
const minutesLabel=minute=>`${String(9+Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
const divergenceRows=rows([100,102,104,100,103,101,104,102,105]).map((row,i)=>({
  ...row,date:'2026-11-05 '+minutesLabel(35+5*i),low:i===5 ? 95 : row.low
}));
const bullish=compute('rsi',divergenceRows,divergenceConfig).divergences;
assert.equal(bullish.length,1);
assert.deepEqual([bullish[0].side,bullish[0].previous,bullish[0].pivot,bullish[0].confirmed],
  ['bullish',3,5,6]);
const mirrored=divergenceRows.map(row=>({
  ...row,open:210-row.open,close:210-row.close,low:210-row.high,high:210-row.low
}));
assert.equal(compute('rsi',mirrored,divergenceConfig).divergences[0].side,'bearish');
assert.equal(compute('rsi',divergenceRows.slice(0,6),divergenceConfig).divergences.length,0);
assert.equal(compute('rsi',divergenceRows,{...divergenceConfig,pivotMin:3}).divergences.length,0);
assert.equal(project('rsi',divergenceRows,divergenceConfig,{unit:'m5',
  now:Date.parse('2026-11-05T10:04:59+08:00')}).divergences.length,0);
const fineChart=Array.from({length:45},(_,i)=>candle('2026-11-05 '+minutesLabel(31+i),1));
const higherDivergence=project('rsi',fineChart,{...divergenceConfig,timeframe:'m5'},
  {unit:'m1',series:{m5:divergenceRows},now:market.now});
assert.deepEqual([higherDivergence.divergences[0].pivot,higherDivergence.divergences[0].confirmed],[29,34]);
assert.equal(project('rsi',fineChart.slice(0,34),{...divergenceConfig,timeframe:'m5'},
  {unit:'m1',series:{m5:divergenceRows},now:market.now,replayAt:'2026-11-05 10:04'}).divergences.length,0);

const pane=layout({technical_studies:{rsi:{...divergenceConfig,enabled:true}}},
  divergenceRows,divergenceRows.length-1,{begin:0,end:divergenceRows.length},0,400,
  {unit:'m5',now:market.now})[0];
const labels=[];
const paint=new Proxy({fillText:(label)=>labels.push(label)},{
  get:(target,key)=>target[key] || (()=>{})
});
context.aplusTechnicalPanes.draw(paint,{width:800,right:70,left:8,plotWidth:722,
  candleWidth:60,begin:0,end:divergenceRows.length,xGlobal:i=>i*60+20,technicalPanes:[pane]});
assert.ok(labels.includes('底背离'));

let pathCommands;
const painted = [];
const gapPaint = new Proxy({
  beginPath: () => {pathCommands = [];},
  moveTo: x => pathCommands.push(['move',x]),
  lineTo: x => pathCommands.push(['line',x]),
  stroke() {if (this.strokeStyle==='#abc123') painted.push(...pathCommands);},
}, {get:(target,key)=>target[key] || (()=>{})});
const gapPane = {...pane, plots:[{label:'ATR',color:'#abc123',values:[2,null,3,4]}], divergences:[]};
context.aplusTechnicalPanes.draw(gapPaint,{width:800,right:70,left:8,plotWidth:722,
  candleWidth:60,begin:0,end:4,xGlobal:i=>i*60+20,technicalPanes:[gapPane]});
assert.deepEqual(painted,[['move',20],['move',140],['line',200]]);

// Ichimoku: the retrospective geometry may change on confirmation; the historic readout must not.
const ichiCfg=normalize('ichimoku',{conversion:2,base:3,spanB:4,displacement:2});
const trendRows=rows([10,12,14,16,18,20]);
const ichi=n=>compute('ichimoku',trendRows.slice(0,n),ichiCfg);
assert.deepEqual(values(ichi(6),'转换线'),[null,11,13,15,17,19]);
assert.deepEqual(values(ichi(6),'基准线'),[null,null,12,14,16,18]);
assert.deepEqual(values(ichi(6),'先行 A（所在柱）'),[null,null,null,12.5,14.5,16.5]);
assert.deepEqual(values(ichi(6),'先行 B（所在柱）'),[null,null,null,null,13,15]);
assert.deepEqual(Array.from(ichi(6).plots[2].drawValues),[null,null,null,12.5,14.5,16.5,18.5]);
assert.deepEqual(Array.from(ichi(5).plots[4].drawValues),[12,14,16,18,null]);
assert.deepEqual(Array.from(ichi(6).plots[4].drawValues),[12,14,16,18,20,null]);
assert.deepEqual(values(ichi(6),'迟行线（原柱收盘）'),[10,12,14,16,18,20]);
const damaged=compute('ichimoku',trendRows.map((r,i)=>i===2?{...r,high:NaN}:r),ichiCfg);
assert.deepEqual(values(damaged,'转换线'),[null,11,null,null,17,19]);
const fixed=compute('ichimoku',trendRows,{...ichiCfg,displacement:1});
assert.deepEqual(values(fixed,'先行 B（所在柱）'),[null,null,null,13,15,17]);
assert.deepEqual(Array.from(fixed.plots[4].drawValues),values(fixed,'迟行线（原柱收盘）'));
const inclusive=compute('ichimoku',rows(Array.from({length:79},(_,i)=>i+1)),normalize('ichimoku',{}));
assert.equal(inclusive.plots[3].values.findIndex(Number.isFinite),51+25);
const timeBars=trendRows.map((r,i)=>({...r,date:'2026-11-'+String(2+i).padStart(2,'0')}));
const asof={unit:'daily',now:Date.parse('2026-11-04T19:00:00+08:00'),replayAt:'2026-11-04'};
const replayI=project('ichimoku',timeBars,ichiCfg,asof);
assert.deepEqual(Array.from(replayI.plots[4].drawValues),[12,14,null,null,null,null]);
assert.deepEqual(values(replayI,'迟行线（原柱收盘）'),[10,12,14,null,null,null]);
const preWater=project('ichimoku',timeBars,ichiCfg,{...asof,now:asof.now-1});
assert.deepEqual(values(preWater,'迟行线（原柱收盘）'),[10,12,null,null,null,null]);
const formingI=project('ichimoku',timeBars,ichiCfg,{...asof,referenceDay:'2026-11-04'});
assert.deepEqual(values(formingI,'迟行线（原柱收盘）'),[10,12,null,null,null,null]);
assert.ok(project('ichimoku',timeBars,ichiCfg,{...asof,external:true}).unavailable);

const cfgP=normalize('weeklyPivots',{}), cal={2026:[['02-15','02-23'],['09-25','09-27'],['10-01','10-07']]};
const pRows=['02','03','04','05','06','09','10','11','12','13','16','17'].map((d,i)=>{
  const [lo,hi,c]=[[5,11,9],[9,12,11],[10,13,12],[11,15,14],[8,12,10]][i]||[8000+i,8100+i,8070+i];
  return {date:'2026-11-'+d,open:c,high:hi,low:lo,close:c,volume:100};
});
const pMarket={unit:'daily',calendar:cal,now:Date.parse('2026-12-01T16:00:00+08:00')};
const piv=(series,market=pMarket)=>project('weeklyPivots',series,cfgP,market);
const pFull=piv(pRows), expectedP=[10,15,5,20,0,25,-5,30,-10,35,-15];
assert.deepEqual(Array.from(pFull.plots,p=>p.values[5]),expectedP);
assert.ok(pFull.plots.every(p=>p.values.slice(0,5).every(v=>v===null)));
for(let k=1;k<=pRows.length;k++){
  const pre=piv(pRows.slice(0,k));
  for(let j=0;j<11;j++)assert.deepEqual(pre.plots[j].values,pFull.plots[j].values.slice(0,k));
}
const pDays=dates=>dates.map((date,i)=>({...pRows[Math.min(i,4)],date}));
const pLast=data=>piv(data).plots[0].values.at(-1);
assert.equal(pLast(pRows.slice(0,6).filter((_,i)=>i!==2)),null); // a missing Wednesday, Friday present
assert.equal(pLast(pRows.slice(0,6).filter((_,i)=>i!==4)),null);
assert.equal(pLast([pRows[0],pRows[1],pRows[1],...pRows.slice(2,6)]),null);
assert.equal(pLast(pRows.slice(0,6).map((r,i)=>i===2?{...r,high:r.low-1}:r)),null);
assert.equal(pLast(pRows.slice(0,6).map((r,i)=>i===2?{...r,forming:true}:r)),null);
assert.equal(pLast(pRows.slice(0,6).map((r,i)=>i===2?{...r,date:'2026-02-30'}:r)),null);
const shortWeek=['21','22','23','24','28'].map(d=>'2026-09-'+d);
assert.equal(pLast(pDays(shortWeek)),(15+5+14)/3); // Friday officially closed.
assert.equal(pLast(pDays(shortWeek.filter(d=>d!=='2026-09-24'))),null);
assert.equal(pLast(pDays([...shortWeek.slice(0,4),'2026-09-25',shortWeek.at(-1)])),null); // unexpected holiday bar
const spring=['09','10','11','12','13','24'].map(d=>'2026-02-'+d);
assert.equal(pLast(pDays(spring)),10); // an entire closed week; use the previous actual trading week.
assert.equal(pLast(pRows.slice(0,6).map(r=>({...r,date:r.date.replace('2026','2027')}))),null);
assert.ok(piv(pRows,{...pMarket,unit:'m5'}).unavailable && piv(pRows,{...pMarket,external:true}).unavailable);
assert.ok(piv(pRows,{...pMarket,calendar:null}).unavailable);
const firstMonday=pRows.slice(0,6).map((r,i)=>i===5?{date:r.date,forming:true}:r);
const mondayAt=(clock)=>piv(firstMonday,{...pMarket,now:Date.parse('2026-11-09T'+clock+'+08:00')}).plots[0].values.at(-1);
assert.equal(mondayAt('09:29:59'),null);
assert.equal(mondayAt('09:30:00'),10); // prior levels are already known; absolutely no Monday OHLC
assert.equal(mondayAt('18:59:59'),10);
const pOracle=pFull.plots.map(p=>({plot:p.label.toLowerCase(),values:p.values}));
// Daily pivots: 2026-11-03 uses only 11-02 (H11 L5 C9): P=25/3, R1=35/3, S1=17/3.
const dPiv=(series,market=pMarket)=>project('dailyPivots',series,normalize('dailyPivots',{}),market);
const dFull=dPiv(pRows);
assert.equal(dFull.plots[0].values[0],null);
assert.ok(Math.abs(dFull.plots[0].values[1]-25/3)<1e-12);
assert.ok(Math.abs(dFull.plots[1].values[1]-35/3)<1e-12);
assert.ok(Math.abs(dFull.plots[2].values[1]-17/3)<1e-12);
for(let k=1;k<=pRows.length;k++){
  const pre=dPiv(pRows.slice(0,k));
  for(let j=0;j<11;j++)assert.deepEqual(pre.plots[j].values,dFull.plots[j].values.slice(0,k));
}
assert.equal(dPiv(pRows.filter((_,i)=>i!==1)).plots[0].values[1],null); // prior session missing
assert.equal(dPiv(pRows.map((r,i)=>i===1?{...r,forming:true}:r)).plots[0].values[2],null);
assert.ok(dPiv(pRows,{...pMarket,unit:'m5'}).unavailable && dPiv(pRows,{...pMarket,calendar:null}).unavailable);
// Monthly pivots: every October 2026 weekday present (H15 L5 C10) -> November P=10, R5=35, S5=-15.
const octRows=[];
for(let d=8;d<=31;d++){const date='2026-10-'+String(d).padStart(2,'0'); // 10-01..10-07 closed
  if([0,6].includes(new Date(date+'T00:00:00Z').getUTCDay()))continue;
  octRows.push({date,open:10,high:15,low:5,close:10,volume:100});}
const mRows=[...octRows,{date:'2026-11-02',open:10,high:15,low:5,close:10,volume:100}];
const mPiv=(series,market=pMarket)=>project('monthlyPivots',series,normalize('monthlyPivots',{}),market);
const mFull=mPiv(mRows);
assert.deepEqual(Array.from(mFull.plots,p=>p.values.at(-1)),expectedP);
assert.ok(mFull.plots.every(p=>p.values.slice(0,-1).every(v=>v===null)));
assert.equal(mPiv(mRows.filter((_,i)=>i!==3)).plots[0].values.at(-1),null); // one October session missing
assert.equal(mPiv(mRows.map((r,i)=>i===3?{...r,forming:true}:r)).plots[0].values.at(-1),null);
for(let k=1;k<=mRows.length;k++){
  const pre=mPiv(mRows.slice(0,k));
  for(let j=0;j<11;j++)assert.deepEqual(pre.plots[j].values,mFull.plots[j].values.slice(0,k));
}
assert.ok(mPiv(mRows,{...pMarket,external:true}).unavailable);
const dOracle=dFull.plots.map(p=>({plot:p.label.toLowerCase(),values:p.values}));
const mOracle=mFull.plots.map(p=>({plot:p.label.toLowerCase(),values:p.values}));
console.log(JSON.stringify({ok:true,parityRows,parity,divergenceRows,divergenceConfig,bullish,pRows,pOracle,dOracle,mRows,mOracle}));
