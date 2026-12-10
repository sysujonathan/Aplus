/* Price-event coordinates are separate from the real bar index used for trades. */
(() => {
  const names = {renko:'砖形图', lineBreak:'新价线', kagi:'卡吉图', pointFigure:'点数图'};
  const limit = 20000;
  const minutePattern = /^m\d+$/;

  function closeTime(stamp, minute, end) {
    const date = String(stamp || '').replace(' ', 'T');
    if (/[T ]/.test(date) && /(?:Z|[+-]\d\d:\d\d)$/.test(date)) return Date.parse(date);
    if (minute || date.includes('T')) {
      return Date.parse(date.length === 16 ? date + ':00+08:00' : date + '+08:00');
    }
    return Date.parse(date + 'T00:00:00+08:00') + end * 60000;
  }

  // The normal chart deliberately overlays the live quote. Its final domestic
  // day/week/month is confirmed only by history covering the actual close day,
  // not by the scheduled wall clock or by a synthetic aggregate's OHLC.
  function closeEvidence(boot, unit) {
    if (boot.externalMarket || !['daily','weekly','monthly'].includes(unit)) return null;
    if (unit === 'daily' && !boot.dailyReference) return null;
    const tail = boot.series?.[unit]?.at(-1);
    const history = (boot.baseDailySeries || boot.series?.daily)?.at(-1);
    if (!tail || !history) return null;
    const day = boot.seriesCloseDates?.[unit]?.[tail.date] || tail.date;
    if (history.date > day) return null;
    return {date:tail.date, close:history.date === day && !history.forming ? history.close : null};
  }

  function eventRow(row, evidence) {
    if (evidence?.date === row.date) {
      if (!Number.isFinite(evidence.close)) return null;
      return row.close === evidence.close ? row : {...row,close:evidence.close};
    }
    return row.forming || row.closeIsReference ? null : row;
  }

  function eligibleCount(rows, unit, index, closeDates, replayAt, now, end = 900, evidence = null) {
    const minute = minutePattern.test(unit);
    const deadline = replayAt ? Math.min(now,closeTime(replayAt,replayAt.length>10,end)) : now;
    for (let i = Math.min(index, rows.length-1); i >= 0; i--) {
      const row = rows[i];
      if (eventRow(row,evidence) && closeTime(row.closeDate || closeDates?.[row.date] || row.date,minute,end) <= deadline) return i+1;
    }
    return 0;
  }

  const candle = (open, close, date) => ({
    open, close, low:Math.min(open,close), high:Math.max(open,close), date,
    direction:Math.sign(close-open)
  });
  const compare = (value, threshold) => value >= threshold - 1e-9 * threshold;
  const boxIndex = (price, size) => price / size;
  const wholeBoxes = value => Math.floor(value + 1e-9);
  const defaultBox = (rows, unit) => {
    const tick = Number.isFinite(unit) && unit > 0 ? unit : .01;
    const first = rows[0]?.close;
    return Math.max(tick,Math.round((Number.isFinite(first) ? first : 1)*.01/tick)*tick);
  };

  function renko(rows, size) {
    const columns = [];
    let last = wholeBoxes(boxIndex(rows[0].close,size)), direction = 0;
    for (const row of rows.slice(1)) {
      const delta = boxIndex(row.close,size) - last;
      const step = Math.sign(delta);
      const reversal = direction !== 0 && step !== direction;
      const count = wholeBoxes(Math.abs(delta));
      if (count <= Number(reversal)) continue;
      if (columns.length + count > limit) throw new RangeError('方格过小，请增大价格步长');
      if (reversal) last += step;
      for (let n = Number(reversal); n < count; n++, last += step) {
        columns.push(candle(last*size,(last+step)*size,row.date));
      }
      direction = step;
    }
    return columns;
  }

  function lineBreak(rows, length) {
    const columns = [];
    for (const row of rows.slice(1)) {
      const last = columns.at(-1);
      const reference = last?.close ?? rows[0].close;
      const direction = Math.sign(row.close-reference);
      if (!direction) continue;
      const reversal = last && last.direction !== direction;
      if (reversal && columns.slice(-length).some(column => direction > 0
        ? row.close <= column.high : row.close >= column.low)) continue;
      columns.push(candle(reversal ? last.open : reference,row.close,row.date));
    }
    return columns;
  }

  function pointFigure(rows, size, reversal) {
    const columns = [];
    const origin = wholeBoxes(boxIndex(rows[0].close,size));
    for (const row of rows.slice(1)) {
      const last = columns.at(-1);
      const current = last?.endBox ?? origin;
      const delta = boxIndex(row.close,size) - current;
      const step = Math.sign(delta), count = wholeBoxes(Math.abs(delta));
      if (!count) continue;
      if (last && step === last.direction) {
        Object.assign(last,candle(last.startBox*size,(current+step*count)*size,row.date),
          {endBox:current+step*count});
      } else if (!last || count >= reversal) {
        const startBox=current+step, endBox=current+step*count;
        columns.push({...candle(startBox*size,endBox*size,row.date),startBox,endBox,direction:step});
      }
    }
    return columns;
  }

  function kagi(rows, amount) {
    const columns = [];
    let shoulder = Infinity, waist = -Infinity, thick = false;
    for (const row of rows.slice(1)) {
      const last = columns.at(-1), from = last?.close ?? rows[0].close;
      const change = row.close-from, direction = Math.sign(change);
      if (!direction) continue;
      const extending = last && last.direction === direction;
      if (last && !extending && !compare(Math.abs(change),amount)) continue;
      if (last && !extending) {
        if (last.direction > 0) shoulder = from;
        else waist = from;
      }
      const turn = (!thick && direction > 0 && row.close > shoulder) ? shoulder :
        (thick && direction < 0 && row.close < waist) ? waist : null;
      const entry = extending ? last : {...candle(from,row.close,row.date),thick,turn:null};
      Object.assign(entry,candle(entry.open,row.close,row.date));
      if (turn !== null) { entry.turn = turn; thick = !thick; }
      if (!extending) columns.push(entry);
    }
    return columns;
  }

  function build(type, rows, count, settings, evidence = null) {
    const source = [];
    for (let i=0; i<Math.min(count,rows.length); i++) {
      const row = eventRow(rows[i],evidence);
      if (row && Number.isFinite(row.close) && row.close>0) source.push(row);
    }
    if (source.length < 2 || !Object.hasOwn(names,type)) return [];
    const size = settings.box;
    if (type !== 'lineBreak' && (!Number.isFinite(size) || size <= 0 ||
        source.some(row => !Number.isSafeInteger(Math.round(row.close/size))))) {
      throw new RangeError('请设置有效的价格步长');
    }
    if (type === 'renko') return renko(source,size);
    if (type === 'kagi') return kagi(source,size);
    if (type === 'pointFigure') return pointFigure(source,size,settings.reversal);
    return lineBreak(source,settings.lines);
  }

  globalThis.AplusPriceMovement = {names,closeEvidence,eligibleCount,defaultBox,build};
})();
