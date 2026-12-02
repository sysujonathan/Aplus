/* Display indicators only. Never feed these settings into strategy detection. */
(function (root) {
  function source(row, name) {
    if (name === 'hl2') return (Number(row.high) + Number(row.low)) / 2;
    if (name === 'hlc3') return (Number(row.high) + Number(row.low) + Number(row.close)) / 3;
    if (name === 'ohlc4') return (Number(row.open) + Number(row.high) + Number(row.low) + Number(row.close)) / 4;
    return Number(row[name]);
  }
  function average(values, length, alpha = 2 / (length + 1)) {
    let previous;
    return values.map(value => {
      if (!Number.isFinite(value)) return null;
      previous = previous === undefined ? value : value * alpha + previous * (1 - alpha);
      return previous;
    });
  }
  function smooth(values, rows, method, length, deviation = 2) {
    length = Math.max(1, Number(length));
    if (method === 'none') return {values: [], upper: [], lower: []};
    if (method === 'ema') return {values: average(values, length), upper: [], lower: []};
    if (method === 'rma') {
      let previous;
      const output=values.map((value,index)=>{
        if(index+1<length)return null;
        if(previous===undefined){const seed=values.slice(index-length+1,index+1);
          if(seed.some(v=>!Number.isFinite(v)))return null;previous=seed.reduce((a,b)=>a+b,0)/length;}
        else if(Number.isFinite(value))previous=(value+previous*(length-1))/length;
        else return null;
        return previous;
      });
      return {values:output,upper:[],lower:[]};
    }
    const upper = [], lower = [];
    const output = values.map((value, index) => {
      if (index + 1 < length) {upper.push(null);lower.push(null);return null;}
      const window = values.slice(index - length + 1, index + 1);
      if (window.some(v => !Number.isFinite(v))) {upper.push(null);lower.push(null);return null;}
      const weights = window.map((v, n) => method === 'wma' ? n + 1 : method === 'vwma' ? Number(rows[index-length+1+n].volume) : 1);
      const total = weights.reduce((a, b) => a + b, 0);
      const mean = total ? window.reduce((sum, v, n) => sum + v * weights[n], 0) / total : null;
      const spread = mean === null ? null : Math.sqrt(window.reduce((sum, v) => sum + (v - mean) ** 2, 0) / length) * deviation;
      upper.push(method === 'sma_bb' && spread !== null ? mean + spread : null);
      lower.push(method === 'sma_bb' && spread !== null ? mean - spread : null);
      return mean;
    });
    return {values: output, upper, lower};
  }
  function periodKey(day, unit) {
    if(unit==='daily')return day;
    if(unit==='monthly')return day.slice(0,7);
    const stamp=new Date(`${day}T00:00:00Z`);
    stamp.setUTCDate(stamp.getUTCDate()+(5-stamp.getUTCDay()+7)%7);
    return stamp.toISOString().slice(0,10);
  }
  function aggregate(rows, unit) {
    if(unit==='daily')return rows;
    const groups=new Map();
    rows.forEach(row=>{
      const key=periodKey(row.date,unit);
      const date=unit==='monthly'?new Date(Date.UTC(Number(key.slice(0,4)),Number(key.slice(5,7)),0)).toISOString().slice(0,10):key;
      const old=groups.get(key);
      if(!old)groups.set(key,{...row,date});
      else {old.high=Math.max(old.high,row.high);old.low=Math.min(old.low,row.low);old.close=row.close;old.volume+=row.volume;}
    });return [...groups.values()];
  }
  function mergeTimeframe(values, calculationRows, chartRows, calculationUnit, chartUnit, closeDates, cutoff, wait) {
    const rank={daily:0,weekly:1,monthly:2};
    if(calculationUnit===chartUnit)return values;
    const closes=closeDates[calculationUnit]||{},chartCloses=closeDates[chartUnit]||{};
    let cursor=-1;
    return chartRows.map((row,index)=>{
      const end=chartCloses[row.date]||row.date;
      while(cursor+1<calculationRows.length && (closes[calculationRows[cursor+1].date]||calculationRows[cursor+1].date)<=end &&
        (closes[calculationRows[cursor+1].date]||calculationRows[cursor+1].date)<=cutoff)cursor++;
      if(rank[calculationUnit]>rank[chartUnit]){
        const closed=cursor>=0?(closes[calculationRows[cursor].date]||calculationRows[cursor].date):null;
        if(wait && closed!==end)return null;
        // Only the currently exposed chart bar may use a forming aggregate.
        // calculationRows was built from the visible daily prefix, not future OHLC.
        const next=calculationRows[cursor+1];
        if(!wait && index===chartRows.length-1 && next && periodKey(row.date,calculationUnit)===periodKey(next.date,calculationUnit))return values[cursor+1];
      }
      return cursor<0?null:values[cursor];
    });
  }
  function replayFrame(series, unit, cutoff, closeDates = {}) {
    const complete = series[unit] || [];
    const daily = series.daily || [];
    if (!daily.length || /^m\d+$/.test(unit) || complete[0]?.closeDate) {
      const index = complete.findLastIndex(row => (closeDates[unit]?.[row.date] || row.date) <= cutoff);
      return {rows: structuredClone(complete), index};
    }
    // Rebuild the exposed, possibly forming week/month from the daily prefix.
    // Retain future date slots solely for canonical drawing coordinates.
    const firstDailyPeriod = periodKey(daily[0].date, unit);
    const prefix = complete.filter(row => periodKey(row.date, unit) < firstDailyPeriod &&
      (closeDates[unit]?.[row.date] || row.date) <= cutoff);
    const exposed = prefix.concat(aggregate(daily.filter(row => row.date <= cutoff), unit));
    const last = exposed.at(-1)?.date;
    return {rows: [...exposed, ...complete.filter(row => !last || row.date > last)].map(row => ({...row})),
      index: exposed.length - 1};
  }
  function nextReplayDate(series, unit, cutoff, closeDates = {}) {
    const daily = series.daily || [];
    const complete = series[unit] || [];
    if (!daily.length || /^m\d+$/.test(unit) || complete[0]?.closeDate) return complete.map(row => closeDates[unit]?.[row.date] || row.date)
      .find(date => date > cutoff && (!complete[0]?.closeDate || Date.parse(date) <= Date.now())) || null;
    const firstDailyPeriod = periodKey(daily[0].date, unit);
    const olderClose = (series[unit] || []).filter(row => periodKey(row.date, unit) < firstDailyPeriod)
      .map(row => closeDates[unit]?.[row.date] || row.date).find(date => date > cutoff);
    if (olderClose) return olderClose;
    const ends = new Map();
    daily.forEach(row => ends.set(periodKey(row.date, unit), row.date));
    return [...ends.values()].find(date => date > cutoff) || null;
  }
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

  root.AplusChartIndicators = {source, average, smooth, aggregate, mergeTimeframe, replayFrame, nextReplayDate,
    verifiedProfileMinutes, estimateVolumeProfile};
})(globalThis);
