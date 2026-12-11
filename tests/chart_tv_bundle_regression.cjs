/* Exercise the chart's real event dispatch and viewport helpers without WebView2. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../docs/prototypes/tv-workspace/prototype-interactions.js'), 'utf8');
function extract(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0, name);
  return source.slice(start, source.indexOf('\n}', start) + 2);
}

const history = Array.from({length:300}, (_, i) => ({
  date:new Date(Date.UTC(2025, 0, i + 1)).toISOString().slice(0, 10),
  open:19, high:23, low:17, close:20,
}));
const handlers = new Map();
const documentListeners = new Map();
const frames = new Map();
const styles = new Map();
const classes = new Set();
const elements = new Map();
const modalClasses = {contains: name => classes.has(name)};
function element(id) {
  if (!elements.has(id)) elements.set(id, {classList:modalClasses,style:{},dataset:{}});
  return elements.get(id);
}
const canvas = {
  _view:{width:860,right:60,height:500,bottom:60,left:0,top:0,plotWidth:800,plotHeight:440,
    begin:0,end:240,candleWidth:4,y:price=>300-price*10,xGlobal:i=>(i+.5)*4},
  classList:{toggle(){}}, setPointerCapture(){},
  addEventListener:(key, callback)=>handlers.set(key, callback),
};
const context = vm.createContext({
  canvas, bars:history.slice(), replayIndex:299, replayActive:false, activeTimeframeUnit:'daily',
  DEFAULT_RIGHT_MARGIN_BARS:12, RIGHT_MARGIN_BARS:12, DEFAULT_VISIBLE_BARS:204,
  viewCount:60, viewOffset:40, priceZoom:1, priceCenterOffset:0,
  seriesRefreshPending:false, activeDrawingTool:null, cursorMode:'cross', magnetEnabled:true,
  gesture:null, rulerMeasurement:null, draftAnchor:null, closingWorkspace:false, panInertiaEnabled:true,
  PAN_MIN_SPEED:.25, PAN_FRICTION:.006, panAnimation:null, chartBoot:{},
  requestAnimationFrame(callback) {const id=frames.size+1; frames.set(id, callback); return id;},
  cancelAnimationFrame:id=>frames.delete(id),
  chartCoordinates:{dateAt:(rows,i)=>rows[i].date},
  document:{
    addEventListener(type, callback, options) {
      if (!documentListeners.has(type)) documentListeners.set(type, []);
      documentListeners.get(type).push({callback, capture:options === true || Boolean(options?.capture)});
    },
    querySelector:sel=>sel==='dialog[open]'||sel==='.chart-context-menu.show'?null:element(sel),
    querySelectorAll:()=>[],
  },
  window:{addEventListener:(key, callback)=>handlers.set(key, callback)},
  chartPrice:price=>String(price), updateReadout(){},
  crosshair:{style:{setProperty:(key, value)=>styles.set(key,value)},classList:{toggle(){},remove(){}}},
  panLimits:()=>({min:0,max:240}), saveViewState(){}, flushWorkspaceRender(){}, scheduleWorkspaceRender(){},
  renderWorkspace(){}, showToast(text){context.toast=text;}, closeWorkspaceModal(){classes.clear();},
  startTool(tool){context.activeDrawingTool=tool;},
  eventPoint:event=>({x:event.clientX,y:event.clientY,index:25,value:20}),
  hitRegion:()=>null, hitObject:()=>null,
  datePickerGeneration:1, goToDateModal:element('#goToDateModal'), goToDateInput:element('#goToDateInput'),
  goToDateStatus:element('#goToDateStatus'), confirmGoToDate:element('#confirmGoToDate'),
  replayCutoffDate:null, goToTimeInput:element('#goToTimeInput'),
});
element('#undoAction').click=()=>{context.undos=(context.undos||0)+1;};
for (const id of ['#redoAction', '#openAlert', '#snapshot', '#quickDelete']) {
  element(id).click = () => { context.lastAction = id; };
}
context.panChart = delta => { context.panDelta = delta; };
context.finishPath = () => false;
context.hideZoomSelection = () => {};
context.exitDrawingMode = () => { context.exitedDrawing = true; };
context.setChartCursor = () => {};
context.objectSettingsSnapshot = null;
context.selectedId = null;
context.loadOlderHistoryNearEdge=async target=>{
  if (!target) return;
  const at=history.findIndex(row=>row===context.bars[0]);
  const earlier=history.slice(Math.max(0,at-70),at);
  context.bars.unshift(...earlier);
  context.replayIndex=context.bars.length-1;
};
const gestureStart=source.indexOf("canvas.addEventListener('pointerdown', event => {");
const gestureEnd=source.indexOf('\nfunction canAlertAtDrawing(',gestureStart);
assert.ok(gestureStart >= 0 && gestureEnd > gestureStart, 'production canvas event listeners');
const keyStart=source.indexOf('const drawingToolShortcuts');
const keyEnd=source.indexOf('\nfunction fitFavoriteToolbar()', keyStart);
vm.runInContext([
  ...['clamp','panViewFromGesture','startPanInertia','resetChartView','updateCrosshair'].map(extract),
  'async '+extract('jumpToChartDate'),
  source.slice(gestureStart,gestureEnd),source.slice(keyStart,keyEnd),
].join('\n'),context);

function pointer(type,x,y,timeStamp,target=canvas,pointerId=1){
  let prevented=false, stopped=false;
  const event={button:0,clientX:x,clientY:y,pointerId,timeStamp,target,
    preventDefault(){prevented=true;},stopPropagation(){stopped=true;}};
  const listeners=documentListeners.get(type) || [];
  for(const l of listeners) if(l.capture) l.callback(event);
  if(!stopped && target===canvas) handlers.get(type)(event);
  if(!stopped) for(const l of listeners) if(!l.capture) l.callback(event);
  return [prevented,stopped];
}
function drainFrames(){
  for(let t=116;t<1000 && frames.size;t+=16){
    const [id,callback]=frames.entries().next().value;
    frames.delete(id);
    callback(t);
  }
  assert.equal(context.panAnimation,null);
}
function keyboard(key, options={}){
  let prevented=false;
  handlers.get('keydown')({key,target:{matches:()=>false},preventDefault(){prevented=true;},...options});
  return prevented;
}
(async()=>{
  // A WebView2 floating palette can be the final target despite the canvas requesting capture.
  const overlay=element('#favoriteTools');
  const fibDrag=()=>({mode:'object-handle',original:{type:'path',fibTimeKind:'fibTimeZone'},fibPointerId:7,
    objectId:'pane-drawing',startX:200,startY:220,moved:false});
  for(const type of ['pointermove','pointerup','pointercancel']) {
    assert.ok(documentListeners.get(type)?.some(l=>l.capture), type+' must capture before the overlay');
  }
  context.gesture=fibDrag();
  assert.deepEqual(pointer('pointercancel',200,220,0,overlay,8),[false,false]);
  assert.equal(context.gesture.objectId,'pane-drawing'); // another pointer must not cancel
  assert.deepEqual(pointer('pointermove',201,220,1,overlay,7),[true,true]);
  context.selectObject=id=>{context.picked=id;};
  assert.deepEqual(pointer('pointerup',201,220,2,overlay,7),[true,true]);
  assert.equal(context.picked,'pane-drawing');
  delete context.selectObject;
  assert.equal(context.gesture,null);
  context.gesture=fibDrag();
  assert.deepEqual(pointer('pointercancel',200,220,3,overlay,7),[true,true]);
  assert.equal(context.gesture,null);
  context.gesture={...fibDrag(),original:{type:'path'}};
  assert.deepEqual(pointer('pointercancel',200,220,4,overlay,7),[false,false]);
  assert.equal(context.gesture.original.type,'path'); // a matching ID alone is insufficient
  context.gesture={mode:'pan',startOffset:40,startPriceCenterOffset:0};
  assert.deepEqual(pointer('pointercancel',200,220,4,overlay,7),[false,false]);
  assert.equal(context.gesture.mode,'pan'); // an unrelated chart pan is not forwarded
  context.gesture=fibDrag();
  assert.deepEqual(pointer('pointercancel',200,220,5,canvas,7),[false,false]);
  assert.equal(context.gesture,null); // native canvas handler, not the document fallback

  // Fast release slides, while a slow or disabled release leaves drag behavior intact.
  function drag(enabled,lastTime,releaseDelay=2){
    context.viewOffset=40;
    context.panInertiaEnabled=enabled;
    pointer('pointerdown',200,220,0);
    pointer('pointermove',220,220,20);
    pointer('pointermove',250,220,lastTime);
    const offset=context.viewOffset;
    pointer('pointerup',250,220,lastTime+releaseDelay);
    drainFrames();
    return [offset,context.viewOffset];
  }
  const fast=drag(true,35), slow=drag(true,170), off=drag(false,35), held=drag(true,35,80);
  assert.ok(fast[1]>fast[0]);
  assert.deepEqual(slow,[fast[0],fast[0]]);
  assert.deepEqual(off,[fast[0],fast[0]]);
  assert.deepEqual(held,[fast[0],fast[0]]);
  console.log('G6 fast / slow / off / held',fast,slow,off,held);

  // Only crosshair output snaps. Quotes remain byte-for-byte identical.
  const row=context.bars[25], original=JSON.stringify(row);
  const closePoint={x:102,y:73,index:25,value:22.7};
  context.updateCrosshair(closePoint);
  assert.equal(element('#crossPrice').textContent,'23');
  assert.equal(styles.get('--cy'),'70px');
  context.updateCrosshair({...closePoint,y:82,value:21.8});
  assert.equal(element('#crossPrice').textContent,'21.8');
  context.magnetEnabled=false;
  context.updateCrosshair(closePoint);
  assert.equal(element('#crossPrice').textContent,'22.7');
  assert.equal(JSON.stringify(row), original);
  console.log('G7 close / distant / off, price data unchanged');

  context.bars=history.slice(190);
  context.replayIndex=context.bars.length-1;
  classes.add('show');
  context.goToDateInput.value='2025-02-30';
  await context.jumpToChartDate();
  assert.equal(context.goToDateStatus.textContent,'请输入有效日期');
  context.goToDateInput.value=history[55].date;
  await context.jumpToChartDate();
  assert.equal(context.toast,`已跳转至 ${history[55].date} 附近`);
  assert.equal(context.replayActive,false);
  const begin=context.replayIndex+1-context.viewCount-context.viewOffset;
  assert.equal(context.bars[begin+Math.floor(context.viewCount/2)].date,history[55].date);
  console.log('G11 invalid date and paged jump',context.toast);

  classes.add('show');
  context.replayActive=true;
  context.replayIndex=25;
  context.goToDateInput.value=history.at(-1).date;
  await context.jumpToChartDate();
  assert.equal(context.goToDateStatus.textContent,'该时间晚于当前可见行情');
  assert.equal(context.replayIndex,25);
  for (const unit of ['weekly','monthly']) {
    context.activeTimeframeUnit=unit;
    context.replayCutoffDate=history[23].date;
    context.goToDateInput.value=history[24].date;
    await context.jumpToChartDate();
    assert.equal(context.goToDateStatus.textContent,'该时间晚于当前可见行情');
    assert.equal(context.replayIndex,25);
  }
  context.activeTimeframeUnit='daily';
  context.replayActive=false;
  classes.clear();

  classes.add('show');
  context.activeTimeframeUnit='m1';
  context.bars = ['09:31','09:32','09:33'].map(time => ({date:`2025-01-02 ${time}`}));
  context.replayIndex=2;
  context.goToDateInput.value='2025-01-02';
  context.goToTimeInput.value='09:32';
  await context.jumpToChartDate();
  assert.equal(context.toast,'已跳转至 2025-01-02 09:32 附近');
  context.activeTimeframeUnit='daily';

  context.bars=history.slice();
  context.replayIndex=context.bars.length-1;
  context.resetChartView();
  pointer('pointerdown',798,220,0);
  pointer('pointermove',758,220,25);
  pointer('pointerup',758,220,26);
  assert.equal(context.RIGHT_MARGIN_BARS,22);
  assert.ok(keyboard('r',{altKey:true}));
  assert.equal(context.RIGHT_MARGIN_BARS,12);
  assert.match(context.toast,/右侧留白已恢复默认/);
  console.log('G8 drag and Alt+R reset, 12 → 22 → 12');

  for(const [key,tool] of Object.entries({t:'trend',h:'ray',f:'fib',r:'rectangle'})){
    assert.ok(keyboard(key));
    assert.equal(context.activeDrawingTool,tool);
  }
  for (const [key,tool] of Object.entries({t:'trend',h:'horizontal',v:'vertical',j:'ray',f:'fib'})) {
    assert.ok(keyboard(key, {altKey:true}));
    assert.equal(context.activeDrawingTool,tool);
  }
  assert.ok(keyboard('r',{altKey:true,shiftKey:true}));
  assert.equal(context.activeDrawingTool,'rectangle');
  assert.ok(keyboard('z',{ctrlKey:true}));
  assert.equal(context.undos,1);
  for(const opts of [{target:{matches:()=>true}}, {target:{matches:()=>false,isContentEditable:true}},
    {ctrlKey:true},{metaKey:true},{shiftKey:true},{isComposing:true},{repeat:true}]){
    assert.equal(keyboard('t',opts),false);
    assert.equal(context.activeDrawingTool,'rectangle');
  }
  for (const [key, options, action] of [
    ['y', {ctrlKey:true}, '#redoAction'],
    ['a', {altKey:true}, '#openAlert'],
    ['s', {ctrlKey:true,shiftKey:true}, '#snapshot'],
    ['Delete', {}, '#quickDelete'],
  ]) {
    context.selectedId = 'drawing';
    assert.ok(keyboard(key, options));
    assert.equal(context.lastAction, action);
  }
  context.chartBoot.workspace = true;
  context.window.pywebview = {api:{request_workspace_shortcut: async name => {context.shortcut=name;}}};
  assert.ok(keyboard('k', {ctrlKey:true}));
  assert.equal(context.shortcut, 'search');
  assert.ok(keyboard('ArrowLeft'));
  assert.equal(context.panDelta, 1);
  keyboard('Escape');
  assert.equal(context.activeDrawingTool, null);
  assert.equal(context.exitedDrawing, true);
  console.log('G12 single keys, existing shortcuts, editing and modifier guards');
})().catch(error=>{console.error(error);process.exitCode=1;});
