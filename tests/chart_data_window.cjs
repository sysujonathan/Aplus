const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function element() {
  return {
    hidden: true,
    children: [],
    listeners: {},
    dataset: {},
    style: {},
    textContent: '',
    addEventListener(event, handler) { this.listeners[event] = handler; },
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    focus() {},
  };
}

const nodes = Object.fromEntries([
  'chartDataWindow', 'chartDataSelection', 'chartDataValues', 'closeChartDataWindow', 'floatingChartData',
].map(id => [id, element()]));
const floatHeading = element(), floatValues = element();
Object.assign(nodes.floatingChartData, {
  querySelector: tag => tag === 'p' ? floatHeading : floatValues,
  parentElement:{clientWidth:300,clientHeight:260}, offsetWidth:200, offsetHeight:140,
});
let timer = null;
let pendingReplay = false;
let saves = 0;
const state = {
  document: {getElementById: id => nodes[id], createElement: element,
    body:{classList:{contains: name => name === 'linked-replay-pending' && pendingReplay}}},
  canvas:{_view:{begin:0,end:3,left:10,right:60,width:300,height:260,top:10,bottom:40}},
  setTimeout: callback => {timer = callback; return 1;},
  clearTimeout: () => {timer = null;},
  savePrototypeState: () => {saves++;},
  chartBoot: {displaySymbol:'513000'},
  activeTimeframeUnit: 'm1',
  replayIndex: 2,
  replayActive: false,
  bars: [
    {date:'2026-11-05T11:20', open:2.141, high:2.144, low:2.139, close:2.142, volume:100, volumePartial:true},
    {date:'2026-11-05T11:21', open:2.143, high:2.145, low:2.141, close:2.144, volume:null},
    {date:'2026-11-05T11:22', open:50, high:60, low:45, close:55, volume:0},
  ],
  heikinAshiAt: () => null,
  chartPrice: (value, precision = 3) => value.toFixed(precision),
  periodLabel: unit => ({m1:'1分钟', weekly:'周线'})[unit],
  formatBarVolume: (value, partial) => Number.isFinite(value) ? value + (partial ? '（部分）' : '') : '—',
  indicatorSettings: {ema:true, ema_length:20, ema_offset:-1, ema_precision:4},
  ema: [2.1, 2.1111, 50],
  emaSmoothing: {values:[2.07, 2.08, 49], upper:[2.2, 2.21, 51], lower:[2.03, 2.04, 47]},
  extraEmaSeries: [{length:12, values:[2.12, 2.13, 48]}],
  window: {addEventListener() {}, aplusComparisonColumns: () => state.replayActive ? [] : [
    {label:'比较标的 收盘', closes:new Map([['2026-11-05T11:20', 3.132]])}]},
};
vm.createContext(state);
vm.runInContext(fs.readFileSync(path.join(__dirname,
  '../docs/prototypes/tv-workspace/chart-data-window.js'), 'utf8'), state);
const view = state.window.aplusChartDataWindow;
const heading = () => nodes.chartDataSelection.textContent;
const fields = (list = nodes.chartDataValues) =>
  Object.fromEntries(list.children.map(line => line.children.map(node => node.textContent)));

view.setAutoVwap({offset:0, bandMode:'deviation', bands:[1,2,0]}, [{index:1, value:2.135, deviation:.005}]);
view.open(0);
assert.match(heading(), /11:20.*光标所指/);
assert.equal(fields().开盘, '2.141');
assert.equal(fields().成交量, '100（部分）');
assert.equal(fields()['EMA 20'], '2.1111');
assert.equal(fields()['EMA 12（叠加）'], '2.120');
assert.equal(fields()['比较标的 收盘'], '3.132');
assert.equal(fields()['自动锚定 VWAP'], '—');
assert.equal(fields()['VWAP 上轨 1'], '—');
assert.equal(fields()['VWAP 下轨 2'], '—');

const firstPoint = {index:0,x:220,y:170};
view.beginHold(firstPoint, 1);
assert.equal(nodes.floatingChartData.hidden, true);
assert.equal(typeof timer, 'function');
timer();
assert.equal(nodes.floatingChartData.hidden, false);
assert.equal(floatHeading.textContent, heading());
assert.deepEqual(fields(floatValues), fields());
assert.equal(nodes.floatingChartData.style.left, '6px');
assert.equal(nodes.floatingChartData.style.top, '16px');
view.endHold(2);
assert.equal(nodes.floatingChartData.hidden, false);
view.endHold(1);
assert.equal(nodes.floatingChartData.hidden, true);
view.setFloating(false);
view.beginHold(firstPoint, 1);
assert.equal(timer, null);
view.setFloating(true);
assert.equal(saves, 2);
view.beginHold({...firstPoint, x:285}, 1);
assert.equal(timer, null);
view.beginHold(firstPoint, 1);
view.endHold(1);
assert.equal(timer, null);

view.point(1);
assert.equal(fields().收盘, '2.144');
assert.equal(fields().成交量, '—');
assert.equal(fields()['自动锚定 VWAP'], '2.135');
assert.equal(fields()['VWAP 下轨 2'], '2.125');
assert.equal(fields()['比较标的 收盘'], '—');
// Duplicates are legal; keep the original slot even if band 1 is disabled.
view.setAutoVwap({offset:0, bandMode:'deviation', bands:[0,.5,.5]}, [{index:1, value:2.135, deviation:.01}]);
view.refresh();
const bandLabels = ['VWAP 上轨 0.5（带 2）','VWAP 下轨 0.5（带 2）',
  'VWAP 上轨 0.5（带 3）','VWAP 下轨 0.5（带 3）'];
assert.deepEqual(Object.keys(fields()).filter(key => key.startsWith('VWAP ')), bandLabels);
assert.deepEqual(bandLabels.map(key => fields()[key]), ['2.140','2.130','2.140','2.130']);
view.point(0);
view.beginHold(firstPoint, 1);
timer();
for (const list of [nodes.chartDataValues, floatValues]) {
  assert.deepEqual(list.children.map(line => line.children[0].textContent).filter(key => key.startsWith('VWAP ')), bandLabels);
  assert.deepEqual(bandLabels.map(key => fields(list)[key]), ['—','—','—','—']);
}
view.endHold(1);
view.setAutoVwap({offset:0, bandMode:'deviation', bands:[0,2.5,0]}, [{index:1, value:2.135, deviation:.01}]);
view.point(1);
assert.deepEqual(Object.keys(fields()).filter(key => key.startsWith('VWAP ')), ['VWAP 上轨 2.5','VWAP 下轨 2.5']);
state.heikinAshiAt = index => index === 1 ? {...state.bars[index], close:2.1435} : null;
view.refresh();
assert.equal(fields().原始收盘, '2.144');
assert.equal(fields()['平均 K 收盘'], '2.143');

view.point(null);
assert.match(heading(), /11:22.*末根可见/);
assert.equal(fields().成交量, '0');
view.point(2);
state.replayActive = true;
state.replayIndex = 1;
view.refresh();
assert.match(heading(), /11:21.*回放.*末根可见/);
assert.equal(fields().原始收盘, '2.144');
assert.equal(fields()['EMA 20'], '—');
assert.equal(fields()['比较标的 收盘'], undefined);
pendingReplay = true;
view.refresh();
assert.equal(heading(), '当前周期没有可读行情');
pendingReplay = false;

state.indicatorSettings.indicators_visible = false;
view.refresh();
assert.equal(fields()['EMA 20'], undefined);
assert.equal(fields()['自动锚定 VWAP'], undefined);
state.activeTimeframeUnit = 'weekly';
state.bars = [];
view.refresh();
assert.equal(heading(), '当前周期没有可读行情');
assert.deepEqual(fields(), {});
nodes.closeChartDataWindow.listeners.click();
assert.equal(nodes.chartDataWindow.hidden, true);
process.stdout.write(JSON.stringify({ok:true}));
