/* Execute the real intraday update path with only its UI boundaries replaced. */
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');

const assets = path.resolve(__dirname, '../docs/prototypes/tv-workspace');
const source = fs.readFileSync(path.join(assets, 'prototype-interactions.js'), 'utf8');

const functionSource = name => {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0, `missing function ${name}`);
  return source.slice(start, source.indexOf('\n}', start) + 2);
};
const arrowSource = name => {
  const start = source.indexOf(`window.${name} = `);
  assert.ok(start >= 0, `missing window.${name}`);
  return source.slice(start, source.indexOf('\n};', start) + 3);
};

const minuteBar = (date, close, volume = 1000) =>
  ({date, open: close - .05, high: close + .05, low: close - .1, close, volume});

function minuteSeries(count = 60, start = '2026-10-22 10:00') {
  const [day, clock] = start.split(' ');
  let [hour, minute] = clock.split(':').map(Number);
  const rows = [];
  for (let index = 0; index < count; index += 1) {
    const stamp = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
    rows.push(minuteBar(`${day} ${stamp}`, 25 + index * .01));
    minute += 5;
    if (minute >= 60) { minute -= 60; hour += 1; }
  }
  return rows;
}

const daily = ['2026-10-20', '2026-10-21', '2026-10-22', '2026-10-23'].map((date, index) =>
  ({date, open: 24 + index, high: 25 + index, low: 23 + index, close: 24.5 + index, volume: 1e6}));

const elements = new Map();
const element = selector => {
  if (!elements.has(selector)) elements.set(selector, {style: {}, innerHTML: '', textContent: ''});
  return elements.get(selector);
};
const renders = [];
const toasts = [];
const boot = {production: true, symbol: 'sz.002912', name: '中新赛克', timeframe: 'daily',
  series: {daily: structuredClone(daily)}, seriesCloseDates: {}, live: null};
const context = vm.createContext({futureViewsByTimeframe:new Map(),
  window: {}, structuredClone, console,
  document: {querySelector: element, querySelectorAll: () => [], addEventListener: () => {}},
  localStorage: {setItem: () => {}},
  bars: structuredClone(daily), chartBoot: boot,
  userObjects: [], undoStack: [], redoStack: [], ema: [],
  activeTimeframeUnit: 'daily', replayIndex: daily.length - 1, replayActive: false,
  replayCutoffDate: null, viewCount: daily.length, viewOffset: 0,
  priceZoom: 1, priceCenterOffset: 0, DEFAULT_VISIBLE_BARS: 204, RIGHT_MARGIN_BARS: 12,
  calculateEma: () => {}, updateObjectTree: () => {}, savePrototypeState: () => {},
  renderWorkspace: mode => renders.push(mode), showToast: text => toasts.push(text),
  updateReadout: () => {}, chartPrice: value => Number(value).toFixed(2), chartAlerts: []
});
vm.runInContext(fs.readFileSync(path.join(assets, 'chart-coordinates.js'), 'utf8'), context);
context.chartCoordinates = context.window.AplusChartCoordinates;
vm.runInContext(fs.readFileSync(path.join(assets,'chart-indicators.js'),'utf8'), context);
vm.runInContext(['clamp', 'visibleWindow', 'panLimits', 'periodLabel', 'refreshSeriesTitle', 'applyDailyReference', 'switchProductionTimeframe', 'repaintCurrentSeries']
  .map(functionSource).join('\n') + '\n' + arrowSource('aplusApplyLiveBars') + '\n' + arrowSource('aplusApplyHistory'), context);

const apply = payload => context.window.aplusApplyLiveBars(payload);

function beginIndex() {
  return context.bars.length - context.viewCount - context.viewOffset;
}

function run() {
  const coordinates = context.chartCoordinates;
  const rows = minuteSeries();

  // ---- intraday coordinates never collapse two bars of one day ----------
  assert.equal(coordinates.indexForDate(rows, rows[2].date, 'm5'), 2);
  assert.notEqual(coordinates.indexForDate(rows, rows[2].date, 'm5'),
                  coordinates.indexForDate(rows, rows[3].date, 'm5'));
  assert.equal(coordinates.indexForDate(rows, '2026-10-22', 'm5'), -1,
               'a bare date must not match an intraday bar');
  const bounds = coordinates.bounds(rows, 'm5');
  assert.equal(Math.abs(bounds.min), 0, 'no reserved history without a calendar');
  assert.ok(bounds.max >= rows.length + 204);
  const minuteDate = coordinates.dateAt(rows, rows.length + 204, 'm5');
  assert.equal(coordinates.project({date:minuteDate},rows,'m5').index, rows.length + 204);

  // ---- first delivery caches minutes without switching away from daily --
  assert.equal(apply({series: {m5: rows}, live: {source: '腾讯 5 分钟'}}), true);
  assert.equal(context.activeTimeframeUnit, 'daily');
  assert.deepEqual(context.bars, daily);
  assert.equal(toasts.length, 0);
  // Selecting another stock starts another daily view; its first delivery
  // must not introduce an automatic minute switch either.
  delete context.chartBoot.series.m5;
  assert.equal(apply({series: {m5: rows}}), true);
  assert.equal(context.activeTimeframeUnit, 'daily');
  assert.deepEqual(context.bars, daily);
  assert.equal(vm.runInContext("switchProductionTimeframe('m5', false)", context), true);
  assert.equal(context.activeTimeframeUnit, 'm5');
  assert.equal(context.bars.length, rows.length);
  assert.equal(context.bars.at(-1).date, rows.at(-1).date);
  assert.equal(context.viewOffset, 0);
  assert.equal(context.chartBoot.series.m5.length, rows.length);
  assert.equal(context.chartBoot.seriesCloseDates.m5[rows.at(-1).date], rows.at(-1).date);
  assert.equal(context.chartBoot.live.source, '腾讯 5 分钟');

  const oneMinute = ['09:30','09:31','09:32'].map((clock, index) =>
    minuteBar(`2026-10-22 ${clock}`, 25 + index * .01));
  assert.equal(apply({series:{m5:rows,m1:oneMinute},live:{source:'腾讯分钟行情'}}),true);
  assert.equal(context.switchProductionTimeframe('m1',false),true);
  const changedMinute = [...oneMinute.slice(0,-1), minuteBar(oneMinute.at(-1).date,25.08)];
  assert.equal(apply({series:{m5:rows,m1:changedMinute},live:{source:'腾讯分钟行情'}}),true);
  assert.equal(context.bars.at(-1).close,25.08);
  assert.match(element('.instrument-title b').textContent,/1分钟.*09:32/);
  assert.equal(coordinates.project({date:oneMinute[0].date,value:25},oneMinute.slice(1),'m1').index,-1);
  assert.equal(context.AplusChartIndicators.replayFrame(boot.series,'m1',oneMinute[1].date).index,1);
  assert.equal(context.AplusChartIndicators.nextReplayDate(boot.series,'m1',oneMinute[1].date),oneMinute[2].date);
  assert.equal(apply({series:{m5:rows},live:{source:'腾讯分钟行情'}}),true);
  assert.match(element('.instrument-title b').textContent,/数据待刷新/);
  assert.equal(context.bars.at(-1).close,25.08);
  assert.equal(context.switchProductionTimeframe('m5',false),true);

  // A delayed daily history fetch in the same watch must not reload/reset the
  // page or discard minutes, even outside market hours when no new tick follows.
  Object.assign(boot,{identity:'watch-test',contextKind:'watch',strategyType:'',source:'baostock',adjustment:'不复权'});
  const updated = structuredClone(daily).concat({...daily.at(-1),date:'2026-10-26'});
  const history = {identity:boot.identity,symbol:boot.symbol,source:boot.source,adjustment:boot.adjustment,
    contextKind:'watch',strategyType:'',timeframe:'daily',
    series:{daily:updated,weekly:updated,monthly:updated},seriesCloseDates:{},axisDates:{}};
  context.viewCount=20;context.viewOffset=8;context.priceZoom=1.6;
  const keptMinutes=JSON.stringify(context.bars),keptLive=JSON.stringify(boot.live);
  assert.equal(context.window.aplusApplyHistory(history),true);
  assert.equal(context.activeTimeframeUnit,'m5');
  assert.equal(JSON.stringify(context.bars),keptMinutes);
  assert.equal(JSON.stringify(boot.live),keptLive);
  assert.equal(boot.series.m5.length,rows.length);
  assert.equal(context.viewOffset,8);assert.equal(context.priceZoom,1.6);
  assert.equal(vm.runInContext("switchProductionTimeframe('daily',false)",context),true);
  assert.equal(context.bars.at(-1).date,'2026-10-26');
  assert.equal(vm.runInContext("switchProductionTimeframe('m5',false)",context),true);
  for(const patch of [{symbol:'other'},{identity:'old-token'},{source:'other'},{strategyType:'MTR'}])
    assert.equal(context.window.aplusApplyHistory({...history,...patch}),false);
  const invalid=structuredClone(history);invalid.series.daily[0].low=999;
  assert.equal(context.window.aplusApplyHistory(invalid),false);

  // Daily is the canonical base. A weekly/monthly reader keeps the same
  // left-hand date when an older prefix arrives; bars stays on the chosen unit.
  const fullDaily=Array.from({length:181},(_,index)=>({...daily[0],date:
    new Date(Date.UTC(2026,0,1+index)).toISOString().slice(0,10)}));
  const aggregate=rows=>({daily:rows,weekly:context.AplusChartIndicators.aggregate(rows,'weekly'),
    monthly:context.AplusChartIndicators.aggregate(rows,'monthly')});
  for(const unit of ['weekly','monthly']) {
    Object.assign(boot.series,aggregate(fullDaily.slice(31,-1)));
    vm.runInContext(`switchProductionTimeframe('${unit}',false)`,context);
    context.viewCount=2;context.viewOffset=1;context.priceZoom=1.7;
    const anchor=context.bars[beginIndex()].date;
    assert.equal(context.window.aplusApplyHistory({...history,series:aggregate(fullDaily)}),true);
    assert.equal(context.activeTimeframeUnit,unit);
    assert.equal(context.bars[beginIndex()].date,anchor);
    assert.equal(context.priceZoom,1.7);
    assert.equal(boot.series.daily.length,fullDaily.length,'canonical history remains daily');
    assert.equal(context.bars.length,boot.series[unit].length,'display remains weekly/monthly');
  }
  vm.runInContext("switchProductionTimeframe('m5',false)",context);
  // Keep subsequent live-reference cases on their original fixture.
  boot.series.daily=structuredClone(daily);boot.latest=daily.at(-1);

  // ---- newest pinned: one more bar shifts everything left ---------------
  context.viewCount = 20;
  context.viewOffset = 0;
  const before = context.bars.slice(-20).map(row => row.date);
  const next = [...rows, minuteBar('2026-10-22 15:05', 26.2)];
  assert.equal(apply({series: {m5: next}}), true);
  assert.equal(context.viewOffset, 0, 'a pinned view stays pinned to the newest bar');
  assert.equal(context.bars.length, rows.length + 1);
  assert.equal(context.bars.at(-1).date, '2026-10-22 15:05');
  // The visible window advances by exactly one bar: that is the leftward slide.
  assert.deepEqual(context.bars.slice(-20).map(row => row.date), before.slice(1).concat('2026-10-22 15:05'));
  assert.equal(renders.at(-1), 'all', 'one canvas frame per tick, never a page reload');

  // ---- reading history: the anchored bar must not drift ----------------
  context.viewCount = 20;
  context.viewOffset = 12;
  const anchor = context.bars[beginIndex()].date;
  assert.ok(anchor);
  const grown = [...next, minuteBar('2026-10-22 15:10', 26.3), minuteBar('2026-10-22 15:15', 26.4)];
  assert.equal(apply({series: {m5: grown}}), true);
  assert.equal(context.bars[beginIndex()].date, anchor,
               'an anchored window keeps the same left-hand bar');
  assert.equal(context.viewOffset, 14, 'offset absorbs the two inserted bars');

  // ---- the forming bar updates in place, the view never shifts ---------
  context.viewCount = 20;
  context.viewOffset = 0;
  const forming = context.bars.slice();
  const stamp = forming.at(-1).date;
  const leftEdge = context.bars[beginIndex()].date;
  const moved = forming.slice(0, -1)
    .concat({...forming.at(-1), close: 27.75, high: 27.9, low: 26.05, volume: 5000});
  assert.equal(apply({series: {m5: moved}}), true);
  assert.equal(context.bars.length, moved.length, 'an in-bar update must not add a bar');
  assert.equal(context.bars.at(-1).date, stamp, 'the same stamp identifies the same bar');
  assert.equal(context.bars.at(-1).close, 27.75, 'a same-stamp close change must reach the chart');
  assert.equal(context.bars.at(-1).volume, 5000);
  assert.equal(context.viewOffset, 0, 'pinned to the newest bar: an in-bar update never shifts');
  assert.equal(context.bars[beginIndex()].date, leftEdge);
  assert.equal(renders.at(-1), 'all', 'the updated bar is repainted, not reloaded');

  // ---- nothing is drawn while replay is frozen -------------------------
  context.replayActive = true;
  const frozen = context.bars.map(row => row.date).join();
  apply({series: {m5: grown.concat(minuteBar('2026-10-22 15:20', 26.5))}});
  assert.equal(context.bars.map(row => row.date).join(), frozen);
  assert.equal(context.chartBoot.series.m5.length, grown.length + 1,
               'the cached series still advances for the next real frame');
  context.replayActive = false;

  // ---- unusable payloads are refused, not partially applied ------------
  for (const payload of [undefined, null, {}, {series: {}}, {series: {m5: [minuteBar('2026-10-22 15:25', 26.6)]}}]) {
    assert.equal(apply(payload), false);
  }

  // Daily/weekly/monthly reference bars use the same quote, only with verified
  // calendar continuity and matching previous-close price basis. No Store save.
  boot.source='TickFlow';boot.adjustment='前复权';boot.priceStep=.01;
  boot.axisDates={daily:daily.map(row=>row.date).concat('2026-10-26','2026-10-27')};
  const originalDaily=JSON.stringify(daily);
  const quote={code:boot.symbol,date:'2026-10-26',quote_time:'2026-10-26T11:30:00+08:00',
    previous_close:27.5,open:27.7,high:28.5,low:26.5,price:28,volume:100000};
  assert.equal(apply({series:{m5:rows},live:{source:'腾讯分钟行情',adjustment:'不复权',asof:rows.at(-1).date,quote}}),true);
  assert.equal(JSON.stringify(daily),originalDaily,'reference must not mutate original history');
  for(const unit of ['daily','weekly','monthly']){
    vm.runInContext(`switchProductionTimeframe('${unit}',false)`,context);
    assert.equal(context.bars.at(-1).close,quote.price);
    assert.match(element('.instrument-title b').textContent,/TickFlow历史＋腾讯实时参考/);
    quote.price+=.01;quote.quote_time='2026-10-26T11:30:01+08:00';
    apply({series:{m5:rows},live:{quote}});
    assert.equal(context.bars.at(-1).close,quote.price,'active base period must repaint dynamically');
  }
  const unchanged=JSON.stringify(boot.series.daily);
  for(const bad of [{...quote,code:'sz.000001'},{...quote,previous_close:999},
                     {...quote,date:'2026-10-27'},{...quote,low:999}]){
    apply({series:{m5:rows},live:{quote:bad}});
    assert.equal(JSON.stringify(boot.series.daily),unchanged);
  }
  context.replayActive=true;
  apply({series:{m5:rows},live:{quote:{...quote,price:28.4}}});
  assert.equal(JSON.stringify(boot.series.daily),unchanged,'replay daily history stays frozen');
  context.replayActive=false;
  vm.runInContext("switchProductionTimeframe('m5',false)",context);
  assert.match(element('.instrument-title b').textContent,/腾讯分钟行情 \/ 不复权/);
  console.log(JSON.stringify({ok: true, renders: renders.length, toasts, bars: context.bars.length,allPeriodsLive:true}));
}

try {
  run();
} catch (error) {
  console.error(error);
  process.exitCode = 1;
}
