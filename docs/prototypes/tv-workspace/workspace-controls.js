/* Workspace owns shared controls. Each isolated renderer owns its editor. */
(() => {
  const workspace = chartBoot.workspace;
  if (!workspace) return;
  document.body.classList.add('shared-workspace');
  document.body.classList.toggle('workspace-multi',workspace.multi === true);
  document.body.classList.toggle('workspace-inactive',workspace.active === false);
  let pending = 0, pointer = null, applying = false;
  window.aplusWorkspaceSaveStarted = () => { pending++; };
  window.aplusWorkspaceSaveFinished = () => { pending = Math.max(0, pending - 1); };
  const scope = kind => ({kind, layout:workspace.layout, pane:workspace.pane});
  const ensureScopes = () => userObjects.forEach(object => {
    if (!object.shareScope && !object._legacyScope) object.shareScope = scope(workspace.defaultScope || 'pane');
  });
  // Legacy objects are globally visible, explicitly marked so new tool defaults
  // cannot silently reassign their ownership on the next ordinary edit.
  userObjects.forEach(object => { if (!object.shareScope) object.shareScope = {kind:'global'}; });
  window.aplusWorkspaceBeforeSave = ensureScopes;
  window.aplusWorkspaceConfirmDelete = objects => {
    const excluded=new Set(window.AplusRegression?.absent(objects)||[]);
    const shared=objects.filter(object=>!excluded.has(object)&&(object.shareScope?.kind || 'global')!=='pane');
    return !shared.length || window.confirm(`将删除 ${shared.length} 个共享图形，其他引用它们的图格也会移除。可用撤销恢复。继续？`);
  };
  const selected = document.querySelector('#selectedObject');
  const picker = document.createElement('select');
  picker.title = '绘图共享范围；缩小范围会保留共享原件并生成独立副本';
  picker.setAttribute('aria-label','绘图共享范围');
  for (const [value, text] of [['','共享范围…'],['pane','本图'],['layout','当前布局'],['global','全部布局']]) {
    const option = document.createElement('option'); option.value=value; option.textContent=text; picker.append(option);
  }
  selected.append(picker);
  picker.addEventListener('change', () => {
    const object = objectAtSelection(), target = picker.value; picker.value='';
    if (!object || !target) return;
    const old = object.shareScope?.kind || 'global';
    if (old === target) return;
    const rank={pane:0,layout:1,global:2};
    if (rank[target] < rank[old] && !window.confirm('保留共享原图形，并在所选范围创建独立副本？')) return;
    rememberObjects();
    if (rank[target] < rank[old]) {
      const copy = structuredClone(object); copy.id=crypto.randomUUID(); copy.shareScope=scope(target);
      userObjects.push(copy); selectedId=copy.id;
    } else object.shareScope=scope(target);
    savePrototypeState(); updateObjectTree(); renderWorkspace();
  });
  // Named positions live in the pane's own versioned Store document, not browser storage.
  const stampOK = value => typeof value === 'string' && value.length <= 35 &&
    /^\d{4}-\d{2}-\d{2}(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?$/.test(value);
  const marks = (Array.isArray(chartBoot.state?.replayMarks) ? chartBoot.state.replayMarks : [])
    .filter(m=>m && typeof m.name==='string' && m.name.trim() && m.name.length<=40 &&
      typeof m.unit==='string' && stampOK(m.clock)).slice(0,30);
  window.aplusNamedReplayMarks = () => marks.map(({name,unit,clock})=>({name,unit,clock}));
  function restoreNamedMark(mark) {
    if (linkedReplayCutoff) { showToast('请在发起回放的图格选择书签'); return false; }
    const series = chartBoot.series || {}, data = series[mark.unit];
    if (!data?.length) { showToast('书签的历史周期未加载；当前画面不变'); return false; }
    const minute = /^m\d+$/.test(mark.unit), external = Boolean(chartBoot.externalMarket);
    let confirmed = false, index = -1;
    if (external) {
      index = data.findIndex(row=>row.closeDate===mark.clock && Date.parse(row.closeDate)<=Date.now());
      confirmed = index >= 0;
    } else if (minute) {
      index = data.findIndex(row=>(chartBoot.seriesCloseDates?.[mark.unit]?.[row.date] || row.date)===mark.clock);
      confirmed = index >= 0;
    } else {
      confirmed = Boolean(series.daily?.some(row=>row.date===mark.clock && !row.forming &&
        !row.dailyReference && !row.formingTail));
    }
    if (!confirmed) { showToast('书签时点缺少同一根历史柱；未跳到邻近日期'); return false; }
    // Validate before mutating prior replay/view. Restore from the full source
    // (a current replay might only contain a historical prefix/cross-period bar).
    const frame = external ? {rows:structuredClone(data),index} :
      AplusChartIndicators.replayFrame(series,mark.unit,mark.clock,chartBoot.seriesCloseDates);
    if (frame.index<0) { showToast('没有可重现的历史柱'); return false; }
    const before = replayActive ? preReplayView : {
      count:viewCount, offset:viewOffset, priceZoom, priceCenterOffset,timeframe:activeTimeframeUnit,
      ...window.aplusComparisonPriceView?.()};
    if (mark.unit!==activeTimeframeUnit) {
      // Replaying a different clock must not coerce dates through the prior replay.
      if (replayActive) leaveReplay(false);
      if (mark.unit!==activeTimeframeUnit && !switchProductionTimeframe(mark.unit,false)) return false;
    }
    clearInterval(replayTimer);replayTimer=null;replayPlaying=false;
    preReplayView=before;replayActive=true;replayIndex=frame.index;replayCutoffDate=mark.clock;viewOffset=0;
    bars.splice(0,bars.length,...frame.rows);
    finishReplayEntry();return true;
  }
  function openReplayLedger() {
    document.querySelector('#namedReplayLedger')?.remove();
    const dialog=document.createElement('dialog');
    dialog.id='namedReplayLedger';
    dialog.setAttribute('aria-label','回放书签');
    Object.assign(dialog.style,{background:'#1b202b',color:'#dde1ea',padding:'16px',maxWidth:'92%',
      maxHeight:'80%',overflow:'auto',border:'1px solid #555'});
    const title=document.createElement('strong');title.textContent='本图回放书签';
    const description=document.createElement('p');description.textContent='按布局、图格、标的和行情口径保存；恢复到原周期和时钟，不用最近数据代替。';
    const rows=document.createElement('div'),name=document.createElement('input'),hint=document.createElement('p');
    hint.setAttribute('role','status');name.placeholder='书签名称';name.maxLength=40;name.setAttribute('aria-label','书签名称');
    const button=(text,action)=>{const b=document.createElement('button');b.type='button';b.textContent=text;
      b.addEventListener('click',action);return b;};
    const draw=()=>{
      rows.replaceChildren();
      for (const m of marks) {
        const line=document.createElement('p'),label=document.createElement('span');
        label.textContent=m.name+' · '+m.unit+' · '+m.clock+' ';
        line.append(label,button('恢复',()=>{if(restoreNamedMark(m))dialog.close();else hint.textContent='原时点未恢复，请检查图表所载历史与周期。';}),
          button('删除',()=>{marks.splice(marks.indexOf(m),1);savePrototypeState();draw();}));
        rows.append(line);
      }
      if(!marks.length) rows.textContent='尚无命名书签。';
    };
    const save=button('保存当前回放点',()=>{
      if(!replayActive || linkedReplayCutoff || replayPlaying || !stampOK(replayCutoffDate)){
        hint.textContent='请先暂停主图回放，再保存书签。';return;
      }
      const label=name.value.trim();if(!label || marks.some(m=>m.name===label)){
        hint.textContent='请输入不重复的书签名。';return;
      }
      if(marks.length>=30){hint.textContent='本图已有 30 个书签，请先删除不用的条目。';return;}
      marks.push({name:label,unit:activeTimeframeUnit,clock:replayCutoffDate});
      savePrototypeState();name.value='';hint.textContent='已提交本机保存，请留意图表保存状态。';draw();
    });
    dialog.addEventListener('close',()=>dialog.remove());
    dialog.append(title,description,rows,name,save,hint,button('关闭',()=>dialog.close()));
    document.body.append(dialog);draw();dialog.showModal();
  }
  // A pin is an independently valued research series, never a tradable OHLC symbol.
  let spreadStudy = null, spreadLabel = null;
  const spreadClock = () => (typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff) ||
    (typeof replayCutoffDate!=='undefined' && replayCutoffDate) || null;
  const spreadBlind = () => replayActive || Boolean(typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff);
  const spreadEligible = item => item && item.identity===chartBoot.identity && item.source===chartBoot.source &&
    item.adjustment===chartBoot.adjustment && !chartBoot.externalMarket && activeTimeframeUnit==='daily' &&
    !['renko','lineBreak','kagi','pointFigure','footprint','range'].includes(indicatorSettings.chart_type) &&
    item.blind===spreadBlind() && (!item.blind || item.clock===spreadClock()) &&
    !(typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff && !document.querySelector('#linkedReplayCurtain').hidden);
  const hideSpreadLabel = () => { if(spreadLabel) spreadLabel.hidden=true; };
  function acceptSpread(v) {
    if(v==null){spreadStudy=null;hideSpreadLabel();renderWorkspace();return true;}
    if (!spreadEligible(v) || !/^spread:[a-f0-9]{24}$/.test(v.id||'') || typeof v.formula!=='string' ||
        v.formula.length>220 || !/^\d{4}-\d\d-\d\d$/.test(v.through) || !Array.isArray(v.rows) ||
        !v.rows.length || v.rows.length>5000 ||
        (v.blind && v.through>AplusChartIndicators.replayDayAtClock(spreadClock()))) {
      showToast('公式口径、图格或回放时点不匹配；未替换现有副图'); return false;
    }
    const points=new Map();let last='';
    for(const row of v.rows) {
      if (!Array.isArray(row) || row.length!==3 || typeof row[0]!=='string' ||
          !/^\d{4}-\d\d-\d\d$/.test(row[0]) || row[0]<=last || row[0]>v.through ||
          (row[1]!==null && !Number.isFinite(row[1])) || typeof row[2]!=='string' || row[2].length>150) {
        showToast('公式数据日期或取值无效，保留先前图层');return false;
      }
      points.set(row[0],[row[1],row[2]]);last=row[0];
    }
    const {rows,...meta}=v;spreadStudy={...meta,points};hideSpreadLabel();renderWorkspace();
    if(!canvas._view?.spreadPane)showToast('已载入公式；图格空间不足时请放大');
    return true;
  }
  window.aplusSpreadPane = (rows,top,bottom) => {
    hideSpreadLabel();
    if(!spreadEligible(spreadStudy) || bottom-top<125 || !rows.length) return null;
    const height=Math.min(108,Math.max(48,Math.round((bottom-top)*.25)));
    let lo=Infinity,hi=-Infinity, n=0;
    const values=rows.map(row=>{const value=spreadStudy.points.get(row.date)?.[0];
      if(Number.isFinite(value)){lo=Math.min(lo,value);hi=Math.max(hi,value);n++;return value;}return null;});
    return {top:bottom-height,bottom,height,values,n,lo:n?lo:null,hi:n?hi:null,
      formula:spreadStudy.formula,through:spreadStudy.through,id:spreadStudy.id};
  };
  const spreadNumber = v => Number.isFinite(v)?Number(v.toPrecision(7)).toString():'—';
  window.aplusDrawSpreadPane = (ctx,view) => {
    const p=view.spreadPane;
    if(!p || !spreadEligible(spreadStudy))return;
    const {left,width,right}=view, scale=Math.max(Math.abs(p.hi),Math.abs(p.lo))||1;
    const hi=p.hi/scale,lo=p.lo/scale;
    const y=v=>p.top+17+(p.height-21)*(hi===lo?.5:(hi-v/scale)/(hi-lo));
    ctx.save();ctx.strokeStyle='#394451';ctx.beginPath();ctx.moveTo(left,p.top+.5);
    ctx.lineTo(width-right,p.top+.5);ctx.stroke();
    ctx.font='10px Segoe UI';ctx.fillStyle='#9bb7b5';ctx.textAlign='left';
    ctx.fillText('公式日收盘 '+p.formula+(p.n?'':' · 当前范围无对齐值'),left+3,p.top+12,Math.max(12,view.plotWidth-6));
    if(p.n){
      ctx.fillText(spreadNumber(p.hi),width-right+4,p.top+13,Math.max(10,right-6));
      if(p.hi!==p.lo)ctx.fillText(spreadNumber(p.lo),width-right+4,p.bottom-4,Math.max(10,right-6));
      ctx.beginPath();ctx.rect(left,p.top+15,view.plotWidth,p.height-15);ctx.clip();
      ctx.strokeStyle='#65d8b0';ctx.fillStyle='#65d8b0';ctx.lineWidth=1.4;
      ctx.beginPath();let adjacent=false;
      p.values.forEach((v,i)=>{if(v==null){adjacent=false;return;}
        const x=view.xGlobal(view.begin+i),yy=y(v);
        if(adjacent)ctx.lineTo(x,yy);
        else {ctx.moveTo(x,yy);ctx.fillRect(x-1,yy-1,2,2);}
        adjacent=true;});
      ctx.stroke();
    }
    ctx.restore();
  };
  function spreadHover(event) {
    const view=canvas._view,p=view?.spreadPane;
    if(!p || !spreadEligible(spreadStudy)) { hideSpreadLabel();return; }
    const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=event.clientY-rect.top;
    if(x<view.left||x>=view.width-view.right||y<p.top||y>p.bottom){hideSpreadLabel();return;}
    const i=view.begin+Math.floor((x-view.candleLeft)/view.candleWidth);
    const date=i>=view.begin && i<view.end && i<=replayIndex?bars[i]?.date:null;
    if(!date){hideSpreadLabel();return;}
    if(!spreadLabel){
      spreadLabel=document.createElement('output');spreadLabel.id='spreadStudyReadout';
      Object.assign(spreadLabel.style,{position:'absolute',pointerEvents:'none',background:'#1b272a',color:'#c2eddf',
        font:'11px Segoe UI',padding:'2px 5px',zIndex:'2'});document.querySelector('.chart-wrap').append(spreadLabel);
    }
    const point=spreadStudy.points.get(date);
    spreadLabel.textContent=date+' · '+(point && point[0]!=null ? spreadNumber(point[0]) : point?.[1] || '当前配方无该日');
    spreadLabel.style.left=(view.left+3)+'px';spreadLabel.style.top=(p.top+15)+'px';spreadLabel.hidden=false;
  }
  canvas.addEventListener('mousemove', spreadHover);
  canvas.addEventListener('mouseleave', hideSpreadLabel);
  const actions = {undo:'undoAction',redo:'redoAction',alert:'openAlert',replay:'startReplay',
    snapshot:'snapshot',objects:'togglePanel'};
  const comparisons = new Map();
  const comparisonLegend = document.createElement('div');
  comparisonLegend.className = 'comparison-legend';
  comparisonLegend.hidden = true;
  document.querySelector('.chart-wrap').append(comparisonLegend);
  const comparisonColors = ['#bda0ff','#5bd7b2','#ffb454','#65baff','#f589b4'];
  let comparisonIdentity = chartBoot.identity, comparisonToken = chartBoot.sessionToken;
  const minutePeriod = () => /^m\d+$/.test(activeTimeframeUnit);
  const compatibleComparison = value => minutePeriod()
    ? !chartBoot.externalMarket && (!chartBoot.live?.source || chartBoot.live.source === '腾讯分钟行情') &&
      (!chartBoot.live?.adjustment || chartBoot.live.adjustment === '不复权') &&
      value.minuteSource === '腾讯分钟行情' && value.minuteAdjustment === '不复权'
    : value.source === chartBoot.source && value.adjustment === chartBoot.adjustment;
  function refreshComparisonIdentity() {
    if (comparisonIdentity !== chartBoot.identity || comparisonToken !== chartBoot.sessionToken) {
      comparisons.clear();
      comparisonLegend.replaceChildren();
      comparisonIdentity = chartBoot.identity;
      comparisonToken = chartBoot.sessionToken;
    }
  }
  const comparisonReplay = () => replayActive || (typeof linkedReplayCutoff !== 'undefined' && Boolean(linkedReplayCutoff));
  const minuteStamp = stamp => typeof stamp === 'string' ?
    (stamp.length === 10 ? stamp + ' 15:00' : stamp.slice(0,16).replace('T',' ')) : '';
  const comparisonClock = () => minuteStamp(
    (typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff) ||
    (typeof replayCutoffDate !== 'undefined' && replayCutoffDate));
  const archival = item => item.history?.version === 1;
  // Never promote an intraday live update (or a terminal partial week/month) into a historical close.
  function pricesFor(item) {
    if (!compatibleComparison(item)) return null;
    const unit = activeTimeframeUnit;
    if (!comparisonReplay()) return item.series[unit];
    if (!archival(item)) return null;
    const clock = comparisonClock(), cached = item.replayMaps[unit];
    if (cached?.clock === clock) return cached.prices;
    const prices = new Map();
    for (const [date, row] of item.closed[unit] || []) {
      if (clock && row.at <= clock) prices.set(date, row.close);
    }
    item.replayMaps[unit] = {clock, prices};
    return prices;
  }
  function addHistory(item, unit, rows, older = false) {
    const series = item.series[unit] ||= new Map(), closed = item.closed[unit] ||= new Map();
    for (const row of rows) {
      if (!Number.isFinite(row.close) || typeof row.date !== 'string') continue;
      if (!older || !series.has(row.date)) series.set(row.date, row.close);
      if (archival(item) && row.confirmedAt) closed.set(row.date, {close:row.close, at:minuteStamp(row.confirmedAt)});
    }
    delete item.replayMaps[unit];
  }
  // Each pane pins the selected snapshot. Only fetch earlier real closes for the newly exposed
  // chart range. A request that finishes after a switch/removal cannot mutate the new selection.
  async function fillHistory(item, unit, start, retry) {
    const edge = item.history?.older?.[unit];
    if (!edge || !start || edge.before <= start || edge.before <= edge.first) return;
    if (item.pending[unit]) await item.pending[unit];
    if (item.pending[unit]) return fillHistory(item, unit, start, retry);
    if (edge.before <= start || edge.before <= edge.first || comparisons.get(item.symbol) !== item) return;
    if (!retry && item.failed[unit] === start) return;
    const id = chartBoot.identity, token = chartBoot.sessionToken;
    const current = () => id === chartBoot.identity && token === chartBoot.sessionToken && comparisons.get(item.symbol) === item;
    const target = start > edge.first ? start : edge.first;
    const task = (async () => {
      try {
        while (current() && edge.before > target) {
          const before = edge.before;
          const api = window.pywebview?.api;
          if (!api?.read_comparison_history) throw Error('比较历史读取入口不可用');
          const page = await api.read_comparison_history(item.symbol, item.history.dataset, unit, target, before, token);
          if (!current()) return;
          if (!Array.isArray(page?.rows) || typeof page.before !== 'string' || page.before < target || page.before >= before ||
              page.rows.some(row => !row || row.date < page.before || row.date >= before)) throw Error('比较行情分页不匹配');
          addHistory(item, unit, page.rows, true);
          edge.before = page.before;
        }
        delete item.failed[unit];
      } catch (error) {
        if (current()) {
          item.failed[unit] = start;
          throw error;
        }
      }
    })();
    item.pending[unit] = task;
    try { await task; }
    finally {
      if (item.pending[unit] === task) delete item.pending[unit];
      if (current() && activeTimeframeUnit === unit) renderWorkspace();
    }
  }
  window.aplusLoadComparisonHistory = async (retry = false) => {
    refreshComparisonIdentity();
    const unit = activeTimeframeUnit, start = chartBoot.series?.[unit]?.[0]?.date;
    await Promise.all([...comparisons.values()].filter(compatibleComparison)
      .map(item => fillHistory(item, unit, start, retry)));
  };
  window.aplusComparisonColumns = () => {
    refreshComparisonIdentity();
    return [...comparisons.values()].filter(item => !comparisonReplay() || archival(item))
      .map(item => ({label:`${item.symbol} 收盘`, closes:pricesFor(item), historical:comparisonReplay() && archival(item)}));
  };
  const priceAxisWidth = 62;
  window.aplusComparisonScales = (rows, width, right = 61) => {
    refreshComparisonIdentity();
    void window.aplusLoadComparisonHistory().catch(() => {}); // Legend reports failures; export retries explicitly.
    const limit = Math.max(0, Math.floor((width - right - 151) / priceAxisWidth));
    const axes = [];
    for (const item of comparisons.values()) {
      if (axes.length >= limit) break;
      if (item.mode !== 'price' || !compatibleComparison(item)) continue;
      const prices = pricesFor(item);
      const points = [];
      rows.forEach((row, index) => {
        const price = prices?.get(row.date);
        if (Number.isFinite(price) && price > 0) points.push({index, price, date:row.date});
      });
      if (points.length < 2) continue;
      const values = points.map(point => point.price);
      const low = Math.min(...values), high = Math.max(...values);
      const padding = Math.max(high - low, high * .01) * .08;
      axes.push({symbol:item.symbol, color:item.color, points, low:Math.max(0, low-padding),
        high:high+padding, left:axes.length * priceAxisWidth, width:priceAxisWidth});
    }
    return axes;
  };
  function comparisonReturns(rows, mode) {
    refreshComparisonIdentity();
    const eligible = [...comparisons.values()].filter(item => item.mode === mode && pricesFor(item)?.size);
    if (!eligible.length) return null;
    const matched = [];
    rows.forEach((row, index) => {
      if (row.close > 0 && eligible.every(item => pricesFor(item).get(row.date) > 0)) {
        matched.push({row,index});
      }
    });
    if (matched.length < 2) return null;
    let low = 0, high = 0;
    const line = (symbol, color, close) => {
      const first = close(matched[0].row);
      const points = matched.map(({row,index}) => {
        const pct = (close(row) / first - 1) * 100;
        low = Math.min(low,pct);
        high = Math.max(high,pct);
        return {index,pct};
      });
      return {symbol,color,points};
    };
    const lines = [line(null, '#d8dce4', row=>row.close),
      ...eligible.map(item => line(item.symbol,item.color,row=>pricesFor(item).get(row.date)))];
    return {base:matched[0].row.close, date:matched.at(-1).row.date, low, high, lines};
  }
  let priceView = null;
  window.aplusComparisonPriceView = () => priceView;
  window.aplusUpdateComparisonAxis = enabled => {
    if (enabled && !priceView) {
      priceView = {priceZoom,priceCenterOffset};
      priceZoom = 1;
      priceCenterOffset = 0;
    } else if (!enabled && priceView) {
      ({priceZoom,priceCenterOffset} = priceView);
      priceView = null;
    }
  };
  window.aplusSharedComparison = rows => comparisonReturns(rows, 'shared');
  window.aplusComparisonPane = (rows, top, bottom, axes = [], left = 8, shared = null, formatShared) => {
    refreshComparisonIdentity();
    comparisonLegend.hidden = !comparisons.size || (comparisonReplay() && ![...comparisons.values()].some(archival));
    if (comparisonLegend.hidden) return null;
    const pane = bottom - top >= 130 ? comparisonReturns(rows, 'percent') : null;
    const height = pane ? Math.min(110, Math.round((bottom - top) * .27)) : 0;
    comparisonLegend.style.left = `${left + 4}px`;
    comparisonLegend.style.top = `${pane ? bottom - height + 3 : top + 24}px`;
    for (const item of comparisons.values()) {
      item.wrapper.hidden = comparisonReplay() && !archival(item);
      if (item.wrapper.hidden) continue;
      const group = item.mode === 'shared' ? shared : pane;
      const line = group?.lines.find(line => line.symbol === item.symbol);
      const value = line?.points.at(-1).pct;
      const live = !comparisonReplay() && item.live[activeTimeframeUnit];
      const axis = axes.find(axis => axis.symbol === item.symbol);
      const last = axis?.points.at(-1);
      const available = pricesFor(item)?.size;
      const missing = !available ? '当前周期无同口径行情'
        : item.mode === 'shared' ? '共同K线不足' : '需共同K线或更大图格';
      const relativeLabel = value == null ? null
        : item.mode === 'shared' && formatShared ? formatShared(value) : `${value.toFixed(2)}%`;
      const label = item.mode === 'price'
        ? `${item.symbol} · ${last ? comparisonPrice(last.price) : missing}`
        : relativeLabel == null ? `${item.symbol} · ${missing}` : `${item.symbol} ${relativeLabel}`;
      item.label.textContent = `${label}${item.failed[activeTimeframeUnit] ? ' · 历史补载失败' : live?.unavailable ? ' · 待刷新' : ''}`;
      item.label.title = comparisonReplay() ? `已确认历史行情 · 回放截至 ${comparisonClock()}`
        : `共同读数截至 ${last?.date || (line ? group.date : '无')}，比较行情末柱 ${live?.asof || '见本地行情'}`;
    }
    if (!pane) return null;
    const padding = Math.max(.1, pane.high - pane.low) * .08;
    return {top:bottom-height, bottom, height, low:pane.low-padding, high:pane.high+padding, lines:pane.lines};
  };
  window.aplusDrawSharedComparison = (ctx, view) => {
    const group = view.sharedComparison;
    if (!group) return;
    for (const {color,points} of group.lines.slice(1)) {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.35;
      ctx.beginPath();
      let previous = -2;
      for (const {index,pct} of points) {
        const x = view.xGlobal(view.begin + index);
        const y = view.y(group.base * (1 + pct / 100));
        if (index === previous + 1) ctx.lineTo(x,y);
        else ctx.moveTo(x,y);
        previous = index;
      }
      ctx.stroke();
    }
  };
  const comparisonPrice = value => Number(value.toPrecision(6)).toString();
  window.aplusDrawComparisonScales = (ctx, view) => {
    const {left, top, plotWidth, plotHeight, begin, xGlobal} = view;
    for (const axis of view.comparisonScales) {
      const toY = price => top + (axis.high - price) * plotHeight / (axis.high - axis.low);
      ctx.save();
      ctx.strokeStyle = axis.color;
      ctx.fillStyle = axis.color;
      ctx.font = '10px Segoe UI';
      ctx.textAlign = 'left';
      ctx.fillText(axis.symbol, axis.left + 4, top - 3);
      const ticks = [axis.high, (axis.high + axis.low) / 2, axis.low];
      ticks.forEach(price => ctx.fillText(comparisonPrice(price), axis.left + 4,
        Math.max(top + 10, Math.min(top + plotHeight - 3, toY(price)))));
      ctx.beginPath();
      ctx.moveTo(axis.left + axis.width, top);
      ctx.lineTo(axis.left + axis.width, top + plotHeight);
      ctx.stroke();
      ctx.beginPath();ctx.rect(left,top,plotWidth,plotHeight);ctx.clip();
      ctx.lineWidth = 1.35;
      ctx.beginPath();
      let previous = -2;
      for (const {index,price} of axis.points) {
        const x = xGlobal(begin + index);
        if (index === previous + 1) ctx.lineTo(x, toY(price));
        else ctx.moveTo(x, toY(price));
        previous = index;
      }
      ctx.stroke();
      ctx.restore();
    }
  };
  window.aplusDrawComparisonPane = (ctx, view) => {
    const pane = view.comparisonPane;
    if (!pane) return;
    const {left, width, right, plotWidth, begin, xGlobal} = view;
    const top = pane.top + 18;
    const plotHeight = Math.max(1, pane.height - 22);
    const y = value => top + (pane.high - value) * plotHeight / (pane.high - pane.low);
    ctx.save();
    ctx.strokeStyle = '#424650';
    ctx.beginPath();ctx.moveTo(left, pane.top+.5);ctx.lineTo(width, pane.top+.5);ctx.stroke();
    ctx.fillStyle = '#aab2bd';ctx.font='10px Segoe UI';ctx.textAlign='left';
    ctx.fillText('0%',width-right+8,y(0)+3);
    ctx.beginPath();ctx.rect(left,top,plotWidth,plotHeight);ctx.clip();
    ctx.beginPath();ctx.moveTo(left,y(0));ctx.lineTo(width-right,y(0));ctx.stroke();
    for (const {color,points} of pane.lines) {
      ctx.strokeStyle=color;ctx.lineWidth=1.35;ctx.beginPath();
      let previous = -2;
      for (const {index,pct} of points) {
        const x=xGlobal(begin+index);
        if (index === previous+1) ctx.lineTo(x,y(pct));
        else ctx.moveTo(x,y(pct));
        previous=index;
      }
      ctx.stroke();
    }
    ctx.restore();
  };
  window.aplusWorkspaceCommand = command => {
    if (closingWorkspace) return false;
    const {kind,value}=command;
    if (kind==='active') {
      document.body.classList.toggle('workspace-inactive',value!==true);
      return true;
    }
    if (kind==='spreadCloseStudy') return acceptSpread(value);
    if (kind==='replayLedger') { openReplayLedger(); return true; }
    if (kind==='linkedReplay' && (value === null || (typeof value === 'string' &&
        /^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}.*)?$/.test(value)))) {
      setLinkedReplayClock(value);
      if(spreadStudy && !spreadEligible(spreadStudy)){hideSpreadLabel();renderWorkspace();}
      return true;
    }
    if (typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff &&
        !document.querySelector('#linkedReplayCurtain').hidden) return false;
    if (kind === 'floatingDataWindow' && typeof value === 'boolean') {
      window.aplusChartDataWindow.setFloating(value);
      return true;
    }
    if(kind==='compare') {
      if (!value?.series || !value.symbol || !compatibleComparison(value) || (comparisonReplay() && !archival(value))) return false;
      if (!comparisons.has(value.symbol) && comparisons.size === comparisonColors.length) {
        showToast('最多同时比较五个标的，请先移除一个');
        return false;
      }
      const old = comparisons.get(value.symbol);
      const label = old?.label || document.createElement('span');
      const wrapper = old?.wrapper || document.createElement('span');
      const color = old?.color || comparisonColors.find(value =>
        ![...comparisons.values()].some(item=>item.color===value));
      label.style.color=color;
      const picker = old?.picker || document.createElement('select');
      picker.setAttribute('aria-label',`${value.symbol} 的比较显示方式`);
      if (!old) {
        for (const [name,text] of [['percent','副图百分比'],['shared','主图共用相对轴'],['price','独立价格轴']]) {
          const option = document.createElement('option');
          option.value = name;
          option.textContent = text;
          picker.append(option);
        }
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.setAttribute('aria-label',`移除比较标的 ${value.symbol}`);
        remove.title = '移除比较标的';
        remove.textContent = '×';
        remove.onclick = () => { comparisons.delete(value.symbol); wrapper.remove(); renderWorkspace(); };
        wrapper.append(label, picker, remove);
        comparisonLegend.append(wrapper);
      }
      const item = {...value,color,label,picker,wrapper,series:{},closed:{},replayMaps:{},
        pending:{},failed:{},live:{},mode:old?.mode || 'percent'};
      for (const [unit, rows] of Object.entries(value.series)) addHistory(item, unit, rows);
      picker.value = item.mode;
      picker.onchange = () => {
        item.mode = picker.value;
        renderWorkspace();
      };
      comparisons.set(value.symbol,item);
      renderWorkspace();
      return true;
    }
    if (kind === 'compareLive') {
      const item = comparisons.get(value?.symbol);
      if (!item || value.unit !== activeTimeframeUnit || !minutePeriod() || comparisonReplay() ||
          !compatibleComparison(item)) return true;
      const current = item.live[value.unit];
      if (value.unavailable) {
        item.live[value.unit] = {...current, unavailable:true};
      } else {
        if (current?.asof && value.asof < current.asof) return true;
        const existing = item.series[value.unit] || new Map();
        if ([...existing.keys()].some(date => date > value.asof)) return true;
        for (const row of value.rows) existing.set(row.date, row.close);
        const onlyLive = [...existing.keys()].filter(date => !item.closed[value.unit]?.has(date)).sort();
        for (const date of onlyLive.slice(0,Math.max(0, onlyLive.length - 8000))) existing.delete(date);
        item.series[value.unit] = existing;
        item.live[value.unit] = {asof:value.asof};
      }
      renderWorkspace();
      return true;
    }
    if (kind==='tool') {
      if (value==='priceNote') return startTool(value)===true;
      if (globalThis.AplusPitchfork?.isTool(value)) {
        if (startTool(value)===false) return false;
        showToast(globalThis.AplusPitchfork.hint);return true;
      }
      if (value==='smile') return startTool(value) === true;
      if (!['cross','cursor-dot','cursor-arrow','cursor-highlight','cursor-eraser','zoom','zoomOut','magnet','lock','text','crossLine',...Object.keys(toolNames)].includes(value)) return false;
      startTool(value, document.querySelector(`[data-tool="${value}"]`) || document.querySelector(`[data-favorite="${value}"]`)); return true;
    }
    if(kind==='visibility') {
      if(value!=null && !['drawings','indicators','strategy','all'].includes(value))return false;
      toggleChartVisibility(value ?? indicatorSettings.hide_scope);return true;
    }
    if(kind==='magnetMode') {
      if(!['weak','off'].includes(value))return false;
      if(magnetEnabled!==(value==='weak'))startTool('magnet',document.querySelector('[data-tool="magnet"]'));
      return true;
    }
    if(kind==='removeLocked') {
      if(typeof value!=='boolean')return false;
      indicatorSettings.remove_locked=value;savePrototypeState();return true;
    }
    if(kind==='remove') {
      if(!['drawings','indicators','all'].includes(value))return false;
      removeChartObjects(value);return true;
    }
    if (kind==='timeframe') {
      if (activeTimeframeUnit===value) return true;
      return switchProductionTimeframe(value);
    }
    if (kind==='chartType') return setChartType(value);
    if (kind==='defaultScope') { if (!['pane','layout','global'].includes(value)) return false; workspace.defaultScope=value; return true; }
    if (kind==='action') {
      if (value==='exportAnnotations') {
        if (!window.pywebview?.api?.save_chart_annotations) return false;
        window.aplusExportAnnotations();return true;
      }
      if (value==='exportChartData') {
        if (!window.pywebview?.api?.save_chart_data) return false;
        downloadChartData();return true;
      }
      if (value==='snapshotPortable') {
        return window.aplusOpenSnapshotPreview();
      }
      if (value==='snapshotSave') {
        downloadChartSnapshot();return true;
      }
      if (value==='snapshotLink' || value==='snapshotOpen') {
        if (!window.pywebview?.api?.local_snapshot) return false;
        localChartSnapshot(value==='snapshotLink'?'link':'open');return true;
      }
      if(value==='settings') {
        if (document.querySelector('#workspaceChartSettings')) return false;
        const dialog=document.createElement('dialog');dialog.style.cssText='background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:20px';
        dialog.id='workspaceChartSettings';
        dialog.innerHTML=`<h3>活动图设置</h3>
          <p><label><input type="checkbox" data-grid="horizontal_grid"> 横向网格线</label></p>
          <p><label><input type="checkbox" data-grid="vertical_grid"> 纵向网格线</label></p>
          <p><label><input type="checkbox" data-display="inverted_scale"> 反转价格轴</label></p>
          <p><label><input type="checkbox" data-display="session_breaks"> 盘中交易日分隔线</label></p>
          <button data-close>关闭</button>`;
        dialog.querySelectorAll('[data-grid], [data-display]').forEach(input=>{
          const key=input.dataset.grid || input.dataset.display;
          input.checked=indicatorSettings[key] ?? Boolean(input.dataset.grid);
          input.onchange=()=>setChartDisplayOption(key,input.checked);
        });
        dialog.querySelector('[data-close]').onclick=()=>dialog.close();dialog.onclose=()=>dialog.remove();document.body.append(dialog);dialog.showModal();return true;
      }
      const element = value==='indicators' ? document.querySelector('[title="技术指标"]') :
        document.getElementById(actions[value]);
      if (!element) return false; element.click(); return true;
    }
    if (kind==='rangePreset') {
      const button=[...document.querySelectorAll('.rangebar nav button')].find(b=>b.textContent===value);
      if (!button) return false;button.click();return true;
    }
    if (kind==='sync') {
      if (replayActive || (typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff) ||
          activeDrawingTool || pending || !value || applying) return false;
      applying=true;
      try {
        if (value.timeframe && activeTimeframeUnit!==value.timeframe && !switchProductionTimeframe(value.timeframe,false)) return false;
        const index = day => chartCoordinates.indexForDate(bars,day,activeTimeframeUnit);
        if (Array.isArray(value.range)) {
          const a=index(value.range[0]), b=index(value.range[1]);
          if (a>=0 && b>=a) { viewCount=Math.max(1,b-a+1); viewOffset=bars.length-1-b; }
        } else if (value.time) {
          const b=index(value.time); if (b>=0) viewOffset=bars.length-1-b;
        }
        renderWorkspace();
        if ('crosshair' in value) {
          const p=value.crosshair, i=p?index(p.date):-1;
          if (i<0 || !canvas._view) crosshair.classList.remove('show');
          else {
            const samePrice=Number.isFinite(p.price)&&p.identity===chartBoot.identity&&p.basis===priceBasis();
            const x=canvas._view.xGlobal(i), y=samePrice ? canvas._view.y(p.price) : canvas._view.top;
            crosshair.style.setProperty('--cx',`${x}px`); crosshair.style.setProperty('--cy',`${y}px`);
            document.querySelector('#crossDate').textContent=p.date;
            document.querySelector('#crossPrice').textContent=samePrice?(canvas._view.axisPrice || chartPrice)(p.price):'';
            crosshair.classList.add('show');
          }
        }
        return true;
      } finally { applying=false; }
    }
    return false;
  };
  const priceBasis=()=>/^m\d+$/.test(activeTimeframeUnit)?String(chartBoot.live?.adjustment||'不复权'):String(chartBoot.adjustment);
  canvas.addEventListener('mousemove', event => {
    if (!canvas._view) return;
    const rect=canvas.getBoundingClientRect(), view=canvas._view;
    const index=Math.floor(view.begin+(event.clientX-rect.left-(view.candleLeft ?? view.left))/view.candleWidth);
    const row=bars[index];
    const y=event.clientY-rect.top;
    const price = view.priceAtY ? view.priceAtY(y) : view.high-(y-view.top)/(view.plotHeight||1)*(view.high-view.low);
    pointer = row && y >= view.top && y <= view.height-view.bottom
      ? {date:row.date,price:y <= view.top+view.plotHeight ? price : null,
         identity:chartBoot.identity,basis:priceBasis()}
      : null;
  });
  canvas.addEventListener('mouseleave',()=>{pointer=null;});
  window.aplusWorkspaceState = () => {
    const end=Math.max(0,bars.length-1-viewOffset), begin=Math.max(0,end-viewCount+1);
    const scope=indicatorSettings.hide_scope;
    const key=({drawings:'drawings_visible',indicators:'indicators_visible',strategy:'strategy_visible'})[scope];
    const hidden=scope==='all'?!drawingsVisible&&indicatorSettings.indicators_visible===false&&indicatorSettings.strategy_visible===false:
      indicatorSettings[key]===false;
    const state={identity:chartBoot.identity,symbol:chartBoot.symbol,timeframe:activeTimeframeUnit,
      chartType:indicatorSettings.chart_type||'candles',
      dataSource:chartBoot.source,dataAdjustment:chartBoot.adjustment,externalMarket:Boolean(chartBoot.externalMarket),
      researchClock:(typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff) ||
        (typeof replayCutoffDate!=='undefined' && replayCutoffDate) || null,
      replayUnavailable:Boolean(typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff &&
        !document.querySelector('#linkedReplayCurtain').hidden),
      replayPlaying:typeof replayPlaying!=='undefined' && replayPlaying,
      researchVisibleDate:replayActive && typeof replayIndex!=='undefined' &&
        !(typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff && !document.querySelector('#linkedReplayCurtain').hidden)
        ? bars[replayIndex]?.date || null : null,
      asof:replayActive && typeof replayCutoffDate !== 'undefined' ? replayCutoffDate : bars.at(-1)?.date,
      tool:activeDrawingTool||(typeof cursorMode==='undefined'||cursorMode==='cross'?'cross':`cursor-${cursorMode}`),magnet:magnetEnabled,
      locked:Boolean(indicatorSettings.lock_drawings),hidden,
      removeLocked:Boolean(indicatorSettings.remove_locked),
      floatingDataWindow:indicatorSettings.floating_data_window !== false,
      drawingCount:userObjects.length,indicatorCount:Number(Boolean(indicatorSettings.ema))+
        Number(Boolean(indicatorSettings.auto_vwap?.enabled))+
        Number(Boolean(indicatorSettings.volume))+(indicatorSettings.extra_emas?.length||0)+
        (globalThis.AplusTechnicalStudies?.enabledCount(indicatorSettings) ?? 0),
      available:Object.keys(chartBoot.series||{}),
      comparisonSymbols:[...comparisons.keys()],
      time:bars[Math.min(end,bars.length-1)]?.date,range:[bars[begin]?.date,bars[Math.min(end,bars.length-1)]?.date],
      crosshair:pointer,dirty:pending>0||bridgeSaveFailed,replay:replayActive,
      replayFollower:typeof linkedReplayCutoff !== 'undefined' && linkedReplayCutoff !== null,
      replayCutoff:typeof replayCutoffDate !== 'undefined' ? replayCutoffDate : null,
      saveError:bridgeSaveFailed?document.querySelector('.save-state').textContent:''};
    if(window.AplusFibTime)state.drawingCount=window.AplusFibTime.reachable(userObjects).length;
    return state;
  };
  const chartStateForRegression=window.aplusWorkspaceState;
  window.aplusWorkspaceState=()=>{const state=chartStateForRegression();
    state.drawingCount-=window.AplusRegression?.absent(userObjects).length||0;
    if (typeof crossLineClock === 'function' && crossLineClock()) {
      state.drawingCount=Math.max(0,state.drawingCount-userObjects
        .filter(o=>o.type==='crossLine'&&!crossLineAvailable(o)).length);
    }
    return state;};
  window.aplusWorkspaceDrawings = (objects, revision) => {
    if (pending || bridgeSaveFailed || activeDrawingTool || closingWorkspace) return false;
    const incoming=structuredClone(objects);
    incoming.forEach(object=>chartCoordinates.projectObject(object,bars,activeTimeframeUnit));
    // Remote edits are not added as local undo gestures. Rebase unchanged
    // objects in each gesture snapshot so undo cannot delete another pane's work.
    const before=new Map(userObjects.map(object=>[object.id,JSON.stringify(object)]));
    const after=new Map(incoming.map(object=>[object.id,object]));
    for (const stack of [undoStack,redoStack]) for (const snapshot of stack) {
      for (let i=snapshot.length-1;i>=0;i--) {
        const object=snapshot[i];
        if (JSON.stringify(object)!==before.get(object.id)) continue;
        if (after.has(object.id)) snapshot[i]=structuredClone(after.get(object.id)); else snapshot.splice(i,1);
      }
      for (const object of incoming) if (!before.has(object.id)) snapshot.push(structuredClone(object));
    }
    userObjects.splice(0,userObjects.length,...incoming);
    if (!incoming.some(object=>object.id===selectedId)) selectedId=null;
    bridgeRevision=Number(revision); updateObjectTree(); renderWorkspace(); return true;
  };
  const confirmAccessible=window.aplusWorkspaceConfirmDelete;
  window.aplusWorkspaceConfirmDelete=objects=>confirmAccessible(objects.filter(o=>o.type!=='pitchfork'||globalThis.AplusPitchfork?.available(o)));
  const getBaseState=window.aplusWorkspaceState;
  window.aplusWorkspaceState=()=>{
    const state=getBaseState();
    const hidden=userObjects.filter(o=>o.type==='pitchfork'&&!globalThis.AplusPitchfork?.available(o)).length;
    return {...state,drawingCount:Math.max(0,state.drawingCount-hidden)};
  };
})();

(() => {
  const getBaseState=window.aplusWorkspaceState;
  window.aplusWorkspaceState=()=>{
    const state=getBaseState();
    return {...state,drawingCount:Math.max(0,state.drawingCount-(window.AplusPriceNote?.hidden(userObjects)||[]).length)};
  };
})();

// Only confirmed market rows can cross this boundary. Raw chart boot,
// canvases (which may contain account levels), and user objects never do.
(() => {
  function preview() {
    const api = window.pywebview?.api;
    if (!chartBoot.production || !api?.preview_chart_share) return false;
    if (document.querySelector('#portableSnapshotDialog')) return true;
    const token = chartBoot.sessionToken ?? null;
    const dialog = document.createElement('dialog');
    dialog.id = 'portableSnapshotDialog';
    dialog.setAttribute('aria-label','固定行情快照预览');
    dialog.style.cssText = 'width:min(55rem,92vw);max-height:92vh;background:#18202a;color:#edf2f6;border:1px solid #586676;border-radius:8px;padding:16px';
    dialog.innerHTML = '<h3>固定行情快照 · 只读</h3><p>预览当前图格的已确认基础行情。不会包含绘图、策略、账户或账本，不上传任何文件。</p>' +
      '<p data-status role="status"></p><iframe sandbox="" title="实际导出内容" style="width:100%;height:46vh;border:0;background:white" hidden></iframe>' +
      '<p><button type="button" data-open>打开 .apchart 文件…</button> ' +
      '<button type="button" data-data disabled>保存快照包…</button> <button type="button" data-html disabled>保存只读网页…</button> ' +
      '<button type="button" data-close>关闭</button></p>';
    document.body.append(dialog);
    const status = dialog.querySelector('[data-status]'), frame = dialog.querySelector('iframe');
    const open = dialog.querySelector('[data-open]'), data = dialog.querySelector('[data-data]'), html = dialog.querySelector('[data-html]');
    let digest = null, busy = false;
    function buttons() {open.disabled=busy; data.disabled=html.disabled=busy || !digest;}
    function setPreview(result) {
      if (!result?.ok) return;
      // The only allowed preview source is HTML built from validated, whitelisted
      // quote fields by the native backend. The iframe has no script or origin grant.
      digest = result.sha; frame.srcdoc = result.html; frame.hidden = false;
      status.textContent = '下方是文件的实际内容。保存后的离线副本无法撤回。'; buttons();
    }
    async function action(work) {
      if (busy) return; busy=true; buttons();
      try {await work();} catch (err) {status.textContent = '未完成：' + String(err?.message || err);}
      finally {busy=false; buttons();}
    }
    open.onclick=()=>action(async()=>{setPreview(await api.open_chart_share(token));});
    for (const [btn,kind] of [[data,'apchart'],[html,'html']]) btn.onclick=()=>action(async()=>{
      const r=await api.save_chart_share(digest,kind,token);
      status.textContent = r?.ok ? '已保存指定的快照文件，未上传。' : '已取消保存，未写入文件。';
    });
    dialog.querySelector('[data-close]').onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();
    dialog.showModal();
    action(async()=>{
      const blind = replayActive || Boolean(linkedReplayCutoff);
      const cutoff = blind ? (linkedReplayCutoff || replayCutoffDate || bars[replayIndex]?.date) : null;
      if (blind && (!cutoff || document.body.classList.contains('linked-replay-pending'))) {
        status.textContent='此回放时点没有已确认行情。仍可打开已有快照。'; return;
      }
      const dates = visibleWindow().data.map(r=>r.date);
      if (!dates.length) {status.textContent='未找到当前可见 K 线。仍可打开已有快照。'; return;}
      setPreview(await api.preview_chart_share({unit:activeTimeframeUnit,dates,replay:cutoff},token));
    });
    return true;
  }
  window.aplusOpenSnapshotPreview=preview;
  // The standalone WebView has no outer Tk camera menu.
  if (chartBoot.production && !chartBoot.workspace) {
    const camera=document.querySelector('#snapshot');
    if (!camera) return;
    const btn=document.createElement('button');
    btn.type='button';btn.id='standalonePortableSnapshot';btn.className='icon-label';
    btn.textContent='只读快照';btn.title='预览或打开只读行情快照';btn.onclick=preview;
    camera.after(btn);
  }
})();
