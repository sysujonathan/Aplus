/* TradingView interaction study and production A++ WebView behavior. */
const chartBoot = window.APLUS_CHART_BOOT || {};
const chartCoordinates = window.AplusChartCoordinates;
if(!chartBoot.production){
  Object.assign(chartBoot,{name:'升达林业',symbol:'sz.002259',
    series:{daily:structuredClone(bars),weekly:AplusChartIndicators.aggregate(bars,'weekly'),monthly:AplusChartIndicators.aggregate(bars,'monthly')},
    seriesCloseDates:window.AplusPrototypeCalendar?.closeDates||{}});
}
chartCoordinates.configure(chartBoot.production?chartBoot.axisDates:window.AplusPrototypeCalendar?.axisDates,
  chartBoot.externalMarket);
const tvStateKey = chartBoot.production
  ? `aplus-tv-${chartBoot.identity}`
  : 'aplus-tv-prototype-002259-v3';
const DEFAULT_VISIBLE_BARS = 204;
const DEFAULT_RIGHT_MARGIN_BARS = 12;
let RIGHT_MARGIN_BARS = DEFAULT_RIGHT_MARGIN_BARS;
const PAN_MIN_SPEED = .25; // CSS pixels per millisecond
const PAN_FRICTION = .006; // exponential decay per millisecond
let panAnimation = null;
let panInertiaEnabled = true;
try { panInertiaEnabled = localStorage.getItem(tvStateKey+'-pan-inertia') !== 'off'; } catch (_) {}
let activeTimeframeUnit = 'daily';
let heikinAshiSource;
const heikinAshiCache = [];
const futureViewsByTimeframe = new Map();
const focusDate = chartBoot.evidence?.bo_date || '2026-06-22';
const focusStartIndex = Math.max(0, bars.findIndex(row => row.date === focusDate));
const focusIndex = index => {
  const daily=chartBoot.series?.daily||bars;
  const date=chartCoordinates.dateAt(daily,focusStartIndex+index,'daily');
  return chartCoordinates.project({date,value:1},bars,activeTimeframeUnit).index;
};
const toolNames = {
  fib: '斐波那契回撤', fibExtension: '斐波那契趋势扩展', long: '多头仓位', ray: '水平射线', trend: '趋势线',
  horizontal: '水平线', vertical: '垂直线',
  short: '空头仓位', rectangle: '矩形', up: '向上箭头', down: '向下箭头',
  arrow: '箭头标记', path: '路径', xabcd: 'XABCD 形态', abcd: 'ABCD 形态', headShoulders:'头肩形态', channel: '平行通道', text: '文字', ruler: '测量',
  anchoredVwap: '锚定 VWAP', fixedVolumeProfile: '固定范围成交量分布图', anchoredVolumeProfile: '锚定成交量分布图',
  fibTimeZone:'斐波那契时区', fibTrendTime:'斐波那契趋势时间',
  dateRange: '日期范围', datePriceRange: '日期和价格范围',
  gannFan: '江恩扇', gannBox: '江恩箱'
};
toolNames.regressionTrend='回归趋势通道';
Object.assign(toolNames,globalThis.AplusFibChannelFan?.labels);
// Crossline labels and appearance are per drawing or explicit template;
// do not enroll this tool in shared automatic style preferences.
const crossLineLabel = '交叉线';
const onePointTools = new Set(['ray', 'horizontal', 'vertical', 'crossLine', 'up', 'down', 'text', 'anchoredVwap', 'anchoredVolumeProfile']);
const fibLevelDefaults = [
  [0, true, '#4caf50'], [.236, false, '#4caf50'], [.382, false, '#4caf50'], [.5, true, '#4caf50'],
  [.618, false, '#4caf50'], [.786, false, '#4caf50'], [1, true, '#4caf50'], [1.618, false, '#4caf50'],
  [2.618, false, '#4caf50'], [3.618, false, '#4caf50'], [4.236, false, '#4caf50'], [1.272, false, '#4caf50'],
  [1.414, false, '#4caf50'], [2.272, false, '#4caf50'], [2.414, false, '#4caf50'], [2, false, '#4caf50'],
  [3, false, '#4caf50'], [3.272, false, '#4caf50'], [3.414, false, '#4caf50'], [4, false, '#4caf50'],
  [4.272, false, '#4caf50'], [4.414, false, '#4caf50'], [4.618, false, '#4caf50'], [4.764, false, '#4caf50']
];
const fibVisibilityDefaults = {
  ticks: { enabled: true }, seconds: { enabled: true, min: 1, max: 59 },
  minutes: { enabled: true, min: 1, max: 59 }, hours: { enabled: true, min: 1, max: 24 },
  days: { enabled: true, min: 1, max: 366 }, weeks: { enabled: true, min: 1, max: 52 },
  months: { enabled: true, min: 1, max: 12 }, ranges: { enabled: true }
};
Object.assign(toolNames,globalThis.AplusPitchfork?.labels);
const defaultObjects = chartBoot.production ? [] : [
  { id: 'trend-1', type: 'trend', a: { index: focusIndex(20), value: 3.43 }, b: { index: focusIndex(70), value: 5.34 }, color: '#f23645', width: 1, dash: 'solid', visible: true, createdAtIndex: focusIndex(70) },
  { id: 'fib-1', type: 'fib', a: { index: focusIndex(21), value: 3.14 }, b: { index: focusIndex(60), value: 4.98 }, color: '#4caf50', width: 1, dash: 'solid', visible: true, createdAtIndex: focusIndex(70) },
  { id: 'channel-1', type: 'channel', a: { index: focusIndex(64), value: 4.45 }, b: { index: focusIndex(78), value: 5.45 }, color: '#21b9d6', width: 1, dash: 'solid', visible: true, createdAtIndex: focusIndex(70) },
  { id: 'long-1', type: 'long', a: { index: focusIndex(66), value: 4.76 }, b: { index: focusIndex(78), value: 5.98 }, stop: 4.08, color: '#8d939c', width: 1, dash: 'solid', visible: true, createdAtIndex: focusIndex(70) }
];

let activeDrawingTool = null;
let draftAnchor = null;
let draftCursor = null;
let draftPoints = [];
let pendingDrawingText = null;
let rulerMeasurement = null;
let cursorMode = 'cross';
let selectedId = null;
let gesture = null;
let seriesRefreshPending = false;
let priceZoom = 1;
let priceCenterOffset = 0;
let magnetEnabled = true;
let hitRegions = [];
let staticHitRegions = [];
let hoverPoint = null;
let strategyLabelBoxes = [];
let replayActive = false;
let replayPlaying = false;
let replaySpeedValue = 1;
let replayIntervalUnit = 'auto';
let replayTimer = null;
let preReplayView = null;
let replayCutoffDate = null;
let linkedReplayCutoff = null;
let objectSettingsSnapshot = null;
let objectSettingsHistory = null;
let replayCalendarCursor = new Date(`${bars[Math.max(0, bars.length - 35)].date.slice(0, 10)}T00:00:00`);
const initialPrototypeState = loadPrototypeState();
let replayBookmarkDate = initialPrototypeState.replayDate || null;
let drawingTemplates = structuredClone(initialPrototypeState.templates || {});
let userObjects = chartBoot.production
  ? structuredClone(chartBoot.drawings || initialPrototypeState.objects || [])
  : initialPrototypeState.objects || structuredClone(defaultObjects);
let chartAlerts = structuredClone(chartBoot.alerts || []);
let editingAlertId = null;
let undoStack = [];
let redoStack = [];
let bridgeRevision = Number(chartBoot.revision || 0);
let bridgeSaveChain = Promise.resolve();
let bridgeSaveFailed = false;
let workspaceRenderFrame = null;
let workspaceRenderMode = null;
let viewSaveTimer = null;

function scheduleWorkspaceRender(mode = 'all') {
  workspaceRenderMode = workspaceRenderMode === 'all' || mode === 'all' ? 'all' : 'overlay';
  if (workspaceRenderFrame !== null) return;
  workspaceRenderFrame = requestAnimationFrame(() => {
    const next = workspaceRenderMode || 'all';
    workspaceRenderFrame = null; workspaceRenderMode = null;
    renderWorkspace(next);
  });
}

function flushWorkspaceRender(mode = null) {
  if (workspaceRenderFrame !== null) cancelAnimationFrame(workspaceRenderFrame);
  const next = mode || workspaceRenderMode;
  workspaceRenderFrame = null; workspaceRenderMode = null;
  if (next) renderWorkspace(next);
}

function scheduleViewStateSave() {
  clearTimeout(viewSaveTimer);
  viewSaveTimer = setTimeout(() => { viewSaveTimer = null; saveViewState(); }, 180);
}

function saveViewState() {
  // Zoom/pan are browsing preferences, not edits to the saved analysis.
  // Remember them in the browser when possible; never queue a Store write or
  // turn a failed preference write into an unsaved-drawing switch barrier.
  const view = replayActive && typeof preReplayView !== 'undefined' && preReplayView ? preReplayView :
    {count:viewCount,offset:viewOffset,priceZoom,priceCenterOffset,...window.aplusComparisonPriceView?.()};
  try { localStorage.setItem(tvStateKey+'-view', JSON.stringify({
    revision:bridgeRevision, view:{historyVersion:1,count:view.count,offset:view.offset,
      priceZoom:view.priceZoom,priceCenterOffset:view.priceCenterOffset}})); } catch (_) {}
}

function sizeCanvas(target, width, height, ratio) {
  const pixelWidth = Math.max(1, Math.round(width * ratio));
  const pixelHeight = Math.max(1, Math.round(height * ratio));
  if (target.width === pixelWidth && target.height === pixelHeight) return false;
  target.width = pixelWidth; target.height = pixelHeight;
  return true;
}
const indicatorDefaults = {ema:true, ema_length:20, ema_source:'close', ema_offset:0, ema_width:1.5, ema_alpha:1,
  extra_emas:[], volume:false, technical_studies:null, price_scale:'linear',
  ema_color:'#ff9800', chart_type:'candles', magnet:true, strategy_visible:true, drawings_visible:true,
  horizontal_grid:true, vertical_grid:true, inverted_scale:false, session_breaks:false, cursor_mode:'cross', floating_data_window:true,
  ema_daily:true, ema_weekly:true, ema_monthly:true, indicators_visible:true,
  lock_drawings:false, hide_scope:'drawings', favorites_visible:true, sidebar_open:false,
  ema_smoothing:'none', ema_smooth_length:14, ema_bb_deviation:2, ema_smooth_color:'#fdd835',
  ema_price_labels:true,ema_values:true,ema_inputs:true,ema_precision:'default',
  ema_timeframe:'chart',ema_wait_close:true,ema_smooth_visible:true,ema_bb_visible:true,
  ema_smooth_alpha:1,ema_bb_upper_alpha:1,ema_bb_lower_alpha:1,
  ema_bb_upper_color:'#26a69a',ema_bb_lower_color:'#26a69a',ema_bb_fill_color:'#26a69a',ema_bb_fill_alpha:.1,
  auto_vwap:null, session_profile:null, btc_footprint:null};
let indicatorSettings = {...indicatorDefaults,
  ...Object.fromEntries(Object.entries(chartBoot.settings || {}).filter(([key]) => key in indicatorDefaults)),
  ...Object.fromEntries(Object.entries(initialPrototypeState.indicators || {}).filter(([key]) => key in indicatorDefaults))};
indicatorSettings.cursor_mode=preferredChartCursor();
let indicatorUndoStack = [];
let indicatorRedoStack = [];
let emaSmoothing = {values:[],upper:[],lower:[]};
let extraEmaSeries = [];
magnetEnabled = indicatorSettings.magnet !== false;
drawingsVisible = indicatorSettings.drawings_visible !== false;
viewCount = Math.min(DEFAULT_VISIBLE_BARS, bars.length);
viewOffset = 0;

function restoreInitialView(timeframe) {
  // The boot series still has its default view when switching to the saved period.
  if (timeframe !== activeTimeframeUnit && !switchProductionTimeframe(timeframe, false)) return;
  const view = initialPrototypeState.view;
  if (!view) return;
  viewCount = clamp(Number(view.count) || DEFAULT_VISIBLE_BARS, indicatorSettings.chart_type==='footprint' ? 4 : 18, bars.length);
  const limits = panLimits();
  viewOffset = clamp(Number(view.offset) || 0, limits.min, limits.max);
  priceZoom = clamp(Number(view.priceZoom) || 1, .45, 7);
  priceCenterOffset = Number(view.priceCenterOffset) || 0;
}

function loadPrototypeState() {
  if (chartBoot.production && chartBoot.state) {
    const state = structuredClone(chartBoot.state);
    try {
      const preference = JSON.parse(localStorage.getItem(tvStateKey+'-view') || 'null');
      if (preference && preference.revision === Number(chartBoot.revision || 0)) state.view = preference.view;
    } catch (_) {}
    if (state.view?.historyVersion !== 1 && ['candidate','watch','holding'].includes(chartBoot.contextKind)) {
      state.view = {historyVersion:1, count:DEFAULT_VISIBLE_BARS, offset:0, priceZoom:1, priceCenterOffset:0};
      try { localStorage.setItem(tvStateKey+'-view',JSON.stringify({revision:Number(chartBoot.revision||0),view:state.view})); } catch (_) {}
    }
    return state;
  }
  try { return JSON.parse(localStorage.getItem(tvStateKey) || '{}'); } catch (_) { return {}; }
}

function savePrototypeState(flushOnly = false) {
  try {
    if(flushOnly)window.flushChartColorEditor?.();
    if (flushOnly && typeof viewSaveTimer !== 'undefined' && viewSaveTimer !== null) {
      clearTimeout(viewSaveTimer); viewSaveTimer = null; saveViewState();
    }
    if(flushOnly){
      window.flushChartInlineEditor?.(true,true);
      // An idle second view must not write its stale document merely on close.
      // Actual edits already queued immutable snapshots through this function.
      if(!bridgeSaveFailed)return bridgeSaveChain;
    }
    window.flushChartInlineEditor?.(true,false);
    window.aplusWorkspaceBeforeSave?.();
    userObjects.forEach(object => chartCoordinates.capture(object, bars, activeTimeframeUnit));
    globalThis.AplusPitchfork?.beforeSave(userObjects,drawingTemplates);
    const toolbar = document.querySelector('#favoriteTools');
    const persistentView = replayActive && typeof preReplayView !== 'undefined' && preReplayView ? preReplayView :
      {count:viewCount,offset:viewOffset,priceZoom,priceCenterOffset,timeframe:activeTimeframeUnit,
        ...window.aplusComparisonPriceView?.()};
    const state = {
      objects: structuredClone(userObjects),
      templates: structuredClone(drawingTemplates),
      toolbar: { left: toolbar.style.left, top: toolbar.style.top, userMoved: typeof favoriteToolbarMoved==='undefined'?false:favoriteToolbarMoved },
      view: {historyVersion:1,count:persistentView.count,offset:persistentView.offset,priceZoom:persistentView.priceZoom,priceCenterOffset:persistentView.priceCenterOffset},
      timeframe: persistentView.timeframe,
      replayMarks: window.aplusNamedReplayMarks?.() || [],
      replayDate: typeof replayBookmarkDate !== 'undefined' ? replayBookmarkDate : null
    };
    state.indicators = typeof indicatorSettings === 'undefined' ? {} :
      {...structuredClone(indicatorSettings), magnet:magnetEnabled, drawings_visible:drawingsVisible};
    try { localStorage.setItem(tvStateKey, JSON.stringify(state)); } catch (_) { /* Store remains authoritative. */ }
    if (chartBoot.production && window.pywebview?.api?.save_state) {
      const styles = window.AplusDrawingStyles;
      const styleSnapshot = styles?.snapshot();
      window.aplusWorkspaceSaveStarted?.();
      document.querySelector('.save-state').innerHTML = '<span class="saved-dot"></span>正在保存到本机…';
      const sessionToken = chartBoot.sessionToken;
      bridgeSaveChain = bridgeSaveChain.then(() => {
        // Each immutable edit waits for the preceding acknowledged revision.
        // Capture the session now, but never queue a stale expected revision.
        const drawingStyleChanges = styles?.changes(styleSnapshot);
        const outgoing = drawingStyleChanges && Object.keys(drawingStyleChanges).length
          ? {...state, drawingStyleChanges} : state;
        const saveArgs = [outgoing, bridgeRevision];
        if (sessionToken != null) saveArgs.push(sessionToken);
        return window.pywebview.api.save_state(...saveArgs);
      })
        .then(result => {
          styles?.acknowledge(styleSnapshot);
          window.aplusWorkspaceSaveFinished?.();
          bridgeRevision = Number(result.revision);
          if (Array.isArray(result.alerts)) { chartAlerts = result.alerts; updateObjectTree(); }
          bridgeSaveFailed = false;
          document.querySelector('.save-state').innerHTML = '<span class="saved-dot"></span>所有更改已保存到本机';
        }).catch(error => {
          window.aplusWorkspaceSaveFinished?.();
          bridgeSaveFailed = true;
          document.querySelector('.save-state').textContent = `尚未保存：${error.message || error}`;
        });
    }
    return bridgeSaveChain;
  } catch (error) {
    bridgeSaveFailed = true;
    document.querySelector('.save-state').textContent = `尚未保存：${error.message || error}`;
    return Promise.resolve();
  }
}

function rememberObjects() {
  globalThis.AplusPitchfork?.rememberForRemoval(userObjects);
  if (objectSettingsSnapshot && objectSettingsHistory) { objectSettingsHistory.dirty=true; return; }
  userObjects.forEach(object => chartCoordinates.capture(object, bars, activeTimeframeUnit));
  undoStack.push(structuredClone(userObjects));
  indicatorUndoStack.push(structuredClone(indicatorSettings));
  if (undoStack.length > 30) { undoStack.shift(); indicatorUndoStack.shift(); }
  redoStack = [];
  indicatorRedoStack = [];
  updateUndoButtons();
}

let closingWorkspace = false;
['pointerdown', 'keydown', 'input', 'change', 'click', 'wheel'].forEach(type =>
  document.addEventListener(type, event => {
    if (closingWorkspace) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, { capture: true, passive: false }));
window.aplusFlushAndClose = async () => {
  if (closingWorkspace) { window.aplusCloseRequested = true; return; }
  document.activeElement?.blur?.();
  closingWorkspace = true;
  try {
    await savePrototypeState(true);
    if (bridgeSaveFailed) throw new Error('最后的修改尚未保存');
    await window.pywebview.api.finish_close();
  } catch (error) {
    closingWorkspace = false;
    try { await window.pywebview.api.cancel_close(); } catch (_) { /* Native guard also permits retry on bridge errors. */ }
    showToast(`${error.message || error}，窗口已保留，请重试关闭`);
  }
};

function updateUndoButtons() {
  document.querySelector('#undoAction').classList.toggle('muted', undoStack.length === 0);
  document.querySelector('#redoAction').classList.toggle('muted', redoStack.length === 0);
}

function clamp(value, min, max) { return Math.max(Math.min(min, max), Math.min(max, value)); }
function visibleWindow() {
  const maxEnd = Math.min(replayIndex + 1, bars.length);
  const begin = Math.max(0, Math.round(maxEnd - viewCount - viewOffset));
  const end = Math.min(maxEnd, begin + viewCount + RIGHT_MARGIN_BARS);
  return { begin, end, data: bars.slice(begin, end) };
}

function heikinAshiAt(index) {
  if (indicatorSettings.chart_type !== 'heikinAshi' || index < 0 || index > replayIndex || !bars[index]) return null;
  // The feed replaces every row object on a period switch, backfill or refresh.
  if (heikinAshiSource !== bars[0]) {
    heikinAshiSource = bars[0];
    heikinAshiCache.length = 0;
  }
  for (let i = heikinAshiCache.length; i <= index; i++) {
    heikinAshiCache.push(AplusChartIndicators.heikinAshiRow(bars[i],heikinAshiCache[i-1]));
  }
  return heikinAshiCache[index];
}

function heikinAshiWindow(visible) {
  if (!heikinAshiAt(visible.end - 1)) return null;
  return heikinAshiCache.slice(visible.begin,visible.end);
}

function panLimits() {
  const maxEnd=Math.min(replayIndex+1,bars.length);
  return {min:-Math.floor(viewCount*.8),max:Math.max(0,maxEnd-viewCount)};
}

let readingOlderHistory = null;
const historyEnd = new Map();
const historyEndNotice = new Map();

function showHistoryEnd(unit, before) {
  if (visibleWindow().begin !== 0 || historyEndNotice.get(unit) === before) return;
  historyEndNotice.set(unit, before);
  showToast(/^m\d+$/.test(unit) ? `已到可用分钟行情起点（${before}）` : `已到本地行情起点（${before}）`);
}

function prependChartHistory(unit, rows, closeDates) {
  chartBoot.series[unit] = rows.concat(chartBoot.series[unit]);
  if (unit === 'daily' && chartBoot.baseDailySeries) {
    chartBoot.baseDailySeries = rows.concat(chartBoot.baseDailySeries);
  }
  Object.assign(chartBoot.seriesCloseDates[unit], closeDates ||
    Object.fromEntries(rows.map(row => [row.date, row.date])));
  const dates = /^m\d+$/.test(unit) ? null :
    [...new Set([...(chartBoot.axisDates[unit] || []), ...rows.map(row => row.date)])].sort();
  repaintCurrentSeries({ prepend: true, axisDates: dates });
  if (/^m\d+$/.test(unit) && typeof refreshSeriesTitle==='function') refreshSeriesTitle(unit);
}

async function loadOlderHistoryNearEdge(targetDate = null) {
  if ((!chartBoot.embedded && !window.pywebview?.api?.read_older_minutes) || replayActive || draftAnchor || gesture || closingWorkspace ||
      (!targetDate && visibleWindow().begin > 36)) return;
  if (readingOlderHistory) return targetDate ? readingOlderHistory : undefined;
  const unit = activeTimeframeUnit;
  const before = bars[0].date;
  if (/^m\d+$/.test(unit)) {
    const history = chartBoot.minuteHistory?.[unit];
    const edge = history?.findIndex(row => row.date === before);
    if (edge > 0) prependChartHistory(unit, history.slice(Math.max(0, edge - 400), edge));
    else {
      const api = window.pywebview?.api;
      if (!api?.read_older_minutes || chartBoot.externalMarket || historyEnd.get(unit) === before) {
        showHistoryEnd(unit, before);
        return;
      }
      const token = chartBoot.sessionToken;
      readingOlderHistory = Promise.resolve().then(async () => {
        const args = token == null ? [unit, before] : [unit, before, token];
        const result = await api.read_older_minutes(...args);
        if (chartBoot.sessionToken !== token || activeTimeframeUnit !== unit || replayActive ||
            draftAnchor || gesture || closingWorkspace || chartBoot.series[unit][0].date !== before) return;
        if (result.rows?.length) {
          chartBoot.minuteHistory ||= {};
          chartBoot.minuteHistory[unit] = result.rows.concat(chartBoot.minuteHistory[unit] || chartBoot.series[unit]);
          prependChartHistory(unit, result.rows);
        }
        else { historyEnd.set(unit, before); showHistoryEnd(unit, before); }
      }).catch(() => {
        if (!closingWorkspace && chartBoot.sessionToken === token) showToast('暂时无法读出已保存的分钟K线');
      });
      try { await readingOlderHistory; }
      finally { readingOlderHistory = null; }
    }
    return;
  }
  if (!chartBoot.embedded) return;
  const history = chartBoot.snapshotHistory;
  const api = window.pywebview?.api;
  if (!history?.initial[unit] || !api?.read_older_history) return;
  if (before <= history.start || historyEnd.get(unit) === before) {
    showHistoryEnd(unit, before);
    return;
  }
  readingOlderHistory = Promise.resolve().then(async () => {
    const { rows, closeDates } = await api.read_older_history(unit, before, chartBoot.sessionToken);
    if (activeTimeframeUnit !== unit || replayActive || draftAnchor || gesture || closingWorkspace ||
        chartBoot.series[unit][0].date !== before) return;
    if (rows.length) prependChartHistory(unit, rows, closeDates);
    else {
      historyEnd.set(unit, before);
      showHistoryEnd(unit, before);
    }
  }).catch(() => {
    if (!closingWorkspace && activeTimeframeUnit === unit) showToast('暂时无法补载早期K线');
  });
  try {
    await readingOlderHistory;
  } finally {
    readingOlderHistory = null;
  }
}

function dashPattern(style) {
  if (style === 'dashed') return [7, 5];
  if (style === 'dotted') return [2, 4];
  return [];
}

function ensureFibSettings(object) {
  if (!object || object.type !== 'fib') return object;
  object.fibLevels = Array.isArray(object.fibLevels) && object.fibLevels.length
    ? object.fibLevels
    : fibLevelDefaults.map(([value, enabled, color]) => ({
      value, enabled: object.fibExtension ? [0,.618,1,1.618,2.618].includes(value) : enabled, color
    }));
  object.fibVisibility = object.fibVisibility || structuredClone(fibVisibilityDefaults);
  for (const [key, defaults] of Object.entries(fibVisibilityDefaults)) {
    object.fibVisibility[key] = { ...defaults, ...(object.fibVisibility[key] || {}) };
  }
  object.fibExtend = object.fibExtend || (object.fibExtension ? 'right' : 'none');
  object.fibLevelFormat = object.fibLevelFormat || 'value';
  object.fibLabelHorizontal = object.fibLabelHorizontal || 'left';
  object.fibLabelVertical = object.fibLabelVertical || 'middle';
  object.fibTextHorizontal = object.fibTextHorizontal || 'center';
  object.fibTextVertical = object.fibTextVertical || 'middle';
  object.fibFontSize = object.fibFontSize || 12;
  return object;
}

function fibLevelPrice(object, level) {
  const extension = object.fibExtension && object.c;
  const value = Number(level.value);
  const ratio = object.fibReverse ? (extension ? -value : 1 - value) : value;
  const a = object.a.value, b = (object.b || object.a).value;
  const base = extension ? object.c.value : a;
  return object.fibLog ? Math.exp(Math.log(base) + (Math.log(b) - Math.log(a)) * ratio)
    : base + (b - a) * ratio;
}

function loadFibTemplate(extension) {
  const saved = drawingTemplates[extension ? 'fibExtension' : 'fib'];
  if (saved) return structuredClone(saved);
  if (chartBoot.production || extension) return null;
  try { return JSON.parse(localStorage.getItem(`${tvStateKey}-fib-template`) || 'null'); } catch (_) { return null; }
}

function saveFibTemplate(object) {
  const template = Object.fromEntries(Object.entries(object).filter(([key]) =>
    key === 'color' || key === 'width' || key === 'dash' || (key.startsWith('fib') && key !== 'fibExtension')));
  drawingTemplates[object.fibExtension ? 'fibExtension' : 'fib'] = structuredClone(template);
  savePrototypeState();
}

function objectVisibleAtTimeframe(object) {
  // A nearest-bar fallback must never pin an unloaded trend endpoint to bar zero.
  if (object.type === 'trend' && [object.a,object.b].some(point =>
      point?.date && point.index === 0 && point.date < bars[0].date &&
      chartCoordinates.indexForDate(bars,point.date,activeTimeframeUnit) < 0)) return false;
  if (object.type === 'pitchfork' && !globalThis.AplusPitchfork?.available(object)) return false;
  if (object.visibility?.[activeTimeframeUnit] === false) return false;
  if(object.type==='regressionTrend')return globalThis.window?.AplusRegression?.status(object).state==='ready';
  if (object.type === 'priceNote') return window.AplusPriceNote?.available(object) === true &&
    (!/^m\d+$/.test(activeTimeframeUnit) || object.visibility?.minutes !== false);
  if (object.type !== 'fib') return true;
  const visibility = ensureFibSettings(object).fibVisibility;
  const minutes = /^m\d+$/.test(activeTimeframeUnit) ? Number(activeTimeframeUnit.slice(1)) : null;
  const key = minutes ? minutes < 60 ? 'minutes' : 'hours' :
    activeTimeframeUnit === 'weekly' ? 'weeks' : activeTimeframeUnit === 'monthly' ? 'months' : 'days';
  const count = minutes ? minutes < 60 ? minutes : minutes / 60 : 1;
  const setting=visibility[key];
  return setting?.enabled !== false && (setting?.min??1)<=count && (setting?.max??count)>=count;
}

function segmentDistance(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const length = dx * dx + dy * dy;
  if (!length) return Math.hypot(px - ax, py - ay);
  const t = clamp(((px - ax) * dx + (py - ay) * dy) / length, 0, 1);
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function registerSegment(id, ax, ay, bx, by, tolerance = 7, handle = null) {
  hitRegions.push({ id, handle, hit: (x, y) => segmentDistance(x, y, ax, ay, bx, by) <= tolerance });
}

function registerRect(id, x1, y1, x2, y2) {
  const left = Math.min(x1, x2) - 6;
  const right = Math.max(x1, x2) + 6;
  const top = Math.min(y1, y2) - 6;
  const bottom = Math.max(y1, y2) + 6;
  hitRegions.push({ id, handle: null, hit: (x, y) => x >= left && x <= right && y >= top && y <= bottom });
}

function registerHandle(id, handle, x, y) {
  hitRegions.push({ id, handle, hit: (px, py) => Math.hypot(px - x, py - y) <= 9 });
}

function registerPolygon(id, points) {
  hitRegions.push({id,handle:null,hit:(x,y)=>{
    let inside=false;
    for(let i=0,j=points.length-1;i<points.length;j=i++){
      const [ax,ay]=points[i],[bx,by]=points[j];
      if((ay>y)!==(by>y)&&x<(bx-ax)*(y-ay)/(by-ay)+ax)inside=!inside;
    }
    return inside;
  }});
}

function hitRegion(x, y) {
  for (let index = hitRegions.length - 1; index >= 0; index -= 1) {
    if (hitRegions[index].hit(x, y)) return hitRegions[index];
  }
  return null;
}
function hitObject(x, y) { return hitRegion(x, y)?.id || null; }

function isManualPattern(kind) {
  return globalThis.window?.AplusXabcd?.isType?.(kind) === true;
}
function patternTool(object) {
  return isManualPattern(object?.path_pattern) ? object.path_pattern : null;
}
function stampPatternEdit(object) {
  // A retrospective edit is not knowledge available to an earlier replay.
  const now=replayActive ? replayCutoffDate || bars[replayIndex].date : bars.at(-1).date;
  if(!object.patternEditedAt || window.AplusXabcd.instant(now)>window.AplusXabcd.instant(object.patternEditedAt))
    object.patternEditedAt=now;
}

function patternReplayPending() {
  return typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff &&
    document.body.classList.contains('linked-replay-pending');
}
function watchPatternFollowerCurtain() {
  // No bar at this clock: the old canvas stays behind a curtain. Update our
  // separate tree before the next paint, whether the clock was changed by the
  // workspace glue or by a page-level command. Availability also checks the
  // curtain synchronously, so programmatic reads cannot race the observer.
  let wasPending=Boolean(patternReplayPending());
  const observer=new MutationObserver(()=>{
    const pending=Boolean(patternReplayPending());
    if(pending===wasPending)return;
    wasPending=pending;
    if(!userObjects.some(o=>o.path_pattern && patternTool(o)))return;
    if(pending && patternTool(userObjects.find(o=>o.id===selectedId)))selectObject(null);
    renderWorkspace.patternTreeExposure='';updateObjectTree();
  });
  observer.observe(document.body,{attributes:true,attributeFilter:['class']});
}
watchPatternFollowerCurtain();
function manualPatternAvailable(object) {
  if(patternReplayPending())return false;
  return window.AplusXabcd.available(object,bars,replayIndex,replayActive ? replayCutoffDate || bars[replayIndex]?.date : null);
}

// Crossline is a saved price/time annotation, not the transient crosshair.
function crossLineClock() {
  return (typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff) ||
    (replayActive ? replayCutoffDate || bars[replayIndex]?.date : null);
}
function crossLineBasis() {
  const raw=/^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment || '不复权' : chartBoot.adjustment;
  return ({raw:'不复权',none:'不复权',qfq:'前复权',hfq:'后复权'})[raw] || raw;
}
function crossLineAvailable(object) {
  if (window.aplusPriceMovementCanvas?.() || !object.a || !Number.isFinite(object.a.value) || object.a.value <= 0) return false;
  const basis = crossLineBasis();
  const original = ({raw:'不复权',none:'不复权',qfq:'前复权',hfq:'后复权'})[object.priceBasis] || object.priceBasis;
  if (!['不复权','前复权','后复权'].includes(basis) || basis !== original) return false;
  const row = bars[object.a.index];
  if (!row || object.a.index > replayIndex ||
      chartCoordinates.indexForDate([row],object.a.date,activeTimeframeUnit) !== 0) return false;
  const cutoff = crossLineClock();
  if (!cutoff) return !replayActive;
  if (document.body.classList.contains('linked-replay-pending')) return false;
  const stamp = t => String(t || '').replace(' ', 'T');
  return [object.a.date,object.createdAtDate,object.patternEditedAt || object.createdAtDate]
    .every(t => t && stamp(t) <= stamp(cutoff));
}
function crossLinePoint(point) {
  if (window.aplusPriceMovementCanvas?.() || replayPlaying || indicatorSettings.lock_drawings ||
      document.body.classList.contains('linked-replay-pending')) return null;
  const index = Math.round(point.index), row = index >= 0 && index <= replayIndex ? bars[index] : null;
  const cutoff=crossLineClock(), basis=crossLineBasis();
  if (!row?.date || !Number.isFinite(point.value) || point.value <= 0 ||
      (cutoff && String(row.date).replace(' ', 'T') > String(cutoff).replace(' ', 'T')) ||
      (replayActive && !cutoff) || !['不复权','前复权','后复权'].includes(basis)) return null;
  return {index,value:point.value,date:row.date};
}
function drawingVisibleInWorkspace(object) {
  if (object?.type === 'crossLine') return drawingsVisible && object.visible !== false &&
    objectVisibleAtTimeframe(object) && crossLineAvailable(object);
  if (object?.path_pattern && patternTool(object)) return drawingsVisible && object.visible!==false && objectVisibleAtTimeframe(object) && manualPatternAvailable(object);
  return Boolean(object && drawingsVisible && object.visible !== false && objectVisibleAtTimeframe(object) &&
    (object.fibTimeKind ? globalThis.window?.AplusFibTime?.available(object,window.AplusFibTime.scope()) :
     !replayActive || (object.createdAtDate || bars[object.createdAtIndex ?? bars.length - 1]?.date) <=
      (replayCutoffDate || bars[replayIndex]?.date)));
}

function timeAxisTicks(view) {
  const candidates=[];
  const {begin, candleWidth, xGlobal, width, right} = view;
  const unit = activeTimeframeUnit;
  const intradayMode = /^m\d+$/.test(unit);
  const showMinor = candleWidth >= 9 && (intradayMode || unit === 'daily');
  const stride = showMinor ? [1,2,5,10,20,50,100].find(step => step >= 72/candleWidth) || 100 : 0;
  const readDate = chartCoordinates.axisReader(bars, unit);
  const periodLength = intradayMode ? 10 : 7;
  let previousPeriod = readDate(begin-1)?.slice(0, periodLength);
  const lastOffset = Math.min(Math.ceil(viewCount + RIGHT_MARGIN_BARS) - 1,
    Math.floor((width - right - 28 - xGlobal(begin)) / candleWidth));
  for (let offset = 0; offset <= lastOffset; offset++) {
    const index = begin + offset;
    const day = readDate(index);
    if (!day) break;
    const period = day.slice(0, periodLength);
    const boundary = period !== previousPeriod;
    let label = null, priority = 0;
    if (intradayMode) {
      // Always label session dates, and show minute labels when there is room.
      if (boundary || offset === 0) { label = day.slice(5,10); priority = 3; }
      else if (showMinor && index % stride === 0) { label = day.slice(11,16); priority = 1; }
    } else if ((boundary && previousPeriod && period.slice(0,4) !== previousPeriod.slice(0,4))
        || (offset === 0 && unit === 'monthly')) {
      label = day.slice(0,4); priority = 3;
    } else if ((boundary || offset === 0) && (unit !== 'monthly' || candleWidth >= 36)) {
      label = `${Number(day.slice(5,7))}月`; priority = 2;
    } else if (showMinor && index % stride === 0) {
      label = String(Number(day.slice(8,10))); priority = 1;
    }
    if (label) candidates.push({index,x:xGlobal(index),label,priority,date:day});
    previousPeriod = period;
  }
  const selected=[];
  candidates.sort((a,b)=>b.priority-a.priority||a.index-b.index).forEach(tick=>{
    if(selected.every(other=>Math.abs(tick.x-other.x)>=60))selected.push(tick);
  });
  return selected.sort((a,b)=>a.index-b.index);
}

function volumePaneFor(rows, top, bottom) {
  if (!indicatorSettings.volume || indicatorSettings.indicators_visible === false || bottom <= top + 4) return null;
  const height = Math.min(100, Math.max(1, Math.round((bottom - top) * .24)));
  const max = rows.reduce((peak, row) => Number.isFinite(row.volume) ? Math.max(peak, row.volume) : peak, 0);
  return {top:bottom - height, bottom, height, max};
}

function storedAlertPeriod(unit) {
  return ({m1:'1m',m5:'5m',m15:'15m',m30:'30m',m60:'1h'})[unit] || unit;
}

function formatBarVolume(value, partial = false) {
  if (!Number.isFinite(value) || value < 0) return '—';
  return value.toLocaleString('zh-CN', {maximumFractionDigits:8}) + (partial ? '（部分）' : '');
}

function drawVolumePane(ctx, view) {
  const pane = view.volumePane;
  if (!pane) return;
  ctx.save();
  ctx.strokeStyle = css('--grid');
  ctx.beginPath(); ctx.moveTo(view.left, pane.top + .5); ctx.lineTo(view.width, pane.top + .5); ctx.stroke();
  ctx.beginPath(); ctx.rect(view.left, pane.top + 1, view.plotWidth, pane.height - 1); ctx.clip();
  const width = Math.max(1, view.candleWidth * .62);
  view.rows.forEach((row, index) => {
    if (!Number.isFinite(row.volume) || row.volume <= 0 || pane.max <= 0) return;
    const height = Math.max(1, row.volume / pane.max * (pane.height - 3));
    ctx.fillStyle = row.close >= row.open ? '#a7afb9' : '#2962ff';
    ctx.fillRect(view.xGlobal(view.begin + index) - width / 2, pane.bottom - height, width, height);
  });
  ctx.restore();
}

function drawCloseSeries(ctx, view, type) {
  const {rows, xGlobal, begin, y} = view;
  ctx.save();
  ctx.beginPath();
  rows.forEach((row, i) => {
    const x = xGlobal(begin + i), close = y(row.close);
    if (i === 0) {
      ctx.moveTo(x, close);
      return;
    }
    if (type === 'stepLine') {
      const boundary = (xGlobal(begin + i - 1) + x) / 2;
      ctx.lineTo(boundary, y(rows[i - 1].close));
      ctx.lineTo(boundary, close);
    }
    ctx.lineTo(x, close);
  });
  ctx.strokeStyle = '#2962ff'; ctx.lineWidth = 2; ctx.stroke();
  if (type === 'markedLine') {
    const radius = Math.min(3, Math.max(.5, view.candleWidth * .2));
    ctx.fillStyle = '#2962ff';
    ctx.beginPath();
    rows.forEach((row, index) => {
      const x = xGlobal(begin + index), close = y(row.close);
      ctx.moveTo(x + radius, close);
      ctx.arc(x, close, radius, 0, Math.PI * 2);
    });
    ctx.fill();
  }
  if (type === 'area') {
    const baseline = view.top + view.plotHeight;
    ctx.lineTo(xGlobal(begin + rows.length - 1), baseline);
    ctx.lineTo(xGlobal(begin), baseline);
    ctx.closePath();
    const gradient = ctx.createLinearGradient(0, view.top, 0, baseline);
    gradient.addColorStop(0, 'rgba(41,98,255,.45)'); gradient.addColorStop(1, 'rgba(41,98,255,.04)');
    ctx.fillStyle = gradient; ctx.fill();
  }
  ctx.restore();
}

function drawPriceBars(ctx, view, showOpen) {
  const {rows, xGlobal, begin, y, candleWidth} = view;
  const tickWidth = Math.max(1, Math.min(7, candleWidth * .38));
  ctx.save();
  ctx.lineWidth = 1.2;
  rows.forEach((row, i) => {
    const x = xGlobal(begin + i);
    const close = y(row.close);
    ctx.strokeStyle = row.close >= row.open ? '#f5f5f5' : '#2962ff';
    ctx.beginPath();
    ctx.moveTo(x, y(row.high));
    ctx.lineTo(x, y(row.low));
    if (showOpen) {
      const open = y(row.open);
      ctx.moveTo(x - tickWidth, open);
      ctx.lineTo(x, open);
    }
    ctx.moveTo(x, close);
    ctx.lineTo(x + tickWidth, close);
    ctx.stroke();
  });
  ctx.restore();
}

function drawHollowCandles(ctx, view) {
  const {rows, xGlobal, begin, y, candleWidth} = view;
  const bodyWidth = Math.max(1, candleWidth * .62);
  ctx.save();
  ctx.lineWidth = 1;
  rows.forEach((row, index) => {
    const absoluteIndex = begin + index;
    const priorClose = bars[absoluteIndex - 1]?.close ?? row.open;
    const color = row.close >= priorClose ? '#f5f5f5' : '#2962ff';
    const x = xGlobal(absoluteIndex);
    const open = y(row.open), close = y(row.close);
    const high = y(row.high), low = y(row.low);
    const top = Math.min(open,close), bottom = Math.max(open,close);
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(x, Math.min(high,low)); ctx.lineTo(x,top);
    ctx.moveTo(x,bottom); ctx.lineTo(x,Math.max(high,low));
    ctx.stroke();
    const height = Math.max(1,bottom - top);
    if (row.close > row.open) ctx.strokeRect(x - bodyWidth/2,top,bodyWidth,height);
    else {
      ctx.fillStyle = color;
      ctx.fillRect(x - bodyWidth/2,top,bodyWidth,height);
    }
  });
  ctx.restore();
}

function drawHighLowChart(ctx, view) {
  const {rows, xGlobal, begin, y, candleWidth} = view;
  const bodyWidth = Math.max(1,candleWidth * .62);
  ctx.save();
  ctx.textAlign = 'center';
  ctx.font = '11px Segoe UI';
  ctx.textBaseline = 'top';
  const labelHeight = 13;
  const clipTop = view.top, clipBottom = view.top + view.plotHeight;
  rows.forEach((row, index) => {
    const x = xGlobal(begin + index);
    const high = y(row.high), low = y(row.low);
    const top = Math.min(high,low), bottom = Math.max(high,low);
    ctx.fillStyle = '#5787e5';
    ctx.fillRect(x - bodyWidth/2,top,bodyWidth,Math.max(1,bottom-top));
    if (candleWidth < 26) return;
    const highLabel = chartPrice(row.high), lowLabel = chartPrice(row.low);
    if (Math.max(ctx.measureText(highLabel).width,ctx.measureText(lowLabel).width) + 6 > candleWidth) return;
    const [topLabel,bottomLabel] = high <= low ? [highLabel,lowLabel] : [lowLabel,highLabel];
    if (bottom < clipTop || top > clipBottom || view.plotHeight < 2 * labelHeight) return;
    const upper = Math.max(clipTop, Math.min(top - 4 - labelHeight, clipBottom - 2 * labelHeight));
    const lower = Math.max(upper + labelHeight, Math.min(bottom + 2, clipBottom - labelHeight));
    ctx.fillStyle = '#cbd6ec';
    ctx.fillText(topLabel,x,upper);
    ctx.fillText(bottomLabel,x,lower);
  });
  ctx.restore();
}

function drawHlcArea(ctx, view) {
  const {rows, xGlobal, begin, y} = view;
  const points = {};
  for (const field of ['high','close','low']) {
    points[field] = rows.map((row,index)=>[xGlobal(begin+index),y(row[field])]);
  }
  ctx.save();
  for (const [field,color] of [['high','rgba(82,182,167,.25)'],['low','rgba(74,115,217,.25)']]) {
    ctx.beginPath();
    ctx.moveTo(...points.close[0]);
    points.close.slice(1).forEach(point=>ctx.lineTo(...point));
    points[field].slice().reverse().forEach(point=>ctx.lineTo(...point));
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
  }
  for (const [field,color] of [['high','#52b6a7'],['low','#628cf3'],['close','#dce7fa']]) {
    ctx.beginPath();
    points[field].forEach((point,index)=>index ? ctx.lineTo(...point) : ctx.moveTo(...point));
    ctx.strokeStyle = color;
    ctx.lineWidth = field === 'close' ? 2 : 1;
    ctx.stroke();
  }
  ctx.restore();
}

function drawBaselineChart(ctx, view) {
  const {rows, xGlobal, begin, y, top, plotHeight, left, plotWidth} = view;
  const source = indicatorSettings.baseline_source || 'close';
  const lowY = y(view.low), highY = y(view.high);
  const level = Number(indicatorSettings.baseline_level ?? 50);
  const fraction = clamp(Number.isFinite(level) ? level : 50,0,100) / 100;
  const baseY = lowY + (highY-lowY)*fraction;
  const points = rows.map((row,index)=>[xGlobal(begin+index),y(AplusChartIndicators.source(row,source))]);
  const bands = [
    {edge:highY,stroke:'#52b6a7',fill:'rgba(82,182,167,.23)'},
    {edge:lowY,stroke:'#628cf3',fill:'rgba(98,140,243,.23)'}
  ];
  for (const band of bands) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(left,Math.min(band.edge,baseY),plotWidth,Math.abs(band.edge-baseY));
    ctx.clip();
    ctx.beginPath();
    ctx.moveTo(points[0][0],baseY);
    points.forEach(point=>ctx.lineTo(...point));
    ctx.lineTo(points.at(-1)[0],baseY);
    ctx.closePath();
    ctx.fillStyle = band.fill;
    ctx.fill();
    ctx.beginPath();
    points.forEach((point,index)=>index ? ctx.lineTo(...point) : ctx.moveTo(...point));
    ctx.lineWidth = 2;
    ctx.strokeStyle = band.stroke;
    ctx.stroke();
    ctx.restore();
  }
  if (baseY <= top || baseY >= top+plotHeight) return;
  ctx.save();
  ctx.beginPath();ctx.moveTo(left,baseY);ctx.lineTo(left+plotWidth,baseY);
  ctx.strokeStyle = '#9299a6';
  ctx.lineWidth = 1;
  ctx.setLineDash([4,4]);
  ctx.stroke();
  ctx.restore();
}

function drawPriceColumns(ctx, view) {
  const {rows, xGlobal, begin, y, candleWidth} = view;
  const source = indicatorSettings.column_source || 'close';
  const width = Math.max(1,candleWidth*.7);
  const base = y(view.low);
  ctx.save();
  rows.forEach((row,index) => {
    const x = xGlobal(begin+index), value = y(AplusChartIndicators.source(row,source));
    const previous = indicatorSettings.column_previous_close !== false
      ? (bars[begin+index-1]?.close ?? row.open) : row.open;
    ctx.fillStyle = row.close >= previous ? '#f5f5f5' : '#2962ff';
    ctx.fillRect(x-width/2,Math.min(value,base),width,Math.max(1,Math.abs(value-base)));
  });
  ctx.restore();
}

function volumeCandleWidths(rows, candleWidth) {
  const known = row => !row.volumePartial && Number.isFinite(row.volume) && row.volume >= 0;
  const largest = rows.reduce((max,row)=>known(row) ? Math.max(max,row.volume) : max,0);
  return rows.map(row=>known(row)
    ? Math.max(1,largest > 0 ? candleWidth*.9*row.volume/largest : 0) : null);
}

function logPriceBounds(low, high) {
  const bottom = Math.log(low), top = Math.log(high);
  const padding = Math.max(top - bottom, .02) * .08;
  return {low:bottom - padding, high:top + padding};
}

function priceScaleCoordinates(low, high, top, height, inverted, toScale, fromScale) {
  const start = inverted ? low : high;
  const distance = inverted ? high - low : low - high;
  return {
    y: value => top + (toScale(value) - start) / distance * height,
    priceAtY: pixel => fromScale(start + (pixel - top) / height * distance)
  };
}

function relativePriceAxis(mode, base) {
  if (!['percent','index100'].includes(mode) || !Number.isFinite(base) || base <= 0) return null;
  const origin = mode === 'index100' ? 100 : 0;
  const suffix = origin ? '' : '%';
  const fromPrice = price => (price - base) / base * 100 + origin;
  const format = (value, decimals = 2) => {
    const fixed = value.toFixed(decimals);
    return `${Number(fixed) === 0 ? (0).toFixed(decimals) : fixed}${suffix}`;
  };
  return {
    fromPrice,
    toPrice: value => base + (value - origin) / 100 * base,
    formatPrice: (price, decimals) => format(fromPrice(price), decimals),
    formatReturn: value => format(value + origin)
  };
}

function sharedComparisonScaleMode() {
  const mode = indicatorSettings.comparison_scale;
  if (mode === 'percent' || mode === 'index100') return mode;
  return indicatorSettings.price_scale === 'index100' ? 'index100' : 'percent';
}

function drawSessionBreaks(ctx, view) {
  if (!indicatorSettings.session_breaks || !/^m\d+$/.test(activeTimeframeUnit)) return;
  const {rows, begin, left, right, width, top, bottom, height, xGlobal, candleWidth} = view;
  let previous = bars[begin - 1]?.date?.slice(0, 10);
  ctx.save();
  ctx.strokeStyle = 'rgba(70, 113, 195, .75)';
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  rows.forEach((row, offset) => {
    const date = row.date?.slice(0, 10);
    if (date && previous && date !== previous) {
      const x = Math.round(xGlobal(begin + offset) - candleWidth / 2) + .5;
      if (x >= left && x <= width - right) {
        ctx.moveTo(x, top);
        ctx.lineTo(x, height - bottom);
      }
    }
    previous = date;
  });
  ctx.stroke();
  ctx.restore();
}

function setChartDisplayOption(key, enabled) {
  rememberObjects();
  indicatorSettings[key] = enabled;
  savePrototypeState();
  renderWorkspace();
}

function setPriceScaleMode(mode) {
  if (!canvas._view) return;
  if (canvas._view.sharedComparison) {
    if (!['percent','index100'].includes(mode)) {
      showToast('请先将共轴比较标的切换到副图或独立价格轴');
      return;
    }
    if (mode !== sharedComparisonScaleMode()) setChartDisplayOption('comparison_scale', mode);
    return;
  }
  const previous = indicatorSettings.price_scale || 'linear';
  if (previous === mode) return;
  rememberObjects();
  indicatorSettings.price_scale = mode;
  if (previous === 'log' || mode === 'log') {
    priceZoom = 1;
    priceCenterOffset = 0;
    saveViewState();
  }
  savePrototypeState();
  renderWorkspace();
}

function toggleLogPriceScale() {
  setPriceScaleMode(indicatorSettings.price_scale === 'log' ? 'linear' : 'log');
}

function renderWorkspace(mode = 'all') {
  globalThis.window?.AplusRegression?.beginPaint();globalThis.window?.AplusRegression?.sync();
  const visibleObjects = userObjects.filter(drawingVisibleInWorkspace);
  // A future D (or creation time) must not be selectable in the object tree.
  const exposure=userObjects.filter(o=>patternTool(o) && manualPatternAvailable(o) ||
    o.type==='crossLine' && (!crossLineClock() || crossLineAvailable(o))).map(o=>o.id).join('|');
  if(exposure!==(renderWorkspace.patternTreeExposure||'')){renderWorkspace.patternTreeExposure=exposure;updateObjectTree();}
  const basisNote = document.querySelector('#drawingBasisNote');
  if (basisNote) {
    const normalize = value => ({raw:'不复权',none:'不复权',qfq:'前复权',hfq:'后复权'})[value] || value;
    const basis = normalize(/^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment || chartBoot.adjustment : chartBoot.adjustment);
    basisNote.hidden = !visibleObjects.some(object => {
      if (object.type === 'dateRange') return false;
      const original = normalize(object.priceBasis || chartBoot.adjustment);
      return original && basis && original !== basis;
    });
  }
  document.querySelector('#selectedObject').classList.toggle('visible', visibleObjects.some(item => item.id === selectedId));
  globalThis.AplusPitchfork?.sync();window.AplusPriceNote?.sync();
  if(typeof syncDrawingQuickbar==='function')syncDrawingQuickbar(visibleObjects.find(item=>item.id===selectedId)||null);
  const rect = wrap.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  const background = typeof baseCanvas === 'undefined' || !baseCanvas ? canvas : baseCanvas;
  const foreground = typeof foregroundCanvas === 'undefined' || !foregroundCanvas ? null : foregroundCanvas;
  const backgroundResized = sizeCanvas(background, rect.width, rect.height, ratio);
  const overlayResized = sizeCanvas(canvas, rect.width, rect.height, ratio);
  const foregroundResized = foreground ? sizeCanvas(foreground, rect.width, rect.height, ratio) : false;
  const resized = backgroundResized || overlayResized || foregroundResized;
  const renderBase = mode !== 'overlay' || Boolean(resized);
  const ctx = background.getContext('2d');
  const overlay = canvas.getContext('2d');
  const foregroundContext = foreground?.getContext('2d') || null;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  overlay.setTransform(ratio, 0, 0, ratio, 0, 0);
  foregroundContext?.setTransform(ratio, 0, 0, ratio, 0, 0);
  const width = rect.width;
  const height = rect.height;
  window.aplusRenderPriceMovement?.({
    type:indicatorSettings.chart_type, settings:indicatorSettings, unit:activeTimeframeUnit,
    period:periodLabel(activeTimeframeUnit), identity:chartBoot.identity, tick:chartBoot.priceStep,
    rows:bars, lastIndex:replayIndex, replayAt:replayActive ? replayCutoffDate : null,
    tapeReplayAt:linkedReplayCutoff || (replayActive ? replayCutoffDate || bars[replayIndex]?.closeDate || bars[replayIndex]?.date || 'unknown' : null),
    closeDates:chartBoot.seriesCloseDates?.[activeTimeframeUnit],dailyEnd:chartBoot.barClock?.sessions.at(-1)?.[1]
  });
  const priceMode = indicatorSettings.price_scale || 'linear';
  const relativeMode = priceMode === 'percent' || priceMode === 'index100';
  const unavailable = document.querySelector('#relativePriceUnavailable');
  const compact = height < 260;
  const bottom = compact ? 52 : 76;
  // Keep even the hidden-state 8px animation clear of the time-axis hit area.
  document.querySelector('#chartNavControls').style.bottom = `${bottom + 10}px`;
  const top = compact ? 20 : 42;
  const visible = visibleWindow();
  const rows = visible.data;
  const sharedComparison = renderBase ? window.aplusSharedComparison?.(rows) ?? null
    : canvas._view?.sharedComparison ?? null;
  const sharedAxis = sharedComparison ? relativePriceAxis(sharedComparisonScaleMode(), sharedComparison.base) : null;
  const right = sharedAxis || relativeMode ? 88 : 61;
  const comparisonScales = renderBase ? window.aplusComparisonScales?.(rows, width, right) ?? []
    : canvas._view?.comparisonScales ?? [];
  window.aplusUpdateComparisonAxis?.(Boolean(sharedComparison));
  const left = 8 + comparisonScales.reduce((sum, axis) => sum + axis.width, 0);
  const plotWidth = width - right - left;
  const volumePane = volumePaneFor(rows, top, height - bottom);
  const comparisonPane = renderBase ? window.aplusComparisonPane?.(rows, top, volumePane?.top ?? height - bottom,
    comparisonScales, left, sharedComparison, sharedAxis?.formatReturn)
    : canvas._view?.comparisonPane;
  const belowStudies = comparisonPane?.top ?? volumePane?.top ?? height - bottom;
  const spreadPane = renderBase ? window.aplusSpreadPane?.(rows,top,belowStudies) : canvas._view?.spreadPane;
  const chartBottom = spreadPane?.top ?? belowStudies;
  const technicalPanes = renderBase
    ? globalThis.aplusTechnicalPanes?.layout(indicatorSettings,bars,replayIndex,visible,top,chartBottom,
        globalThis.aplusTechnicalPanes.marketContext()) ?? []
    : canvas._view?.technicalPanes ?? [];
  const plotHeight = Math.max(1, (technicalPanes[0]?.top ?? chartBottom) - top);
  const volumeLegend = document.querySelector('#volumeLegend');
  if (volumeLegend) volumeLegend.hidden = !volumePane || !rows.length;
  if (volumeLegend && !volumeLegend.hidden) {
    volumeLegend.style.left = `${left + 4}px`;
    volumeLegend.style.top = `${volumePane.top + 2}px`;
    const index = hoverPoint ? Math.round(hoverPoint.index) : replayIndex;
    const row = index <= replayIndex ? bars[index] : null;
    volumeLegend.textContent = `成交量  ${formatBarVolume(row?.volume,row?.volumePartial)}`;
  }
  if (!rows.length) {
    if (unavailable) unavailable.hidden = true;
    if (renderBase) { ctx.clearRect(0, 0, width, height); ctx.fillStyle=css('--bg');ctx.fillRect(0,0,width,height); }
    overlay.clearRect(0, 0, width, height);
    foregroundContext?.clearRect(0, 0, width, height);
    canvas._view=null;background._view=null;if(foreground)foreground._view=null;staticHitRegions=[];hitRegions=[];
    return;
  }
  const {min, max} = Math;
  let priceLow = Infinity, priceHigh = -Infinity;
  const heikinRows = indicatorSettings.chart_type === 'heikinAshi' ? heikinAshiWindow(visible) : null;
  for (const row of heikinRows ? rows.concat(heikinRows) : rows) {
    priceLow = min(priceLow, row.low);
    priceHigh = max(priceHigh, row.high);
  }
  if (sharedComparison) {
    priceLow = min(priceLow, sharedComparison.base * (1 + sharedComparison.low / 100));
    priceHigh = max(priceHigh, sharedComparison.base * (1 + sharedComparison.high / 100));
  }
  const pricePadding = Math.max(priceHigh - priceLow, Math.abs(priceHigh) * .02, .01) * .08;
  const rawLow = priceLow - pricePadding;
  const rawHigh = priceHigh + pricePadding;
  const logarithmic = !sharedComparison && priceMode === 'log' && priceLow > 0;
  const toScale = logarithmic ? Math.log : value => value;
  const fromScale = logarithmic ? Math.exp : value => value;
  const bounds = logarithmic ? logPriceBounds(priceLow, priceHigh) : {low:rawLow, high:rawHigh};
  const span = logarithmic ? Math.min(1400, (bounds.high - bounds.low) / priceZoom) : (bounds.high - bounds.low) / priceZoom;
  const center = (bounds.high + bounds.low) / 2 + priceCenterOffset;
  const safeCenter = logarithmic ? clamp(center, -700 + span / 2, 700 - span / 2) : center;
  const scaleLow = safeCenter - span / 2, scaleHigh = safeCenter + span / 2;
  const low = fromScale(scaleLow), high = fromScale(scaleHigh);
  const relative = sharedAxis || (relativeMode ? relativePriceAxis(priceMode, rows[0].close) : null);
  const showRelative = relative && Number.isFinite(relative.fromPrice(low)) && Number.isFinite(relative.fromPrice(high));
  const tickLow = showRelative ? relative.fromPrice(low) : scaleLow;
  const tickHigh = showRelative ? relative.fromPrice(high) : scaleHigh;
  const magnitude = Math.pow(10, Math.floor(Math.log10(Math.max((tickHigh - tickLow) / 8, .000001))));
  const stepRatio = (tickHigh - tickLow) / 8 / magnitude;
  const priceStep = (stepRatio <= 1 ? 1 : stepRatio <= 2 ? 2 : stepRatio <= 5 ? 5 : 10) * magnitude;
  const decimals = sharedComparison ? 2 : Math.max(2, -Math.floor(Math.log10(magnitude)));
  const axisPrice = showRelative ? price => relative.formatPrice(price, decimals) : chartPrice;
  const inverted = indicatorSettings.inverted_scale === true;
  const coordinates = priceScaleCoordinates(scaleLow, scaleHigh, top, plotHeight, inverted, toScale, fromScale);
  const y = value => logarithmic && value <= 0 ? (inverted ? -height : height) : coordinates.y(value);
  const logButton = document.querySelector('#logPriceScale');
  logButton?.setAttribute?.('aria-pressed', String(logarithmic));
  if (logButton) logButton.disabled = Boolean(sharedComparison);
  if (unavailable) unavailable.hidden = Boolean(sharedComparison) || !relativeMode || Boolean(showRelative);
  const candleWidth = plotWidth / Math.max(1, viewCount + RIGHT_MARGIN_BARS);
  // Keep the rendered row indexes integral without rounding the wheel anchor.
  const exactBegin = Math.max(0, Math.min(replayIndex + 1, bars.length) - viewCount - viewOffset);
  const candleLeft = left + (visible.begin - exactBegin) * candleWidth;
  const xGlobal = globalIndex => xFor(globalIndex - visible.begin, candleLeft, candleWidth);
  canvas._view = { rows, begin: visible.begin, end: visible.end, left, right, top, bottom, width, height, plotWidth, plotHeight, volumePane, y, low, high, candleWidth, candleLeft, xGlobal };
  Object.assign(canvas._view, {logarithmic, inverted, toScale, priceAtY:coordinates.priceAtY,
    scaleLow, scaleHigh, sharedComparison, axisPrice});
  canvas._view.spreadPane = spreadPane;
  canvas._view.comparisonPane = comparisonPane;
  canvas._view.technicalPanes = technicalPanes;
  canvas._view.comparisonScales = comparisonScales;
  background._view = canvas._view;
  if(foreground)foreground._view = canvas._view;
  canvas._view.heikinClose = heikinRows?.at(-1)?.close;

  if (renderBase) {
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = css('--bg');
  ctx.fillRect(0, 0, width, height);
  hitRegions = [];
  strategyLabelBoxes = [];

  ctx.strokeStyle = css('--grid');
  ctx.lineWidth = 1;
  ctx.font = `${compact ? 10 : 12}px Segoe UI`;
  ctx.fillStyle = '#8c8f96';
  ctx.textAlign = 'left';
  const axisLabels = new Set();
  const firstTick = Math.ceil(tickLow / priceStep) * priceStep;
  for (let i = 0; i < 12; i++) {
    const level = firstTick + i * priceStep;
    if (level > tickHigh) break;
    const value = showRelative ? relative.toPrice(level) : fromScale(level);
    const label = axisPrice(value);
    if (axisLabels.has(label)) continue;
    axisLabels.add(label);
    const py = Math.round(y(value)) + .5;
    if (indicatorSettings.horizontal_grid !== false) {
      ctx.beginPath(); ctx.moveTo(left, py); ctx.lineTo(width - right, py); ctx.stroke();
    }
    ctx.fillText(label, width - right + 8, py + 4);
  }
  timeAxisTicks(canvas._view).forEach(mark => {
    const px = Math.round(mark.x) + .5;
    if (indicatorSettings.vertical_grid !== false) {
      ctx.beginPath(); ctx.moveTo(px, top); ctx.lineTo(px, height - bottom); ctx.stroke();
    }
    ctx.fillText(mark.label, px + 5, height - (compact ? 33 : 52));
  });

  drawVolumePane(ctx, canvas._view);
  globalThis.aplusTechnicalPanes?.draw(ctx,canvas._view);
  drawSessionBreaks(ctx, canvas._view);
  window.aplusDrawSpreadPane?.(ctx,canvas._view);
  window.aplusDrawComparisonPane?.(ctx, canvas._view);
  window.aplusDrawComparisonScales?.(ctx, canvas._view);
  ctx.save(); ctx.beginPath(); ctx.rect(left, top, plotWidth, plotHeight); ctx.clip();
  ctx.strokeStyle = indicatorSettings.ema_color;
  ctx.globalAlpha = indicatorSettings.ema_alpha ?? 1;
  ctx.lineWidth = Number(indicatorSettings.ema_width || 1.5);
  ctx.beginPath();
  if (indicatorSettings.indicators_visible !== false && indicatorSettings.ema && indicatorSettings['ema_' + activeTimeframeUnit] !== false) rows.forEach((row, index) => {
    const px = xFor(index, candleLeft, candleWidth);
    const emaIndex = visible.begin + index - Number(indicatorSettings.ema_offset);
    const value = emaIndex <= replayIndex ? ema[emaIndex] : undefined;
    if (!Number.isFinite(value)) return;
    const py = y(value);
    ctx.lineTo(px, py);
  });
  ctx.stroke();

  ctx.globalAlpha = 1;
  if (indicatorSettings.indicators_visible !== false && indicatorSettings.extra_emas?.length) {
    ctx.save();
    for (const {values,color} of extraEmaSeries) {
      ctx.strokeStyle=color;
      ctx.lineWidth=1.4;
      ctx.beginPath();
      let started=false;
      rows.forEach((row,index) => {
        const value=values[visible.begin+index];
        if (!Number.isFinite(value)) {started=false;return;}
        const x=xFor(index,candleLeft,candleWidth),py=y(value);
        if (started) ctx.lineTo(x,py);
        else ctx.moveTo(x,py);
        started=true;
      });
      ctx.stroke();
    }
    ctx.restore();
  }
  if (indicatorSettings.indicators_visible !== false && indicatorSettings.ema && indicatorSettings['ema_' + activeTimeframeUnit] !== false) {
    ctx.save();ctx.strokeStyle=indicatorSettings.ema_smooth_color||'#fdd835';ctx.lineWidth=1;
    const seriesStyles=[[emaSmoothing.values,indicatorSettings.ema_smooth_color||'#fdd835',indicatorSettings.ema_smooth_visible!==false,indicatorSettings.ema_smooth_alpha??1],
      [emaSmoothing.upper,indicatorSettings.ema_bb_upper_color||'#26a69a',indicatorSettings.ema_bb_visible!==false,indicatorSettings.ema_bb_upper_alpha??1],
      [emaSmoothing.lower,indicatorSettings.ema_bb_lower_color||'#26a69a',indicatorSettings.ema_bb_visible!==false,indicatorSettings.ema_bb_lower_alpha??1]];
    if(indicatorSettings.ema_bb_visible!==false && emaSmoothing.upper.length){
      ctx.save();ctx.fillStyle=indicatorSettings.ema_bb_fill_color||'#26a69a';ctx.globalAlpha=indicatorSettings.ema_bb_fill_alpha??.1;
      let polygon=[];
      const fillBand=()=>{if(polygon.length>1){ctx.beginPath();polygon.forEach(([px,up],n)=>n?ctx.lineTo(px,up):ctx.moveTo(px,up));
        [...polygon].reverse().forEach(([px,_up,down])=>ctx.lineTo(px,down));ctx.closePath();ctx.fill();}polygon=[];};
      rows.forEach((row,index)=>{const at=visible.begin+index-Number(indicatorSettings.ema_offset);
        const up=at<=replayIndex?emaSmoothing.upper[at]:null,down=emaSmoothing.lower[at];
        if(!Number.isFinite(up)||!Number.isFinite(down)){fillBand();return;}
        polygon.push([xFor(index,candleLeft,candleWidth),y(up),y(down)]);});fillBand();ctx.restore();
    }
    for (const [series,color,enabled,alpha] of seriesStyles) {
      if(!enabled)continue;ctx.strokeStyle=color;ctx.globalAlpha=alpha;
      ctx.beginPath();let started=false;
      rows.forEach((row,index)=>{const sourceIndex=visible.begin+index-Number(indicatorSettings.ema_offset);
        const value=sourceIndex<=replayIndex?series[sourceIndex]:null;
        if(!Number.isFinite(value)){started=false;return;}
        const px=xFor(index,candleLeft,candleWidth);started?ctx.lineTo(px,y(value)):ctx.moveTo(px,y(value));started=true;});
      ctx.stroke();
    }ctx.restore();
  }
  const chartType = indicatorSettings.chart_type;
  const openReadout = document.querySelector('#readoutOpen');
  if (openReadout) openReadout.hidden = ['hlcBars','hlcArea','highLow'].includes(chartType);
  const closeReadout = document.querySelector('#readoutClose');
  if (closeReadout) closeReadout.hidden = chartType === 'highLow';
  const volumeWidths = chartType === 'volumeCandles' ? volumeCandleWidths(rows,candleWidth) : null;
  const volumeWarning = document.querySelector('#volumeCandleData');
  if (volumeWarning) volumeWarning.hidden = !volumeWidths?.includes(null);
  if (['line','area','stepLine','markedLine'].includes(chartType)) {
    drawCloseSeries(ctx, canvas._view, chartType);
  } else if (chartType === 'ohlcBars' || chartType === 'hlcBars') {
    drawPriceBars(ctx, canvas._view, chartType === 'ohlcBars');
  } else if (chartType === 'hollowCandles') {
    drawHollowCandles(ctx, canvas._view);
  } else if (chartType === 'highLow') {
    drawHighLowChart(ctx, canvas._view);
  } else if (chartType === 'hlcArea') {
    drawHlcArea(ctx, canvas._view);
  } else if (chartType === 'baseline') {
    drawBaselineChart(ctx, canvas._view);
  } else if (chartType === 'columns') {
    drawPriceColumns(ctx, canvas._view);
  } else {
    const defaultWidth = max(1, candleWidth * .62);
    ctx.lineWidth = 1.2;
    (heikinRows || rows).forEach((row, index) => {
      const px = xFor(index, candleLeft, candleWidth);
      const previous = volumeWidths && indicatorSettings.volume_candle_previous_close
        ? (bars[visible.begin+index-1]?.close ?? row.open) : row.open;
      const color = row.close >= previous ? '#f5f5f5' : '#2962ff';
      const bodyWidth = volumeWidths ? (volumeWidths[index] ?? 1) : defaultWidth;
      ctx.strokeStyle = color; ctx.fillStyle = color;
      ctx.beginPath(); ctx.moveTo(px, y(row.high)); ctx.lineTo(px, y(row.low)); ctx.stroke();
      const openY = y(row.open), closeY = y(row.close);
      ctx.fillRect(px - bodyWidth / 2, min(openY, closeY), bodyWidth, max(2, Math.abs(openY - closeY)));
    });
  }
  window.aplusDrawSharedComparison?.(ctx, canvas._view);

  // Strategy evidence is a daily-structure conclusion. It must not be redrawn
  // on an intraday axis where its dates do not exist as bars.
  const evidenceUnit = chartBoot.timeframe || 'daily';
  const levelTags = [];
  if (indicatorSettings.strategy_visible !== false && activeTimeframeUnit === evidenceUnit
      && (chartBoot.production || !replayActive || replayIndex >= focusIndex(57))) drawStrategyEvidence(ctx, canvas._view, levelTags);
  if (levelTags.length && chartBoot.adjustment === '前复权') {
    ctx.save(); ctx.fillStyle='#eab963'; ctx.font='12px sans-serif';
    ctx.fillText('计划价沿用信号日口径，跨除权除息请核对',canvas._view.left+8,canvas._view.top+18);
    ctx.restore();
  }
  drawHoldingLevels(ctx, canvas._view, levelTags);
  if (typeof drawAutoVwap === 'function') drawAutoVwap(ctx, canvas._view);
  ctx.restore();
  window.aplusDrawSessionStudies?.(ctx,canvas._view,{
    settings:indicatorSettings, rows:bars, unit:activeTimeframeUnit, latest:replayIndex,
    clock:chartBoot.barClock, series:chartBoot.series, history:chartBoot.minuteHistory,
    replayAt:replayActive ? replayCutoffDate : null, source:chartBoot.live?.source
  });

  const topContext = foregroundContext || ctx;
  if(foregroundContext)foregroundContext.clearRect(0, 0, width, height);
  topContext.save(); topContext.beginPath(); topContext.rect(left, top, plotWidth, plotHeight); topContext.clip();
  if (replayActive) drawReplayBoundary(topContext, canvas._view);
  if (!replayActive) chartAlerts.filter(alert => alert.enabled !== false && alert.target === 'price'
    && alert.drawing_geometry?.kind !== 'anchoredVwap'
    && alert.timeframe === storedAlertPeriod(activeTimeframeUnit)).forEach(alert => {
    const py = y(Number(alert.value));
    topContext.save(); topContext.strokeStyle = '#ff9800'; topContext.lineWidth = 1; topContext.setLineDash([4, 4]);
    topContext.beginPath(); topContext.moveTo(left, py); topContext.lineTo(width - right, py); topContext.stroke();
    topContext.fillStyle = '#ff9800'; topContext.font = '11px Segoe UI'; topContext.textAlign = 'left';
    topContext.fillText(`${alert.name} ${chartPrice(alert.value)}`, left + 10, py - 5); topContext.restore();
    registerRect(`alert:${alert.id}`, left, py - 5, width - right, py + 5);
  });
  topContext.restore();
  const countdown = typeof currentPriceCountdown === 'function' ? currentPriceCountdown(canvas._view) : '';
  canvas._view.barCloseText = countdown;
  drawAxisPriceTags(topContext, canvas._view, countdown, levelTags);
  topContext.save(); topContext.beginPath(); topContext.rect(0, top, width, plotHeight); topContext.clip();
  drawLastPrice(topContext, rows.at(-1).close, y, width, right, false);
  topContext.restore();
  const legendIndex = Math.min(replayIndex, bars.length - 1) - Number(indicatorSettings.ema_offset);
  const emaValue = legendIndex <= replayIndex ? ema[legendIndex] : undefined;
  document.querySelector('.ema-value').textContent = Number.isFinite(emaValue) ? chartPrice(emaValue,indicatorSettings.ema_precision) : '—';
  if (typeof syncIndicatorLegend === 'function') syncIndicatorLegend();
  if (typeof syncExtraEmaLegend === 'function') syncExtraEmaLegend(replayIndex);
  staticHitRegions = hitRegions.slice();
  }

  hitRegions = staticHitRegions.slice();
  overlay.clearRect(0, 0, width, height);
  overlay.save(); overlay.beginPath(); overlay.rect(left, top, plotWidth, plotHeight); overlay.clip();
  if (drawingsVisible) {
    globalThis.window?.AplusRegression?.paintPreview(overlay,canvas._view);
    const selectedDrawing=visibleObjects.find(item=>item.id===selectedId);
    visibleObjects.filter(item=>item!==selectedDrawing).forEach(item=>drawUserObject(overlay,canvas._view,item));
    if(selectedDrawing)drawUserObject(overlay,canvas._view,selectedDrawing);
    const threePointDraft = draftAnchor && ['channel','fibExtension','fibChannel'].includes(activeDrawingTool);
    if(draftAnchor && isManualPattern(activeDrawingTool) && draftPoints.length){
      const pattern=window.AplusXabcd, cutoff=replayActive ? replayCutoffDate || bars[replayIndex]?.date : null;
      if(pattern.known(draftPoints,bars,replayIndex,cutoff)){
        const next=draftCursor && {...draftCursor,date:bars[draftCursor.index]?.date}, all=[...draftPoints,next];
        const points=next && pattern.valid(all,false,activeDrawingTool) && pattern.known([next],bars,replayIndex,cutoff) ? all : draftPoints;
        drawUserObject(overlay,canvas._view,{id:'draft',type:'path',path_pattern:activeDrawingTool,a:points[0],b:points.at(-1),points,
          ...globalThis.window?.AplusDrawingStyles?.forTool(activeDrawingTool)},true);
      }
    } else if (draftAnchor && draftCursor) drawUserObject(overlay, canvas._view, {
      id: 'draft', type: threePointDraft && draftPoints.length < 2 ? 'trend'
        : activeDrawingTool === 'fibExtension' ? 'fib' : activeDrawingTool, a: draftAnchor,
      b: threePointDraft && draftPoints.length > 1 ? draftPoints[1] : draftCursor,
      c: threePointDraft && draftPoints.length > 1 ? draftCursor : undefined,
      fibExtension: activeDrawingTool === 'fibExtension',
      fibTrendLine: activeDrawingTool === 'fibExtension',
      points: activeDrawingTool === 'path' ? [...draftPoints, draftCursor] : undefined,
      arrow_marker_version: activeDrawingTool === 'arrow' ? 1 : undefined,
      stop: draftAnchor.value - Math.abs(draftCursor.value - draftAnchor.value) * .55,
      color: activeDrawingTool === 'arrow' ? '#f23645' : '#2962ff', width: 2, dash: 'solid', alpha: 1, visible: true,
      ...globalThis.window?.AplusDrawingStyles?.forTool(activeDrawingTool)
    }, true);
  }
  if(drawingsVisible)globalThis.window?.AplusFibTime?.preview(overlay,canvas._view);
  globalThis.window?.AplusFibTime?.sync();
  if(rulerMeasurement)drawRulerMeasurement(overlay,canvas._view,rulerMeasurement.a,rulerMeasurement.b);
  overlay.restore();
  if (renderBase) window.aplusChartDataWindow?.refresh();
}

function calculateEma() {
  const settings = typeof indicatorSettings === 'undefined' ? {ema_length:20, ema_source:'close'} : indicatorSettings;
  ema.splice(0, ema.length);
  const unit=!settings.ema_timeframe||settings.ema_timeframe==='chart'?activeTimeframeUnit:settings.ema_timeframe;
  const blind=typeof replayActive!=='undefined'&&replayActive;
  const displayRows=blind?bars.slice(0,replayIndex+1):bars;
  const daily=chartBoot.series?.daily;
  const cutoff=blind?(replayCutoffDate||displayRows.at(-1).date):(daily||bars).at(-1).date;
  const calculationRows=unit===activeTimeframeUnit?displayRows:daily?
    AplusChartIndicators.aggregate(daily.filter(row=>row.date<=(blind && cutoff?.length > 10
      ? AplusChartIndicators.replayDayAtClock(cutoff) : cutoff)),unit):
    (chartBoot.series?.[unit]||[]).filter(row=>(chartBoot.seriesCloseDates?.[unit]?.[row.date]||row.date)<=cutoff);
  const values=calculationRows.map(row=>AplusChartIndicators.source(row,settings.ema_source));
  const calculated=AplusChartIndicators.average(values,Number(settings.ema_length));
  const smoothed=AplusChartIndicators.smooth(calculated,calculationRows,settings.ema_smoothing||'none',
    settings.ema_smooth_length||14,settings.ema_bb_deviation??2);
  const merge=series=>AplusChartIndicators.mergeTimeframe(series,calculationRows,displayRows,unit,activeTimeframeUnit,
    chartBoot.seriesCloseDates||{},cutoff,settings.ema_wait_close!==false);
  ema.push(...merge(calculated));
  emaSmoothing=Object.fromEntries(Object.entries(smoothed).map(([key,series])=>[key,series.length?merge(series):[]]));
  if (typeof extraEmaSeries !== 'undefined') {
    const extras=settings.extra_emas || [];
    const closes=extras.length ? displayRows.map(row=>row.close) : [];
    extraEmaSeries = extras.map(item => ({
      ...item, values:AplusChartIndicators.average(closes,item.length),
    }));
  }
}

function drawHoldingLevels(ctx, view, levelTags = []) {
  // Account levels are prices rather than dates, so they stay valid on every
  // timeframe, including the intraday axis.
  if (replayActive) return; // current account levels are not historical replay evidence
  const { left, width, right, y } = view;
  const plotRight = width - right;
  // The ledger price is the raw fill/stop. A forward-adjusted daily axis needs
  // the converted price, but live minute bars are unadjusted, so a level drawn
  // there must keep the raw value or the cost line sits at the wrong height.
  const intraday = /^m\d+$/.test(String(activeTimeframeUnit || ''));
  (chartBoot.holdingLevels || []).forEach(level => {
    const price = Number(intraday ? (level.unadjusted ?? level.value) : level.price);
    if (!Number.isFinite(price) || price <= 0) return;
    const color = level.color || '#b8bdc8';
    ctx.save(); ctx.strokeStyle = color;
    ctx.setLineDash(level.style === '--' ? [7, 5] : level.style === '-.' ? [7, 4, 2, 4] : []);
    ctx.beginPath(); ctx.moveTo(left, y(price)); ctx.lineTo(plotRight, y(price)); ctx.stroke();
    ctx.restore();
    levelTags.push({value: price, color, label: level.label});
  });
}

function drawStrategyEvidence(ctx, view, levelTags) {
  const { left, width, right, y, candleWidth, xGlobal } = view;
  const plotRight = width - right;
  if (chartBoot.production) {
    if (typeof drawVectorEvidence === 'function') drawVectorEvidence(ctx, view);
    const evidence = chartBoot.evidence || {};
    const at = day => replayActive && day > (replayCutoffDate || bars[replayIndex].date)
      ? -1 : chartCoordinates.indexForDate(bars, day, activeTimeframeUnit);
    const floor = Number(evidence.gap_floor);
    const top = Number(evidence.gap_top);
    const boIndex = at(evidence.bo_date);
    const setupIndex = at(evidence.h2_setup_date || evidence.setup_date || evidence.asof);
    if (boIndex >= 0 && setupIndex >= 0 && (!replayActive || replayIndex >= setupIndex)
        && Number.isFinite(floor) && Number.isFinite(top) && top > floor) {
      const gapLeft = Math.max(left, xGlobal(boIndex) - candleWidth * .55);
      const gapRight = Math.max(left, Math.min(plotRight, xGlobal(Math.max(boIndex, setupIndex)) + candleWidth * .55));
      ctx.save();
      ctx.strokeStyle = '#cbd5e1'; ctx.lineWidth = 1.2; ctx.globalAlpha = .6;
      ctx.setLineDash([6, 4]); if (gapRight > gapLeft) ctx.strokeRect(gapLeft, y(top), gapRight - gapLeft, y(floor) - y(top));
      ctx.setLineDash([]); ctx.globalAlpha = .6;
      ctx.beginPath(); ctx.moveTo(gapLeft, y(floor)); ctx.lineTo(plotRight, y(floor)); ctx.stroke();
      ctx.restore();
      if (evidence.bo_high) callout(ctx, 'BO', xGlobal(boIndex), y(Number(evidence.bo_high)), xGlobal(boIndex - 3), y(Number(evidence.bo_high)) - 28);
      if (at(evidence.h1_date) >= 0 && evidence.h1_high) callout(ctx, 'H1', xGlobal(at(evidence.h1_date)), y(Number(evidence.h1_high)), xGlobal(at(evidence.h1_date) - 3), y(Number(evidence.h1_high)) - 28);
      // A setup is not an upside trigger. Match the existing draw_h2 contract.
      const triggerDate = evidence.replay_trigger_date || (evidence.pending_state === 'TRIGGERED' ? evidence.pending_end_date : null);
      const triggerIndex = triggerDate ? at(triggerDate) : -1;
      if (triggerIndex >= 0 && (!replayActive || replayIndex >= triggerIndex)) {
        const triggerHigh = bars[triggerIndex].high;
        callout(ctx, 'H2', xGlobal(triggerIndex), y(triggerHigh), xGlobal(triggerIndex - 3), y(triggerHigh) - 32, true);
      }
      const lowIndex = evidence.mm_low_date ? at(evidence.mm_low_date) : -1;
      if (lowIndex >= 0 && Number.isFinite(Number(evidence.mm_low))) callout(ctx, 'MM low',
        xGlobal(lowIndex), y(Number(evidence.mm_low)), xGlobal(lowIndex + 3), y(Number(evidence.mm_low)) + 28);
      const floorIndex = evidence.gap_floor_date ? at(evidence.gap_floor_date) : boIndex;
      if (floorIndex >= 0) callout(ctx, 'Gap Floor', xGlobal(floorIndex), y(floor),
        Math.max(left + 5, xGlobal(floorIndex) - 32), y(floor) + 28);
      if (gapRight > gapLeft) {
        callout(ctx, 'Gap', (gapLeft + gapRight) / 2, y((floor + top) / 2),
          (gapLeft + gapRight) / 2 + 28, y(top) - 18);
        registerRect('strategy-evidence', gapLeft, y(top), gapRight, y(floor));
      }
    }
    (evidence.prior_open_gaps || []).forEach(gap => {
      const index = at(gap.date);if(index < 0 || (replayActive && replayIndex < setupIndex))return;
      ctx.save();ctx.strokeStyle='#787b86';ctx.globalAlpha=.6;ctx.lineWidth=.7;ctx.setLineDash([2,4]);
      ctx.beginPath();ctx.moveTo(xGlobal(index),y(Number(gap.floor)));ctx.lineTo(plotRight,y(Number(gap.floor)));ctx.stroke();ctx.restore();
    });
    if (evidence.plan_kind === 'gap-h2-next-session' && setupIndex >= 0 && (!replayActive || replayIndex >= setupIndex)) {
      const cutoff = replayActive ? (replayCutoffDate || bars[replayIndex].date) : null;
      for (const level of chartBoot.strategyEvidence?.planLevels || []) {
        if (cutoff && level.availableDate && level.availableDate > cutoff) continue;
        const py = y(level.value);
        ctx.save(); ctx.strokeStyle = level.color; ctx.setLineDash(level.dash); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(left, py); ctx.lineTo(plotRight, py); ctx.stroke();
        ctx.restore();
        levelTags.push(level);
      }
    }
    return;
  }
  const gapLeft = Math.max(left, xGlobal(focusIndex(57)) - candleWidth * .55);
  const gapRight = Math.min(plotRight, xGlobal(focusIndex(64)) + candleWidth * .55);
  ctx.save();
  ctx.strokeStyle = '#cbd5e1'; ctx.lineWidth = 1.2; ctx.globalAlpha = .6;
  ctx.setLineDash([6, 4]); ctx.strokeRect(gapLeft, y(4.56), gapRight - gapLeft, y(4.38) - y(4.56));
  ctx.setLineDash([]); ctx.globalAlpha = .6;
  ctx.beginPath(); ctx.moveTo(gapLeft, y(4.38)); ctx.lineTo(plotRight, y(4.38)); ctx.stroke();
  ctx.restore();
  callout(ctx, 'BO', xGlobal(focusIndex(57)), y(4.56), xGlobal(focusIndex(54)), y(4.83));
  callout(ctx, 'H1', xGlobal(focusIndex(58)), y(4.45), xGlobal(focusIndex(55)), y(4.72));
  if (!replayActive || replayIndex >= focusIndex(70)) callout(ctx, 'H2', xGlobal(focusIndex(70)), y(5.19), xGlobal(focusIndex(67)), y(5.48), true);
  callout(ctx, 'Gap Floor', gapLeft, y(4.38), gapLeft - 32, y(4.18));
  callout(ctx, 'Gap', (gapLeft + gapRight) / 2, y(4.47), (gapLeft + gapRight) / 2 + 28, y(4.56) - 18);
  registerRect('strategy-evidence', gapLeft, y(4.56), gapRight, y(4.38));
}

function drawReplayBoundary(ctx, view) {
  const boundaryX = Math.min(view.width - view.right, view.xGlobal(replayIndex) + view.candleWidth / 2);
  ctx.save();
  ctx.fillStyle = 'rgba(4,4,4,.24)';
  ctx.fillRect(boundaryX, view.top, view.width - view.right - boundaryX, view.plotHeight);
  ctx.strokeStyle = '#777a81'; ctx.lineWidth = 1; ctx.setLineDash([6, 6]);
  ctx.beginPath(); ctx.moveTo(boundaryX, view.top); ctx.lineTo(boundaryX, view.height - view.bottom); ctx.stroke();
  ctx.restore();
}

function anchoredVwapPoints(rows, anchor, end, source = 'hlc3') {
  const points = [];
  let weight = 0, mean = 0, squared = 0;
  for (let index = anchor; index >= 0 && index < end; index++) {
    const {open,high,low,close,volume} = rows[index];
    const inputs = source === 'close' ? [close] : source === 'hl2' ? [high,low]
      : source === 'ohlc4' ? [open,high,low,close] : [high,low,close];
    const price = inputs.reduce((sum,value)=>sum + value,0) / inputs.length;
    if (!inputs.every(value => Number.isFinite(value) && value > 0)
        || !Number.isFinite(volume) || volume < 0) break;
    if (volume > 0) {
      weight += volume;
      const delta = price - mean;
      mean += delta * volume / weight;
      squared += volume * delta * (price - mean);
    }
    if (weight > 0) points.push({index,value:mean,deviation:Math.sqrt(Math.max(0,squared / weight))});
  }
  return points;
}

function autoVwapOptions(raw = null) {
  const value = raw || {};
  const anchors = ['auto','session','week','month','quarter','year','decade','century',
    'highestHigh','lowestLow','highestVolume'];
  const integer = (key, min, max, fallback) => {
    const number = Number(value[key]);
    return Number.isInteger(number) && number >= min && number <= max ? number : fallback;
  };
  return {
    enabled: value.enabled !== false,
    anchor: anchors.includes(value.anchor) ? value.anchor : 'auto',
    length: integer('length',1,8000,100),
    source: ['hlc3','hl2','ohlc4','close'].includes(value.source) ? value.source : 'hlc3',
    offset: integer('offset',-500,500,0),
    bandMode: value.bandMode === 'percentage' ? 'percentage' : 'deviation',
    bands: [1,0,0].map((fallback,index) => {
      const multiplier = Number(value.bands?.[index]);
      return Number.isFinite(multiplier) && multiplier >= 0 && multiplier <= 100 ? multiplier : fallback;
    }),
    color: /^#[0-9a-f]{6}$/i.test(value.color) ? value.color : '#45c8ae',
    width: integer('width',1,8,2),
  };
}

function autoVwapAnchor(rows, cutoff, options, unit, continuous = false) {
  if (!rows[cutoff]) return -1;
  let mode = options.anchor;
  if (mode === 'auto') {
    mode = /^m\d+$/.test(unit) ? 'session' : ({daily:'month',weekly:'quarter',monthly:'year'})[unit];
  }
  const field = {highestHigh:'high',lowestLow:'low',highestVolume:'volume'}[mode];
  if (field) {
    const start = cutoff - options.length + 1;
    if (!Number.isInteger(start) || start < 0 || start > cutoff) return -1;
    let best = start;
    for (let i = start; i <= cutoff; i++) {
      const value = rows[i][field];
      if (!Number.isFinite(value) || value < 0 || (field !== 'volume' && value === 0)) return -1;
      if (mode === 'lowestLow' ? value <= rows[best][field] : value >= rows[best][field]) best = i;
    }
    return best;
  }
  const day = rows[cutoff].date.slice(0,10);
  const startDate = new Date(`${day}T00:00:00Z`);
  if (!Number.isFinite(startDate.getTime())) return -1;
  const year = startDate.getUTCFullYear();
  const month = startDate.getUTCMonth();
  switch (mode) {
    case 'session': break;
    case 'week': startDate.setUTCDate(startDate.getUTCDate() - (startDate.getUTCDay() + 6) % 7); break;
    case 'month': startDate.setUTCDate(1); break;
    case 'quarter': startDate.setUTCMonth(month - month % 3,1); break;
    case 'year': startDate.setUTCMonth(0,1); break;
    case 'decade': startDate.setUTCFullYear(year - year % 10,0,1); break;
    case 'century': startDate.setUTCFullYear(year - year % 100,0,1); break;
    default: return -1;
  }
  const boundary = startDate.toISOString().slice(0,10);
  let start = cutoff;
  while (start > 0 && rows[start-1].date.slice(0,10) >= boundary) start--;
  if (start === 0 && rows[start].date.slice(0,10) !== boundary) return -1;
  if (/^m\d+$/.test(unit)) {
    const period = Number(unit.slice(1));
    const open = continuous ? 0 : 9 * 60 + 30;
    const clock = rows[start].date.slice(11,16).split(':').map(Number);
    const minute = clock[0] * 60 + clock[1];
    const firstClose = open + (continuous ? period : Math.min(period,120));
    if (minute !== firstClose && !(continuous && minute === open) && !(period === 1 && minute === open)) return -1;
  }
  return start;
}

function drawVwapLines(ctx, view, points, bands, percent, offset, hitId) {
  const line = (multiplier, hit) => {
    ctx.beginPath();
    let previous = null;
    for (const point of points) {
      const x = view.xGlobal(point.index + offset);
      const span = percent ? point.value / 100 : point.deviation;
      const y = view.y(point.value + multiplier * span);
      if (previous) {
        ctx.lineTo(x,y);
        if (hit) registerSegment(hit,previous.x,previous.y,x,y);
      } else {
        ctx.moveTo(x,y);
        if (hit) registerRect(hit,x-5,y-5,x+5,y+5);
      }
      previous = {x,y};
    }
    ctx.stroke();
  };
  line(0,hitId);
  if (!bands.length) return;
  ctx.save();
  ctx.globalAlpha *= .52;
  for (const multiplier of bands) {
    line(multiplier);
    line(-multiplier);
  }
  ctx.restore();
}

function drawAutoVwap(ctx, view) {
  const legend = document.querySelector('#autoVwapLegend');
  const settings = indicatorSettings.indicators_visible !== false ? indicatorSettings.auto_vwap : null;
  const options = settings ? autoVwapOptions(settings) : null;
  if (legend) legend.hidden = !options?.enabled;
  if (!options?.enabled) {
    window.aplusChartDataWindow?.setAutoVwap(null, []);
    return;
  }
  const cutoff = Math.min(replayIndex,bars.length-1);
  const anchor = autoVwapAnchor(bars,cutoff,options,activeTimeframeUnit,Boolean(chartBoot.externalMarket));
  const points = anchoredVwapPoints(bars,anchor,cutoff+1,options.source);
  window.aplusChartDataWindow?.setAutoVwap(options, points);
  const latest = points.at(-1);
  if (legend) {
    legend.textContent = latest && latest.index === cutoff
      ? `自动锚定 VWAP ${chartPrice(latest.value)}`
      : '自动锚定 VWAP · 锚点或成交量不足';
    legend.title = anchor < 0 ? '' : `锚点 ${bars[anchor].date}`;
  }
  const plotted = points.filter(point => point.index + options.offset >= view.begin - 1
    && point.index + options.offset <= view.end);
  if (plotted.length) {
    ctx.save();
    ctx.strokeStyle = options.color;
    ctx.lineWidth = options.width;
    drawVwapLines(ctx,view,plotted,options.bands.filter(value=>value > 0),
      options.bandMode === 'percentage',options.offset,null);
    ctx.restore();
  }
}

function drawAnchoredVwap(ctx, view, object, selected) {
  const anchor = object.a.date ? chartCoordinates.indexForDate(bars, object.a.date, activeTimeframeUnit)
    : Math.round(object.a.index);
  const end = Math.min(view.end, replayIndex + 1, bars.length);
  const cache = view.anchoredVwapCache ??= new Map();
  if (!cache.has(anchor)) cache.set(anchor,anchoredVwapPoints(bars,anchor,end));
  const points = cache.get(anchor).filter(point => point.index >= view.begin - 1);
  if (!points.length) {
    if (selected) {
      ctx.font = '11px Segoe UI';
      ctx.fillText('锚定 VWAP · 请核对锚点 K 线和成交量', view.left + 8, view.top + 14);
    }
  } else {
    drawVwapLines(ctx,view,points,drawingVwapBands(object).filter(value=>value > 0),
      object.vwapBandMode === 'percentage',0,object.id);
  }
  if (selected && anchor >= view.begin && anchor < end) {
    const x = view.xGlobal(anchor);
    const y = view.y(points[0]?.index === anchor ? points[0].value : bars[anchor].close);
    drawSelectionHandles(ctx, object, x, y, x, y);
  }
}

const volumeProfileCache = new WeakMap();

function volumeProfileForRange(object, range) {
  const unit = activeTimeframeUnit;
  const minuteSources = chartBoot.minuteHistory || {};
  const candidates = ['m1','m5'].map(key => ({key, rows:minuteSources[key] || chartBoot.series?.[key]}));
  const key = [unit,range.start,range.end,object.profileRows,object.profileArea].join(':');
  const current = volumeProfileCache.get(object);
  // Chart refresh replaces row objects in the existing bars array.
  const first = bars[range.start], last = bars[range.end];
  if (current?.key === key && current.first === first && current.last === last
      && candidates.every((candidate,i) => candidate.rows === current.finer[i])) return current.result;

  const rows = bars.slice(range.start,range.end + 1);
  let sourceUnit = unit, samples = rows;
  if (/^m\d+$/.test(unit) && !chartBoot.externalMarket && /^腾讯/.test(chartBoot.live?.source || '')
      && (!chartBoot.live.adjustment || chartBoot.live.adjustment === '不复权')) {
    for (const candidate of candidates) {
      const verified = AplusVolumeProfile.verifiedProfileMinutes(
        rows,candidate.rows,Number(unit.slice(1)),Number(candidate.key.slice(1)));
      if (verified) {
        samples = verified;
        sourceUnit = candidate.key;
        break;
      }
    }
  }
  const profile = AplusVolumeProfile.estimateVolumeProfile(samples,object.profileRows,object.profileArea);
  const result = profile ? {...profile,sourceUnit} : null;
  volumeProfileCache.set(object,{key,first,last,finer:candidates.map(candidate=>candidate.rows),result});
  return result;
}

function drawVolumeProfile(ctx, view, object, selected, draft) {
  const loadedIndex = point => point.date
    ? chartCoordinates.indexForDate(bars,point.date,activeTimeframeUnit) : Math.round(point.index);
  const a = loadedIndex(object.a);
  const b = object.type === 'fixedVolumeProfile' ? loadedIndex(object.b || object.a) : replayIndex;
  if (a < 0 || b < 0 || a > replayIndex || b > replayIndex) {
    if (selected) {
      ctx.font = '11px Segoe UI';
      ctx.fillText('成交量分布 · 当前周期未加载锚点',view.left+8,view.top+15);
    }
    return;
  }
  const start = Math.min(a,b), end = Math.max(a,b);
  if (end < view.begin || start >= view.end) return;
  const left = Math.max(view.left,view.xGlobal(start)-view.candleWidth/2);
  const right = Math.min(view.width-view.right,view.xGlobal(end)+view.candleWidth/2);
  if (right <= left) return;
  const profile = volumeProfileForRange(object,{start,end});
  if (!profile) {
    if (selected) {
      ctx.font = '11px Segoe UI';
      ctx.fillText('成交量分布 · 当前区间缺少有效量价数据',view.left+8,view.top+15);
    }
  } else {
    const width = Math.min(Math.max(12,(right-left)*.66),180,view.plotWidth*.38);
    const peak = profile.levels[profile.peak].total;
    const alpha = ctx.globalAlpha;
    const bottom = view.top + view.plotHeight;
    profile.levels.forEach((level,index) => {
      if (!level.total) return;
      const top = Math.max(view.top,view.y(level.high));
      const endY = Math.min(bottom,view.y(level.low));
      if (endY < top) return;
      const w = width * level.total / peak;
      const up = w * level.up / level.total;
      const height = Math.max(2,endY-top);
      ctx.globalAlpha = alpha * (index >= profile.first && index <= profile.last ? .78 : .38);
      ctx.fillStyle = '#38b9a9';
      ctx.fillRect(right-w,top,up,height);
      ctx.fillStyle = '#5182ed';
      ctx.fillRect(right-w+up,top,w-up,height);
      if (!draft) registerRect(object.id,right-w,top,right,top+height);
    });
    ctx.globalAlpha = alpha;
    ctx.lineWidth = object.width || 2;
    ctx.strokeStyle = ctx.fillStyle = object.color || '#eeae64';
    ctx.font = '11px Segoe UI';
    ctx.textAlign = 'left';
    if (object.profileShowLevels !== false) {
      const reference = new Map();
      for (const [label, price] of [['POC',profile.poc],['VAH',profile.vah],['VAL',profile.val]]) {
        reference.set(price,reference.has(price) ? reference.get(price)+'/'+label : label);
      }
      for (const [price, label] of reference) {
        const y = view.y(price);
        ctx.beginPath(); ctx.moveTo(left,y); ctx.lineTo(right,y); ctx.stroke();
        ctx.fillText(`${label} ${chartPrice(price)}`,left+4,y-3);
        if (!draft) registerSegment(object.id,left,y,right,y);
      }
    }
    ctx.fillText(`量价估算 · ${periodLabel(profile.sourceUnit)}`,Math.max(view.left+4,right-128),view.top+14);
  }
  if (selected && !draft) drawSelectionHandles(ctx,object,
    view.xGlobal(a),view.y(bars[a].close),view.xGlobal(b),view.y(bars[b].close));
}

function drawRangeMeasurement(ctx, view, object, ax, ay, bx, by, draft) {
  const dateOnly = object.type === 'dateRange';
  const start = Math.min(ax,bx), finish = Math.max(ax,bx);
  const top = dateOnly ? view.top : Math.min(ay,by);
  const bottom = dateOnly ? view.top + view.plotHeight : Math.max(ay,by);
  if (object.fill !== false) {
    ctx.save(); ctx.globalAlpha *= object.backgroundAlpha ?? .12;
    ctx.fillStyle = object.backgroundColor || object.color;
    ctx.fillRect(start,top,Math.max(1,finish-start),Math.max(1,bottom-top));
    ctx.restore();
  }
  ctx.strokeRect(start,top,Math.max(1,finish-start),Math.max(1,bottom-top));
  const center = (top+bottom)/2;
  ctx.beginPath(); ctx.moveTo(start,center); ctx.lineTo(finish,center);
  if (!dateOnly) {
    const middle = (start+finish)/2;
    ctx.moveTo(middle,top); ctx.lineTo(middle,bottom);
  }
  ctx.stroke();
  if (!draft) {
    registerSegment(object.id,start,top,start,bottom);
    registerSegment(object.id,finish,top,finish,bottom);
    registerSegment(object.id,start,center,finish,center);
  }
  if (object.showLabel === false) return;
  if (finish < view.left || start > view.width - view.right) return;
  const ranges = window.AplusChartRanges;
  const readout = ranges.measure(object,bars,activeTimeframeUnit,chartCoordinates.indexForDate,
    replayIndex+1,Number(chartBoot.priceStep),chartBoot.externalMarket ? 'Z' : '+08:00');
  const lines = [];
  const elapsed = [ranges.duration(readout.elapsed),readout.bars == null ? '' : `${readout.bars} 根 K 线`]
    .filter(Boolean).join(' · ');
  if (elapsed) lines.push(elapsed);
  if (!dateOnly) {
    const signed = value => value > 0 ? '+' : '';
    const change = `${signed(readout.change)}${chartPrice(readout.change)}`;
    const pct = readout.percent == null ? '' : `${signed(readout.percent)}${readout.percent.toFixed(2)}%`;
    lines.push([change,pct,readout.ticks == null ? '' : `${signed(readout.ticks)}${readout.ticks} 跳`].filter(Boolean).join(' · '));
  }
  if (object.rangeVolume !== false && readout.volume != null) lines.push(`区间内量 ${formatBarVolume(readout.volume)}`);
  if (!lines.length) return;
  ctx.font = '11px Segoe UI'; ctx.textAlign = 'center';
  const width = Math.max(...lines.map(line=>ctx.measureText(line).width)) + 12;
  const height = lines.length*15 + 6;
  const x = clamp((start+finish-width)/2,view.left,Math.max(view.left,view.width-view.right-width));
  const y = clamp(dateOnly ? center+6 : bottom+4,view.top,Math.max(view.top,view.top+view.plotHeight-height));
  ctx.fillStyle = '#202631'; ctx.fillRect(x,y,width,height);
  ctx.fillStyle = object.textColor || '#e3e8ef';
  lines.forEach((line,index)=>ctx.fillText(line,x+width/2,y+14+index*15));
  if (!draft) registerRect(object.id,x,y,x+width,y+height);
}

function drawingVwapBands(object) {
  if (Array.isArray(object.vwapBands)) return [0,1,2].map(index=>{
    const value = Number(object.vwapBands[index]);
    return Number.isFinite(value) && value >= 0 && value <= 100 ? value : 0;
  });
  return [object.vwapBand ? Math.min(10,Math.max(.1,Number(object.vwapMultiplier) || 1)) : 0,0,0];
}

function drawUserObject(ctx, view, object, draft = false) {
  object=window.previewDrawingForRender?.(object)||object;
  if (!object || !object.a) return;
  if(object.type==='priceNote'){window.AplusPriceNote?.draw(ctx,view,object,draft);return;}
  if(object.type==='regressionTrend'){globalThis.window?.AplusRegression?.paint(ctx,view,object,object.id===selectedId&&!draft);return;}
  const { left, width, right, top, height, bottom, y, xGlobal, candleWidth } = view;
  const plotRight = width - right;
  if (draft && globalThis.AplusPitchfork?.isTool(activeDrawingTool)) { globalThis.AplusPitchfork.preview(ctx,view); return; }
  if (object.type === 'pitchfork') { globalThis.AplusPitchfork?.paint(ctx,view,object,draft); return; }
  if (globalThis.AplusFibChannelFan?.isTool(object.type)) { globalThis.AplusFibChannelFan.paint(ctx,view,object,draft); return; }
  if (object.type === 'gannFan' || object.type === 'gannBox') {
    ctx.save();
    ctx.strokeStyle = object.color || '#2962ff'; ctx.fillStyle = object.color || '#2962ff';
    ctx.lineWidth = object.width || 2; ctx.setLineDash(dashPattern(object.dash));
    ctx.globalAlpha = (draft ? .65 : 1) * (object.strokeAlpha ?? object.alpha ?? 1);
    globalThis.AplusGann?.paint(ctx, view, object, draft, registerSegment, registerRect);
    if (object.id === selectedId && !draft)
      drawSelectionHandles(ctx, object, view.xGlobal(object.a.index), view.y(object.a.value),
                           view.xGlobal(object.b.index), view.y(object.b.value));
    ctx.restore(); return;
  }
  const ax = xGlobal(object.a.index);
  const ay = y(object.a.value);
  const b = object.b || object.a;
  const bx = xGlobal(b.index);
  const by = y(b.value);
  const selectedObjectNow = object.id === selectedId;
  ctx.save();
  ctx.strokeStyle = object.color || '#2962ff';
  ctx.fillStyle = object.color || '#2962ff';
  ctx.lineWidth = object.width || 2;
  ctx.setLineDash(dashPattern(object.dash));
  ctx.globalAlpha = (draft ? .65 : 1) * (object.strokeAlpha ?? object.alpha ?? 1);

  if (object.fibTimeKind) {
    const tools=globalThis.window?.AplusFibTime;
    if(tools?.available(object,tools.scope())){
      tools.paint(ctx,view,object,selectedObjectNow,draft);
      if(selectedObjectNow&&!draft)drawSelectionHandles(ctx,object,ax,ay,bx,by);
    }
    ctx.restore();return;
  }
  if (object.type === 'anchoredVwap') {
    drawAnchoredVwap(ctx, view, object, selectedObjectNow && !draft);
    ctx.restore();
    return;
  }
  if (['fixedVolumeProfile','anchoredVolumeProfile'].includes(object.type)) {
    drawVolumeProfile(ctx,view,object,selectedObjectNow,draft);
    ctx.restore();
    return;
  }
  if (object.type === 'dateRange' || object.type === 'datePriceRange') {
    drawRangeMeasurement(ctx, view, object, ax, ay, bx, by, draft);
    const y1 = object.type === 'dateRange' ? view.top + view.plotHeight/2 : ay;
    if (selectedObjectNow && !draft) drawSelectionHandles(ctx,object,ax,y1,bx,object.type === 'dateRange' ? y1 : by);
    ctx.restore();
    return;
  }
  if (object.type === 'arrow' && object.arrow_marker_version) {
    const polygon = arrowMarkerPoints(ax, ay, bx, by);
    ctx.setLineDash([]);ctx.beginPath();
    polygon.forEach(([x,yy],index)=>index?ctx.lineTo(x,yy):ctx.moveTo(x,yy));
    ctx.closePath();ctx.fill();registerPolygon(object.id,polygon);
    registerSegment(object.id,ax,ay,bx,by);
  } else if (['trend', 'arrow', 'ruler'].includes(object.type)) {
    const slope = (by-ay)/((bx-ax)||1);
    const trend = object.type==='trend';
    const startX = trend ? (object.extendLeft ? left : Math.min(ax,bx)) : ax;
    const endX = trend ? (object.extendRight ? plotRight : Math.max(ax,bx)) : bx;
    const startY=ay+slope*(startX-ax), endY=ay+slope*(endX-ax);
    ctx.beginPath(); ctx.moveTo(startX,startY); ctx.lineTo(endX,endY); ctx.stroke();
    if(['trend','arrow'].includes(object.type))drawTrendDetails(ctx,object,ax,ay,bx,by,selectedObjectNow);
    if (object.type === 'ruler' && object.showLabel !== false) {
      const change = object.a.value ? ((b.value / object.a.value - 1) * 100).toFixed(2) : '0.00';
      ctx.fillStyle = '#202020'; ctx.fillRect((ax + bx) / 2 - 46, (ay + by) / 2 - 24, 92, 20);
      ctx.fillStyle = '#e3e3e3'; ctx.textAlign = 'center'; ctx.font = '12px Segoe UI';
      ctx.fillText(`${change}% · ${Math.abs(Math.round(b.index - object.a.index))}根`, (ax + bx) / 2, (ay + by) / 2 - 10);
    }
    registerSegment(object.id, startX, startY, endX, endY);
  } else if (object.type==='path' && patternTool(object)) {
    window.AplusXabcd.draw(ctx,view,object,draft,registerSegment);
  } else if (object.type === 'path') {
    const points = object.points?.length ? object.points : [object.a, object.b];
    const screens = points.map(point => [xGlobal(point.index), y(point.value)]);
    ctx.beginPath();
    screens.forEach(([x, yy], index) => index ? ctx.lineTo(x, yy) : ctx.moveTo(x, yy));
    if(object.closed)ctx.closePath();
    if(object.fill){ctx.save();ctx.fillStyle=object.backgroundColor||object.color;ctx.globalAlpha=(object.backgroundAlpha??.13)*(object.alpha??1);ctx.fill();ctx.restore();registerPolygon(object.id,screens);}
    ctx.stroke();
    screens.slice(1).forEach(([x, yy], index) => registerSegment(object.id, screens[index][0], screens[index][1], x, yy));
    const distinctFrom = (origin, candidates) => candidates.find(point => Math.hypot(point[0]-origin[0],point[1]-origin[1])>.01);
    const first=screens[0],last=screens.at(-1);
    ctx.save();ctx.setLineDash([]);
    const next=distinctFrom(first,screens.slice(1));
    if(object.startStyle==='arrow'&&next)drawArrowHead(ctx,...next,...first);
    const previous=distinctFrom(last,screens.slice(0,-1).reverse());
    if((object.endStyle||(object.path_version?'arrow':'none'))==='arrow'&&previous)drawArrowHead(ctx,...previous,...last);
    ctx.restore();
  } else if (object.type === 'crossLine') {
    const bottom = top + view.plotHeight;
    // Keep either arm visible when its other coordinate is panned off-screen.
    const visibleTime=ax>=left&&ax<=plotRight, visiblePrice=ay>=top&&ay<=bottom;
    ctx.beginPath();
    if(visibleTime){ctx.moveTo(ax,top);ctx.lineTo(ax,bottom);if(!draft)registerSegment(object.id,ax,top,ax,bottom);}
    if(visiblePrice){ctx.moveTo(left,ay);ctx.lineTo(plotRight,ay);if(!draft)registerSegment(object.id,left,ay,plotRight,ay);}
    ctx.stroke();
    ctx.font='11px Segoe UI';
    if(visibleTime && object.crossLineShowTime !== false){
      ctx.textAlign='left';ctx.textBaseline='bottom';
      const date=String(object.a.date).replace('T',' ').slice(0,16);
      ctx.fillText(date,clamp(ax+5,left+3,Math.max(left+3,plotRight-ctx.measureText(date).width-3)),bottom-3);
    }
    if(visiblePrice && object.crossLineShowPrice !== false){
      ctx.textAlign='right';ctx.textBaseline='bottom';
      ctx.fillText((view.axisPrice || chartPrice)(object.a.value),plotRight-5,Math.max(top+13,ay-3));
    }
  } else if (object.type === 'vertical') {
    const bottom = view.top + view.plotHeight;
    ctx.beginPath(); ctx.moveTo(ax, view.top); ctx.lineTo(ax, bottom); ctx.stroke();
    registerSegment(object.id, ax, view.top, ax, bottom);
  } else if (object.type === 'ray' || object.type === 'horizontal') {
    const start = object.type === 'horizontal' ? left : ax;
    ctx.beginPath(); ctx.moveTo(start, ay); ctx.lineTo(plotRight, ay); ctx.stroke();
    registerSegment(object.id, start, ay, plotRight, ay);
    if (object.showPrice !== false) {ctx.font='11px Segoe UI';ctx.textAlign='right';ctx.fillText((view.axisPrice || chartPrice)(object.a.value),plotRight-6,ay-6);}
  } else if (object.type === 'rectangle') {
    const startX=object.extendLeft?left:Math.min(ax,bx);
    const endX=object.extendRight?plotRight:Math.max(ax,bx);
    if (object.fill !== false) { ctx.globalAlpha = (object.backgroundAlpha ?? .13)*(object.alpha ?? 1);ctx.fillStyle=object.backgroundColor||object.color; ctx.fillRect(startX, ay, endX - startX, by - ay); }
    ctx.globalAlpha = (draft ? .65 : 1) * (object.strokeAlpha ?? object.alpha ?? 1); ctx.strokeRect(startX, ay, endX - startX, by - ay);
    if(object.showMiddle){ctx.save();ctx.strokeStyle=object.middleColor||object.color;ctx.lineWidth=object.middleWidth||1;
      ctx.globalAlpha=(object.middleAlpha??1)*(object.alpha??1);
      ctx.setLineDash(dashPattern(object.middleDash||'dashed'));ctx.beginPath();ctx.moveTo(startX,(ay+by)/2);ctx.lineTo(endX,(ay+by)/2);ctx.stroke();ctx.restore();}
    registerRect(object.id, startX, ay, endX, by);
  } else if (object.type === 'fib') {
    ensureFibSettings(object);
    const third = object.fibExtension ? object.c : null;
    const cx = third ? xGlobal(third.index) : bx;
    const startX = object.fibExtend === 'left' || object.fibExtend === 'both' ? left : Math.min(ax, bx, cx);
    const endX = object.fibExtend === 'right' || object.fibExtend === 'both' ? plotRight : Math.max(ax, bx, cx);
    const enabledLevels = object.fibLevels.map((level,index)=>({...level,levelIndex:index})).filter(level => level.enabled);
    const renderedLevels = enabledLevels.flatMap(level => {
      const value = fibLevelPrice(object, level);
      return Number.isFinite(value) && value > 0 ? [{ ...level, valueAtLevel: value, py: y(value) }] : [];
    });
    if (object.fibBackground && renderedLevels.length > 1) {
      registerRect(object.id,startX,Math.min(...renderedLevels.map(level=>level.py)),endX,Math.max(...renderedLevels.map(level=>level.py)));
      const sorted = [...renderedLevels].sort((aLevel, bLevel) => aLevel.py - bLevel.py);
      ctx.save(); ctx.globalAlpha = object.fibBackgroundAlpha ?? .12;
      sorted.slice(0, -1).forEach((level, index) => {
        ctx.fillStyle = object.fibUseOneColor ? (object.fibSingleColor || object.color) : level.color;
        ctx.fillRect(startX, level.py, endX - startX, sorted[index + 1].py - level.py);
      });
      ctx.restore();
    }
    if (object.fibTrendLine) {
      ctx.save(); ctx.strokeStyle = object.color || '#4caf50'; ctx.setLineDash(dashPattern(object.fibTrendDash || 'dashed'));
      ctx.globalAlpha *= object.fibTrendAlpha ?? 1;
      ctx.lineWidth = object.fibTrendWidth || object.width || 1;
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by);
      if (third) {
        const cy = y(third.value);
        ctx.lineTo(cx, cy);
        registerSegment(object.id, ax, ay, bx, by);
        registerSegment(object.id, bx, by, cx, cy);
      }
      ctx.stroke(); ctx.restore();
    }
    renderedLevels.forEach(level => {
      ctx.globalAlpha = (draft ? .65 : 1) * (object.alpha ?? 1) *
        (object.fibUseOneColor ? (object.fibSingleAlpha ?? 1) : (level.alpha ?? 1));
      const lineColor = object.fibUseOneColor ? (object.fibSingleColor || object.color || '#4caf50') : level.color;
      ctx.strokeStyle = lineColor; ctx.fillStyle = lineColor;
      ctx.lineWidth = object.fibHorizontalWidth || object.width || 1;
      ctx.setLineDash(dashPattern(object.fibHorizontalDash || object.dash));
      const levelLabel = object.fibLevelFormat === 'percent' ? `${(Number(level.value) * 100).toFixed(1).replace('.0', '')}%` : `${level.value}`;
      const text = [object.fibShowLevels !== false ? levelLabel : '', object.fibShowPrices !== false ? `(${chartPrice(level.valueAtLevel)})` : ''].filter(Boolean).join(' ');
      drawFibPriceLine(ctx, view, object, text, startX, endX, level.py);
      registerSegment(object.id, startX, level.py, endX, level.py);
      drawFibLevelText(ctx,object,level,level.levelIndex,startX,endX,selectedObjectNow,draft);
    });
  } else if (object.type === 'channel') {
    const geometry=channelGeometry(object),{slope,delta}=geometry;
    if(geometry.degenerate){
      // Aggregation can temporarily project distinct dates onto one bar. Keep
      // the anchors, but never invent an extended slope or mutate saved dates.
      ctx.beginPath();ctx.moveTo(ax,ay);ctx.lineTo(bx,by);ctx.stroke();
      registerSegment(object.id,ax,ay,bx,by);
    }else{
    const startIndex=object.extendLeft?view.begin:Math.min(object.a.index,b.index);
    const endIndex=object.extendRight?view.begin+(plotRight-xGlobal(view.begin))/candleWidth:Math.max(object.a.index,b.index);
    const cx1=xGlobal(startIndex),cx2=xGlobal(endIndex);
    const at=index=>object.a.value+slope*(index-object.a.index);
    if(object.fill !== false){ctx.save();ctx.globalAlpha=(object.backgroundAlpha??.1)*(object.alpha??1);ctx.fillStyle=object.backgroundColor||object.color;
      ctx.beginPath();ctx.moveTo(cx1,y(at(startIndex)));ctx.lineTo(cx2,y(at(endIndex)));ctx.lineTo(cx2,y(at(endIndex)+delta));ctx.lineTo(cx1,y(at(startIndex)+delta));ctx.closePath();ctx.fill();ctx.restore();
      registerPolygon(object.id,[[cx1,y(at(startIndex))],[cx2,y(at(endIndex))],[cx2,y(at(endIndex)+delta)],[cx1,y(at(startIndex)+delta)]]);}
    channelLevels(object).filter(level=>level.enabled).forEach(level => {
      ctx.strokeStyle=level.color||object.color;ctx.lineWidth=level.width||object.width||1;
      ctx.globalAlpha=(draft ? .65 : 1)*(level.alpha??1)*(object.alpha??1);
      ctx.setLineDash(dashPattern(level.dash||object.dash));
      const y1 = y(at(startIndex) + delta*level.value), y2 = y(at(endIndex) + delta*level.value);
      ctx.beginPath(); ctx.moveTo(cx1, y1); ctx.lineTo(cx2, y2); ctx.stroke();
      registerSegment(object.id, cx1, y1, cx2, y2);
    });
    }
  } else if (object.type === 'long' || object.type === 'short') {
    const entry = object.a.value;
    const target = b.value;
    const stop = object.stop ?? (entry + (entry - target) * .55);
    const x1 = Math.min(ax, bx), x2 = Math.max(ax, bx);
    ctx.globalAlpha = (object.targetAlpha ?? object.regionAlpha ?? .24)*(object.alpha ?? 1);
    ctx.fillStyle = object.targetColor || '#089981'; if(object.showTarget !== false)ctx.fillRect(x1, y(target), x2 - x1, y(entry) - y(target));
    ctx.globalAlpha = (object.stopAlpha ?? object.regionAlpha ?? .24)*(object.alpha ?? 1);
    ctx.fillStyle = object.stopColor || '#f23645'; if(object.showStop !== false)ctx.fillRect(x1, y(entry), x2 - x1, y(stop) - y(entry));
    ctx.globalAlpha = object.strokeAlpha ?? object.alpha ?? 1; ctx.strokeStyle = object.color; ctx.setLineDash([]);
    [target, entry, stop].forEach(value => { ctx.beginPath(); ctx.moveTo(x1, y(value)); ctx.lineTo(x2, y(value)); ctx.stroke(); });
    const last=Math.min(replayIndex,bars.length-1,Math.floor(Math.max(object.a.index,b.index)));
    if(last>=Math.ceil(Math.min(object.a.index,b.index))&&bars[last]){
      const closeX=xGlobal(last),closeY=y(bars[last].close);
      ctx.beginPath();ctx.moveTo(ax,y(entry));ctx.lineTo(closeX,closeY);ctx.stroke();
      if(Math.hypot(closeX-ax,closeY-y(entry))>12)drawArrowHead(ctx,ax,y(entry),closeX,closeY);
    }
    registerRect(object.id, x1, Math.min(y(target), y(stop)), x2, Math.max(y(target), y(stop)));
    if(!draft && (selectedObjectNow || (object.alwaysShowStats ?? !object.position_version))){
      const result=AplusPositionMetrics.metrics(object,bars,replayIndex,chartBoot.priceStep||NaN);
      drawPositionStats(ctx,object,result,x1,x2,y);
    }
  } else if (object.type === 'up' || object.type === 'down') {
    const scale=(object.size||30)/28, direction=object.type==='up'?1:-1;
    ctx.beginPath();[[0,-13],[-11,0],[-4,0],[-4,12],[4,12],[4,0],[11,0]].forEach(([x,v],i)=>i?ctx.lineTo(ax+x*scale,ay+(v+13)*scale*direction):ctx.moveTo(ax+x*scale,ay+(v+13)*scale*direction));
    ctx.closePath();ctx.fill();ctx.stroke();
    registerRect(object.id, ax-14*scale, Math.min(ay,ay+26*scale*direction),ax+14*scale,Math.max(ay,ay+26*scale*direction));
  } else if (object.type === 'text') {
    ctx.font = '13px Segoe UI'; ctx.textAlign = 'left'; ctx.fillText(object.text || '笔记', ax, ay);
    registerRect(object.id, ax, ay - 16, ax + 38, ay + 5);
  }

  if(object.text && ['trend','ray','channel','rectangle','path','arrow','up','down'].includes(object.type)) drawAttachedText(ctx,view,object);
  if (selectedObjectNow && !draft) drawSelectionHandles(ctx, object, ax, ay, bx, by);
  ctx.restore();
}

function arrowMarkerPoints(ax, ay, bx, by) {
  const length=Math.hypot(bx-ax,by-ay);
  if(length<.01)return [[ax,ay],[bx,by]];
  const ux=(bx-ax)/length,uy=(by-ay)/length;
  const head=Math.min(48,length*.4),wing=head*.625,shaft=wing*.45;
  const base=[bx-ux*head,by-uy*head];
  const side=offset=>[base[0]-uy*offset,base[1]+ux*offset];
  return [[ax,ay],side(shaft),side(wing),[bx,by],side(-wing),side(-shaft)];
}

function drawArrowHead(ctx, ax, ay, bx, by) {
  const angle = Math.atan2(by - ay, bx - ax);
  ctx.beginPath();
  ctx.moveTo(bx, by);
  ctx.lineTo(bx - 12 * Math.cos(angle - .45), by - 12 * Math.sin(angle - .45));
  ctx.moveTo(bx, by);
  ctx.lineTo(bx - 12 * Math.cos(angle + .45), by - 12 * Math.sin(angle + .45));
  ctx.stroke();
}

function drawSelectionHandles(ctx, object, ax, ay, bx, by) {
  ctx.save(); ctx.setLineDash([]); ctx.fillStyle = '#0b0b0b'; ctx.strokeStyle = '#2962ff'; ctx.lineWidth = 2;
  let points = onePointTools.has(object.type) ? [{ x: ax, y: ay, handle: 'a' }] : [{ x: ax, y: ay, handle: 'a' }, { x: bx, y: by, handle: 'b' }];
  if (object.type === 'path' && object.points?.length) {
    points = object.points.map((point, index) => ({ x: canvas._view.xGlobal(point.index), y: canvas._view.y(point.value), handle: `point:${index}` }));
  }
  if (['long', 'short'].includes(object.type)) points = [
    {x:ax,y:ay,handle:'a'}, {x:bx,y:ay,handle:'right'},
    {x:ax,y:by,handle:'target'}, {x:ax,y:canvas._view.y(object.stop),handle:'stop'}
  ];
  if (object.type === 'rectangle') points.push(
    {x:ax,y:by,handle:'rect-ab'}, {x:bx,y:ay,handle:'rect-ba'},
    {x:ax,y:(ay+by)/2,handle:'rect-a-x'}, {x:bx,y:(ay+by)/2,handle:'rect-b-x'},
    {x:(ax+bx)/2,y:ay,handle:'rect-a-y'}, {x:(ax+bx)/2,y:by,handle:'rect-b-y'}
  );
  if ((object.type === 'fib' && object.fibExtension || object.type === 'fibChannel') && object.c) {
    points.push({x:canvas._view.xGlobal(object.c.index),y:canvas._view.y(object.c.value),handle:'c'});
  }
  if (object.type === 'channel') {
    const g=channelGeometry(object),v=canvas._view,mid=(g.a.index+g.b.index)/2;
    points=[{x:ax,y:ay,handle:'a'},{x:bx,y:by,handle:'b'},
      {x:ax,y:v.y(g.a.value+g.delta),handle:'channel-a'},
      {x:bx,y:v.y(g.b.value+g.delta),handle:'channel-b'},
      {x:v.xGlobal(mid),y:v.y(g.at(mid)),handle:'channel-mid-0'},
      {x:v.xGlobal(mid),y:v.y(g.at(mid)+g.delta),handle:'channel-mid-1'}];
    if(g.degenerate)points=[{x:ax,y:ay,handle:'a'},{x:bx,y:by,handle:'b'}];
  }
  points.forEach(({ x, y: yy, handle }) => {
    ctx.beginPath(); ctx.arc(x, yy, 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    registerHandle(object.id, handle, x, yy);
  });
  ctx.restore();
}

function eventPoint(event) {
  const view = canvas._view;
  const rect = canvas.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const yPx = event.clientY - rect.top;
  const index = view.begin + (x - (view.candleLeft ?? view.left)) / view.candleWidth - .5;
  const value = view.priceAtY ? view.priceAtY(yPx) : view.high - (yPx - view.top) / view.plotHeight * (view.high - view.low);
  return { x, y: yPx, index, value };
}

let selectedToolbarMoved = false;
function selectObject(id, x, y, refreshTree = true) {
  if (id === 'strategy-evidence') {
    showToast('策略证据为只读；不会被人工标绘覆盖');
    return;
  }
  const timeObject=userObjects.find(item=>item.id===id&&item.fibTimeKind);
  if(timeObject&&!globalThis.window?.AplusFibTime?.available(timeObject,window.AplusFibTime.scope()))id=null;
  const selectionChanged = selectedId !== id;
  if(selectionChanged)selectedToolbarMoved=false;
  selectedId = id;
  const object = userObjects.find(item => item.id === id);
  selected = Boolean(object);
  if (!object) {
    document.querySelector('#selectedObject').classList.remove('visible');
    if (selectionChanged) renderWorkspace('overlay');
    return;
  }
  const toolbar = document.querySelector('#selectedObject');
  toolbar.classList.add('visible');
  if(typeof syncDrawingQuickbar==='function')syncDrawingQuickbar(object);
  if(!selectedToolbarMoved){
    const toolbarWidth=toolbar.offsetWidth||238,toolbarHeight=toolbar.offsetHeight||38;
    const preferredLeft=x+14+toolbarWidth<=wrap.clientWidth-4?x+14:x-toolbarWidth-14;
    toolbar.style.left=`${clamp(preferredLeft,4,Math.max(4,wrap.clientWidth-toolbarWidth-4))}px`;
    toolbar.style.top=`${clamp(y-toolbarHeight-14,4,Math.max(4,wrap.clientHeight-toolbarHeight-43))}px`;
  }
  if(refreshTree)updateObjectTree();
  else document.querySelectorAll('[data-object-id]').forEach(row=>row.classList.toggle('selected',row.dataset.objectId===id));
  if (selectionChanged) renderWorkspace('overlay');
}

function objectAtSelection() { return userObjects.find(item => item.id === selectedId && (!patternTool(item) || manualPatternAvailable(item)) &&
    (item.type!=='crossLine' || crossLineAvailable(item))); }

function startTool(type, button) {
  if(type==='priceNote') return window.AplusPriceNote?.start(button) === true;
  const reg=globalThis.window?.AplusRegression;reg?.begin();
  if(type==='regressionTrend'&&(!reg?.scope().ok||replayPlaying)){showToast(reg?.scope().error||'请暂停并选择有确认日线的图格。');return false;}
  if (window.aplusPriceMovementCanvas?.()) {
    showToast('价格驱动图按价格事件定位。画线请切回普通 K 线。');
    return false;
  }
  const timeTools=globalThis.window?.AplusFibTime;
  if(timeTools?.isTool(type)&&(!timeTools.scope().ok||replayPlaying)){showToast('请暂停并选有确认行情的图格。'+timeTools.hint);return false;}
  rulerMeasurement=null;
  for(const id of ['drawingTextHint','drawingTextTooltip']){const hint=document.querySelector(`#${id}`);if(hint)hint.hidden=true;}
  if(globalThis.AplusPitchfork?.isTool(type) && (!globalThis.AplusPitchfork.scope().ok || replayPlaying)){showToast(globalThis.AplusPitchfork.hint);return false;}
  if(type?.startsWith('cursor-')&&['dot','arrow','highlight','eraser'].includes(type.slice(7))){
    exitDrawingMode();setChartCursor(type.slice(7));return true;
  }
  if (type === 'smile') {
    if (typeof window.openChartIconPicker !== 'function') return false;
    exitDrawingMode();
    window.openChartIconPicker();
    return true;
  }
  if (type === 'magnet') {
    magnetEnabled = !magnetEnabled;
    button.classList.toggle('on', magnetEnabled);
    button.setAttribute('aria-pressed', String(magnetEnabled));
    indicatorSettings.magnet = magnetEnabled; savePrototypeState();
    showToast(magnetEnabled ? '磁铁模式已开启：十字线靠近OHLC时吸附，绘图端点可吸附' : '磁铁模式已关闭');
    return;
  }
  if (type === 'lock') {
    rememberObjects(); indicatorSettings.lock_drawings = !indicatorSettings.lock_drawings;
    syncWorkspaceControls(); savePrototypeState();
    showToast(indicatorSettings.lock_drawings ? '人工标绘已锁定' : '人工标绘已解锁');
    return;
  }
  pendingDrawingText = null;
  if(type==='ruler')selectObject(null);
  if (['cross'].includes(type)) {
    activeDrawingTool = null; draftAnchor = null; draftCursor = null; draftPoints = [];
    setChartCursor('cross');
  } else if (type === 'crossLine' || toolNames[type]) {
    activeDrawingTool = type; draftAnchor = null; draftCursor = null; draftPoints = [];
    globalThis.window?.AplusDrawingStyles?.refresh();
  } else if (type === 'zoom' || type === 'zoomOut') {
    activeDrawingTool = type; draftAnchor = null; draftCursor = null; draftPoints = [];
  }
  document.querySelectorAll('.tool[data-tool]:not(.magnet):not([data-tool="lock"]), [data-favorite]').forEach(item => item.classList.remove('active'));
  if (button) button.classList.add('active');
  if(timeTools?.isTool(type)){
    canvas.classList.add('drawing');
    showToast(toolNames[type]+'：'+(type==='fibTrendTime'?'点 A、B 定柱数，点 C 定投影起点':'点 A、B 确定投影柱数；支持反向'));
    renderWorkspace('overlay');return;
  }
  canvas.classList.toggle('drawing', Boolean(activeDrawingTool));
  const instruction = type === 'ruler' ? '按住拖动测量；右键或点击外部结束' : isManualPattern(type) ? '从左到右点击：'+window.AplusXabcd.labels(type).join('、') : type === 'path' ? '依次单击转折点，双击完成' : (type === 'zoom' || type === 'zoomOut') ? '在图上拖框选择区域' : onePointTools.has(type)||['long','short'].includes(type) ? '在图上单击放置' : '依次单击起点和终点';
  showToast(activeDrawingTool ? `${type === 'crossLine' ? crossLineLabel : toolNames[type] || button?.title}：${instruction}` : `${button?.title || '十字光标'}已选择`);
  renderWorkspace('overlay');
}

function normalizeDrawingPrice(value) {
  const tick=Number(chartBoot.priceStep || (chartBoot.production?0:.01));
  return tick>0?Number((Math.round(value/tick)*tick).toFixed(8)):value;
}
function snapDrawingPoint(point) {
  if(typeof activeDrawingTool!=='undefined'&&activeDrawingTool==='regressionTrend')return {index:Math.round(point.index),value:point.value};
  const limits = chartCoordinates.bounds(bars, activeTimeframeUnit);
  const snapped = { index: clamp(Math.round(point.index), limits.min, limits.max), value: normalizeDrawingPrice(point.value) };
  if (!magnetEnabled || !canvas._view) return snapped;
  if (snapped.index < 0 || snapped.index >= bars.length || (replayActive && snapped.index>replayIndex)) return snapped;
  const index = clamp(Math.round(point.index), 0, bars.length - 1);
  const row = bars[index];
  const candidates = [row.open, row.high, row.low, row.close];
  const nearest = candidates.reduce((best, value) => Math.abs(canvas._view.y(value) - point.y) < Math.abs(canvas._view.y(best) - point.y) ? value : best, candidates[0]);
  if (Math.abs(canvas._view.y(nearest) - point.y) <= 16) return { index, value: normalizeDrawingPrice(nearest) };
  return snapped;
}

function exitDrawingMode() {
  activeDrawingTool = null; draftAnchor = null; draftCursor = null; draftPoints = [];
  pendingDrawingText = null;
  document.querySelectorAll('[data-favorite], .tool[data-tool]:not(.magnet):not([data-tool="lock"])').forEach(item => item.classList.remove('active'));
  document.querySelector('[data-tool="cross"]').classList.add('active');
  canvas.classList.remove('drawing');
  setChartCursor(preferredChartCursor(),false);
  if (typeof seriesRefreshPending !== 'undefined' && seriesRefreshPending) repaintCurrentSeries();
}

function placeDrawing(point, snapPrice = true) {
  if(activeDrawingTool==='priceNote'){window.AplusPriceNote?.pick(point,snapPrice);return;}
  const timeTools=globalThis.window?.AplusFibTime;
  if(timeTools?.isTool(activeDrawingTool)){timeTools.pick(point,{x:point.x,y:point.y,snapPrice});return;}
  let snapped = snapPrice ? snapDrawingPoint(point) : {index:Math.round(point.index), value:point.value};
  if (activeDrawingTool === 'crossLine') {
    const v=canvas._view;
    if(!v || point.x<v.left || point.x>v.width-v.right || point.y<v.top || point.y>v.top+v.plotHeight ||
       !(snapped=crossLinePoint(snapped))) {
      showToast('交叉线需要普通时间轴上已加载 K 线的有效价格位置');return;
    }
  }
  if(isManualPattern(activeDrawingTool)){
    placeAnchorPattern(snapped,point);return;
  }
  const timeOnly = ['anchoredVwap','dateRange','fixedVolumeProfile','anchoredVolumeProfile'].includes(activeDrawingTool);
  if(globalThis.AplusPitchfork?.isTool(activeDrawingTool)){globalThis.AplusPitchfork.pick(snapped,point);return;}
  if (timeOnly || activeDrawingTool === 'datePriceRange') {
    const anchor = snapped.index >= 0 && snapped.index <= replayIndex ? bars[snapped.index] : null;
    if (!anchor) {
      showToast('请选择已经加载的 K 线作为锚点');
      return;
    }
    if (timeOnly) snapped.value = anchor.close;
    snapped.date = anchor.date;
  }
  if(activeDrawingTool==='regressionTrend'){globalThis.window?.AplusRegression?.pick(point);return;}
  if (!draftAnchor) {
    draftAnchor = snapped;
    draftCursor = { ...draftAnchor };
    if (activeDrawingTool === 'path') { draftPoints = [draftAnchor]; renderWorkspace('overlay'); return; }
    if (!onePointTools.has(activeDrawingTool) && !['long','short'].includes(activeDrawingTool)) { renderWorkspace('overlay'); return; }
  }
  if (activeDrawingTool === 'path') {
    const last = draftPoints.at(-1);
    if (!last || Math.abs(last.index - snapped.index) > .2 || Math.abs(last.value - snapped.value) > .01) draftPoints.push(snapped);
    draftCursor = snapped; renderWorkspace('overlay'); return;
  }
  const extension = activeDrawingTool === 'fibExtension';
  const threePoints = extension || ['channel','fibChannel'].includes(activeDrawingTool);
  if (threePoints && draftPoints.length < 2) {
    if(snapped.index===draftAnchor.index){showToast('起点和终点需要位于不同 K 线');return;}
    draftPoints = [structuredClone(draftAnchor), snapped];
    draftCursor = snapped; renderWorkspace('overlay');
    showToast(extension ? '点击第三点确定回调终点' : activeDrawingTool === 'fibChannel' ? '点击第三点设置 Fib 通道宽度' : '点击第三点设置平行通道宽度');
    return;
  }
  const finish = threePoints ? draftPoints[1] : snapped;
  const object = {
    id: `${activeDrawingTool}-${Date.now()}`, type: extension ? 'fib' : activeDrawingTool,
    a: draftAnchor, b: onePointTools.has(activeDrawingTool) ? draftAnchor : finish,
    priceBasis: /^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment || '不复权' : chartBoot.adjustment,
    color: '#2962ff', width: 2, dash: 'solid', alpha: 1, visible: true, createdAtIndex: replayActive ? replayIndex : bars.length - 1,
    createdAtDate: activeDrawingTool === 'crossLine' && crossLineClock() ||
      (replayActive ? replayCutoffDate || bars[replayIndex].date : bars.at(-1).date)
  };
  if (!/^m\d+$/.test(activeTimeframeUnit) && chartBoot.basisDataset) {
    object.priceDataset = chartBoot.basisDataset;
  }
  if (object.type === 'fib') {
    Object.assign(object, loadFibTemplate(extension) || {});
    Object.assign(object, globalThis.window?.AplusDrawingStyles?.forTool(activeDrawingTool));
    if (extension) Object.assign(object,{fibExtension:true,c:snapped,fibTrendLine:object.fibTrendLine ?? true});
    ensureFibSettings(object);
  }
  if (object.type === 'long') object.stop = object.a.value - Math.abs(object.b.value - object.a.value) * .55;
  if (object.type === 'short') object.stop = object.a.value + Math.abs(object.b.value - object.a.value) * .55;
  if (object.type === 'channel' || object.type === 'fibChannel') object.c = snapped;
  if (object.type==='anchoredVwap')object.color='#45c8ae';
  if (['fixedVolumeProfile','anchoredVolumeProfile'].includes(object.type)) object.color='#eeae64';
  if (object.type==='up')object.color='#089981';
  if (object.type==='down')object.color='#f23645';
  if (['up','down'].includes(object.type))object.fontSize=14;
  if (object.type==='arrow')Object.assign(object,{arrow_marker_version:1,color:'#f23645',fontSize:16});
  if (object.type === 'long' || object.type === 'short') {
    const view=canvas._view,limits=chartCoordinates.bounds(bars,activeTimeframeUnit);
    const distance=normalizeDrawingPrice(Math.min(object.a.value*.9,Math.max(Number(chartBoot.priceStep)||.000001,
      (view.high-view.low)*Math.min(110,view.plotHeight*.25)/view.plotHeight)));
    object.b={index:clamp(object.a.index+Math.max(1,Math.round(150/view.candleWidth)),limits.min,limits.max),
      value:normalizeDrawingPrice(object.a.value+(object.type==='long'?distance:-distance))};
    object.stop=object.a.value+(object.type==='long'?-1:1)*distance;
    Object.assign(object,{position_version:1,account_size:1000,risk_value:25,risk_unit:'percent',
      lot_size:1,leverage:10000,qty_precision:'default',risk_budget:250,alwaysShowStats:false,color:'#787b86',width:1});
    object.stop=normalizeDrawingPrice(object.stop);
    if(Math.min(object.b.value,object.stop)<=0||object.b.value===object.a.value||object.stop===object.a.value){
      exitDrawingMode();renderWorkspace('overlay');showToast('当前价格无法放置有效的初始目标和止损，请调整放置价格');return;
    }
  }
  rememberObjects();
  if (object.type !== 'fib') {
    Object.assign(object, structuredClone(drawingTemplates[object.type] || {}),
      globalThis.window?.AplusDrawingStyles?.forTool(activeDrawingTool));
  }
  if(object.type==='arrow')object.arrow_marker_version=1;
  if (object.type === 'text' && pendingDrawingText) object.text = pendingDrawingText;
  if (object.type === 'crossLine') object.name = crossLineLabel;
  userObjects.push(object);
  draftAnchor = null; draftCursor = null;
  savePrototypeState(); updateObjectTree();
  selectObject(object.id, point.x, point.y);
  showToast(`${activeDrawingTool === 'crossLine' ? crossLineLabel : toolNames[activeDrawingTool]}已保存到当前标的`);
  exitDrawingMode();
}

function placeAnchorPattern(snapped,point) {
  const kind=activeDrawingTool;
  if(patternReplayPending()){showToast('联动时点尚无可用行情，不能添加形态锚点');return;}
  const pattern=window.AplusXabcd, cutoff=replayActive ? replayCutoffDate || bars[replayIndex]?.date : null;
  snapped={...snapped,date:bars[snapped.index]?.date};
  const points=[...draftPoints,snapped];
  if(!pattern.valid(points,false,kind) || !pattern.known(points,bars,replayIndex,cutoff)){
    showToast(pattern.hintFor(kind));return;
  }
  if(points.length<pattern.labels(kind).length){
    draftAnchor=points[0];draftPoints=points;draftCursor=snapped;
    renderWorkspace('overlay');showToast(`下一点：${pattern.labels(kind)[points.length]}`);return;
  }
  const object={...structuredClone(drawingTemplates[kind]||{}),id:kind+'-'+crypto.randomUUID(),
    type:'path',path_version:1,path_pattern:kind,name:toolNames[kind],a:points[0],b:points.at(-1),points,
    startStyle:'none',endStyle:'none',visible:true,createdAtIndex:replayIndex,
    createdAtDate:cutoff||bars.at(-1).date,priceBasis:/^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment || '不复权' : chartBoot.adjustment};
  Object.assign(object, globalThis.window?.AplusDrawingStyles?.forTool(kind));
  object.color||='#39a5b2';object.width||=2;
  if(!/^m\d+$/.test(activeTimeframeUnit)&&chartBoot.basisDataset)object.priceDataset=chartBoot.basisDataset;
  rememberObjects();userObjects.push(object);exitDrawingMode();savePrototypeState();updateObjectTree();
  selectObject(object.id,point.x,point.y);showToast(toolNames[kind]+'已保存');
}

function finishPath(point = null) {
  if (activeDrawingTool !== 'path' || draftPoints.length < 2) return false;
  const snapped = point ? snapDrawingPoint(point) : draftPoints.at(-1);
  const points = [...draftPoints];
  if (Math.abs(points.at(-1).index - snapped.index) > .2 || Math.abs(points.at(-1).value - snapped.value) > .01) points.push(snapped);
  rememberObjects();
  const object = { id: `path-${Date.now()}`, type: 'path', a: points[0], b: points.at(-1), points, color: '#2962ff', width: 2, dash: 'solid', alpha: 1, visible: true, startStyle:'none',endStyle:'arrow',createdAtIndex: replayActive ? replayIndex : bars.length - 1,
    priceBasis: /^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment || '不复权' : chartBoot.adjustment,
    createdAtDate: replayActive ? replayCutoffDate || bars[replayIndex].date : bars.at(-1).date };
  if (!/^m\d+$/.test(activeTimeframeUnit) && chartBoot.basisDataset) {
    object.priceDataset = chartBoot.basisDataset;
  }
  Object.assign(object, structuredClone(drawingTemplates.path || {}), globalThis.window?.AplusDrawingStyles?.forTool('path'));
  // Old polyline objects/templates keep their saved geometry. New drawings use
  // the Path tool seen in the trader's favourites, rather than closing a shape.
  object.path_version=1;delete object.closed;delete object.fill;
  userObjects.push(object); savePrototypeState(); updateObjectTree(); exitDrawingMode();
  selectObject(object.id, point?.x || 0, point?.y || 0);showToast('多段折线已保存到当前标的');return true;
}

function zoomAround(factor, ratio, deferred = false, precise = false) {
  const view = canvas._view;
  if (!view) return;
  const maxCount = Math.min(bars.length, replayIndex + 1);
  const anchorIndex = Math.max(0, maxCount - viewCount - viewOffset) +
    ratio * (viewCount + RIGHT_MARGIN_BARS) - .5;
  const nextCount = clamp(Math.round(viewCount * factor), indicatorSettings.chart_type==='footprint' ? 4 : 18, maxCount);
  const maxEnd = Math.min(bars.length,replayIndex+1);
  const begin = anchorIndex-ratio*(nextCount+RIGHT_MARGIN_BARS)+.5;
  viewCount = nextCount;
  const rawOffset = maxEnd - nextCount - begin;
  const offset = precise ? rawOffset : Math.round(rawOffset);
  // History-side zoom has no need to resolve the future calendar bound.
  const min = offset < 0 ? panLimits().min : 0;
  viewOffset = clamp(offset, min, Math.max(0, maxEnd - nextCount));
  if (deferred) { scheduleWorkspaceRender('all'); scheduleViewStateSave(); }
  else { renderWorkspace(); saveViewState(); }
  if (factor > 1) loadOlderHistoryNearEdge();
}

function zoomPriceAround(factor, ratio, deferred = false) {
  const view = canvas._view;
  if (!view) return;
  const visualRatio = clamp(ratio, 0, 1);
  const cursorRatio = view.inverted ? 1 - visualRatio : visualRatio;
  const high = view.scaleHigh ?? view.high, low = view.scaleLow ?? view.low;
  const cursorValue = high - cursorRatio * (high - low);
  const nextZoom = clamp(priceZoom / factor, .45, 7);
  const nextSpan = (high - low) * priceZoom / nextZoom;
  const nextHigh = cursorValue + cursorRatio * nextSpan;
  const nextCenter = nextHigh - nextSpan / 2;
  const currentCenter = (high + low) / 2;
  priceZoom = nextZoom;
  priceCenterOffset += nextCenter - currentCenter;
  if (deferred) { scheduleWorkspaceRender('all'); scheduleViewStateSave(); }
  else { renderWorkspace(); saveViewState(); }
}

function panViewFromGesture(state, dx, dy) {
  const candle = Math.max(.01, canvas._view.candleWidth);
  const limits = panLimits();
  viewOffset = clamp(state.startOffset + Math.round(dx / candle), limits.min, limits.max);
  const direction = state.inverted ? -1 : 1;
  priceCenterOffset = state.startPriceCenterOffset + direction * dy / Math.max(1, state.plotHeight) * state.startPriceSpan;
}

function panChart(barDelta, deferred = false) {
  const limits=panLimits();
  viewOffset = clamp(viewOffset + Math.round(barDelta), limits.min, limits.max);
  if (deferred) { scheduleWorkspaceRender('all'); scheduleViewStateSave(); }
  else { renderWorkspace(); saveViewState(); }
  if (barDelta > 0) loadOlderHistoryNearEdge();
}

function stopPanInertia() {
  if (panAnimation === null) return;
  cancelAnimationFrame(panAnimation);
  panAnimation = null;
  saveViewState();
}

function startPanInertia(state, releasedAt) {
  let velocity = state.velocity || 0;
  if (releasedAt - state.sampleTime > 65 || Math.abs(velocity) < PAN_MIN_SPEED) return false;
  velocity = clamp(velocity, -2.5, 2.5);
  const candleWidth = canvas._view.candleWidth;
  const limits = panLimits();
  const unit = activeTimeframeUnit;
  const first = bars[0], last = bars.at(-1), cutoff = replayIndex;
  let previous = releasedAt;
  let offset = viewOffset;
  const advance = now => {
    panAnimation = null;
    if (closingWorkspace || gesture || unit !== activeTimeframeUnit || cutoff !== replayIndex ||
        first !== bars[0] || last !== bars.at(-1) || offset !== viewOffset) {
      saveViewState();
      return;
    }
    const elapsed = now - previous;
    if (elapsed <= 0) {
      panAnimation = requestAnimationFrame(advance);
      return;
    }
    previous = now;
    const decay = Math.exp(-PAN_FRICTION * elapsed);
    const next = clamp(offset + velocity * (1 - decay) / (PAN_FRICTION * candleWidth), limits.min, limits.max);
    velocity *= decay;
    if (next !== offset) {
      viewOffset = offset = next;
      flushWorkspaceRender('all');
      if (Math.abs(velocity) >= .035 && next > limits.min && next < limits.max) {
        panAnimation = requestAnimationFrame(advance);
        return;
      }
    }
    saveViewState();
    if (velocity > 0) loadOlderHistoryNearEdge();
  };
  panAnimation = requestAnimationFrame(advance);
  return true;
}

function resetChartView() {
  RIGHT_MARGIN_BARS = DEFAULT_RIGHT_MARGIN_BARS;
  viewCount = Math.min(DEFAULT_VISIBLE_BARS, replayIndex + 1, bars.length);
  viewOffset = 0;
  priceZoom = 1;
  priceCenterOffset = 0;
  renderWorkspace(); saveViewState();
  showToast(`已重置：${viewCount}根K线，右侧留白已恢复默认`);
}

function updateCrosshair(point) {
  const view = canvas._view;
  const inPlot = point.x >= view.left && point.x <= view.width - view.right && point.y >= view.top && point.y <= view.height - view.bottom;
  hoverPoint=inPlot?point:null;
  const inVolume = view.volumePane && point.y >= view.volumePane.top && point.y <= view.volumePane.bottom;
  const inComparison = view.comparisonPane && point.y >= view.comparisonPane.top && point.y <= view.comparisonPane.bottom;
  const studyPane=globalThis.aplusTechnicalPanes?.at(view,point.y);
  const canResizeMargin = inPlot && !inVolume && !inComparison && !studyPane && !activeDrawingTool && cursorMode !== 'eraser';
  canvas.classList.toggle('right-margin-edge', gesture?.mode === 'right-margin' ||
    (canResizeMargin && point.x >= view.width - view.right - 8));
  canvas.classList.toggle('price-scale', !studyPane && point.x > view.width - view.right && point.y < view.height - 39);
  canvas.classList.toggle('time-scale', point.y > view.height - view.bottom && point.y < view.height - 39 && point.x < view.width - view.right);
  if (!inPlot) {
    crosshair.classList.remove('show');
    const indicator = document.querySelector('#cursorIndicator');
    if (indicator) indicator.hidden = true;
    window.aplusChartDataWindow?.point(null);
    return;
  }
  const index=Math.round(point.index);
  const row=index>=0&&index<=replayIndex?bars[index]:null;
  let date;
  try{date=chartCoordinates.dateAt(bars,index,activeTimeframeUnit);}catch(_error){date='交易日历未覆盖';}
  crosshair.style.setProperty('--cx', `${view.xGlobal(index)}px`);
  let price = point.value, cursorY = point.y;
  if (!inVolume && !inComparison && !studyPane && magnetEnabled && row && cursorMode === 'cross' && !activeDrawingTool && !gesture) {
    let distance = 6; // CSS pixels, independent of the price scale and screen DPI.
    const readout = view.heikinClose === undefined ? row : heikinAshiAt(index) || row;
    for (const field of ['open', 'high', 'low', 'close']) {
      const y = view.y(readout[field]);
      const delta = Math.abs(y - point.y);
      if (delta <= distance) {
        distance = delta;
        price = readout[field];
        cursorY = y;
      }
    }
  }
  crosshair.style.setProperty('--cy', `${cursorY}px`);
  const primaryPct = inComparison && view.comparisonPane.lines[0].points.find(point => view.begin+point.index === index)?.pct;
  document.querySelector('#crossPrice').textContent = studyPane ? globalThis.aplusTechnicalPanes.primary(studyPane,index)
    : inVolume ? formatBarVolume(row?.volume,row?.volumePartial)
    : inComparison ? (Number.isFinite(primaryPct) ? `${primaryPct.toFixed(2)}%` : '—')
    : (view.axisPrice || chartPrice)(price);
  document.querySelector('#crossDate').textContent = date;
  crosshair.classList.toggle('show',cursorMode==='cross'||Boolean(activeDrawingTool));
  const indicator=document.querySelector('#cursorIndicator');
  if(indicator){indicator.hidden=!['dot','highlight'].includes(cursorMode)||Boolean(activeDrawingTool);
    indicator.style.left=`${point.x}px`;indicator.style.top=`${point.y}px`;indicator.dataset.mode=cursorMode;}
  updateReadout(row||view.rows.at(-1));
  if (typeof syncExtraEmaLegend === 'function') syncExtraEmaLegend(row ? index : replayIndex);
  window.aplusChartDataWindow?.point(row ? index : null);
}

function preferredChartCursor(value=indicatorSettings.cursor_mode) {
  return ['cross','dot','arrow','highlight'].includes(value)?value:'cross';
}

function setChartCursor(mode,persist=true) {
  if(!['cross','dot','arrow','highlight','eraser'].includes(mode))mode='cross';
  cursorMode=mode;canvas.dataset.cursor=mode;
  const button=document.querySelector('[data-tool="cross"]');
  const names={cross:'十字线',dot:'圆点',arrow:'箭头',highlight:'荧光笔',eraser:'橡皮擦'};
  button.title=names[mode]||names.cross;
  const glyph={cross:'i-cross',dot:'i-dot',arrow:'i-pointer',highlight:'i-highlight',eraser:'i-eraser'};
  button.querySelector('use')?.setAttribute('href',`#${glyph[mode]||'i-cross'}`);
  crosshair.classList.remove('show');
  const indicator=document.querySelector('#cursorIndicator');if(indicator)indicator.hidden=true;
  // Eraser is armed only for this session; never reopen into click-to-delete.
  if(persist&&mode!=='eraser'&&indicatorSettings.cursor_mode!==mode){indicatorSettings.cursor_mode=mode;savePrototypeState();}
}

function updateDrawingTextHint(point) {
  const hint=document.querySelector('#drawingTextHint'),tooltip=document.querySelector('#drawingTextTooltip');
  if(!hint||!tooltip)return;
  hint.hidden=true;tooltip.hidden=true;
  if(activeDrawingTool||gesture)return;
  const region=hitRegion(point.x,point.y),object=userObjects.find(item=>item.id===region?.id);
  if(!object||!['trend','ray','channel','rectangle','path','arrow','up','down'].includes(object.type))return;
  if(object.text){tooltip.textContent=object.text;tooltip.style.left=`${clamp(point.x+12,4,Math.max(4,wrap.clientWidth-230))}px`;
    tooltip.style.top=`${clamp(point.y+16,4,Math.max(4,wrap.clientHeight-80))}px`;tooltip.hidden=false;return;}
  const layout=drawingTextLayout(canvas._view,object);
  hint.dataset.objectId=object.id;
  hint.style.left=`${clamp(layout.px-42,4,Math.max(4,wrap.clientWidth-100))}px`;
  hint.style.top=`${clamp(layout.py-24,4,Math.max(4,wrap.clientHeight-65))}px`;hint.hidden=false;
}

function showZoomSelection(start, end) {
  const box = document.querySelector('#zoomSelection');
  box.classList.add('visible');
  box.style.left = `${Math.min(start.x, end.x)}px`;
  box.style.top = `${Math.min(start.y, end.y)}px`;
  box.style.width = `${Math.abs(end.x - start.x)}px`;
  box.style.height = `${Math.abs(end.y - start.y)}px`;
}

function hideZoomSelection() { document.querySelector('#zoomSelection').classList.remove('visible'); }

function applyZoomSelection(start, end, zoomOut) {
  const view = canvas._view;
  const widthFraction = clamp(Math.abs(end.x - start.x) / view.plotWidth, .08, 1);
  const centerIndex = (start.index + end.index) / 2;
  const minimum=indicatorSettings.chart_type==='footprint' ? 4 : 18;
  const nextCount = zoomOut
    ? clamp(Math.round((viewCount+RIGHT_MARGIN_BARS)/widthFraction)-RIGHT_MARGIN_BARS,minimum,replayIndex+1)
    : clamp(Math.round(Math.abs(end.index-start.index))-RIGHT_MARGIN_BARS,minimum,replayIndex+1);
  viewCount = nextCount;
  const limits=panLimits(),begin=centerIndex-(nextCount+RIGHT_MARGIN_BARS)/2;
  viewOffset=clamp(Math.round(Math.min(replayIndex+1,bars.length)-nextCount-begin),limits.min,limits.max);
  const heightFraction = clamp(Math.abs(end.y - start.y) / view.plotHeight, .08, 1);
  const toScale = view.toScale || (value => value);
  const desiredCenter = (toScale(start.value) + toScale(end.value)) / 2;
  const visible=visibleWindow();
  const heikinRows = indicatorSettings.chart_type === 'heikinAshi' ? heikinAshiWindow(visible) : null;
  const rows=heikinRows ? visible.data.concat(heikinRows) : visible.data;
  const priceLow=Math.min(...rows.map(row=>row.low)),priceHigh=Math.max(...rows.map(row=>row.high));
  const padding=Math.max(priceHigh-priceLow,Math.abs(priceHigh)*.02,.01)*.08;
  const bounds = view.logarithmic ? logPriceBounds(priceLow, priceHigh) :
    {low:priceLow - padding, high:priceHigh + padding};
  const rawSpan = bounds.high - bounds.low;
  const targetSpan = ((view.scaleHigh ?? view.high) - (view.scaleLow ?? view.low)) *
    (zoomOut ? 1 / heightFraction : heightFraction);
  priceCenterOffset=desiredCenter-(bounds.high+bounds.low)/2;
  priceZoom=clamp(rawSpan/targetSpan,.45,7);
  exitDrawingMode(); hideZoomSelection(); renderWorkspace(); saveViewState();
  showToast(zoomOut ? '已按框选区域缩小' : '已放大到框选区域');
}

function moveObjectFromOriginal(object, original, start, point, handle) {
  if (!object || !original) return;
  if (original.type === 'crossLine') {
    const tick=Number(chartBoot.priceStep)||.01;
    const anchor = crossLinePoint(handle ? snapDrawingPoint(point) :
      {index:original.a.index+Math.round(point.index-start.index),
       value:original.a.value+Math.round((point.value-start.value)/tick)*tick});
    if (anchor && (anchor.index !== original.a.index || anchor.value !== original.a.value)){
      if(anchor.index === original.a.index)anchor.date=original.a.date;
      object.a=object.b=anchor;
    } else {object.a=structuredClone(original.a);object.b=structuredClone(original.b || original.a);}
    return;
  }
  if(original.path_pattern && patternTool(original)){
    const pattern=window.AplusXabcd,cutoff=replayActive?replayCutoffDate || bars[replayIndex]?.date:null;
    const dx=Math.round(point.index-start.index), tick=Number(chartBoot.priceStep)||.01;
    const dy=Math.round((point.value-start.value)/tick)*tick;
    const snapped=handle?snapDrawingPoint(point):null;
    if(handle && !original.points.some((_,i)=>handle==='point:'+i))return;
    const points=original.points.map((old,i)=>{
      if(handle && handle!==`point:${i}`)return old;
      const index=snapped?snapped.index:old.index+dx;
      return {index,value:snapped?snapped.value:old.value+dy,date:index===old.index?old.date:bars[index]?.date};
    });
    if(pattern.valid(points,true,original.path_pattern) && pattern.known(points,bars,replayIndex,cutoff)){
      object.points=points;object.a=points[0];object.b=points.at(-1);
    }
    return;
  }
  if (original.type === 'priceNote') {window.AplusPriceNote?.move(object,original,start,point,handle);return;}
  if (original.type === 'dateRange') {
    const delta = Math.round(point.index - start.index);
    const indexes = ['a','b'].map(key => handle
      ? Math.round(handle === key ? point.index : original[key].index) : Math.round(original[key].index + delta));
    if (indexes.some(index => index < 0 || index > replayIndex || !bars[index])) return;
    for (const [slot,key] of ['a','b'].entries()) {
      const index = indexes[slot];
      if (index !== Math.round(original[key].index)) {
        object[key] = {index,value:bars[index].close,date:bars[index].date};
      }
    }
    return;
  }
  if (original.fibTimeKind){globalThis.window?.AplusFibTime?.move(object,original,start,point,handle);return;}
  if (original.type === 'anchoredVwap') {
    const index = handle ? Math.round(point.index)
      : Math.round(original.a.index + point.index - start.index);
    if (index < 0 || index > replayIndex || !bars[index]) return;
    const row = bars[index];
    object.a = object.b = {index,value:row.close,date:row.date};
    return;
  }
  if(original.type==='pitchfork'){globalThis.AplusPitchfork?.move(object,original,start,point,handle);return;}
  if (['fixedVolumeProfile','anchoredVolumeProfile'].includes(original.type)) {
    const fixed = original.type === 'fixedVolumeProfile';
    const previous = fixed ? [original.a,original.b] : [original.a];
    const delta = Math.round(point.index-start.index);
    const indices = previous.map((anchor,i) => handle
      ? Math.round(handle === (i === 0 ? 'a' : 'b') ? point.index : anchor.index)
      : Math.round(anchor.index+delta));
    if (indices.some(index => index < 0 || index > replayIndex || !bars[index])) return;
    const moved = indices.map((index,i) => index === Math.round(previous[i].index) ? previous[i]
      : {index,value:bars[index].close,date:bars[index].date});
    [object.a,object.b] = [moved[0],moved[1] || moved[0]];
    return;
  }
  if(original.type==='regressionTrend')return; // Commit only after calendar and interval verification.
  if (handle) {
    const snapped = snapDrawingPoint(point);
    const edited = old => ({ ...snapped,
      date: Math.round(snapped.index) === Math.round(old.index) && old.date
        ? old.date : chartCoordinates.dateAt(bars, snapped.index, activeTimeframeUnit) });
    if(original.type==='channel'&&['a','b','channel-a','channel-b','channel-mid-0','channel-mid-1'].includes(handle)){
      const g=channelGeometry(original);
      if(handle.startsWith('channel-mid-')){
        const offset=handle.endsWith('1')?g.delta:0;
        const shift=snapped.value-(g.at(snapped.index)+offset);
        if(handle.endsWith('1'))object.c={...g.c,value:g.c.value+shift};
        else{object.a={...original.a,value:original.a.value+shift};object.b={...original.b,value:original.b.value+shift};}
      }else{
        const key=handle.endsWith('a')?'a':'b';
        if(snapped.index===original[key==='a'?'b':'a'].index)return false;
        object[key]={...edited(original[key]),value:snapped.value-(handle.startsWith('channel-')?g.delta:0)};
        const slope=(object.b.value-object.a.value)/(object.b.index-object.a.index);
        object.c={...g.c,value:object.a.value+slope*(g.c.index-object.a.index)+g.delta};
      }
      return;
    }
    if (handle === 'a') object.a = edited(original.a);
    else if (handle === 'b') object.b = edited(original.b || original.a);
    else if (handle === 'right') object.b = {...edited(original.b),value:original.b.value};
    else if (handle === 'target') object.b = {...original.b,value:snapped.value};
    else if (handle === 'rect-ab') {
      object.a = {...edited(original.a),value:original.a.value};object.b = {...original.b,value:snapped.value};
    } else if (handle === 'rect-ba') {
      object.b = {...edited(original.b),value:original.b.value};object.a = {...original.a,value:snapped.value};
    } else if (handle.startsWith('rect-')) {
      const [,key,axis]=handle.split('-');
      object[key] = axis==='x'?{...edited(original[key]),value:original[key].value}:{...original[key],value:snapped.value};
    }
    else if (handle === 'c' && original.c) object.c = edited(original.c);
    else if (handle === 'stop') object.stop = snapped.value;
    else if (handle.startsWith('point:')) {
      const index = Number(handle.split(':')[1]); object.points[index] = edited(original.points[index]);
      object.a = object.points[0]; object.b = object.points.at(-1);
    }
    return;
  }
  const anchors=original.points || [original.a,original.b,original.c].filter(Boolean);
  const limits=chartCoordinates.bounds(bars,activeTimeframeUnit);
  const deltaIndex = clamp(Math.round(point.index - start.index),
    limits.min-Math.min(...anchors.map(p=>p.index)),limits.max-Math.max(...anchors.map(p=>p.index)));
  const tick = Number(chartBoot.priceStep) || .01;
  // Move by whole price ticks, preserving each original canonical price.
  const deltaValue = Math.round((point.value - start.value) / tick) * tick;
  const movePoint = value => chartCoordinates.move(value, deltaIndex, deltaValue, bars, activeTimeframeUnit);
  object.a = movePoint(original.a);
  object.b = movePoint(original.b || original.a);
  if (original.c) object.c = movePoint(original.c);
  if (original.points) object.points = original.points.map(movePoint);
  if (typeof original.stop === 'number') object.stop = original.stop + deltaValue;
}

canvas.addEventListener('pointerdown', event => {
  const view = canvas._view;
  if(event.button!==0||!view)return;
  const point = eventPoint(event);
  const studyPane=globalThis.aplusTechnicalPanes?.at(view,point.y);
  if (studyPane && (activeDrawingTool || cursorMode==='eraser' || point.x>view.width-view.right)) return;
  rulerMeasurement=null;
  canvas.setPointerCapture(event.pointerId);
  if(activeDrawingTool==='ruler'){
    const a=snapDrawingPoint(point);rulerMeasurement={a,b:{...a}};
    gesture={mode:'ruler',start:point,startX:event.clientX,startY:event.clientY,moved:false};
  } else if(cursorMode==='eraser'&&!activeDrawingTool){
    const id=hitObject(point.x,point.y);
    if(userObjects.some(item=>item.id===id&&!item.locked)&&!indicatorSettings.lock_drawings){selectedId=id;deleteSelectedDrawing();}
    gesture=null;return;
  } else if (!activeDrawingTool && !studyPane && point.x >= view.width - view.right - 8 &&
      point.x <= view.width - view.right && point.y >= view.top && point.y <= view.height - view.bottom) {
    gesture = {mode:'right-margin', startX:event.clientX, startY:event.clientY, moved:false,
      startMargin:RIGHT_MARGIN_BARS, startOffset:viewOffset, candleWidth:view.candleWidth};
  } else if (point.x > view.width - view.right && point.y < view.height - 39) {
    gesture = { mode: 'price-scale', startX: event.clientX, startY: event.clientY, startZoom: priceZoom, moved: false };
  } else if (point.y > view.height - view.bottom && point.y < view.height - 39 && point.x < view.width - view.right) {
    gesture = { mode: 'time-scale', startX: event.clientX, startCount: viewCount, moved: false };
  } else if (activeDrawingTool === 'zoom' || activeDrawingTool === 'zoomOut') {
    gesture = { mode: 'zoom-box', zoomOut: activeDrawingTool === 'zoomOut', start: point, startX: event.clientX, startY: event.clientY, moved: false };
    showZoomSelection(point, point);
  } else if (!activeDrawingTool) {
    const region = hitRegion(point.x, point.y);
    if(region?.handle?.startsWith('fib-text:')){
      event.preventDefault();
      canvas.releasePointerCapture(event.pointerId);gesture=null;
      editFibLevelText(userObjects.find(object=>object.id===region.id),Number(region.handle.split(':')[1]),point);return;
    }
    if (region?.id?.startsWith('alert:')) {
      canvas.releasePointerCapture(event.pointerId);
      window.openAlertEditor(region.id.slice(6)); return;
    }
    if (region && region.id !== 'strategy-evidence' && !document.querySelector('[data-tool="lock"]').classList.contains('active')) {
      if (selectedId !== region.id) selectObject(region.id, point.x, point.y);
      const object = userObjects.find(item => item.id === region.id);
      if (object.locked) { gesture = null; return; }
      gesture = { mode: region.handle ? 'object-handle' : 'object-move', objectId: region.id, handle: region.handle, original: structuredClone(object), before: structuredClone(userObjects), start: point, startX: event.clientX, startY: event.clientY, moved: false };
      if(object.fibTimeKind)gesture.fibPointerId=event.pointerId;
    } else {
      gesture = { mode: region ? 'select' : 'pan', objectId: region?.id || null, startX: event.clientX, startY: event.clientY,
        startOffset: viewOffset, startPriceCenterOffset: priceCenterOffset,
        startPriceSpan: studyPane ? 0 : (view.scaleHigh ?? view.high)-(view.scaleLow ?? view.low), plotHeight:view.plotHeight,
        inverted:view.inverted, moved:false,
        sampleX:event.clientX, sampleTime:event.timeStamp };
    }
  } else {
    gesture = { mode: 'draw', startX: event.clientX, startY: event.clientY, moved: false };
  }
  if (gesture?.mode === 'pan' && event.pointerType === 'mouse') {
    window.aplusChartDataWindow?.beginHold(point, event.pointerId);
  }
});

// A floating palette can receive the final event on WebView2 despite the
// drawing canvas requesting capture. Forward only an active time-tool drag,
// only from this pane, and only for the matching pointer ID.
function listenCanvasDrawing(name,handler,onCanvas=true){
  if(onCanvas)canvas.addEventListener(name,handler);
  document.addEventListener(name,event=>{
    if(event.target===canvas||!gesture?.original?.fibTimeKind||gesture.fibPointerId!==event.pointerId)return;
    event.preventDefault();event.stopPropagation();handler(event);
  },true);
}
listenCanvasDrawing('pointercancel',cancelChartGesture,false);
listenCanvasDrawing('pointermove', event => {
  if(!canvas._view)return;
  const point = eventPoint(event);
  updateCrosshair(point);
  if (draftAnchor && activeDrawingTool) { draftCursor = snapDrawingPoint(point); scheduleWorkspaceRender('overlay'); }
  if (!gesture) {if(objectAtSelection()?.type==='fib')scheduleWorkspaceRender('overlay');updateDrawingTextHint(point);return;}
  const dx = event.clientX - gesture.startX;
  const dy = event.clientY - gesture.startY;
  gesture.moved ||= Math.abs(dx) + Math.abs(dy) > 4;
  if (gesture.moved) window.aplusChartDataWindow?.endHold(event.pointerId);
  if(gesture.mode==='ruler'){
    rulerMeasurement.b=snapDrawingPoint(point);scheduleWorkspaceRender('overlay');
  } else if (gesture.mode === 'price-scale') {
    priceZoom = clamp(gesture.startZoom * Math.exp(-dy / 105), .45, 7);
    scheduleWorkspaceRender('all');
  } else if (gesture.mode === 'time-scale') {
    const next = clamp(Math.round(gesture.startCount * Math.exp(dx / 230)), indicatorSettings.chart_type==='footprint' ? 4 : 18, replayIndex + 1);
    viewCount = next;const limits=panLimits();viewOffset=clamp(viewOffset,limits.min,limits.max);scheduleWorkspaceRender('all');
  } else if (gesture.mode === 'right-margin' && gesture.moved) {
    RIGHT_MARGIN_BARS = clamp(Math.round(gesture.startMargin - dx / gesture.candleWidth), 2, Math.max(24, viewCount));
    const limits = panLimits();
    viewOffset = clamp(gesture.startOffset, limits.min, limits.max);
    scheduleWorkspaceRender('all');
  } else if (gesture.mode === 'pan' && gesture.moved) {
    if (panInertiaEnabled && event.timeStamp > gesture.sampleTime) {
      const elapsed = event.timeStamp - gesture.sampleTime;
      gesture.velocity = (event.clientX - gesture.sampleX) / elapsed;
      gesture.sampleX = event.clientX;
      gesture.sampleTime = event.timeStamp;
    }
    panViewFromGesture(gesture,dx,dy);
    scheduleWorkspaceRender('all');
  } else if (gesture.mode === 'zoom-box') {
    showZoomSelection(gesture.start, point);
  } else if ((gesture.mode === 'object-move' || gesture.mode === 'object-handle') && gesture.moved) {
    const object = userObjects.find(item => item.id === gesture.objectId);
    moveObjectFromOriginal(object, gesture.original, gesture.start, point, gesture.mode === 'object-handle' ? gesture.handle : null);
    scheduleWorkspaceRender('overlay');
  }
});

listenCanvasDrawing('pointerup', event => {
  if(event.button!==0)return;
  window.aplusChartDataWindow?.endHold(event.pointerId);
  if (!gesture) return;
  if (gesture.original?.type==='pitchfork' && gesture.moved) {
    const target=userObjects.find(item=>item.id===gesture.objectId),p=eventPoint(event);
    if (target) globalThis.AplusPitchfork?.release(target,gesture,p,canvas._view);
  }
  const pannedToOlder = gesture.mode === 'pan' && gesture.moved &&
    event.clientX > gesture.startX;
  const point = eventPoint(event);
  if(gesture.moved&&gesture.original?.type==='priceNote'){
    window.AplusPriceNote?.finish(userObjects.find(o=>o.id===gesture.objectId),gesture.original,point);
  }
  if(gesture.moved&&gesture.original?.fibTimeKind){
    globalThis.window?.AplusFibTime?.finish(userObjects.find(o=>o.id===gesture.objectId),gesture.original,gesture.start,point,
      gesture.mode==='object-handle'?gesture.handle:null);
  }
  if(gesture.mode==='ruler'){
    rulerMeasurement.b=snapDrawingPoint(point);
    if(!gesture.moved||(rulerMeasurement.a.index===rulerMeasurement.b.index&&rulerMeasurement.a.value===rulerMeasurement.b.value))rulerMeasurement=null;
    exitDrawingMode();flushWorkspaceRender('overlay');
  } else if (gesture.mode === 'draw' && !gesture.moved && !globalThis.aplusTechnicalPanes?.at(canvas._view,point.y)) placeDrawing(point);
  else if (gesture.mode === 'select' && !gesture.moved) selectObject(gesture.objectId, point.x, point.y);
  else if (['pan', 'right-margin'].includes(gesture.mode) && !gesture.moved) selectObject(hitObject(point.x, point.y), point.x, point.y);
  else if (gesture.mode === 'zoom-box') {
    if (gesture.moved) applyZoomSelection(gesture.start, point, gesture.zoomOut);
    else { hideZoomSelection(); showToast('拖框选择需要放大或缩小的区域'); }
  } else if ((gesture.mode === 'object-move' || gesture.mode === 'object-handle') && gesture.moved &&
      JSON.stringify(userObjects.find(item=>item.id===gesture.objectId))!==JSON.stringify(gesture.original)) {
    const moved=userObjects.find(item=>item.id===gesture.objectId);
    if(patternTool(moved))stampPatternEdit(moved);
    if(moved?.type==='crossLine') moved.patternEditedAt=crossLineClock() || bars.at(-1).date;
    undoStack.push(gesture.before);indicatorUndoStack.push(structuredClone(indicatorSettings));
    if(undoStack.length>30){undoStack.shift();indicatorUndoStack.shift();}
    redoStack = [];indicatorRedoStack=[]; updateUndoButtons(); flushWorkspaceRender('overlay'); savePrototypeState(); updateObjectTree();
    showToast(gesture.mode === 'object-handle' ? '结构端点已调整并保存' : '图形位置已移动并保存');
  } else if ((gesture.mode === 'object-move' || gesture.mode === 'object-handle') && !gesture.moved) selectObject(gesture.objectId, point.x, point.y);
  const finished = gesture;
  gesture = null;
  const refreshing = seriesRefreshPending;
  if (refreshing) repaintCurrentSeries();
  if (panInertiaEnabled && !refreshing && finished.mode === 'pan' && finished.moved &&
      startPanInertia(finished, event.timeStamp)) return;
  if (finished.moved && ['price-scale', 'time-scale', 'pan', 'right-margin'].includes(finished.mode)) saveViewState();
  if (pannedToOlder) loadOlderHistoryNearEdge();
});

function cancelChartGesture() {
  window.aplusChartDataWindow?.endHold();
  rulerMeasurement=null;
  const overlayOnly=gesture?.mode==='object-move'||gesture?.mode==='object-handle';
  if(gesture?.before)userObjects=gesture.before;
  if(gesture?.mode==='price-scale')priceZoom=gesture.startZoom;
  if(gesture?.mode==='time-scale')viewCount=gesture.startCount;
  if (gesture?.mode === 'right-margin') {
    RIGHT_MARGIN_BARS = gesture.startMargin;
    viewOffset = gesture.startOffset;
  }
  if(gesture?.mode==='pan'){viewOffset=gesture.startOffset;priceCenterOffset=gesture.startPriceCenterOffset;}
  gesture=null;hideZoomSelection();flushWorkspaceRender(overlayOnly?'overlay':'all');
  if (typeof seriesRefreshPending !== 'undefined' && seriesRefreshPending) repaintCurrentSeries();
}
canvas.addEventListener('pointercancel', cancelChartGesture);
canvas.addEventListener('lostpointercapture', event => window.aplusChartDataWindow?.endHold(event.pointerId));
function canAlertAtDrawing(object) {
  if (replayActive || !chartBoot.production || chartBoot.externalMarket) return false;
  if (!object) return true;
  if (!['horizontal','ray','trend','channel','rectangle','fib','anchoredVwap'].includes(object.type)) return false;
  const basis = /^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment || '不复权' : chartBoot.adjustment;
  const normalize = value => String(value || '').replace(/\s/g, '');
  return normalize(object.priceBasis || chartBoot.adjustment) === normalize(basis);
}

function openAlertAtPrice(price) {
  document.querySelector('#alertPrice').value = chartPrice(price);
  document.querySelector('#alertTarget').value = 'price';
  document.querySelector('#alertCondition').value = 'cross';
  document.querySelector('#alertName').value = `${chartBoot.displaySymbol || chartBoot.symbol} 穿越 ${chartPrice(price)}`;
  window.openAlertEditor(null);
}

function openAlertForDrawing(object) {
  if (['trend','channel'].includes(object.type) && indicatorSettings.price_scale === 'log') {
    showToast('请切换至线性价格轴后创建绘图提醒');
    return;
  }
  document.querySelector('#alertTarget').value = 'price';
  window.openAlertEditor(null, object.id);
}

function canCopyDrawingBasis(object) {
  if (!object || !chartBoot.basisDataset || replayActive ||
      !window.pywebview?.api?.preview_drawing_price_basis ||
      ['long','short','icon','crossLine'].includes(object.type)) return false;
  const target = /^m\d+$/.test(activeTimeframeUnit) ? chartBoot.live?.adjustment : chartBoot.adjustment;
  if (!['不复权','前复权'].includes(target)) return false;
  return target === '前复权' ? object.priceBasis === '不复权'
    : object.priceBasis === '前复权' && object.priceDataset === chartBoot.basisDataset;
}

async function copyDrawingBasis(object) {
  const identity = chartBoot.identity, token = chartBoot.sessionToken, unit = activeTimeframeUnit;
  const current = () => chartBoot.identity === identity && chartBoot.sessionToken === token
    && activeTimeframeUnit === unit && !replayActive && userObjects.some(obj => obj.id === object.id);
  try {
    await bridgeSaveChain;
    if (!current()) return;
    if (bridgeSaveFailed) throw new Error('请先保存当前图表修改');
    const copy = await window.pywebview.api.preview_drawing_price_basis(object.id, unit, token ?? null);
    if (!copy || !current()) return;
    chartCoordinates.projectObject(copy, bars, unit);
    const workspace = chartBoot.workspace;
    if (workspace) copy.shareScope = {kind:'pane',layout:workspace.layout,pane:workspace.pane};
    rememberObjects();
    userObjects.push(copy);
    selectObject(copy.id);
    updateObjectTree();
    savePrototypeState();
    renderWorkspace();
    showToast('已按当前复权口径添加副本');
  } catch (error) {
    showToast(error.message || String(error));
  }
}

function openPlotMenu(event) {
  const view = canvas._view;
  if (!view) return;
  const point = eventPoint(event);
  const studyPane=globalThis.aplusTechnicalPanes?.at(view,point.y);
  const dataWindow = ['打开数据窗口', () => window.aplusChartDataWindow.open(Math.round(point.index))];
  if (studyPane) {
    const choices=[['指标设置',()=>openTechnicalStudySettings(studyPane.id)],
      ['移除指标',()=>setTechnicalStudy(studyPane.id,{enabled:false})]];
    const paneIndex=view.technicalPanes.indexOf(studyPane);
    choices.push([studyPane.collapsed ? '展开副图' : '收起副图',()=>setTechnicalStudy(studyPane.id,{collapsed:!studyPane.collapsed})]);
    if (paneIndex>0) choices.push(['上移副图',()=>moveTechnicalPane(studyPane.id,-1)]);
    if (paneIndex+1<view.technicalPanes.length) choices.push(['下移副图',()=>moveTechnicalPane(studyPane.id,1)]);
    if (typeof studyAlertKinds==='function' && studyAlertKinds().includes(studyPane.id))
      choices.splice(1,0,['添加指标提醒',()=>window.openAlertEditor(null,null,studyPane.id)]);
    if (window.aplusChartDataWindow) choices.push(dataWindow);
    showPlotMenu(event,choices);
    return;
  }
  if (point.x > view.width - view.right && point.y >= view.top && point.y <= view.top + view.plotHeight) {
    const mode = view.sharedComparison ? sharedComparisonScaleMode() : indicatorSettings.price_scale || 'linear';
    const choices = [
      ['线性价格轴','linear'], ['对数价格轴','log'], ['百分比','percent'], ['100 基准','index100']
    ].map(([label,value])=>[label,()=>setPriceScaleMode(value),mode===value,
      view.sharedComparison && ['linear','log'].includes(value) ? '请先将共轴比较标的切换到副图或独立价格轴' : '']);
    choices.push(['反转价格轴',()=>setChartDisplayOption('inverted_scale',!view.inverted),view.inverted]);
    showPlotMenu(event, choices);
    return;
  }
  if (point.x >= view.left && point.x <= view.width - view.right &&
      point.y >= view.height - view.bottom && point.y < view.height - 39) {
    if (!/^m\d+$/.test(activeTimeframeUnit)) return;
    const enabled = indicatorSettings.session_breaks === true;
    showPlotMenu(event, [['交易日分隔线', () => setChartDisplayOption('session_breaks', !enabled), enabled]]);
    return;
  }
  if (point.x < view.left || point.x > view.width - view.right ||
      point.y < view.top || point.y > view.top + view.plotHeight) return;
  const objectId = hitObject(point.x, point.y);
  const object = userObjects.find(item => item.id === objectId);
  const price = normalizeDrawingPrice(point.value);
  const choices = [];
  if (Number.isFinite(price) && price > 0) {
    const level = ['horizontal','ray'].includes(object?.type) ? object : null;
    if (canAlertAtDrawing()) {
      const alertPrice = level?.a.value ?? price;
      choices.push([`在 ${chartPrice(alertPrice)} 添加价格提醒`, () => openAlertAtPrice(alertPrice)]);
    }
    choices.push([`在 ${chartPrice(price)} 画水平线`, () => {
      startTool('horizontal');
      placeDrawing({...point, value:price}, false);
    }]);
  }
  if (object) {
    if (canCopyDrawingBasis(object)) {
      choices.push(['按当前复权口径复制绘图', () => copyDrawingBasis(object)]);
    }
    if (canAlertAtDrawing(object)) {
      choices.push(['添加跟随此绘图的收盘提醒', () => openAlertForDrawing(object)]);
    }
    const select = () => selectObject(object.id, point.x, point.y);
    choices.push(['绘图设置', () => { select(); openObjectSettings(); }]);
    choices.push([object.locked ? '解锁绘图' : '锁定绘图', () => {
      rememberObjects();
      object.locked = !object.locked;
      select();
      savePrototypeState();
      updateObjectTree();
      renderWorkspace('overlay');
    }]);
    if (!object.locked && !indicatorSettings.lock_drawings) {
      choices.push(['删除绘图', () => { select(); deleteSelectedDrawing(); }]);
    }
  }
  if (indicatorSettings.chart_type==='footprint') {
    choices.push(['图表样式设置',openSessionProfileSettings]);
  } else if (['baseline','columns','volumeCandles'].includes(indicatorSettings.chart_type)) {
    choices.push(['图表样式设置', openChartStyleSettings]);
  }
  if (window.aplusChartDataWindow) choices.push(dataWindow);
  choices.push(['重置视图', resetChartView]);
  showPlotMenu(event, choices);
}

function showPlotMenu(event, choices) {
  const menu = document.querySelector('#plotContextMenu');
  menu.replaceChildren();
  for (const [label, run, checked, disabledReason] of choices) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    if (typeof checked === 'boolean') {
      button.setAttribute('aria-pressed', String(checked));
    }
    if (disabledReason) {
      button.disabled = true;
      button.title = disabledReason;
    }
    button.addEventListener('click', () => { menu.classList.remove('show'); run(); });
    menu.append(button);
  }
  menu.classList.add('show');
  menu.style.left = `${Math.max(4, Math.min(event.clientX, innerWidth - menu.offsetWidth - 4))}px`;
  menu.style.top = `${Math.max(4, Math.min(event.clientY, innerHeight - menu.offsetHeight - 4))}px`;
  menu.querySelector('button:not(:disabled)')?.focus();
}

canvas.addEventListener('contextmenu',event=>{
  event.preventDefault();
  if(activeDrawingTool||draftAnchor||gesture||rulerMeasurement||cursorMode==='eraser'){
    event.stopPropagation();cancelChartGesture();exitDrawingMode();setChartCursor('arrow');renderWorkspace('overlay');
    return;
  }
  openPlotMenu(event);
});
document.addEventListener('pointerdown', event => {
  if (!event.target.closest('#plotContextMenu')) document.querySelector('#plotContextMenu').classList.remove('show');
});
document.addEventListener('pointerdown',event=>{
  if(rulerMeasurement&&event.target!==canvas){rulerMeasurement=null;renderWorkspace('overlay');}
});
canvas.addEventListener('mouseleave', event => {
  hoverPoint=null;
  crosshair.classList.remove('show');
  const hint=document.querySelector('#drawingTextHint');
  for(const id of ['cursorIndicator','drawingTextHint','drawingTextTooltip']){const item=document.querySelector(`#${id}`);if(item&&!(item===hint&&hint.contains(event.relatedTarget)))item.hidden=true;}
  updateReadout(bars[Math.min(replayIndex, bars.length - 1)]);
  if (typeof syncExtraEmaLegend === 'function') syncExtraEmaLegend(replayIndex);
  window.aplusChartDataWindow?.point(null);
});
canvas.addEventListener('wheel', event => {
  event.preventDefault();
  globalThis.aplusChartDataWindow?.endHold();
  const view = canvas._view;
  if (!view) return;
  const rect = canvas.getBoundingClientRect();
  const x=event.clientX-rect.left,y=event.clientY-rect.top;
  if(x>view.width-view.right&&y<view.height-39&&!globalThis.aplusTechnicalPanes?.at(view,y)){
    zoomPriceAround(Math.exp(event.deltaY*.0016),(y-view.top)/view.plotHeight,true);return;
  }
  if(event.shiftKey){panChart(Math.sign(event.deltaY)*Math.max(1,Math.round(viewCount*.08)),true);return;}
  const ratio = event.ctrlKey || event.metaKey
    ? 1 : clamp((x - view.left) / view.plotWidth, 0, 1);
  zoomAround(Math.exp(event.deltaY * .0016), ratio, true, !event.ctrlKey && !event.metaKey);
}, { passive: false });

for (const type of ['pointerdown', 'keydown', 'wheel', 'click']) {
  document.addEventListener(type, stopPanInertia, {capture:true, passive:true});
}
window.addEventListener('blur', stopPanInertia);
const inertiaButton = document.querySelector('#panInertia');
function syncPanInertiaButton() {
  inertiaButton.setAttribute('aria-pressed', String(panInertiaEnabled));
  inertiaButton.title = panInertiaEnabled ? '惯性平移已开启' : '惯性平移已关闭';
}
syncPanInertiaButton();
inertiaButton.addEventListener('click', () => {
  panInertiaEnabled = !panInertiaEnabled;
  syncPanInertiaButton();
  try { localStorage.setItem(tvStateKey+'-pan-inertia', panInertiaEnabled ? 'on' : 'off'); } catch (_) {}
  showToast(inertiaButton.title);
});

const chartNavControls = document.querySelector('#chartNavControls');
wrap.addEventListener('pointermove', event => {
  if (event.target.closest?.('#chartNavControls')) return;
  const rect = wrap.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  const inHoverZone = x >= rect.width / 2 - 250 && x <= rect.width / 2 + 250 && y >= rect.height - 150 && y <= rect.height - 38;
  chartNavControls.classList.toggle('visible', inHoverZone && !replayActive);
});
wrap.addEventListener('pointerleave', () => chartNavControls.classList.remove('visible'));
chartNavControls.addEventListener('pointerleave', event => {
  if (!wrap.contains(event.relatedTarget)) chartNavControls.classList.remove('visible');
});
document.querySelector('#navZoomOut').addEventListener('click', () => zoomAround(1.25, .5));
document.querySelector('#navZoomIn').addEventListener('click', () => zoomAround(.8, .5));
document.querySelector('#navMoveLeft').addEventListener('click', () => panChart(Math.max(1, Math.round(viewCount * .12))));
document.querySelector('#navMoveRight').addEventListener('click', () => panChart(-Math.max(1, Math.round(viewCount * .12))));
let historyRangeRequest = 0;
async function applyHistoryRange(label) {
  const request = ++historyRangeRequest;
  stopPanInertia();
  const token = chartBoot.sessionToken, unit = activeTimeframeUnit;
  const end = bars[replayIndex].date.slice(0,10);
  const start = new Date(end + 'T00:00:00Z');
  if (label === '默认') return resetChartView();
  if (label === 'YTD') start.setUTCMonth(0,1);
  else if (label.endsWith('天')) start.setUTCDate(start.getUTCDate()-parseInt(label)+1);
  else if (label !== '全部') {
    const day = start.getUTCDate();
    start.setUTCDate(1);
    start.setUTCMonth(start.getUTCMonth()-parseInt(label)*(label.endsWith('年')?12:1));
    const last = new Date(Date.UTC(start.getUTCFullYear(),start.getUTCMonth()+1,0));
    start.setUTCDate(Math.min(day,last.getUTCDate()));
  }
  const cutoff = label === '全部' ? '' : start.toISOString().slice(0,10);
  const plot = canvas._view;
  const capacity = Math.max(18,Math.floor((plot.width-plot.left-plot.right)/1.25)-DEFAULT_RIGHT_MARGIN_BARS);
  while (!replayActive && bars[0].date.slice(0,10)>cutoff && bars.length<capacity) {
    const before = bars[0].date;
    await loadOlderHistoryNearEdge(cutoff || '0001-01-01');
    if (request !== historyRangeRequest || token !== chartBoot.sessionToken ||
        activeTimeframeUnit !== unit || replayActive || closingWorkspace) return;
    if (before === bars[0].date) break;
  }
  const first = bars.findIndex(row=>row.date.slice(0,10)>=cutoff);
  const requested = replayIndex+1-Math.max(0,first);
  RIGHT_MARGIN_BARS = DEFAULT_RIGHT_MARGIN_BARS;
  viewCount = Math.min(replayIndex+1,capacity,Math.max(1,requested));
  viewOffset = priceCenterOffset = 0;
  priceZoom = 1;
  renderWorkspace(); saveViewState();
  const limited = requested>capacity ? ' · 格宽受限，请放大图格' :
    cutoff && bars[0].date.slice(0,10)>cutoff ? ' · 仅显示可用历史' : '';
  showToast(`${label} · ${bars[replayIndex+1-viewCount].date} 至 ${end}${limited}`);
}

document.querySelectorAll('.rangebar nav button').forEach(button =>
  button.addEventListener('click',()=>applyHistoryRange(button.textContent)));

document.querySelector('#navReset').addEventListener('click', resetChartView);

canvas.addEventListener('dblclick', event => {
  const point = eventPoint(event);
  const view = canvas._view;
  const studyPane=globalThis.aplusTechnicalPanes?.at(view,point.y);
  if (studyPane) { openTechnicalStudySettings(studyPane.id);return; }
  if (isManualPattern(activeDrawingTool) || finishPath(point)) return;
  if (point.x > view.width - view.right) {
    priceZoom = 1; priceCenterOffset = 0; renderWorkspace();saveViewState();showToast('价格轴已恢复自动刻度'); return;
  }
  if(point.y>view.height-view.bottom){RIGHT_MARGIN_BARS=DEFAULT_RIGHT_MARGIN_BARS;viewCount=Math.min(DEFAULT_VISIBLE_BARS,replayIndex+1);viewOffset=0;renderWorkspace();saveViewState();return;}
  const id = hitObject(point.x, point.y);
  if (id === 'strategy-evidence') { showToast('策略证据为只读'); return; }
  if (id) { selectObject(id, point.x, point.y); openObjectSettings(); }
});

document.querySelectorAll('.tool[data-tool], [data-favorite]').forEach(button => {
  button.addEventListener('click', () => startTool(button.dataset.favorite || button.dataset.tool, button));
});

const favoriteToolbar = document.querySelector('#favoriteTools');
const savedToolbar = loadPrototypeState().toolbar;
let favoriteToolbarMoved=Boolean(savedToolbar?.userMoved ?? savedToolbar?.left);
if (savedToolbar?.left) { favoriteToolbar.style.left = savedToolbar.left; favoriteToolbar.style.top = savedToolbar.top; }
document.querySelector('#favoriteDragHandle').addEventListener('pointerdown', event => {
  event.preventDefault(); event.stopPropagation();
  favoriteToolbarMoved=true;
  const toolbarRect = favoriteToolbar.getBoundingClientRect();
  const wrapRect = wrap.getBoundingClientRect();
  const start = { x: event.clientX, y: event.clientY, left: toolbarRect.left - wrapRect.left, top: toolbarRect.top - wrapRect.top };
  const move = moveEvent => {
    favoriteToolbar.style.left = `${clamp(start.left + moveEvent.clientX - start.x, 4, wrap.clientWidth - favoriteToolbar.offsetWidth - 4)}px`;
    favoriteToolbar.style.top = `${clamp(start.top + moveEvent.clientY - start.y, 4, wrap.clientHeight - favoriteToolbar.offsetHeight - 43)}px`;
  };
  const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); savePrototypeState(); showToast('收藏工具栏位置已保存'); };
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', up, { once: true });
});

const selectedToolbar = document.querySelector('#selectedObject');
document.querySelector('#selectedDragHandle').addEventListener('pointerdown', event => {
  event.preventDefault(); event.stopPropagation();
  selectedToolbarMoved=true;
  const toolbarRect=selectedToolbar.getBoundingClientRect(),wrapRect=wrap.getBoundingClientRect();
  const start={x:event.clientX,y:event.clientY,left:toolbarRect.left-wrapRect.left,top:toolbarRect.top-wrapRect.top};
  const move=moveEvent=>{
    selectedToolbar.style.left=`${clamp(start.left+moveEvent.clientX-start.x,4,Math.max(4,wrap.clientWidth-selectedToolbar.offsetWidth-4))}px`;
    selectedToolbar.style.top=`${clamp(start.top+moveEvent.clientY-start.y,4,Math.max(4,wrap.clientHeight-selectedToolbar.offsetHeight-43))}px`;
  };
  const up=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);};
  window.addEventListener('pointermove',move);window.addEventListener('pointerup',up,{once:true});
});
document.querySelector('#selectedDragHandle').addEventListener('click',event=>event.stopPropagation());

function openWorkspaceModal(id) {
  document.querySelectorAll('.modal').forEach(modal => modal.classList.remove('show'));
  const modal=document.querySelector(`#${id}`);
  modal.style.position='';modal.style.left='';modal.style.top='';
  modal.classList.add('show');
  document.querySelector('#modalBackdrop').classList.add('show');
}
function closeWorkspaceModal() { document.querySelector('#modalBackdrop').classList.remove('show'); }

const goToDateModal = document.querySelector('#goToDateModal');
const goToDateInput = document.querySelector('#goToDateInput');
const goToTimeInput = document.querySelector('#goToTimeInput');
const goToDateStatus = document.querySelector('#goToDateStatus');
const confirmGoToDate = document.querySelector('#confirmGoToDate');
let datePickerGeneration = 0;

function openGoToDate() {
  datePickerGeneration++;
  goToDateStatus.textContent = '';
  const stamp = replayActive && replayCutoffDate ? replayCutoffDate : bars[replayIndex].date;
  goToDateInput.value = stamp.slice(0, 10);
  document.querySelector('#goToTimeField').hidden = !/^m\d+$/.test(activeTimeframeUnit);
  goToTimeInput.value = '';
  openWorkspaceModal('goToDateModal');
  goToDateInput.focus();
}

async function jumpToChartDate() {
  const date = goToDateInput.value;
  const stamp = new Date(`${date}T00:00:00Z`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(stamp.getTime()) ||
      stamp.toISOString().slice(0, 10) !== date) {
    goToDateStatus.textContent = '请输入有效日期';
    return;
  }
  const unit = activeTimeframeUnit;
  const time = /^m\d+$/.test(unit) ? goToTimeInput.value : '';
  const target = time ? `${date} ${time}` : date;
  const last = replayActive && replayCutoffDate ? replayCutoffDate : bars[replayIndex].date;
  if (target > last.slice(0, time && last.length >= 16 ? 16 : 10).replace('T', ' ')) {
    goToDateStatus.textContent = '该时间晚于当前可见行情';
    return;
  }
  const generation = datePickerGeneration;
  const stillOpen = () => generation === datePickerGeneration && goToDateModal.classList.contains('show') &&
    document.querySelector('#modalBackdrop').classList.contains('show');
  confirmGoToDate.disabled = true;
  try {
    const firstStamp = () => bars[0].date.slice(0, time ? 16 : 10).replace('T', ' ');
    if (!replayActive && target < firstStamp()) {
      goToDateStatus.textContent = '正在查找早期K线…';
      while (target < firstStamp()) {
        const before = bars[0].date;
        await loadOlderHistoryNearEdge(target);
        if (!stillOpen() || activeTimeframeUnit !== unit || closingWorkspace) return;
        if (bars[0].date === before) break;
      }
    }
    const periodIndex = ['weekly', 'monthly'].includes(unit) ? chartCoordinates.indexForDate(bars, date, unit) : -1;
    if (periodIndex > replayIndex || (periodIndex < 0 && target < firstStamp())) {
      goToDateStatus.textContent = `当前周期最早可用行情为 ${bars[0].date.slice(0, /^m\d+$/.test(unit) ? 16 : 10).replace('T', ' ')}`;
      return;
    }
    // Use the first bar of the requested session, or the next available session.
    let low = 0, high = replayIndex;
    while (low < high) {
      const middle = (low + high) >>> 1;
      if (bars[middle].date.slice(0, time ? 16 : 10).replace('T', ' ') < target) low = middle + 1;
      else high = middle;
    }
    const index = periodIndex >= 0 ? periodIndex : low;
    const limits = panLimits();
    viewOffset = clamp(replayIndex + 1 - viewCount - index + Math.floor(viewCount / 2), limits.min, limits.max);
    priceCenterOffset = 0;
    flushWorkspaceRender('all');
    saveViewState();
    closeWorkspaceModal();
    showToast(`已跳转至 ${bars[index].date.slice(0, /^m\d+$/.test(unit) ? 16 : 10).replace('T', ' ')} 附近`);
  } finally {
    confirmGoToDate.disabled = false;
  }
}

document.querySelector('#goToDate').addEventListener('click', openGoToDate);
confirmGoToDate.addEventListener('click', jumpToChartDate);
goToDateModal.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.isComposing) {
    event.preventDefault();
    confirmGoToDate.click();
  }
});

function fitWorkspaceModal(modal) {
  if(modal.style.position!=='fixed')return;
  const rect=modal.getBoundingClientRect();
  modal.style.left=`${clamp(rect.left,4,Math.max(4,innerWidth-rect.width-4))}px`;
  modal.style.top=`${clamp(rect.top,4,Math.max(4,innerHeight-rect.height-4))}px`;
}
document.querySelectorAll('.modal > header').forEach(header=>header.addEventListener('pointerdown',event=>{
  if(event.button!==0||event.target.closest('button,input,select'))return;
  const modal=header.closest('.modal'),rect=modal.getBoundingClientRect(),x=event.clientX,y=event.clientY;
  event.preventDefault();header.setPointerCapture(event.pointerId);
  modal.style.position='fixed';modal.style.left=`${rect.left}px`;modal.style.top=`${rect.top}px`;
  const move=e=>{modal.style.left=`${rect.left+e.clientX-x}px`;modal.style.top=`${rect.top+e.clientY-y}px`;fitWorkspaceModal(modal);};
  const end=()=>{header.removeEventListener('pointermove',move);header.removeEventListener('pointerup',end);header.removeEventListener('pointercancel',end);};
  header.addEventListener('pointermove',move);header.addEventListener('pointerup',end);header.addEventListener('pointercancel',end);
}));
document.querySelector('#drawingTextHint')?.addEventListener('click',event=>{
  selectedId=event.currentTarget.dataset.objectId;lastObjectTab='text';openObjectSettings();
  event.currentTarget.hidden=true;document.querySelector('#drawingTextSettings textarea')?.focus();
});
document.querySelector('#drawingTextHint')?.addEventListener('mouseleave',event=>{
  if(event.relatedTarget!==canvas)event.currentTarget.hidden=true;
});
const cursorMenu=document.createElement('div');cursorMenu.className='chart-context-menu cursor-menu';cursorMenu.id='cursorMenu';
cursorMenu.setAttribute('role','menu');
for(const [mode,label,glyph] of [['cross','十字线','i-cross'],['dot','圆点','i-dot'],['arrow','箭头','i-pointer'],['highlight','荧光笔','i-highlight'],['eraser','橡皮擦','i-eraser']]){
  const choice=document.createElement('button');choice.type='button';choice.setAttribute('role','menuitemradio');choice.dataset.cursorMode=mode;
  choice.innerHTML=`<svg><use href="#${glyph}"/></svg><span>${label}</span>`;
  choice.onclick=()=>{exitDrawingMode();setChartCursor(mode);cursorMenu.classList.remove('show');};cursorMenu.append(choice);
}
const floatingDataToggle = document.createElement('button');
floatingDataToggle.type = 'button';
floatingDataToggle.setAttribute('role', 'menuitemcheckbox');
floatingDataToggle.textContent = '浮动数据窗口';
floatingDataToggle.onclick = () => {
  window.aplusChartDataWindow.setFloating(indicatorSettings.floating_data_window === false);
  cursorMenu.classList.remove('show');
};
cursorMenu.append(floatingDataToggle);
document.body.append(cursorMenu);
const cursorMenuButton=document.querySelector('#cursorMenuButton');
cursorMenuButton?.addEventListener('click',()=>{
  const rect=cursorMenuButton.getBoundingClientRect();cursorMenu.classList.toggle('show');
  cursorMenu.style.left=`${Math.min(rect.right+4,innerWidth-180)}px`;
  cursorMenu.style.top=`${Math.max(0, Math.min(rect.top, innerHeight - cursorMenu.offsetHeight - 4))}px`;
  floatingDataToggle.setAttribute('aria-checked', String(indicatorSettings.floating_data_window !== false));
  cursorMenu.querySelectorAll('[data-cursor-mode]').forEach(button=>button.setAttribute('aria-checked',String(button.dataset.cursorMode===cursorMode)));
});
document.addEventListener('pointerdown',event=>{if(!cursorMenu.contains(event.target)&&event.target!==cursorMenuButton&&!cursorMenuButton?.contains(event.target))cursorMenu.classList.remove('show');});
window.addEventListener('resize',()=>document.querySelectorAll('.modal.show').forEach(fitWorkspaceModal));

function commonLineSettings(object, label = '线条', endpoints = '') {
  return `<div class="setting-row line-setting-row"><span>${object.type==='ray'?'线形图':label}</span><span class="stroke-preview-button" data-stroke-preview="line"><i class="stroke-preview-color" style="background:${object.color||'#2962ff'}"></i><i class="stroke-preview-line" style="border-top-width:${object.width||1}px;border-top-style:${object.dash||'solid'}"></i><input type="color" data-setting="color" data-stroke-width="width" data-stroke-dash="dash" value="${object.color||'#2962ff'}" aria-label="${object.type==='ray'?'射线':label}颜色、粗细和线型"></span>${endpoints}</div>`;
}

function paletteSettings(object) {
  return `<div class="setting-row"><span>颜色</span><input type="color" data-setting="color" value="${object.color||'#2962ff'}" aria-label="选择完整色板"></div>`;
}

function commitObjectSetting(object, key, value) {
  rememberObjects(); object[key] = value; savePrototypeState(); renderWorkspace('overlay');
}

function refreshFibStylePreviews(object) {
  const host = document.querySelector('#toolSpecificSettings');
  host.querySelectorAll('[data-fib-level-color]').forEach(input => {
    input.value = object.fibUseOneColor ? object.fibSingleColor || object.color : object.fibLevels[Number(input.dataset.fibLevelColor)].color;
  });
  host.querySelectorAll('[data-stroke-preview]').forEach(button => {
    const trend = button.dataset.strokePreview === 'trend';
    const line = button.querySelector('.stroke-preview-line');
    if(button.dataset.strokePreview==='background'){
      const enabled=['rectangle','channel'].includes(object.type)?object.fill!==false:object.fill===true;
      button.classList.toggle('disabled',!enabled);button.querySelector('input').disabled=!enabled;
      button.querySelector('.stroke-preview-color').style.background=object.backgroundColor||object.color;return;
    }
    if(button.dataset.strokePreview==='middle'){
      const enabled=Boolean(object.showMiddle);
      button.classList.toggle('disabled',!enabled);button.querySelector('input').disabled=!enabled;
      line.style.borderTopWidth=(object.middleWidth||1)+'px';line.style.borderTopStyle=object.middleDash||'dashed';
      button.querySelector('.stroke-preview-color').style.background=object.middleColor||object.color;return;
    }
    if(button.dataset.strokePreview==='channel'){
      const level=object.channelLevels[Number(button.closest('[data-channel-index]').dataset.channelIndex)];
      line.style.borderTopWidth=(level.width||object.width||1)+'px';line.style.borderTopStyle=level.dash||object.dash||'solid';
      button.querySelector('.stroke-preview-color').style.background=level.color||object.color;return;
    }
    if(button.dataset.strokePreview==='line'){
      line.style.borderTopWidth=(object.width||1)+'px';line.style.borderTopStyle=object.dash||'solid';
      button.querySelector('.stroke-preview-color').style.background=object.color;return;
    }
    line.style.borderTopWidth = (object[trend ? 'fibTrendWidth' : 'fibHorizontalWidth'] || object.width || 1) + 'px';
    line.style.borderTopStyle = object[trend ? 'fibTrendDash' : 'fibHorizontalDash'] || (trend ? 'dashed' : object.dash || 'solid');
    if(button.dataset.fibStroke==='fibHorizontalWidth')line.style.borderTopStyle='solid';
    if(button.dataset.fibStroke==='fibHorizontalDash')line.style.borderTopWidth='1px';
    if (trend) {
      button.classList.toggle('disabled', !object.fibTrendLine);
      button.querySelector('input').disabled = !object.fibTrendLine;
      button.querySelector('.stroke-preview-color').style.background = object.color;
    }
  });
}

function renderFibSettings(object) {
  ensureFibSettings(object);
  const host = document.querySelector('#toolSpecificSettings');
  const levels = object.fibLevels.map((level, index) => `
    <label class="fib-level-cell ${level.enabled ? '' : 'disabled'}">
      <input type="checkbox" data-fib-level-enabled="${index}" ${level.enabled ? 'checked' : ''} aria-label="启用 ${level.value} 水平位">
      <input type="number" step="any" data-fib-level-value="${index}" value="${level.value}" ${level.enabled ? '' : 'disabled'} aria-label="水平位 ${level.value}">
      <input type="color" data-fib-level-color="${index}" value="${object.fibUseOneColor ? object.fibSingleColor || object.color : level.color}" ${level.enabled ? '' : 'disabled'} aria-label="水平位 ${level.value} 颜色">
    </label>`).join('');
  host.innerHTML = `<div class="fib-setting-stack">
    <div class="fib-setting-row"><label><input type="checkbox" data-fib-setting="fibTrendLine" ${object.fibTrendLine ? 'checked' : ''}>趋势线</label><span class="stroke-preview-button" data-stroke-preview="trend"><i class="stroke-preview-color"></i><i class="stroke-preview-line"></i><input type="color" data-fib-setting="color" data-stroke-width="fibTrendWidth" data-stroke-dash="fibTrendDash" value="${object.color || '#4caf50'}" aria-label="趋势线颜色、粗细和线型"></span></div>
    <div class="fib-setting-row"><b>水平线</b><button type="button" class="stroke-preview-button" data-stroke-preview="horizontal" data-fib-stroke="fibHorizontalWidth" aria-label="水平线粗细"><i class="stroke-preview-line"></i></button><button type="button" class="stroke-preview-button stroke-dash-button" data-stroke-preview="horizontal" data-fib-stroke="fibHorizontalDash" aria-label="水平线线型"><i class="stroke-preview-line"></i></button></div>
    <div class="fib-setting-row"><b>延伸</b><select class="fib-wide-select" data-fib-setting="fibExtend" aria-label="延伸方式"><option value="none">不要扩大</option><option value="left">向左延伸</option><option value="right">向右延伸</option><option value="both">双向延伸</option></select></div>
    <div class="fib-level-grid">${levels}</div>
    <div class="fib-setting-row"><b>使用一种颜色</b><input type="color" data-fib-setting="fibSingleColor" value="${object.fibSingleColor || object.color || '#4caf50'}" aria-label="斐波那契单一颜色"></div>
    <div class="fib-setting-row"><label><input type="checkbox" data-fib-setting="fibBackground" ${object.fibBackground ? 'checked' : ''}>背景</label><input type="range" min="0" max="100" data-fib-setting="fibBackgroundAlpha" value="${Math.round((object.fibBackgroundAlpha ?? .12) * 100)}" aria-label="背景透明度"><span>${Math.round((object.fibBackgroundAlpha ?? .12) * 100)}%</span></div>
    <div class="fib-setting-row compact"><label><input type="checkbox" data-fib-setting="fibReverse" ${object.fibReverse ? 'checked' : ''}>反手</label></div>
    <div class="fib-setting-row compact"><label><input type="checkbox" data-fib-setting="fibShowPrices" ${object.fibShowPrices === false ? '' : 'checked'}>价格</label></div>
    <div class="fib-setting-row"><label><input type="checkbox" data-fib-setting="fibShowLevels" ${object.fibShowLevels === false ? '' : 'checked'}>水平位</label><select data-fib-setting="fibLevelFormat" aria-label="水平位格式"><option value="value">数值</option><option value="percent">百分比</option></select></div>
    <div class="fib-setting-row"><b>标签</b><select data-fib-setting="fibLabelHorizontal" aria-label="标签水平位置"><option value="left">左</option><option value="center">中心</option><option value="right">右</option></select><select data-fib-setting="fibLabelVertical" aria-label="标签垂直位置"><option value="top">顶部</option><option value="middle">中间</option><option value="bottom">底部</option></select></div>
    <div class="fib-setting-row"><label><input type="checkbox" data-fib-setting="fibText" ${object.fibText === false ? '' : 'checked'}>文本</label><select data-fib-setting="fibTextHorizontal" aria-label="文本水平位置"><option value="left">左</option><option value="center">中心</option><option value="right">右</option></select><select data-fib-setting="fibTextVertical" aria-label="文本垂直位置"><option value="top">顶部</option><option value="middle">中间</option><option value="bottom">底部</option></select></div>
    <div class="fib-setting-row"><b>字体大小</b><select data-fib-setting="fibFontSize" aria-label="字体大小"><option value="10">10</option><option value="11">11</option><option value="12">12</option><option value="14">14</option><option value="16">16</option></select></div>
    <div class="fib-setting-row compact"><label title="仅在对数价格轴可用"><input type="checkbox" data-fib-setting="fibLog" ${object.fibLog ? 'checked' : ''} ${canvas._view?.logarithmic ? '' : 'disabled'}>基于对数坐标的Fib水平</label></div>
  </div>`;
  ['fibTrendDash', 'fibTrendWidth', 'fibHorizontalWidth', 'fibHorizontalDash', 'fibExtend', 'fibLevelFormat', 'fibLabelHorizontal', 'fibLabelVertical', 'fibTextHorizontal', 'fibTextVertical', 'fibFontSize'].forEach(key => {
    const control = host.querySelector(`[data-fib-setting="${key}"]`);
    if (control) control.value = String(object[key] ?? ({ fibTrendDash: 'dashed', fibTrendWidth: object.width || 1, fibHorizontalWidth: object.width || 1, fibHorizontalDash: object.dash || 'solid' }[key] || ''));
  });
  refreshFibStylePreviews(object);
  host.querySelectorAll('[data-fib-stroke]').forEach(button => {
    button.onclick = () => window.openChartStrokePicker(object, button.dataset.fibStroke, button);
  });
  host.querySelectorAll('[data-fib-level-enabled]').forEach(control => control.addEventListener('change', () => {
    const index = Number(control.dataset.fibLevelEnabled); rememberObjects(); object.fibLevels[index].enabled = control.checked;
    savePrototypeState(); renderFibSettings(object); renderWorkspace('overlay');
  }));
  host.querySelectorAll('[data-fib-level-value]').forEach(control => control.addEventListener('input', () => {
    const index = Number(control.dataset.fibLevelValue); commitObjectSetting(object.fibLevels[index], 'value', Number(control.value));
  }));
  host.querySelectorAll('[data-fib-level-color]').forEach(control => control.addEventListener('change', () => {
    const index = Number(control.dataset.fibLevelColor); rememberObjects();materializeFibUniformColor(object);object.fibLevels[index].color = control.value; refreshFibStylePreviews(object);savePrototypeState(); renderWorkspace('overlay');
  }));
  host.querySelectorAll('[data-fib-setting]').forEach(control => control.addEventListener('change', () => {
    const key = control.dataset.fibSetting;
    let value = control.type === 'checkbox' ? control.checked : control.value;
    if (key === 'fibHorizontalWidth' || key === 'fibTrendWidth' || key === 'fibFontSize') value = Number(value);
    if (key === 'fibBackgroundAlpha') value = Number(value) / 100;
    if (key === 'fibSingleColor') {
      rememberObjects();assignFibUniformColor(object, value);savePrototypeState();renderWorkspace('overlay');
    } else commitObjectSetting(object, key, value);
    refreshFibStylePreviews(object);
    if (key === 'color') document.querySelector('.color-swatch').style.background = value;
  }));
}

function renderToolSpecificSettings(object) {
  if(object.type==='fib'){renderFibSettings(object);return;}
  if(['long','short'].includes(object.type)){renderPositionStyle(object);return;}
  if(object.type==='trend'||(object.type==='arrow'&&!object.arrow_marker_version)){renderTrendSettings(object);return;}
  if(object.type==='pitchfork'){globalThis.AplusPitchfork?.style(object,document.querySelector('#toolSpecificSettings'));return;}
  if(globalThis.AplusFibChannelFan?.isTool(object.type)){globalThis.AplusFibChannelFan.style(object,document.querySelector('#toolSpecificSettings'));return;}
  if(object.type==='channel'){renderChannelSettings(object);return;}
  const host=document.querySelector('#toolSpecificSettings');
  if (['fixedVolumeProfile','anchoredVolumeProfile'].includes(object.type)) {
    const rows = Math.min(96,Math.max(8,Math.round(Number(object.profileRows)) || 24));
    const area = Math.min(100,Math.max(1,Math.round(Number(object.profileArea)) || 70));
    host.innerHTML = `<div class="tool-setting-stack">${commonLineSettings(object,'参考价位')}
      <label>价位分箱数 <input type="number" min="8" max="96" step="1" data-profile-number="profileRows" value="${rows}"></label>
      <label>价值区目标比例（%） <input type="number" min="1" max="100" step="1" data-profile-number="profileArea" value="${area}"></label>
      <label><input type="checkbox" data-setting="profileShowLevels" ${object.profileShowLevels!==false?'checked':''}>显示 POC、VAH 和 VAL</label>
      <p class="notice">按 K 线高低区间估算分布，按 K 线涨跌方向分色。</p></div>`;
    bindDrawingStyle(host,object);
    host.querySelectorAll('[data-profile-number]').forEach(input=>input.addEventListener('change',()=>{
      const value = Number(input.value), key = input.dataset.profileNumber;
      if (!Number.isInteger(value) || value < Number(input.min) || value > Number(input.max)) {
        input.value = key === 'profileRows' ? rows : area;
        return;
      }
      commitObjectSetting(object,key,value);
    }));
    return;
  }
  const marker=['up','down','text'].includes(object.type)||Boolean(object.arrow_marker_version);
  let extra='';
  if(object.type==='rectangle'||(object.type==='path'&&!object.path_version))extra=`
    <div class="setting-row"><label><input type="checkbox" data-setting="fill" ${object.fill===true||(object.type==='rectangle'&&object.fill!==false)?'checked':''}>背景</label><span class="stroke-preview-button fill-preview-button" data-stroke-preview="background"><i class="stroke-preview-color" style="background:${object.backgroundColor||object.color}"></i><input type="color" data-setting="backgroundColor" value="${object.backgroundColor||object.color}" aria-label="背景颜色和不透明度"></span></div>`;
  if(object.type==='rectangle')extra+=`
    <div class="setting-row"><label><input type="checkbox" data-setting="showMiddle" ${object.showMiddle?'checked':''}>中线</label><span class="stroke-preview-button" data-stroke-preview="middle"><i class="stroke-preview-color" style="background:${object.middleColor||object.color}"></i><i class="stroke-preview-line" style="border-top-width:${object.middleWidth||1}px;border-top-style:${object.middleDash||'dashed'}"></i><input type="color" data-setting="middleColor" data-stroke-width="middleWidth" data-stroke-dash="middleDash" value="${object.middleColor||object.color}" aria-label="中线颜色、粗细和线型"></span></div>`;
  if(object.type==='crossLine')extra=[
    ['crossLineShowPrice','价格标签'],['crossLineShowTime','日期／时间标签']
  ].map(([key,label])=>'<label><input type="checkbox" data-setting="'+key+'" '+(object[key]===false?'':'checked')+'>'+label+'</label>').join('');
  if(['ray','horizontal'].includes(object.type))extra='<label><input type="checkbox" data-setting="showPrice" '+(object.showPrice===false?'':'checked')+'>价格标签</label>';
  if(object.type==='path')extra+=`${!object.path_version?`<label><input type="checkbox" data-setting="closed" ${object.closed?'checked':''}>兼容封闭图形</label>`:''}
    <div class="setting-row"><span>起点／终点</span>${['startStyle','endStyle'].map(key=>`<select data-setting="${key}" aria-label="${key==='startStyle'?'起点':'终点'}样式">${[['none','普通'],['arrow','箭头']].map(([value,label])=>`<option value="${value}" ${(object[key]||(key==='endStyle'&&object.path_version?'arrow':'none'))===value?'selected':''}>${label}</option>`).join('')}</select>`).join('')}</div>
    <p class="notice">路径 · ${object.points?.length||2} 个转折点，可逐点拖动；双击或 Esc 结束绘制。</p>`;
  if(object.path_pattern==='xabcd')extra='<label><input type="checkbox" data-setting="showRatios" '+(object.showRatios===false?'':'checked')+'>显示价格波段比例</label><p class="notice">可拖动 X、A、B、C、D 五个锚点，或拖动线段整体移动。比例只反映标绘价差，不是交易信号。</p>';
  if(object.path_pattern==='abcd')extra='<label><input type="checkbox" data-setting="showRatios" '+(object.showRatios===false?'':'checked')+'>显示价格和历时比例</label><p class="notice">历时比按原始锚点的日历时间计算，包含休市；不自动判定 AB=CD 或谐波信号。</p>';
  if(object.path_pattern==='headShoulders')extra='<label><input type="checkbox" data-setting="showNeckline" '+(object.showNeckline===false?'':'checked')+'>显示两颈点之间的颈线</label><p class="notice">正／反向头部须超出两个肩部。颈线只连接已标点，不自动识别突破或预测价格。</p>';
  if(object.type==='ruler')extra='<label><input type="checkbox" data-setting="showLabel" '+(object.showLabel===false?'':'checked')+'>价格、涨跌幅和K线数</label>';
  if(['dateRange','datePriceRange'].includes(object.type))extra=`
    <label><input type="checkbox" data-setting="fill" ${object.fill===false?'':'checked'}>背景</label>
    <label><input type="checkbox" data-setting="showLabel" ${object.showLabel===false?'':'checked'}>显示测量数据</label>
    <label><input type="checkbox" data-setting="rangeVolume" ${object.rangeVolume===false?'':'checked'}>显示可核验区间量</label>`;
  if(object.type==='anchoredVwap')extra=`
    <label>带宽模式<select data-setting="vwapBandMode"><option value="deviation">成交量加权标准差</option><option value="percentage">百分比</option></select></label>
    ${drawingVwapBands(object).map((value,index)=>`<label>带宽 ${index+1}
      <input type="number" data-vwap-band="${index}" min="0" max="100" step="any" value="${value}"></label>`).join('')}
    <p class="notice">带宽为 0 时隐藏。</p>`;
  if(object.type==='text')extra=`<textarea data-setting="text" aria-label="笔记内容">${escapeChartHtml(object.text||'')}</textarea>`;
  const extensionLabel=()=>object.extendLeft?(object.extendRight?'双向延伸':'向左延伸'):object.extendRight?'向右延伸':'不要扩大';
  const extension=object.type==='rectangle'?`<div class="setting-row"><span>延伸</span><details class="position-stats rectangle-extend"><summary><span data-extension-label>${extensionLabel()}</span><span>⌄</span></summary><div class="stats-menu">
    <label><input type="checkbox" data-setting="extendLeft" ${object.extendLeft?'checked':''}>向左延伸</label>
    <label><input type="checkbox" data-setting="extendRight" ${object.extendRight?'checked':''}>向右延伸</label>
    </div></details></div>`:'';
  host.innerHTML=`<div class="tool-setting-stack">${extension}${marker?paletteSettings(object):commonLineSettings(object,object.type==='rectangle'?'边框':'线条')}${extra}</div>`;
  bindDrawingStyle(host,object);
  host.querySelectorAll('[data-vwap-band]').forEach(field=>field.addEventListener('change',()=>{
    const values = drawingVwapBands(object);
    const index = Number(field.dataset.vwapBand);
    const value = Number(field.value);
    if (!field.value || !field.reportValidity()) {
      field.value = values[index];
      showToast('带宽须在 0 至 100 之间');
      return;
    }
    values[index] = value;
    commitObjectSetting(object,'vwapBands',values);
  }));
  refreshFibStylePreviews(object);
  host.querySelectorAll('.rectangle-extend input').forEach(control=>control.addEventListener('change',()=>{
    host.querySelector('[data-extension-label]').textContent=extensionLabel();
  }));
}

function renderCoordinateSettings(object) {
  const host = document.querySelector('#coordinateSettings');
  if(object.type==='pitchfork'){globalThis.AplusPitchfork?.coordinates(object,host);return;}
  if (['fixedVolumeProfile','anchoredVolumeProfile'].includes(object.type)) {
    const keys = object.type === 'fixedVolumeProfile' ? ['a','b'] : ['a'];
    host.innerHTML = keys.map((key,i)=>{
      const point = object[key];
      const index = point.date ? chartCoordinates.indexForDate(bars,point.date,activeTimeframeUnit) : point.index;
      return `<label>锚点 ${i+1} K 线序号 <input type="number" min="1" max="${replayIndex+1}"
        step="1" value="${index >= 0 ? index+1 : ''}" data-profile-anchor="${key}"></label>`;
    }).join('');
    host.querySelectorAll('[data-profile-anchor]').forEach(input=>input.addEventListener('change',()=>{
      const index = Number(input.value) - 1;
      if (!Number.isInteger(index) || index < 0 || index > replayIndex || !bars[index]) {
        showToast('请选择已经加载的 K 线作为锚点');
        return;
      }
      rememberObjects();
      object[input.dataset.profileAnchor] = {index,value:bars[index].close,date:bars[index].date};
      if (keys.length === 1) object.b = object.a;
      savePrototypeState();renderWorkspace('overlay');
    }));
    return;
  }
  if (object.type === 'anchoredVwap') {
    const date = object.a.date;
    const index = date ? chartCoordinates.indexForDate(bars,date,activeTimeframeUnit) : object.a.index;
    host.innerHTML = `<label>锚点 K 线序号 <input type="number" min="1" max="${replayIndex+1}" step="1" value="${index >= 0 ? index+1 : ''}"></label>`;
    host.querySelector('input').addEventListener('change',event=>{
      const index = Number(event.target.value) - 1;
      if (!Number.isInteger(index) || index < 0 || index > replayIndex || !bars[index]) {
        showToast('请选择已经加载的 K 线作为锚点');
        return;
      }
      rememberObjects();
      object.a = object.b = {index,value:bars[index].close,date:bars[index].date};
      savePrototypeState();renderWorkspace('overlay');
    });
    return;
  }
  const points = object.type==='path' && object.points?.length
    ? object.points.map((point,index)=>({key:`point:${index}`,point}))
    : [{key:'a',point:object.a}, ...(!onePointTools.has(object.type)?[{key:'b',point:object.b||object.a}]:[]),
       ...(object.c?[{key:'c',point:object.c}]:[])];
  const dateOnly = object.type === 'dateRange';
  host.innerHTML = `<div class="coordinate-rows">${points.map(({key,point},index)=>`
    <div class="coordinate-row"><b>${patternTool(object)?window.AplusXabcd.labels(object.path_pattern)[index]:'#'+(index+1)}（${dateOnly?'K线':'价格，K线'}）</b>${dateOnly?'':`<input type="number" min="0.000001" step="any" data-coordinate-point="${key}" data-coordinate-field="value" value="${drawingPriceInput(point.value)}" aria-label="#${index+1} 价格">`}<input type="number" step="1" min="${dateOnly?1:chartCoordinates.bounds(bars,activeTimeframeUnit).min+1}" max="${dateOnly?replayIndex+1:chartCoordinates.bounds(bars,activeTimeframeUnit).max+1}" data-coordinate-point="${key}" data-coordinate-field="index" value="${Math.round(point.index)+1}" aria-label="#${index+1} K线"></div>`).join('')}
    ${['long','short'].includes(object.type)?`<label>止损价格<input id="positionStopPrice" type="number" min="0.000001" step="any" value="${object.stop}"></label>`:''}</div>`;
  host.querySelector('#positionStopPrice')?.addEventListener('change',event=>{
    const value=Number(event.target.value);if(!Number.isFinite(value)||value<=0){showToast('止损价格必须为正数');return;}
    rememberObjects();object.stop=value;savePrototypeState();renderWorkspace('overlay');
  });
  host.querySelectorAll('[data-coordinate-field]').forEach(control => control.addEventListener('change', () => {
    const value=Number(control.value);
    const limits=chartCoordinates.bounds(bars,activeTimeframeUnit);
    const isIndex=control.dataset.coordinateField==='index';
    if (dateOnly && (!Number.isInteger(value) || value < 1 || value > replayIndex+1 || !bars[value-1])) {
      showToast('请选择已经加载的 K 线作为锚点');
      return;
    }
    if(!Number.isFinite(value)||(isIndex?(!Number.isInteger(value)||value-1<limits.min||value-1>limits.max):value<=0)){
      showToast('请输入有效的价格或K线序号');return;
    }
    const pointKey = control.dataset.coordinatePoint;
    const point = pointKey.startsWith('point:') ? object.points[Number(pointKey.split(':')[1])] : object[pointKey];
    if(object.type==='crossLine'){
      const anchor=crossLinePoint({index:isIndex?value-1:point.index,value:isIndex?point.value:value});
      if(!anchor){control.value=isIndex?point.index+1:drawingPriceInput(point.value);showToast('请选择已加载的 K 线及有效价格');return;}
      if (anchor.index===point.index && anchor.value===point.value) return;
      if(anchor.index===point.index)anchor.date=point.date;
      rememberObjects();object.a=object.b=anchor;
      object.patternEditedAt=crossLineClock() || bars.at(-1).date;
      savePrototypeState();renderWorkspace('overlay');return;
    }
    if(patternTool(object)){
      const pattern=window.AplusXabcd,i=Number(pointKey.split(':')[1]),edited={...point};
      if(isIndex && value-1!==point.index){edited.index=value-1;edited.date=bars[value-1]?.date;}
      else if(!isIndex)edited.value=value;
      const points=object.points.map((p,j)=>i===j?edited:p);
      const cutoff=replayActive?replayCutoffDate || bars[replayIndex]?.date:null;
      if(!pattern.valid(points,true,object.path_pattern) || !pattern.known(points,bars,replayIndex,cutoff)){
        control.value=isIndex?point.index+1:drawingPriceInput(point.value);showToast(pattern.hintFor(object.path_pattern));return;
      }
      if(edited.index===point.index && edited.value===point.value)return;
      rememberObjects();object.points=points;object.a=points[0];object.b=points.at(-1);stampPatternEdit(object);
      savePrototypeState();renderWorkspace('overlay');return;
    }
    if(object.type==='channel'&&isIndex&&['a','b'].includes(pointKey)&&value-1===object[pointKey==='a'?'b':'a'].index){
      control.value=Math.round(point.index)+1;showToast('通道起点和终点需要位于不同K线');return;
    }
    rememberObjects();
    point[control.dataset.coordinateField] = control.dataset.coordinateField === 'index' ? value-1 : value;
    if (dateOnly) {
      point.value = bars[value-1].close;
      point.date = bars[value-1].date;
    } else if (isIndex) delete point.date;
    if(object.type==='path'){object.a=object.points[0];object.b=object.points.at(-1);}
    savePrototypeState(); renderWorkspace('overlay');
  }));
}

function renderVisibilitySettings(object) {
  const host = document.querySelector('#visibilitySettings');
  if(object.type==='pitchfork'){host.textContent='仅在原行情来源、原复权口径、锚点间隔未改变的已确认日线上显示。';return;}
  if (object.type !== 'fib') {
    object.visibility = object.visibility || {daily:true,weekly:true,monthly:true};
    host.innerHTML = `<p class="visibility-note">在所选周期中显示</p><div class="visibility-grid">${[['daily','日'],['weekly','周'],['monthly','月']].map(([unit,label])=>`<label><input data-visible-unit="${unit}" type="checkbox" ${object.visibility[unit]===false?'':'checked'}>${label}</label>`).join('')}</div><p class="notice">分钟周期待真实数据源接入</p>`;
    host.querySelectorAll('[data-visible-unit]').forEach(control=>control.addEventListener('change',()=>{
      rememberObjects();object.visibility[control.dataset.visibleUnit]=control.checked;savePrototypeState();renderWorkspace('overlay');
    }));
    return;
  }
  ensureFibSettings(object);
  const labels = { ticks: 'ticks', seconds: '秒', minutes: '分钟', hours: '小时', days: '日', weeks: '周', months: '个月', ranges: 'Ranges' };
  host.innerHTML = `<div class="fib-visibility-list">${Object.entries(labels).map(([key, label]) => {
    const setting = object.fibVisibility[key];
    const limit=fibVisibilityDefaults[key].max;
    const bounds = setting.min === undefined ? '' : `<input type="number" min="1" max="${setting.max}" data-fib-visibility-bound="min" value="${setting.min}" ${setting.enabled ? '' : 'disabled'} aria-label="${label}最小值"><span class="visibility-range-track"></span><input type="number" min="${setting.min}" max="${limit}" data-fib-visibility-bound="max" value="${setting.max}" ${setting.enabled ? '' : 'disabled'} aria-label="${label}最大值">`;
    return `<div class="fib-visibility-row" data-fib-visibility-key="${key}"><label><input type="checkbox" data-fib-visibility-enabled ${setting.enabled ? 'checked' : ''}>${label}</label>${bounds}</div>`;
  }).join('')}</div>`;
  host.querySelectorAll('[data-fib-visibility-key]').forEach(row => {
    const setting = object.fibVisibility[row.dataset.fibVisibilityKey];
    row.querySelector('[data-fib-visibility-enabled]').addEventListener('change', event => {
      rememberObjects(); setting.enabled = event.target.checked; savePrototypeState(); renderVisibilitySettings(object); renderWorkspace('overlay');
    });
    row.querySelectorAll('[data-fib-visibility-bound]').forEach(control => control.addEventListener('input', () => {
      const key=control.dataset.fibVisibilityBound,value=Number(control.value),limit=fibVisibilityDefaults[row.dataset.fibVisibilityKey].max;
      if(!control.value||!Number.isInteger(value)||value<1||value>limit||(key==='min'?value>setting.max:value<setting.min))return;
      rememberObjects(); setting[key] = value;savePrototypeState(); renderWorkspace('overlay');
    }));
  });
}

function openObjectSettings() {
  const fit=objectAtSelection();if(fit?.type==='regressionTrend'){globalThis.window?.AplusRegression?.settings(fit);return;}
  const object = objectAtSelection();
  if (!object) { showToast('先在图上单击一个人工标绘'); return; }
  if(object.fibTimeKind){globalThis.window?.AplusFibTime?.settings(object);return;}
  if(object.type==='priceNote'){window.AplusPriceNote?.settings(object);return;}
  objectSettingsSnapshot = structuredClone(object);
  userObjects.forEach(item=>chartCoordinates.capture(item,bars,activeTimeframeUnit));
  objectSettingsHistory = {objects:structuredClone(userObjects),dirty:false};
  document.querySelector('#objectModal').classList.toggle('fib-object-modal', object.type === 'fib');
  document.querySelector('#objectModal').dataset.toolType = object.type;
  document.querySelector('#objectModalTitle').textContent =
    object.name || toolNames[patternTool(object) ? object.path_pattern : object.fibExtension ? 'fibExtension' : object.type] || '图形设置';
  document.querySelector('#objectNameInput').hidden = true;
  document.querySelector('#objectModalTitle').hidden = false;
  configureDrawingTabs(object);
  renderToolSpecificSettings(object); renderCoordinateSettings(object); renderVisibilitySettings(object);
  // Opening settings may populate missing display defaults on legacy drawings.
  objectSettingsHistory.styleBefore = structuredClone(object);
  openWorkspaceModal('objectModal');
}

function closeObjectSettings(revert = false) {
  if(!revert && document.querySelector('#objectModal').contains(document.activeElement))document.activeElement.blur();
  if (!revert && objectSettingsSnapshot) {
    window.flushChartColorEditor?.();
    const current = userObjects.find(item => item.id === objectSettingsSnapshot.id);
    if (current && objectSettingsHistory?.dirty) {
      const {styleBefore, templateApplied} = objectSettingsHistory;
      window.AplusDrawingStyles.remember(current, styleBefore, {templateApplied});
    }
  }
  if (revert && objectSettingsSnapshot) {
    const index = userObjects.findIndex(item => item.id === objectSettingsSnapshot.id);
    if (index >= 0) userObjects[index] = structuredClone(objectSettingsSnapshot);
  }
  const history=objectSettingsHistory;objectSettingsSnapshot = null;objectSettingsHistory=null;
  if(!revert && history?.dirty){const finalObjects=userObjects;userObjects=history.objects;rememberObjects();userObjects=finalObjects;}
  closeWorkspaceModal(); savePrototypeState(); updateObjectTree(); renderWorkspace('overlay');
}

function deleteSelectedDrawing() {
  if (!selectedId) return;
  if(userObjects.some(o=>o.id===selectedId&&o.type==='crossLine'&&(o.locked||indicatorSettings.lock_drawings||
      (crossLineClock()&&!crossLineAvailable(o)))))return;
  if(userObjects.some(o=>o.id===selectedId&&o.type==='pitchfork'&&!globalThis.AplusPitchfork?.available(o)))return;
  if(userObjects.some(o=>o.id===selectedId&&o.type==='priceNote'&&(o.locked||indicatorSettings.lock_drawings||
      (window.AplusPriceNote?.hidden([o])||[]).length)))return;
  if (window.aplusWorkspaceConfirmDelete?.(userObjects.filter(item=>item.id===selectedId)) === false) return;
  rememberObjects();
  userObjects = userObjects.filter(item => item.id !== selectedId);
  selectedId = null; selected = false;
  document.querySelector('#selectedObject').classList.remove('visible');
  savePrototypeState(); updateObjectTree(); renderWorkspace('overlay'); showToast('图形已删除');
}
document.querySelectorAll('#objectTabs button').forEach(button => button.addEventListener('click', () => {
  lastObjectTab=button.dataset.tab;
  document.querySelectorAll('#objectTabs button').forEach(item => item.classList.toggle('active', item === button));
  document.querySelectorAll('.object-tab-panel').forEach(panel => panel.classList.toggle('active', panel.dataset.panel === button.dataset.tab));
}));

function updateObjectTree() {
  const tree = document.querySelector('.object-tree');
  const escaped = value => String(value).replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[character]);
  const studyRows=Object.entries(window.AplusTechnicalStudies?.definitions || {}).filter(([kind])=>
    indicatorSettings.technical_studies?.[kind]).map(([kind,definition])=>
    `<label data-technical-study="${kind}"><input type="checkbox" ${indicatorSettings.technical_studies[kind].enabled ? 'checked' : ''}><span class="tree-eye">◉</span><b>${escaped(definition.label)}</b><small>指标设置</small></label>`).join('');
  tree.innerHTML = `
    <label data-layer="strategy_visible"><input type="checkbox" ${indicatorSettings.strategy_visible !== false ? 'checked' : ''}><span class="tree-eye">◉</span><b>策略证据</b><small>只读</small></label>
    <label data-layer="ema"><input type="checkbox" ${indicatorSettings.ema ? 'checked' : ''}><span class="tree-eye">◉</span><b>EMA ${indicatorSettings.ema_length}</b><small>指标设置</small></label>
    ${studyRows}
    ${userObjects.filter(item=>(!patternTool(item) || manualPatternAvailable(item)) &&
      (item.type!=='crossLine' || !crossLineClock() || crossLineAvailable(item))).map(item => `<label data-object-id="${escaped(item.id)}" class="${item.id === selectedId ? 'selected' : ''}"><input type="checkbox" ${item.visible === false ? '' : 'checked'}><span class="tree-eye">${item.visible === false ? '○' : '◉'}</span><b>${escaped(item.name || toolNames[patternTool(item) ? item.path_pattern : item.fibExtension ? 'fibExtension' : item.type] || item.type)}</b><button data-object-lock title="${item.locked ? '解锁图形' : '锁定图形'}" aria-pressed="${Boolean(item.locked)}"><svg><use href="#i-lock"/></svg></button></label>`).join('')}
    ${chartAlerts.map(alert => `<div class="alert-tree-row" data-alert-id="${escaped(alert.id)}"><input type="checkbox" aria-label="启用提醒" ${alert.enabled === false ? '' : 'checked'}><button data-alert-edit title="编辑提醒">${escaped(alert.name)}</button><small>${({daily:'日',weekly:'周',monthly:'月'})[alert.timeframe] || escaped(alert.timeframe)} · ${(alert.events || []).length}次</small><button data-alert-delete title="删除提醒">×</button></div>`).join('')}`;
  globalThis.window?.AplusFibTime?.prune(tree);
  tree.querySelectorAll('[data-alert-id]').forEach(row => {
    row.querySelector('[data-alert-edit]').onclick = () => window.openAlertEditor(row.dataset.alertId);
    row.querySelector('input').onchange = async event => {
      try { await window.writeAlertChange('update_alert', row.dataset.alertId, {enabled:event.target.checked}); }
      catch (error) { updateObjectTree(); showToast(`提醒未更新：${error.message || error}`); }
    };
    row.querySelector('[data-alert-delete]').onclick = async () => {
      if (!confirm('移除此提醒？已保存的画线和策略证据保持不变。')) return;
      try { await window.writeAlertChange('delete_alert', row.dataset.alertId); }
      catch (error) { showToast(`提醒未删除：${error.message || error}`); }
    };
  });
  tree.querySelectorAll('[data-layer]').forEach(label => {
    label.querySelector('input').addEventListener('change', event => {
      if (label.dataset.layer === 'strategy_visible') {
        toggleChartVisibility('strategy', false);
        return;
      }
      rememberObjects(); indicatorSettings[label.dataset.layer] = event.target.checked;
      savePrototypeState(); renderWorkspace();
    });
    if (label.dataset.layer === 'ema') label.addEventListener('dblclick', () => window.openEmaSettings?.());
  });
  globalThis.window?.AplusRegression?.decorate(tree);
  const hiddenPriceNotes=new Set((window.AplusPriceNote?.hidden(userObjects)||[]).map(o=>o.id));
  for(const row of tree.querySelectorAll('[data-object-id]'))if(hiddenPriceNotes.has(row.dataset.objectId))row.remove();
  tree.querySelectorAll('[data-technical-study]').forEach(label=>{
    label.querySelector('input').addEventListener('change',event=>
      setTechnicalStudy(label.dataset.technicalStudy,{enabled:event.target.checked}));
    label.addEventListener('dblclick',()=>openTechnicalStudySettings(label.dataset.technicalStudy));
  });
  const hiddenForkIds = new Set(userObjects.filter(o=>o.type==='pitchfork'&&!globalThis.AplusPitchfork?.available(o)).map(o=>o.id));
  tree.querySelectorAll('[data-object-id]').forEach(label => {
    if (hiddenForkIds.has(label.dataset.objectId)) { label.remove(); return; }
    label.querySelector('[data-object-lock]').addEventListener('click', event => {
      event.preventDefault(); event.stopPropagation();
      const object = userObjects.find(item => item.id === label.dataset.objectId); if (!object) return;
      rememberObjects(); object.locked = !object.locked;
      savePrototypeState(); updateObjectTree(); renderWorkspace('overlay');
    });
    label.addEventListener('click', event => {
      if (event.target.closest('[data-object-lock]')) return;
      const object = userObjects.find(item => item.id === label.dataset.objectId); if (!object) return;
      if(event.target.matches('input')||event.target.closest('.tree-eye')){
        event.preventDefault();rememberObjects();object.visible=event.target.matches('input')?event.target.checked:object.visible===false;
        savePrototypeState();updateObjectTree();renderWorkspace('overlay');
      }
      else{event.preventDefault();selectObject(object.id,wrap.clientWidth*.55,180,false);}
    });
    label.addEventListener('dblclick', () => { selectedId = label.dataset.objectId; openObjectSettings(); });
  });
}

document.querySelectorAll('.timeframes .disabled').forEach(button => button.addEventListener('click', () => showToast(button.dataset.unavailable)));
// Self-contained on purpose: the Node regression extracts single functions into
// an empty context, so this must not read any module-level constant.
function periodLabel(unit) {
  const labels = {m1: '1分钟', m5: '5分钟', m15: '15分钟', m30: '30分钟', m60: '1小时', m240: '4小时'};
  return unit === 'weekly' ? '1周' : unit === 'monthly' ? '1月' : labels[unit] || '1天';
}
function refreshSeriesTitle(unit = activeTimeframeUnit) {
  const rows = chartBoot.series?.[unit] || bars;
  const minute = /^m\d+$/.test(unit);
  const reference = !minute && chartBoot.dailyReference;
  const source = minute ? chartBoot.live?.source || '分钟来源待确认' : reference ?
    `${chartBoot.source}历史＋腾讯实时参考` : chartBoot.source || '来源待确认';
  const adjustment = minute ? chartBoot.live?.adjustment || '不复权' : chartBoot.adjustment || '口径待确认';
  const asof = reference ? chartBoot.dailyReference.quote_time : minute || chartBoot.externalMarket ? rows.at(-1)?.date :
    chartBoot.latest?.date || rows.at(-1)?.date;
  const lag = (minute || chartBoot.externalMarket) &&
    (chartBoot.live?.stale || (unit === 'm1' && chartBoot.live?.minute1Stale)) ? ' · 数据待刷新' : '';
  const blocked = !minute && chartBoot.dailyReferenceStatus?.includes('未核对') ? ' · 实时口径待核对' : '';
  const label = chartBoot.externalMarket ? '末根K线' : minute ? '分钟数据末柱标签' : reference ? '最新参考报价时间' : '历史截至';
  const quoteTime = (minute || chartBoot.externalMarket) && chartBoot.live?.quote?.quote_time ?
    ` · 报价 ${chartBoot.live.quote.quote_time}` : '';
  const title = document.querySelector('.instrument-title b');
  const blind=minute && ((typeof replayActive!=='undefined' && replayActive) ||
    (typeof linkedReplayCutoff!=='undefined' && Boolean(linkedReplayCutoff)));
  if(blind){
    // Never report the ultimate live range/quote (or its number of missing bars) in blind replay.
    title.textContent=`${chartBoot.name} · ${periodLabel(unit)} · ${source} / ${adjustment} · 回放中，隐藏实时覆盖`;
    title.title=title.textContent;return;
  }
  const coverage=minute && !chartBoot.externalMarket && /^腾讯/.test(source) &&
    window.AplusMinuteCoverage?.summarize(rows,unit,chartBoot.minuteCalendar);
  title.textContent =
    `${chartBoot.name} · ${periodLabel(unit)} · ${source} / ${adjustment} · ${label} ${asof || '未知'}${quoteTime}${lag}${blocked}`
    +(coverage?' · '+coverage.label:'');
  title.title = title.textContent+(coverage?'\n'+coverage.detail:'');
}

// Replay entry/exit and linked-pending states can change without a timeframe switch.
if (chartBoot.production && typeof MutationObserver!=='undefined') {
  let previousBlind=false;
  const observeTitle=new MutationObserver(()=>{
    const blind=Boolean(replayActive||linkedReplayCutoff);
    if (blind===previousBlind) return;
    previousBlind=blind;
    if (/^m\d+$/.test(activeTimeframeUnit)) refreshSeriesTitle();
  });
  const replayBadge=document.querySelector('#replayModeBadge');
  if (replayBadge) observeTitle.observe(replayBadge,{attributes:true,attributeFilter:['class']});
  observeTitle.observe(document.body,{attributes:true,attributeFilter:['class']});
}

function applyDailyReference(quote) {
  if (!quote || replayActive || quote.code !== chartBoot.symbol) return false;
  const base = chartBoot.baseDailySeries || chartBoot.series?.daily;
  if (!base?.length || quote.date < base.at(-1).date) return false;
  if (chartBoot.dailyReference && quote.quote_time < chartBoot.dailyReference.quote_time) return false;
  const previous = base.findLast(row => row.date < quote.date);
  const axis = chartBoot.axisDates?.daily || [];
  const previousIndex = axis.indexOf(previous?.date), currentIndex = axis.indexOf(quote.date);
  const values = [quote.open,quote.high,quote.low,quote.price,quote.previous_close,quote.volume];
  if (!previous || previousIndex < 0 || currentIndex !== previousIndex+1 ||
      !values.every(Number.isFinite) || Math.min(...values.slice(0,5))<=0 || quote.volume<0 ||
      quote.high<Math.max(quote.open,quote.price,quote.low) || quote.low>Math.min(quote.open,quote.price,quote.high) ||
      !['不复权','raw','none','前复权','qfq','后复权','hfq'].includes(chartBoot.adjustment) ||
      Math.abs(previous.close-quote.previous_close)>(Number(chartBoot.priceStep)||.0001)/2) {
    chartBoot.dailyReferenceStatus='日周月历史口径或连续性未核对，保留历史图';return false;
  }
  chartBoot.baseDailySeries ||= structuredClone(base);
  const daily = base.filter(row => row.date < quote.date).concat({date:quote.date,open:quote.open,
    high:quote.high,low:quote.low,close:quote.price,volume:quote.volume,forming:true});
  for (const unit of ['daily','weekly','monthly']) {
    const initial = chartBoot.snapshotHistory?.initial;
    const tail = unit !== 'daily' && initial?.daily
      ? daily.filter(row => row.date >= initial.daily) : daily;
    const aggregated = AplusChartIndicators.aggregate(tail, unit);
    chartBoot.series[unit] = unit !== 'daily' && initial?.[unit]
      ? chartBoot.series[unit].filter(row => row.date < initial[unit])
          .concat(aggregated.filter(row => row.date >= initial[unit]))
      : aggregated;
    chartBoot.seriesCloseDates[unit] ||= {};
    for (const row of chartBoot.series[unit]) chartBoot.seriesCloseDates[unit][row.date] ||= row.date;
  }
  chartBoot.dailyReference = {...quote};chartBoot.dailyReferenceStatus='实时参考，不写正式行情';
  return true;
}
function switchProductionTimeframe(timeframe, persist = true) {
  if (typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff) {
    showToast('请先退出整套布局回放，再切换此图周期');
    return false;
  }
  const target = chartBoot.series?.[timeframe];
  if (!target?.length || timeframe === activeTimeframeUnit) return false;
  const cutoff = replayActive ? replayCutoffDate || bars[replayIndex].date : null;
  const replayFrame = cutoff && chartBoot.series?.daily?.length
    ? (cutoff.length > 10 || /^m\d+$/.test(timeframe)
        ? AplusChartIndicators.linkedReplayFrame(chartBoot.series,timeframe,cutoff,chartBoot.seriesCloseDates)
        : AplusChartIndicators.replayFrame(chartBoot.series,timeframe,cutoff,chartBoot.seriesCloseDates))
    : null;
  const lastVisible = replayFrame ? replayFrame.index : cutoff ? target.findLastIndex(row =>
    (chartBoot.seriesCloseDates?.[timeframe]?.[row.date] || row.date) <= cutoff) : target.length - 1;
  if (lastVisible < 0) {showToast('所选日期之前没有已收盘的该周期K线');return false;}
  if (replayActive && typeof stopReplayTimer === 'function') stopReplayTimer();
  if (typeof cancelChartGesture === 'function') cancelChartGesture();
  if (typeof exitDrawingMode === 'function') exitDrawingMode();
  userObjects.forEach(object => chartCoordinates.capture(object, bars, activeTimeframeUnit));
  bars.splice(0, bars.length, ...structuredClone(replayFrame ? replayFrame.rows : target));
  userObjects.forEach(object => chartCoordinates.projectObject(object, bars, timeframe));
  // Undo/redo snapshots carry canonical dates too; project them before restoring an edit.
  [undoStack, redoStack].forEach(stack => stack.forEach(objects =>
    objects.forEach(object => chartCoordinates.projectObject(object, bars, timeframe))));
  if (!replayActive) {
    if (viewOffset < 0) {
      futureViewsByTimeframe.set(activeTimeframeUnit, {count:viewCount, offset:viewOffset, priceZoom, priceCenterOffset,
        ...window.aplusComparisonPriceView?.()});
    }
    else futureViewsByTimeframe.delete(activeTimeframeUnit);
  }
  activeTimeframeUnit = timeframe; replayIndex = lastVisible;
  calculateEma();
  if (replayActive && typeof updateReplayUi === 'function') updateReplayUi();
  window.aplusUpdateComparisonAxis?.(false);
  const futureView = !replayActive && futureViewsByTimeframe.get(timeframe);
  viewCount = Math.min(futureView?.count || DEFAULT_VISIBLE_BARS, replayIndex+1, bars.length);
  viewOffset = futureView ? Math.max(panLimits().min, futureView.offset) : 0;
  priceZoom = futureView?.priceZoom ?? 1; priceCenterOffset = futureView?.priceCenterOffset ?? 0;
  document.querySelectorAll('.timeframes button[data-timeframe]').forEach(button => button.classList.toggle('active', button.dataset.timeframe === timeframe));
  if (typeof paintPeriodFavorites === 'function') paintPeriodFavorites();
  const period = periodLabel(timeframe);
  document.querySelector('.instrument-title b').textContent = `${chartBoot.name} · ${period} · ${String(chartBoot.symbol || '').startsWith('sh.') ? 'SSE' : 'SZSE'}`;
  if (typeof refreshSeriesTitle === 'function') refreshSeriesTitle(timeframe);
  updateReadout(bars[replayIndex]);
  document.querySelectorAll('.quote b').forEach(node=>{node.textContent=chartPrice(bars[replayIndex].close);});
  renderWorkspace(); if (persist) savePrototypeState(); return true;
}

/* Intraday rows arrive from the Tk transport while this page stays open.
   Only the tail series is replaced: the viewport anchors to the bar the trader
   was already reading, so a new bar slides the chart left instead of jumping
   back to the right edge or redrawing the whole page. */
function repaintCurrentSeries({ prepend = false, axisDates = null } = {}) {
  if (replayActive) return true; // never disturb a frozen replay frame
  // Keep the axis under the pointer stable until a drawing/drag is finished.
  // Apply the cached update on gesture completion, even if polling has stopped.
  if ((typeof gesture !== 'undefined' && gesture) || (typeof draftAnchor !== 'undefined' && draftAnchor)) {
    seriesRefreshPending = true; return true;
  }
  seriesRefreshPending = false;
  const current = chartBoot.series[activeTimeframeUnit];
  if (!Array.isArray(current) || current.length < 1) return true;
  const anchorDate = viewOffset !== 0 ? visibleWindow().data[0]?.date : null;
  userObjects.forEach(object => chartCoordinates.capture(object, bars, activeTimeframeUnit));
  if (axisDates) {
    chartBoot.axisDates[activeTimeframeUnit] = axisDates;
    chartCoordinates.configure(chartBoot.axisDates, chartBoot.externalMarket);
  }
  bars.splice(0, bars.length, ...structuredClone(current));
  userObjects.forEach(object => chartCoordinates.projectObject(object, bars, activeTimeframeUnit));
  [undoStack, redoStack].forEach(stack => stack.forEach(objects =>
    objects.forEach(object => chartCoordinates.projectObject(object, bars, activeTimeframeUnit))));
  replayIndex = bars.length - 1;
  // Prepending preserves the distance from the right, including future padding.
  if (!prepend && anchorDate) {
    const at = bars.findIndex(row => row.date === anchorDate);
    if (at >= 0) {
      const limits = panLimits();
      viewOffset = clamp(bars.length - viewCount - at, limits.min, limits.max);
    }
  } else if (!prepend) {
    viewOffset = 0;
  }
  calculateEma();
  updateReadout(bars[replayIndex]);
  document.querySelectorAll('.quote b').forEach(node => {node.textContent = chartPrice(bars[replayIndex].close);});
  renderWorkspace('all');
  return true;
}

window.aplusApplyHistory = incoming => {
  if (!incoming || incoming.identity !== chartBoot.identity || incoming.symbol !== chartBoot.symbol ||
      incoming.source !== chartBoot.source || incoming.adjustment !== chartBoot.adjustment ||
      incoming.contextKind !== 'watch' || chartBoot.contextKind !== 'watch' ||
      incoming.strategyType || chartBoot.strategyType || incoming.timeframe !== 'daily') return false;
  const units = ['daily', 'weekly', 'monthly'];
  for (const unit of units) {
    const rows = incoming.series?.[unit];
    if (!Array.isArray(rows) || !rows.length || rows.some((row, index) =>
        !/^\d{4}-\d{2}-\d{2}$/.test(row.date) || (index && rows[index-1].date >= row.date) ||
        !['open','high','low','close','volume'].every(key => Number.isFinite(row[key])) ||
        Math.min(row.open,row.high,row.low,row.close) <= 0 || row.volume < 0 ||
        row.high < Math.max(row.open,row.close,row.low) || row.low > Math.min(row.open,row.close,row.high))) return false;
  }
  // History and minutes are independent transports: a late daily reply must
  // never replace minute choices, the selected unit, viewport or editor state.
  chartBoot.axisDates ||= {};
  chartBoot.seriesCloseDates ||= {};
  for (const unit of units) {
    chartBoot.series[unit] = structuredClone(incoming.series[unit]);
    chartBoot.seriesCloseDates[unit] = incoming.seriesCloseDates?.[unit] || {};
    chartBoot.axisDates[unit] = incoming.axisDates?.[unit] || [];
  }
  chartCoordinates.configure(chartBoot.axisDates);
  globalThis.window?.AplusRegression?.changedSource();
  chartBoot.regressionRecord=incoming.regressionRecord||null; // Never retain an old adjusted snapshot tag.
  chartBoot.paperDataset = incoming.paperDataset || null;
  chartBoot.latest = incoming.series.daily.at(-1);
  delete chartBoot.baseDailySeries;
  delete chartBoot.dailyReference;
  if (typeof applyDailyReference === 'function') applyDailyReference(chartBoot.live?.quote);
  refreshSeriesTitle();
  return /^m\d+$/.test(activeTimeframeUnit) ? true : repaintCurrentSeries();
};

window.aplusApplyLiveBars = payload => {
  const incoming = payload?.series?.m5;
  if (!Array.isArray(incoming) || incoming.length < 2) return false;
  chartBoot.series = chartBoot.series || {};
  chartBoot.seriesCloseDates = chartBoot.seriesCloseDates || {};
  // All display periods share the existing minute poll.
  Object.entries(payload.series).forEach(([unit, rows]) => {
    if (!Array.isArray(rows) || rows.length < 2) return;
    let displayed = rows;
    if ((chartBoot.embedded || chartBoot.minuteHistory?.[unit]?.length) && /^m\d+$/.test(unit)) {
      chartBoot.minuteHistory ||= {};
      const previous = chartBoot.minuteHistory[unit] || chartBoot.series[unit] || [];
      const sameBasis = ['source', 'adjustment'].every(key => !chartBoot.live?.[key] ||
        !payload.live?.[key] || chartBoot.live[key] === payload.live[key]);
      const overlaps = sameBasis && (previous.some(row => row.date === rows[0].date) ||
        rows.some(row => row.date === previous[0]?.date));
      if (overlaps && rows.at(-1).date < previous.at(-1).date) return;
      // Retain actual older bars only if the feed overlaps. A gap in the
      // provider window is not evidence that the two series are continuous.
      const prefix = overlaps ? previous.filter(row => row.date < rows[0].date) : [];
      const retained = prefix.concat(rows).slice(-8000);
      const current = chartBoot.series[unit];
      const firstShown = overlaps && current?.length > 500 ? current[0].date : null;
      const keepFrom = firstShown ? retained.findIndex(row => row.date >= firstShown) : -1;
      const recentFrom = Math.max(0, retained.length - 500);
      displayed = retained.slice(keepFrom < 0 ? recentFrom : Math.min(keepFrom, recentFrom));
      chartBoot.minuteHistory[unit] = retained;
    }
    chartBoot.seriesCloseDates[unit] = Object.fromEntries(displayed.map(row =>
      [row.date, chartBoot.externalMarket ? row.closeDate || row.date : row.date]));
    chartBoot.series[unit] = displayed;
  });
  if (payload.live) chartBoot.live = {...(chartBoot.live || {}), ...payload.live,
    minute1Stale: !payload.series.m1?.length};
  if (typeof refreshPeriodChoices === 'function') refreshPeriodChoices();
  const dailyChanged = chartBoot.externalMarket ? Boolean(payload.series.daily?.length) :
    typeof applyDailyReference === 'function' && applyDailyReference(payload.live?.quote);
  if (typeof refreshSeriesTitle === 'function') refreshSeriesTitle();
  if (!/^m\d+$/.test(String(activeTimeframeUnit || '')) && !dailyChanged) {
    // Prepare the minute choices without taking over the trader's daily view.
    return true;
  }
  return repaintCurrentSeries();
};

const periodButtons = [...document.querySelectorAll('.timeframes button[data-timeframe]')];
const periodPicker = document.querySelector('#periodPicker');
const periodPickerButton = document.querySelector('#periodPickerButton');
const periodFavoriteKey = 'aplus-chart-period-favorites';
let favoritePeriods = new Set(periodButtons.filter(button => !button.hidden).map(button => button.dataset.timeframe));
let periodFavoritePending = false;
let periodFavoriteEdit = 0;
if (Array.isArray(chartBoot.favoritePeriods)) favoritePeriods = new Set(chartBoot.favoritePeriods);
else try {
  const saved = JSON.parse(localStorage.getItem(periodFavoriteKey));
  if (Array.isArray(saved)) favoritePeriods = new Set(saved);
} catch (_) { /* Keep the default favorites. */ }

function paintPeriodFavorites() {
  for (const button of periodButtons) button.hidden = !favoritePeriods.has(button.dataset.timeframe) ||
    (button.dataset.timeframe === 'm240' && !chartBoot.series?.m240?.length);
  periodPickerButton?.classList.toggle('active', !favoritePeriods.has(activeTimeframeUnit));
}

function chooseChartPeriod(unit) {
  if (unit === activeTimeframeUnit) return;
  if (!chartBoot.series?.[unit]?.length) {
    showToast('该周期暂无可显示的K线');
    return;
  }
  switchProductionTimeframe(unit);
}

function refreshPeriodChoices() {
  if (!periodPicker || periodPicker.hidden) return;
  for (const choice of periodPicker.querySelectorAll('.period-choice')) {
    const unit = choice.dataset.period;
    choice.classList.toggle('active', unit === activeTimeframeUnit);
    choice.disabled = !chartBoot.series?.[unit]?.length;
    choice.title = choice.disabled ? '该周期暂无可显示的K线' : periodLabel(unit);
  }
}

function setPeriodPicker(open) {
  periodPicker.hidden = !open;
  periodPickerButton.setAttribute('aria-expanded', String(open));
  if (!open) return;
  periodPicker.replaceChildren();
  for (const button of periodButtons) {
    const unit = button.dataset.timeframe, label = periodLabel(unit);
    if (unit === 'm240' && !chartBoot.series?.m240?.length) continue;
    const row = document.createElement('div');
    row.className = 'period-picker-row';
    const choice = document.createElement('button');
    choice.className = 'period-choice';
    choice.dataset.period = unit;
    choice.textContent = label;
    choice.onclick = () => { setPeriodPicker(false); chooseChartPeriod(unit); };
    const star = document.createElement('button');
    star.className = 'period-star';
    star.setAttribute('aria-label', `在顶部显示或隐藏${label}`);
    const paintStar = () => {
      const favorite = favoritePeriods.has(unit);
      star.textContent = favorite ? '★' : '☆';
      star.setAttribute('aria-pressed', String(favorite));
    };
    paintStar();
    star.onclick = async () => {
      if (periodFavoritePending) return;
      const favorite = !favoritePeriods.has(unit);
      periodFavoritePending = true;
      periodFavoriteEdit += 1;
      try {
        if (chartBoot.production) {
          const saved = await window.pywebview?.api?.set_chart_period_favorite?.(unit, favorite);
          if (!Array.isArray(saved)) throw new Error('周期收藏接口尚未就绪');
          favoritePeriods = new Set(saved);
        } else {
          if (favorite) favoritePeriods.add(unit);
          else favoritePeriods.delete(unit);
          localStorage.setItem(periodFavoriteKey, JSON.stringify([...favoritePeriods]));
        }
        paintStar();
        paintPeriodFavorites();
      } catch (_) {
        showToast('周期收藏未保存，请重新打开周期菜单再试');
      } finally {
        periodFavoritePending = false;
      }
    };
    row.append(choice, star);
    periodPicker.append(row);
  }
  window.AplusCustomMinuteView?.addChoice(periodPicker, () => setPeriodPicker(false));
  refreshPeriodChoices();
  const rect = periodPickerButton.getBoundingClientRect();
  periodPicker.style.left = `${Math.max(0, Math.min(rect.left, innerWidth - periodPicker.offsetWidth - 4))}px`;
  periodPicker.style.top = `${rect.bottom + 3}px`;
}
periodButtons.forEach(button => button.addEventListener('click', () => chooseChartPeriod(button.dataset.timeframe)));
if (periodPicker && periodPickerButton) {
  periodPickerButton.addEventListener('click', async () => {
    const open = periodPicker.hidden;
    setPeriodPicker(open);
    if (!open || !chartBoot.production) return;
    const edit = periodFavoriteEdit;
    try {
      const saved = await window.pywebview?.api?.read_chart_period_favorites?.();
      if (!Array.isArray(saved) || periodFavoritePending || edit !== periodFavoriteEdit || periodPicker.hidden) return;
      if (saved.length === favoritePeriods.size && saved.every(unit => favoritePeriods.has(unit))) return;
      favoritePeriods = new Set(saved);
      paintPeriodFavorites();
      setPeriodPicker(true);
    } catch (_) { /* The current favorites remain usable. */ }
  });
  document.addEventListener('pointerdown', event => {
    if (!periodPicker.hidden && !periodPicker.contains(event.target) && !periodPickerButton.contains(event.target))
      setPeriodPicker(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !periodPicker.hidden) setPeriodPicker(false);
  });
}
paintPeriodFavorites();
document.querySelector('#openAlert').addEventListener('click', () => openWorkspaceModal('alertModal'));
document.querySelector('#openObject').addEventListener('click', openObjectSettings);
function refreshRemoveMenu() {
  const noteCount=(window.AplusPriceNote?.hidden(userObjects)||[]).length;
  const options=document.querySelectorAll('#removeModal .remove-option');
  const count=userObjects.filter(o=>(o.type!=='pitchfork'||globalThis.AplusPitchfork?.available(o)) &&
    (o.type!=='crossLine'||!crossLineClock()||crossLineAvailable(o))).length;
  const indicators=Number(Boolean(indicatorSettings.ema))+Number(Boolean(indicatorSettings.volume))+
    Number(Boolean(indicatorSettings.auto_vwap?.enabled))+(indicatorSettings.extra_emas?.length || 0)+
    (globalThis.AplusTechnicalStudies?.enabledCount(indicatorSettings) ?? 0);
  options[0].textContent=`移除${count-noteCount}个绘图`;
  options[1].textContent=`移除${indicators}个指标`;
  options[2].textContent=`移除${count-noteCount}个绘图和${indicators}个指标`;
  options[0].disabled=count===noteCount;
  options[1].disabled=!indicators;
  options[2].disabled=count===noteCount&&!indicators;
  document.querySelector('#removeLockedDrawings').checked=Boolean(indicatorSettings.remove_locked);
}
function positionRemoveMenu() {
  const menu=document.querySelector('#removeModal');
  if(!menu.classList.contains('show'))return;
  const rect=document.querySelector('#removeObjects').getBoundingClientRect();
  menu.style.left=`${clamp(rect.right+4,8,innerWidth-menu.offsetWidth-8)}px`;
  menu.style.top=`${clamp(rect.bottom-menu.offsetHeight,8,innerHeight-menu.offsetHeight-8)}px`;
}
window.addEventListener('resize',positionRemoveMenu);
document.querySelector('#removeObjects').addEventListener('click', event => {
  event.stopPropagation();refreshRemoveMenu();
  document.querySelector('#removeModal').classList.toggle('show');positionRemoveMenu();
});
document.querySelector('#removeLockedDrawings').addEventListener('change', event=>{
  indicatorSettings.remove_locked=event.target.checked;savePrototypeState();refreshRemoveMenu();
});
document.addEventListener('click',event=>{
  if(!event.target.closest('#removeModal,#removeObjects'))document.querySelector('#removeModal').classList.remove('show');
});
document.addEventListener('keydown',event=>{
  if(event.key==='Escape')document.querySelector('#removeModal').classList.remove('show');
});
document.querySelectorAll('.close-modal').forEach(button => button.addEventListener('click', closeWorkspaceModal));
document.querySelector('#closeObjectSettings').addEventListener('click', () => closeObjectSettings(false));
document.querySelector('#cancelObjectSettings').addEventListener('click', () => closeObjectSettings(true));
document.querySelector('#confirmObjectSettings').addEventListener('click', () => closeObjectSettings(false));
function openDrawingTemplateMenu(anchor) {
  const object = objectAtSelection();
  if(object?.fibTimeKind){globalThis.window?.AplusFibTime?.settings(object);return;}
  if (!object) return;
  const menu = document.querySelector('#templateMenu');
  menu.classList.toggle('show');
  menu.querySelector('#quickNamedTemplate').hidden=anchor.id!=='quickTemplate';
  const templateKey = patternTool(object) || (object.fibExtension ? 'fibExtension' : object.type);
  menu.querySelector('[data-template-action="apply"]').disabled = !drawingTemplates[templateKey];
  const rect = anchor.getBoundingClientRect();
  menu.style.left = `${clamp(rect.left,8,Math.max(8,innerWidth-menu.offsetWidth-8))}px`;
  menu.style.top = `${clamp(rect.bottom+5,8,Math.max(8,innerHeight-menu.offsetHeight-8))}px`;
}
document.querySelector('#objectTemplate').addEventListener('click', event=>openDrawingTemplateMenu(event.currentTarget));
document.querySelectorAll('[data-template-action]').forEach(button => button.addEventListener('click', () => {
  const object = objectAtSelection();if(!object)return;
  const templateKey = patternTool(object) || (object.fibExtension ? 'fibExtension' : object.type);
  const excluded = new Set(['id','type','path_pattern','patternEditedAt','name','a','b','c','points','stop','createdAtIndex','createdAtDate','visible','locked','arrow_marker_version','path_version','priceBasis','priceDataset','shareScope','fibExtension']);
  if (button.dataset.templateAction === 'save') {
    const template = Object.fromEntries(Object.entries(object).filter(([key])=>!excluded.has(key)));
    drawingTemplates[templateKey] = structuredClone(template);
    savePrototypeState();showToast('绘图模板已保存到本机');
  } else if(drawingTemplates[templateKey]) {
    rememberObjects();
    const versions={path_pattern:object.path_pattern,patternEditedAt:object.patternEditedAt,arrow_marker_version:object.arrow_marker_version,path_version:object.path_version,shareScope:object.shareScope};
    Object.assign(object,structuredClone(drawingTemplates[templateKey]));
    for(const [key,value] of Object.entries(versions)){if(value===undefined)delete object[key];else object[key]=value;}
    if(document.querySelector('#objectModal').classList.contains('show')){
      renderToolSpecificSettings(object);renderVisibilitySettings(object);
      if(['long','short'].includes(object.type))renderPositionInputs(object);
      if(['trend','ray','channel','rectangle','path','arrow','up','down'].includes(object.type))renderDrawingTextSettings(object);
      if (objectSettingsSnapshot?.id === object.id && objectSettingsHistory) {
        // The template edits this drawing. Only later manual edits teach the default.
        objectSettingsHistory.styleBefore = structuredClone(object);
        objectSettingsHistory.templateApplied = true;
      }
    }
    savePrototypeState();renderWorkspace('overlay');
  }
  document.querySelector('#templateMenu').classList.remove('show');
}));
document.addEventListener('click', event => {
  if(!event.target.closest('#templateMenu,#objectTemplate,#quickTemplate'))document.querySelector('#templateMenu').classList.remove('show');
});
document.querySelector('#modalBackdrop').addEventListener('click', event => {
  if (event.target.id !== 'modalBackdrop') return;
  if (document.querySelector('#objectModal').classList.contains('show')) closeObjectSettings(true);
  else closeWorkspaceModal();
});
function alertConditionKind(condition=document.querySelector('#alertCondition').value) {
  if(['enter_channel','exit_channel','inside_channel','outside_channel'].includes(condition))return 'channel';
  if(['rise','fall','rise_pct','fall_pct'].includes(condition))return 'movement';
  return 'level';
}
function syncAlertConditionFields() {
  const condition=document.querySelector('#alertCondition').value;
  const kind=['enter_channel','exit_channel','inside_channel','outside_channel'].includes(condition)?'channel':
    ['rise','fall','rise_pct','fall_pct'].includes(condition)?'movement':'level';
  const linked=typeof editingAlertDrawingId!=='undefined'&&Boolean(editingAlertDrawingId);
  const target=document.querySelector('#alertTarget').value;
  const divergence=target==='technical' && Object.hasOwn(rsiDivergenceLabels,condition);
  document.querySelector('#alertChannelFields').hidden=linked||kind!=='channel';
  document.querySelector('#alertMovementFields').hidden=kind!=='movement';
  document.querySelector('#alertValueField').hidden=linked||kind==='channel'||divergence;
  document.querySelector('#alertValueTitle').textContent=target==='technical' ? '指标阈值'
    : condition.endsWith('_pct')?'幅度（%）':kind==='movement'?'幅度':'价格';
  const input=document.querySelector('#alertPrice');
  input.step=target==='technical' ? 'any' : chartBoot.priceStep || 'any';
  input.disabled=linked || divergence ||
    (kind==='level'&&document.querySelector('#alertTarget').value==='ema');
  const fibFields = document.querySelector('#alertFibFields');
  if (fibFields && !fibFields.hidden) fibFields.lastElementChild.hidden = kind !== 'channel';
}
document.querySelector('#alertCondition').addEventListener('change',syncAlertConditionFields);
document.querySelector('#createAlert').addEventListener('click', async () => {
  const threshold=document.querySelector('#alertPrice').value;
  const target=document.querySelector('#alertTarget').value;
  const technical=target==='technical';
  const name = document.querySelector('#alertName').value.trim();
  const condition=document.querySelector('#alertCondition').value;
  const divergence=technical && Object.hasOwn(rsiDivergenceLabels,condition);
  const value=divergence ? 0 : Number(threshold);
  const kind=['enter_channel','exit_channel','inside_channel','outside_channel'].includes(condition)?'channel':
    ['rise','fall','rise_pct','fall_pct'].includes(condition)?'movement':'level';
  const upper=Number(document.querySelector('#alertUpper').value),lower=Number(document.querySelector('#alertLower').value);
  const lookback=Number(document.querySelector('#alertBars').value);
  const drawingId = typeof editingAlertDrawingId === 'undefined' ? null : editingAlertDrawingId;
  const fibFields = document.querySelector('#alertFibFields');
  let drawingLevels;
  if (drawingId && fibFields && !fibFields.hidden) {
    const values = [...fibFields.querySelectorAll('select')].slice(0, kind === 'channel' ? 2 : 1)
      .map(select => select.value);
    if (values.some(value => value === '') || new Set(values).size !== values.length) {
      showToast('请选择有效的斐波那契档位，区域提醒需要两个不同档位');
      return;
    }
    drawingLevels = values.map(Number);
  }
  if (!drawingId&&kind!=='channel'&&!divergence&&(!Number.isFinite(value)||!threshold||(value<=0&&!technical))) {
    showToast('请输入有效提醒数值'); return;
  }
  if (!drawingId&&kind==='channel'&&(!Number.isFinite(upper)||!Number.isFinite(lower)||lower<=0||upper<=lower)) { showToast('上轨必须高于下轨，且都大于零'); return; }
  if (kind==='movement'&&(!Number.isInteger(lookback)||lookback<1||lookback>500)) { showToast('回看K线数量必须为 1～500'); return; }
  const study=technical ? selectedStudyAlert() : null;
  if (technical && (!study || replayActive)) {showToast('请在行情图选择已加载的指标周期');return;}
  if (technical && ((['rsi','stochastic','mfi','dmi','stochRsi'].includes(study.kind) && (value<0||value>100)) ||
      (study.kind==='williams' && (value< -100 || value>0)) || (study.kind==='atr' && value<0))) {showToast('指标阈值超出有效范围');return;}
  try {
    if (typeof editingAlertId !== 'undefined' && editingAlertId) {
      const patch = {
        name, value, condition,
        target:document.querySelector('#alertTarget').value,
        timeframe:document.querySelector('#alertTimeframe').value,
        ema_length:Number(document.querySelector('#alertEmaLength').value),
        frequency:document.querySelector('#alertFrequency').value,
        upper, lower, bars:lookback,
        expires:document.querySelector('#alertExpires').value || null};
      if (drawingId) for (const key of ['value','target','timeframe','upper','lower','bars']) delete patch[key];
      if (drawingLevels) patch.drawing_levels = drawingLevels;
      await window.writeAlertChange('update_alert', editingAlertId, patch);
      editingAlertId = null; closeWorkspaceModal(); showToast('提醒设置已保存'); return;
    }
    if (chartBoot.production && window.pywebview?.api?.create_price_alert) {
      const timeframe = document.querySelector('#alertTimeframe')?.value || storedAlertPeriod(activeTimeframeUnit);
      const pending = bridgeSaveChain.then(() => {
        if (bridgeSaveFailed) throw new Error('请先保存当前图表修改');
        if (technical) {
          if (!window.pywebview.api.create_study_alert) throw new Error('当前图表不可创建指标提醒');
          return window.pywebview.api.create_study_alert(study,timeframe,condition,value,name,
            document.querySelector('#alertFrequency').value,document.querySelector('#alertExpires').value || null,
            chartBoot.sessionToken ?? null);
        }
        if (drawingId) {
          const args = [drawingId, timeframe, condition, name,
            document.querySelector('#alertFrequency').value,
            document.querySelector('#alertExpires').value || null];
          if (drawingLevels) args.push(chartBoot.sessionToken ?? null, drawingLevels);
          else if (chartBoot.sessionToken != null) args.push(chartBoot.sessionToken);
          return window.pywebview.api.create_drawing_alert(...args);
        }
        const args = [value,
          condition || 'cross_up', name,
          document.querySelector('#alertTarget')?.value || 'price', timeframe,
          Number(document.querySelector('#alertEmaLength')?.value || 20),
          document.querySelector('#alertFrequency')?.value || 'bar_close',
          document.querySelector('#alertExpires')?.value || null, upper, lower, lookback];
        if (chartBoot.sessionToken != null) args.push(chartBoot.sessionToken);
        return window.pywebview.api.create_price_alert(...args);
      });
      bridgeSaveChain = pending.then(result => {
        bridgeRevision = Number(result.revision);
        if (Array.isArray(result.alerts)) chartAlerts = result.alerts;
        else chartAlerts.push(result.alert);
        updateObjectTree();
      }).catch(error => { showToast(`提醒未保存：${error.message || error}`); });
      await pending;
    }
    closeWorkspaceModal(); showToast('收盘提醒已保存到本机');
  } catch (error) { showToast(`提醒未保存：${error.message || error}`); }
});

function escapeChartHtml(value) { return String(value).replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[character]); }
function toggleChartVisibility(scope = indicatorSettings.hide_scope, rememberScope = true) {
  rememberObjects();
  if (rememberScope) indicatorSettings.hide_scope = scope;
  const keys = scope === 'all' ? ['drawings_visible','indicators_visible','strategy_visible']
    : [({drawings:'drawings_visible',indicators:'indicators_visible',strategy:'strategy_visible'})[scope]];
  const show = keys.some(key => indicatorSettings[key] === false);
  keys.forEach(key => {indicatorSettings[key] = show;});
  drawingsVisible = indicatorSettings.drawings_visible !== false;
  syncWorkspaceControls(); savePrototypeState(); updateObjectTree(); renderWorkspace();
}
function syncWorkspaceControls() {
  const strategyVisible = String(indicatorSettings.strategy_visible !== false);
  document.querySelector('#strategyVisibility').setAttribute('aria-checked', strategyVisible);
  document.querySelector('[data-hide-scope="strategy"]').setAttribute('aria-pressed', strategyVisible);
  const locked = Boolean(indicatorSettings.lock_drawings);
  const lock = document.querySelector('[data-tool="lock"]');
  lock.classList.toggle('active', locked);lock.setAttribute('aria-pressed', String(locked));
  const hidden = indicatorSettings[({drawings:'drawings_visible',indicators:'indicators_visible',strategy:'strategy_visible'})[indicatorSettings.hide_scope]] === false;
  document.querySelector('#toggleDrawings').classList.toggle('active', hidden ||
    (indicatorSettings.hide_scope === 'all' && !drawingsVisible && indicatorSettings.indicators_visible === false && indicatorSettings.strategy_visible === false));
  document.querySelector('#favoriteTools').hidden = indicatorSettings.favorites_visible === false;
}
document.querySelector('#strategyVisibility').addEventListener('click', () => toggleChartVisibility('strategy', false));
document.querySelector('#toggleDrawings').addEventListener('click', () => toggleChartVisibility());
document.querySelector('#visibilityMenuButton').addEventListener('click', event => {
  event.stopPropagation(); const menu = document.querySelector('#visibilityMenu');
  menu.classList.toggle('show'); const rect = event.currentTarget.getBoundingClientRect();
  menu.style.left = `${rect.right+4}px`;menu.style.top = `${Math.min(rect.top,innerHeight-menu.offsetHeight-10)}px`;
});
document.querySelectorAll('[data-hide-scope]').forEach(button => button.addEventListener('click', () => {
  toggleChartVisibility(button.dataset.hideScope);document.querySelector('#visibilityMenu').classList.remove('show');
}));
document.addEventListener('click', event => {if(!event.target.closest('#visibilityMenu'))document.querySelector('#visibilityMenu').classList.remove('show');});
document.querySelector('#togglePanel').addEventListener('click', () => {
  document.querySelector('#rightPanel').classList.toggle('collapsed');
  indicatorSettings.sidebar_open = !document.querySelector('#rightPanel').classList.contains('collapsed');
  savePrototypeState();setTimeout(renderWorkspace, 190);
});
function removeChartObjects(scope) {
  const hiddenNotes=new Set(window.AplusPriceNote?.hidden(userObjects)||[]);
  const beforeRegression=userObjects,protectedRegression=new Set([
    ...(globalThis.window?.AplusRegression?.absent(userObjects)||[]),...hiddenNotes
  ]);
  if(!['drawings','indicators','all'].includes(scope))return;
  const eligible=new Set((globalThis.window?.AplusFibTime?.reachable(userObjects)||userObjects)
    .filter(o=>o.type!=='crossLine'||!crossLineClock()||crossLineAvailable(o)));
  if(scope!=='indicators' && window.aplusWorkspaceConfirmDelete?.([...eligible].filter(object=>
      !hiddenNotes.has(object) && (indicatorSettings.remove_locked || !(object.locked||indicatorSettings.lock_drawings)))) === false)return;
  rememberObjects();
  if(scope!=='indicators')userObjects=userObjects.filter(object=>!eligible.has(object)||(!indicatorSettings.remove_locked&&
    (object.locked||indicatorSettings.lock_drawings)));
  if(scope!=='drawings'){
    indicatorSettings.technical_studies=null;
    indicatorSettings.ema=false;indicatorSettings.volume=false;
    indicatorSettings.auto_vwap=null;
    if (indicatorSettings.extra_emas?.length) {
      indicatorSettings.extra_emas=[];
      calculateEma();
    }
  }
  if(scope!=='indicators'&&protectedRegression.size){
    const keep=new Set([...userObjects,...protectedRegression]);userObjects=beforeRegression.filter(o=>keep.has(o));
  }
  selectedId=null;document.querySelector('#selectedObject').classList.remove('visible');
  document.querySelector('#removeModal').classList.remove('show');
  if (scope!=='indicators' && globalThis.AplusPitchfork) userObjects=globalThis.AplusPitchfork.retainUnavailable(userObjects);
  savePrototypeState();updateObjectTree();renderWorkspace();
}
document.querySelectorAll('[data-remove-scope]').forEach(button=>button.addEventListener('click',()=>removeChartObjects(button.dataset.removeScope)));

const replaySpeeds = [10, 7, 5, 3, 1, .5, .3, .2, .1];

function dateAtOrBefore(value) {
  if (chartBoot.externalMarket && value?.length === 10) {
    const latestClosed = bars.findLastIndex(row => row.date.slice(0, 10) <= value &&
      Date.parse(row.closeDate) <= Date.now());
    return Math.max(0, latestClosed);
  }
  let index = bars.findIndex(row => row.date === value);
  if (index >= 0) return index;
  index = bars.findLastIndex(row => row.date <= value);
  return clamp(index < 0 ? 0 : index, 0, bars.length - 1);
}

function renderReplayCalendar() {
  const host = document.querySelector('#replayCalendar');
  const input = document.querySelector('#replayStartDate');
  const year = replayCalendarCursor.getFullYear();
  const month = replayCalendarCursor.getMonth();
  document.querySelector('#calendarMonth').textContent = `${year}年${month + 1}月`;
  const first = new Date(year, month, 1);
  const days = new Date(year, month + 1, 0).getDate();
  const mondayOffset = (first.getDay() + 6) % 7;
  const cells = ['一', '二', '三', '四', '五', '六', '日'].map(day => `<span>${day}</span>`);
  for (let blank = 0; blank < mondayOffset; blank += 1) cells.push('<span></span>');
  for (let day = 1; day <= days; day += 1) {
    const date = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
    const source=chartBoot.series?.daily||bars;
    const disabled = date < source[0].date || date > source.at(-1).date;
    cells.push(`<button data-replay-date="${date}" class="${input.value === date ? 'active' : ''}" ${disabled ? 'disabled' : ''}>${day}</button>`);
  }
  host.innerHTML = cells.join('');
  host.querySelectorAll('[data-replay-date]').forEach(button => button.addEventListener('click', () => {
    input.value = button.dataset.replayDate; renderReplayCalendar();
  }));
  document.querySelector('#calendarPrevious').disabled = `${year}-${String(month + 1).padStart(2, '0')}` <= bars[0].date.slice(0, 7);
  document.querySelector('#calendarNext').disabled = `${year}-${String(month + 1).padStart(2, '0')}` >= bars.at(-1).date.slice(0, 7);
}

function openReplayDatePicker() {
  if (linkedReplayCutoff) { showToast('请在发起回放的图格操作'); return; }
  const savedDate = chartBoot.production ? replayBookmarkDate : localStorage.getItem(`${tvStateKey}-replay-date`);
  const savedValue = localStorage.getItem(`${tvStateKey}-replay-index`);
  const savedIndex = savedValue === null ? Number.NaN : Number(savedValue);
  const preferredIndex = replayActive ? replayIndex : savedDate ? dateAtOrBefore(savedDate) : Number.isFinite(savedIndex) && savedIndex >= 0 ? savedIndex : bars.length - 1;
  const source=chartBoot.series?.daily||bars;
  const preferred=replayActive ? replayCutoffDate || bars[replayIndex].date : savedDate || bars[clamp(preferredIndex, 0, bars.length - 1)].date;
  const date=(preferred<source[0].date?source[0].date:preferred>source.at(-1).date?source.at(-1).date:preferred).slice(0,10);
  document.querySelector('#replayStartDate').min = source[0].date;
  document.querySelector('#replayStartDate').max = source.at(-1).date;
  document.querySelector('#replayStartDate').value = date;
  replayCalendarCursor = new Date(`${date}T00:00:00`);
  renderReplayCalendar(); openWorkspaceModal('replayStartModal');
}

function updateReplayUi() {
  document.querySelector('#replayDate').textContent = '选择日期';
  document.querySelector('#replayDatePicker').title = `当前回放：${replayCutoffDate || bars[replayIndex].date}`;
  const rank = {daily:0,weekly:1,monthly:2};
  if(replayIntervalUnit !== 'auto' && rank[replayIntervalUnit] > rank[activeTimeframeUnit])replayIntervalUnit='auto';
  const unit = replayIntervalUnit==='auto' ? activeTimeframeUnit : replayIntervalUnit;
  document.querySelector('#replayInterval').textContent = ({daily:'天',weekly:'周',monthly:'月'})[unit] || periodLabel(unit);
  document.querySelector('#replayPlay').innerHTML = replayPlaying
    ? '<svg viewBox="0 0 24 24"><path d="M8 4v16M16 4v16"/></svg>'
    : '<svg viewBox="0 0 24 24"><path d="m7 4 12 8-12 8Z"/></svg>';
  document.querySelector('#replayPlay').classList.toggle('playing', replayPlaying);
  document.querySelector('#replayPlay').title = replayPlaying ? '暂停 Shift + ↓' : '播放 Shift + ↓';
  document.querySelector('#replayPlay').setAttribute('aria-label',replayPlaying?'暂停回放':'播放回放');
  document.querySelector('#replaySpeed').textContent = `${replaySpeedValue}x`;
  updateReadout(bars[replayIndex]);
  document.querySelectorAll('.quote b').forEach(node => {node.textContent=chartPrice(bars[replayIndex].close);});
}

function stopReplayTimer() {
  clearInterval(replayTimer); replayTimer = null; replayPlaying = false; updateReplayUi();
}

function stepReplay() {
  if (linkedReplayCutoff) return;
  const unit = replayIntervalUnit === 'auto' ? activeTimeframeUnit : replayIntervalUnit;
  const next = AplusChartIndicators.nextReplayDate(chartBoot.series || {[activeTimeframeUnit]:bars},unit,
    replayCutoffDate || bars[replayIndex].date,chartBoot.seriesCloseDates);
  if (!next) { stopReplayTimer(); showToast('已到最后一根K线'); return; }
  replayCutoffDate=next;
  const frame=AplusChartIndicators.replayFrame(chartBoot.series || {[activeTimeframeUnit]:bars},activeTimeframeUnit,next,chartBoot.seriesCloseDates);
  bars.splice(0,bars.length,...frame.rows);replayIndex=frame.index;
  viewOffset = 0; calculateEma();updateReplayUi(); renderWorkspace();
}

function startReplayTimer() {
  if (linkedReplayCutoff) return;
  clearInterval(replayTimer); replayPlaying = true; updateReplayUi();
  replayTimer = setInterval(stepReplay, Math.max(90, Math.round(1000 / replaySpeedValue)));
}

function enterReplay(index, date = null) {
  clearInterval(replayTimer);replayTimer=null;
  if (!replayActive) preReplayView = { count: viewCount, offset: viewOffset, priceZoom, priceCenterOffset,
    timeframe:activeTimeframeUnit, ...window.aplusComparisonPriceView?.() };
  replayActive = true; replayIndex = clamp(index, 0, bars.length - 1); replayPlaying = false; viewOffset = 0;
  replayCutoffDate = chartBoot.seriesCloseDates?.[activeTimeframeUnit]?.[bars[replayIndex].date] || bars[replayIndex].date;
  const daily=chartBoot.series?.daily;
  if (chartBoot.externalMarket) {
    const lastClosed = bars.findLastIndex(row => Date.parse(row.closeDate) <= Date.now());
    if (lastClosed >= 0) replayIndex = Math.min(replayIndex, lastClosed);
    replayCutoffDate = bars[replayIndex].closeDate || bars[replayIndex].date;
  } else if (/^m\d+$/.test(activeTimeframeUnit)) {
    const unit = activeTimeframeUnit;
    const source = chartBoot.series?.[unit] || bars;
    const start = date && source.find(row=>row.date.slice(0,10)===date);
    replayCutoffDate = start?.date || replayCutoffDate;
    const frame = AplusChartIndicators.replayFrame(chartBoot.series || {[unit]:source},unit,
      replayCutoffDate,chartBoot.seriesCloseDates);
    bars.splice(0,bars.length,...frame.rows);replayIndex=frame.index;
  } else if(daily?.length){
    const requested=date||replayCutoffDate;
    replayCutoffDate=(daily.findLast(row=>row.date<=requested)||daily[0]).date;
    const frame=AplusChartIndicators.replayFrame(chartBoot.series,activeTimeframeUnit,replayCutoffDate,chartBoot.seriesCloseDates);
    bars.splice(0,bars.length,...frame.rows);replayIndex=frame.index;
  }
  finishReplayEntry();
  showToast(`回放从 ${replayCutoffDate} 开始；未来K线已隐藏`);
}

function finishReplayEntry() {
  window.aplusPaperReplayEntered?.(replayCutoffDate);
  viewCount = Math.min(DEFAULT_VISIBLE_BARS, replayIndex + 1);
  replayBar.classList.add('visible');
  document.querySelector('#replayWatermark').classList.add('visible');
  document.querySelector('#replayModeBadge').classList.add('visible');
  document.querySelector('#startReplay').classList.add('active-box');
  document.querySelector('#rightPanel').classList.add('replay-context');
  chartNavControls.classList.remove('visible');
  closeWorkspaceModal();calculateEma();updateReplayUi(); renderWorkspace();
}

function leaveReplay(saveChoice = true) {
  stopReplayTimer();
  if (saveChoice !== false && !linkedReplayCutoff && document.querySelector('#saveReplayChoice').checked) {
    replayBookmarkDate=replayCutoffDate || bars[replayIndex].date;
    localStorage.setItem(`${tvStateKey}-replay-date`, replayCutoffDate || bars[replayIndex].date);
  } else if (saveChoice !== false && !linkedReplayCutoff) {
    replayBookmarkDate=null;localStorage.removeItem(`${tvStateKey}-replay-date`);
    localStorage.removeItem(`${tvStateKey}-replay-index`);
  }
  replayActive = false; replayIndex = bars.length - 1;
  replayCutoffDate = null;
  if(chartBoot.series?.[activeTimeframeUnit])bars.splice(0,bars.length,...structuredClone(chartBoot.series[activeTimeframeUnit]));
  if (preReplayView?.timeframe && preReplayView.timeframe !== activeTimeframeUnit) switchProductionTimeframe(preReplayView.timeframe, false);
  replayBar.classList.remove('visible');
  document.querySelector('#replayWatermark').classList.remove('visible');
  document.querySelector('#replayModeBadge').classList.remove('visible');
  document.querySelector('#startReplay').classList.remove('active-box');
  document.querySelector('#rightPanel').classList.remove('replay-context');
  if (preReplayView) {
    viewCount = preReplayView.count; viewOffset = preReplayView.offset;
    priceZoom = preReplayView.priceZoom; priceCenterOffset = preReplayView.priceCenterOffset;
  }
  updateReadout(bars.at(-1));
  document.querySelectorAll('.quote b').forEach(node => {node.textContent=chartPrice(bars.at(-1).close);});
  closeWorkspaceModal();calculateEma();renderWorkspace();
  if (saveChoice !== false) savePrototypeState();
  showToast('已退出K线回放');
}

function setLinkedReplayClock(cutoff) {
  const curtain = document.querySelector('#linkedReplayCurtain');
  window.aplusChartDataWindow?.endHold();
  if (!cutoff) {
    const wasLinked = linkedReplayCutoff !== null;
    linkedReplayCutoff = null;
    curtain.hidden = true;
    document.body.classList.remove('linked-replay-follower');
    document.body.classList.remove('linked-replay-pending');
    if (wasLinked && replayActive) leaveReplay(false);
    else window.aplusChartDataWindow?.refresh();
    return;
  }
  const frame = AplusChartIndicators.linkedReplayFrame(chartBoot.series || {}, activeTimeframeUnit,
    cutoff, chartBoot.seriesCloseDates);
  linkedReplayCutoff = cutoff;
  document.body.classList.add('linked-replay-follower');
  document.body.classList.toggle('linked-replay-pending', frame.index < 0);
  curtain.hidden = frame.index >= 0;
  if (frame.index < 0) {
    curtain.textContent = `同步回放 · ${cutoff} · 当前周期暂无该时点可用K线`;
    window.aplusChartDataWindow?.refresh();
    return;
  }
  clearInterval(replayTimer);
  replayTimer = null;
  replayPlaying = false;
  if (!replayActive) {
    preReplayView = {count:viewCount, offset:viewOffset, priceZoom, priceCenterOffset, timeframe:activeTimeframeUnit,
      ...window.aplusComparisonPriceView?.()};
  }
  replayActive = true;
  replayCutoffDate = /^m\d+$/.test(activeTimeframeUnit) || chartBoot.externalMarket
    ? cutoff : AplusChartIndicators.replayDayAtClock(cutoff);
  replayIndex = frame.index;
  viewOffset = 0;
  bars.splice(0, bars.length, ...frame.rows);
  finishReplayEntry();
}

document.querySelector('#startReplay').addEventListener('click', openReplayDatePicker);
document.querySelector('#replayDatePicker').addEventListener('click', openReplayDatePicker);
document.querySelector('#replayModeBadge').addEventListener('click', openReplayDatePicker);
document.querySelector('#replayFirstDate').addEventListener('click', () => {
  const first=(chartBoot.series?.daily||bars)[0].date;
  document.querySelector('#replayStartDate').value=first;
  replayCalendarCursor = new Date(`${first}T00:00:00`); renderReplayCalendar();
});
document.querySelector('#replayStartDate').addEventListener('change', event => {
  replayCalendarCursor = new Date(`${event.target.value}T00:00:00`); renderReplayCalendar();
});
document.querySelector('#calendarPrevious').addEventListener('click', () => { replayCalendarCursor.setMonth(replayCalendarCursor.getMonth() - 1); renderReplayCalendar(); });
document.querySelector('#calendarNext').addEventListener('click', () => { replayCalendarCursor.setMonth(replayCalendarCursor.getMonth() + 1); renderReplayCalendar(); });
document.querySelector('#confirmReplayStart').addEventListener('click', () => {
  const date=document.querySelector('#replayStartDate').value;enterReplay(dateAtOrBefore(date),date);
});
document.querySelector('#replayPlay').addEventListener('click', () => replayPlaying ? stopReplayTimer() : startReplayTimer());
document.querySelector('#replayStep').addEventListener('click', () => { stopReplayTimer(); stepReplay(); });
document.querySelector('#replayToLatest').addEventListener('click', () => {
  if (linkedReplayCutoff) return;
  stopReplayTimer();replayIndex = bars.length - 1;
  if(chartBoot.series?.[activeTimeframeUnit])bars.splice(0,bars.length,...structuredClone(chartBoot.series[activeTimeframeUnit]));
  replayIndex=bars.length-1;
  if (chartBoot.externalMarket) {
    const lastClosed = bars.findLastIndex(row => Date.parse(row.closeDate) <= Date.now());
    if (lastClosed >= 0) replayIndex = lastClosed;
  }
  replayCutoffDate = (chartBoot.externalMarket ? bars[replayIndex].closeDate :
      /^m\d+$/.test(activeTimeframeUnit) ? bars[replayIndex].date : chartBoot.series?.daily?.at(-1).date)
    || chartBoot.seriesCloseDates?.[activeTimeframeUnit]?.[bars[replayIndex].date] || bars[replayIndex].date;
  viewOffset = 0;calculateEma();updateReplayUi();renderWorkspace();showToast('已更新到最后一根K线');
});
const replayIntervalMenu=document.querySelector('#replayIntervalMenu');
document.querySelector('#replayInterval').addEventListener('click',event=>{
  event.stopPropagation();
  const rank={daily:0,weekly:1,monthly:2}, names={auto:'自动选择',daily:'1天',weekly:'1周',monthly:'1月'};
  const options=['auto',...Object.keys(rank).filter(unit=>rank[unit]<=rank[activeTimeframeUnit] &&
    (unit===activeTimeframeUnit || chartBoot.series?.daily?.length))];
  replayIntervalMenu.innerHTML=options.map(unit=>`<button role="menuitemradio" aria-checked="${unit===replayIntervalUnit}" data-replay-interval="${unit}" class="${unit===replayIntervalUnit?'active':''}">${names[unit]}<span>${unit===replayIntervalUnit?'✓':''}</span></button>`).join('')+
    '<small class="replay-source-note">日内周期待接入真实分钟行情</small>';
  replayIntervalMenu.querySelectorAll('[data-replay-interval]').forEach(button=>button.addEventListener('click',()=>{
    stopReplayTimer();replayIntervalUnit=button.dataset.replayInterval;replayIntervalMenu.classList.remove('visible');
    document.querySelector('#replayInterval').setAttribute('aria-expanded','false');updateReplayUi();
  }));
  const visible=replayIntervalMenu.classList.toggle('visible');
  event.currentTarget.setAttribute('aria-expanded',String(visible));
});
document.addEventListener('click',event=>{if(!event.target.closest('#replayIntervalMenu')&&!event.target.closest('#replayInterval')){
  replayIntervalMenu.classList.remove('visible');document.querySelector('#replayInterval').setAttribute('aria-expanded','false');
}});
document.querySelector('#exitReplay').addEventListener('click', () => openWorkspaceModal('replayExitModal'));
document.querySelector('#leaveReplay').addEventListener('click', leaveReplay);

const replaySpeedMenu = document.querySelector('#replaySpeedMenu');
replaySpeedMenu.innerHTML = replaySpeeds.map(speed => `<button data-replay-speed="${speed}" class="${speed === 1 ? 'active' : ''}"><b>${speed}x</b><small>${speed >= 1 ? `每1秒更新${speed}次` : `每${Math.round(1 / speed)}秒更新1次`}</small></button>`).join('');
document.querySelector('#replaySpeed').addEventListener('click', event => { event.stopPropagation(); replaySpeedMenu.classList.toggle('visible'); });
replaySpeedMenu.querySelectorAll('[data-replay-speed]').forEach(button => button.addEventListener('click', () => {
  replaySpeedValue = Number(button.dataset.replaySpeed);
  replaySpeedMenu.querySelectorAll('button').forEach(item => item.classList.toggle('active', item === button));
  replaySpeedMenu.classList.remove('visible');
  if (replayPlaying) startReplayTimer(); else updateReplayUi();
}));
document.addEventListener('click', event => { if (!event.target.closest('.replay-speed-wrap')) replaySpeedMenu.classList.remove('visible'); });
function cleanSnapshotCanvas() {
  if(typeof flushWorkspaceRender==='function')flushWorkspaceRender();
  const selection=selectedId;selectedId=null;renderWorkspace('overlay');
  try {const result=document.createElement('canvas'),ratio=window.devicePixelRatio||1;
    const narrow=canvas.width/ratio<800,header=narrow?68:50;
    result.width=canvas.width;result.height=canvas.height+Math.round(header*ratio);
    const ctx=result.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);
    ctx.fillStyle=css('--bg');ctx.fillRect(0,0,result.width/ratio,result.height/ratio);
    const movementCanvas=window.aplusPriceMovementCanvas?.();
    const background=movementCanvas || (typeof baseCanvas==='undefined'||!baseCanvas?canvas:baseCanvas);
    ctx.drawImage(background,0,header,canvas.width/ratio,canvas.height/ratio);
    if(!movementCanvas&&background!==canvas)ctx.drawImage(canvas,0,header,canvas.width/ratio,canvas.height/ratio);
    if(!movementCanvas&&typeof foregroundCanvas!=='undefined'&&foregroundCanvas)ctx.drawImage(foregroundCanvas,0,header,canvas.width/ratio,canvas.height/ratio);
    ctx.fillStyle='#d1d4dc';ctx.font='12px "Microsoft YaHei",sans-serif';ctx.textAlign='left';
    ctx.fillText(document.querySelector('.instrument-title b').textContent,10,20);
    ctx.font='11px "Microsoft YaHei",sans-serif';
    ctx.fillText(document.querySelector('.ohlc').textContent,narrow?10:300,narrow?38:20);
    const asof=replayActive?`回放截至 ${replayCutoffDate || bars[replayIndex].date}`:`行情截至 ${bars.at(-1).date}`;
    const provenance=[asof,chartBoot.source,chartBoot.adjustment].filter(Boolean).join(' · ');
    ctx.fillStyle='#9a9ca3';ctx.fillText(provenance,10,narrow?56:38);
    if(!movementCanvas&&indicatorSettings.ema&&indicatorSettings.indicators_visible!==false&&indicatorSettings['ema_'+activeTimeframeUnit]!==false){const rect=document.querySelector('.indicator-legend').getBoundingClientRect(),plot=wrap.getBoundingClientRect();
      const name=indicatorSettings.ema_inputs===false?'EMA':`EMA ${indicatorSettings.ema_length} ${indicatorSettings.ema_source}`;
      const value=indicatorSettings.ema_values===false?'':document.querySelector('.ema-value').textContent;
      ctx.fillStyle=indicatorSettings.ema_color;ctx.fillText(`${name}  ${value}`,rect.left-plot.left,rect.top-plot.top+header+14);}
    return result;
  } finally {selectedId=selection;renderWorkspace('overlay');}
}

async function copyCurrentChartSnapshot() {
  const snapshotCanvas = cleanSnapshotCanvas();
  const preview = snapshotCanvas.toDataURL('image/png');
  document.querySelector('#snapshotImage').src = preview;
  try {
    if(chartBoot.production && window.pywebview?.api?.copy_snapshot){
      await window.pywebview.api.copy_snapshot(preview);
      showToast('当前缩放范围的完整图表已复制到剪贴板');return;
    }
    const blob = await new Promise(resolve => snapshotCanvas.toBlob(resolve, 'image/png'));
    if (!blob || !navigator.clipboard || typeof ClipboardItem === 'undefined') throw new Error('clipboard unavailable');
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
    showToast('当前缩放范围的完整图表已复制到剪贴板');
  } catch (_) {
    openWorkspaceModal('snapshotModal');
    showToast('浏览器未开放图片剪贴板；可在预览中保存 PNG');
  }
}
document.querySelector('#snapshot').addEventListener('click', copyCurrentChartSnapshot);
async function localChartSnapshot(action) {
  if (!bars.length || !window.pywebview?.api?.local_snapshot) return;
  try {
    const result=await window.pywebview.api.local_snapshot(
      cleanSnapshotCanvas().toDataURL('image/png'), action, chartBoot.sessionToken ?? null
    );
    if (!result?.ok) throw new Error('snapshot action failed');
    showToast(action==='link' ? '已复制本地图片链接，仅本机可打开' : '已在浏览器打开活动图图片');
  } catch (_) { showToast('快照操作失败，请重试或下载图片'); }
}
async function downloadChartSnapshot(preview) {
  if (!bars.length) return;
  const day=replayActive?replayCutoffDate||bars[replayIndex].date:bars.at(-1).date;
  const filename=`Aplus-${chartBoot.displaySymbol || 'chart'}-${String(day).slice(0,10)}.png`;
  const png=preview || cleanSnapshotCanvas().toDataURL('image/png');
  if (chartBoot.production && window.pywebview?.api?.save_snapshot) {
    try {
      const result=await window.pywebview.api.save_snapshot(png,filename,chartBoot.sessionToken ?? null);
      if (result?.ok) showToast('活动图 PNG 已保存');
    } catch (_) { showToast('图表快照未能保存，请选择可写目录重试'); }
    return;
  }
  const link=document.createElement('a');link.download=filename;link.href=png;link.click();
}
document.querySelector('#downloadSnapshot').addEventListener('click', () => {
  downloadChartSnapshot(document.querySelector('#snapshotImage').src);closeWorkspaceModal();
});
document.querySelectorAll('.candidate').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('.candidate').forEach(item => item.classList.remove('active')); button.classList.add('active'); if (!button.textContent.includes('升达林业')) showToast('静态原型仅嵌入 002259 真实日线');
}));
document.querySelectorAll('.panel-tabs button[data-panel]').forEach(button => button.addEventListener('click', () => {
  if (chartBoot.production) return;
  document.querySelectorAll('.panel-tabs button[data-panel]').forEach(item => item.classList.toggle('active', item === button));
  document.querySelector('.panel-context span').textContent = button.dataset.panel === 'watch' ? '我的自选 · 3' : 'GAP H2 · 2026-09-30';
  showToast(button.dataset.panel === 'watch' ? '已切换到自选标的，主图保持不变' : '已切换到策略匹配，主图保持可操作');
}));

function restoreIndicatorSettings(snapshot) {
  const oldChartType = indicatorSettings.chart_type;
  Object.keys(indicatorSettings).filter(key=>!(key in snapshot)).forEach(key=>delete indicatorSettings[key]);
  Object.assign(indicatorSettings,snapshot);
  if(typeof setChartCursor==='function'){
    indicatorSettings.cursor_mode=preferredChartCursor();
    setChartCursor(indicatorSettings.cursor_mode,false);
  }
  if (oldChartType !== indicatorSettings.chart_type && typeof syncChartTypeButtons === 'function') {
    syncChartTypeButtons();
    const row = bars[Math.min(replayIndex,bars.length-1)];
    if (row) updateReadout(row);
  }
}

document.querySelector('#undoAction').addEventListener('click', () => {
  if (!undoStack.length) { showToast('没有可撤销的图形操作'); return; }
  redoStack.push(structuredClone(userObjects)); userObjects = undoStack.pop(); selectedId = null;
  indicatorRedoStack.push(structuredClone(indicatorSettings));
  if (indicatorUndoStack.length) restoreIndicatorSettings(indicatorUndoStack.pop());
  magnetEnabled=indicatorSettings.magnet!==false;drawingsVisible=indicatorSettings.drawings_visible!==false;
  calculateEma();syncWorkspaceControls();
  document.querySelector('#selectedObject').classList.remove('visible'); savePrototypeState(); updateUndoButtons(); updateObjectTree(); renderWorkspace(); showToast('已撤销图形操作');
});
document.querySelector('#redoAction').addEventListener('click', () => {
  if (!redoStack.length) { showToast('没有可重做的图形操作'); return; }
  undoStack.push(structuredClone(userObjects)); userObjects = redoStack.pop(); selectedId = null;
  indicatorUndoStack.push(structuredClone(indicatorSettings));
  if (indicatorRedoStack.length) restoreIndicatorSettings(indicatorRedoStack.pop());
  magnetEnabled=indicatorSettings.magnet!==false;drawingsVisible=indicatorSettings.drawings_visible!==false;
  calculateEma();syncWorkspaceControls();
  document.querySelector('#selectedObject').classList.remove('visible'); savePrototypeState(); updateUndoButtons(); updateObjectTree(); renderWorkspace(); showToast('已重做图形操作');
});

function updateReferenceReadout() {
  if (!chartBoot.production) return;
  const node=document.querySelector('#referenceQuote');
  if (!node) return;
  const latest=bars[Math.min(replayIndex,bars.length-1)];
  const minute=/^m\d+$/.test(activeTimeframeUnit);
  const reference=!replayActive&&!minute&&chartBoot.dailyReference;
  const label=replayActive?'回放收盘参考':reference?'最新参考价':minute?'末柱收盘参考':'收盘参考';
  const asof=reference?chartBoot.dailyReference.quote_time:latest.date;
  node.textContent=`${label} ${chartPrice(latest.close)} · ${asof}`;
  node.title=`${node.textContent}；只读参考，不是买卖盘报价`;
  node.hidden=false;
}

function applyProductionContext() {
  if (!chartBoot.production) return;
  document.body.classList.add('chart-production');
  const latest = chartBoot.latest || bars.at(-1);
  const display = chartBoot.displaySymbol || chartBoot.symbol;
  const market = chartBoot.marketLabel || (String(chartBoot.symbol || '').startsWith('sh.') ? '沪' : '深');
  if (chartBoot.quoteCurrency) document.querySelector('.currency').textContent = chartBoot.quoteCurrency;
  document.title = `A++ 图表工作区 · ${chartBoot.name} ${display}`;
  document.querySelector('.symbol-pill b').textContent = display;
  document.querySelector('.instrument-title b').textContent = `${chartBoot.name} · ${periodLabel(chartBoot.timeframe)} · ${market === '沪' ? 'SSE' : 'SZSE'}`;
  refreshSeriesTitle(chartBoot.timeframe);
  document.querySelector('.exchange-dot').textContent = market;
  ['open', 'high', 'low', 'close'].forEach(key => { document.querySelector(`#${key}Value`).textContent = chartPrice(latest[key]); });
  const change = bars.length > 1 ? Number(latest.close) - Number(bars.at(-2).close) : 0;
  const pct = bars.length > 1 && Number(bars.at(-2).close) ? change / Number(bars.at(-2).close) * 100 : 0;
  const changeNode = document.querySelector('.ohlc .positive');
  changeNode.textContent = `${change >= 0 ? '+' : ''}${chartPrice(change)} (${change >= 0 ? '+' : ''}${pct.toFixed(2)}%)`;
  changeNode.className = change >= 0 ? 'positive' : 'negative';
  document.querySelector('.quote.sell b').textContent = chartPrice(latest.close);
  document.querySelector('.quote.buy b').textContent = chartPrice(latest.close);
  document.querySelectorAll('.quote span').forEach(label => label.textContent = '收盘参考');
  document.querySelector('.quote-buttons small').textContent = '非买卖盘报价';
  document.querySelector('.quote-buttons').hidden=true;
  updateReferenceReadout();
  updateReadout(bars[Math.min(replayIndex, bars.length - 1)]);
  document.querySelector('.panel-context span').textContent = `${chartBoot.contextTitle} · ${String(latest.date).slice(0, 10)}`;
  document.querySelector('.panel-tabs [data-panel="strategy"]').textContent = chartBoot.contextTitle;
  document.querySelector('.candidate-list').innerHTML = `<button class="candidate active"><span class="badge ${market === '沪' ? 'sh' : 'sz'}">${market}</span><span class="candidate-name"><b></b><small></small></span><span class="candidate-price"><b></b><small></small></span></button>`;
  const candidate = document.querySelector('.candidate-list .candidate');
  candidate.querySelector('.candidate-name b').textContent = chartBoot.name;
  candidate.querySelector('.candidate-name small').textContent = `${display} · ${chartBoot.strategyType ? chartBoot.strategyType.replace('STRATEGY_', '') : chartBoot.contextTitle}`;
  candidate.querySelector('.candidate-price b').textContent = chartPrice(latest.close);
  candidate.querySelector('.candidate-price small').textContent = `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`;
  candidate.querySelector('.candidate-price small').className = pct >= 0 ? 'positive' : 'negative';
  const evidence = chartBoot.evidence || {};
  const entry = Number(evidence.entry_plan_price ?? evidence.entry);
  const stop = Number(evidence.sl1_plan_price ?? evidence.stop);
  const target = Number(evidence.mm_target ?? evidence.target);
  const card = document.querySelector('.decision-card');
  if ([entry, stop, target].every(Number.isFinite)) {
    card.querySelector('.decision-title span').textContent = chartBoot.contextKind === 'watch' ? '关注计划证据' : '次日挂单机会';
    card.querySelector('.decision-title b').textContent = evidence.pending_state === 'PENDING' ? '待挂' : (evidence.pending_state || '只读');
    const values = card.querySelectorAll('dd');
    [entry, stop, target].forEach((value, index) => { values[index].textContent = chartPrice(value); });
    const risk = entry > stop ? (entry - stop) / entry * 100 : Number(evidence.initial_risk_pct || 0);
    const reward = entry > stop ? (target - entry) / (entry - stop) : Number(evidence.mm_r_multiple || 0);
    const spans = card.querySelectorAll('.risk-line span');
    spans[0].textContent = `风险 ${risk.toFixed(2)}%`; spans[1].textContent = `收益 ${reward.toFixed(2)}R`;
  } else if ((chartBoot.holdingLevels || []).length) {
    card.querySelector('.decision-title span').textContent = chartBoot.contextTitle;
    card.querySelector('.decision-title b').textContent = '账本只读';
    card.querySelector('dl').innerHTML = chartBoot.holdingLevels.slice(0, 3).map(level => `<div><dt>${escapeChartHtml(level.label)}</dt><dd>${chartPrice(level.value)}</dd></div>`).join('');
    card.querySelector('.risk-line').textContent = '实际成交与参考水平来自本机账本';
  } else {
    card.querySelector('.decision-title span').textContent = chartBoot.contextTitle;
    card.querySelector('.decision-title b').textContent = '只读';
    card.querySelector('dl').innerHTML = '<div><dt>行情</dt><dd>真实日线</dd></div>';
    card.querySelector('.risk-line').textContent = '当前没有可显示的计划价位';
  }
  const alertSymbol = document.querySelector('#alertModal .select-row b');
  if (alertSymbol) alertSymbol.textContent = `${chartBoot.name} · ${display}`;
  document.querySelector('#alertPrice').value = chartPrice(latest.close);
  document.querySelector('#alertPrice').step = chartBoot.priceStep || 'any';
  document.querySelector('#alertUpper').step = chartBoot.priceStep || 'any';
  document.querySelector('#alertLower').step = chartBoot.priceStep || 'any';
  document.querySelector('#alertName').value = `${display} 穿越 ${chartPrice(latest.close)}`;
  document.querySelectorAll('.timeframes button[data-timeframe]').forEach(button => button.classList.toggle('active', button.dataset.timeframe === chartBoot.timeframe));
  activeTimeframeUnit = chartBoot.timeframe;
  paintPeriodFavorites();
  userObjects.forEach(object=>chartCoordinates.projectObject(object,bars,activeTimeframeUnit));
  restoreInitialView(initialPrototypeState.timeframe || chartBoot.timeframe);
}

const drawingToolShortcuts = new Map([['t','trend'], ['h','ray'], ['f','fib'], ['r','rectangle']]);
const officialDrawingShortcuts = new Map([['t','trend'], ['h','horizontal'], ['v','vertical'], ['j','ray'], ['f','fib'], ['Shift+r','rectangle']]);
window.addEventListener('keydown', event => {
  if (typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff &&
      !document.querySelector('#linkedReplayCurtain').hidden) return;
  const editingText=event.target.matches?.('input,textarea,select,[contenteditable="true"]');
  const modalOpen=document.querySelector('#modalBackdrop').classList.contains('show') || Boolean(document.querySelector('dialog[open]'));
  if(!editingText&&!modalOpen){
    const control=event.ctrlKey||event.metaKey;
    const official = event.altKey && !control && !gesture && !event.repeat && !event.isComposing &&
      officialDrawingShortcuts.get((event.shiftKey ? 'Shift+' : '') + event.key.toLowerCase());
    if (official) { event.preventDefault(); startTool(official); return; }
    if(event.altKey&&!control&&!event.shiftKey&&!gesture&&!event.repeat&&!event.isComposing&&!activeDrawingTool&&
        event.key.toLowerCase()==='c'&&hoverPoint&&!document.querySelector('.chart-context-menu.show')){
      const v=canvas._view,p=hoverPoint;
      if(v&&p.x>=v.left&&p.x<=v.width-v.right&&p.y>=v.top&&p.y<=v.top+v.plotHeight&&
          !indicatorSettings.lock_drawings&&crossLinePoint(p)){
        event.preventDefault();startTool('crossLine');placeDrawing(p);return;
      }
    }
    if(chartBoot.workspace && window.pywebview?.api?.request_workspace_shortcut){
      const shortcut = control && event.key.toLowerCase()==='k' ? 'search' :
        event.key==='F11' ? 'fullscreen' :
        event.key==='Escape' && !activeDrawingTool && !gesture && !document.querySelector('.chart-context-menu.show')
          ? 'leaveFullscreen' : null;
      if(shortcut){
        window.pywebview.api.request_workspace_shortcut(shortcut,chartBoot.sessionToken).catch(()=>{});
        if(shortcut!=='leaveFullscreen'){event.preventDefault();return;}
      }
    }
    if(event.altKey&&event.key.toLowerCase()==='g'){event.preventDefault();openGoToDate();return;}
    if(event.altKey&&event.key.toLowerCase()==='l'){event.preventDefault();toggleLogPriceScale();return;}
    if(event.altKey&&!control&&!event.shiftKey&&!gesture&&event.key.toLowerCase()==='i'){
      event.preventDefault();
      if(!event.repeat&&!event.isComposing)setChartDisplayOption('inverted_scale',!indicatorSettings.inverted_scale);
      return;
    }
    if(event.altKey&&event.key.toLowerCase()==='r'){event.preventDefault();resetChartView();return;}
    if(event.altKey&&event.key.toLowerCase()==='a'){event.preventDefault();document.querySelector('#openAlert').click();return;}
    if(control&&event.shiftKey&&event.key.toLowerCase()==='s'){event.preventDefault();document.querySelector('#snapshot').click();return;}
    if(chartBoot.workspace && event.altKey && event.key.toLowerCase()==='s'){
      event.preventDefault();
      if(control)downloadChartSnapshot();else localChartSnapshot('link');
      return;
    }
    if(replayActive&&event.shiftKey&&event.key==='ArrowDown'){event.preventDefault();replayPlaying?stopReplayTimer():startReplayTimer();return;}
    if(replayActive&&event.shiftKey&&event.key==='ArrowRight'){event.preventDefault();stopReplayTimer();stepReplay();return;}
    if(control&&['ArrowUp','ArrowDown'].includes(event.key)){event.preventDefault();zoomAround(event.key==='ArrowUp'?.8:1.25,1);return;}
    if(!event.shiftKey&&!event.altKey&&['ArrowLeft','ArrowRight'].includes(event.key)){
      event.preventDefault();panChart((event.key==='ArrowLeft'?1:-1)*(control?Math.max(1,Math.round(viewCount*.12)):1));return;
    }
  }
  if((event.ctrlKey||event.metaKey)&&!editingText&&!modalOpen){
    if(event.key.toLowerCase()==='z'){event.preventDefault();document.querySelector(event.shiftKey?'#redoAction':'#undoAction').click();return;}
    if(event.key.toLowerCase()==='y'){event.preventDefault();document.querySelector('#redoAction').click();return;}
  }
  const tool = drawingToolShortcuts.get(event.key.toLowerCase());
  if (tool && !editingText && !event.target.isContentEditable && !modalOpen && !gesture &&
      !event.defaultPrevented && !event.isComposing && !event.repeat &&
      !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey &&
      !document.querySelector('.chart-context-menu.show')) {
    event.preventDefault();
    startTool(tool, document.querySelector(`[data-tool="${tool}"]`));
    return;
  }
  if (replayActive && event.shiftKey && (event.key === '+' || event.key === '=')) {
    event.preventDefault(); replayPlaying ? stopReplayTimer() : startReplayTimer(); return;
  }
  if (event.key === 'Escape') {
    const menus=document.querySelectorAll('.chart-context-menu.show');
    if(menus.length){menus.forEach(menu=>menu.classList.remove('show'));return;}
    if(!modalOpen&&!editingText&&finishPath()){event.preventDefault();return;}
    const cancellingTool=Boolean(activeDrawingTool||gesture||rulerMeasurement||cursorMode==='eraser');
    cancelChartGesture();
    rulerMeasurement=null;
    draftAnchor = null; draftCursor = null; draftPoints = []; activeDrawingTool = null; hideZoomSelection();
    if(objectSettingsSnapshot)closeObjectSettings(true);else closeWorkspaceModal();
    exitDrawingMode();if(cancellingTool)setChartCursor('arrow');renderWorkspace('overlay');
  }
  if (!editingText && (event.key === 'Delete' || event.key === 'Backspace') && selectedId && !document.querySelector('#modalBackdrop').classList.contains('show')) {event.preventDefault();document.querySelector('#quickDelete').click();}
});

function fitFavoriteToolbar() {
  const toolbar=document.querySelector('#favoriteTools');if(toolbar.hidden)return;
  if(!favoriteToolbarMoved){toolbar.style.left='';toolbar.style.top='';}
  toolbar.style.left=`${clamp(toolbar.offsetLeft,4,Math.max(4,wrap.clientWidth-toolbar.offsetWidth-4))}px`;
  toolbar.style.top=`${clamp(toolbar.offsetTop,4,Math.max(4,wrap.clientHeight-toolbar.offsetHeight-43))}px`;
}
function fitSelectedToolbar() {
  const toolbar=document.querySelector('#selectedObject');if(!toolbar.classList.contains('visible'))return;
  toolbar.style.left=`${clamp(toolbar.offsetLeft,4,Math.max(4,wrap.clientWidth-toolbar.offsetWidth-4))}px`;
  toolbar.style.top=`${clamp(toolbar.offsetTop,4,Math.max(4,wrap.clientHeight-toolbar.offsetHeight-43))}px`;
}
const workspaceResize = new ResizeObserver(() => {fitFavoriteToolbar();fitSelectedToolbar();scheduleWorkspaceRender('all');});
workspaceResize.observe(wrap);
applyProductionContext();
setChartCursor(preferredChartCursor(),false);
if (!chartBoot.production) restoreInitialView(initialPrototypeState.timeframe || 'daily');
// Start in the requested unit after applyProductionContext restored drawings.
if(chartBoot.production && chartBoot.startTimeframe && chartBoot.series?.[chartBoot.startTimeframe]?.length)
  switchProductionTimeframe(chartBoot.startTimeframe,false);
calculateEma();
updateObjectTree(); renderWorkspace();
updateUndoButtons();

const initialState = new URLSearchParams(location.search).get('state');
if (initialState === 'alert') openWorkspaceModal('alertModal');
if (initialState === 'object') { selectedId = userObjects[1]?.id || userObjects[0]?.id; selectObject(selectedId, wrap.clientWidth * .55, 220); openObjectSettings(); }
if (initialState === 'replay') document.querySelector('#startReplay').click();
if (initialState === 'snapshot') document.querySelector('#snapshot').click();
