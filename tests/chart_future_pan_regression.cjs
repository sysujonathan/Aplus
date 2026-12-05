/* Exercise the production renderer and viewport with an isolated Canvas stub. */
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assert = require('node:assert/strict');
const { performance } = require('node:perf_hooks');

const assets = path.resolve(process.env.APLUS_CHART_SOURCE || path.join(__dirname, '..'), 'docs/prototypes/tv-workspace');
const source = fs.readFileSync(path.join(assets, 'prototype-interactions.js'), 'utf8');
function extract(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0, name);
  return source.slice(start, source.indexOf('\n}', start) + 2);
}

const dates = [];
for (let time = Date.UTC(2023, 0, 2); dates.length < 743; time += 86400000) {
  const date = new Date(time);
  if (date.getUTCDay() % 6) dates.push(date.toISOString().slice(0, 10));
}
const bars = dates.slice(0, 720).map((date, index) => {
  const close = 10 + (index % 11) / 10;
  return { date, open: close - .05, close, high: close + .10, low: close - .12 };
});
let candleBodies = 0;
const segments = [];
const noOp = () => {};
const ctx = new Proxy({
  fillRect() { candleBodies++; }
}, { get(target, key) { return target[key] || noOp; } });
const canvas = { getContext: () => ctx };
const classList = { toggle: noOp };
const element = { style: {}, classList };
const state = new Map();
const context = vm.createContext({
  window: {}, structuredClone, canvas, bars, viewCount: 204, viewOffset: 0, RIGHT_MARGIN_BARS: 12,
  DEFAULT_RIGHT_MARGIN_BARS: 12, DEFAULT_VISIBLE_BARS: 204,
  replayIndex: bars.length - 1, replayActive: false, activeTimeframeUnit: 'daily',
  chartBoot: { production: true }, userObjects: [], drawingsVisible: false, selectedId: null,
  wrap: { getBoundingClientRect: () => ({ width: 1200, height: 680 }) },
  document: { querySelector: () => element },
  indicatorSettings: { strategy_visible: false, ema: true, ema_offset: 0 },
  ema: bars.map(row => row.close), emaSmoothing: { values: [], upper: [], lower: [] },
  chartAlerts: [], rulerMeasurement: null, priceZoom: 1, priceCenterOffset: 0,
  priceTag: noOp, css: () => '#fff', chartPrice: value => value.toFixed(2), xFor: (index, left, width) => left + (index + .5) * width,
  registerSegment: (...segment) => segments.push(segment), drawTrendDetails: noOp,
  drawingVisibleInWorkspace: noOp, drawHoldingLevels: noOp, drawAxisPriceTags: noOp, drawLastPrice: noOp,
  hitRegions: [], staticHitRegions: [], strategyLabelBoxes: [],
  localStorage: { getItem: key => state.get(key), setItem: (key, value) => state.set(key, value) },
  tvStateKey: 'isolated', bridgeRevision: 0, showToast: noOp, loadOlderHistoryNearEdge: noOp,
});
vm.runInContext(fs.readFileSync(path.join(assets, 'chart-coordinates.js'), 'utf8'), context);
context.chartCoordinates = context.window.AplusChartCoordinates;
context.chartCoordinates.configure({ daily: dates });
const scaleHelpers = ['priceScaleCoordinates','relativePriceAxis','drawSessionBreaks']
  .filter(name => source.includes(`function ${name}(`));
vm.runInContext(['clamp','sizeCanvas','saveViewState','loadPrototypeState','visibleWindow','panLimits','timeAxisTicks',
  'volumePaneFor','drawVolumePane', ...scaleHelpers, 'renderWorkspace','drawReplayBoundary','panViewFromGesture',
  'zoomAround','resetChartView','drawUserObject','dashPattern'].map(extract).join('\n'), context);
vm.runInContext(fs.readFileSync(path.join(assets, 'drawing-settings.js'), 'utf8'), context);
context.chartBoot.state = { view: { count: 204, offset: 0 } };
const render = () => context.renderWorkspace();
const lastX = () => canvas._view.xGlobal(context.replayIndex);
const midpoint = () => canvas._view.left + canvas._view.plotWidth / 2;
const drag = () => {
  render();
  context.panViewFromGesture({ startOffset: context.viewOffset, startPriceCenterOffset: 0,
    startPriceSpan: 2, plotHeight: canvas._view.plotHeight }, -canvas._view.plotWidth, 0);
  render();
};
const check = (name, fn) => {
  try { fn(); console.error(`PASS ${name}`); }
  catch (error) { console.error(`FAIL ${name}: ${error.message}`); process.exitCode = 1; }
  finally { context.bars = bars; context.activeTimeframeUnit = 'daily'; context.replayActive = false; context.replayIndex = bars.length - 1; context.resetChartView(); }
};

if (process.env.APLUS_BENCHMARK === '1') {
  for (const offset of [0, -11, -163]) {
    context.viewOffset = offset;
    for (let i = 0; i < 300; i++) render();
    const samples = [];
    for (let block = 0; block < 9; block++) {
      const start = performance.now();
      for (let i = 0; i < 300; i++) render();
      samples.push((performance.now() - start) / 300);
    }
    samples.sort((a,b) => a-b);
    console.log(`offset ${offset}: median ${samples[4].toFixed(4)} ms/frame`);
  }
} else {
  check('drag, return and dates beyond the calendar', () => {
    for (const unit of ['daily','weekly','monthly','m5']) {
      const original = context.bars;
      if (unit === 'm5') context.bars = bars.slice(0, 160).map((bar, i) => ({
        ...bar, date: `${bar.date} ${i % 2 ? '13:05' : '09:35'}:00`
      }));
      if (unit === 'weekly') context.bars = bars.filter(bar => new Date(bar.date).getUTCDay() === 5);
      if (unit === 'monthly') context.bars = bars.filter((bar,i) => bar.date.slice(0,7) !== bars[i+1]?.date.slice(0,7));
      context.replayIndex = context.bars.length - 1;
      context.activeTimeframeUnit = unit;
      context.resetChartView();
      const defaultX = lastX();
      drag();
      assert.ok(lastX() <= midpoint(), `${unit} must leave at least half the plot empty`);
      const ticks = context.timeAxisTicks(canvas._view);
      assert.ok(ticks.some(tick => tick.x > midpoint() && tick.index > context.replayIndex), unit);
      context.panViewFromGesture({startOffset:context.viewOffset,startPriceCenterOffset:0,startPriceSpan:2,
        plotHeight:canvas._view.plotHeight}, -context.viewOffset * canvas._view.candleWidth, 0);
      assert.equal(context.viewOffset, 0, 'drag back to the default offset');
      render();
      assert.equal(lastX(), defaultX);
      context.bars = original;
    }
    context.activeTimeframeUnit = 'daily';
  });
  check('wheel zoom retains the date under the pointer in future space', () => {
    drag();
    context.panViewFromGesture({startOffset:context.viewOffset,startPriceCenterOffset:0,startPriceSpan:2,
      plotHeight:canvas._view.plotHeight}, 24 * canvas._view.candleWidth, 0);
    render();
    const ratio = .65;
    const indexAtPointer = () => canvas._view.begin + ratio * (context.viewCount + 12) - .5;
    assert.ok(indexAtPointer() > context.replayIndex);
    const dateIndex = indexAtPointer();
    context.zoomAround(.92, ratio);
    assert.ok(context.viewOffset < 0);
    assert.ok(Math.abs(indexAtPointer() - dateIndex) <= .5);
    context.zoomAround(1 / .92, ratio);
    assert.ok(context.viewOffset < 0);
    assert.ok(Math.abs(indexAtPointer() - dateIndex) <= 1);
  });
  check('replay never renders future bodies or uses future OHLC', () => {
    context.replayActive = true;
    context.replayIndex = 360;
    const laterBar = bars[361];
    const originalHigh = laterBar.high;
    laterBar.high = 10000;
    try {
      drag();
      candleBodies = 0;
      render();
      assert.ok(lastX() <= midpoint(), 'replay also pans into blank space');
      assert.equal(canvas._view.rows.at(-1), bars[360]);
      assert.equal(candleBodies, canvas._view.rows.length + 2); // background and replay shading
      assert.ok(canvas._view.high < 20);
    } finally { laterBar.high = originalHigh; }
  });
  check('right-extended drawings reach the exact plot edge', () => {
    drag();
    const view = canvas._view;
    const drawing = {id:'test',a:{index:710,value:10},b:{index:734,value:10.1},
      c:{index:710,value:10.2},extendRight:true,fill:false};
    for (const type of ['trend','ray','channel']) {
      segments.length = 0;
      context.drawUserObject(ctx, view, {...drawing,type});
      assert.ok(segments.length > 0);
      assert.ok(segments.every(segment => Math.abs(segment[3] - (view.width-view.right)) < 1e-8), type);
    }
    segments.length = 0;
    context.drawUserObject(ctx, view, {...drawing,type:'channel',b:{index:710,value:10.1}});
    assert.equal(segments.length, 1);
    assert.equal(segments[0][3], view.xGlobal(710));
  });
  check('saveViewState restores the future offset at the same revision', () => {
    drag();
    context.saveViewState();
    const expected = context.viewOffset;
    assert.ok(expected <= -100);
    const stored = state.get('isolated-view');
    context.resetChartView();
    state.set('isolated-view', stored);
    const saved = context.loadPrototypeState().view;
    context.viewCount = saved.count;
    const limits = context.panLimits();
    context.viewOffset = context.clamp(saved.offset, limits.min, limits.max);
    render();
    assert.equal(context.viewOffset, expected);
    assert.ok(lastX() <= midpoint());
  });
  check('reopening a saved weekly view does not seed the daily view', () => {
    const daily = bars.slice();
    const weekly = daily.filter(bar => new Date(bar.date).getUTCDay() === 5);
    const lastWeek = Date.parse(weekly.at(-1).date);
    const futureWeeks = Array.from({ length: 48 }, (_, i) =>
      new Date(lastWeek + (i + 1) * 7 * 86400000).toISOString().slice(0, 10));
    context.chartCoordinates.configure({ daily: dates, weekly: futureWeeks });
    const savedView = { count: 96, offset: -32, priceZoom: 1.7, priceCenterOffset: .35 };
    Object.assign(context, {
      bars: daily.slice(), bridgeRevision: 7, futureViewsByTimeframe: new Map(),
      chartBoot: { production: true, name: 'Test', timeframe: 'daily', revision: 7,
        series: { daily, weekly }, state: { timeframe: 'weekly' } },
      undoStack: [], redoStack: [], calculateEma: noOp, updateReadout: noOp,
      updateReferenceReadout: noOp, refreshSeriesTitle: noOp, paintPeriodFavorites: noOp,
      periodLabel: unit => unit, savePrototypeState: noOp,
    });
    element.querySelector = () => element;
    classList.add = noOp;
    context.document.body = element;
    context.document.querySelectorAll = () => [];

    const view = () => ({
      count: context.viewCount, offset: context.viewOffset,
      priceZoom: context.priceZoom, priceCenterOffset: context.priceCenterOffset,
    });
    Object.assign(context, { viewCount: savedView.count, viewOffset: savedView.offset,
      priceZoom: savedView.priceZoom, priceCenterOffset: savedView.priceCenterOffset });
    context.saveViewState();
    Object.assign(context, { priceZoom: 1, priceCenterOffset: 0 });
    const initStart = source.indexOf('viewCount = Math.min(DEFAULT_VISIBLE_BARS, bars.length);');
    const initEnd = source.indexOf('function loadPrototypeState()', initStart);
    assert.ok(initStart >= 0 && initEnd > initStart);
    vm.runInContext([
      extract('applyProductionContext'), extract('switchProductionTimeframe'),
      'const initialPrototypeState = loadPrototypeState();',
      source.slice(initStart, initEnd), 'applyProductionContext();',
    ].join('\n'), context);

    assert.equal(context.activeTimeframeUnit, 'weekly');
    assert.deepEqual(view(), savedView);
    assert.equal(context.switchProductionTimeframe('daily'), true);
    assert.equal(context.activeTimeframeUnit, 'daily');
    assert.deepEqual(view(), { count: 204, offset: 0, priceZoom: 1, priceCenterOffset: 0 });
  });
}
if (!process.exitCode && process.env.APLUS_BENCHMARK !== '1') console.log(JSON.stringify({ok:true}));
