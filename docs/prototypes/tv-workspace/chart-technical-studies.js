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
    ichimoku:{label:'Ichimoku 一目均衡表',fields:[['conversion','转换线周期',9,lengths],['base','基准线周期',26,lengths],
      ['spanB','先行 B 周期',52,lengths],['displacement','位移计数（含原柱，26 = 25 个间隔）',26,lengths],color(),otherColor]},
    dailyPivots:{label:'Pivot Points 日枢轴',fields:[color('#edc779')]},
    weeklyPivots:{label:'Pivot Points 周枢轴',fields:[color('#edc779')]},
    monthlyPivots:{label:'Pivot Points 月枢轴',fields:[color('#edc779')]},
    supertrend:{label:'Supertrend 超级趋势',fields:[inputLength('ATR 周期',10),factor('ATR 倍数',3),color('#48b59b'),otherColor]},
  });
  const pivotKinds=['dailyPivots','weeklyPivots','monthlyPivots'];
  const timed=kind=>kind==='ichimoku'||pivotKinds.includes(kind);
  const pivotBasis={dailyPivots:'A股日线 · 上一完整交易日',weeklyPivots:'A股日线 · 上一完整交易周',monthlyPivots:'A股日线 · 上一完整交易月'};
  const fields=kind=>[...definitions[kind].fields,...(timed(kind)
    ? [['timeframe','计算周期','chart',{chart:pivotKinds.includes(kind)?pivotBasis[kind]:'图表周期 · 已确认柱'}]]
    : [['timeframe','计算周期','chart',timeframes],['waitClose','等待高周期收盘',true]]), ['paneOrder','副图顺序（上至下）',Object.keys(definitions).indexOf(kind)+1,[1,64]],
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

  // Confirmation-time series are separate from chart-space geometry. Displaced
  // Chikou can be drawn on older slots, but an older readout never learns a later close.
  function ichimoku(rows,cfg) {
    // Two monotone queues per window: linear time even with long snapshot history.
    const midpoints=n=>{
      let highs=[],lows=[],hi=0,lo=0,since=0;
      return rows.map((r,i)=>{
        if(!validHlc(r)){highs=[];lows=[];hi=lo=0;since=i+1;return null;}
        if(highs[hi]<=i-n)hi++; if(lows[lo]<=i-n)lo++;
        while(highs.length>hi&&rows[highs.at(-1)].high<=r.high)highs.pop();
        while(lows.length>lo&&rows[lows.at(-1)].low>=r.low)lows.pop();
        highs.push(i);lows.push(i);
        return i-since+1>=n?(rows[highs[hi]].high+rows[lows[lo]].low)/2:null;
      });
    };
    const d=cfg.displacement-1, n=rows.length;
    const conversion=midpoints(cfg.conversion),base=midpoints(cfg.base),rawB=midpoints(cfg.spanB);
    const spanA=Array(n+d).fill(null),spanB=Array(n+d).fill(null);
    const close=[],chikou=Array(n).fill(null);
    rows.forEach((row,i)=>{
      const cv=conversion[i],bs=base[i];
      spanA[i+d]=finite(cv)&&finite(bs)?(cv+bs)/2:null;
      spanB[i+d]=rawB[i];
      const knownClose=validHlc(row)?row.close:null;
      close.push(knownClose);
      if(i>=d)chikou[i-d]=knownClose;
    });
    return {cloud:true,period:'图表周期 · 仅已收盘',observed:n,plots:[
      line('转换线',conversion,cfg.color),line('基准线',base,cfg.signalColor),
      {...line('先行 A（所在柱）',spanA.slice(0,n),'#50b697'),drawValues:spanA},
      {...line('先行 B（所在柱）',spanB.slice(0,n),'#d8888e'),drawValues:spanB},
      {...line('迟行线（原柱收盘）',close,'#b29bfa'),drawValues:chikou}]};
  }

  // UTC here represents an exchange DATE, not the instant a Chinese bar closes.
  const dayLabel=ms=>new Date(ms).toISOString().slice(0,10);
  function dayStamp(label) {
    if(typeof label!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(label))return NaN;
    const t=Date.parse(label+'T00:00:00Z');
    return finite(t)&&dayLabel(t)===label?t:NaN;
  }
  function openDay(t,calendar) {
    const d=new Date(t), w=d.getUTCDay(), label=dayLabel(t);
    if(w===0 || w===6)return false;
    const closures=calendar?.[label.slice(0,4)];
    return Array.isArray(closures)?!closures.some(([a,b])=>a<=label.slice(5)&&label.slice(5)<=b):null;
  }
  function priorWeek(monday,calendar) {
    // Skip a week only when *all* its sessions are officially closed.
    for(let back=1;back<=8;back++){
      const sessions=[];
      for(let i=0;i<5;i++){
        const d=monday+(i-7*back)*day, state=openDay(d,calendar);
        if(state===null)return null;
        if(state)sessions.push(d);
      }
      if(sessions.length)return sessions;
    }
    return null;
  }
  function priorDay(stamp,calendar) {
    for(let back=1;back<=30;back++){
      const d=stamp-back*day, state=openDay(d,calendar);
      if(state===null)return null;
      if(state)return [d];
    }
    return null;
  }
  function priorMonth(stamp,calendar) {
    const at=new Date(stamp);
    for(let back=1;back<=3;back++){
      const first=Date.UTC(at.getUTCFullYear(),at.getUTCMonth()-back,1);
      const following=Date.UTC(at.getUTCFullYear(),at.getUTCMonth()-back+1,1);
      const sessions=[];
      for(let d=first;d<following;d+=day){
        const state=openDay(d,calendar);
        if(state===null)return null;
        if(state)sessions.push(d);
      }
      if(sessions.length)return sessions;
    }
    return null;
  }
  const pivotPeriod={dailyPivots:'传统日枢轴 · A股日线',weeklyPivots:'传统周枢轴 · A股日线',monthlyPivots:'传统月枢轴 · A股日线'};
  function pivots(kind,rows,calendar,cfg) {
    const ids=['P','R1','S1','R2','S2','R3','S3','R4','S4','R5','S5'];
    const values=ids.map(()=>[]),known=new Map();
    let last=-Infinity,group=null,levels=null;
    for(const row of rows){
      const t=dayStamp(row.date);
      if(!finite(t)||t<last){known.clear();group=null;levels=null;}
      let current=null,want=null;
      if(finite(t)){
        if(kind==='dailyPivots'){current=t;want=priorDay(t,calendar);}
        else if(kind==='monthlyPivots'){
          const at=new Date(t);current=at.getUTCFullYear()*12+at.getUTCMonth();want=priorMonth(t,calendar);
        }else{current=t-(new Date(t).getUTCDay()+6)%7*day;want=priorWeek(current,calendar);}
      }
      if(current!==group && current!==null){
        group=current;
        levels=null;
        if(want && known.size===want.length && want.every(d=>known.get(d))){
          const basis=want.map(d=>known.get(d)),h=Math.max(...basis.map(r=>r.high)),
            l=Math.min(...basis.map(r=>r.low)),c=basis.at(-1).close,p=(h+l+c)/3;
          levels=[p,2*p-l,2*p-h,p+h-l,p-h+l,2*p+h-2*l,2*p-2*h+l,
            3*p+h-3*l,3*p-3*h+l,4*p+h-4*l,4*p-4*h+l];
        }
        known.clear();
      }
      const anchor=finite(t)&&openDay(t,calendar)===true&&t>last&&row.pivotAnchor!==false;
      const usable=anchor&&validHlc(row);
      if(finite(t))known.set(t,usable?row:null);
      values.forEach((v,j)=>v.push(anchor&&levels?levels[j]:null));
      if(finite(t))last=Math.max(last,t);
    }
    return {period:pivotPeriod[kind],sessionLevels:true,
      plots:ids.map((id,j)=>line(id,values[j],j===0?cfg.color:(j%2?'#dc8c93':'#51b99d')))};
  }

  function compute(kind,rows,config,closed=rows.length,calendar) {
    if(timed(kind)){
      const known=rows.map((r,i)=>i<closed&&r.forming!==true?r:{date:r.date,pivotAnchor:i<closed&&r.pivotAnchor!==false});
      return kind==='ichimoku'?ichimoku(known,config):pivots(kind,known,calendar,config);
    }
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
    if (!market.unit) return compute(kind,chart,config,chart.length,market.calendar);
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
    if(timed(kind)){
      const unsupported=unit!==market.unit||market.external||
        (pivotKinds.includes(kind)&&(market.unit!=='daily'||!market.calendar));
      // Like workbench.chart_workspace.bar_close_time: domestic daily/weekly/monthly
      // observations are confirmed at 19:00 Shanghai, not at the 15:00 bell.
      const watermark=minutes[unit]>=1440?19*60:closeMinute;
      const asOf=market.replayAt?Math.min(now,time(market.replayAt,watermark)):now;
      const visible=chart.map(row=>{
        if(unsupported)return {date:row.date};
        const item=record(row),end=time(row.closeDate||market.closeDates?.[unit]?.[row.date]||row.date,watermark);
        const confirmed=!item.forming && finite(end) && end<=asOf;
        if(pivotKinds.includes(kind)){
          // Current session is only an x-coordinate; not one byte of its OHLC
          // is needed for the level, and it is not a source until confirmed.
          const opened=time(row.date,570);
          return {...(confirmed?row:{date:row.date}),pivotAnchor:finite(opened)&&opened<=asOf};
        }
        return confirmed ? row : {date:row.date};
      });
      const result=compute(kind,visible,config,visible.length,market.calendar);
      if(unsupported)return {...result,unavailable:true,notice:pivotKinds.includes(kind)?'仅支持有交易日历的A股日线':'当前市场未验证收盘口径'};
      if(pivotKinds.includes(kind)&&!finite(result.plots[0].values.at(-1)))result.notice={dailyPivots:'前一交易日行情或交易日历未齐',weeklyPivots:'前周行情或交易日历未齐',monthlyPivots:'前月行情或交易日历未齐'}[kind];
      return result;
    }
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
