/* Price-event coordinates are separate from the real bar index used for trades. */
(() => {
  const names = {renko:'砖形图', lineBreak:'新价线', kagi:'卡吉图', pointFigure:'点数图'};
  const tapeTypes={range:'Range 价格区间',tradeTicks:'逐笔 K 线',tradeSeconds:'秒 K 线'};
  Object.assign(names,tapeTypes);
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
    if (Object.hasOwn(tapeTypes,type)) return []; // Never reverse-engineer trades from OHLC.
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

  // Volatility uses a fixed, causal anchor in loaded history. The
  // calibration bars themselves must never acquire hindsight geometry.
  function priceStep(type,rows,closed,settings,tick,evidence) {
    const mode=settings[type+'_stepMode']||'fixed';
    if(mode==='fixed') {
      const size=Number(settings[type+'_box'])||defaultBox(rows,tick);
      return {size,from:0,label:'固定步长 '+size};
    }
    if(!['initialATR','lastPercent'].includes(mode) || !Number.isFinite(tick) || tick<=0)
      return {message:'该标的没有已确认的最小报价单位，不能校准价格步长。'};
    const n=settings[type+'_atrLength']??14,percent=settings[type+'_percent']??1;
    if(mode==='initialATR' && (!Number.isInteger(n)||n<2||n>200) ||
       mode==='lastPercent' && (!Number.isFinite(percent)||percent<.01||percent>100))
      return {message:'校准参数超出范围。'};
    if(mode==='lastPercent') {
      for(let i=Math.min(closed,rows.length)-1;i>=0;i--){
        const row=eventRow(rows[i],evidence);
        if(!row || !Number.isFinite(row.close) || row.close<=0)continue;
        const grid=row.close*percent/(100*tick);
        const units=Math.round(grid+Number.EPSILON*2*Math.max(1,Math.abs(grid)));
        if(!Number.isSafeInteger(units))return {message:'校准价格超出支持范围。'};
        const size=Number((Math.max(1,units)*tick).toFixed(8));
        return {from:0,size,label:'截至当前收盘 '+percent+'% = '+size+'（重算历史）'};
      }
      return {message:'尚无已确认的收盘价可用于百分比重算。'};
    }
    let first=-1,previous=null,total=0,seen=0;
    for(let i=0;i<Math.min(rows.length,closed);i++) {
      const row=rows[i];
      // A reference may replace the whole last bar, including intraday H/L.
      if(!row || row.forming || row.closeIsReference || row.date===evidence?.date || !Number.isFinite(row.close) ||
          row.close<=0 || ![row.high,row.low].every(Number.isFinite) || row.low<=0 ||
          row.high<Math.max(row.low,row.close) || row.low>row.close) {
        first=-1;previous=null;seen=0;total=0;continue;
      }
      let raw;
      if(first<0){first=i;previous=row.close;}
      else {
        total+=Math.max(row.high-row.low,Math.abs(row.high-previous),Math.abs(row.low-previous));
        previous=row.close;seen++;
        if(seen===n)raw=total/n;
      }
      if(raw!==undefined) {
        if(!(raw>0))return {message:'校准窗口没有有效价格波动，不能生成价格事件。'};
        const units=raw/tick,count=Math.ceil(units-Number.EPSILON*4*Math.max(1,Math.abs(units)));
        if(!Number.isSafeInteger(count))return {message:'校准价格超出支持范围。'};
        const size=Number((Math.max(1,count)*tick).toFixed(8));
        return {size,from:i,label:'起始 ATR('+n+') = '+size};
      }
    }
    return {message:'待足够的已确认连续 OHLC 校准 ATR，再从校准结束后生成。'};
  }

  const tapeMaxBytes=8*1024*1024, maxTrades=60000;
  const columns=['symbol','source','adjustment','tick_size','session','time','seq','price'];
  const dec=/^(?:0|[1-9]\d{0,11})(?:\.\d{1,8})?$/;
  // Integer arithmetic preserves quoting grids even for eight-decimal ticks.
  const fixedUnits=value=>{
    const [whole,part='']=value.split('.');
    return BigInt(whole)*100000000n+BigInt(part.padEnd(8,'0'));
  };
  const rawBasis=new Set(['raw','unadjusted','none','不复权','原始']);
  function csvLine(line,no) {
    const fields=[];let cell='',quoted=false,ended=false;
    for(let i=0;i<line.length;i++) {
      const ch=line[i];
      if (quoted) {
        if(ch!=='"')cell+=ch;
        else if(line[i+1]==='"'){cell+='"';i++;}
        else {quoted=false;ended=true;}
      } else if(ch===',') {fields.push(cell.trim());cell='';ended=false;}
      else if(ch==='"' && !cell && !ended) quoted=true;
      else if(ended || ch==='"') throw Error('第 '+no+' 行 CSV 引号无效');
      else cell+=ch;
    }
    if(quoted)throw Error('第 '+no+' 行引号未闭合；不支持跨行字段');
    fields.push(cell.trim());return fields;
  }
  const isoDay=value=>{
    if(!/^\d{4}-\d\d-\d\d$/.test(value))return false;
    const when=Date.parse(value+'T12:00:00Z');
    return Number.isFinite(when) && new Date(when).toISOString().slice(0,10)===value;
  };
  function timeStamp(value) {
    if(!/^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,3})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value)
        || !isoDay(value.slice(0,10)))return NaN;
    return Date.parse(value);
  }
  function readTape(text,expected) {
    if(typeof text!=='string' || text.length>tapeMaxBytes)throw Error('明细文件最多 8 MiB');
    if(!expected?.symbol || !Number.isFinite(expected.tick) || expected.tick<=0)
      throw Error('图表没有已核实的最小报价单位，不能导入');
    const precision=expected.tick.toFixed(8);
    if(!dec.test(precision) || Number(precision)!==expected.tick)throw Error('不支持此最小报价单位精度');
    const scale=fixedUnits(precision);
    text=text.replace(/^\uFEFF/,'').replace(/(?:\r?\n)$/,'');
    const lines=[];
    for(let start=0;start<=text.length;) {
      const end=text.indexOf('\n',start),to=end===-1?text.length:end;
      if(to-start>1025)throw Error('单行过长');
      lines.push(text.slice(start,to).replace(/\r$/,''));
      if(lines.length>maxTrades+1)throw Error('明细最多 60000 笔');
      if(end<0)break;
      start=end+1;
    }
    if(lines.length<2)throw Error('明细至少需 1 笔成交');
    const header=csvLine(lines[0],1);
    if(header.length!==columns.length || new Set(header).size!==header.length || !columns.every(key=>header.includes(key)))
      throw Error('CSV 表头须含：'+columns.join(','));
    const ids=Object.fromEntries(header.map((name,i)=>[name,i]));
    const trades=[];let provider=null,previous=-Infinity,seq=-1,session='';
    lines.slice(1).forEach((line,i)=>{
      const no=i+2, fail=reason=>{throw Error('第 '+no+' 行：'+reason);};
      if(line.length>1024)fail('单行过长');
      const cells=csvLine(line,no);
      if(cells.length!==header.length)fail('字段数量不符');
      const get=k=>cells[ids[k]];
      if(get('symbol')!==expected.symbol)fail('标的不一致，需要 '+expected.symbol);
      const source=get('source');
      if(!source || source.length>72 || /[\x00-\x1f\x7f]/.test(source) || (provider!==null && provider!==source))fail('来源缺失或发生变化');
      provider=source;
      if(!rawBasis.has(get('adjustment').toLowerCase()))fail('只接受不复权原始成交，不可混入复权价格');
      if(!dec.test(get('tick_size')) || Number(get('tick_size'))!==expected.tick)fail('最小报价单位与当前标的不符');
      const nextSession=get('session'),at=get('time'),ms=timeStamp(at);
      if(!isoDay(nextSession) || nextSession<session)fail('交易日缺失或逆序');
      if(!Number.isFinite(ms) || ms<previous)fail('需带时区的 ISO 时间且不可逆序');
      const serial=Number(get('seq'));
      if(!/^\d{1,15}$/.test(get('seq')) || !Number.isSafeInteger(serial) ||
          (ms===previous && serial<=seq))fail('同一时间的成交序号必须严格递增');
      const price=get('price');
      if(!dec.test(price))fail('原始成交价格必须为正数');
      const level=fixedUnits(price), tick=Number(level/scale);
      if(level%scale || !Number.isSafeInteger(tick) || tick<=0)fail('价格没有对齐有效报价单位');
      trades.push({at,ms,serial,tick,session:nextSession});
      previous=ms;seq=serial;session=nextSession;
    });
    return {symbol:expected.symbol,tick:expected.tick,source:provider,trades};
  }
  function countAt(trades,cutoff) {
    let lo=0,hi=trades.length;
    while(lo<hi){const m=(lo+hi)>>>1;if(trades[m].ms<=cutoff)lo=m+1;else hi=m;}
    return lo;
  }
  function tapeBars(tape,type,n,count,showPartial=true) {
    if(!Object.hasOwn(tapeTypes,type) || !Number.isInteger(n) || n<1 || n>(type==='tradeSeconds'?3600:100000))
      throw new RangeError('请输入有效的区间跳数、成交笔数或秒数');
    const bars=[];let bar=null,bucket,session,last;
    function finish(state) {
      if(!bar)return;
      if(state==='closed' || showPartial) {
        if(bars.length>=limit)throw new RangeError('可见柱数过多，请增大参数或导入较短样本');
        const value=v=>Number((v*tape.tick).toFixed(8));
        bars.push({open:value(bar.o),close:value(bar.c),low:value(bar.l),high:value(bar.h),
          date:last.at,start:bar.start,state,count:bar.count,direction:Math.sign(bar.c-bar.o)});
      }
      bar=null;
    }
    for(let i=0;i<Math.min(count,tape.trades.length);i++) {
      const t=tape.trades[i],key=Math.floor(t.ms/(n*1000));
      if(bar && type==='tradeSeconds' && key!==bucket)finish('closed');
      else if(bar && t.session!==session)finish('session-tail');
      if(!bar)bar={o:t.tick,h:t.tick,l:t.tick,c:t.tick,count:0,start:t.at};
      bar.l=Math.min(bar.l,t.tick);bar.h=Math.max(bar.h,t.tick);bar.c=t.tick;bar.count++;last=t;
      bucket=key;session=t.session;
      if((type==='range' && bar.h-bar.l>=n) || (type==='tradeTicks' && bar.count>=n)) finish('closed');
    }
    finish('forming');return bars;
  }
  globalThis.AplusPriceMovement = {names,tapeTypes,closeEvidence,eligibleCount,defaultBox,priceStep,build,
    tapeMaxBytes,readTape,tapeBars,countAt,closeTime};

})();
