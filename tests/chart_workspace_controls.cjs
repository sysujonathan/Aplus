/* Execute the actual workspace adapter with a minimal DOM boundary. */
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const elements=new Map();
function element(id) {
  if(!elements.has(id))elements.set(id,{style:{setProperty(){}},classList:{add(){},remove(){},toggle(){}},
    listeners:{},children:[],setAttribute(){},append(...children){this.children.push(...children);},
    replaceChildren(){this.children=[];},
    addEventListener(key,fn){this.listeners[key]=fn;},click(){this.clicked=true;}});
  return elements.get(id);
}
const frame=[{date:'2026-10-29',close:10},{date:'2026-10-30',close:11}];
const object={id:'own',type:'trend',a:{date:frame[0].date,index:0,value:10},b:{date:frame[1].date,index:1,value:11}};
const context=vm.createContext({console,structuredClone,window:{confirm:()=>true},
  crypto:{randomUUID:()=> 'copy'},document:{body:element('body'),createElement:()=>element('new'+elements.size),
    querySelector:element,getElementById:element,querySelectorAll:()=>[]},
  chartBoot:{workspace:{layout:'l1',pane:'0',defaultScope:'pane'},identity:'same-source-price-basis',source:'csv',adjustment:'不复权',
    series:{daily:frame,weekly:frame,m5:frame},symbol:'600000'},
  userObjects:[structuredClone(object)],selectedId:'own',undoStack:[],redoStack:[],
  objectAtSelection(){return context.userObjects.find(o=>o.id===context.selectedId);},
  rememberObjects(){context.undoStack.push(structuredClone(context.userObjects));},
  savePrototypeState(){context.window.aplusWorkspaceBeforeSave();},updateObjectTree(){},renderWorkspace(){},
  toolNames:{trend:'趋势线',channel:'通道'},startTool(value){context.lastTool=value;},
  closingWorkspace:false,replayActive:false,activeDrawingTool:null,activeTimeframeUnit:'daily',
  magnetEnabled:true,drawingsVisible:true,indicatorSettings:{lock_drawings:false},
  bars:structuredClone(frame),viewOffset:0,viewCount:2,priceZoom:2,priceCenterOffset:.3,bridgeSaveFailed:false,bridgeRevision:0,
  canvas:Object.assign(element('canvas'),{_view:null}),crosshair:element('crosshair'),
  chartPrice:String,switchProductionTimeframe(period){
    if(!context.chartBoot.series[period])return false;context.activeTimeframeUnit=period;return true;
  },chartCoordinates:{indexForDate:(bars,date)=>bars.findIndex(b=>b.date===date),projectObject(){}},
});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/workspace-controls.js'),'utf8'),context);
const api=context.window;
assert.equal(context.userObjects[0].shareScope.kind,'global','legacy scope is preserved');
assert.equal(api.aplusWorkspaceCommand({kind:'tool',value:'channel'}),true);
assert.equal(context.lastTool,'channel');
for(const mode of ['dot','arrow','highlight','eraser']){
  assert.equal(api.aplusWorkspaceCommand({kind:'tool',value:'cursor-'+mode}),true);
  assert.equal(context.lastTool,'cursor-'+mode,'the native rail reaches the active renderer');
  context.cursorMode=mode;context.activeDrawingTool=null;
  assert.equal(api.aplusWorkspaceState().tool,'cursor-'+mode,'the rail receives the actual cursor state');
}
context.cursorMode='cross';
assert.equal(api.aplusWorkspaceCommand({kind:'tool',value:'unknown'}),false);
assert.equal(api.aplusWorkspaceCommand({kind:'tool',value:'smile'}),false,'a picker that did not open must not report success');
api.aplusWorkspaceSaveStarted();
assert.equal(api.aplusWorkspaceState().dirty,true);
assert.equal(api.aplusWorkspaceCommand({kind:'sync',value:{timeframe:'weekly'}}),false);
assert.equal(api.aplusWorkspaceDrawings([],1),false,'remote changes cannot discard an in-flight local edit');
api.aplusWorkspaceSaveFinished();
assert.equal(api.aplusWorkspaceCommand({kind:'sync',value:{timeframe:'m5'}}),true);
assert.equal(context.activeTimeframeUnit,'m5');
assert.equal(api.aplusWorkspaceCommand({kind:'sync',value:{timeframe:'m60'}}),false,'no fabricated hourly candles');
context.activeTimeframeUnit='daily';
context.canvas._view={xGlobal:i=>i,y:price=>price,top:0};
const crosshairValue={crosshair:{date:frame[0].date,price:11,
  identity:context.chartBoot.identity,basis:'不复权'}};
assert.equal(api.aplusWorkspaceCommand({kind:'sync',value:crosshairValue}),true);
assert.equal(element('#crossPrice').textContent,'11');
for (const [axisPrice, expected] of [
  [price=>((price/10-1)*100).toFixed(2)+'%','10.00%'],
  [price=>(price/10*100).toFixed(2),'110.00'],
]) {
  context.canvas._view.axisPrice=axisPrice;
  assert.equal(api.aplusWorkspaceCommand({kind:'sync',value:crosshairValue}),true);
  assert.equal(element('#crossPrice').textContent,expected);
}
context.activeTimeframeUnit='m5';
const picker=element('#selectedObject').children[0];
picker.value='pane';picker.listeners.change();
assert.equal(context.userObjects.length,2);
assert.equal(context.userObjects[0].shareScope.kind,'global','narrowing never destroys the shared original');
assert.equal(context.userObjects[1].shareScope.kind,'pane');
assert.equal(context.userObjects[1].id,'copy');
context.undoStack=[structuredClone(context.userObjects)];
const remote=[...structuredClone(context.userObjects),{...object,id:'peer'}];
assert.equal(api.aplusWorkspaceDrawings(remote,7),true);
assert.ok(context.undoStack[0].some(o=>o.id==='peer'),'local undo retains peer work');
assert.equal(context.bridgeRevision,7);
const minutes = ['10:13','10:14','10:15','10:16'].map((time,index) =>
  ({date:`2026-10-30 ${time}`,close:[10,11,12,18][index]}));
const compare = (symbol, bars) => api.aplusWorkspaceCommand({kind:'compare', value:{
  symbol, minuteSource:'腾讯分钟行情', minuteAdjustment:'不复权', series:{m5:bars},
}});
assert.equal(compare('510300',minutes.slice(1).map((row,index)=>({...row,close:[100,108,101][index]}))),true);
assert.equal(compare('512800',minutes.slice(1,3).map((row,index)=>({...row,close:[200,202][index]}))),true);
const comparison = api.aplusComparisonPane(minutes,12,420);
assert.equal(comparison.lines.length,3);
for (const line of comparison.lines) {
  assert.equal(line.points[0].index,1);
  assert.equal(line.points[0].pct,0);
  assert.equal(line.points.at(-1).index,2);
}
const live = (payload) => api.aplusWorkspaceCommand({kind:'compareLive',value:{
  symbol:'512800',unit:'m5',...payload,
}});
assert.equal(live({asof:minutes[3].date,rows:[{...minutes[3],close:206}]}),true);
assert.equal(context.window.aplusComparisonPane(minutes,12,420).lines[2].points.at(-1).index,3);
assert.equal(live({asof:minutes[2].date,rows:[{...minutes[2],close:1000}]}),true);
assert.ok(Math.abs(api.aplusComparisonPane(minutes,12,420).lines[2].points[1].pct-1)<1e-9);
assert.equal(live({unavailable:true}),true);
assert.equal(api.aplusComparisonPane(minutes,12,420).lines[2].points.at(-1).index,3);
const legend=element('.chart-wrap').children.find(child=>child.className==='comparison-legend');
const chooseMode = (index, mode) => {
  const picker = legend.children[index].children[1];
  picker.value = mode;
  picker.onchange();
};
chooseMode(1,'price');
const axes=api.aplusComparisonScales(minutes,640);
assert.equal(axes.length,1);
assert.equal(axes[0].symbol,'512800');
assert.deepEqual(Array.from(axes[0].points,point=>point.price),[200,202,206]);
assert.equal(api.aplusComparisonPane(minutes,12,420,axes,70).lines.length,2);
assert.equal(api.aplusComparisonScales(minutes,240).length,0);
assert.equal(api.aplusComparisonScales(minutes,280,61).length,1);
assert.equal(api.aplusComparisonScales(minutes,280,88).length,0,'wide shared axis reserves room for the chart');
assert.equal(live({asof:minutes[3].date,rows:[{...minutes[3],close:207}]}),true);
assert.equal(api.aplusComparisonScales(minutes,640)[0].points.at(-1).price,207);
chooseMode(0,'shared');
const shared = api.aplusSharedComparison(minutes);
assert.equal(shared.base,11);
assert.equal(shared.lines.length,2);
assert.equal(shared.lines[1].points[0].pct,0);
assert.ok(Math.abs(shared.lines[1].points.at(-1).pct-1)<1e-9);
assert.equal(api.aplusComparisonPane(minutes,12,420,axes,70,shared),null);
assert.equal(legend.children[0].children[0].textContent,'510300 1.00%');
const source = fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/prototype-interactions.js'),'utf8');
const axisStart = source.indexOf('function relativePriceAxis(');
vm.runInContext(source.slice(axisStart,source.indexOf('\n}',axisStart)+2),context);
const indexed = context.relativePriceAxis('index100',shared.base);
assert.equal(indexed.formatPrice(shared.base),'100.00');
assert.equal(api.aplusComparisonPane(minutes,12,420,api.aplusComparisonScales(minutes,640),70,shared,indexed.formatReturn),null);
assert.equal(legend.children[0].children[0].textContent,'510300 101.00');
assert.equal(legend.children[1].children[0].textContent,'512800 · 207');
assert.equal(api.aplusSharedComparison(minutes.slice(2)).base,12,'panning rebases at the new first visible common timestamp');
assert.equal(api.aplusSharedComparison(minutes.slice(3)),null,'one common close cannot qualify for an overlay');
api.aplusUpdateComparisonAxis(true);
assert.equal(context.priceZoom,1);
assert.equal(context.priceCenterOffset,0);
context.priceZoom=3;
api.aplusUpdateComparisonAxis(false);
assert.equal(context.priceZoom,2);
assert.equal(context.priceCenterOffset,.3);
context.replayActive=true;
assert.equal(api.aplusComparisonPane(minutes,12,420),null);
assert.equal(api.aplusComparisonScales(minutes,640).length,0);
assert.equal(api.aplusSharedComparison(minutes),null);
assert.equal(api.aplusWorkspaceCommand({kind:'sync',value:{timeframe:'daily'}}),false);
assert.equal(api.aplusWorkspaceCommand({kind:'compare',value:{source:'other',adjustment:'不复权',series:{}}}),false);
async function historicalComparisons() {
  context.replayActive=false;context.linkedReplayCutoff=null;context.replayCutoffDate=null;
  context.chartBoot.identity='history-fixture';
  api.aplusComparisonColumns(); // discard the previous pane's symbols
  const t=minutes.map(row=>row.date), history={version:1,dataset:'immutable',older:{}};
  context.chartBoot.series.m5=minutes;
  const value={symbol:'verified',source:'csv',adjustment:'不复权',minuteSource:'腾讯分钟行情',minuteAdjustment:'不复权',
    history,series:{m5:[{date:t[0],close:4,confirmedAt:t[0]},{date:t[2],close:6,confirmedAt:t[2]},
      {date:t[3],close:7,confirmedAt:t[3]}],weekly:[
      {date:'2026-10-02',close:12,confirmedAt:'2026-09-30 15:00'},{date:'2026-10-09',close:99}]}};
  const prices=()=>api.aplusComparisonColumns()[0]?.closes;
  assert.equal(api.aplusWorkspaceCommand({kind:'compare',value}),true);
  assert.equal(api.aplusWorkspaceCommand({kind:'compareLive',value:{symbol:'verified',unit:'m5',
    asof:t[3],rows:[{date:t[0],close:4000},{date:t[1],close:5000}]}}),true);
  assert.equal(prices().get(t[0]),4000);
  context.replayActive=true;context.replayCutoffDate=t[2];
  assert.deepEqual(Array.from(prices(), ([date, price])=>[date,price]),[[t[0],4],[t[2],6]],'no live update, missing time, or future price');
  context.linkedReplayCutoff=t[0].replace(' ','T');
  assert.deepEqual(Array.from(prices(), ([date, price])=>[date,price]),[[t[0],4]],'leader clock wins and rewinding invalidates cached values');
  context.activeTimeframeUnit='weekly';context.linkedReplayCutoff='2026-09-30 14:59';
  assert.equal(prices().size,0,'holiday-adjusted weekly bar is not available before real market close');
  context.linkedReplayCutoff='2026-09-30 15:00';
  assert.deepEqual(Array.from(prices(), ([date, price])=>[date,price]),[['2026-10-02',12]]);
  context.linkedReplayCutoff='2026-10-30';assert.equal(prices().has('2026-10-09'),false,'partial archived tail never becomes historical');
  context.chartBoot.source='foreign';assert.equal(prices(),null);
  context.chartBoot.source='csv';context.activeTimeframeUnit='m5';
  context.replayActive=false;context.linkedReplayCutoff=null;
  assert.equal(prices().get(t[0]),4000,'leaving replay restores live view');
  // An in-flight page must not populate a new identity's chart.
  let resolve;api.pywebview={api:{read_comparison_history:()=>new Promise(done=>{resolve=done;})}};
  const paged={...value,history:{...history,older:{m5:{first:t[0],before:t[3]}}}};
  api.aplusWorkspaceCommand({kind:'compare',value:paged});
  const inFlight=api.aplusLoadComparisonHistory(true);
  assert.equal(typeof resolve,'function');
  context.chartBoot.identity='another-symbol';assert.equal(api.aplusComparisonColumns().length,0);
  resolve({rows:[{date:t[1],close:5,confirmedAt:t[1]}],before:t[0]});await inFlight;
  assert.equal(api.aplusComparisonColumns().length,0);
}
historicalComparisons().then(()=>console.log(JSON.stringify({ok:true,scopeCopy:true,pendingPreserved:true,
  peerUndoPreserved:true,confirmedHistory:true,stalePageDiscarded:true}))).catch(error=>{console.error(error);process.exitCode=1;});
