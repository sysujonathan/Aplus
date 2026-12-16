/* Real renderer checks: channel geometry, tool settings, price range, blind EMA. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/prototype-interactions.js'),'utf8');
const paletteContext=vm.createContext({window:{addEventListener(){}},document:{addEventListener(){}}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-palette.js'),'utf8'),paletteContext);
for(const hex of ['#ffffff','#000000','#ff0000','#00ff00','#0000ff','#abcdef','#123456']){
  const {h,s,v}=paletteContext.chartHsvFromHex(hex);
  assert.equal(paletteContext.chartHexFromHsv(h,s,v),hex,'custom color editor must round-trip arbitrary saved colors');
}
assert.equal(paletteContext.chartHexFromHsv(360,1,1),'#ff0000');
assert.equal(paletteContext.chartHexFromHsv(120,0,.5),'#808080');
function extract(name){const start=source.indexOf(`function ${name}(`);assert.ok(start>=0,name);return source.slice(start,source.indexOf('\n}',start)+2);}
let queuedFrame=null,paintModes=[];
const frameContext=vm.createContext({workspaceRenderFrame:null,workspaceRenderMode:null,
  requestAnimationFrame:callback=>{queuedFrame=callback;return 7;},renderWorkspace:mode=>paintModes.push(mode)});
vm.runInContext(extract('scheduleWorkspaceRender'),frameContext);
frameContext.scheduleWorkspaceRender('overlay');frameContext.scheduleWorkspaceRender('overlay');frameContext.scheduleWorkspaceRender('all');
assert.equal(typeof queuedFrame,'function');assert.equal(frameContext.workspaceRenderFrame,7);
queuedFrame();assert.deepEqual(paintModes,['all'],'many pointer events must collapse into one strongest frame');
let current=[],paths=[],labels=[],handles=[],rectangles=[];
const ctx=new Proxy({
  beginPath(){current=[];},moveTo(x,y){current.push([x,y]);},lineTo(x,y){current.push([x,y]);},
  stroke(){paths.push({points:structuredClone(current),color:ctx.strokeStyle,width:ctx.lineWidth,alpha:ctx.globalAlpha});},
  strokeRect(...args){rectangles.push(args);},
  fillText(text){labels.push(text);},measureText(text){return {width:String(text).length*6};},
},{get(target,key){return key in target?target[key]:(()=>{});}});
const elements=new Map();
function element(key){if(!elements.has(key))elements.set(key,{style:{},classList:{toggle(){}},textContent:''});return elements.get(key);}
const view={left:0,width:100,right:0,top:0,bottom:0,height:100,y:v=>v,xGlobal:i=>i};
const context=vm.createContext({structuredClone,console,window:{},ctx,testView:view,selectedId:null,hitRegions:[],rulerMeasurement:null,
  onePointTools:new Set(['ray','up','down','text']),canvas:{_view:view},
  registerRect(){},registerSegment(){},registerHandle:(id,handle,x,y)=>handles.push({handle,x,y}),
  indicatorSettings:{ema_length:2,ema_source:'close'},ema:[],activeTimeframeUnit:'daily',
  replayIndex:2,replayActive:false,replayCutoffDate:null,chartBoot:{production:false,priceStep:.01},
  bars:[{date:'2026-10-12',open:39,high:41,low:38,close:40},
    {date:'2026-10-13',open:40,high:42,low:39,close:41},
    {date:'2026-10-14',open:41,high:10000,low:40,close:9999}],
});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-indicators.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-position.js'),'utf8'),context);
vm.runInContext(extract('saveViewState'),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/drawing-settings.js'),'utf8'),context);
const styles = context.window.AplusDrawingStyles;
for(const [object,expected] of [
  [{type:'trend'},{fontSize:14,vertical:'top',horizontal:'center'}],
  [{type:'ray'},{fontSize:12,vertical:'bottom',horizontal:'right'}],
  [{type:'rectangle'},{fontSize:14,vertical:'middle',horizontal:'center'}],
  [{type:'channel'},{fontSize:14,vertical:'top',horizontal:'left'}],
  [{type:'arrow',arrow_marker_version:1},{fontSize:16,vertical:'top',horizontal:'center'}],
])assert.deepEqual({...context.drawingTextDefaults(object)},expected,`${object.type} text defaults must match TV`);
// A uniform color is a one-time assignment, not a sticky override. Old saved
// overrides must keep their appearance until the trader edits a level.
const legacyFib={type:'fib',color:'#00bcd4',fibUseOneColor:true,fibSingleColor:'#f23645',fibSingleAlpha:.4,
  fibLevels:[{enabled:true,color:'#ffffff',alpha:1},{enabled:false,color:'#2962ff',alpha:.2}]};
const legacyBefore=JSON.stringify(legacyFib),editedFib=structuredClone(legacyFib);
context.materializeFibUniformColor(editedFib);
editedFib.fibLevels[0].color='#089981';editedFib.fibLevels[0].alpha=.7;
assert.equal(editedFib.fibUseOneColor,false);
assert.deepEqual(editedFib.fibLevels,[{enabled:true,color:'#089981',alpha:.7},{enabled:false,color:'#f23645',alpha:.4}]);
assert.equal(JSON.stringify(legacyFib),legacyBefore,'cancel restores the original document snapshot unchanged');
context.assignFibUniformColor(editedFib,'#ff9800');
assert.ok(editedFib.fibLevels.every(level=>level.color==='#ff9800'),'global color also updates disabled levels');
assert.deepEqual(editedFib.fibLevels.map(level=>level.alpha),[.7,.4],'color edits do not erase independently configured opacity');
context.assignFibUniformAlpha(editedFib,.25);
assert.ok(editedFib.fibLevels.every(level=>level.alpha===.25));
const reopenedFib=JSON.parse(JSON.stringify(editedFib));
reopenedFib.fibLevels[1].color='#ffffff';
assert.equal(reopenedFib.fibLevels[0].color,'#ff9800');
assert.equal(reopenedFib.fibUseOneColor,false,'reopening must not reactivate a uniform override');
context.window={};
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-coordinates.js'),'utf8'),context);
context.chartCoordinates=context.window.AplusChartCoordinates;
context.chartCoordinates.configure({daily:['2026-10-12','2026-10-13','2026-10-14','2026-10-15','2026-10-16']});
Object.assign(context,{magnetEnabled:true,canvas:{_view:{...view,begin:0,candleWidth:10,high:50,low:0,plotHeight:100},
  getBoundingClientRect:()=>({left:0,top:0})}});
vm.runInContext(['isManualPattern','patternTool','clamp','eventPoint','normalizeDrawingPrice','snapDrawingPoint'].map(extract).join('\n'),context);
const blank=context.eventPoint({clientX:45,clientY:50});
assert.equal(blank.index,4,'the mouse coordinate must retain the blank future position');
assert.equal(context.snapDrawingPoint(blank).index,4,'future placement cannot magnetize to the last real candle');
context.replayActive=true;context.replayIndex=0;
const hidden=context.snapDrawingPoint({index:1,value:40.42,y:41});
assert.equal(hidden.value,40.42,'hidden future OHLC cannot participate in magnetic snapping');
assert.equal(hidden.index,1);
context.replayActive=false;context.replayIndex=2;context.canvas._view=view;
vm.runInContext(extract('moveObjectFromOriginal'),context);
const originalMove={type:'trend',a:{date:'2026-10-12',index:0,value:40.123456},
  b:{date:'2026-10-13',index:1,value:41.123456}};
const moved=structuredClone(originalMove);
context.moveObjectFromOriginal(moved,originalMove,{index:0,value:40},{index:0,value:40.127},null);
assert.ok(Math.abs(moved.a.value-40.253456)<1e-10,'vertical movement uses whole ticks without rounding the original price');
assert.equal(moved.a.date,originalMove.a.date);
assert.equal(moved.b.date,originalMove.b.date);
assert.ok(Math.abs((moved.b.value-moved.a.value)-1)<1e-10,'whole-object movement preserves its structure');
// Each supported tool keeps every structural anchor when the whole drawing is
// moved; editing an endpoint must leave all other anchors and the source intact.
context.magnetEnabled=false;
for(const type of ['fib','long','ray','trend','short','rectangle','up','down','arrow','path','channel']){
  const one=['ray','up','down'].includes(type);
  const drawing={id:type,type,a:{date:'2026-10-12',index:0,value:40},
    b:{date:one?'2026-10-12':'2026-10-13',index:one?0:1,value:one?40:42}};
  if(type==='channel')drawing.c={date:'2026-10-12',index:0,value:43};
  if(type==='path')drawing.points=[drawing.a,{date:'2026-10-12',index:0,value:41},drawing.b];
  if(['long','short'].includes(type))drawing.stop=type==='long'?39:43;
  const before=JSON.stringify(drawing), shifted=structuredClone(drawing);
  context.moveObjectFromOriginal(shifted,drawing,{index:0,value:40},{index:1,value:40.25},null);
  for(const key of ['a','b','c'])if(drawing[key]){
    assert.equal(shifted[key].index,drawing[key].index+1,type);
    assert.equal(shifted[key].value,drawing[key].value+.25,type);
  }
  if(drawing.points)assert.deepEqual(shifted.points.map(p=>[p.index,p.value]),[[1,40.25],[1,41.25],[2,42.25]]);
  if(drawing.stop)assert.equal(shifted.stop,drawing.stop+.25,type);
  const edited=structuredClone(drawing);
  context.moveObjectFromOriginal(edited,drawing,{}, {index:2,value:44.25},'a');
  assert.equal(edited.a.date,'2026-10-14',type);assert.equal(edited.a.value,44.25,type);
  assert.deepEqual(edited.b,drawing.b,type);
  if(drawing.c){context.moveObjectFromOriginal(edited,drawing,{}, {index:2,value:45},'c');assert.equal(edited.c.value,45);assert.deepEqual(edited.b,drawing.b);}
  if(drawing.points){context.moveObjectFromOriginal(edited,drawing,{}, {index:2,value:45},'point:1');assert.equal(edited.points[1].value,45);assert.deepEqual(edited.points[0],drawing.points[0]);}
  if(drawing.stop){context.moveObjectFromOriginal(edited,drawing,{}, {index:2,value:38.5},'stop');assert.equal(edited.stop,38.5);assert.deepEqual(edited.b,drawing.b);}
  if(['long','short'].includes(type)){
    const right=structuredClone(drawing);
    context.moveObjectFromOriginal(right,drawing,{}, {index:2,value:44.25},'right');
    assert.equal(right.b.date,'2026-10-14');assert.equal(right.b.value,drawing.b.value);
    assert.deepEqual(right.a,drawing.a);assert.equal(right.stop,drawing.stop);
    const target=structuredClone(drawing);
    context.moveObjectFromOriginal(target,drawing,{}, {index:2,value:44.25},'target');
    assert.equal(target.b.value,44.25);assert.equal(target.b.date,drawing.b.date);
    assert.deepEqual(target.a,drawing.a);assert.equal(target.stop,drawing.stop);
  }
  if(type==='rectangle')for(const handle of ['rect-ab','rect-ba','rect-a-x','rect-b-x','rect-a-y','rect-b-y']){
    const corner=structuredClone(drawing);
    context.moveObjectFromOriginal(corner,drawing,{}, {index:2,value:44.25},handle);
    if(handle==='rect-ab'){
      assert.equal(corner.a.date,'2026-10-14');assert.equal(corner.a.value,40);
      assert.equal(corner.b.date,'2026-10-13');assert.equal(corner.b.value,44.25);
    }else if(handle==='rect-ba'){
      assert.equal(corner.b.date,'2026-10-14');assert.equal(corner.b.value,42);
      assert.equal(corner.a.date,'2026-10-12');assert.equal(corner.a.value,44.25);
    }else{
      const [,key,axis]=handle.split('-'),other=key==='a'?'b':'a';
      assert.deepEqual(corner[other],drawing[other]);
      assert.equal(corner[key].date,axis==='x'?'2026-10-14':drawing[key].date);
      assert.equal(corner[key].value,axis==='y'?44.25:drawing[key].value);
    }
  }
  assert.equal(JSON.stringify(drawing),before,`${type}: the gesture cannot mutate its undo snapshot`);
}
context.magnetEnabled=true;
// A hidden drawing (including one excluded by replay or timeframe) must not
// leave its quick-settings toolbar on the chart. Use the renderer's visibility
// predicate so the graphic and its editing controls share the same boundary.
Object.assign(context,{drawingsVisible:true,objectVisibleAtTimeframe:()=>true});
vm.runInContext(extract('drawingVisibleInWorkspace'),context);
const visibilityObject={createdAtDate:'2026-10-13',visible:true};
assert.equal(context.drawingVisibleInWorkspace(visibilityObject),true);
context.drawingsVisible=false;
assert.equal(context.drawingVisibleInWorkspace(visibilityObject),false);
context.drawingsVisible=true;
assert.equal(context.drawingVisibleInWorkspace({...visibilityObject,visible:false}),false);
context.objectVisibleAtTimeframe=()=>false;
assert.equal(context.drawingVisibleInWorkspace(visibilityObject),false);
context.objectVisibleAtTimeframe=()=>true;context.replayActive=true;context.replayCutoffDate='2026-10-12';
assert.equal(context.drawingVisibleInWorkspace(visibilityObject),false);
context.replayCutoffDate='2026-10-13';
assert.equal(context.drawingVisibleInWorkspace(visibilityObject),true);
context.replayActive=false;context.replayCutoffDate=null;
assert.match(extract('renderWorkspace'),/classList\.toggle\('visible', visibleObjects\.some/);
// TV opens quick settings beside the selected drawing and keeps them inside
// the chart. A later click on that object moves the unpinned bar near the click.
const selectionElements=new Map();
context.userObjects=[{id:'movable',type:'ray',color:'#fff',width:2}];
context.wrap={clientWidth:1000,clientHeight:600};
context.document={querySelector:key=>{if(!selectionElements.has(key))selectionElements.set(key,
  {style:{},classList:{add(){},remove(){}},textContent:''});return selectionElements.get(key);}};
context.updateObjectTree=()=>{};context.renderWorkspace=()=>{};
vm.runInContext(extract('selectObject'),context);
context.selectObject('movable',900,200);
const quickBar=selectionElements.get('#selectedObject');
assert.equal(Number.parseFloat(quickBar.style.left),648,'right-edge selections place controls on their left');
assert.equal(Number.parseFloat(quickBar.style.top),148,'quick controls open near the click');
const fixedToolbar=JSON.stringify(quickBar.style);
context.selectObject('movable',900,100);
assert.notEqual(JSON.stringify(quickBar.style),fixedToolbar);
assert.equal(Number.parseFloat(quickBar.style.top),48,'the toolbar follows a new selection click until manually dragged');
assert.match(source,/selectedToolbarMoved=true/);assert.match(source,/selectedDragHandle/);
// Blank-chart drag moves both axes from one immutable gesture snapshot.
const chartCanvasBeforeNavigation=context.canvas;
Object.assign(context,{viewOffset:0,priceCenterOffset:0,panLimits:()=>({min:-12,max:100}),
  canvas:{_view:{candleWidth:10}}});
vm.runInContext(extract('panViewFromGesture'),context);
context.panViewFromGesture({startOffset:5,startPriceCenterOffset:1,startPriceSpan:20,plotHeight:100},20,-10);
assert.equal(context.viewOffset,7);assert.equal(context.priceCenterOffset,-1);
context.panViewFromGesture({startOffset:5,startPriceCenterOffset:1,startPriceSpan:20,plotHeight:100,inverted:true},20,-10);
assert.equal(context.viewOffset,7);assert.equal(context.priceCenterOffset,3);
// Price-axis wheel zooms around its cursor without changing time density.
Object.assign(context,{priceZoom:1,priceCenterOffset:0,canvas:{_view:{low:0,high:100}},
  scheduleWorkspaceRender(){},scheduleViewStateSave(){},renderWorkspace(){},savePrototypeState(){}});
vm.runInContext(extract('zoomPriceAround'),context);
context.zoomPriceAround(.5,.25,true);
assert.equal(context.priceZoom,2);assert.equal(context.priceCenterOffset,12.5);
Object.assign(context,{priceZoom:1,priceCenterOffset:0,canvas:{_view:{low:0,high:100,inverted:true}}});
context.zoomPriceAround(.5,.25,true);
assert.equal(context.priceZoom,2);assert.equal(context.priceCenterOffset,-12.5);

const sessionRows = [
  {date:'2026-11-05 11:30:00'}, {date:'2026-11-05 13:05:00'},
  {date:'2026-11-06 09:35:00'}, {date:'2026-11-09 09:35:00'}
];
const sessionLines = [];
const scaleContext = vm.createContext({bars:sessionRows, activeTimeframeUnit:'m5', indicatorSettings:{session_breaks:true}});
vm.runInContext(extract('drawSessionBreaks'),scaleContext);
const sessionView = {rows:sessionRows.slice(1,3), begin:1, left:0, right:15, width:100,
  top:10, bottom:20, height:100, xGlobal:index=>10 + index * 10, candleWidth:10};
const sessionCtx = {save(){},restore(){},beginPath(){},stroke(){},setLineDash(){},
  moveTo(x,y){sessionLines.push([x,y]);},lineTo(x,y){sessionLines.push([x,y]);}};
scaleContext.drawSessionBreaks(sessionCtx,sessionView);
assert.deepEqual(sessionLines,[[25.5,10],[25.5,80]],'omit lunch and dates beyond the visible replay window');
scaleContext.activeTimeframeUnit='daily';
scaleContext.drawSessionBreaks(sessionCtx,sessionView);
assert.equal(sessionLines.length,2,'daily charts do not display intraday session dividers');
// Undo keeps the settings object identity stable for already-bound controls.
const indicatorSettingsBeforeRestore=context.indicatorSettings;
Object.assign(context,{indicatorSettings:{ema:true,magnet:true,temporary:1}});
vm.runInContext(extract('restoreIndicatorSettings'),context);
const settingsIdentity=context.indicatorSettings;
context.restoreIndicatorSettings({ema:false,magnet:false});
assert.equal(context.indicatorSettings,settingsIdentity);assert.deepEqual({...context.indicatorSettings},{ema:false,magnet:false});
context.canvas=chartCanvasBeforeNavigation;context.indicatorSettings=indicatorSettingsBeforeRestore;
const positionMetrics=context.AplusPositionMetrics.metrics;
const model={type:'long',a:{index:0,value:10},b:{index:3,value:14},stop:8,
  account_size:5000,risk_value:10,risk_unit:'percent',lot_size:1,leverage:1};
let result=positionMetrics(model,[{open:10,high:11,low:9,close:10.5}]);
assert.equal(result.quantity,250);assert.equal(result.ratio,2);assert.equal(result.targetAmount,6000);
assert.equal(result.stopAmount,4500);assert.equal(result.pnl,.5);
assert.equal(positionMetrics({...model,leverage:.1},[]).quantity,50);
assert.equal(positionMetrics({...model,lot_size:10},[]).quantity,25);
const short=positionMetrics({...model,type:'short',b:{index:3,value:6},stop:12},[]);
assert.equal(short.quantity,250);assert.equal(short.ratio,2);assert.equal(short.targetAmount,6000);
result=positionMetrics(model,[{high:11,low:9,close:10.5},{high:15,low:7,close:12}],0);
assert.equal(result.status,'open');assert.equal(result.pnl,.5,'future bars cannot change replay PnL');
assert.equal(positionMetrics(model,[{high:15,low:7,close:12}]).status,'ambiguous');
const indicators=context.AplusChartIndicators;
assert.equal(indicators.source({open:8,high:14,low:6,close:12},'hl2'),10);
assert.equal(indicators.source({open:8,high:14,low:6,close:12},'hlc3'),32/3);
assert.equal(indicators.source({open:8,high:14,low:6,close:12},'ohlc4'),10);
assert.deepEqual(Array.from(indicators.average([10,20,30],3)),[10,15,22.5]);
const smoothRows=[{volume:1},{volume:2},{volume:3},{volume:4}];
assert.deepEqual(Array.from(indicators.smooth([10,20,30,40],smoothRows,'sma',3).values),[null,null,20,30]);
assert.deepEqual(Array.from(indicators.smooth([10,20,30,40],smoothRows,'rma',3).values),[null,null,20,80/3]);
assert.equal(indicators.smooth([10,20,30,40],smoothRows,'wma',3).values[2],140/6);
assert.equal(indicators.smooth([10,20,30,40],smoothRows,'vwma',3).values[3],290/9);
const bands=indicators.smooth([10,20,30],smoothRows,'sma_bb',3,2);
assert.ok(Math.abs(bands.upper[2]-(20+2*Math.sqrt(200/3)))<1e-12);
assert.ok(Math.abs(bands.lower[2]-(20-2*Math.sqrt(200/3)))<1e-12);
// Higher-timeframe EMA may appear only when its period is known, never on Monday
// using a Friday price. A developing value uses only the exposed daily prefix.
const mtfDaily=['2026-01-05','2026-01-06','2026-01-07','2026-01-08','2026-01-09','2026-01-12'].map((date,n)=>
  ({date,open:(n+1)*10,high:(n+1)*10+1,low:(n+1)*10-1,close:(n+1)*10,volume:100}));
const mtfWeekly=indicators.aggregate(mtfDaily,'weekly');
const mtfValues=indicators.average(mtfWeekly.map(row=>row.close),2);
const mtfCloses={weekly:{'2026-01-09':'2026-01-09','2026-01-16':'2026-01-16'}};
const mtfClosed=indicators.mergeTimeframe(mtfValues,mtfWeekly,mtfDaily,'weekly','daily',mtfCloses,'2026-01-12',true);
assert.deepEqual(Array.from(mtfClosed),[null,null,null,null,50,null]);
const mtfForming=indicators.mergeTimeframe(mtfValues,mtfWeekly,mtfDaily,'weekly','daily',mtfCloses,'2026-01-12',false);
assert.ok(Math.abs(mtfForming[5]-170/3)<1e-12);
const prefix=mtfDaily.slice(0,3),prefixWeekly=indicators.aggregate(prefix,'weekly');
const blindMtf=indicators.mergeTimeframe(indicators.average(prefixWeekly.map(row=>row.close),2),prefixWeekly,prefix,
  'weekly','daily',mtfCloses,'2026-01-07',false);
assert.deepEqual(Array.from(blindMtf),[null,null,30]);
vm.runInContext(['dashPattern','drawUserObject','drawSelectionHandles','arrowMarkerPoints','drawArrowHead','calculateEma','clamp','visibleWindow','objectVisibleAtTimeframe','timeAxisTicks','registerPolygon','fibLevelPrice','anchoredVwapPoints'].map(extract).join('\n'),context);
const vwapBars = [10,20,15,30,40].map((close,index) =>
  ({high:close+1,low:close-1,close,volume:[1,9,0,NaN,10][index]}));
const anchored = context.anchoredVwapPoints(vwapBars,0,vwapBars.length);
assert.deepEqual(Array.from(anchored,point=>point.value),[10,19,19]);
assert.ok(Math.abs(anchored[1].deviation-3)<1e-12);
assert.equal(context.anchoredVwapPoints(vwapBars,1,2)[0].value,20);
assert.equal(context.anchoredVwapPoints(vwapBars,-1,5).length,0);
assert.equal(context.anchoredVwapPoints([{high:16,low:4,close:7,volume:1}],0,1)[0].value,9);
const renderedVwap = [];
const anchoredContext = vm.createContext({bars:vwapBars, replayIndex:1, registerRect(){}, registerSegment(){}});
vm.runInContext(['anchoredVwapPoints','drawAnchoredVwap','drawVwapLines','drawingVwapBands','autoVwapOptions',
  'autoVwapAnchor'].map(extract).join('\n'),anchoredContext);
anchoredContext.drawAnchoredVwap({
  beginPath(){}, stroke(){}, moveTo(x,y){renderedVwap.push([x,y]);}, lineTo(x,y){renderedVwap.push([x,y]);},
},{begin:0,end:5,xGlobal:i=>i,y:value=>value},{id:'avwap',a:{index:0}},false);
assert.deepEqual(renderedVwap,[[0,10],[1,19]],'blind replay hides every sample after the exposed candle');
const calendarBars=[
  {date:'2026-10-30',high:100,low:4,volume:7},
  {date:'2026-11-02',high:20,low:3,volume:9},
  {date:'2026-11-03',high:35,low:8,volume:1},
  {date:'2026-11-04',high:50,low:2,volume:20},
];
assert.equal(anchoredContext.autoVwapAnchor(calendarBars,2,{anchor:'auto'},'daily'),1);
assert.equal(anchoredContext.autoVwapAnchor(calendarBars.slice(1),1,{anchor:'month'},'daily'),-1,
  'require evidence for the actual start of a truncated period');
assert.equal(anchoredContext.autoVwapAnchor(calendarBars,2,{anchor:'highestHigh',length:2},'daily'),2);
assert.equal(anchoredContext.autoVwapAnchor(calendarBars,2,{anchor:'lowestLow',length:2},'daily'),1);
assert.equal(anchoredContext.autoVwapAnchor(calendarBars,2,{anchor:'highestVolume',length:2},'daily'),1);
assert.equal(anchoredContext.autoVwapAnchor(calendarBars,2,{anchor:'highestVolume',length:4},'daily'),-1);
const oneSession = [{date:'2026-11-03 09:35'},{date:'2026-11-03 09:40'},{date:'2026-11-03 13:05'}];
assert.equal(anchoredContext.autoVwapAnchor(oneSession,2,{anchor:'auto'},'m5'),0);
assert.equal(anchoredContext.autoVwapAnchor(oneSession.slice(1),1,{anchor:'session'},'m5'),-1);
const sourceBar={open:12,high:13,low:8,close:9,volume:1};
assert.equal(anchoredContext.anchoredVwapPoints([sourceBar],0,1,'close')[0].value,9);
assert.equal(anchoredContext.anchoredVwapPoints([sourceBar],0,1,'ohlc4')[0].value,10.5);
assert.deepEqual(Array.from(anchoredContext.drawingVwapBands({vwapBand:true,vwapMultiplier:1.5})),[1.5,0,0]);
const custom = anchoredContext.autoVwapOptions({anchor:'year',enabled:false,offset:-4,bands:[.5,2,3]});
assert.equal(custom.enabled,false);
assert.deepEqual(Array.from(custom.bands),[.5,2,3]);
assert.equal(custom.offset,-4);
assert.ok(Math.abs(context.fibLevelPrice({a:{value:16},b:{value:81},fibLog:true,fibReverse:true},
  {value:.25}) - 54) < 1e-9);
const extensionAnchors={a:{value:10}, b:{value:15}, c:{value:12}, fibExtension:true};
assert.equal(context.fibLevelPrice(extensionAnchors,{value:1}),17);
assert.equal(context.fibLevelPrice({...extensionAnchors,fibReverse:true},{value:1}),7);
assert.ok(Math.abs(context.fibLevelPrice({...extensionAnchors,fibLog:true},{value:1})-18)<1e-9);
context.channel={id:'channel',type:'channel',a:{index:0,value:10},b:{index:10,value:20},c:{index:5,value:22},color:'#fff',width:2,fill:false};
vm.runInContext('drawUserObject(ctx,testView,channel)',context);
assert.deepEqual(paths.slice(0,3).map(p=>p.points),[[[0,10],[10,20]],[[0,13.5],[10,23.5]],[[0,17],[10,27]]]);
paths=[];context.channel.c.value=25;context.selectedId='channel';
handles=[];
vm.runInContext('drawUserObject(ctx,testView,channel)',context);
assert.deepEqual(paths[2].points,[[0,20],[10,30]]);
assert.equal(handles.length,6,'parallel channel exposes four corners and two width handles');
assert.ok(handles.some(h=>h.handle==='channel-mid-1'&&h.x===5&&h.y===25));
assert.ok(handles.some(h=>h.handle==='channel-mid-0'&&h.x===5&&h.y===15));
// Weekly/monthly projection may collapse two original dates. Never manufacture
// an extended slope or modify canonical anchors just to make it drawable.
context.collapsedChannel=structuredClone(context.channel);
context.collapsedChannel.id='collapsed';context.collapsedChannel.a.date='2026-10-20';
context.collapsedChannel.b={index:0,value:20,date:'2026-10-22'};
context.collapsedChannel.extendLeft=true;context.collapsedChannel.extendRight=true;
const collapsedBefore=JSON.stringify(context.collapsedChannel);
paths=[];handles=[];context.selectedId='collapsed';
vm.runInContext('drawUserObject(ctx,testView,collapsedChannel)',context);
assert.deepEqual(paths.filter(p=>p.points.length).map(p=>p.points),[[[0,10],[0,20]]]);
assert.equal(handles.length,2);assert.equal(JSON.stringify(context.collapsedChannel),collapsedBefore);
context.selectedId='channel';
const originalChannel={type:'channel',a:{index:0,value:10},b:{index:2,value:20},c:{index:0,value:15}};
for(const [handle,value,expected] of [['channel-mid-0',17,3],['channel-mid-1',18,3]]){
  const edited=structuredClone(originalChannel);
  context.moveObjectFromOriginal(edited,originalChannel,{}, {index:1,value,y:value},handle);
  assert.equal(context.channelGeometry(edited).delta,expected,'middle handles change only separation');
  assert.equal(edited.b.value-edited.a.value,10,'width edits preserve the angle');
}
for(const handle of ['a','b','channel-a','channel-b']){
  const edited=structuredClone(originalChannel);
  context.moveObjectFromOriginal(edited,originalChannel,{}, {index:1,value:18,y:18},handle);
  assert.equal(context.channelGeometry(edited).delta,5,'corner edits preserve parallel separation');
}
assert.deepEqual(originalChannel.a,{index:0,value:10},'editing must not mutate the undo snapshot');
const screen={...view,y:value=>100-value};
for(const reversed of [false,true]){
  const channel=structuredClone(originalChannel);if(reversed)channel.c.value=5;
  const label=context.drawingTextLayout(screen,{...channel,textVertical:'top',textAlign:'left'});
  assert.ok(label.py<Math.min(screen.y(channel.a.value),screen.y(channel.c.value)),
    'top text follows the visually upper boundary, regardless of third-point direction');
  assert.ok(Math.abs(label.angle-Math.atan2(-10,2))<1e-10);
}
const textTrace=[];
const textCtx=new Proxy({save(){},restore(){},translate:(...p)=>textTrace.push(['translate',...p]),
  rotate:a=>textTrace.push(['rotate',a]),measureText:()=>({width:50}),fillText:(...p)=>textTrace.push(['text',...p])},
  {get:(o,k)=>o[k]||(()=>{})});
context.drawAttachedText(textCtx,screen,{id:'text-line',type:'trend',a:{index:0,value:10},b:{index:2,value:20},text:'沿线文本'});
assert.ok(textTrace.some(([kind,angle])=>kind==='rotate'&&Math.abs(angle-Math.atan2(-10,2))<1e-10),
  'attached text is rotated in the real renderer, not just repositioned');
for(const type of ['up','down']){
  paths=[];context.selectedId=null;
  context.drawUserObject(ctx,view,{id:type,type,a:{index:10,value:20},color:'#fff',size:28});
  assert.deepEqual(paths[0].points[0],[10,20],'marker tip is its stored anchor');
  const label=context.drawingTextLayout(view,{type,a:{index:10,value:20},size:28});
  assert.ok(type==='up'?label.py>45:label.py< -5,'marker text stays beyond its tail');
}
const bigArrowLabel=context.drawingTextLayout(view,{type:'arrow',arrow_marker_version:1,a:{index:10,value:20},b:{index:30,value:20}});
assert.ok(bigArrowLabel.px<10,'big-arrow text is outside its starting point');
for(const type of ['long','short']){
  paths=[];context.selectedId=null;context.replayIndex=1;
  context.drawUserObject(ctx,view,{id:type,type,a:{index:0,value:40},b:{index:2,value:50},stop:30,color:'#fff',alwaysShowStats:false});
  assert.ok(paths.some(p=>JSON.stringify(p.points)===JSON.stringify([[0,40],[1,41]])),
    'position direction ends at the latest covered close, respecting the replay prefix');
  assert.ok(!paths.some(p=>p.points.some(([x,y])=>y===9999)),'hidden future close must never enter the position arrow');
}
context.replayIndex=2;
const measureRects=[],measureLines=[];
const measureCtx=new Proxy({save(){},restore(){},fillRect:(...r)=>measureRects.push(r),strokeRect(){},setLineDash(){},
  beginPath(){},moveTo:(...p)=>measureLines.push(p),lineTo:(...p)=>measureLines.push(p),stroke(){},
  measureText:()=>({width:80}),fillText(){}},{get:(o,k)=>o[k]||(()=>{})});
context.drawRulerMeasurement(measureCtx,{...view,top:0,bottom:0}, {index:10,value:20},{index:40,value:60});
assert.deepEqual(measureRects[0],[10,20,30,40],'ruler fills the measured rectangle');
assert.ok(measureLines.some(p=>p[0]===10&&p[1]===40)&&measureLines.some(p=>p[0]===25&&p[1]===20),
  'ruler has both horizontal and vertical measurement axes');
handles=[];
context.drawSelectionHandles(ctx,{id:'rect-handles',type:'rectangle'},10,20,30,40);
assert.equal(handles.length,8,'rectangle must expose four corners and four edge controls');
handles=[];
context.drawSelectionHandles(ctx,{id:'risk-handles',type:'long',stop:5},10,20,30,40);
assert.deepEqual(handles.map(h=>h.handle),['a','right','target','stop']);
assert.deepEqual(handles.find(h=>h.handle==='right'),{handle:'right',x:30,y:20});
assert.deepEqual(handles.find(h=>h.handle==='target'),{handle:'target',x:10,y:40});
context.selectedId=null;
context.pathDrawing={id:'path',type:'path',a:{index:0,value:10},b:{index:10,value:15},
  points:[{index:0,value:10},{index:5,value:20},{index:10,value:15}],color:'#fff'};
paths=[];vm.runInContext('drawUserObject(ctx,testView,pathDrawing)',context);
assert.equal(paths.length,1,'legacy polylines cannot silently gain an arrow');
context.pathDrawing.path_version=1;
paths=[];vm.runInContext('drawUserObject(ctx,testView,pathDrawing)',context);
assert.equal(paths.length,2,'new Path drawings end in an arrow');
assert.deepEqual(paths[1].points[0],[10,15]);
context.pathDrawing.startStyle='arrow';context.pathDrawing.endStyle='none';
paths=[];vm.runInContext('drawUserObject(ctx,testView,pathDrawing)',context);
assert.equal(paths.length,2);assert.deepEqual(paths[1].points[0],[0,10]);
const pathFinish=vm.createContext({structuredClone,Math,Date,activeDrawingTool:'path',
  activeTimeframeUnit:'daily',chartBoot:{adjustment:'不复权'},
  draftPoints:[{index:0,value:10},{index:1,value:11}],draftCursor:{index:2,value:999},
  bars:[{date:'2026-10-12'},{date:'2026-10-13'}],replayActive:false,replayIndex:1,
  userObjects:[],drawingTemplates:{path:{closed:true,fill:true}},
  rememberObjects(){},savePrototypeState(){},updateObjectTree(){},selectObject(){},
  exitDrawingMode(){},showToast(){},renderWorkspace(){},snapDrawingPoint:p=>p});
vm.runInContext(extract('finishPath'),pathFinish);
assert.equal(pathFinish.finishPath(),true,'Escape completes the placed path vertices');
assert.equal(pathFinish.userObjects[0].points.length,2,'Escape cannot add the unplaced hover point');
assert.equal(pathFinish.userObjects[0].endStyle,'arrow');
assert.equal(pathFinish.userObjects[0].fill,undefined,'a legacy polygon template cannot turn new Path drawings into polygons');
assert.equal(pathFinish.userObjects[0].closed,undefined);
// TV risk tools are placed with one click, with independent right/target/stop
// handles afterwards. New marker arrows differ from saved legacy line arrows.
const creation=vm.createContext({structuredClone,Math,Date,activeDrawingTool:null,
  draftAnchor:null,draftCursor:null,draftPoints:[],pendingDrawingText:null,
  onePointTools:new Set(['ray','up','down','text']),
  bars:[{date:'2026-10-12'}],replayActive:false,replayIndex:0,activeTimeframeUnit:'daily',
  chartBoot:{priceStep:.01},chartCoordinates:{bounds:()=>({min:0,max:100})},
  canvas:{_view:{high:30,low:10,plotHeight:400,candleWidth:5}},
  userObjects:[],drawingTemplates:{arrow:{arrow_marker_version:0}},
  rememberObjects(){},savePrototypeState(){},updateObjectTree(){},selectObject(){},
  exitDrawingMode(){this.activeDrawingTool=null;},showToast(){},renderWorkspace(){},
  toolNames:{long:'多头仓位',short:'空头仓位',arrow:'箭头标记',up:'向上箭头',down:'向下箭头'},
  snapDrawingPoint:p=>structuredClone(p)});
vm.runInContext(['isManualPattern','patternTool','clamp','normalizeDrawingPrice','placeDrawing'].map(extract).join('\n'),creation);
for(const type of ['long','short','up','down']){
  creation.activeDrawingTool=type;creation.draftAnchor=null;
  const before=creation.userObjects.length;
  creation.placeDrawing({index:8,value:20});
  assert.equal(creation.userObjects.length,before+1,`${type} needs only one click`);
  const object=creation.userObjects.at(-1);
  if(['long','short'].includes(type)){
    assert.equal(object.b.index,38);
    assert.equal(Math.abs(object.b.value-object.a.value),Math.abs(object.stop-object.a.value));
    assert.equal(type==='long'?object.b.value>20:object.b.value<20,true);
  }else assert.equal(object.fontSize,14);
}
creation.activeDrawingTool='arrow';creation.draftAnchor=null;
const beforeMarker=creation.userObjects.length;
creation.placeDrawing({index:4,value:19});assert.equal(creation.userObjects.length,beforeMarker);
creation.placeDrawing({index:12,value:23});
assert.equal(creation.userObjects.at(-1).arrow_marker_version,1);
assert.equal(creation.userObjects.at(-1).fontSize,16);
assert.equal(creation.userObjects.at(-1).color,'#f23645');
creation.canvas._view.plotHeight=428; // pixel distance is not an exact tick
creation.activeDrawingTool='long';creation.draftAnchor=null;creation.placeDrawing({index:8,value:5.21});
const tickRisk=creation.userObjects.at(-1);
assert.equal(Math.round((tickRisk.b.value-5.21)*100),Math.round((5.21-tickRisk.stop)*100));
const beforeInvalid=creation.userObjects.length;
creation.activeDrawingTool='short';creation.draftAnchor=null;creation.placeDrawing({index:8,value:.01});
assert.equal(creation.userObjects.length,beforeInvalid,'an impossible positive-price risk box cannot be persisted');
const markerPolygon=context.arrowMarkerPoints(0,0,200,0);
assert.equal(markerPolygon.length,6);assert.deepEqual(Array.from(markerPolygon[0]),[0,0]);
assert.deepEqual(Array.from(markerPolygon[3]),[200,0]);
assert.ok(markerPolygon.some(point=>point[1]>20)&&markerPolygon.some(point=>point[1]<-20));
assert.ok(context.arrowMarkerPoints(10,10,10,10).flat().every(Number.isFinite));
// Bulk removal protects locked analysis by default; explicit inclusion is a
// persisted preference, and the whole mutation keeps one undo snapshot.
const removalHistory=[];
const removal=vm.createContext({structuredClone,window:{},userObjects:[{id:'free'},{id:'locked',locked:true}],
  indicatorSettings:{ema:true,lock_drawings:false},selectedId:'free',
  document:{querySelector:()=>({classList:{remove(){}}})},
  rememberObjects(){removalHistory.push(structuredClone(removal.userObjects));},
  savePrototypeState(){},updateObjectTree(){},renderWorkspace(){}});
vm.runInContext(extract('removeChartObjects'),removal);
removal.removeChartObjects('drawings');
assert.deepEqual(removal.userObjects.map(o=>o.id),['locked']);assert.equal(removal.indicatorSettings.ema,true);
assert.equal(removalHistory[0].length,2);
removal.indicatorSettings.remove_locked=true;removal.removeChartObjects('all');
assert.equal(removal.userObjects.length,0);assert.equal(removal.indicatorSettings.ema,false);
removal.userObjects=[{id:'free'}];removal.indicatorSettings={ema:true,lock_drawings:true};
removal.removeChartObjects('all');assert.equal(removal.userObjects.length,1);
assert.equal(removal.indicatorSettings.ema,false);
// Rectangle extension is independent of the direction in which its anchors
// were drawn. Fill, border and midpoint use the same geometric boundaries.
context.selectedId=null;
for(const [extendLeft,extendRight,left,right] of [[false,false,20,80],[true,false,0,80],[false,true,20,100],[true,true,0,100]]){
  context.extendedRectangle={id:'extended',type:'rectangle',a:{index:80,value:20},b:{index:20,value:40},
    color:'#fff',alpha:.8,fill:false,showMiddle:true,middleAlpha:.25,extendLeft,extendRight};
  rectangles=[];paths=[];
  vm.runInContext('drawUserObject(ctx,testView,extendedRectangle)',context);
  assert.deepEqual(rectangles,[[left,20,right-left,20]]);
  assert.deepEqual(paths.at(-1).points,[[left,30],[right,30]]);
  assert.equal(paths.at(-1).alpha,.2,'rectangle midpoint combines its own and border opacity');
  assert.equal(context.extendedRectangle.a.index,80,'extension must not rewrite canonical anchors');
}
context.channel.showMiddle=false;context.selectedId=null;paths=[];
vm.runInContext('drawUserObject(ctx,testView,channel)',context);assert.equal(paths.length,2);
context.channel.channelLevels=[{value:-.25,enabled:true,color:'#ff9800',width:3,dash:'dashed',alpha:.3},
  {value:0,enabled:true},{value:.25,enabled:false},{value:1,enabled:true},{value:1.25,enabled:true}];
paths=[];vm.runInContext('drawUserObject(ctx,testView,channel)',context);
assert.deepEqual(paths.map(p=>p.points),[[[0,7.5],[10,17.5]],[[0,10],[10,20]],[[0,20],[10,30]],[[0,22.5],[10,32.5]]]);
assert.equal(paths[0].color,'#ff9800');
assert.equal(paths[0].width,3);assert.equal(paths[0].alpha,.3,'a channel level uses its own opacity');
assert.equal(paths[1].width,2);assert.equal(paths[1].alpha,1,'editing one level does not change its neighbor');
vm.runInContext(extract('registerPolygon'),context);
context.channel.fill=true;context.hitRegions=[];
vm.runInContext('drawUserObject(ctx,testView,channel)',context);
assert.ok(context.hitRegions.some(region=>region.id==='channel'&&region.hit(5,20)), 'the shaded channel interior must select its own drawing');
assert.ok(!context.hitRegions.some(region=>region.hit(5,5)));
context.position={id:'position',type:'long',a:{index:0,value:10},b:{index:10,value:14},stop:8,risk_budget:1000,color:'#fff'};
vm.runInContext('drawUserObject(ctx,testView,position)',context);
assert.ok(labels.some(s=>s.includes('2.00'))&&labels.some(s=>s.includes('500')));
assert.ok(labels.some(s=>s.includes('非交易建议')));
context.ensureFibSettings=object=>object;
context.fib={id:'fib-text',type:'fib',a:{index:0,value:10},b:{index:10,value:14},color:'#4caf50',
  fibText:false,fibLevels:[{value:0,enabled:true,color:'#4caf50'},{value:.5,enabled:true,color:'#4caf50',text:'支撑区'},{value:1,enabled:true,color:'#4caf50'}]};
labels=[];vm.runInContext('drawUserObject(ctx,testView,fib)',context);
assert.ok(labels.some(text=>text.includes('0.5')&&text.includes('12.00')),'level/price labels are independent from custom text visibility');
assert.ok(!labels.includes('支撑区'));
context.fib.fibText=true;labels=[];vm.runInContext('drawUserObject(ctx,testView,fib)',context);
assert.ok(labels.includes('支撑区'));
{
  const plot = {...view, width: 400, right: 50, plotHeight: 90};
  function priceLine(horizontal, vertical, start, end, y = 40) {
    const points = [];
    let label;
    const pen = {lineWidth: 4, beginPath() {}, save() {}, restore() {}, stroke() {},
      moveTo(x) {points.push(x);}, lineTo(x) {points.push(x);},
      measureText() {return {width: 80};},
      fillText(text, x, y) {label = {x, y, baseline: this.textBaseline};}};
    context.drawFibPriceLine(pen, plot, {fibLabelHorizontal: horizontal, fibLabelVertical: vertical,
      fibFontSize: 16}, '0.5 (31.17)', start, end, y);
    return {points, label};
  }
  const short = priceLine('left', 'middle', 200, 220);
  assert.ok(short.label.x + 80 < 200);
  assert.deepEqual(short.points, [200, 220]);
  assert.ok(priceLine('right', 'middle', 200, 220).label.x > 220);
  const center = priceLine('center', 'middle', 40, 300);
  assert.ok(center.points[1] < center.label.x && center.points[2] > center.label.x + 80);
  for (const side of ['left', 'center', 'right']) {
    const edge = priceLine(side, 'middle', 0, 350, 5);
    assert.ok(edge.label.x >= 0 && edge.label.x + 80 <= 350);
    if (side !== 'center') assert.ok(edge.label.y > 5 && edge.label.baseline === 'top');
  }
  assert.ok(priceLine('center', 'top', 20, 220).label.y < 40);
  assert.ok(priceLine('right', 'bottom', 20, 220).label.y > 40);
}
assert.equal(vm.runInContext("objectVisibleAtTimeframe({type:'trend',visibility:{daily:false}})",context),false);
assert.equal(vm.runInContext("objectVisibleAtTimeframe({type:'fib',fibVisibility:{days:{enabled:true,min:2,max:7}}})",context),false);
assert.equal(vm.runInContext("objectVisibleAtTimeframe({type:'fib',fibVisibility:{days:{enabled:true,min:1,max:7}}})",context),true);
Object.assign(context,{wrap:{getBoundingClientRect:()=>({width:1000,height:600})},window:{devicePixelRatio:1},
  document:{querySelector:element},css:()=> '#0b0b0b',viewCount:2,viewOffset:0,replayIndex:1,replayActive:true,
  priceZoom:1,priceCenterOffset:0,RIGHT_MARGIN_BARS:12,userObjects:[],drawingsVisible:true,draftAnchor:null,
  chartBoot:{production:true},chartAlerts:[],xFor:(i,left,width)=>left+(i+.5)*width,
  drawStrategyEvidence(){},drawReplayBoundary(){},drawLastPrice(){},priceTag(){},
});
context.canvas.getContext=()=>ctx;
context.baseCanvas={width:0,height:0,getContext:()=>ctx};
Object.assign(context.indicatorSettings,{ema:true,ema_daily:true,ema_width:1.5,ema_color:'#ff9800',ema_offset:-1});
context.indicatorSettings.extra_emas=[{length:60,color:'#bda0ff'}];
context.extraEmaSeries=[];
vm.runInContext(['sizeCanvas','drawHoldingLevels','volumePaneFor','formatBarVolume','storedAlertPeriod','drawVolumePane',
  'drawCloseSeries','logPriceBounds','priceScaleCoordinates','relativePriceAxis','sharedComparisonScaleMode',
  'drawSessionBreaks','renderWorkspace'].map(extract).join('\n'),context);paths=[];
vm.runInContext('calculateEma();renderWorkspace()',context);
assert.equal(context.extraEmaSeries[0].values.length,2,'extra EMA uses only the replay-visible prefix');
assert.equal(paths.find(path=>path.color==='#bda0ff').points.length,2);
assert.equal(vm.runInContext('sizeCanvas({width:100,height:50},100,50,1)',context),false,
  'an unchanged backing store must not be reset');
let baseClears=0,overlayClears=0;
const layerContext=counter=>new Proxy({
  clearRect(){counter();},measureText:text=>({width:String(text).length*6}),
},{get(target,key){return key in target?target[key]:(()=>{});},set(target,key,value){target[key]=value;return true;}});
const baseLayer=layerContext(()=>baseClears++),overlayLayer=layerContext(()=>overlayClears++);
context.baseCanvas.getContext=()=>baseLayer;context.canvas.getContext=()=>overlayLayer;
vm.runInContext("renderWorkspace('all')",context);
assert.equal(baseClears,1);assert.equal(overlayClears,1);
vm.runInContext("renderWorkspace('overlay')",context);
assert.equal(baseClears,1,'selection and drawing edits cannot repaint the candle layer');
assert.equal(overlayClears,2,'overlay edits repaint only the transparent drawing layer');
context.baseCanvas.getContext=()=>ctx;context.canvas.getContext=()=>ctx;
assert.ok(context.canvas._view.high<50,'production scale must not use prototype or future prices');
assert.ok(context.canvas._view.low>35,'production scale must follow this symbol');
const averagePath=paths.find(p=>p.color==='#ff9800');
assert.equal(averagePath.points.length,1,'negative offset cannot reveal the next future EMA');
assert.equal(element('.ema-value').textContent,'—');
assert.ok(Number.parseFloat(element('#chartNavControls').style.bottom)-8>=context.canvas._view.bottom,
  'navigation including its animation must not cover the time-axis drag area');
context.wrap.getBoundingClientRect=()=>({width:1000,height:240});
vm.runInContext('renderWorkspace()',context);
assert.ok(Number.parseFloat(element('#chartNavControls').style.bottom)-8>=context.canvas._view.bottom,
  'compact grid slots must also keep navigation clear of the time axis');
context.wrap.getBoundingClientRect=()=>({width:1000,height:600});
vm.runInContext('renderWorkspace()',context);
context.indicatorSettings.chart_type='line';paths=[];
vm.runInContext('renderWorkspace()',context);
const closeLine=paths.find(p=>p.color==='#2962ff');
assert.equal(closeLine.points.length,2,'line view must show only the two exposed closes');
assert.ok(closeLine.points.every(point=>point[1]>=context.canvas._view.top),
  'a hidden future close cannot enter the displayed line');
context.indicatorSettings.chart_type='area';
context.indicatorSettings.price_scale='log';
context.indicatorSettings.volume=true;
context.hoverPoint=null;
ctx.createLinearGradient=()=>({addColorStop(){}});
for (const row of context.bars) row.volume=100;
paths=[];
vm.runInContext('renderWorkspace()',context);
const logView=context.canvas._view;
assert.ok(logView.logarithmic && logView.volumePane);
assert.ok(Math.abs(logView.priceAtY(logView.y(context.bars[0].close))-context.bars[0].close)<1e-10);
assert.equal(paths.find(p=>p.color==='#2962ff').points.length,2);
assert.equal(logView.volumePane.max,100);
context.window.aplusSharedComparison = () => ({base:10, low:-40, high:40, lines:[]});
vm.runInContext('renderWorkspace()',context);
const percentageView=context.canvas._view;
assert.equal(percentageView.logarithmic,false);
assert.equal(percentageView.axisPrice(11),'10.00%');
assert.ok(percentageView.low<6 && percentageView.high>14);
assert.ok(Math.abs(percentageView.priceAtY(percentageView.y(11))-11)<1e-10);
delete context.window.aplusSharedComparison;
vm.runInContext('renderWorkspace()',context);
assert.equal(context.canvas._view.logarithmic,true);
context.indicatorSettings.chart_type='candles';
context.indicatorSettings.price_scale='linear';
context.indicatorSettings.volume=false;
// Use the production bindings and renderer with a synthetic daily setup.
{
  const html=fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/index.html'),'utf8');
  assert.match(html,/<button[^>]+id="strategyVisibility"[^>]+role="switch"[^>]*>.*策略标注<\/button><span class="session">D/);
  const nodes=new Map();
  const control=selector=>{
    if(!nodes.has(selector))nodes.set(selector,{
      attrs:{},style:{},classList:{toggle(){},remove(){}},handlers:{},
      addEventListener(type,handler){this.handlers[type]=handler;},
      setAttribute(name,value){this.attrs[name]=value;},
    });
    return nodes.get(selector);
  };
  const toggle=control('#strategyVisibility'),eye=control('[data-hide-scope="strategy"]');
  const tree=control('.object-tree'),checkbox=control('strategy tree checkbox');
  eye.dataset={hideScope:'strategy'};
  tree.querySelectorAll=selector=>selector==='[data-layer]'
    ? [{dataset:{layer:'strategy_visible'},querySelector:()=>checkbox}] : [];
  const ui={querySelector:control,querySelectorAll:()=>[eye],addEventListener(){}};
  const layerCalls=[];
  const visibility=vm.createContext({
    ...context,document:ui,indicatorSettings:{...context.indicatorSettings,hide_scope:'drawings',strategy_visible:false},
    chartBoot:{production:true,timeframe:'daily',
      evidence:{bo_date:'2026-10-12',bo_high:41,h1_date:'2026-10-13',h1_high:42,
        h2_setup_date:'2026-10-13',gap_top:40,gap_floor:39,plan_kind:'gap-h2-next-session'},
      strategyEvidence:{planLevels:[{label:'Entry',value:41,color:'#abc',dash:[],availableDate:'2026-10-13'}]},
      holdingLevels:[{price:39,label:'持仓成本'}]},
    replayActive:false,replayIndex:1,viewCount:2,bars:context.bars.slice(0,2),
    chartAlerts:[{id:'alert',target:'price',timeframe:'daily',name:'提醒',value:40}],
    userObjects:[{id:'drawing',type:'trend',name:'绘图',createdAtIndex:0}],rememberObjects(){},savePrototypeState(){},
    drawUserObject(){layerCalls.push('drawing');},callout(_ctx,label){layerCalls.push(label);},
    priceTag(_ctx,_tag,_y,_color,_width,_right,subtitle){layerCalls.push(subtitle);},
  });
  visibility.canvas={getContext:()=>ctx};visibility.baseCanvas={getContext:()=>ctx};
  const firstBinding=source.indexOf("document.querySelector('#strategyVisibility').addEventListener");
  assert.ok(firstBinding>=0);
  const lastBinding=source.indexOf("document.addEventListener('click'",firstBinding);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/drawing-settings.js'),'utf8'),visibility);
  vm.runInContext(['isManualPattern','patternTool','drawStrategyEvidence','drawHoldingLevels','drawingVisibleInWorkspace','visibleWindow','renderWorkspace','toggleChartVisibility',
    'syncWorkspaceControls','updateObjectTree'].map(extract).join('\n')+'\n'+source.slice(firstBinding,lastBinding),visibility);
  function verifyControls(visible){
    assert.equal(toggle.attrs['aria-checked'],String(visible));
    assert.equal(eye.attrs['aria-pressed'],String(visible));
    assert.equal(/data-layer="strategy_visible"><input type="checkbox" checked/.test(tree.innerHTML),visible);
  }
  const evidenceLabels=['BO','H1','Gap Floor','Gap'];
  function verifyRender(visible){
    for(const label of evidenceLabels)assert.equal(layerCalls.includes(label),visible,label);
    assert.equal(rectangles.length>0,visible,'gap box');
    assert.equal(paths.some(path=>path.color==='#abc'),visible,'strategy plan line');
    assert.equal(layerCalls.includes('Entry'),visible,'strategy price tag');
    assert.ok(paths.some(path=>path.color==='#f5f5f5'),'candles remain');
    assert.ok(layerCalls.includes('drawing'));
  }
  function reset(){layerCalls.length=0;paths=[];labels=[];rectangles=[];}
  vm.runInContext('syncWorkspaceControls();updateObjectTree()',visibility);
  verifyControls(false);
  reset();toggle.handlers.click();verifyControls(true);verifyRender(true);
  assert.equal(visibility.indicatorSettings.hide_scope,'drawings');
  reset();eye.handlers.click();verifyControls(false);verifyRender(false);
  assert.equal(paths.filter(path=>path.color==='#ff9800').length,2,'EMA and alert lines remain');
  assert.ok(labels.some(label=>label.includes('提醒')),'alert remains');
  assert.ok(layerCalls.includes('持仓成本'),'holding price tag remains');
  reset();checkbox.handlers.change({target:{checked:true}});verifyControls(true);verifyRender(true);
  reset();toggle.handlers.click();verifyControls(false);
  for(const unit of ['weekly','monthly','daily','m1']){
    reset();visibility.activeTimeframeUnit=unit;visibility.renderWorkspace();verifyRender(false);
  }
  reset();toggle.handlers.click();verifyControls(true);verifyRender(false);
  reset();toggle.handlers.click();verifyControls(false);verifyRender(false);
  reset();toggle.handlers.click();verifyControls(true);verifyRender(false);
  visibility.activeTimeframeUnit='daily';
  visibility.replayActive=true;visibility.replayIndex=0;visibility.replayCutoffDate='2026-10-12';
  reset();visibility.renderWorkspace();verifyRender(false);
  visibility.replayIndex=1;visibility.replayCutoffDate='2026-10-13';
  reset();visibility.renderWorkspace();verifyRender(true);
  reset();toggle.handlers.click();verifyControls(false);verifyRender(false);
}
const axisContext=vm.createContext({Math,Number,String,viewCount:40,RIGHT_MARGIN_BARS:12,
  activeTimeframeUnit:'daily',bars:[],chartCoordinates:context.chartCoordinates});
axisContext.bars=Array.from({length:240},(_,i)=>({date:new Date(Date.UTC(2022,0,3+i)).toISOString().slice(0,10)}));
vm.runInContext(extract('timeAxisTicks'),axisContext);
const wideAxis={begin:0,candleWidth:24,width:1000,right:60,xGlobal:i=>(i+.5)*24};
const dayTicks=axisContext.timeAxisTicks(wideAxis);
assert.ok(dayTicks.some(tick=>/^\d{1,2}$/.test(tick.label)),'zoomed daily views must show day numbers');
axisContext.activeTimeframeUnit='weekly';axisContext.viewCount=204;
axisContext.bars=Array.from({length:240},(_,i)=>({date:new Date(Date.UTC(2022,0,3+i*7)).toISOString().slice(0,10)}));
const weeklyTicks=axisContext.timeAxisTicks({...wideAxis,candleWidth:4,xGlobal:i=>(i+.5)*4});
assert.ok(weeklyTicks.some(tick=>/^20\d{2}$/.test(tick.label)),'multi-year views need year labels');
assert.ok(weeklyTicks.every((tick,i)=>!i||tick.x-weeklyTicks[i-1].x>=60),'month labels cannot collide in weekly views');
axisContext.activeTimeframeUnit='monthly';
axisContext.bars=Array.from({length:240},(_,i)=>({date:new Date(Date.UTC(2010, i+1, 0)).toISOString().slice(0,10)}));
const monthTicks=axisContext.timeAxisTicks({...wideAxis,candleWidth:4,xGlobal:i=>(i+.5)*4});
assert.ok(monthTicks.every(tick=>/^20\d{2}$/.test(tick.label)),'compressed monthly views use readable year marks');
const objectDrawOrder=[],realDrawObject=context.drawUserObject;
context.drawUserObject=(_ctx,_view,object)=>objectDrawOrder.push(object.id);
context.userObjects=[{id:'chosen',type:'trend',a:{index:0,value:39},b:{index:1,value:41},createdAtIndex:0},
  {id:'cover',type:'rectangle',a:{index:0,value:39},b:{index:1,value:41},createdAtIndex:0}];
context.selectedId='chosen';vm.runInContext('renderWorkspace()',context);
assert.deepEqual(objectDrawOrder,['cover','chosen'],'selected structure handles must remain above overlapping drawings');
context.userObjects=[];context.selectedId=null;context.drawUserObject=realDrawObject;
// Cursor zoom includes the blank future margin in its coordinate equation.
context.bars=Array.from({length:300},(_,index)=>({date:new Date(Date.UTC(2025,0,index+1)).toISOString().slice(0,10),
  open:39,high:41,low:38,close:40,volume:100}));
Object.assign(context,{replayIndex:299,replayActive:false,viewCount:204,viewOffset:0,savePrototypeState(){}});
vm.runInContext('async '+extract('loadOlderHistoryNearEdge')+'\n'+['zoomAround','panChart','panLimits'].map(extract).join('\n'),context);
vm.runInContext('calculateEma();renderWorkspace()',context);
const candleBodies = [];
ctx.fillRect = (...args) => candleBodies.push(args);
for (const kind of ['linear', 'log']) {
  context.indicatorSettings.price_scale = kind;
  vm.runInContext('renderWorkspace()',context);
  const normal = context.canvas._view;
  context.indicatorSettings.inverted_scale = true;
  candleBodies.length = 0;
  vm.runInContext('renderWorkspace()',context);
  const inverted = context.canvas._view;
  assert.equal(inverted.logarithmic,kind==='log');
  assert.ok(inverted.y(41)>inverted.y(39),'higher prices move down');
  assert.ok(Math.abs(inverted.priceAtY(inverted.y(40.125))-40.125)<1e-10);
  assert.ok(Math.abs(inverted.y(41)+normal.y(41)-2*normal.top-normal.plotHeight)<1e-10);
  const barWidth = Math.max(1,inverted.candleWidth*.62);
  const firstBodyX = inverted.xGlobal(inverted.begin) - barWidth/2;
  assert.ok(candleBodies.some(([x,y,width,height]) => x===firstBodyX && y===inverted.y(39) &&
    width===barWidth && height===Math.max(2,inverted.y(40)-inverted.y(39))),
    'inversion must preserve both endpoints of the displayed candle body');
  context.indicatorSettings.inverted_scale = false;
}
delete ctx.fillRect;
context.indicatorSettings.price_scale = 'linear';
vm.runInContext('renderWorkspace()',context);
const relativeRows = context.bars;
context.bars = relativeRows.map((row,index)=>({...row,close:40+index/100,high:42+index/100}));
context.indicatorSettings.price_scale = 'percent';
vm.runInContext('renderWorkspace()',context);
let relativeView = context.canvas._view;
const firstPrice = relativeView.rows[0].close;
assert.equal(relativeView.axisPrice(firstPrice),'0.00%');
assert.equal(relativeView.axisPrice(firstPrice*.9),'-10.00%');
assert.ok(Math.abs(relativeView.priceAtY(relativeView.y(42))-42)<1e-10);
vm.runInContext('panChart(10)',context);
relativeView = context.canvas._view;
assert.notEqual(relativeView.rows[0].close,firstPrice);
assert.equal(relativeView.axisPrice(relativeView.rows[0].close),'0.00%');
context.indicatorSettings.price_scale = 'index100';
vm.runInContext('renderWorkspace()',context);
relativeView = context.canvas._view;
assert.equal(relativeView.axisPrice(relativeView.rows[0].close),'100.00');
assert.equal(relativeView.axisPrice(relativeView.rows[0].close*1.1),'110.00');
context.window.aplusSharedComparison = () => ({base:35, low:-5, high:25, lines:[]});
vm.runInContext('renderWorkspace()',context);
assert.equal(context.canvas._view.axisPrice(35),'100.00','shared comparison starts from the current relative mode');
const indexY = context.canvas._view.y(40);
context.indicatorSettings.comparison_scale = 'percent';
vm.runInContext('renderWorkspace()',context);
assert.equal(context.canvas._view.axisPrice(35),'0.00%','shared comparison uses the first common close');
assert.equal(context.canvas._view.y(40),indexY,'switching display modes preserves the price mapping');
assert.equal(context.indicatorSettings.price_scale,'index100','shared comparison keeps the saved main axis mode');
delete context.indicatorSettings.comparison_scale;
delete context.window.aplusSharedComparison;
vm.runInContext('renderWorkspace()',context);
relativeView = context.canvas._view;
assert.equal(relativeView.axisPrice(relativeView.rows[0].close),'100.00','leaving shared comparison restores the main axis');
const horizontal = {id:'relative-horizontal',type:'horizontal',
  a:{index:relativeView.begin,date:relativeView.rows[0].date,value:42}};
for (const scale of ['percent','index100']) {
  context.indicatorSettings.price_scale = scale;
  vm.runInContext('renderWorkspace()',context);
  relativeView = context.canvas._view;
  labels.length = 0;
  context.drawUserObject(ctx,relativeView,horizontal);
  assert.ok(labels.includes(relativeView.axisPrice(42)),`horizontal label must use the ${scale} axis`);
  assert.equal(horizontal.a.value,42,'relative axes must preserve the saved price anchor');
}
assert.equal(context.relativePriceAxis('index100',0),null);
context.indicatorSettings.price_scale = 'linear';
context.bars = relativeRows;
context.viewOffset = 0;
vm.runInContext('renderWorkspace()',context);
for(const ratio of [.2,.5,.8]){
  const before=context.canvas._view;
  const anchor=before.begin+(before.left+ratio*before.plotWidth-(before.candleLeft ?? before.left))/before.candleWidth-.5;
  vm.runInContext(`zoomAround(.75,${ratio},false,true)`,context);
  const after=context.canvas._view;
  const projected=after.begin+(after.left+ratio*after.plotWidth-(after.candleLeft ?? after.left))/after.candleWidth-.5;
  assert.ok(Math.abs(projected-anchor)<1e-9,'zoom cannot lose the hovered bar through right-margin drift');
}
Object.assign(context,{viewCount:101,viewOffset:20});
vm.runInContext('renderWorkspace()',context);
const halfBarAnchor = context.canvas._view.xGlobal(235);
vm.runInContext('zoomAround(.99,.5,false,true)',context);
assert.equal(context.viewOffset,20.5);
assert.ok(Math.abs(context.canvas._view.xGlobal(235)-halfBarAnchor)<1e-9,'half-bar rounding must keep the rendered candle fixed');
Object.assign(context,{viewCount:100,viewOffset:0});
const latestGap = () => {
  vm.runInContext('renderWorkspace()',context);
  const view = context.canvas._view;
  return view.width - view.right - view.xGlobal(context.replayIndex);
};
const defaultGap = latestGap();
context.RIGHT_MARGIN_BARS = 22;
assert.ok(latestGap() > defaultGap,'wider margin must move the latest candle away from the price axis');
context.RIGHT_MARGIN_BARS = 12;
assert.equal(latestGap(),defaultGap,'restoring the margin must restore the original candle position');
Object.assign(context,{replayIndex:49,replayActive:true,viewCount:18,viewOffset:0});
vm.runInContext('renderWorkspace();panChart(5)',context);
assert.equal(context.canvas._view.end,50);assert.equal(context.canvas._view.begin,27);
// Panning consumes blank space, not candle width, and can expose future time
// labels without adding market prices or revealing a replay's hidden candles.
context.chartCoordinates.configure({daily:Array.from({length:350},(_,n)=>new Date(Date.UTC(2025,0,n+1)).toISOString().slice(0,10))});
Object.assign(context,{replayIndex:299,replayActive:false,viewCount:204,viewOffset:0});
vm.runInContext('renderWorkspace()',context);
const panWidth=context.canvas._view.candleWidth,oldLastX=context.canvas._view.xGlobal(299);
vm.runInContext('panChart(-20)',context);
assert.equal(context.viewOffset,-20);assert.equal(context.canvas._view.candleWidth,panWidth);
assert.ok(Math.abs(context.canvas._view.xGlobal(299)-(oldLastX-20*panWidth))<1e-8);
assert.equal(context.bars.length,300,'future time space cannot create synthetic candles');
vm.runInContext('panChart(44)',context);
assert.equal(context.canvas._view.candleWidth,panWidth);
assert.equal(context.canvas._view.end,288);
Object.assign(context,{replayIndex:49,replayActive:true,viewCount:18,viewOffset:0});
vm.runInContext('renderWorkspace();panChart(-10)',context);
assert.ok(context.canvas._view.rows.every(row=>row.date<=context.bars[49].date));
// Hiding a layer is reversible and cannot disable the user's EMA configuration.
Object.assign(context,{rememberObjects(){},syncWorkspaceControls(){},savePrototypeState(){},
  renderWorkspace(){},updateObjectTree(){}});
vm.runInContext(extract('toggleChartVisibility'),context);
vm.runInContext("toggleChartVisibility('indicators')",context);
assert.equal(context.indicatorSettings.ema,true);
assert.equal(context.indicatorSettings.indicators_visible,false);
vm.runInContext("toggleChartVisibility('indicators')",context);
assert.equal(context.indicatorSettings.indicators_visible,true);
vm.runInContext("toggleChartVisibility('all')",context);
assert.equal(context.drawingsVisible,false);assert.equal(context.indicatorSettings.strategy_visible,false);
vm.runInContext("toggleChartVisibility('all')",context);
assert.equal(context.drawingsVisible,true);assert.equal(context.indicatorSettings.strategy_visible,true);
// Real wheel dispatch: ordinary zoom focuses the cursor; Ctrl anchors the right edge.
let wheelHandler,zoomCall,panCall,priceCall;
const wheelContext=vm.createContext({Math,viewCount:200,clamp:(n,a,b)=>Math.max(a,Math.min(b,n)),
  zoomAround:(factor,ratio,deferred,precise)=>{zoomCall={factor,ratio,deferred,precise};},panChart:(n,deferred)=>{panCall={n,deferred};},
  zoomPriceAround:(factor,ratio,deferred)=>{priceCall={factor,ratio,deferred};},
  canvas:{_view:{left:8,plotWidth:1000,width:1068,right:60,top:10,height:500,plotHeight:400},getBoundingClientRect:()=>({left:20,top:0}),
    addEventListener:(_name,handler)=>{wheelHandler=handler;}}});
const wheelStart=source.indexOf("canvas.addEventListener('wheel', event => {");
const wheelEnd=source.indexOf('}, { passive: false });',wheelStart)+'}, { passive: false });'.length;
vm.runInContext(source.slice(wheelStart,wheelEnd),wheelContext);
const wheel={preventDefault(){},clientX:228,clientY:210,deltaY:-120};
wheelHandler(wheel);assert.equal(zoomCall.ratio,.2);assert.ok(zoomCall.factor<1);
assert.equal(zoomCall.deferred,true);assert.equal(zoomCall.precise,true);
wheelHandler({...wheel,ctrlKey:true});assert.equal(zoomCall.ratio,1);assert.equal(zoomCall.deferred,true);assert.equal(zoomCall.precise,false);
wheelHandler({...wheel,shiftKey:true});assert.deepEqual(panCall,{n:-16,deferred:true});
wheelHandler({...wheel,clientX:1050,shiftKey:true});assert.deepEqual(priceCall,{factor:zoomCall.factor,ratio:.5,deferred:true});
// A wheel event during the first paint is ignored until chart geometry exists.
wheelContext.canvas._view=null;zoomCall=null;panCall=null;
assert.doesNotThrow(()=>wheelHandler(wheel));assert.equal(zoomCall,null);assert.equal(panCall,null);
// A persisted 1.0 alpha must open as 100%, not as 1%.
let alphaChange;
const alphaControl={type:'range',dataset:{setting:'alpha'},value:'100',
  addEventListener:(_event,handler)=>{alphaChange=handler;}};
const alphaHost={querySelector:()=>null,querySelectorAll:selector=>selector==='[data-setting]'?[alphaControl]:[]};
const alphaObject={alpha:1};context.bindDrawingStyle(alphaHost,alphaObject);
assert.equal(Number(alphaControl.value),100);
alphaControl.value='32';alphaChange();assert.equal(alphaObject.alpha,.32);
// Export carries the replay cutoff (not the future Friday label), and narrow
// chart slots put OHLC on a separate row instead of clipping it behind a title.
context.document={querySelector:element,createElement:()=>({getContext:()=>ctx})};
context.canvas={width:600,height:400};context.window={devicePixelRatio:1};
context.selectedId='keep-selection';context.renderWorkspace=()=>{};
context.replayActive=true;context.replayCutoffDate='2026-08-12';
context.chartBoot={source:'test-source',adjustment:'qfq'};
element('.instrument-title b').textContent='Test instrument';
element('.ohlc').textContent='OHLC';
context.indicatorSettings.ema=false;labels=[];
vm.runInContext(extract('cleanSnapshotCanvas'),context);
const exported=vm.runInContext('cleanSnapshotCanvas()',context);
assert.equal(exported.height,468);
assert.ok(labels.includes('回放截至 2026-08-12 · test-source · qfq'));
assert.equal(context.selectedId,'keep-selection','export cannot clear the selected drawing');
// ---- account levels follow the axis they are drawn on -------------------
context.replayActive=false;
context.chartBoot={production:true,priceStep:.001,
  holdingLevels:[{label:'摊薄成本（含税费）',value:10,price:12.5,color:'#f6c85f',style:'-'}]};
vm.runInContext(extract('drawHoldingLevels'),context);
context.activeTimeframeUnit='m5';paths=[];labels=[];
vm.runInContext('drawHoldingLevels(ctx,testView)',context);
assert.equal(paths.at(-1).points[0][1],10,'a live minute axis draws the raw ledger price');
context.activeTimeframeUnit='daily';paths=[];labels=[];
vm.runInContext('drawHoldingLevels(ctx,testView)',context);
assert.equal(paths.at(-1).points[0][1],12.5,'the adjusted daily axis keeps its converted price');
context.chartBoot={production:true,priceStep:.001,holdingLevels:[{label:'止损 SL1',value:9}]};
paths=[];vm.runInContext('drawHoldingLevels(ctx,testView)',context);
context.activeTimeframeUnit='m5';paths=[];
vm.runInContext('drawHoldingLevels(ctx,testView)',context);
assert.equal(paths.at(-1).points[0][1],9,'the raw level is still valid on unadjusted bars');
context.activeTimeframeUnit='daily';paths=[];
vm.runInContext('drawHoldingLevels(ctx,testView)',context);
assert.equal(paths.length,0,'an unverified level never lands on an adjusted axis as a raw price');
// Toolbar assignments must reach the real renderer, not just change a swatch.
const quickSource=fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/drawing-quickbar.js'),'utf8');
vm.runInContext(quickSource.split('/* UI adapter:')[0],context);
const quick=context.window.AplusDrawingQuickbar;
assert.ok(!quick.controls({type:'text'}).includes('width'),'existing text objects keep their minimal toolbar');
for(const kind of ['fib','long','ray','trend','short','rectangle','up','down','arrow','path','channel']) {
  const controls=quick.controls({type:kind,arrow_marker_version:1});
  assert.ok(controls.includes('template')&&controls.includes('settings')&&controls.includes('lock')&&controls.includes('delete'));
  if(['up','down','arrow','path'].includes(kind))assert.ok(!controls.includes('alert'));
  if(['up','down','arrow','long','short'].includes(kind))assert.ok(!controls.includes('width'));
}
context.selectedId=null;context.chartBoot={production:false,priceStep:.01};context.replayActive=false;
const makeQuickObject=type=>({id:'quick-'+type,type,a:{date:'2026-10-12',index:10,value:20},
  b:{date:'2026-10-13',index:50,value:60},color:'#00bcd4',width:1,alpha:1});
const quickFib={...makeQuickObject('fib'),fibTrendLine:true,fibTrendWidth:2,fibHorizontalWidth:4,
  fibTrendDash:'dashed',fibLevels:[{value:0,enabled:true,color:'#fff000',alpha:.7},
    {value:.5,enabled:true,color:'#001122',alpha:.3},{value:1,enabled:false,color:'#334455',alpha:1}]};
const geometryBefore=JSON.stringify([quickFib.a,quickFib.b,quickFib.fibLevels.map(l=>[l.value,l.enabled])]);
const beforeQuickFib = structuredClone(quickFib);
assert.equal(quick.value(quickFib,'lineColor'),null);assert.equal(quick.value(quickFib,'width'),null);
quick.apply(quickFib,'lineColor','#f23645');quick.apply(quickFib,'width',3);
assert.ok(quickFib.fibLevels.every(l=>l.color==='#f23645'));
assert.equal(quickFib.fibTrendWidth,3);assert.equal(quickFib.fibHorizontalWidth,3);
assert.equal(JSON.stringify([quickFib.a,quickFib.b,quickFib.fibLevels.map(l=>[l.value,l.enabled])]),geometryBefore);
paths=[];context.drawUserObject(ctx,view,quickFib);
assert.equal(paths.length,3);assert.ok(paths.every(p=>p.color==='#f23645'&&p.width===3));
quick.apply(quickFib,'lineColor',.55,true);
paths=[];context.drawUserObject(ctx,view,quickFib);
assert.ok(paths.every(p=>p.alpha===.55),'Fib quick opacity reaches trend and every horizontal line');
assert.ok(quickFib.fibLevels.every(l=>l.alpha===.55),'disabled Fib levels retain the chosen opacity too');
context.toolNames = {fib:'回撤', fibExtension:'扩展', channel:'平行通道', long:'多头测算'};
const rememberedFib = structuredClone(quickFib);
rememberedFib.fibLevels[0].text = '只属于原对象的备注';
styles.remember(rememberedFib, beforeQuickFib);
assert.equal(styles.forTool('fib').fibHorizontalWidth, 3);
assert.ok(styles.forTool('fib').fibLevels.every(level => level.alpha === .55 && !('text' in level)));
assert.equal(Object.keys(styles.forTool('fibExtension')).length, 0);
const firstStyles = styles.snapshot();
styles.remember({...rememberedFib, fibHorizontalWidth: 4}, rememberedFib);
styles.acknowledge(firstStyles);
assert.equal(JSON.stringify(styles.changes(styles.snapshot())), '{"fib":{"fibHorizontalWidth":4}}',
  'an older save acknowledgement must not remove a newer edit');
const quickChannel={...makeQuickObject('channel'),c:{index:10,value:40},fill:false,
  channelLevels:[-.25,0,.25,.5,.75,1,1.25].map((value,index)=>({value,enabled:[1,3,5].includes(index),
    color:index===3?'#f23645':'#ffffff',width:index===3?4:1,dash:index===3?'dashed':'solid',alpha:.8}))};
const channelGeometry=JSON.stringify([quickChannel.a,quickChannel.b,quickChannel.c]);
const beforeQuickChannel = structuredClone(quickChannel);
quick.apply(quickChannel,'lineColor','#2962ff');quick.apply(quickChannel,'width',2);
assert.ok(quickChannel.channelLevels.every(l=>l.color==='#2962ff'&&l.width===2));
assert.equal(quickChannel.channelLevels[3].dash,'dashed','uniform width must preserve independent dashes');
assert.equal(JSON.stringify([quickChannel.a,quickChannel.b,quickChannel.c]),channelGeometry);
styles.remember(quickChannel, beforeQuickChannel);
const nextChannelStyle = styles.forTool('channel');
assert.equal(nextChannelStyle.channelLevels[3].dash, 'dashed');
assert.ok(nextChannelStyle.channelLevels.every(level => level.width === 2));
assert.ok(!('a' in nextChannelStyle || 'b' in nextChannelStyle || 'c' in nextChannelStyle));
paths=[];context.drawUserObject(ctx,view,quickChannel);
assert.equal(paths.length,3);assert.ok(paths.every(p=>p.color==='#2962ff'&&p.width===2));
const coloredFills=[];ctx.fill=()=>coloredFills.push({color:ctx.fillStyle,alpha:ctx.globalAlpha});
const quickEditedObjects=[];
ctx.strokeRect=(...args)=>{rectangles.push(args);paths.push({color:ctx.strokeStyle,width:ctx.lineWidth,alpha:ctx.globalAlpha});};
for(const type of ['ray','trend','rectangle','path','up','down','arrow']) {
  const obj=makeQuickObject(type);if(type==='arrow')obj.arrow_marker_version=1;
  if(type==='path')obj.points=[obj.a,{index:30,value:10},obj.b];
  quick.apply(obj,type==='arrow'?'fillColor':'lineColor','#f23645');
  quick.apply(obj,type==='arrow'?'fillColor':'lineColor',.65,true);
  paths=[];coloredFills.length=0;context.drawUserObject(ctx,view,obj);
  assert.ok([...paths,...coloredFills].some(p=>p.color==='#f23645'),type+' actually paints the chosen color');
  if(['ray','trend','rectangle','path'].includes(type)) {
    quick.apply(obj,'width',4);paths=[];context.drawUserObject(ctx,view,obj);
    if(type==='rectangle')assert.equal(ctx.lineWidth,4);else assert.ok(paths.some(p=>p.width===4),type+' actual width');
  }
  quickEditedObjects.push(obj);
}
const regionFills=[];ctx.fillRect=()=>regionFills.push({color:ctx.fillStyle,alpha:ctx.globalAlpha});
for(const type of ['long','short']) {
  const obj={...makeQuickObject(type),position_version:1,b:{date:'2026-10-13',index:50,value:type==='long'?30:10},stop:type==='long'?15:25};
  quick.apply(obj,'targetColor','#2962ff');quick.apply(obj,'stopColor','#ff9800');quick.apply(obj,'textColor','#ffffff');
  quick.apply(obj,'targetColor',.35,true);quick.apply(obj,'stopColor',.65,true);
  regionFills.length=0;context.drawUserObject(ctx,view,obj);
  assert.ok(regionFills.some(p=>p.color==='#2962ff'&&p.alpha===.35));
  assert.ok(regionFills.some(p=>p.color==='#ff9800'&&p.alpha===.65));
  assert.equal(obj.textColor,'#ffffff');assert.equal(obj.stop,type==='long'?15:25);
  quickEditedObjects.push(obj);
}
// Old global alpha is materialized only on an edit, preserving independent fills/text.
const translucent={...structuredClone(quickChannel),id:'quick-translucent',alpha:.5,backgroundAlpha:.2,textAlpha:.6,fill:true};
const untouched=JSON.stringify(translucent);quick.opacity(translucent,'lineColor');quick.value(translucent,'width');
assert.equal(JSON.stringify(translucent),untouched,'reading a toolbar never migrates an old document');
quick.apply(translucent,'lineColor',.9,true);assert.equal(translucent.alpha,1);
assert.equal(translucent.backgroundAlpha,.1);assert.equal(translucent.textAlpha,.3);
paths=[];context.drawUserObject(ctx,view,translucent);assert.ok(paths.every(p=>p.alpha===.9));
const stateAfter=JSON.stringify(translucent);assert.equal(quick.apply(translucent,'width',NaN),false);
assert.equal(JSON.stringify(translucent),stateAfter,'invalid width cannot damage saved state');
const filledPath={...makeQuickObject('path'),alpha:.5,fill:true,backgroundAlpha:.2,
  points:[{index:10,value:20},{index:30,value:40},{index:50,value:20}]};
quick.apply(filledPath,'lineColor',.8,true);
coloredFills.length=0;context.drawUserObject(ctx,view,filledPath);
assert.ok(coloredFills.some(p=>p.alpha===.1),'editing a legacy filled path stroke must preserve its fill');
// Position labels use drawPositionStats, not the global-alpha attached-text path.
// Check the actual renderer before/after a first edit of either legacy region.
for(const type of ['long','short'])for(const region of ['targetColor','stopColor'])
for(const global of [0,.4,.8])for(const textAlpha of [undefined,.6]) {
  const obj={...makeQuickObject(type),id:`legacy-${type}-${region}-${global}-${textAlpha??'default'}`,
    position_version:1,alwaysShowStats:true,alpha:global,
    b:{date:'2026-10-13',index:50,value:type==='long'?30:10},stop:type==='long'?15:25,
    targetAlpha:.2,stopAlpha:.3,text:'not-an-attached-position-label'};
  if(textAlpha!==undefined)obj.textAlpha=textAlpha;
  let textPaints=[],fills=[];const stack=[];
  const positionCtx=new Proxy({globalAlpha:1,
    save(){stack.push(this.globalAlpha);},restore(){this.globalAlpha=stack.pop();},
    measureText(text){return {width:String(text).length*6};},
    fillText(text){textPaints.push([text,this.globalAlpha]);},
    fillRect(){fills.push(this.globalAlpha);}
  },{get:(target,key)=>key in target?target[key]:(()=>{})});
  context.drawUserObject(positionCtx,view,obj);
  const before=structuredClone(textPaints),geometry=JSON.stringify([obj.a,obj.b,obj.stop]);
  assert.ok(before.some(([text,alpha])=>text.startsWith('目标:')&&alpha===(textAlpha??1)));
  assert.ok(!before.some(([text])=>text===obj.text),'positions do not call drawAttachedText');
  quick.apply(obj,region,.65,true);textPaints=[];fills=[];
  context.drawUserObject(positionCtx,view,obj);
  assert.deepEqual(textPaints,before,`${type} ${region}: preserve every rendered label opacity`);
  assert.equal(fills[region==='targetColor'?0:1],.65);
  assert.equal(fills[region==='targetColor'?1:0],(region==='targetColor'?.3:.2)*global);
  assert.equal(JSON.stringify([obj.a,obj.b,obj.stop]),geometry);
  quickEditedObjects.push(obj);
}

// Exercise the real quickbar click adapter and real color popup together. A
// null mixed alpha must reach the UI without being replaced by a numeric value.
const makePaletteNode=()=>({style:{},dataset:{},attributes:{},children:[],_value:'',get value(){return this._value;},set value(value){this._value=String(value);},
  classList:{values:new Set(),toggle(key,on){on?this.values.add(key):this.values.delete(key);},contains(key){return this.values.has(key);},remove(key){this.values.delete(key);}},
  setAttribute(key,value){this.attributes[key]=String(value);},removeAttribute(key){delete this.attributes[key];},
  append(...nodes){this.children.push(...nodes);},remove(){},
  dispatchEvent(){this.onchange?.();},getBoundingClientRect(){return {left:20,bottom:50};},offsetWidth:250,offsetHeight:250});
let popupNodes,quickClick,paletteObject,paletteSaves=0;
const paletteQuickBar={...makePaletteNode(),addEventListener(_event,handler){quickClick=handler;}};
paletteContext.document={addEventListener(){},body:{append(){}},
  querySelector:selector=>selector==='#selectedObject'?paletteQuickBar:null,
  createElement(tag){
    const node=makePaletteNode();if(tag!=='section')return node;
    popupNodes=Object.fromEntries(['.chart-color-grid','.chart-custom-swatches','.custom-color-add',
      'input[type="range"]','input[type="number"]'].map(key=>[key,makePaletteNode()]));
    node.querySelector=key=>popupNodes[key];
    node.querySelectorAll=()=>popupNodes['.chart-color-grid'].children;
    return node;
  }};
Object.assign(paletteContext,{structuredClone,Event:class {},objectAtSelection:()=>paletteObject,
  rememberObjects(){},savePrototypeState(){paletteSaves++;},renderWorkspace(){},
  clamp:(value,min,max)=>Math.max(min,Math.min(max,value)),
  channelLevels:context.channelLevels,ensureChannelLevels:context.ensureChannelLevels,
  ensureFibSettings:context.ensureFibSettings,materializeFibUniformColor:context.materializeFibUniformColor,
  assignFibUniformColor:context.assignFibUniformColor,assignFibUniformAlpha:context.assignFibUniformAlpha});
Object.assign(paletteContext.window,{innerWidth:1000,innerHeight:700});
vm.runInContext(quickSource,paletteContext);
for(const original of [quickFib,quickChannel]) {
  paletteObject=structuredClone(original);
  const levels=paletteObject.type==='fib'?paletteObject.fibLevels:paletteObject.channelLevels;
  levels[0].alpha=.12;
  const before=JSON.stringify(paletteObject),savesBefore=paletteSaves;
  const button=makePaletteNode();button.dataset.quickControl='lineColor';
  const click=()=>quickClick({target:{closest:()=>button},stopPropagation(){}});
  click();
  const number=popupNodes['input[type="number"]'],range=popupNodes['input[type="range"]'];
  assert.equal(number.value,'','mixed opacity must not pretend to be 100%');
  assert.equal(number.placeholder,'混合');assert.ok(range.classList.contains('mixed'));
  assert.equal(range.attributes['aria-valuetext'],'混合不透明度');
  assert.equal(JSON.stringify(paletteObject),before,'opening the popup must not migrate or save');
  assert.equal(paletteSaves,savesBefore);
  const alphaBefore=levels.map(level=>level.alpha);
  popupNodes['.chart-color-grid'].children.find(node=>node.dataset.swatch==='#f23645').onclick();
  const currentLevels=paletteObject.type==='fib'?paletteObject.fibLevels:paletteObject.channelLevels;
  assert.deepEqual(currentLevels.map(level=>level.alpha),alphaBefore,'color alone must retain mixed opacity');
  number.value='100';number.oninput();
  assert.equal(number.placeholder,'');assert.ok(!range.classList.contains('mixed'));
  assert.equal(paletteContext.window.AplusDrawingQuickbar.opacity(paletteObject,'lineColor'),null,'input only previews');
  number.onchange();
  assert.equal(paletteContext.window.AplusDrawingQuickbar.opacity(paletteObject,'lineColor'),1);
  click();assert.equal(Number(popupNodes['input[type="number"]'].value),100);
  popupNodes['input[type="number"]'].value='0';popupNodes['input[type="number"]'].oninput();
  popupNodes['input[type="number"]'].onchange();
  click();assert.equal(Number(popupNodes['input[type="number"]'].value),0,'zero is not a mixed/default value');
}

// Use the actual shared history functions and undo/redo handlers, not a separate
// palette history. Both typing digits and dragging are one committed gesture.
const historyHandlers={},historyElements=new Map();
paletteContext.document.querySelector=selector=>{
  if(selector==='#selectedObject')return paletteQuickBar;
  if(!historyElements.has(selector))historyElements.set(selector,{...makePaletteNode(),
    addEventListener(_event,handler){historyHandlers[selector]=handler;}});
  return historyElements.get(selector);
};
Object.assign(paletteContext,{objectSettingsSnapshot:null,objectSettingsHistory:null,
  userObjects:[],undoStack:[],redoStack:[],indicatorUndoStack:[],indicatorRedoStack:[],indicatorSettings:{},
  chartCoordinates:{capture(){}},bars:context.bars,activeTimeframeUnit:'daily',
  calculateEma(){},syncWorkspaceControls(){},updateObjectTree(){},showToast(){}});
vm.runInContext(['rememberObjects','restoreIndicatorSettings','updateUndoButtons'].map(extract).join('\n'),paletteContext);
const undoStart=source.indexOf("document.querySelector('#undoAction').addEventListener");
vm.runInContext(source.slice(undoStart,source.indexOf('\nfunction applyProductionContext',undoStart)),paletteContext);
const oldPreview=context.window.previewDrawingForRender;
context.window.previewDrawingForRender=paletteContext.window.previewDrawingForRender;
for(const [original,control] of [[quickFib,'lineColor'],[quickChannel,'lineColor'],
  [{...makeQuickObject('long'),position_version:1,stop:15},'targetColor'],
  [{...makeQuickObject('short'),position_version:1,stop:25},'stopColor']]) {
  paletteContext.closeChartColorPicker();paletteObject=structuredClone(original);
  if(paletteObject.type==='fib')paletteObject.fibLevels[0].alpha=.12;
  if(paletteObject.type==='channel')paletteObject.channelLevels[0].alpha=.12;
  const before=JSON.stringify(paletteObject),savesBefore=paletteSaves;
  Object.assign(paletteContext,{userObjects:[paletteObject],undoStack:[],redoStack:[],indicatorUndoStack:[],indicatorRedoStack:[]});
  const button=makePaletteNode();button.dataset.quickControl=control;
  quickClick({target:{closest:()=>button},stopPropagation(){}});
  const number=popupNodes['input[type="number"]'];
  number.value='6';number.oninput();number.value='65';number.oninput();
  assert.equal(JSON.stringify(paletteObject),before,'intermediate digits never enter canonical drawings');
  assert.equal(paletteContext.undoStack.length,0);assert.equal(paletteSaves,savesBefore);
  const preview=paletteContext.window.previewDrawingForRender(paletteObject);
  assert.equal(paletteContext.window.AplusDrawingQuickbar.opacity(preview,control),.65);
  paths=[];regionFills.length=0;context.drawUserObject(ctx,view,paletteObject);
  assert.ok((['long','short'].includes(paletteObject.type)?regionFills:paths).some(p=>p.alpha===.65),'actual renderer shows the draft');
  number.onchange();number.onblur();number.onchange();
  assert.equal(paletteContext.undoStack.length,1);assert.equal(paletteSaves,savesBefore+1,'change/blur cannot save twice');
  assert.equal(paletteContext.window.AplusDrawingQuickbar.opacity(paletteObject,control),.65);
  historyHandlers['#undoAction']();paletteObject=paletteContext.userObjects[0];
  assert.equal(JSON.stringify(paletteObject),before,'one undo restores the entire original mixed/legacy state');
  historyHandlers['#redoAction']();paletteObject=paletteContext.userObjects[0];
  assert.equal(paletteContext.window.AplusDrawingQuickbar.opacity(paletteObject,control),.65,'one redo restores 65%, not 6%');
}
context.window.previewDrawingForRender=oldPreview;

for(const finish of ['blur','Enter','flush','slider']) {
  paletteContext.closeChartColorPicker();paletteObject=makeQuickObject('trend');
  Object.assign(paletteContext,{userObjects:[paletteObject],undoStack:[],redoStack:[],indicatorUndoStack:[],indicatorRedoStack:[]});
  const button=makePaletteNode();button.dataset.quickControl='lineColor';
  quickClick({target:{closest:()=>button},stopPropagation(){}});
  const control=popupNodes[finish==='slider'?'input[type="range"]':'input[type="number"]'],saved=paletteSaves;
  control.value='6';control.oninput();control.value='65';control.oninput();
  if(finish==='Enter')control.onkeydown({key:'Enter',preventDefault(){},stopPropagation(){}});
  else if(finish==='flush')paletteContext.window.flushChartColorEditor();
  else if(finish==='slider')control.onchange();else control.onblur();
  paletteContext.window.flushChartColorEditor();
  assert.equal(paletteContext.undoStack.length,1,finish+' commits one history step');
  assert.equal(paletteSaves,saved+1,finish+' persists once');
}
for(const finalValue of ['100','','105']) {
  paletteContext.closeChartColorPicker();paletteObject=makeQuickObject('trend');
  Object.assign(paletteContext,{userObjects:[paletteObject],undoStack:[],redoStack:[],indicatorUndoStack:[],indicatorRedoStack:[]});
  const before=JSON.stringify(paletteObject),saved=paletteSaves,button=makePaletteNode();button.dataset.quickControl='lineColor';
  quickClick({target:{closest:()=>button},stopPropagation(){}});
  const number=popupNodes['input[type="number"]'];number.value='6';number.oninput();
  number.value=finalValue;number.oninput();number.onblur();
  assert.equal(JSON.stringify(paletteObject),before,'returning to baseline or invalid input leaves the model intact');
  assert.equal(paletteContext.undoStack.length,0);assert.equal(paletteSaves,saved);
}
paletteContext.closeChartColorPicker();paletteObject=makeQuickObject('trend');
Object.assign(paletteContext,{userObjects:[paletteObject],undoStack:[],redoStack:[],indicatorUndoStack:[],indicatorRedoStack:[]});
const repeatedButton=makePaletteNode();repeatedButton.dataset.quickControl='lineColor';
quickClick({target:{closest:()=>repeatedButton},stopPropagation(){}});
const repeatedNumber=popupNodes['input[type="number"]'];
for(const value of ['65','100']){repeatedNumber.value=value;repeatedNumber.oninput();repeatedNumber.onkeydown({key:'Enter',preventDefault(){},stopPropagation(){}});}
assert.equal(paletteContext.undoStack.length,2,'two explicitly finished edits in one popup stay distinct');
assert.equal(paletteContext.window.AplusDrawingQuickbar.opacity(paletteObject,'lineColor'),1);
// The complete-settings palette uses the same edit boundary for an individual level.
for(const original of [quickFib,quickChannel]) {
  paletteContext.closeChartColorPicker();paletteObject=structuredClone(original);
  Object.assign(paletteContext,{userObjects:[paletteObject],undoStack:[],redoStack:[],indicatorUndoStack:[],indicatorRedoStack:[]});
  const before=JSON.stringify(paletteObject),saved=paletteSaves,input=makePaletteNode();input.type='color';
  const index=paletteObject.type==='fib'?0:3,key=paletteObject.type==='fib'?'fibLevels':'channelLevels';
  if(paletteObject.type==='fib')input.dataset.fibLevelColor=String(index);
  else {input.dataset.channelField='color';input.closest=()=>({dataset:{channelIndex:String(index)}});}
  paletteContext.window.openChartColorPicker(input,input,paletteObject);
  const number=popupNodes['input[type="number"]'];number.value='6';number.oninput();number.value='65';number.oninput();
  assert.equal(JSON.stringify(paletteObject),before);
  assert.equal(paletteContext.window.previewDrawingForRender(paletteObject)[key][index].alpha,.65);
  number.onchange();number.onblur();
  assert.equal(paletteContext.undoStack.length,1);assert.equal(paletteSaves,saved+1);
  historyHandlers['#undoAction']();paletteObject=paletteContext.userObjects[0];
  assert.equal(JSON.stringify(paletteObject),before);
  historyHandlers['#redoAction']();paletteObject=paletteContext.userObjects[0];
  assert.equal(paletteObject[key][index].alpha,.65);
}
// Close/context-switch flushing must finish the palette before returning the save chain.
let colorFlushes=0;const closeSaveContext=vm.createContext({window:{flushChartColorEditor(){colorFlushes++;}},
  bridgeSaveFailed:false,bridgeSaveChain:Promise.resolve()});
vm.runInContext(extract('savePrototypeState'),closeSaveContext);
closeSaveContext.savePrototypeState(true);assert.equal(colorFlushes,1);
// The snapshot consumed by Python below is the same edited object shape the page saves.
if(process.env.APLUS_QUICKBAR_SNAPSHOT)fs.writeFileSync(process.env.APLUS_QUICKBAR_SNAPSHOT,
  JSON.stringify([quickFib,quickChannel,translucent,...quickEditedObjects]));
const barsStyleView = {begin:0,candleWidth:10,xGlobal:index=>index*10+10,y:price=>100-price,
  rows:[{open:40,high:45,low:39,close:43},{open:44,high:45,low:37,close:38}]};
vm.runInContext(extract('drawPriceBars'),context);
paths=[];
context.drawPriceBars(ctx,barsStyleView,true);
assert.deepEqual(paths[0].points,[[10,55],[10,61],[6.2,60],[10,60],[10,57],[13.8,57]]);
paths=[];
context.drawPriceBars(ctx,barsStyleView,false);
assert.deepEqual(paths[0].points,[[10,55],[10,61],[10,57],[13.8,57]]);
paths=[];
context.drawCloseSeries(ctx,barsStyleView,'stepLine');
assert.deepEqual(paths[0].points,[[10,57],[15,57],[15,62],[20,62]]);

const sourceCandles = [
  {open:10,high:14,low:9,close:13},
  {open:20,high:22,low:19,close:21},
  {open:9000,high:11000,low:8500,close:10000}
];
const heikinContext = vm.createContext({bars:sourceCandles,replayIndex:1,
  indicatorSettings:{chart_type:'heikinAshi'},heikinAshiSource:null,heikinAshiCache:[]});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-indicators.js'),'utf8'),heikinContext);
vm.runInContext(['heikinAshiAt','heikinAshiWindow'].map(extract).join('\n'),heikinContext);
assert.deepEqual({...heikinContext.heikinAshiAt(0)},{open:11.5,high:14,low:9,close:11.5});
assert.deepEqual({...heikinContext.heikinAshiAt(1)},{open:11.5,high:22,low:11.5,close:20.5});
assert.equal(heikinContext.heikinAshiAt(2),null,'blind replay cannot expose a future synthetic candle');
assert.equal(heikinContext.heikinAshiWindow({begin:1,end:2})[0].open,11.5,
  'viewport panning must not change the recursive seed');
sourceCandles.splice(0,sourceCandles.length,...sourceCandles.map(row=>({...row})));
sourceCandles[0].close = 11;
assert.equal(heikinContext.heikinAshiAt(1).open,10.75,'replace live history without retaining synthetic OHLC');
assert.equal(sourceCandles[1].open,20);

const hollowRows = [
  {close:10},
  {open:9,high:13,low:8,close:12},
  {open:16,high:17,low:12,close:14},
  {open:10,high:14,low:9,close:11},
  {open:12,high:13,low:7,close:8}
];
const bodyMarks = [], markerCenters = [], areaFills = [];
const styleCtx = {
  save(){},restore(){},beginPath(){},closePath(){},moveTo(){},lineTo(){},stroke(){},
  fill(){areaFills.push(this.fillStyle);},
  fillRect(x,y,width,height){bodyMarks.push({fill:true,color:this.fillStyle,x,y,width,height});},
  strokeRect(x,y,width,height){bodyMarks.push({fill:false,color:this.strokeStyle,x,y,width,height});},
  arc(x,y){markerCenters.push([x,y]);}
};
const newStyles = vm.createContext({bars:hollowRows,chartPrice:String});
vm.runInContext(['drawHollowCandles','drawHighLowChart','drawHlcArea','drawCloseSeries'].map(extract).join('\n'),newStyles);
const hollowView = {rows:hollowRows.slice(1),begin:1,candleWidth:10,xGlobal:index=>index * 10,y:value=>100-value};
newStyles.drawHollowCandles(styleCtx,hollowView);
assert.deepEqual(bodyMarks.map(mark=>[mark.fill,mark.color]),[
  [false,'#f5f5f5'],[true,'#f5f5f5'],[false,'#2962ff'],[true,'#2962ff']
]);
bodyMarks.length = 0;
newStyles.drawHighLowChart(styleCtx,{...hollowView,y:value=>value});
assert.deepEqual(bodyMarks.map(mark=>[mark.y,mark.height]),[[8,5],[12,5],[9,5],[7,6]],
  'full high-low range must also render on an inverted axis');
const edgeLabels = [];
const labelCtx = {...styleCtx, measureText:()=>({width:14}),
  fillText:(label,x,y)=>edgeLabels.push([label,y])};
for (const reverse of [false,true]) {
  edgeLabels.length=0;
  newStyles.drawHighLowChart(labelCtx,{...hollowView,rows:[{high:20,low:10}],top:42,
    plotHeight:482,candleWidth:37.7,y:value=>(value===20)===reverse?521.92:44.08});
  assert.deepEqual(edgeLabels,reverse?[['10',42],['20',511]]:[['20',42],['10',511]]);
}
newStyles.drawCloseSeries(styleCtx,hollowView,'markedLine');
assert.deepEqual(markerCenters,[[10,88],[20,86],[30,89],[40,92]]);
areaFills.length = 0;
newStyles.drawHlcArea(styleCtx,hollowView);
assert.deepEqual(areaFills,['rgba(82,182,167,.25)','rgba(74,115,217,.25)']);

const clippingBands = [];
styleCtx.rect = (...args)=>clippingBands.push(args);
styleCtx.clip = ()=>{};
styleCtx.setLineDash = ()=>{};
Object.assign(newStyles,{
  indicatorSettings:{baseline_level:25,baseline_source:'high',column_source:'close'},
  clamp:(value,low,high)=>Math.min(high,Math.max(low,value)),
  AplusChartIndicators:context.AplusChartIndicators
});
vm.runInContext(['drawBaselineChart','drawPriceColumns','volumeCandleWidths'].map(extract).join('\n'),newStyles);
const classicView = {...hollowView,low:5,high:25,top:75,plotHeight:20,left:1,plotWidth:80};
newStyles.drawBaselineChart(styleCtx,classicView);
assert.deepEqual(clippingBands,[[1,75,80,15],[1,90,80,5]]);
bodyMarks.length = 0;
newStyles.drawPriceColumns(styleCtx,classicView);
assert.deepEqual(bodyMarks.map(mark=>[mark.y,mark.height]),[[88,7],[86,9],[89,6],[92,3]]);
assert.deepEqual(Array.from(newStyles.volumeCandleWidths([
  {volume:10},{volume:20},{volume:0},{volume:null}
],10)),[4.5,9,1,null]);
vm.runInContext(extract('renderWorkspace'),context);
context.canvas.getContext = ()=>ctx;
context.volumeCandleWidths = newStyles.volumeCandleWidths;
context.chartBoot = {production:true};
context.indicatorSettings.chart_type = 'volumeCandles';
for (const unit of ['weekly','monthly']) {
  const indicators = context.AplusChartIndicators;
  const grouped = indicators.aggregate([
    {date:'2026-11-02',volume:null}, {date:'2026-11-03',volume:NaN}, {date:'2026-12-01',volume:100},
  ],unit);
  assert.deepEqual(Array.from(newStyles.volumeCandleWidths(grouped,10)),[null,9]);

  const daily = [
    {date:'2026-11-02',volume:40}, {date:'2026-11-03',volume:null}, {date:'2026-12-01',volume:100},
  ].map(row=>({open:10,high:12,low:9,close:11,...row}));
  const full = indicators.aggregate(daily,unit);
  const series = {daily,[unit]:full};
  const before = indicators.replayFrame(series,unit,'2026-11-02');
  const after = indicators.replayFrame(series,unit,'2026-11-03');
  assert.equal(before.rows[0].volumePartial,undefined,'a future missing day must not affect the visible bar');
  assert.equal(after.rows[0].volumePartial,true);
  assert.equal(after.rows[0].volume,40);
  assert.equal(full[0].volumePartial,true);
  assert.equal(indicators.aggregate([{...daily[0],volume:null},{...daily[1],volume:40}],unit)[0].volumePartial,true);
  assert.deepEqual(Array.from(newStyles.volumeCandleWidths(full,10)),[null,9]);
  assert.deepEqual(Array.from(newStyles.volumeCandleWidths([{volume:200,volumePartial:true},full[1]],10)),[null,9],
    'an incomplete sum must not normalize the widths of known volumes');

  context.activeTimeframeUnit = unit;
  context.viewCount = 2;
  context.viewOffset = 0;
  for (const [frame, replaying, expectedWarning] of [
    [{rows:full,index:1},false,true], [before,true,false], [after,true,true],
  ]) {
    context.bars = frame.rows;
    context.replayIndex = frame.index;
    context.replayActive = replaying;
    vm.runInContext('renderWorkspace()',context);
    assert.equal(element('#volumeCandleData').hidden,!expectedWarning,`${unit} volume warning`);
  }
}
console.log(JSON.stringify({ok:true}));
