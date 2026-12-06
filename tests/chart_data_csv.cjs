const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/production-controls.js'),'utf8');
const control = script.slice(script.indexOf('function collectChartData() {'), script.indexOf('let savingChartData'));
const makeRow = (date,close,volume) => ({date,open:close,high:close,low:close,close,volume});
const bars = [
  makeRow('2026-12-01',1.234567,0),
  {...makeRow('2026-12-02',2,100),volumePartial:true},
  makeRow('2026-12-03',3,null),
  {...makeRow('2026-12-04',4,400),forming:true}
];
const settings = {ema:true,ema_offset:-1,ema_length:3,ema_source:'close',ema_timeframe:'weekly',
  ema_smoothing:'sma',chart_type:'heikinAshi',auto_vwap:{enabled:true}};
const context = vm.createContext({bars,indicatorSettings:settings,activeTimeframeUnit:'daily',
  chartBoot:{symbol:'sh.600000',source:'tickflow',adjustment:'前复权',dailyReference:true},
  replayIndex:bars.length-1,replayActive:false,linkedReplayCutoff:null,replayCutoffDate:null,
  ema:[1,2,3,4],emaSmoothing:{values:[null,2,3,4],upper:[],lower:[]},
  extraEmaSeries:[{length:2,values:[1,1.5,2,3]}],
  barCloseCountdown:()=>'',heikinAshiAt:index=>makeRow(bars[index].date,bars[index].close+.1,0),
  autoVwapOptions:()=>({offset:0,source:'hlc3',bands:[2],bandMode:'percentage'}),
  autoVwapAnchor:()=>1,
  anchoredVwapPoints:(_bars,_anchor,end)=>end>2 ? [{index:2,value:10,deviation:1}] : []
});
vm.runInContext(control,context);
const snapshot = () => JSON.parse(JSON.stringify(vm.runInContext('collectChartData()',context)));

let data = snapshot();
assert.equal(data.symbol,'sh.600000');
assert.equal(data.rows[0][1],1.234567);
assert.equal(data.rows[0][5],0);
assert.deepEqual(data.rows.map(row=>row[9]),['完整','部分','缺失','完整']);
assert.equal(data.rows[2][5],null);
assert.equal(data.rows[3][6],'tickflow历史＋腾讯实时参考');
assert.equal(data.rows[3][8],'实时参考');
assert.equal(data.rows[0][13],1.334567);
assert.equal(data.rows[0][14],2);
assert.equal(data.rows[2][data.indicators.indexOf('VWAP 上轨 2')+10],10.2);

// The replay still retains future coordinate slots. Positive or negative
// plot shifts only use source values at or before the replay watermark.
context.replayActive = true;
context.replayIndex = 1;
context.replayCutoffDate = '2026-12-02';
context.chartBoot.seriesCloseDates = {daily:{'2026-12-02':'2026-12-07'}};
data = snapshot();
assert.deepEqual(data.rows.map(row=>row[0]),['2026-12-01','2026-12-02']);
assert.equal(data.rows[1][14],null);
assert.equal(data.rows[1][8],'回放形成中');
assert.equal(data.rows[1][6],'tickflow');

context.replayActive = false;
context.linkedReplayCutoff = '2026-12-02';
assert.equal(snapshot().rows.length,2);
context.activeTimeframeUnit = 'm1';
context.chartBoot.live = {source:'腾讯分钟行情'};
settings.indicators_visible = false;
data = snapshot();
assert.equal(data.period,'m1');
assert.equal(data.rows[0][6],'腾讯分钟行情');
assert.equal(data.rows[0][7],'不复权');
assert.equal(data.indicators.length,4);
context.replayIndex = -1;
assert.deepEqual(snapshot().rows,[]);
console.log('chart data CSV cases passed');
