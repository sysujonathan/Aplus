/* Display-only studies. A caller supplies the exposed prefix of original bars. */
(() => {
  const {source, average, smooth} = AplusChartIndicators;
  const sourceNames = {close:'收盘',open:'开盘',high:'最高',low:'最低',hl2:'高低均价',hlc3:'典型价格',ohlc4:'OHLC 均价'};
  const sourceFields = {hl2:['high','low'],hlc3:['high','low','close'],ohlc4:['open','high','low','close']};
  const lengths = [1,500];
  const band = [0,100];
  const types = {ema:'EMA',sma:'SMA'};
  const definitions = {
    rsi:{label:'RSI 相对强弱',fields:[
      ['length','周期',14,lengths],['source','价格来源','close',sourceNames],
      ['upper','上轨',70,band],['lower','下轨',30,band],['color','线色','#b2a2f9'],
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
    stochastic:{label:'随机指标 %K / %D',fields:[
      ['length','%K 回看长度',14,lengths],['smooth','%K 平滑长度',3,lengths],['signal','%D 周期',3,lengths],
      ['upper','上轨',80,band],['lower','下轨',20,band],['color','%K 线色','#72a7fc'],['signalColor','%D 线色','#f4ab62'],
    ]},
  };

  function normalize(kind,settings = {}) {
    const def=definitions[kind];
    const checked={enabled:settings.enabled===true};
    for (const [key,,fallback,choices] of def.fields) {
      const value=settings[key];
      const valid = Array.isArray(choices) ? Number.isInteger(value) && value>=choices[0] && value<=choices[1]
        : choices ? typeof value==='string' && Object.hasOwn(choices,value)
          : typeof value==='string' && /^#[\da-f]{6}$/i.test(value);
      checked[key]=valid ? value : fallback;
    }
    if (kind==='macd' && checked.fast>=checked.slow) {checked.fast=12;checked.slow=26;}
    if (checked.lower>=checked.upper) {
      checked.upper=kind==='rsi' ? 70 : 80;
      checked.lower=kind==='rsi' ? 30 : 20;
    }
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

  function compute(kind,rows,config) {
    const line=(label,values,color)=>({label,values,color});
    if (kind==='atr') return {floor:0,plots:[line('ATR',atr(rows,config.length,config.method),config.color)]};
    if (kind==='stochastic') {
      const [k,d]=stochastic(rows,config.length,config.smooth,config.signal);
      return {bounds:[0,100],levels:[config.lower,config.upper],
        plots:[line('%K',k,config.color),line('%D',d,config.signalColor)]};
    }
    const fields=sourceFields[config.source] || [config.source];
    const prices=rows.map(row=>fields.every(key=>Number.isFinite(row[key])) ? source(row,config.source) : null);
    if (kind==='rsi') {
      return {bounds:[0,100],levels:[config.lower,config.upper],
        plots:[line('RSI',rsi(prices,config.length),config.color)]};
    }
    const fast=moving(prices,config.fast,config.method);
    const slow=moving(prices,config.slow,config.method);
    const subtract=(left,right)=>left.map((value,i)=>value===null || right[i]===null ? null : value-right[i]);
    const difference=subtract(fast,slow);
    const signal=moving(difference,config.signal,config.signalMethod);
    const histogram=subtract(difference,signal);
    return {levels:[0],plots:[{label:'柱',values:histogram,histogram:true},
      line('MACD',difference,config.color),line('信号',signal,config.signalColor)]};
  }

  const enabledCount=settings=>Object.keys(definitions).filter(kind=>settings.technical_studies?.[kind]?.enabled===true).length;
  globalThis.AplusTechnicalStudies={definitions,normalize,compute,enabledCount};
})();
