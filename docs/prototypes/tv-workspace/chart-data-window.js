(() => {
  const panel = document.getElementById('chartDataWindow');
  const selection = document.getElementById('chartDataSelection');
  const values = document.getElementById('chartDataValues');
  const closeButton = document.getElementById('closeChartDataWindow');
  let hovered = null;
  let autoVwap = null;
  const floating = document.getElementById('floatingChartData');
  const floatingSelection = floating.querySelector('p');
  const floatingValues = floating.querySelector('dl');
  let held = null;
  let holdTimer = null;

  const price = (value, precision) => Number.isFinite(value) ? chartPrice(value, precision) : '—';
  function addPrices(fields, row, prefix = '') {
    for (const [label, key] of [['开盘', 'open'], ['最高', 'high'], ['最低', 'low'], ['收盘', 'close']]) {
      fields.push([prefix + label, price(row[key])]);
    }
  }

  function readout(index, last, cursorLabel) {
    const row = bars[index];
    const heading = row
      ? [chartBoot.displaySymbol || chartBoot.symbol, periodLabel(activeTimeframeUnit),
          row.date.replace('T', ' '), replayActive ? '回放' : '', cursorLabel].filter(Boolean).join(' · ')
      : '当前周期没有可读行情';
    const fields = [];
    if (row) {
      const average = heikinAshiAt(index);
      addPrices(fields, row, average ? '原始' : '');
      if (average) addPrices(fields, average, '平均 K ');
      const earlier = bars[index - 1]?.close;
      const change = earlier > 0 ? row.close - earlier : null;
      const changeLabel = change === null ? '—' :
        `${change > 0 ? '+' : ''}${price(change)} (${(change / earlier * 100).toFixed(2)}%)`;
      fields.push(['涨跌', changeLabel], ['成交量', formatBarVolume(row.volume, row.volumePartial)]);
      appendIndicators(fields, index, last);
      for (const {label, values: series} of window.aplusTechnicalPanes?.readouts() ?? []) {
        const value = series[index];
        fields.push([label, Number.isFinite(value) ? String(value) : '—']);
      }
      for (const {label, closes} of window.aplusComparisonColumns?.() ?? []) {
        const value = closes?.get(row.date);
        fields.push([label, Number.isFinite(value) ? String(value) : '—']);
      }
    }

    return {heading, fields};
  }

  function display(title, list, {heading, fields}) {
    if (title.textContent !== heading) title.textContent = heading;
    const signature = JSON.stringify(fields);
    if (signature === list.dataset.readout) return;
    list.dataset.readout = signature;
    list.replaceChildren(...fields.map(([label, value]) => {
      const line = document.createElement('div');
      const term = document.createElement('dt');
      const detail = document.createElement('dd');
      term.textContent = label;
      detail.textContent = value;
      line.append(term, detail);
      return line;
    }));
  }

  function refresh() {
    if (panel.hidden && floating.hidden) return;
    const last = document.body.classList.contains('linked-replay-pending') ? -1 : Math.min(replayIndex, bars.length - 1);
    const valid = point => point && point.identity === chartBoot.identity && point.unit === activeTimeframeUnit &&
      point.index <= last && bars[point.index]?.date === point.date;
    if (!panel.hidden) {
      if (!valid(hovered)) hovered = null;
      display(selection, values, readout(hovered?.index ?? last, last, hovered ? '光标所指' : '末根可见'));
    }
    if (floating.hidden) return;
    if (!valid(held)) { endHold(); return; }
    display(floatingSelection, floatingValues, readout(held.index, last, '光标所指'));
    const {clientWidth, clientHeight} = floating.parentElement;
    const left = held.x + 14 + floating.offsetWidth <= clientWidth
      ? held.x + 14 : held.x - 14 - floating.offsetWidth;
    const bottom = clientHeight - 40;
    const top = held.y + 14 + floating.offsetHeight <= bottom
      ? held.y + 14 : held.y - 14 - floating.offsetHeight;
    floating.style.left = `${Math.max(4, left)}px`;
    floating.style.top = `${Math.max(4, top)}px`;
  }

  function appendIndicators(fields, index, last) {
    const settings = indicatorSettings;
    if (settings.indicators_visible === false) return;
    if (settings.ema && settings['ema_' + activeTimeframeUnit] !== false) {
      const origin = index - Number(settings.ema_offset);
      const add = (label, series) =>
        fields.push([label, price(origin <= last ? series[origin] : undefined, settings.ema_precision)]);
      add(`EMA ${settings.ema_length}`, ema);
      if (emaSmoothing.values.length && settings.ema_smooth_visible !== false) {
        add('均线平滑', emaSmoothing.values);
      }
      if (emaSmoothing.upper.length && settings.ema_bb_visible !== false) {
        add('均线布林上轨', emaSmoothing.upper);
        add('均线布林下轨', emaSmoothing.lower);
      }
    }
    for (const {length, values: series} of extraEmaSeries) {
      fields.push([`EMA ${length}（叠加）`, price(series[index])]);
    }
    if (autoVwap) {
      const {options, points} = autoVwap;
      const point = points[index - options.offset - (points[0]?.index ?? 0)];
      fields.push(['自动锚定 VWAP', price(point?.value)]);
      const {bands} = options;
      const span = point && (options.bandMode === 'percentage' ? point.value / 100 : point.deviation);
      for (const [slot, multiplier] of bands.entries()) {
        if (!(multiplier > 0)) continue;
        const suffix = bands.indexOf(multiplier) === bands.lastIndexOf(multiplier)
          ? multiplier : `${multiplier}（带 ${slot + 1}）`;
        fields.push([`VWAP 上轨 ${suffix}`, price(point && point.value + span * multiplier)],
          [`VWAP 下轨 ${suffix}`, price(point && point.value - span * multiplier)]);
      }
    }
  }

  function point(index) {
    if (panel.hidden) return;
    hovered = Number.isInteger(index) && bars[index]
      ? {index, date:bars[index].date, unit:activeTimeframeUnit, identity:chartBoot.identity} : null;
    refresh();
  }

  function beginHold(point, pointerId) {
    endHold();
    if (indicatorSettings.floating_data_window === false) return;
    const view = canvas._view;
    const index = Math.round(point.index);
    if (index < view.begin || index >= view.end || index > replayIndex || !bars[index] ||
        point.x < view.left || point.x > view.width - view.right ||
        point.y < view.top || point.y > view.height - view.bottom) return;
    held = {...point, index, pointerId, identity:chartBoot.identity, unit:activeTimeframeUnit, date:bars[index].date};
    holdTimer = setTimeout(() => {
      holdTimer = null;
      floating.hidden = false;
      refresh();
    }, 360);
  }

  function endHold(pointerId) {
    if (pointerId != null && pointerId !== held?.pointerId) return;
    clearTimeout(holdTimer);
    holdTimer = null;
    held = null;
    floating.hidden = true;
  }

  function setFloating(enabled) {
    if (enabled === (indicatorSettings.floating_data_window !== false)) return;
    indicatorSettings.floating_data_window = enabled;
    endHold();
    savePrototypeState();
  }

  function close() {
    panel.hidden = true;
    hovered = null;
  }

  closeButton.addEventListener('click', close);
  window.addEventListener('blur', () => endHold());
  panel.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    close();
  });

  window.aplusChartDataWindow = {
    open(index) {
      panel.hidden = false;
      point(index);
      closeButton.focus();
    },
    point, refresh, beginHold, endHold, setFloating,
    setAutoVwap(options, points) {
      autoVwap = options ? {options, points} : null;
    }
  };
})();
