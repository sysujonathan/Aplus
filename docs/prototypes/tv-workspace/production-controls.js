/* Shared controls for the default embedded chart and optional detached chart. */
let highlightedTradeDate=null;
let lastActiveNotification=0;
function notifyNativeActiveChart() {
  if(!chartBoot.embedded||closingWorkspace||Date.now()-lastActiveNotification<300)return;
  lastActiveNotification=Date.now();window.pywebview?.api?.notify_active().catch(()=>{});
}
document.addEventListener('pointerdown',notifyNativeActiveChart,{passive:true});
// WebView may focus a newly loaded child without any trader action.
// Activate a grid slot only after actual pointer or keyboard input in it.
document.addEventListener('keydown',notifyNativeActiveChart);
const objectNameInput=document.querySelector('#objectNameInput');
document.querySelector('#renameObject').addEventListener('click',()=>{
  const object=objectAtSelection();if(!object)return;
  objectNameInput.value=object.name||toolNames[object.type]||'';
  objectNameInput.hidden=false;document.querySelector('#objectModalTitle').hidden=true;
  objectNameInput.focus();objectNameInput.select();
});
objectNameInput.addEventListener('input',()=>{
  const object=objectAtSelection();if(!object)return;
  rememberObjects();object.name=objectNameInput.value.slice(0,60);savePrototypeState();
});
objectNameInput.addEventListener('blur',()=>{
  const object=objectAtSelection();
  document.querySelector('#objectModalTitle').textContent=object?.name||toolNames[object?.type]||'图形设置';
  objectNameInput.hidden=true;document.querySelector('#objectModalTitle').hidden=false;
});
objectNameInput.addEventListener('keydown',event=>{
  if(event.key==='Enter'){event.preventDefault();objectNameInput.blur();}
});
document.addEventListener('click',event=>{
  document.querySelectorAll('.position-stats[open]').forEach(menu=>{
    if(!menu.contains(event.target))menu.open=false;
  });
});
window.aplusNavigateChart = request => {
  if(closingWorkspace)return false;
  if(!request.date){resetChartView();return true;}
  const index=chartCoordinates.indexForDate(bars,request.date,activeTimeframeUnit);
  if(index<0 || (replayActive && index>replayIndex)){
    showToast('当前周期或回放范围内没有该笔成交对应的K线');return true;
  }
  const maxEnd=Math.min(bars.length,replayIndex+1);
  viewCount=Math.min(viewCount,80,maxEnd);
  const end=clamp(index+Math.floor(viewCount/2),Math.min(viewCount,maxEnd),maxEnd);
  viewOffset=maxEnd-end;priceZoom=1;priceCenterOffset=0;
  highlightedTradeDate=request.date;
  renderWorkspace();savePrototypeState();showToast(`已定位至 ${request.date}`);return true;
};
function drawMtrEvidence(ctx, view, data, replayDate) {
  // MTR only: dates/prices remain immutable; layout is recalculated in CSS px.
  if (replayActive && data.availableDate && data.availableDate > replayDate) return;
  const left=view.left, right=view.width-view.right, top=view.top, bottom=view.height-view.bottom;
  const occupied=[], pending=[], outside=[];
  const overlap=(a,b)=>Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))
    *Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top));
  const point=p=>{
    const index=chartCoordinates.indexForDate(bars,p.date,activeTimeframeUnit);
    return index<0 ? null : {x:view.xGlobal(index),y:view.y(p.value)};
  };
  const inView=p=>p && p.x>=left && p.x<=right && p.y>=top && p.y<=bottom;
  const obstacles=(view.rows||[]).map((row,i)=>{
    const high=view.y(row.high),low=view.y(row.low),x=view.xGlobal(view.begin+i);
    return {left:x-view.candleWidth/2-2,right:x+view.candleWidth/2+2,
      top:Math.min(high,low)-2,bottom:Math.max(high,low)+2};
  });
  ctx.save();ctx.beginPath();ctx.rect(left,top,right-left,bottom-top);ctx.clip();
  for (const item of data.items||[]) {
    ctx.save();ctx.strokeStyle=item.color;ctx.fillStyle=item.color;ctx.lineWidth=item.selected?1.5:Number(item.width||1);
    ctx.globalAlpha=item.alpha??1;ctx.setLineDash(Array.isArray(item.dash)?item.dash:item.dash==='--'?[6,4]:[]);
    let p=item.a?point(item.a):null;
    if(item.kind==='line') {
      ctx.beginPath();let started=false;
      for(const a of item.points||[]){const q=point(a);if(!q){started=false;continue;}started?ctx.lineTo(q.x,q.y):ctx.moveTo(q.x,q.y);started=true;}ctx.stroke();
    } else if(item.kind==='level' && p && p.x<right && p.y>=top && p.y<=bottom) {
      ctx.beginPath();ctx.moveTo(Math.max(left,p.x),p.y);ctx.lineTo(right-8,p.y);ctx.stroke();
      pending.push({text:`${item.text} ${chartPrice(item.a.value)}`,p:{x:right-8,y:p.y},offset:[-40,-12],color:item.color});
    } else if(item.kind==='marker' && inView(p)) {
      const offset=item.pixelOffset||[0,0];p={x:p.x+offset[0],y:p.y+offset[1]};
      const r=item.size||3;ctx.setLineDash([]);ctx.beginPath();
      if(item.marker==='o')ctx.arc(p.x,p.y,r,0,Math.PI*2);
      else {ctx.moveTo(p.x,p.y-r);ctx.lineTo(p.x+r,p.y);ctx.lineTo(p.x,p.y+r);ctx.lineTo(p.x-r,p.y);ctx.closePath();}
      ctx.stroke();
    } else if(item.kind==='label') {
      if(inView(p))pending.push({text:item.text,p,offset:item.offset,color:item.color});
      else outside.push(item.text);
    }
    ctx.restore();
  }
  ctx.font='11px "Microsoft YaHei",sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';
  for(const item of pending) {
    const w=ctx.measureText(item.text).width+8,h=18,p=item.p,preferred=item.offset||[22,-24];
    const candidates=[preferred,[22,-24],[-22,-24],[22,26],[-22,26],[34,-34],[-34,-34],[34,34],[-34,34]];
    let best=null;
    for(const [dx,dy] of candidates){
      const x=Math.max(left+8+w/2,Math.min(right-8-w/2,p.x+dx));
      const y=Math.max(top+8+h/2,Math.min(bottom-8-h/2,p.y+dy));
      const box={left:x-w/2,right:x+w/2,top:y-h/2,bottom:y+h/2};
      const score=occupied.reduce((n,b)=>n+overlap(box,b),0)*1000
        +obstacles.reduce((n,b)=>n+overlap(box,b),0)*10+(x-p.x-preferred[0])**2+(y-p.y-preferred[1])**2;
      if(!best||score<best.score)best={box,x,y,score};
    }
    const {box,x,y}=best;
    ctx.strokeStyle=item.color;ctx.lineWidth=.9;ctx.setLineDash([]);ctx.beginPath();
    const length=Math.hypot(x-p.x,y-p.y),gap=Math.min(5,length/2);
    if(length>gap){ctx.moveTo(p.x+(x-p.x)*gap/length,p.y+(y-p.y)*gap/length);ctx.lineTo(x,y);ctx.stroke();}
    ctx.fillStyle='#171717';ctx.fillRect(box.left,box.top,w,h);ctx.fillStyle=item.color;ctx.fillText(item.text,x,y);
    occupied.push(box);registerRect('strategy-evidence',box.left,box.top,box.right,box.bottom);
  }
  ctx.restore();
  // A compact legend survives a clean snapshot; detail facts remain in sidebar.
  ctx.save();ctx.font='11px "Microsoft YaHei",sans-serif';ctx.fillStyle='#9BA7B4';ctx.textAlign='left';
  const legend=(outside.length?`${[...new Set(outside)].join('/')} 在窗口外`:'○ 结构 · ◇ S 信号（非成交）')+' · 计划有效期待核对';
  if(right-left>180)ctx.fillText(legend,left+8,bottom-8,right-left-16);
  ctx.restore();
}

function drawVectorEvidence(ctx, view) {
  const data = chartBoot.strategyEvidence || {};
  const replayDate = replayCutoffDate || bars[Math.min(replayIndex, bars.length - 1)].date;
  const position = point => {
    if (!point) return null;
    const index = chartCoordinates.indexForDate(bars, point.date, activeTimeframeUnit);
    return index < 0 ? null : {x:view.xGlobal(index + Number(point.offset || 0)), y:view.y(Number(point.value))};
  };
  const marker = (p, kind, size, color) => {
    ctx.fillStyle = color; ctx.beginPath();
    if (kind === '*') for (let n=0;n<10;n++) {
      const radius = n % 2 ? size*.42 : size;
      const angle = n*Math.PI/5-Math.PI/2;
      n ? ctx.lineTo(p.x+Math.cos(angle)*radius,p.y+Math.sin(angle)*radius)
        : ctx.moveTo(p.x+Math.cos(angle)*radius,p.y+Math.sin(angle)*radius);
    } else {
      const direction = kind === 'v' ? -1 : 1;
      ctx.moveTo(p.x,p.y-size*direction);ctx.lineTo(p.x-size,p.y+size*direction);ctx.lineTo(p.x+size,p.y+size*direction);
    }
    ctx.closePath();ctx.fill();
  };
  if (data.contract==='mtr-v1') drawMtrEvidence(ctx,view,data,replayDate);
  else if (!replayActive || !data.availableDate || data.availableDate <= replayDate) (data.items || []).forEach(item => {
    ctx.save();ctx.strokeStyle=item.color||'#cbd5e1';ctx.fillStyle=item.color||'#cbd5e1';
    ctx.lineWidth=Number(item.width||1);ctx.globalAlpha=Number(item.alpha ?? 1);
    ctx.setLineDash(Array.isArray(item.dash)?item.dash:item.dash==='--'?[6,4]:item.dash===':'?[2,4]:item.dash==='-.'?[6,3,2,3]:[]);
    const a=position(item.a), b=position(item.b);
    if (item.kind==='hline') {
      const y=view.y(item.value);ctx.beginPath();ctx.moveTo(view.left,y);ctx.lineTo(view.width-view.right,y);ctx.stroke();
      if(item.text){ctx.font='11px Segoe UI';ctx.textAlign='left';ctx.fillText(`${item.text} ${chartPrice(item.value)}`,view.left+8,y-5);}
    } else if (item.kind==='line') {
      ctx.beginPath();let started=false;
      for(const point of item.points||[]){const p=position(point);if(!p){started=false;continue;} started?ctx.lineTo(p.x,p.y):ctx.moveTo(p.x,p.y);started=true;}ctx.stroke();
    } else if (item.kind==='rectangle' && a && b) {
      if(item.fill){ctx.fillStyle=item.fill;ctx.fillRect(a.x,a.y,b.x-a.x,b.y-a.y);}
      ctx.strokeRect(a.x,a.y,b.x-a.x,b.y-a.y);
    } else if (item.kind==='label' && a && b) {
      if(item.leader){ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();}
      ctx.font=`${Math.max(10,Number(item.size||10))}px "Microsoft YaHei",sans-serif`;
      ctx.textAlign=item.align||'center';ctx.textBaseline=item.vertical==='top'?'top':item.vertical==='bottom'?'bottom':'middle';
      const lines=String(item.text).split('\n');const height=14*lines.length;
      const width=Math.max(...lines.map(line=>ctx.measureText(line).width))+8;
      const left=ctx.textAlign==='left'?b.x-4:ctx.textAlign==='right'?b.x-width+4:b.x-width/2;
      ctx.fillStyle='#171717';ctx.fillRect(left,b.y-(ctx.textBaseline==='top'?0:ctx.textBaseline==='bottom'?height:height/2),width,height);
      ctx.fillStyle=item.color||'#cbd5e1';lines.forEach((line,n)=>ctx.fillText(line,b.x,b.y+n*14));
      registerRect('strategy-evidence',left,b.y-height,width+left,b.y+height);
    } else if (item.kind==='marker' && a) marker(a,item.marker,Math.max(4,Number(item.size||8)),item.color);
    ctx.restore();
  });
  (chartBoot.tradeEvents || []).forEach(event => {
    if (replayActive && event.date > replayDate) return;
    const p=position({date:String(event.date).slice(0,10),value:event.price});
    if(!p || !Number.isFinite(p.y))return;
    const buy=event.kind==='buy';ctx.save();marker(p,buy?'^':'v',7,buy?'#089981':'#f23645');
    if(event.date===highlightedTradeDate){ctx.strokeStyle='#d1d4dc';ctx.lineWidth=1.5;ctx.beginPath();ctx.arc(p.x,p.y,11,0,Math.PI*2);ctx.stroke();}
    ctx.fillStyle='#cbd5e1';ctx.font='11px Segoe UI';ctx.textAlign='left';
    ctx.fillText(`${event.label || (buy?'买入':'卖出')}${event.estimated?'（参考）':''}`,p.x+10,p.y);ctx.restore();
  });
}

window.aplusSwitchContext = async () => {
  if (closingWorkspace) return;
  document.activeElement?.blur?.();
  closingWorkspace = true;
  const cover = document.createElement('div');
  cover.className = 'context-switch-cover';
  cover.textContent = '正在切换标的…';
  document.querySelector('.app-shell').append(cover);
  try {
    if (replayActive) stopReplayTimer();
    await savePrototypeState(true);
    if (bridgeSaveFailed) throw new Error('当前分析尚未确认保存，已保留当前图表');
    const result = await window.pywebview.api.activate_context();
    location.replace(location.pathname + '?chart=' + result.token);
  } catch (error) {
    closingWorkspace = false;
    cover.remove();
    await window.pywebview.api.cancel_context_switch(String(error.message || error));
    showToast(`${error.message || error}，未切换或丢弃画线`);
    const retry = document.createElement('button');
    retry.textContent = '重试保存并切换'; retry.className = 'retry-chart-switch';
    retry.onclick = async () => { retry.remove(); await window.pywebview.api.retry_context_switch(); };
    document.querySelector('.app-shell').append(retry);
    if (window.aplusCloseRequested) await window.aplusFlushAndClose();
  }
};

window.openEmaSettings = () => {
  const fields = {emaLength:'ema_length', emaSource:'ema_source', emaOffset:'ema_offset',
    emaColor:'ema_color', emaWidth:'ema_width', emaSmoothing:'ema_smoothing',
    emaSmoothLength:'ema_smooth_length', emaBbDeviation:'ema_bb_deviation',emaPrecision:'ema_precision',
    emaTimeframe:'ema_timeframe',emaSmoothColor:'ema_smooth_color',emaBbUpperColor:'ema_bb_upper_color',
    emaBbLowerColor:'ema_bb_lower_color',emaBbFillColor:'ema_bb_fill_color'};
  for (const [id, key] of Object.entries(fields)) document.getElementById(id).value = indicatorSettings[key] ?? (key === 'ema_width' ? 1.5 : '');
  document.querySelector('#emaVisible').checked = Boolean(indicatorSettings.ema);
  for(const [id,key] of Object.entries({emaWaitClose:'ema_wait_close',emaSmoothVisible:'ema_smooth_visible',emaBbVisible:'ema_bb_visible'}))document.getElementById(id).checked=indicatorSettings[key]!==false;
  document.querySelector('#emaBbFillAlpha').value=Math.round((indicatorSettings.ema_bb_fill_alpha??.1)*100);
  document.querySelectorAll('#emaTimeframe option').forEach(option=>{option.disabled=option.value!=='chart'&&chartBoot.production&&!chartBoot.series?.[option.value];});
  for(const [id,key] of Object.entries({emaPriceLabels:'ema_price_labels',emaValues:'ema_values',emaInputs:'ema_inputs'}))document.getElementById(id).checked=indicatorSettings[key]!==false;
  document.querySelector('#emaModal').dataset.alpha = String(indicatorSettings.ema_alpha ?? 1);
  for(const [id,key] of Object.entries({emaSmoothColor:'ema_smooth_alpha',emaBbUpperColor:'ema_bb_upper_alpha',emaBbLowerColor:'ema_bb_lower_alpha',emaBbFillColor:'ema_bb_fill_alpha'}))document.querySelector('#emaModal').dataset[id+'Alpha']=String(indicatorSettings[key]??1);
  for (const unit of ['Daily', 'Weekly', 'Monthly']) document.querySelector('#ema' + unit).checked = indicatorSettings['ema_' + unit.toLowerCase()] !== false;
  syncEmaSmoothingInputs();
  openWorkspaceModal('emaModal');
};
const autoVwapFields = {anchor:'autoVwapAnchor',length:'autoVwapLength',source:'autoVwapSource',
  offset:'autoVwapOffset',bandMode:'autoVwapBandMode',color:'autoVwapColor',width:'autoVwapWidth'};
const autoVwapBandFields = [...document.querySelectorAll('[data-auto-vwap-band]')];
const syncAutoVwapFields = () => {
  document.getElementById('autoVwapLength').disabled =
    !['highestHigh','lowestLow','highestVolume'].includes(document.getElementById('autoVwapAnchor').value);
};
function openAutoVwapSettings() {
  const options = autoVwapOptions(indicatorSettings.auto_vwap);
  document.getElementById('autoVwapEnabled').checked = options.enabled;
  for (const [key,id] of Object.entries(autoVwapFields)) document.getElementById(id).value = options[key];
  autoVwapBandFields.forEach((field,index)=>{field.value = options.bands[index];});
  syncAutoVwapFields();
  openWorkspaceModal('autoVwapModal');
}
document.getElementById('autoVwapAnchor').addEventListener('change',syncAutoVwapFields);
document.getElementById('saveAutoVwap').addEventListener('click',()=>{
  const modal = document.getElementById('autoVwapModal');
  for (const field of modal.querySelectorAll('input[type="number"]:not([disabled])')) {
    if (!field.value || !field.reportValidity()) {showToast('请输入范围内的数值');return;}
  }
  const values = Object.fromEntries(Object.entries(autoVwapFields).map(([key,id])=>[key,document.getElementById(id).value]));
  values.bands = autoVwapBandFields.map(field=>Number(field.value));
  values.enabled = document.getElementById('autoVwapEnabled').checked;
  rememberObjects();
  indicatorSettings.auto_vwap = autoVwapOptions(values);
  closeWorkspaceModal();
  savePrototypeState();updateObjectTree();renderWorkspace();
});
document.querySelector('[title="技术指标"]').addEventListener('click', () => chartControlMenu('指标', [
  {label:'EMA 设置', action:window.openEmaSettings},
  {label:'自动锚定 VWAP', action:openAutoVwapSettings},
  {label:'会话成交量分布与 TPO', action:openSessionProfileSettings},
  {label:'均线叠加', action:openExtraEmaSettings},
  {label:'指标模板', action:openIndicatorTemplates, disabled:!window.pywebview?.api?.read_indicator_templates},
  {label:indicatorSettings.volume ? '隐藏成交量' : '显示成交量', action:() => {
    rememberObjects();
    indicatorSettings.volume = !indicatorSettings.volume;
    savePrototypeState();
    renderWorkspace();
  }},
  ...Object.entries(AplusTechnicalStudies.definitions).map(([kind,study])=>({
    label:(indicatorSettings.technical_studies?.[kind]?.enabled ? '✓ ' : '')+study.label,
    action:()=>openTechnicalStudySettings(kind)
  })),
]));

function setTechnicalStudy(kind,changes) {
  const studies=indicatorSettings.technical_studies || {};
  rememberObjects();
  indicatorSettings.technical_studies={...studies,[kind]:AplusTechnicalStudies.normalize(kind,{...studies[kind],...changes})};
  savePrototypeState();
  updateObjectTree();
  renderWorkspace();
}

function moveTechnicalPane(kind,delta) {
  const stored=indicatorSettings.technical_studies || {};
  const active=Object.keys(AplusTechnicalStudies.definitions).filter(k=>stored[k]?.enabled)
    .sort((a,b)=>AplusTechnicalStudies.normalize(a,stored[a]).paneOrder-AplusTechnicalStudies.normalize(b,stored[b]).paneOrder);
  const index=active.indexOf(kind), other=index+delta;
  if (index<0 || other<0 || other>=active.length) return;
  [active[index],active[other]]=[active[other],active[index]];
  rememberObjects();
  indicatorSettings.technical_studies={...stored,...Object.fromEntries(active.map((k,i)=>[k,{...stored[k],paneOrder:i+1}]))};
  savePrototypeState();updateObjectTree();renderWorkspace();
}

function openTechnicalStudySettings(kind) {
  const definition=AplusTechnicalStudies.definitions[kind];
  const previous=indicatorSettings.technical_studies?.[kind];
  const values=AplusTechnicalStudies.normalize(kind,previous || {enabled:true});
  const body=document.querySelector('#chartControlBody');
  document.querySelector('#chartControlTitle').textContent=definition.label;
  const form=document.createElement('form');
  for (const [key,title,fallback,choices] of [['enabled','显示指标',true],...AplusTechnicalStudies.fields(kind)]) {
    const label=document.createElement('label');
    label.className='chart-style-setting';
    label.textContent=title;
    const select=choices && !Array.isArray(choices);
    const control=document.createElement(select ? 'select' : 'input');
    control.name=key;
    if (select) {
      for (const [value,name] of Object.entries(choices)) {
        const missing=key==='timeframe' && value!=='chart' && !chartBoot.series?.[value]?.length;
        control.add(new Option(missing ? name+'（未载入）' : name,value));
      }
      control.value=values[key];
    } else if (typeof fallback==='boolean') {
      control.type='checkbox';
      control.checked=values[key];
    } else {
      control.type=typeof fallback==='number' ? 'number' : 'color';
      if (choices) {
        [control.min,control.max]=choices;
        if (choices[2]) control.step=choices[2];
        control.required=true;
      }
      control.value=values[key];
    }
    label.append(control);
    form.append(label);
  }
  const apply=document.createElement('button');
  apply.type='submit';
  apply.className='primary';
  apply.textContent='应用';
  form.append(apply);
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if (!form.reportValidity()) return;
    const options=Object.fromEntries([...form.elements].filter(control=>control.name).map(control=>[
      control.name,control.type==='checkbox' ? control.checked :
        control.type==='number' ? control.valueAsNumber : control.value
    ]));
    if (options.fast>=options.slow) {showToast('快线周期须小于慢线周期');return;}
    if (options.lower>=options.upper) {showToast('下轨须小于上轨');return;}
    if (options.pivotMin>options.pivotMax) {showToast('摆点最短间隔须小于或等于最长间隔');return;}
    closeWorkspaceModal();
    setTechnicalStudy(kind,options);
  });
  body.replaceChildren(form);
  openWorkspaceModal('chartControlModal');
}

function syncExtraEmaLegend(index) {
  const host = document.querySelector('#extraEmaLegend');
  host.hidden = indicatorSettings.indicators_visible === false || !extraEmaSeries.length;
  if (host.hidden) return;
  const state = extraEmaSeries.map(item => [item.length, item.color, item.values[index]]);
  const signature = JSON.stringify(state);
  if (host.dataset.emaLegend === signature) return;
  host.dataset.emaLegend = signature;
  host.replaceChildren();
  for (const [length, color, value] of state) {
    const label = document.createElement('span');
    label.style.color=color;
    label.textContent=`EMA ${length} ${Number.isFinite(value) ? chartPrice(value) : '—'}`;
    host.append(label);
  }
}

function updateExtraEmas(values) {
  rememberObjects();
  indicatorSettings.extra_emas = values;
  calculateEma();
  savePrototypeState();
  renderWorkspace();
}

function openExtraEmaSettings() {
  const host = document.querySelector('#extraEmaList');
  const items = indicatorSettings.extra_emas;
  host.replaceChildren();
  items.forEach((item,index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = `移除 EMA ${item.length}`;
    button.style.color = item.color;
    button.onclick = () => {
      updateExtraEmas(items.filter((_,i)=>i!==index));
      openExtraEmaSettings();
    };
    host.append(button);
  });
  document.querySelector('#addExtraEma').disabled = items.length >= 4;
  openWorkspaceModal('extraEmaModal');
}
document.querySelector('#addExtraEma').onclick = () => {
  const length = Number(document.querySelector('#extraEmaLength').value);
  if (!Number.isInteger(length) || length < 1 || length > 500) {
    showToast('请输入 1–500 的整数长度');
    return;
  }
  if (indicatorSettings.extra_emas.length >= 4) return;
  const color = document.querySelector('#extraEmaColor').value;
  updateExtraEmas([...indicatorSettings.extra_emas,{length,color}]);
  openExtraEmaSettings();
};

function displayIndicatorSettings(settings) {
  return Object.fromEntries(Object.entries(settings).filter(([key]) =>
    key === 'ema' || key.startsWith('ema_') || key === 'volume' || key === 'extra_emas' || key === 'technical_studies'));
}

let indicatorTemplates = {revision:0,data:{}};
const templateList = document.querySelector('#indicatorTemplateList');
const templateStatus = document.querySelector('#indicatorTemplateStatus');
function renderIndicatorTemplates() {
  templateList.replaceChildren();
  for (const [name, settings] of Object.entries(indicatorTemplates.data)) {
    const row = document.createElement('div');
    row.className = 'indicator-template-row';
    const apply = document.createElement('button');
    apply.type = 'button';
    apply.textContent = name;
    apply.title = '应用指标模板';
    apply.onclick = () => {
      rememberObjects();
      Object.assign(indicatorSettings, structuredClone(displayIndicatorSettings(indicatorDefaults)),
        structuredClone(displayIndicatorSettings(settings)));
      calculateEma();
      savePrototypeState();
      updateObjectTree();
      closeWorkspaceModal();
      renderWorkspace();
      showToast(`已套用指标模板：${name}`);
    };
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.textContent = '删除';
    remove.onclick = () => {
      if (window.confirm(`删除模板「${name}」？`)) changeIndicatorTemplate(name, null);
    };
    row.append(apply,remove);
    templateList.append(row);
  }
}

async function openIndicatorTemplates() {
  try {
    indicatorTemplates = await window.pywebview.api.read_indicator_templates();
    templateStatus.textContent = '';
    renderIndicatorTemplates();
    openWorkspaceModal('indicatorTemplateModal');
  } catch (error) { showToast(error.message || String(error)); }
}

let changingIndicatorTemplate = false;
async function changeIndicatorTemplate(name, settings) {
  if (changingIndicatorTemplate) return;
  changingIndicatorTemplate = true;
  try {
    indicatorTemplates = await window.pywebview.api.change_indicator_template(
      name,settings,indicatorTemplates.revision);
    renderIndicatorTemplates();
    templateStatus.textContent = settings ? '已保存指标模板' : '已删除指标模板';
  } catch (error) {
    templateStatus.textContent = error.message || String(error);
  } finally {
    changingIndicatorTemplate = false;
  }
}
document.querySelector('#saveIndicatorTemplate').onclick = () => changeIndicatorTemplate(
  document.querySelector('#indicatorTemplateName').value,displayIndicatorSettings(indicatorSettings));
document.querySelector('#logPriceScale')?.addEventListener('click', toggleLogPriceScale);
function collectChartData() {
  const unavailable = globalThis.document?.body.classList.contains('linked-replay-pending');
  const end = unavailable ? 0 : Math.min(bars.length, replayIndex + 1);
  const unit = activeTimeframeUnit;
  const minute = /^m\d+$/.test(unit);
  const replay = replayActive || Boolean(linkedReplayCutoff);
  const source = minute ? chartBoot.live?.source : chartBoot.source;
  const adjustment = minute ? chartBoot.live?.adjustment ||
    (source === '腾讯分钟行情' ? '不复权' : null) : chartBoot.adjustment;
  const cutoff = replayCutoffDate || linkedReplayCutoff;
  const timeframeCloses = chartBoot.seriesCloseDates?.[unit];
  const settings = indicatorSettings;
  const studies = [];
  const offset = Number(settings.ema_offset) || 0;
  const add = (label, values, shift = 0) => {
    if (values.length) studies.push({label, values, shift});
  };
  if (settings.indicators_visible !== false) {
    if (settings.ema && settings['ema_' + unit] !== false) {
      const calculationUnit = settings.ema_timeframe === 'chart' || !settings.ema_timeframe
        ? unit : settings.ema_timeframe;
      add(`EMA ${settings.ema_length} ${settings.ema_source} (${calculationUnit})`, ema, offset);
      if (settings.ema_smooth_visible !== false) add('EMA 平滑', emaSmoothing.values, offset);
      if (settings.ema_bb_visible !== false) {
        add('EMA 布林带上轨', emaSmoothing.upper, offset);
        add('EMA 布林带下轨', emaSmoothing.lower, offset);
      }
    }
    extraEmaSeries.forEach((series, index) =>
      add(`叠加 EMA ${series.length} 收盘 (${index + 1})`, series.values));
  }
  if (end > 0 && settings.indicators_visible !== false && settings.auto_vwap?.enabled) {
    const options = autoVwapOptions(settings.auto_vwap);
    const anchor = autoVwapAnchor(bars, end - 1, options, unit, Boolean(chartBoot.externalMarket));
    const points = anchoredVwapPoints(bars, anchor, end, options.source);
    const band = (label, multiplier) => {
      const values = Array(end).fill(null);
      for (const point of points) {
        const span = options.bandMode === 'percentage' ? point.value / 100 : point.deviation;
        values[point.index] = point.value + multiplier * span;
      }
      add(label, values, options.offset);
    };
    band('自动锚定 VWAP', 0);
    const {bands} = options;
    for (const [slot, multiplier] of bands.entries()) {
      if (!(multiplier > 0)) continue;
      // Keep existing headers for distinct multipliers; duplicates need their original slot.
      const suffix = bands.indexOf(multiplier) === bands.lastIndexOf(multiplier)
        ? multiplier : `${multiplier}（带 ${slot + 1}）`;
      band(`VWAP 上轨 ${suffix}`, multiplier);
      band(`VWAP 下轨 ${suffix}`, -multiplier);
    }
  }
  for (const {label, values} of globalThis.aplusTechnicalPanes?.readouts() ?? []) {
    add(label, values);
  }
  const now = Date.now();
  const heikinAshi = end > 0 && settings.chart_type === 'heikinAshi';
  const haColumns = heikinAshi ? ['平均 K 开盘', '平均 K 最高', '平均 K 最低', '平均 K 收盘'] : [];
  const comparisonColumns = (globalThis.aplusComparisonColumns?.() ?? [])
    .filter(column => !replay || column.historical === true);
  const numeric = value => Number.isFinite(value) ? value : null;
  return {symbol: chartBoot.symbol, period: unit,
    indicators: [...haColumns, ...studies.map(study => study.label), ...comparisonColumns.map(column => column.label)],
    rows: bars.slice(0, end).map((bar, index) => {
      const reference = !replay && !minute && index === end - 1 && chartBoot.dailyReference;
      const partialReplay = replay && cutoff && timeframeCloses?.[bar.date] > cutoff;
      const forming = bar.forming || index === end - 1 && (chartBoot.externalMarket
        ? Date.parse(bar.closeDate) > now
        : Boolean(barCloseCountdown(unit, bar.date, chartBoot.barClock, now)));
      const status = reference ? '实时参考' : partialReplay ? '回放形成中' : replay ? '回放' :
        forming ? '形成中' : '已加载';
      const volume = Number.isFinite(bar.volume) && bar.volume >= 0 ? bar.volume : null;
      const ha = heikinAshi ? heikinAshiAt(index) : null;
      return [bar.date, numeric(bar.open), numeric(bar.high), numeric(bar.low), numeric(bar.close), volume,
        reference ? `${source || '来源待确认'}历史＋腾讯实时参考` : source || '来源待确认',
        adjustment || '口径待确认', status,
        volume === null ? '缺失' : bar.volumePartial ? '部分' : '完整',
        ...(heikinAshi ? [numeric(ha?.open), numeric(ha?.high), numeric(ha?.low), numeric(ha?.close)] : []),
        ...studies.map(({values, shift}) => index - shift < end ? numeric(values[index - shift]) : null),
        ...comparisonColumns.map(({closes}) => numeric(closes?.get(bar.date)))];
    })};
}

let savingChartData = false;
async function downloadChartData() {
  if (savingChartData) return;
  savingChartData = true;
  const identity = chartBoot.identity, token = chartBoot.sessionToken, unit = activeTimeframeUnit;
  const replayClock = () => linkedReplayCutoff || (replayActive ? replayCutoffDate || bars[replayIndex]?.date : null);
  const selectedClock = replayClock();
  try {
    await window.aplusLoadComparisonHistory?.(true);
    if (identity !== chartBoot.identity || token !== chartBoot.sessionToken || unit !== activeTimeframeUnit ||
        replayClock() !== selectedClock) {
      showToast('图表或回放时点已切换，请重新导出');
      return;
    }
    const data = collectChartData();
    if (!data.rows.length) {
      showToast('当前图表没有可导出的 K 线');
      return;
    }
    const result = await window.pywebview.api.save_chart_data(data, chartBoot.sessionToken ?? null);
    if (result?.ok) showToast(`已导出 ${result.rows} 根 K 线`);
  } catch (error) {
    showToast('图表数据导出失败 · ' + (error.message || error));
  } finally {
    savingChartData = false;
  }
}

document.querySelector('#exportChartDataButton').addEventListener('click', () => {
  closeWorkspaceModal();
  downloadChartData();
});
document.querySelector('#openChartLayout').addEventListener('click', () => {
  const available = chartBoot.embedded && chartBoot.layoutSupported;
  document.querySelectorAll('[data-chart-layout]').forEach(button => {button.disabled = !available;});
  document.querySelector('#exportChartDataButton').hidden =
    chartBoot.embedded || !window.pywebview?.api?.save_chart_data;
  document.querySelector('#layoutAvailability').textContent = available ? '切换前将保存当前图表分析。' : '多图布局在主工作区提供；当前为独立图表。';
  openWorkspaceModal('chartLayoutModal');
});
document.querySelectorAll('[data-chart-layout]').forEach(button => button.addEventListener('click', async () => {
  button.disabled = true;
  try {
    document.activeElement?.blur?.();
    await savePrototypeState(true);if(bridgeSaveFailed)throw new Error('当前分析尚未保存，布局已保留');
    const args=[Number(button.dataset.chartLayout)];if(chartBoot.sessionToken!=null)args.push(chartBoot.sessionToken);
    await window.pywebview.api.request_layout(...args);closeWorkspaceModal();
  } catch(error){showToast(error.message||String(error));}
  finally {button.disabled = false;}
}));
function syncEmaSmoothingInputs() {
  const method = document.querySelector('#emaSmoothing').value;
  document.querySelector('#emaSmoothLength').disabled = method === 'none';
  document.querySelector('#emaBbDeviation').disabled = method !== 'sma_bb';
}
document.querySelector('#emaSmoothing').addEventListener('change', syncEmaSmoothingInputs);
document.querySelector('.indicator-legend > div:first-child').addEventListener('dblclick', window.openEmaSettings);
document.querySelector('.indicator-legend > div:first-child button').addEventListener('click', window.openEmaSettings);
document.querySelectorAll('#emaTabs button').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('#emaTabs button').forEach(item => item.classList.toggle('active', item === button));
  document.querySelectorAll('.ema-tab-panel').forEach(panel => panel.classList.toggle('active', panel.dataset.emaPanel === button.dataset.emaTab));
}));
document.querySelectorAll('#emaModal .close-modal').forEach(button => button.addEventListener('click', closeWorkspaceModal));
document.querySelector('#saveEmaSettings').addEventListener('click', () => {
  const length = Number(document.querySelector('#emaLength').value);
  const offset = Number(document.querySelector('#emaOffset').value);
  const width = Number(document.querySelector('#emaWidth').value);
  const smoothLength = Number(document.querySelector('#emaSmoothLength').value);
  const deviation = Number(document.querySelector('#emaBbDeviation').value);
  if (!Number.isInteger(length) || length < 1 || length > 500 || !Number.isInteger(offset) || Math.abs(offset) > 500 || !Number.isFinite(width) || width < 1 || width > 8 || !Number.isInteger(smoothLength) || smoothLength < 1 || smoothLength > 500 || !Number.isFinite(deviation) || deviation <= 0 || deviation > 50) {
    showToast('请核对 EMA 长度、偏移和线宽'); return;
  }
  rememberObjects();
  Object.assign(indicatorSettings, {ema_length:length, ema_offset:offset, ema_width:width,
    ema_timeframe:document.querySelector('#emaTimeframe').value,ema_wait_close:document.querySelector('#emaWaitClose').checked,
    ema_smooth_visible:document.querySelector('#emaSmoothVisible').checked,ema_bb_visible:document.querySelector('#emaBbVisible').checked,
    ema_smooth_color:document.querySelector('#emaSmoothColor').value,ema_bb_upper_color:document.querySelector('#emaBbUpperColor').value,
    ema_bb_lower_color:document.querySelector('#emaBbLowerColor').value,ema_bb_fill_color:document.querySelector('#emaBbFillColor').value,
    ema_bb_fill_alpha:Number(document.querySelector('#emaBbFillAlpha').value)/100,
    ema_source:document.querySelector('#emaSource').value, ema_color:document.querySelector('#emaColor').value,
    ema:document.querySelector('#emaVisible').checked,
    ema_alpha:Number(document.querySelector('#emaModal').dataset.alpha ?? 1),
    ema_smooth_alpha:Number(document.querySelector('#emaModal').dataset.emaSmoothColorAlpha??1),
    ema_bb_upper_alpha:Number(document.querySelector('#emaModal').dataset.emaBbUpperColorAlpha??1),
    ema_bb_lower_alpha:Number(document.querySelector('#emaModal').dataset.emaBbLowerColorAlpha??1),
    ema_smoothing:document.querySelector('#emaSmoothing').value,
    ema_smooth_length:smoothLength, ema_bb_deviation:deviation,ema_precision:document.querySelector('#emaPrecision').value,
    ema_price_labels:document.querySelector('#emaPriceLabels').checked,
    ema_values:document.querySelector('#emaValues').checked,ema_inputs:document.querySelector('#emaInputs').checked});
  for (const unit of ['Daily', 'Weekly', 'Monthly']) indicatorSettings['ema_' + unit.toLowerCase()] = document.querySelector('#ema' + unit).checked;
  calculateEma(); closeWorkspaceModal(); savePrototypeState(); updateObjectTree(); renderWorkspace();
});
['#ffffff','#cbd5e1','#787b86','#ff9800','#f23645','#089981','#2962ff','#ab47bc','#23b9d6','#fdd835'].forEach(color => {
  const button = document.createElement('button'); button.type = 'button'; button.title = color;
  button.style.background = color; button.style.width = '24px'; button.style.height = '24px';
  button.onclick = () => { document.querySelector('#emaColor').value = color; };
  document.querySelector('#emaPalette').append(button);
});

const emaLabel = document.querySelector('.indicator-legend > div:first-child span');
function syncIndicatorLegend() {
  emaLabel.textContent = indicatorSettings.ema_inputs===false?'EMA':`EMA ${indicatorSettings.ema_length} ${indicatorSettings.ema_source}`;
  document.querySelector('.ema-value').hidden=indicatorSettings.ema_values===false;
  document.querySelector('.ema-value').style.color = indicatorSettings.ema_color;
  emaLabel.closest('div').classList.toggle('indicator-hidden', !indicatorSettings.ema || indicatorSettings.indicators_visible === false);
  const magnet = document.querySelector('[data-tool="magnet"]');
  magnet.classList.toggle('on', magnetEnabled);
  magnet.setAttribute('aria-pressed', String(magnetEnabled));
}
syncIndicatorLegend();
renderWorkspace();
let editingAlertDrawingId = null;
let editingStudyAlert = null;
const studyAlertPlots = {
  rsi:{value:'RSI'},macd:{main:'MACD 主线',signal:'信号线',histogram:'柱值'},
  atr:{value:'ATR'},stochastic:{k:'%K',d:'%D'},cci:{value:'CCI'},
  sma:{value:'SMA'},wma:{value:'WMA'},bollinger:{basis:'中轨',upper:'上轨',lower:'下轨'},
  obv:{value:'OBV'},mfi:{value:'MFI'},dmi:{adx:'ADX',plus:'+DI',minus:'-DI'},
  williams:{value:'%R'},stochRsi:{k:'%K',d:'%D'},supertrend:{up:'上行',down:'下行'},
  ichimoku:{conversion:'转换线',base:'基准线',a:'先行 A（所在柱）',b:'先行 B（所在柱）',lag:'迟行线（原柱收盘）'},
  ...Object.fromEntries(['dailyPivots','weeklyPivots','monthlyPivots'].map(kind=>[kind,
    Object.fromEntries(['p','r1','s1','r2','s2','r3','s3','r4','s4','r5','s5'].map(p=>[p,p.toUpperCase()]))]))
};
const studyAlertThreshold = {rsi:70,macd:0,atr:1,stochastic:80,cci:100, sma:1,wma:1,bollinger:1,obv:0,mfi:80,dmi:25,williams:-20,stochRsi:80,supertrend:1,ichimoku:1,dailyPivots:1,weeklyPivots:1,monthlyPivots:1};
const studyAlertConditions = ['cross','cross_up','cross_down','above','below'];
const rsiDivergenceLabels={rsi_bullish_divergence:'确认底背离',rsi_bearish_divergence:'确认顶背离'};
for (const [value,label] of Object.entries(rsiDivergenceLabels)) {
  const option=new Option(label,value);
  option.hidden=option.disabled=true;
  document.querySelector('#alertCondition').add(option);
}
const supportedStudyAlertUnits = ['m1','m5','m15','m30','m60','daily','weekly','monthly'];
const studyAlertUnit = settings => settings.timeframe==='chart' ? activeTimeframeUnit : settings.timeframe;

function studyAlertKinds() {
  if (!chartBoot.production || chartBoot.externalMarket || replayActive || !window.pywebview?.api?.create_study_alert)
    return [];
  return Object.keys(studyAlertPlots).filter(kind=>{
    const config=indicatorSettings.technical_studies?.[kind];
    if (!config?.enabled) return false;
    const unit=studyAlertUnit(AplusTechnicalStudies.normalize(kind,config));
    if(['dailyPivots','weeklyPivots','monthlyPivots'].includes(kind)&&(unit!=='daily'||!chartBoot.studyCalendar))return false;
    return supportedStudyAlertUnits.includes(unit) && Boolean(chartBoot.series?.[unit]?.length);
  });
}

function selectedStudyAlert() {
  if (editingStudyAlert) return editingStudyAlert.study;
  const kind=document.querySelector('#alertStudyKind').value;
  if (!studyAlertKinds().includes(kind)) return null;
  return {kind,plot:document.querySelector('#alertStudyPlot').value,
    settings:AplusTechnicalStudies.normalize(kind,indicatorSettings.technical_studies[kind])};
}

function syncStudyAlertFields(resetThreshold = false) {
  const technical=document.querySelector('#alertTarget').value==='technical';
  const linked=Boolean(editingAlertDrawingId);
  const kindControl=document.querySelector('#alertStudyKind');
  const plot=document.querySelector('#alertStudyPlot');
  const info=document.querySelector('#alertStudySettings');
  const timeframe=document.querySelector('#alertTimeframe');
  const studyFields=document.querySelector('#alertStudyFields');
  if (!technical && !studyFields.hidden && resetThreshold && !editingAlertId)
    document.querySelector('#alertPrice').value=chartPrice(bars.at(-1)?.close);
  studyFields.hidden=!technical;
  info.hidden=!technical;
  timeframe.disabled=linked || technical;
  const condition=document.querySelector('#alertCondition');
  if (!technical) {
    for(const option of condition.options) {
      const divergence=Object.hasOwn(rsiDivergenceLabels,option.value);
      option.hidden=divergence;
      if (!linked || divergence) option.disabled=divergence;
    }
    if (!linked && condition.selectedOptions[0]?.disabled) condition.value='cross';
    return;
  }
  const kind=kindControl.value;
  const oldPlot=editingStudyAlert?.study.plot || plot.value;
  const settings=editingStudyAlert?.study.settings || indicatorSettings.technical_studies?.[kind];
  const options={...studyAlertPlots[kind]};
  if (kind==='rsi' && settings?.divergence===true) options.divergence='RSI 背离';
  plot.replaceChildren(...Object.entries(options).map(([value,label])=>new Option(label,value)));
  plot.value=Object.hasOwn(options,oldPlot) ? oldPlot : Object.keys(options)[0] || '';
  const divergence=plot.value==='divergence';
  const conditions=divergence ? Object.keys(rsiDivergenceLabels) : studyAlertConditions;
  for(const option of condition.options) option.hidden=option.disabled=!conditions.includes(option.value);
  if (!conditions.includes(condition.value)) condition.value=conditions[0];
  plot.disabled=kindControl.disabled=Boolean(editingStudyAlert);
  const study=selectedStudyAlert();
  if (!study) {info.textContent='当前图表没有可用于本机提醒的指标周期';return;}
  timeframe.value=editingStudyAlert?.timeframe || storedAlertPeriod(studyAlertUnit(study.settings));
  const fields=AplusTechnicalStudies.fields(kind).filter(([key])=>Object.hasOwn(study.settings,key)
    && !['timeframe','waitClose','color','signalColor','lower','upper','divergence','paneOrder','collapsed','scalePct'].includes(key)
    && (divergence || !key.startsWith('pivot')));
  const inputs=fields.map(([key,label,,choices])=>label+' '+(choices?.[study.settings[key]] && !Array.isArray(choices)
    ? choices[study.settings[key]] : study.settings[key])).join(' · ');
  info.textContent=(editingStudyAlert ? '已保存参数' : '创建时固定参数')+' · '+inputs;
  if(resetThreshold && !editingStudyAlert) document.querySelector('#alertPrice').value=studyAlertThreshold[kind];
}

document.querySelector('#alertTarget').addEventListener('change', event => {
  document.querySelector('#alertEmaLength').disabled = event.target.value !== 'ema';
  syncStudyAlertFields(true);
  syncAlertConditionFields();
});
document.querySelector('#alertStudyKind').addEventListener('change',()=>syncStudyAlertFields(true));
document.querySelector('#alertStudyPlot').addEventListener('change',()=>{
  syncStudyAlertFields();
  syncAlertConditionFields();
});
document.querySelector('#alertTarget').dispatchEvent(new Event('change'));

function renderFibAlertLevels(object, selected) {
  let fields = document.querySelector('#alertFibFields');
  if (!fields && !object) return;
  if (!fields) {
    fields = document.createElement('div');
    fields.id = 'alertFibFields';
    fields.className = 'field-row';
    document.querySelector('#alertChannelFields').after(fields);
  }
  fields.replaceChildren();
  fields.hidden = !object;
  if (!object) return;
  const levels = object.type === 'fib' ? ensureFibSettings(object).fibLevels : [];
  const options = levels.map((level, index) => ({level, index, price: fibLevelPrice(object, level)}))
    .filter(({level, price}) => level.enabled && Number.isFinite(price) && price > 0);
  ['斐波那契档位', '区域另一档'].forEach((title, position) => {
    const label = document.createElement('label');
    const select = document.createElement('select');
    label.textContent = title;
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = options.length ? '选择档位' : '请在绘图设置中启用档位';
    select.append(placeholder);
    for (const {level, index, price} of options) {
      const option = document.createElement('option');
      option.value = String(index);
      option.textContent = `${level.value} · ${chartPrice(price)}`;
      select.append(option);
    }
    const slot = selected[position];
    select.value = options.some(option => option.index === slot) ? String(slot) : '';
    label.append(select);
    fields.append(label);
  });
}

const alertRangeLabels = [
  ['enter_channel','进入'], ['exit_channel','离开'],
  ['inside_channel','内部'], ['outside_channel','外部'],
];
window.openAlertEditor = (id, drawingId = null, studyKind = null) => {
  const alert = id ? chartAlerts.find(item => item.id === id) : null;
  editingStudyAlert=alert?.target==='technical' ? alert : null;
  const target=document.querySelector('#alertTarget');
  const technicalOption=target.querySelector('[value="technical"]');
  const kinds=editingStudyAlert ? [editingStudyAlert.study.kind] : (alert || drawingId ? [] : studyAlertKinds());
  technicalOption.hidden=technicalOption.disabled=!kinds.length;
  const studySelect=document.querySelector('#alertStudyKind');
  studySelect.replaceChildren(...kinds.map(kind=>new Option(AplusTechnicalStudies.definitions[kind].label,kind)));
  studySelect.value=kinds.includes(studyKind) ? studyKind : kinds[0] || '';
  if (!alert) target.value=kinds.includes(studyKind) ? 'technical' :
    (drawingId || target.value==='technical' ? 'price' : target.value);
  editingAlertId = alert?.id || null;
  editingAlertDrawingId = alert?.drawing_id || drawingId;
  const linked = Boolean(editingAlertDrawingId);
  const object = userObjects.find(object => object.id === editingAlertDrawingId);
  const drawingKind = alert?.drawing_geometry?.kind || object?.type;
  const channelDrawing = drawingKind === 'channel' || drawingKind === 'rectangle';
  const fibDrawing = drawingKind === 'fib';
  const drawingName = (object?.fibExtension || alert?.drawing_geometry?.fibExtension) ? '斐波那契趋势扩展'
    : ({channel:'平行通道',trend:'趋势线',ray:'水平射线',
    rectangle:'矩形',fib:'斐波那契回撤',anchoredVwap:'锚定 VWAP'})[drawingKind] || '水平线';
  document.querySelector('#alertModal header b').textContent = linked ? `${drawingName}收盘提醒`
    : alert ? '编辑提醒' : '创建提醒';
  document.querySelector('#createAlert').textContent = alert ? '保存' : '创建';
  const fields = {alertName:'name', alertPrice:'value', alertCondition:'condition',
    alertTarget:'target', alertEmaLength:'ema_length', alertFrequency:'frequency', alertTimeframe:'timeframe',
    alertUpper:'upper',alertLower:'lower',alertBars:'bars'};
  const currentPrice=Number(document.querySelector('#alertPrice').value)||Number(bars.at(-1)?.close)||1;
  document.querySelector('#alertUpper').value=chartPrice(alert?.upper??currentPrice*1.01);
  document.querySelector('#alertLower').value=chartPrice(alert?.lower??currentPrice*.99);
  document.querySelector('#alertBars').value=alert?.bars??1;
  if (alert) for (const [id, key] of Object.entries(fields)) {
    if (alert[key] != null) document.getElementById(id).value = alert[key];
  }
  else {
    document.querySelector('#alertTimeframe').value = storedAlertPeriod(activeTimeframeUnit);
    if (target.value==='technical') {
      document.querySelector('#alertName').value =
        `${chartBoot.displaySymbol || chartBoot.symbol} ${AplusTechnicalStudies.definitions[studySelect.value].label} 收盘提醒`;
    } else if (linked) {
      document.querySelector('#alertCondition').value = channelDrawing ? 'enter_channel' : 'cross';
      document.querySelector('#alertName').value = `${chartBoot.displaySymbol || chartBoot.symbol} ${drawingName}提醒`;
    }
  }
  document.querySelector('#alertTimeframe [value="4h"]').hidden = alert?.timeframe !== '4h';
  document.querySelector('#alertTimeframe').disabled = linked;
  target.disabled = linked || Boolean(editingStudyAlert);
  const lineConditions = ['cross','cross_up','cross_down','above','below'];
  const rangeConditions = alertRangeLabels.map(([value]) => value);
  const drawingConditions = fibDrawing ? [...lineConditions, ...rangeConditions]
    : channelDrawing ? rangeConditions : lineConditions;
  const rangeName = fibDrawing ? '档位区域' : drawingKind === 'rectangle' ? '矩形' : '通道';
  for (const [value, label] of alertRangeLabels) {
    document.querySelector(`#alertCondition [value="${value}"]`).textContent =
      ['enter_channel','exit_channel'].includes(value) ? label + rangeName : rangeName + label;
  }
  document.querySelectorAll('#alertCondition option').forEach(option => {
    option.disabled = linked && !drawingConditions.includes(option.value);
  });
  renderFibAlertLevels(fibDrawing ? object || {} : null, alert?.drawing_levels || []);
  const expires = alert?.expires ? new Date(alert.expires) : null;
  document.querySelector('#alertExpires').value = expires ?
    new Date(expires.getTime() + 8 * 3600000).toISOString().slice(0, 16) : '';
  document.querySelector('#alertTarget').dispatchEvent(new Event('change'));
  syncAlertConditionFields();
  renderAlertStatus(alert, object);
  openWorkspaceModal('alertModal');
};
function renderAlertStatus(alert, object) {
  let host=document.querySelector('#alertStatus');
  if(!host){host=document.createElement('section');host.id='alertStatus';host.className='alert-status';
    document.querySelector('#alertModal .modal-body').append(host);}
  host.replaceChildren();
  const line=text=>{const p=document.createElement('p');p.textContent=text;host.append(p);};
  if (object?.type === 'fib' && !['right','both'].includes(object.fibExtend)) {
    line('只检查划定时间内的 K 线。要监测右锚点之后的收盘价，请在绘图设置中向右延伸。');
  }
  if (!alert) return;
  line(`${alert.enabled===false?'已暂停':'已启用'} · ${alert.status||'等待创建后的新收盘K线'}`);
  if (['trend','channel'].includes(alert.drawing_geometry?.kind)) line('关联绘图按线性价格计算');
  if(alert.cursor)line(`已检查至：${alert.cursor}`);
  const events=alert.events||[];line(`触发记录（${events.length}）`);
  if(!events.length)line('尚无触发记录');
  [...events].reverse().forEach(event=>line([event.bar,
    Number.isFinite(event.study_value) ? '指标值 '+Number(event.study_value.toPrecision(6)) : chartPrice(event.price),
    event.pivot_bar ? '摆点 '+event.pivot_bar : '', event.text||alert.name].filter(Boolean).join(' · ')));
}
document.querySelector('#openAlert').addEventListener('click', () => window.openAlertEditor(null));
window.writeAlertChange = async (method, id, changes) => {
  if (!chartBoot.production) throw new Error('提醒管理需要正式本机图表');
  const pending = bridgeSaveChain.then(() => {
    if (bridgeSaveFailed) throw new Error('请先保存当前图表修改');
    const args=method==='delete_alert'?[id]:[id, changes];
    if(chartBoot.sessionToken!=null)args.push(chartBoot.sessionToken);
    return window.pywebview.api[method](...args);
  });
  bridgeSaveChain = pending.then(result => {
    bridgeRevision = Number(result.revision); chartAlerts = structuredClone(result.alerts);
    updateObjectTree(); renderWorkspace();
  }).catch(() => {});
  return pending;
};
let alertPolling=false;
setInterval(async()=>{
  if(!chartBoot.production||closingWorkspace||alertPolling||!window.pywebview?.api?.read_alerts)return;
  alertPolling=true;
  try {
    await bridgeSaveChain;
    if(closingWorkspace)return;
    const args=[];if(chartBoot.sessionToken!=null)args.push(chartBoot.sessionToken);
    const result=await window.pywebview.api.read_alerts(...args);
    if(JSON.stringify(result.alerts)!==JSON.stringify(chartAlerts)){
      chartAlerts=structuredClone(result.alerts);updateObjectTree();renderWorkspace();
      if(editingAlertId&&document.querySelector('#alertModal').classList.contains('show'))
        renderAlertStatus(chartAlerts.find(item=>item.id===editingAlertId));
    }
  } catch(_error){ /* A failed status read must not stop the monitor or replace edits. */ }
  finally {alertPolling=false;}
},5000);
setInterval(() => {
  const now = new Date();
  document.querySelector('.clock').textContent = new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai', hour:'2-digit', minute:'2-digit', second:'2-digit', hour12:false}).format(now) + ' UTC+8';
  if (!document.hidden) window.aplusRefreshPriceMovement?.();
  const view = canvas._view;
  if (!view || !chartBoot.barClock || document.hidden) return;
  const countdown = currentPriceCountdown(view, now.getTime());
  if (countdown === view.barCloseText) return;
  view.barCloseText = countdown;
  const ctx = foregroundCanvas.getContext('2d');
  ctx.clearRect(view.width-view.right, 0, view.right, view.height-view.bottom);
  drawAxisPriceTags(ctx, view, countdown);
}, 1000);

// Native candidate/watch lists are the navigation source, never the prototype's fake list.
if (chartBoot.embedded) {
  document.querySelector('#rightPanel').classList.toggle('collapsed', !indicatorSettings.sidebar_open);
  document.querySelector('.panel-tabs').style.display = 'none';
  document.querySelector('.candidate-list').style.display = 'none';
  document.querySelector('.panel-context').style.display = 'none';
}
syncWorkspaceControls();
document.querySelector('#toggleFavorites').addEventListener('click', () => {
  indicatorSettings.favorites_visible = !indicatorSettings.favorites_visible;
  syncWorkspaceControls();savePrototypeState();
});
if (chartBoot.production && chartBoot.strategyEvidence?.facts?.length) {
  const facts = document.createElement('div');facts.className = 'strategy-facts';
  for (const text of chartBoot.strategyEvidence.facts) {
    const line = document.createElement('p');line.textContent = text;facts.append(line);
  }
  document.querySelector('.decision-card').after(facts);
}
document.querySelectorAll('.panel-tabs [data-panel]').forEach(button => button.addEventListener('click', () => {
  if (!chartBoot.production) return;
  document.querySelector('.panel-context span').textContent = `${chartBoot.contextTitle} · ${chartBoot.name}`;
}));

function chartControlMenu(title, choices) {
  document.querySelector('#chartControlTitle').textContent=title;
  const body=document.querySelector('#chartControlBody');body.replaceChildren();
  for(const choice of choices){
    const row=document.createElement(choice.action?'button':'p');row.textContent=choice.label;
    if(choice.action){row.className='remove-option';row.disabled=Boolean(choice.disabled);
      row.addEventListener('click',()=>{closeWorkspaceModal();choice.action();});}
    body.append(row);
  }
  openWorkspaceModal('chartControlModal');
}
const chartTypeLabels = {
  candles:'蜡烛图', hollowCandles:'空心蜡烛', heikinAshi:'平均K线', volumeCandles:'成交量蜡烛', footprint:'成交量足迹',
  ohlcBars:'OHLC 棒形图', hlcBars:'HLC 棒形图', highLow:'高低价图',
  line:'折线图', stepLine:'阶梯线', markedLine:'带标记折线',
  area:'面积图', hlcArea:'HLC 面积图', baseline:'基准线图', columns:'价格柱状图',
  ...window.AplusPriceMovement.names
};

function openSessionProfileSettings() {
  if(window.aplusOfficialFootprint?.available()){window.aplusOfficialFootprint.settings();return;}
  const body=document.querySelector('#chartControlBody');
  body.replaceChildren();
  document.querySelector('#chartControlTitle').textContent='会话成交量分布、TPO 与成交量足迹';
  const options=indicatorSettings.session_profile || {};
  const form=document.createElement('form');
  const controls=new Map();
  const fields=[
    ['volume','显示会话成交量分布',false], ['tpo','显示 TPO',false],
    ['split','按早盘与午盘分开统计',false],
    ['mode','成交量分布显示','split',{total:'总量',split:'涨跌量',delta:'量差'}],
    ['block','TPO 区块分钟','30',{'5':'5 分钟','15':'15 分钟','30':'30 分钟','60':'60 分钟'}],
    ['bins','价格分层行数',24,[8,96]], ['area','价值区（%）',70,[1,100]],
    ['imbalance','足迹对角失衡阈值（%）',300,[100,1000]],
    ['stacked','标记本柱同侧连续失衡',false], ['stack_levels','连续失衡最少档数',3,[2,96]],
  ];
  for (const [key,title,fallback,choices] of fields) {
    const label=document.createElement('label');
    label.className='chart-style-setting';
    label.textContent=title;
    const select=choices && !Array.isArray(choices);
    const control=document.createElement(select ? 'select' : 'input');
    control.name=key;
    const value=key==='stack_levels' ? AplusSessionProfile.stackSize(options[key])
      : key==='stacked' ? options[key]===true : options[key] ?? fallback;
    if (select) {
      for (const [code,name] of Object.entries(choices)) control.add(new Option(name,code));
      control.value=Object.hasOwn(choices,value) ? value : fallback;
    } else if (typeof fallback==='boolean') {
      control.type='checkbox';
      control.checked=Boolean(value);
    } else {
      control.type='number';
      control.required=true;
      [control.min,control.max]=choices;
        if (choices[2]) control.step=choices[2];
      control.value=value;
    }
    label.append(control);
    form.append(label);
    controls.set(key,control);
  }
  const note=document.createElement('p');
  note.textContent='A 股腾讯分钟行情。足迹按已核对的低周期涨跌方向估算，不是逐笔买卖量。连续失衡色带仅标记本柱，左跌右涨，不向右延伸。';
  const apply=document.createElement('button');
  apply.type='submit';
  apply.textContent='应用';
  form.append(note,apply);
  window.AplusEstimatedFootprint?.attach(form);
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if (!form.reportValidity()) return;
    const config=Object.fromEntries([...controls].map(([key,control])=>[key,control.type==='checkbox'
      ? control.checked : control.type==='number' ? control.valueAsNumber : control.value]));
    rememberObjects();
    if(options.advanced)config.advanced=options.advanced;
    indicatorSettings.session_profile=config;
    closeWorkspaceModal();
    savePrototypeState();
    renderWorkspace();
  });
  body.append(form);
  window.AplusProfileInspector?.attach(body);
  openWorkspaceModal('chartControlModal');
}

function openChartStyleSettings() {
  const type = indicatorSettings.chart_type;
  const box = window.AplusPriceMovement.defaultBox(bars,Number(chartBoot.priceStep));
  const fields = {
    baseline:[['baseline_source','价格来源','source','close'],['baseline_level','基准线高度 (%)','number',50]],
    columns:[['column_source','价格来源','source','close'],['column_previous_close','按前一收盘价着色','checkbox',true]],
    volumeCandles:[['volume_candle_previous_close','按前一收盘价着色','checkbox',false]],
    range:[['range_ticks','每柱最小价格跳数','number',10,{min:'1',max:'100000'}]],
    tradeTicks:[['tradeTicks_count','每柱成交笔数','number',10,{min:'1',max:'100000'}]],
    tradeSeconds:[['tradeSeconds_seconds','每柱秒数','number',5,{min:'1',max:'3600'}]],
    renko:[['renko_box','砖块价格步长','priceSize',box]],
    kagi:[['kagi_box','反转价差','priceSize',box]],
    lineBreak:[['lineBreak_lines','反转比较线数','number',3,{min:'1',max:'20'}]],
    pointFigure:[['pointFigure_box','方格价格步长','priceSize',box],
      ['pointFigure_reversal','反转格数','number',3,{min:'1',max:'20'}]]
  }[type];
  if (!fields) return;
  const tapeMode=Object.hasOwn(window.AplusPriceMovement.tapeTypes,type);
  if(['renko','kagi','pointFigure'].includes(type)) {
    const mode=indicatorSettings[type+'_stepMode']||'fixed';
    if(mode!=='fixed')fields.shift();
    if(mode==='initialATR')fields.unshift([type+'_atrLength','起始 ATR 校准根数','number',14,{min:'2',max:'200'}]);
    if(mode==='lastPercent')fields.unshift([type+'_percent','当前可见收盘价百分比 (%)','percentStep',1]);
    fields.unshift([type+'_stepMode','价格步长依据','boxMode','fixed']);
  }
  if(tapeMode)fields.push(['trade_tape_partial','显示未完成柱（虚线框）','checkbox',true]);
  document.querySelector('#chartControlTitle').textContent = chartTypeLabels[type];
  const body = document.querySelector('#chartControlBody');
  body.replaceChildren();
  for (const [key,label,kind,defaultValue,limits] of fields) {
    const wrapper = document.createElement('label');
    wrapper.className = 'chart-style-setting';
    wrapper.textContent = label;
    const control = document.createElement(['source','boxMode'].includes(kind) ? 'select' : 'input');
    if (kind === 'boxMode') {
      for(const [value,name] of Object.entries({fixed:'固定价格',initialATR:'按起始真实波幅 ATR 校准',lastPercent:'按当前确认收盘价百分比（重算历史）'}))
        control.add(new Option(name,value));
    } else if (kind === 'source') {
      const sources = {close:'收盘价',open:'开盘价',high:'最高价',low:'最低价',
        hl2:'(H+L)/2',hlc3:'(H+L+C)/3',ohlc4:'(O+H+L+C)/4'};
      for (const [value,name] of Object.entries(sources)) control.add(new Option(name,value));
    } else {
      control.type = ['priceSize','percentStep'].includes(kind) ? 'number' : kind;
      if (kind === 'number') {
        control.min = limits?.min || '0';
        control.max = limits?.max || '100';
        control.step = '1';
      } else if(kind==='percentStep') {
        control.min='.01';control.max='100';control.step='.01';
      } else if (kind === 'priceSize') {
        control.min = '0';
        control.step = 'any';
      }
    }
    const old = indicatorSettings[key] ?? defaultValue;
    if (kind === 'checkbox') control.checked = Boolean(old);
    else control.value = old;
    control.addEventListener('change',()=>{
      const numeric = control.type === 'number';
      const value = kind === 'checkbox' ? control.checked : numeric ? control.valueAsNumber : control.value;
      if (!control.checkValidity() || (numeric && !Number.isFinite(value)) || (kind === 'priceSize' && value <= 0)) {
        control.value = indicatorSettings[key] ?? defaultValue;
        return;
      }
      rememberObjects();
      indicatorSettings[key] = value;
      savePrototypeState();
      renderWorkspace();
      if(kind==='boxMode')openChartStyleSettings();
    });
    wrapper.append(control);
    body.append(wrapper);
  }
  if(tapeMode)window.aplusTradeTapeSettings(body);
  openWorkspaceModal('chartControlModal');
}
function setChartType(type) {
  if (!Object.hasOwn(chartTypeLabels,type)) return false;
  if (type === indicatorSettings.chart_type) return true;
  rememberObjects();
  indicatorSettings.chart_type=type;
  if (Object.hasOwn(window.AplusPriceMovement.names,type)) {
    exitDrawingMode();
    if (type !== 'lineBreak' && !Object.hasOwn(window.AplusPriceMovement.tapeTypes,type)) {
      indicatorSettings[type+'_box'] ??= window.AplusPriceMovement.defaultBox(bars,Number(chartBoot.priceStep));
    }
  }
  savePrototypeState();renderWorkspace();
  syncChartTypeButtons();
  const row = bars[Math.min(replayIndex,bars.length-1)];
  if (row) updateReadout(row);
  return true;
}
function syncChartTypeButtons(){
  document.querySelector('[title="折线"]').classList.toggle('active-box',indicatorSettings.chart_type==='line');
  document.querySelector('[title="K线类型"]').classList.toggle('active-box',indicatorSettings.chart_type!=='line');
}
syncChartTypeButtons();
document.querySelector('[title="折线"]').addEventListener('click',()=>setChartType('line'));
document.querySelector('[title="K线类型"]').addEventListener('click',()=>chartControlMenu('图表类型',
  Object.entries(chartTypeLabels).map(([type,label])=>({
    label:indicatorSettings.chart_type===type ? `✓ ${label}` : label,
    action:()=>setChartType(type)
  }))));
window.openChartIconPicker=()=>chartControlMenu('选择图标',[
  ...['★','●','✓','!','?','↑','↓'].map(text=>({label:text,action:()=>{
    startTool('text',document.querySelector('[data-tool="smile"]'));pendingDrawingText=text;
  }}))
]);
function showChartIdentity(){
  chartControlMenu('当前标的行情资料',[
    {label:`${chartBoot.name} · ${chartBoot.symbol}`},
    {label:`来源：${chartBoot.source||'公开日线样例'} · 复权：${chartBoot.adjustment||'原样例口径'}`},
    {label:`行情区间：${bars[0].date} ～ ${bars.at(-1).date}`},
    {label:chartBoot.production?'从主工作区的候选、自选或交易记录切换标的；画线按证券、来源和复权独立保存。':'原型用于操作核对；示意策略标绘不代表真实策略命中。'}
  ]);
}
document.querySelector('.symbol-pill').title='当前标的行情资料';
document.querySelector('.symbol-pill').addEventListener('click',showChartIdentity);
document.querySelector('.currency').addEventListener('click',showChartIdentity);
document.querySelector('.bottom-axis .adjustment')?.addEventListener('click',showChartIdentity);
document.querySelectorAll('button').forEach(button=>{
  if(button.textContent.trim()==='ADJ')button.addEventListener('click',showChartIdentity);
});
document.querySelector('.round-button').title='多图对照';
document.querySelector('.round-button').addEventListener('click',()=>document.querySelector('#openChartLayout').click());
document.querySelector('.layout-name').addEventListener('click',()=>document.querySelector('#openChartLayout').click());
document.querySelector('.avatar').title='本机图表工作区';
document.querySelector('.avatar').addEventListener('click',()=>chartControlMenu('本机图表工作区',[
  {label:'标绘、指标、视口和收藏栏保存到本机；切换或关闭先等待最后一次保存。'},
  {label:'提醒仅检查运行期间新增的正式收盘行情；仓位工具仅作分析测算。'},
  {label:'撤销 Ctrl+Z · 重做 Ctrl+Shift+Z · 重置 Alt+R · 快照 Ctrl+Shift+S'}
]));
