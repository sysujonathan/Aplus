(() => {
  const panel = document.getElementById('chartDataWindow');
  const selection = document.getElementById('chartDataSelection');
  const values = document.getElementById('chartDataValues');
  const closeButton = document.getElementById('closeChartDataWindow');
  let hovered = null;
  let autoVwap = null;
  let displayed = '';

  const price = (value, precision) => Number.isFinite(value) ? chartPrice(value, precision) : '—';
  function addPrices(fields, row, prefix = '') {
    for (const [label, key] of [['开盘', 'open'], ['最高', 'high'], ['最低', 'low'], ['收盘', 'close']]) {
      fields.push([prefix + label, price(row[key])]);
    }
  }

  function refresh() {
    if (panel.hidden) return;
    const last = Math.min(replayIndex, bars.length - 1);
    const selected = hovered && hovered.unit === activeTimeframeUnit &&
      hovered.index <= last && bars[hovered.index]?.date === hovered.date;
    if (!selected) hovered = null;
    const index = selected ? hovered.index : last;
    const row = bars[index];
    const cursorLabel = selected ? '光标所指' : '末根可见';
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
      for (const [symbol, value] of window.aplusComparisonCloses?.(row.date) ?? []) {
        const formatted = Number.isFinite(value)
          ? value.toLocaleString('en-US', {useGrouping:false, maximumFractionDigits:8}) : '—';
        fields.push([`${symbol} 收盘`, formatted]);
      }
    }

    const signature = JSON.stringify([heading, fields]);
    if (signature === displayed) return;
    displayed = signature;
    selection.textContent = heading;
    values.replaceChildren(...fields.map(([label, value]) => {
      const line = document.createElement('div');
      const term = document.createElement('dt');
      const detail = document.createElement('dd');
      term.textContent = label;
      detail.textContent = value;
      line.append(term, detail);
      return line;
    }));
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
      if (point) {
        const span = options.bandMode === 'percentage' ? point.value / 100 : point.deviation;
        for (const [band, multiplier] of options.bands.entries()) {
          if (!(multiplier > 0)) continue;
          fields.push([`VWAP 上轨 ${band + 1}`, price(point.value + span * multiplier)],
            [`VWAP 下轨 ${band + 1}`, price(point.value - span * multiplier)]);
        }
      }
    }
  }

  function point(index) {
    if (panel.hidden) return;
    hovered = Number.isInteger(index) && bars[index]
      ? {index, date:bars[index].date, unit:activeTimeframeUnit} : null;
    refresh();
  }

  function close() {
    panel.hidden = true;
    hovered = null;
  }

  closeButton.addEventListener('click', close);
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
    point, refresh,
    setAutoVwap(options, points) {
      autoVwap = options ? {options, points} : null;
    }
  };
})();
