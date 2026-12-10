/* Display-only studies. A caller supplies the exposed prefix of original bars. */
(() => {
  const {source, average, smooth} = AplusChartIndicators;
  const sourceNames = {close:'收盘',open:'开盘',high:'最高',low:'最低',hl2:'高低均价',hlc3:'典型价格',ohlc4:'OHLC 均价'};
  const sourceFields = {hl2:['high','low'],hlc3:['high','low','close'],ohlc4:['open','high','low','close']};
  const lengths = [1,500];
  const band = [0,100];
  const types = {ema:'EMA',sma:'SMA'};
  const timeframes={chart:'跟随图表',m1:'1 分钟',m5:'5 分钟',m15:'15 分钟',m30:'30 分钟',
    m60:'1 小时',m240:'4 小时',daily:'日线',weekly:'周线',monthly:'月线'};
  const minutes={m1:1,m5:5,m15:15,m30:30,m60:60,m240:240,daily:1440,weekly:10080,monthly:44640};
  const minute=60000, day=1440*minute, zone=480*minute;
  const definitions = {
    rsi:{label:'RSI 相对强弱',fields:[
      ['length','周期',14,lengths],['source','价格来源','close',sourceNames],
      ['upper','上轨',70,band],['lower','下轨',30,band],['color','线色','#b2a2f9'],
      ['divergence','计算常规背离',false],
      ['pivotLeft','摆点左侧 K 线',5,[1,50]],['pivotRight','摆点右侧确认 K 线',5,[1,50]],
      ['pivotMin','摆点最短间隔',5,lengths],['pivotMax','摆点最长间隔',60,lengths],
    ]},
    macd:{label:'MACD',fields:[
      ['fast','快线周期',12,lengths],['slow','慢线周期',26,lengths],['signal','信号周期',9,lengths],
      ['source','价格来源','close',sourceNames],['method','均线类型','ema',types],['signalMethod','信号类型','ema',types],
      ['color','MACD 线色','#72a7fc'],['signalColor','信号线色','#f4ab62'],
    ]},
    atr:{label:'ATR 平均真实波幅',fields:[
      ['length','周期',14,lengths],['method','平滑类型','rma',{rma:'RMA',sma:'SMA',ema:'EMA',wma:'WMA'}],
      ['color','线色','#d8898d'],
    ]},
    cci:{label:'CCI 商品通道指数',fields:[
      ['length','周期',20,lengths],['source','价格来源','close',sourceNames],['color','线色','#72a7fc'],
    ]},
    stochastic:{label:'随机指标 %K / %D',fields:[
      ['length','%K 回看长度',14,lengths],['smooth','%K 平滑长度',3,lengths],['signal','%D 周期',3,lengths],
      ['upper','上轨',80,band],['lower','下轨',20,band],['color','%K 线色','#72a7fc'],['signalColor','%D 线色','#f4ab62'],
    ]},
  };
  // The same study and plot IDs are persisted in templates and local alert snapshots.
  const inputLength=(label,n)=>['length',label,n,lengths];
  const sourceInput=['source','价格来源','close',sourceNames];
  const color=(label='#72a7fc')=>['color','主线颜色',label];
  const otherColor=['signalColor','第二条线色','#f4ab62'];
  const factor=(label,n)=>['factor',label,n,[.01,50,.01]];
  Object.assign(definitions,{
    sma:{label:'SMA 简单移动平均',fields:[inputLength('周期',9),sourceInput,color()]},
    wma:{label:'WMA 加权移动平均',fields:[inputLength('周期',9),sourceInput,color()]},
    bollinger:{label:'BB 独立布林带',fields:[inputLength('周期',20),sourceInput,factor('标准差倍数',2),color(),otherColor]},
    obv:{label:'OBV 能量潮',fields:[color()]},
    mfi:{label:'MFI 资金流量指数',fields:[inputLength('周期',14),color()]},
    dmi:{label:'DMI 趋向指标（含 ADX）',fields:[inputLength('DI 周期',14),['smooth','ADX 平滑',14,lengths],color(),otherColor]},
    williams:{label:'Williams %R 威廉指标',fields:[inputLength('回看周期',14),color()]},
    stochRsi:{label:'Stoch RSI 随机相对强弱',fields:[inputLength('RSI 周期',14),['window','随机回看周期',14,lengths],
      ['smooth','%K 平滑',3,lengths],['signal','%D 平滑',3,lengths],sourceInput,color(),otherColor]},
    supertrend:{label:'Supertrend 超级趋势',fields:[inputLength('ATR 周期',10),factor('ATR 倍数',3),color('#48b59b'),otherColor]},
  });
  const fields=kind=>[...definitions[kind].fields,['timeframe','计算周期','chart',timeframes],
    ['waitClose','等待高周期收盘',true], ['paneOrder','副图顺序（上至下）',Object.keys(definitions).indexOf(kind)+1,[1,64]],
    ['collapsed','收起副图（保留读数）',false],['scalePct','独立纵轴放大（%）',100,[25,400]]];

  function normalize(kind,settings = {}) {
    const checked={enabled:settings.enabled===true};
    for (const [key,,fallback,choices] of fields(kind)) {
      const value=settings[key];
      const valid = typeof fallback==='boolean' ? typeof value==='boolean'
        : Array.isArray(choices) ? (choices.length===3 ? Number.isFinite(value) : Number.isInteger(value)) && value>=choices[0] && value<=choices[1]
        : choices ? typeof value==='string' && Object.hasOwn(choices,value)
          : typeof value==='string' && /^#[\da-f]{6}$/i.test(value);
      checked[key]=valid ? value : fallback;
    }
    if (kind==='macd' && checked.fast>=checked.slow) {checked.fast=12;checked.slow=26;}
    if (checked.lower>=checked.upper) {
      checked.upper=kind==='rsi' ? 70 : 80;
      checked.lower=kind==='rsi' ? 30 : 20;
    }
    if (kind==='rsi' && checked.pivotMin>checked.pivotMax) {checked.pivotMin=5;checked.pivotMax=60;}
    return checked;
  }

  function moving(values,length,method) {
    const result=method==='ema' ? average(values,length) : smooth(values,[],method,length,0).values;
    return result.map((value,i)=>Number.isFinite(values[i]) ? value : null);
  }

  function rsi(values,length) {
    const changes=values.map((value,i)=>Number.isFinite(value)&&Number.isFinite(values[i-1]) ? value-values[i-1] : null);
    const gains=moving(changes.map(value=>value===null ? null : Math.max(0,value)),length,'rma');
    const losses=moving(changes.map(value=>value===null ? null : Math.max(0,-value)),length,'rma');
    return gains.map((gain,i)=>{
      const loss=losses[i];
      if (gain===null || loss===null) return null;
      return loss===0 ? (gain===0 ? 50 : 100) : 100-100/(1+gain/loss);
    });
  }

  function atr(rows,length,method) {
    const range=rows.map((row,i)=>{
      if (!Number.isFinite(row.high)||!Number.isFinite(row.low)||row.high<row.low) return null;
      const previous=rows[i-1]?.close;
      return Number.isFinite(previous) ? Math.max(row.high-row.low,Math.abs(row.high-previous),
        Math.abs(row.low-previous)) : row.high-row.low;
    });
    return moving(range,length,method);
  }

  function stochastic(rows,length,smoothing,signal) {
    const raw=rows.map((row,i)=>{
      if (i+1<length || !Number.isFinite(row.close)) return null;
      let low=Infinity,high=-Infinity;
      for (let j=i+1-length;j<=i;j++) {
        const part=rows[j];
        if (!Number.isFinite(part.high)||!Number.isFinite(part.low)||part.high<part.low) return null;
        low=Math.min(low,part.low);
        high=Math.max(high,part.high);
      }
      return high>low ? 100*(row.close-low)/(high-low) : null;
    });
    const k=moving(raw,smoothing,'sma');
    return [k,moving(k,signal,'sma')];
  }

  function cci(prices,length) {
    return prices.map((value,i)=>{
      const start=i+1-length;
      if (start<0 || !Number.isFinite(value)) return null;
      const first=prices[start];
      let total=0;
      for (let j=start;j<=i;j++) {
        if (!Number.isFinite(prices[j])) return null;
        total+=prices[j]-first;
      }
      const mean=total/length;
      let deviation=0;
      for (let j=start;j<=i;j++) deviation+=Math.abs((prices[j]-first)-mean);
      const denominator=.015*(deviation/length);
      return denominator>0 ? ((value-first)-mean)/denominator : null;
    });
  }

  function divergences(rows,values,config,closed=rows.length) {
    const {pivotLeft:left,pivotRight:right,pivotMin,pivotMax}=config;
    const previous={};
    const result=[];
    // A pivot first becomes observable after the right-hand bars close.
    for (let pivot=left;pivot+right<closed;pivot++) {
      const value=values[pivot];
      if (!Number.isFinite(value)) continue;
      let low=true,high=true;
      for (let i=pivot-left;i<=pivot+right;i++) {
        if (i===pivot) continue;
        const neighbor=values[i];
        low &&= Number.isFinite(neighbor) && value<neighbor;
        high &&= Number.isFinite(neighbor) && value>neighbor;
        if (!low && !high) break;
      }
      if (!low && !high) continue;
      const side=low ? 'bullish' : 'bearish';
      const price=rows[pivot][low ? 'low' : 'high'];
      if (!Number.isFinite(price)) continue;
      const prior=previous[side];
      previous[side]={pivot,value,price};
      if (!prior || pivot-prior.pivot<pivotMin || pivot-prior.pivot>pivotMax) continue;
      if (low ? price<prior.price && value>prior.value : price>prior.price && value<prior.value) {
        result.push({side,pivot,value,previous:prior.pivot,previousValue:prior.value,confirmed:pivot+right});
      }
    }
    return result;
  }

  const finite=Number.isFinite;
  const validVol=row=>finite(row.volume) && row.volume>=0 && row.volumePartial!==true && row.volume_partial!==true;
  const validHlc=row=>finite(row.high) && finite(row.low) && finite(row.close) && row.low<=row.close && row.close<=row.high;
  const line=(label,values,color)=>({label,values,color});

  function flowStudy(kind,rows,n) {
    if (kind==='obv') {
      let total=0,broken=false;
      return rows.map((r,i)=>{
        // A cumulative series cannot be reconstructed after an unknown contribution.
        if (!finite(r.close) || !validVol(r)) broken=true;
        if (broken) return null;
        if (i) total+=Math.sign(r.close-rows[i-1].close)*r.volume;
        return total;
      });
    }
    const price=rows.map(r=>validHlc(r) ? (r.high+r.low+r.close)/3 : null);
    const flow=rows.map((r,i)=>validVol(r) && finite(price[i]) && finite(price[i-1])
      ? Math.sign(price[i]-price[i-1])*price[i]*r.volume : null);
    let pos=0,neg=0,missing=0;
    return flow.map((v,i)=>{
      const update=(x,d)=>{if (!finite(x)) missing+=d; else if (x>0) pos+=d*x; else neg-=d*x;};
      update(v,1);
      if (i>=n) update(flow[i-n],-1);
      return i+1>=n && !missing && pos+neg>0 ? Math.max(0,Math.min(100,100*pos/(pos+neg))) : null;
    });
  }

  function movement(rows,cfg) {
    const plus=[],minus=[],tr=[];
    rows.forEach((r,i)=>{
      const prev=rows[i-1];
      if (!prev || !validHlc(prev) || !validHlc(r)) {plus.push(null);minus.push(null);tr.push(null);return;}
      const up=r.high-prev.high, down=prev.low-r.low;
      plus.push(up>down && up>0 ? up : 0);minus.push(down>up && down>0 ? down : 0);
      tr.push(Math.max(r.high-r.low,Math.abs(r.high-prev.close),Math.abs(r.low-prev.close)));
    });
    const ranges=moving(tr,cfg.length,'rma');
    const di=xs=>moving(xs,cfg.length,'rma').map((v,i)=>finite(v) && ranges[i]>0 ? 100*v/ranges[i] : null);
    const p=di(plus),m=di(minus);
    const dx=p.map((v,i)=>!finite(v) || !finite(m[i]) ? null : v+m[i]===0 ? 0 : 100*Math.abs(v-m[i])/(v+m[i]));
    return {bounds:[0,100],plots:[line('ADX',moving(dx,cfg.smooth,'rma'),cfg.color),line('+DI',p,cfg.signalColor),line('-DI',m,'#cc818b')]};
  }

  function trendBands(rows,cfg) {
    // Do not connect a trend segment over an unknown OHLC row; rebuild its ATR warm-up.
    let upper,lower,prevClose,bull=false,seed=0,count=0,range;
    const up=[],down=[];
    rows.forEach(r=>{
      let plotted=null;
      if (!validHlc(r)) {upper=lower=prevClose=range=undefined;bull=false;count=seed=0;}
      else {
        const tr=finite(prevClose) ? Math.max(r.high-r.low,Math.abs(r.high-prevClose),Math.abs(r.low-prevClose)) : r.high-r.low;
        if (finite(range)) range=(range*(cfg.length-1)+tr)/cfg.length;
        else {seed+=tr;count++;if(count===cfg.length)range=seed/count;}
        if(finite(range)) {
          const mid=(r.high+r.low)/2,bu=mid+cfg.factor*range,bl=mid-cfg.factor*range,first=!finite(upper);
          upper=first || bu<upper || prevClose>upper ? bu : upper;
          lower=first || bl>lower || prevClose<lower ? bl : lower;
          bull=!first && (bull ? r.close>=lower : r.close>upper);
          plotted=bull?lower:upper;
        }
        prevClose=r.close;
      }
      up.push(bull?plotted:null);down.push(bull?null:plotted);
    });
    return {plots:[line('上行',up,cfg.color),line('下行',down,cfg.signalColor)]};
  }

  function compute(kind,rows,config,closed=rows.length) {
    if (kind==='atr') return {floor:0,plots:[line('ATR',atr(rows,config.length,config.method),config.color)]};
    if (kind==='stochastic') {
      const [k,d]=stochastic(rows,config.length,config.smooth,config.signal);
      return {bounds:[0,100],levels:[config.lower,config.upper],
        plots:[line('%K',k,config.color),line('%D',d,config.signalColor)]};
    }
    const fields=sourceFields[config.source] || [config.source];
    const prices=rows.map(row=>fields.every(key=>Number.isFinite(row[key])) ? source(row,config.source) : null);
    if (kind==='sma' || kind==='wma') return {plots:[line(kind.toUpperCase(),moving(prices,config.length,kind),config.color)]};
    if (kind==='bollinger') {
      const bands=smooth(prices,[],'sma_bb',config.length,config.factor);
      return {plots:[line('中轨',bands.values,config.color),line('上轨',bands.upper,config.signalColor),line('下轨',bands.lower,config.signalColor)]};
    }
    if (kind==='obv' || kind==='mfi') return {...(kind==='mfi' ? {bounds:[0,100],levels:[20,80]} : {}),
      plots:[line(kind.toUpperCase(),flowStudy(kind,rows,config.length),config.color)]};
    if (kind==='dmi') return movement(rows,config);
    if (kind==='williams') {
      const [k]=stochastic(rows,config.length,1,1);
      return {bounds:[-100,0],levels:[-80,-20],plots:[line('%R',k.map(v=>finite(v)?v-100:null),config.color)]};
    }
    if (kind==='stochRsi') {
      const points=rsi(prices,config.length).map(v=>({low:v,high:v,close:v}));
      const [k,d]=stochastic(points,config.window,config.smooth,config.signal);
      return {bounds:[0,100],levels:[20,80],plots:[line('%K',k,config.color),line('%D',d,config.signalColor)]};
    }
    if (kind==='supertrend') return trendBands(rows,config);
    if (kind==='rsi') {
      const values=rsi(prices,config.length);
      return {bounds:[0,100],levels:[config.lower,config.upper],plots:[line('RSI',values,config.color)],
        ...(config.divergence ? {divergences:divergences(rows,values,config,closed)} : {})};
    }
    if (kind==='cci') return {levels:[-100,0,100],includeLevels:true,
      plots:[line('CCI',cci(prices,config.length),config.color)]};
    const fast=moving(prices,config.fast,config.method);
    const slow=moving(prices,config.slow,config.method);
    const subtract=(left,right)=>left.map((value,i)=>value===null || right[i]===null ? null : value-right[i]);
    const difference=subtract(fast,slow);
    const signal=moving(difference,config.signal,config.signalMethod);
    const histogram=subtract(difference,signal);
    return {levels:[0],plots:[{label:'柱',values:histogram,histogram:true},
      line('MACD',difference,config.color),line('信号',signal,config.signalColor)]};
  }

  function time(label,closeMinute) {
    if (!label) return NaN;
    const date=String(label || '').replace(' ','T');
    if (date.length===10) return Date.parse(date+'T00:00:00+08:00')+closeMinute*minute;
    if (/(?:Z|[+-]\d\d:\d\d)$/.test(date)) return Date.parse(date);
    return Date.parse(date+'+08:00');
  }

  function startTime(row,unit,end) {
    const duration=minutes[unit];
    if (duration<1440 || (unit==='daily' && row.closeDate)) return end-duration*minute;
    const date=new Date(Date.parse(row.date.slice(0,10)+'T00:00:00Z'));
    if(unit==='weekly') date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);
    if(unit==='monthly') date.setUTCDate(1);
    return date.getTime()-zone;
  }

  function project(kind,chart,config,market = {}) {
    const unit=config.timeframe==='chart' ? market.unit : config.timeframe;
    if (!market.unit) return compute(kind,chart,config);
    const closeMinute=market.closeMinute ?? 900;
    const endTime=(row,period)=>time(row.closeDate || market.closeDates?.[period]?.[row.date] || row.date,closeMinute);
    const now=market.now ?? Date.now();
    const cutoff=market.replayAt ? Math.min(now,time(market.replayAt,closeMinute)) : now;
    const reference=minutes[unit]>=1440 ? time(market.referenceDay,closeMinute) : NaN;
    const record=row=>{
      const end=endTime(row,unit);
      const start=startTime(row,unit,end);
      return {row,end,start,forming:row.forming===true || (reference>start && reference<=end)};
    };
    if (unit===market.unit) {
      if (kind!=='rsi' || !config.divergence) return compute(kind,chart,config);
      const closed=chart.findLastIndex(row=>{
        const item=record(row);
        return !item.forming && item.end<=cutoff;
      })+1;
      return compute(kind,chart,config,closed);
    }
    const basis=market.history?.[unit]?.length ? market.history[unit] : market.series?.[unit] || [];
    const prepared=basis.map(record).filter(item=>Number.isFinite(item.end));
    const usable=prepared.filter(item=>!item.forming && item.end<=cutoff);
    const closed=usable.length-1;
    const higher=minutes[unit]>minutes[market.unit];
    const candidate=prepared.at(-1);
    const lastChart=chart.at(-1);
    const useForming=higher && !config.waitClose && !market.replayAt && lastChart && candidate &&
      (candidate.forming || candidate.end>cutoff) && candidate.start<=cutoff &&
      endTime(lastChart,market.unit)>candidate.start && endTime(lastChart,market.unit)<=candidate.end;
    if (useForming) usable.push(candidate);
    let cursor=-1;
    const chartEnds=chart.map(row=>endTime(row,market.unit));
    const projection=chart.map((row,i)=>{
      const rawEnd=chartEnds[i];
      if (!Number.isFinite(rawEnd)) return -1;
      const end=Math.min(rawEnd,cutoff);
      while (cursor<closed && usable[cursor+1].end<=end) cursor++;
      if (useForming && i===chart.length-1) return closed+1;
      // The source can close between chart bars (e.g. a month ending midweek).
      // Carry its confirmed value forward, bounded by the chart and replay times.
      if (higher) return cursor;
      return cursor>=0 && usable[cursor].end>startTime(row,market.unit,rawEnd) ? cursor : -1;
    });
    const study=compute(kind,usable.map(item=>item.row),config,closed+1);
    if (study.divergences?.length) {
      const indexFor=sourceIndex=>{
        const end=usable[sourceIndex].end;
        const index=chartEnds.findIndex(value=>value>=end);
        return index>=0 && end>startTime(chart[index],market.unit,chartEnds[index]) ? index : -1;
      };
      study.divergences=study.divergences.map(event=>({...event,pivot:indexFor(event.pivot),
        previous:indexFor(event.previous),confirmed:indexFor(event.confirmed)}))
        .filter(event=>event.pivot>=0 && event.confirmed>=0);
    }
    return {...study,period:timeframes[unit],unavailable:!prepared.length,
      plots:study.plots.map(plot=>({...plot,values:projection.map(index=>plot.values[index] ?? null)}))};
  }

  const enabledCount=settings=>Object.keys(definitions).filter(kind=>settings.technical_studies?.[kind]?.enabled===true).length;
  globalThis.AplusTechnicalStudies={definitions,fields,timeframes,normalize,compute,project,enabledCount,divergences};
})();
