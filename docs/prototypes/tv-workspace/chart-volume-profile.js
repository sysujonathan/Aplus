/* Volume-by-price estimates from verified OHLC series. */
(function (root) {
  function validProfileBar(row) {
    return [row.open, row.high, row.low, row.close, row.volume].every(Number.isFinite)
      && row.low > 0 && row.high >= row.low && row.volume >= 0
      && row.open >= row.low && row.open <= row.high
      && row.close >= row.low && row.close <= row.high;
  }

  function minuteStamp(date) {
    // Tencent closing labels are market-local. Parsing as UTC avoids host timezone shifts.
    const label = String(date).match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(?::00)?$/);
    return label ? Date.parse(`${label[1]}T${label[2]}:00Z`) / 60000 : NaN;
  }

  function verifiedProfileMinutes(rows, finer, minutes, finerMinutes) {
    const count = minutes / finerMinutes;
    if (!Number.isInteger(count) || count <= 1 || !finer?.length) return null;
    const byMinute = new Map(finer.map(row => [minuteStamp(row.date), row]));
    if (byMinute.size !== finer.length || byMinute.has(NaN)) return null;
    const samples = [];
    const equal = (a,b) => Math.abs(a - b) <= 1e-7 * Math.max(1,Math.abs(a),Math.abs(b));
    let previousEnd = -Infinity;
    for (const row of rows) {
      const end = minuteStamp(row.date);
      if (!Number.isFinite(end) || end - minutes < previousEnd) return null;
      previousEnd = end;
      const group = Array.from({length:count}, (_, i) => byMinute.get(end - (count - 1 - i) * finerMinutes));
      if (!validProfileBar(row) || group.some(part => !part || !validProfileBar(part))) return null;
      if (!equal(row.open,group[0].open) || !equal(row.close,group.at(-1).close)
          || !equal(row.high,Math.max(...group.map(item => item.high)))
          || !equal(row.low,Math.min(...group.map(item => item.low)))
          || !equal(row.volume,group.reduce((sum,item) => sum + item.volume, 0))) return null;
      samples.push(...group);
    }
    return samples;
  }

  function estimateVolumeProfile(rows, requestedBins = 24, valueArea = 70) {
    if (!rows.length || !rows.every(validProfileBar)) return null;
    let low = Infinity, high = -Infinity, total = 0;
    for (const row of rows) {
      if (row.volume === 0) continue;
      low = Math.min(low,row.low);
      high = Math.max(high,row.high);
      total += row.volume;
    }
    if (!(total > 0) || !Number.isFinite(total)) return null;
    const span = high - low;
    const bins = span > 0 ? Math.min(96,Math.max(8,Math.round(requestedBins) || 24)) : 1;
    const step = span / bins;
    const levels = Array.from({length:bins}, (_, i) => ({
      low:low + i * step, high:i + 1 === bins ? high : low + (i + 1) * step, up:0, down:0
    }));
    const indexAt = price => step > 0 ? Math.min(bins-1,Math.max(0,Math.floor((price-low)/step))) : 0;
    for (const row of rows) {
      if (row.volume === 0) continue;
      const direction = row.close >= row.open ? 'up' : 'down';
      if (row.high === row.low) {
        levels[indexAt(row.close)][direction] += row.volume;
      } else {
        // OHLC cannot identify trades inside a candle. Allocate by price overlap.
        for (let i = indexAt(row.low), end = indexAt(row.high); i <= end; i++) {
          const overlap = Math.max(0,Math.min(row.high,levels[i].high)-Math.max(row.low,levels[i].low));
          levels[i][direction] += row.volume * (overlap / (row.high-row.low));
        }
      }
    }
    let peak = 0;
    const tolerance = total * 1e-12;
    levels.forEach((level,index) => {
      level.total = level.up + level.down;
      if (level.total > levels[peak].total + tolerance) peak = index;
    });
    let first = peak, last = peak, covered = levels[peak].total;
    const target = total * Math.min(100,Math.max(1,Number(valueArea) || 70)) / 100;
    while (covered + tolerance < target && (first > 0 || last < bins-1)) {
      const below = levels[first-1]?.total ?? -1;
      const above = levels[last+1]?.total ?? -1;
      const useAbove = above > below || (above === below && last-peak <= peak-first);
      const added = useAbove ? above : below;
      if (covered + added > target + tolerance) break;
      if (useAbove) last++; else first--;
      covered += added;
    }
    const level = levels[peak];
    return {levels,total,covered,first,last,peak,poc:(level.low+level.high)/2,val:levels[first].low,vah:levels[last].high};
  }

  root.AplusVolumeProfile = {verifiedProfileMinutes, estimateVolumeProfile};
})(globalThis);
