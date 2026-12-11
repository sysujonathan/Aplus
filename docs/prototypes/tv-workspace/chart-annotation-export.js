// This export describes chart objects. It never reads a different pane, a Store
// document, a transaction, or the full OHLC CSV. Keep only display fields.
(() => {
  const isMinute = period => /^m\d+$/.test(period);
  const price = v => v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v);

  // The A-share chart's daily evidence becomes known at the session close, not
  // midnight. Minute timestamps without an offset are local exchange time.
  function clock(value, external) {
    if (typeof value !== 'string') return NaN;
    let s = value.replace(' ', 'T');
    if (/^\d{4}-\d\d-\d\d$/.test(s)) s += external ? 'T23:59:59.999Z' : 'T15:00:00+08:00';
    else if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(s)) return NaN;
    else if (!/(?:Z|[+-]\d\d:\d\d)$/i.test(s)) s += external ? 'Z' : '+08:00';
    return Date.parse(s);
  }

  function collect() {
    const boot = chartBoot, period = activeTimeframeUnit, ws = boot.workspace;
    const minute = isMinute(period), replay = replayActive || Boolean(linkedReplayCutoff);
    const rawCutoff = linkedReplayCutoff || replayCutoffDate || (replay && bars[replayIndex]?.date) || '';
    const adjustment = minute ? boot.live?.adjustment || (boot.externalMarket ? boot.adjustment : '不复权') : boot.adjustment;
    const data = {symbol:boot.symbol, period, layout:ws?.layout || '', pane:ws?.pane ?? '',
      source:(minute ? boot.live?.source : boot.source) || '来源待确认', adjustment:adjustment || '口径待确认',
      cutoff:rawCutoff, objects:[]};
    if (!boot.production || closingWorkspace || !bars.length) return data;
    // A linked follower without a bar retains its previous document and index
    // behind a curtain. It must not expose anything from that old clock.
    const deadline = clock(rawCutoff, boot.externalMarket);
    if (replay && (replayIndex < 0 || !Number.isFinite(deadline) ||
        (linkedReplayCutoff && document.body.classList.contains('linked-replay-pending')))) return data;
    const known = t => !replay || clock(t, boot.externalMarket) <= deadline;
    const anchor = (role, time, value, offset = 0) => {
      const n = price(value);
      return time && known(time) && n !== null && Number.isFinite(offset) ? {role, time, price:n, offset} : null;
    };
    const levelAnchor = (t, value) => {
      if (Number.isFinite(clock(t, boot.externalMarket))) return anchor('价格线生效',t,value);
      // A live undated archival line has a price but no known effective time.
      return !replay && price(value) !== null ? {role:'价格线（生效时间未记录）',time:'',price:price(value),offset:0} : null;
    };
    const scopeFor = o => o.shareScope || (ws ? {kind:ws.defaultScope || 'pane', layout:ws.layout, pane:ws.pane} : {kind:'global'});
    const onPane = s => s.kind === 'global' || (ws && s.layout === ws.layout &&
      (s.kind === 'layout' || (s.kind === 'pane' && s.pane === ws.pane)));
    function drawingAnchor(role, p) {
      if (!p) return null;
      let time = p.date;
      if (!time && Number.isFinite(p.index)) {
        if (replay && Math.round(p.index) > replayIndex) return null;
        try { time = chartCoordinates.dateAt(bars, p.index, period); } catch (_) { return null; }
      }
      return anchor(role,time,p.value);
    }
    for (const o of userObjects) {
      if (!o?.id || !o.a || !onPane(scopeFor(o))) continue;
      // Rendering's Fibonacci visibility helper normalizes its input in place.
      // The export must not dirty the drawing, even when the dialog is cancelled.
      if (!drawingVisibleInWorkspace(o.type === 'fib' ? structuredClone(o) : o)) continue;
      const created = o.createdAtDate || bars[o.createdAtIndex ?? bars.length-1]?.date;
      if (!known(created) || (o.modifiedAtDate && !known(o.modifiedAtDate))) continue;
      let anchors;
      if (o.type === 'path') anchors = (o.points || []).map((p,i) => drawingAnchor('P'+(i+1),p));
      else {
        anchors = [drawingAnchor('A',o.a)];
        if (o.b && !onePointTools.has(o.type)) anchors.push(drawingAnchor('B',o.b));
        if (o.c) anchors.push(drawingAnchor('C',o.c));
        if (o.type === 'long' || o.type === 'short') anchors.push(drawingAnchor('止损',{...o.a,value:o.stop}));
      }
      // Never serialize a future leg or turn a multi-anchor object into a
      // misleading one-anchor shape during blind replay.
      if (!anchors.length || anchors.some(p => !p)) continue;
      const s = scopeFor(o), type = o.fibExtension ? 'fibExtension' : o.type;
      data.objects.push({category:'用户绘图', id:String(o.id), type,
        name:o.name || o.text || toolNames[type] || type, basis:o.priceBasis || boot.adjustment || '口径待确认',
        scope:s.kind, ownerLayout:s.kind === 'global' ? '' : s.layout,
        ownerPane:s.kind === 'pane' ? s.pane : '', available:created || '', anchors});
    }
    if (indicatorSettings.strategy_visible === false || period !== (boot.timeframe || 'daily')) return data;
    const vectors = boot.strategyEvidence || {}, h = boot.evidence || {};
    const dateIndex = t => t && known(t) ? chartCoordinates.indexForDate(bars,t,period) : -1;
    const onBar = t => { const i = dateIndex(t); return i >= 0 && (!replay || i <= replayIndex); };
    const strategy = (key,type,name,available,anchors,identity) => {
      if (!known(available) || !anchors.length || anchors.some(a => !a)) return;
      data.objects.push({category:'策略标注', strategy:boot.strategyType || '策略', key,
        type,name,identity,basis:data.adjustment,scope:'pane',ownerLayout:data.layout,ownerPane:data.pane,available:Number.isFinite(clock(available, boot.externalMarket)) ? available : '',anchors});
    };
    function vectorAnchor(role,p) {
      if (!p || !onBar(p.date)) return null;
      const offset = Number(p.offset || 0);
      if (replay && dateIndex(p.date) + offset > replayIndex) return null;
      return anchor(role,p.date,p.value,offset);
    }
    const available = vectors.availableDate;
    if (known(available)) for (const v of vectors.items || []) {
      if (!v || v.visible === false || v.alpha === 0) continue;
      let points;
      if (v.kind === 'hline') points = [levelAnchor(available,v.value)];
      else if (v.kind === 'line') {
        // Only date-mapped vertices are part of the rendered line. Preserve
        // segment breaks rather than joining points across unloaded gaps.
        if ((v.points || []).some(p => !known(p?.date))) continue;
        points = (v.points || []).map((p,i) => [i,vectorAnchor('P'+(i+1),p)]);
        const adjacent = points.some(([i,p]) => p && i && points[i-1][1]);
        if (!adjacent || (replay && points.some(([i,p]) => !p && onBar(v.points[i].date)))) continue;
        points = points.filter(([,p])=>p).map(([,p])=>p);
      } else if (['label','rectangle','marker','level'].includes(v.kind)) {
        points = [vectorAnchor('A',v.a)];
        if (v.b) points.push(vectorAnchor('B',v.b));
      } else continue;
      // Endpoints of the original historical primitive do not move when the
      // loaded window grows on the left. Nothing beyond the clock reaches here.
      const identity = v.kind === 'line' ? [v.points[0], v.points.at(-1), v.points.length]
        .map(p => typeof p === 'object' ? [p.date,p.value,p.offset || 0] : p) : null;
      strategy('vector:'+ (v.marker || ''),v.kind,v.text || v.kind,available,points,identity);
    }

    // GAP H2 is drawn directly from its archived plan, not from vector.items.
    // No raw payload/facts, account levels, fills or undisclosed plan values.
    const setup = h.h2_setup_date || h.setup_date || h.asof;
    if (!onBar(setup) || !known(h.asof || setup)) return data;
    const start = h.bo_date, floor = price(h.gap_floor), top = price(h.gap_top);
    const label = (key,t,p,at=setup) => {
      if (onBar(t) && price(p) !== null) strategy('h2:'+key,'label',key,at,[anchor('A',t,p)]);
    };
    if (onBar(start) && floor !== null && top !== null && top > floor) {
      strategy('h2:gap','rectangle','Gap',setup,[anchor('A',start,floor),anchor('B',setup,top)]);
      if (h.bo_high) label('BO',start,h.bo_high);
      if (h.h1_high) label('H1',h.h1_date,h.h1_high);
      const trigger = h.replay_trigger_date || (h.pending_state === 'TRIGGERED' && h.pending_end_date);
      if (onBar(trigger)) label('H2',trigger,bars[dateIndex(trigger)].high,trigger);
      label('MM low',h.mm_low_date,h.mm_low);
      label('Gap Floor',h.gap_floor_date || start,floor);
    }
    for (const g of h.prior_open_gaps || []) if (onBar(g.date))
      strategy('h2:prior-gap','level','历史未补缺口',setup,[anchor('A',g.date,g.floor)]);
    if (h.plan_kind === 'gap-h2-next-session') for (const l of vectors.planLevels || []) {
      const at = l.availableDate || setup;
      strategy('h2:plan:'+l.label,'hline',l.label,at,[levelAnchor(at,l.value)]);
    }
    return data;
  }

  let busy = false;
  async function save() {
    if (busy || closingWorkspace) return;
    busy = true;
    try {
      const data = collect();
      if (!data.objects.length) {showToast('当前图格没有可导出的可见策略或绘图');return;}
      const result = await window.pywebview.api.save_chart_annotations(data,chartBoot.sessionToken ?? null);
      if (result?.ok) showToast('已导出 '+result.count+' 个策略标注与绘图');
    } catch (e) {showToast('策略与绘图导出失败 · '+(e.message || e));}
    finally {busy = false;}
  }
  window.aplusExportAnnotations = save;
  const button = document.getElementById('exportChartAnnotationsButton');
  button.addEventListener('click',()=>{closeWorkspaceModal();save();});
  document.getElementById('openChartLayout').addEventListener('click',()=>{
    button.hidden = Boolean(chartBoot.embedded) || !window.pywebview?.api?.save_chart_annotations;
  });
})();
