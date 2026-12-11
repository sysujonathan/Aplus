/* Shared session and lower-period coverage for chart display studies. */
(() => {
  const {minuteStamp, indexProfileMinutes, verifiedProfileMinutes, estimateVolumeProfile} = AplusVolumeProfile;
  const minute = 60000, offset = 480, minutesPerDay = 1440;
  const letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz';
  const clip = (value,low,high) => Math.max(low,Math.min(high,value));

  function cutoffMinute(now,replayAt,sessions) {
    const lastClosed = Math.floor(now / minute) + offset;
    if (!replayAt) return lastClosed;
    const replayEnd = replayAt.length > 10
      ? minuteStamp(replayAt)
      : Date.parse(replayAt+'T00:00:00Z')/minute + sessions.at(-1)[1];
    return Math.min(lastClosed,replayEnd);
  }

  function sources(series,history,cutoff=Infinity) {
    return [1,5].map(size => {
      const data=history?.['m'+size] || series?.['m'+size];
      // A duplicate in a not-yet-exposed minute must not invalidate an earlier replay sample.
      // Keep malformed dates: the existing validation must still reject ambiguous source data.
      const exposed=Number.isFinite(cutoff) ? data?.filter(row=>!(minuteStamp(row.date)>cutoff)) : data;
      return {size,index:indexProfileMinutes(exposed)};
    });
  }

  function bestFiner(rows, size, candidates, auctionTime) {
    if (rows.some(row => row.volumePartial)) return null;
    for (const candidate of candidates) {
      const detail = verifiedProfileMinutes(rows,candidate.index,size,candidate.size,auctionTime);
      if (detail && !detail.some(row => row.volumePartial)) return {rows:detail,size:candidate.size};
    }
    return null;
  }

  function sessionIndex(stamp,size,sessions) {
    const time=stamp%minutesPerDay;
    if (size===1 && time===sessions[0][0]) return 0;
    return sessions.findIndex(([open,close])=>time-size>=open && time<=close && (time-open)%size===0);
  }

  function sessionGroups(rows, first, end, latest, size, sessions, cutoff, split) {
    // Include earlier bars of a visible session when the left edge is panned.
    const firstDay = rows[first]?.date.slice(0,10);
    while (first > 0 && rows[first-1].date.slice(0,10) === firstDay) first--;
    const lastDay = rows[end-1]?.date.slice(0,10);
    while (end <= latest && rows[end]?.date.slice(0,10) === lastDay) end++;
    const groups = new Map();
    for (let index=first; index<end && index<=latest; index++) {
      const row = rows[index], stamp = minuteStamp(row.date);
      if (!Number.isFinite(stamp) || !(stamp <= cutoff)) continue;
      const dayStart = Math.floor(stamp / minutesPerDay)*minutesPerDay;
      const session = sessionIndex(stamp,size,sessions);
      if (session < 0) continue;
      const day = row.date.slice(0,10), key = day+(split ? '/'+session : '');
      if (!groups.has(key)) groups.set(key,{day,dayStart,first:index,last:index,
        sessions:split ? [sessions[session]] : sessions, rows:[]});
      const group = groups.get(key);
      group.last = index;
      group.rows.push(row);
    }
    for (const group of groups.values()) {
      const actual = new Set(group.rows.map(row => minuteStamp(row.date)-group.dayStart));
      const elapsed = cutoff-group.dayStart;
      const expected = group.sessions.reduce((sum,[open,close]) =>
        sum + Math.max(0,Math.floor((Math.min(close,elapsed)-open)/size)),0);
      const auction = size===1 && actual.has(sessions[0][0]) ? 1 : 0;
      group.ambiguous = group.rows.length !== actual.size;
      group.gaps = actual.size !== expected+auction || group.ambiguous;
      group.forming = elapsed < group.sessions.at(-1)[1];
    }
    return [...groups.values()];
  }

  function tpo(rows, size, sessions, blockSize, bins, area) {
    if (blockSize < size || blockSize % size !== 0 || !rows.length ||
        rows.some(row=>!Number.isFinite(row.low)||!Number.isFinite(row.high)||row.low<=0||row.high<row.low)) return null;
    const low = Math.min(...rows.map(row=>row.low)), high = Math.max(...rows.map(row=>row.high));
    const count = low === high ? 1 : clip(Math.round(bins)||24,8,96);
    const step = (high-low)/count;
    const levels = Array.from({length:count},(_,index)=>({
      low:low+step*index, high:low+step*(index+1), blocks:new Set()
    }));
    const indexAt = price => step ? clip(Math.floor((price-low)/step),0,count-1) : 0;
    let firstLow=Infinity, firstHigh=-Infinity;
    for (const row of rows) {
      const stamp=minuteStamp(row.date), time=stamp%minutesPerDay;
      let block=0;
      for (const [open,close] of sessions) {
        if (time>=open && time<=close) {block+=Math.max(0,Math.ceil((time-open)/blockSize)-1);break;}
        block+=Math.ceil((close-open)/blockSize);
      }
      if (block === 0) {firstLow=Math.min(firstLow,row.low);firstHigh=Math.max(firstHigh,row.high);}
      for (let index=indexAt(row.low), last=indexAt(row.high); index<=last; index++) levels[index].blocks.add(block);
    }
    const total = levels.reduce((sum,level)=>sum+level.blocks.size,0);
    const peak = levels.reduce((best,level,index) => {
      const distance = value => Math.abs(value-(count-1)/2);
      const difference = level.blocks.size-levels[best].blocks.size;
      return difference>0 || (difference===0 && distance(index)<distance(best)) ? index : best;
    },0);
    let first=peak,last=peak,covered=levels[peak].blocks.size;
    const target=total * clip(Number(area)||70,1,100)/100;
    while (covered < target && (first > 0 || last < count-1)) {
      const below = levels[first-1]?.blocks.size ?? -1, above = levels[last+1]?.blocks.size ?? -1;
      if (above>below || (above===below && last-peak<=peak-first)) covered+=levels[++last].blocks.size;
      else covered+=levels[--first].blocks.size;
    }
    return {levels,peak,first,last,total,firstLow,firstHigh,
      poc:(levels[peak].low+levels[peak].high)/2,val:levels[first].low,vah:levels[last].high};
  }

  function stackSize(value) {
    return Number.isInteger(value) && value >= 2 && value <= 96 ? value : 3;
  }

  // Only price rows of THIS footprint participate. Opposite directions are independent.
  function stackedImbalances(levels,minimum) {
    const stacks=[], size=stackSize(minimum);
    for (const side of ['up','down']) {
      let first=-1;
      const flush=end=>{
        if (first>=0 && end-first>=size) {
          stacks.push({side,first,last:end-1,low:levels[first].low,high:levels[end-1].high});
        }
        first=-1;
      };
      for (let i=0;i<levels.length;i++) {
        const level=levels[i];
        if (!level || !Number.isFinite(level.low) || !Number.isFinite(level.high) ||
            !(level.low>0 && level.high>level.low) ||
            !Number.isFinite(level.up) || !Number.isFinite(level.down) || level.up<0 || level.down<0 ||
            !Number.isFinite(level.total) || !(level.total>0) || level[side+'Imbalance']!==true) {
          flush(i);continue;
        }
        if (first>=0 && levels[i-1].high!==level.low) flush(i);
        if (first<0) first=i;
      }
      flush(levels.length);
    }
    return stacks;
  }

  function footprint(rows,bins,area,threshold) {
    let previous, direction='up';
    // A zero-share placeholder is not a trade and cannot flip the direction of a later doji.
    const directions = new Map(rows.filter(row=>row.volume>0).map(row => {
      const movement = row.close-row.open || row.close-(previous ?? row.close);
      if (movement) direction = movement > 0 ? 'up' : 'down';
      previous = row.close;
      return [row,direction];
    }));
    const profile=estimateVolumeProfile(rows,bins,area,row=>directions.get(row));
    if (!profile) return null;
    profile.delta = 0;
    profile.levels.forEach((row,index,levels)=>{
      profile.delta += row.up-row.down;
      const below = levels[index-1]?.down, above = levels[index+1]?.up;
      row.upImbalance = below > 0 && row.up > below*threshold;
      row.downImbalance = above > 0 && row.down > above*threshold;
    });
    return profile;
  }

  globalThis.AplusSessionProfile = {cutoffMinute,sources,bestFiner,sessionIndex,sessionGroups,tpo,footprint,stackSize,stackedImbalances,letters};
})();
