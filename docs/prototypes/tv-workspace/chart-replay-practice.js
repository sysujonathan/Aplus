/* Pause a real selected chart first; never infer a data source from a ticker. */
(() => {
  if (!chartBoot.production || !chartBoot.embedded || !chartBoot.workspace) return;
  let generation = 0, anchor = '', snapshot = null, pending = null, painted = null, seq = 0;
  const candle = () => (indicatorSettings.chart_type || 'candles') === 'candles';
  const build = () => {
    const bar = bars[replayIndex], meta = chartBoot.paperDataset;
    if (!generation || closingWorkspace || !replayActive || replayPlaying || linkedReplayCutoff ||
        document.body.classList.contains('workspace-inactive') || !candle() ||
        !snapshot || activeTimeframeUnit !== 'daily' || !meta || !chartBoot.sessionToken ||
        meta.id !== snapshot.id || meta.sha256 !== snapshot.sha256 || meta.code !== chartBoot.symbol ||
        !bar || bar.forming || bar.formingTail || bar.dailyReference || bar.volumePartial || bar.date !== replayCutoffDate || anchor > bar.date) return null;
    const observed = {};
    for (const k of ['date','open','high','low','close','volume']) observed[k] = bar[k];
    return {generation, anchor, cutoff:bar.date, bar:observed, snapshot, paused:true,
            unit:activeTimeframeUnit, identity:chartBoot.identity};
  };
  const ident = r => r ? JSON.stringify([chartBoot.sessionToken,r]) : '';
  window.aplusPaperReplayEntered = cutoff => {
    generation++; anchor = cutoff; snapshot = chartBoot.paperDataset && {...chartBoot.paperDataset};
    invalidate(); if (panel.open) panel.close();
  };
  const btn = (parent, label, fn) => {
    const b=document.createElement('button');b.type='button';b.textContent=label;
    b.addEventListener('click',fn);parent.append(b);return b;
  };
  const panel=document.createElement('dialog');
  panel.setAttribute('aria-label','当前回放独立练单');
  panel.style.cssText='background:#151b25;color:#e5e9f0;border:1px solid #546174;border-radius:8px;padding:16px;max-width:min(500px,88vw);font:13px sans-serif';
  document.body.append(panel);
  const title=document.createElement('h3'); title.textContent='当前回放 · 独立模拟练单';panel.append(title);
  const desc=document.createElement('p'); desc.textContent='仅此轮图表回放：收盘后预览，确认后最早下一根已见日线撮合。重新选起点即新账本；不读取或覆盖研究实验室旧账本，不向券商发单。改单只换剩余数量和原单类型的价格，撤单不改已成交部分。';panel.append(desc);
  const summary=document.createElement('pre');summary.style.whiteSpace='pre-wrap';panel.append(summary);
  const fields=document.createElement('div');fields.style.cssText='display:flex;gap:6px;flex-wrap:wrap;align-items:center';panel.append(fields);
  function field(label, values, initial='') {
    const l=document.createElement('label'); l.textContent=label+' ';
    const el=document.createElement(values?'select':'input');
    if(values)for(const [v,name] of Object.entries(values)){
      const o=document.createElement('option');o.value=v;o.textContent=name;el.append(o);
    } else {el.value=initial;el.size=6;}
    el.addEventListener('input',invalidate);el.addEventListener('change',invalidate);l.append(el);fields.append(l);return el;
  }
  const side=field('方向',{buy:'买入',sell:'卖出'}),kind=field('类型',{market:'市价',limit:'限价',stop:'止损'});
  const qty=field('数量',null,'100'),price=field('指定价',null),order=field('活动模拟单',{});
  const actions=document.createElement('p');actions.style.cssText='display:flex;gap:6px;flex-wrap:wrap';panel.append(actions);
  const msg=document.createElement('p');msg.setAttribute('role','status');panel.append(msg);
  const preview=op=>() => {
    if (!painted || !validPaint()) return void msgNote('当前时点已变，请关闭并从图上重开。');
    const target=Number(order.value), number=Number(qty.value), val=price.value.trim()===''?null:Number(price.value);
    const values=op==='submit'?[side.value,kind.value,number,val] : op==='cancel'?[target]:[target,number,val];
    invalidate();
    run('preview',{op,values},x=>{
      const q=x.quote, names={submit:'新单',amend:'替换余量',cancel:'撤销余量'};
      msgNote(`${names[op]}：${q.symbol} ${q.date} · ${q.side==='buy'?'买入':'卖出'} ${q.quantity} 股，参考 ${q.reference.toFixed(3)}，预计费用 ${q.fee.toFixed(2)}。仅模拟，尚未执行。`);
      pending=x.receipt;confirm.disabled=false;
    });
  };
  btn(actions,'预览新单',preview('submit'));btn(actions,'预览改单',preview('amend'));btn(actions,'预览撤单',preview('cancel'));
  const confirm=btn(actions,'确认本次模拟操作',()=>{
    if (!pending || !validPaint()) return void invalidate();
    const receipt=pending; invalidate();run('confirm',receipt,x=>{paint(x);msgNote('模拟操作已执行，不代表成交。');});
  });
  btn(actions,'返回图表',()=>panel.close());
  const ledger=document.createElement('pre');ledger.style.cssText='max-height:150px;overflow:auto;white-space:pre-wrap';panel.append(ledger);
  function msgNote(s){msg.textContent=s;}
  function invalidate(){++seq;pending=null;confirm.disabled=true;msgNote('');}
  const validPaint=()=>painted && painted===ident(build());
  function paint(x){
    const a=x.account;
    summary.textContent=`${a.symbol}  ${x.source.source} / ${x.source.adjustment}  截止 ${a.date}（起 ${x.anchor}）
快照 ${x.source.id.slice(0,12)} / SHA ${x.source.sha256.slice(0,12)}
权益 ${a.equity.toFixed(2)} 元，现金 ${a.cash.toFixed(2)}，持仓 ${a.position} 股，最大回撤 ${x.maxDrawdown.toFixed(2)}%
模拟参数：本金 ${a.terms.cash}，每手 ${a.terms.lot}，每柱最多 ${a.terms.cap} 股，手续费 ${a.terms.fee_bps}bp，滑点 ${a.terms.slip_bps}bp`;
    order.replaceChildren();
    for(const o of x.active){
      const el=document.createElement('option');el.value=o.id;el.textContent='#'+o.id+' · 余 '+o.remaining;order.append(el);
    }
    const types={market:'市价',limit:'限价',stop:'止损'},states={pending:'待成交',partial:'部分成交',filled:'已成交',cancelled:'已撤',rejected_remainder:'余额拒绝'};
    ledger.textContent=['最近模拟委托 / 成交：',...x.orders.slice(-8).map(o=>`#${o.id} ${o.date} ${types[o.kind]} · ${states[o.state]||o.state} · 余 ${o.remaining}`),
      ...x.fills.slice(-8).map(f=>`${f.date} #${f.id} ${f.side==='buy'?'买':'卖'} ${f.quantity} 股 @ ${f.price.toFixed(3)}`)].join('\n');
  }
  async function run(action, args, ok){
    const r=build(), tag=ident(r), token=chartBoot.sessionToken, stamp=++seq;
    if(!r || !window.pywebview?.api?.chart_paper) return msgNote('快照、周期或来源未经确认，未打开练单。');
    try {
      const x=await window.pywebview.api.chart_paper(r,action,args,token);
      if(stamp!==seq || !panel.open || !tag || tag!==ident(build()))return;
      painted=tag;ok(x);
    } catch(e){if(stamp===seq && panel.open)msgNote('未执行：'+(e?.message||String(e)));}
  }
  const open=btn(document.getElementById('replayBar'),'模拟练单',()=>{
    if(!build()) return showToast('请在活动图格暂停已绑定原始快照的沪深普通日 K 回放');
    if(panel.open)return;painted=null;summary.textContent='读取当前快照…';ledger.textContent='';order.replaceChildren();
    invalidate();panel.showModal();run('open',null,paint);
  });
  open.id='replayPractice';open.className='replay-text-button';
  panel.addEventListener('close',()=>{
    // close is queued by the browser; a quick re-open already owns its request.
    if(panel.open)return;
    invalidate();painted=null;summary.textContent='';ledger.textContent='';
  });
  // A native pane switch or shortcut can supersede an outstanding bridge reply.
  // Close and clear visible account data; never leave a later ledger over an earlier chart.
  let timer=0;
  const watch=()=>{
    if(panel.open && (!build() || (painted && !validPaint())))panel.close();
    if(panel.open)timer=requestAnimationFrame(watch);else timer=0;
  };
  open.addEventListener('click',()=>{if(panel.open && !timer)timer=requestAnimationFrame(watch);});
  panel.addEventListener('keydown',e=>e.stopPropagation());
})();
