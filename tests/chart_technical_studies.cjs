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
const {normalize,compute} = context.AplusTechnicalStudies;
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

console.log(JSON.stringify({ok:true}));
