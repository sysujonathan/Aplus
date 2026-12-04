/* Measurements read canonical anchors and the chart's loaded OHLCV. */
window.AplusChartRanges = (() => {
  function timestamp(label, timezone) {
    if (typeof label !== 'string') return NaN;
    const iso = label.replace(' ', 'T');
    if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return Date.parse(`${iso}T00:00:00${timezone}`);
    return Date.parse(/(?:Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : iso + timezone);
  }

  function measure({a,b}, rows, timeframe, indexForDate, end, tick, timezone) {
    const dateOf = point => point.date || rows[Math.round(point.index)]?.date;
    const dates = [dateOf(a), dateOf(b)];
    const start = timestamp(dates[0], timezone), finish = timestamp(dates[1], timezone);
    const indexes = [a,b].map((point, index) => {
      const position = Math.round(point.index);
      return rows[position]?.date === dates[index] && dates[index] != null
        ? position : indexForDate(rows, dates[index], timeframe);
    });
    const [left,right] = [...indexes].sort((first,second)=>first-second);
    const known = left >= 0 && right < end;
    const exact = known && timestamp(rows[indexes[0]].date,timezone) === start &&
      timestamp(rows[indexes[1]].date,timezone) === finish;
    const step = /^m\d+$/.test(timeframe) ? Number(timeframe.slice(1)) * 60_000
      : timeframe === 'daily' ? 86_400_000 : 0;
    let volume = null;
    if (exact && right - left > 1 && step) {
      let sum = 0, previous = timestamp(rows[left].date,timezone), complete = true;
      for (let index = left + 1; index <= right; index++) {
        const row = rows[index], stamp = timestamp(row.date,timezone);
        if (stamp - previous !== step || (index < right && (!Number.isFinite(row.volume) || row.volume < 0))) {
          complete = false;
          break;
        }
        if (index < right) sum += row.volume;
        previous = stamp;
      }
      if (complete && Number.isFinite(sum)) volume = sum;
    }
    const change = b.value - a.value;
    return {
      elapsed:Number.isFinite(start) && Number.isFinite(finish) ? Math.abs(finish-start) : null,
      bars:exact ? right - left : null,
      volume, change,
      percent:a.value > 0 ? change / a.value * 100 : null,
      ticks:Number.isFinite(tick) && tick > 0 ? Math.round(change / tick) : null,
    };
  }

  function duration(millis) {
    if (millis == null) return '';
    let seconds = Math.floor(millis / 1000);
    return [[86400,'天'],[3600,'小时'],[60,'分'],[1,'秒']].map(([divisor,unit])=>{
      const count = Math.floor(seconds/divisor);
      seconds %= divisor;
      return count ? count + unit : '';
    }).filter(Boolean).join(' ') || '0 秒';
  }
  return {measure,duration};
})();
