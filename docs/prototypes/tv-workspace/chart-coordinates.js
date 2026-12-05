/* Dates/prices are canonical; indexes belong only to the current display series. */
window.AplusChartCoordinates = (() => {
  let axisDates = {};
  const extensionCache = new Map();
  const minuteCache = new Map();
  let continuous = false;
  const configure = (dates, uninterrupted = false) => {
    axisDates = dates || {}; continuous = uninterrupted; extensionCache.clear(); minuteCache.clear();
  };
  const dayOf = value => String(value || '').slice(0, 10);
  // Intraday units are keyed by minute, not by day: two 5-minute bars on the
  // same session must never collapse to one coordinate.
  const intraday = timeframe => /^m\d+$/.test(String(timeframe || ''));
  function bucket(day, timeframe) {
    if (intraday(timeframe)) {
      const match = String(day || '').match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})/);
      return match ? `${match[1]}T${match[2]}:${match[3]}` : null;
    }
    const value = dayOf(day);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const stamp = new Date(`${value}T00:00:00Z`);
    if (!Number.isFinite(stamp.getTime()) || stamp.toISOString().slice(0, 10) !== value) return null;
    if (timeframe === 'monthly') return value.slice(0, 7);
    if (timeframe === 'weekly') {
      stamp.setUTCDate(stamp.getUTCDate() + (5 - stamp.getUTCDay() + 7) % 7);
      return stamp.toISOString().slice(0, 10);
    }
    return value;
  }
  function indexForDate(rows, day, timeframe) {
    const key = bucket(day, timeframe);
    return key === null ? -1 : rows.findIndex(row => bucket(row.date, timeframe) === key);
  }
  const dayMs = 86400000;
  const dayNumber = day => Date.parse(day + 'T00:00:00Z') / dayMs;
  const isoDay = number => new Date(number * dayMs).toISOString().slice(0, 10);
  const lastIsoDay = '9999-12-31';

  // Verified dates come first. Beyond them, step by the display period.
  function futureAxis(last, timeframe) {
    if (!last) return { count: 0 };
    if (timeframe === 'monthly') {
      const month = day => Number(day.slice(0, 4)) * 12 + Number(day.slice(5, 7)) - 1;
      const base = month(last);
      return { count: month(lastIsoDay) - base, offset: day => month(day) - base,
        date: offset => {
          const target = base + offset;
          return new Date(Date.UTC(Math.floor(target / 12), target % 12 + 1, 0)).toISOString().slice(0, 10);
        } };
    }
    const base = dayNumber(last);
    if (timeframe === 'weekly') {
      return { count: Math.floor((dayNumber(lastIsoDay) - base) / 7),
        offset: day => (dayNumber(day) - base) / 7, date: offset => isoDay(base + offset * 7) };
    }
    const weekday = ((base + 3) % 7 + 7) % 7; // Monday = 0
    const monday = base - weekday;
    const start = Math.min(weekday, 4);
    const offset = day => {
      const elapsed = dayNumber(day) - monday;
      const weeks = Math.floor(elapsed / 7);
      return weeks * 5 + Math.min(elapsed - weeks * 7, 5) - start;
    };
    return { count: offset(lastIsoDay), offset, date: offset => {
      const slot = start + offset;
      return isoDay(monday + Math.floor(slot / 5) * 7 + slot % 5);
    } };
  }
  function minuteAxis(rows, timeframe) {
    const key = `${timeframe}:${rows.map(row => row.date).join('|')}`;
    if (minuteCache.has(key)) return minuteCache.get(key);
    const size = Number(timeframe.slice(1));
    if (continuous) {
      const first = Date.parse(rows[0]?.date), span = size * 60000;
      const position = date => {
        const at = Math.floor((Date.parse(date) - first) / span);
        return Number.isFinite(at) ? at : null;
      };
      const result = {before: [], after: [], position, positions: rows.map(row => position(row.date)),
        limits: {min: 0, max: rows.length - 1}, dateForIndex: () => null};
      minuteCache.clear(); minuteCache.set(key, result);
      return result;
    }
    // m240 is the existing half-day display. Session breaks consume no bars.
    const span = size === 240 ? 120 : size;
    if (!Number.isFinite(span) || span <= 0) throw new Error('分钟周期无效');
    const clocks = [];
    if (size === 1) clocks.push('09:30:00');
    for (let end = span; end <= 240; end += span) {
      const minute = end <= 120 ? 570 + end : 780 + end - 120;
      clocks.push(`${String(Math.floor(minute / 60)).padStart(2,'0')}:${String(minute % 60).padStart(2,'0')}:00`);
    }
    const days = [...new Set([...(axisDates.daily || []).map(dayOf), ...rows.map(row => dayOf(row.date))])].sort();
    const ranks = new Map(days.map((day, index) => [day, index]));
    const tail = days.at(-1);
    const future = futureAxis(tail, 'daily');
    const position = date => {
      const day = dayOf(date);
      const rank = ranks.get(day) ?? (day > tail && bucket(day, 'daily')
        ? days.length - 1 + future.offset(day) : null);
      if (rank === null) return null;
      const clock = String(date).match(/[T ](\d{2}):(\d{2})/);
      if (!clock) return rank * clocks.length; // a daily anchor maps to the first session bar
      const minute = Number(clock[1]) * 60 + Number(clock[2]);
      const elapsed = minute <= 690 ? minute - 570 : 120 + Math.max(0, minute - 780);
      if (size === 1) return rank * clocks.length + Math.max(0, Math.min(240, elapsed));
      return rank * clocks.length + Math.max(0, Math.min(clocks.length - 1, Math.ceil(elapsed / span) - 1));
    };
    const positions = rows.map(row => position(row.date));
    const stamp = ordinal => {
      const rank = Math.floor(ordinal / clocks.length);
      const day = days[rank] || future.date(rank - days.length + 1);
      return `${day} ${clocks[ordinal % clocks.length]}`;
    };
    const first = positions[0], last = positions.at(-1);
    const limits = { min: axisDates.daily?.length ? -first : 0,
      max: rows.length ? rows.length - 2 + (days.length + future.count) * clocks.length - last : -1 };
    const dateForIndex = index => {
      const ordinal = index < 0 ? first + index : last + index - rows.length + 1;
      return index < limits.min || index > limits.max ? null : stamp(ordinal);
    };
    const result = { position, positions, limits, dateForIndex };
    minuteCache.clear(); minuteCache.set(key, result);
    return result;
  }
  function extension(rows, timeframe) {
    const keys = axisDates[timeframe] || [];
    const key = `${timeframe}:${rows[0]?.date}:${rows.at(-1)?.date}`;
    if (!extensionCache.has(key)) {
      const first = bucket(rows[0]?.date, timeframe), last = bucket(rows.at(-1)?.date, timeframe);
      const before = keys.filter(day => bucket(day, timeframe) < first);
      const after = keys.filter(day => bucket(day, timeframe) > last);
      const tail = bucket(after.at(-1), timeframe) || last;
      const future = futureAxis(tail, timeframe);
      extensionCache.set(key, { before, after, tail, future, futureDates: new Map() });
    }
    return extensionCache.get(key);
  }
  function bounds(rows, timeframe = 'daily') {
    if (intraday(timeframe)) return minuteAxis(rows, timeframe).limits;
    const extra = extension(rows, timeframe);
    return {min: -extra.before.length, max: rows.length - 1 + extra.after.length + extra.future.count};
  }
  function axisReader(rows, timeframe = 'daily') {
    if (intraday(timeframe)) {
      const axis = minuteAxis(rows, timeframe);
      return index => rows[index]?.date || axis.dateForIndex(index);
    }
    const { before, after, future, futureDates } = extension(rows, timeframe);
    return index => {
      if (rows[index]) return rows[index].date;
      if (index < 0) return before[before.length + index];
      const offset = index - rows.length;
      if (offset < after.length) return after[offset];
      if (!(offset < after.length + future.count)) return null;
      if (!futureDates.has(offset)) {
        if (futureDates.size >= 512) futureDates.clear();
        futureDates.set(offset, future.date(offset - after.length + 1));
      }
      return futureDates.get(offset);
    };
  }
  function dateAt(rows, index, timeframe = 'daily') {
    const at = Math.round(index);
    const date = rows[at]?.date || axisReader(rows, timeframe)(at);
    if (!date) throw new Error('该位置超出交易日历坐标范围，不能保存为最后一根K线');
    return date;
  }
  function anchor(point, rows, timeframe) {
    if (!point) return point;
    return { ...point, date: point.date || dateAt(rows, point.index, timeframe) };
  }
  function capture(object, rows, timeframe = 'daily') {
    object.a = anchor(object.a, rows, timeframe);
    if (object.b) object.b = anchor(object.b, rows, timeframe);
    if (object.c) object.c = anchor(object.c, rows, timeframe);
    if (object.points) object.points = object.points.map(point => anchor(point, rows, timeframe));
    object.createdAtDate ||= dateAt(rows, object.createdAtIndex ?? rows.length - 1, timeframe);
    return object;
  }
  function project(point, rows, timeframe) {
    if (!point) return point;
    let index = indexForDate(rows, point.date, timeframe);
    if (index < 0 && intraday(timeframe)) {
      const axis = minuteAxis(rows, timeframe), at = axis.position(point.date);
      if (at !== null) {
        const positions = axis.positions;
        if (at < positions[0]) return { ...point, index: at - positions[0] };
        if (at > positions.at(-1)) return { ...point, index: rows.length - 1 + at - positions.at(-1) };
        const next = positions.findIndex(value => value >= at);
        if (next >= 0) return { ...point, index: next === 0 || positions[next] === at ? next :
          next - 1 + (at - positions[next - 1]) / (positions[next] - positions[next - 1]) };
      }
    } else if (index < 0) {
      const key = bucket(point.date, timeframe), extra = extension(rows, timeframe);
      const before = extra.before.findIndex(day => bucket(day, timeframe) === key);
      const after = extra.after.findIndex(day => bucket(day, timeframe) === key);
      if (before >= 0) return { ...point, index: before - extra.before.length };
      if (after >= 0) return { ...point, index: rows.length + after };
      if (key && key > extra.tail) {
        return { ...point, index: rows.length + extra.after.length - 1 + extra.future.offset(key) };
      }
    }
    // A drawing on a holiday/period label uses the nearest visible bar, without
    // changing its date. Evidence deliberately uses indexForDate with no fallback.
    if (index < 0) {
      const date = String(point.date || '');
      const stamp = Date.parse(date.length === 10 ? `${date}T00:00:00Z` :
        date.replace(' ', 'T') + (/Z$|[+-]\d\d:\d\d$/.test(date) ? '' : 'Z'));
      index = rows.reduce((best, row, at) =>
        Math.abs(Date.parse(row.date) - stamp) < Math.abs(Date.parse(rows[best].date) - stamp) ? at : best, 0);
    }
    return { ...point, index };
  }
  function projectObject(object, rows, timeframe) {
    object.a = project(object.a, rows, timeframe);
    if (object.b) object.b = project(object.b, rows, timeframe);
    if (object.c) object.c = project(object.c, rows, timeframe);
    if (object.points) object.points = object.points.map(point => project(point, rows, timeframe));
    object.createdAtIndex = project({ date: object.createdAtDate }, rows, timeframe).index;
    return object;
  }
  function move(point, deltaIndex, deltaValue, rows, timeframe = 'daily') {
    const index = point.index + deltaIndex;
    const date = Math.round(index) === Math.round(point.index) && point.date
      ? point.date : dateAt(rows, index, timeframe);
    return { ...point, index, date, value: point.value + deltaValue };
  }
  return { configure, bounds, indexForDate, axisReader, dateAt, capture, project, projectObject, move };
})();
