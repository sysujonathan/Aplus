const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const read = name => fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace',name),'utf8');
const source = read('prototype-interactions.js');
function extract(name, text=source) {
  const start = text.indexOf('function '+name+'(');
  assert.ok(start >= 0, name);
  return text.slice(start,text.indexOf('\n}',start)+2);
}
const noop = () => {};
const preferences = new Map();
const bars = [];
for (let t=Date.UTC(2023,0,1);bars.length<800;t+=86400000) {
  const d = new Date(t);
  if (d.getUTCDay()%6) bars.push({date:d.toISOString().slice(0,10),close:10});
}
const view = {width:1100,left:10,right:90,top:5,bottom:10,height:600,low:8,high:12,
  y:v=>100*(12-v),rows:bars,candleWidth:4,xGlobal:i=>10+4*(i-600)};
const labels=[], boxes=[];
const c=vm.createContext({window:{},structuredClone,bars,canvas:{_view:view},activeTimeframeUnit:'daily',
  replayIndex:799,replayActive:false,closingWorkspace:false,viewOffset:90,priceZoom:3,priceCenterOffset:1,
  DEFAULT_RIGHT_MARGIN_BARS:12,DEFAULT_VISIBLE_BARS:204,RIGHT_MARGIN_BARS:50,viewCount:120,
  chartBoot:{production:true,contextKind:'candidate',state:{view:{count:120,offset:42},objects:[1]}},
  localStorage:{getItem:k=>preferences.get(k),setItem:(k,v)=>preferences.set(k,v)},
  tvStateKey:'test',bridgeRevision:0,stopPanInertia:noop,renderWorkspace:noop,showToast:noop,
  loadOlderHistoryNearEdge:noop,registerRect:(...args)=>boxes.push(args),callout:noop,
  chartPrice:String,priceTag:(...args)=>labels.push(args.at(-1)),indicatorSettings:{ema:false},drawingsVisible:false});
vm.runInContext(read('chart-coordinates.js'),c);
c.chartCoordinates=c.window.AplusChartCoordinates;
const settings=read('drawing-settings.js');
vm.runInContext(['loadPrototypeState','saveViewState','objectVisibleAtTimeframe','resetChartView',
  'drawStrategyEvidence'].map(name=>extract(name)).join('\n')+'\nlet historyRangeRequest=0; async '+
  extract('applyHistoryRange')+'\n'+extract('layoutAxisPriceTags',settings)+'\n'+extract('drawAxisPriceTags',settings),c);
(async()=>{
  for(const kind of ['candidate','watch','holding']){
    preferences.clear();c.chartBoot.contextKind=kind;
    const state=c.loadPrototypeState();
    assert.equal(state.view.count,204);assert.equal(state.view.offset,0);assert.equal(state.objects[0],1);
    c.viewCount=167;c.saveViewState();assert.equal(c.loadPrototypeState().view.count,167);
  }
  for(const [label,min,max] of [['1年',260,263],['2年',520,524],['默认',204,204]]){
    await c.applyHistoryRange(label);
    assert.ok(c.viewCount>=min && c.viewCount<=max,label);
    assert.deepEqual([c.viewOffset,c.priceZoom,c.priceCenterOffset,c.RIGHT_MARGIN_BARS],[0,1,0,12]);
  }
  view.width=350;await c.applyHistoryRange('2年');assert.equal(c.viewCount,188);
  view.width=1100;
  const prefix=bars.splice(0,400);
  c.replayIndex=399;
  const trend={type:'trend',a:{date:prefix[10].date},b:{date:bars[10].date}};
  c.chartCoordinates.projectObject(trend,bars,'daily');
  assert.equal(c.objectVisibleAtTimeframe(trend),false);
  c.loadOlderHistoryNearEdge=()=>{bars.unshift(...prefix);c.replayIndex=799;};
  await c.applyHistoryRange('2年');
  c.chartCoordinates.projectObject(trend,bars,'daily');
  assert.ok(c.objectVisibleAtTimeframe(trend));assert.equal(trend.a.index,10);assert.equal(trend.b.index,410);
  const ctx=new Proxy({},{get:()=>noop});
  c.chartBoot.evidence={bo_date:bars[220].date,setup_date:bars[240].date,gap_floor:9,gap_top:11,
    plan_kind:'gap-h2-next-session'};
  c.chartBoot.strategyEvidence={planLevels:[{value:14,label:'目标'},{value:7,label:'止损'}]};
  const levels=[];
  c.drawStrategyEvidence(ctx,view,levels);assert.equal(boxes.length,0);
  c.drawAxisPriceTags(ctx,view,'',levels);
  assert.ok(labels.includes('↑ 目标') && labels.includes('↓ 止损'));
  view.xGlobal=i=>10+4*(i-200);
  c.drawStrategyEvidence(ctx,view,[]);assert.equal(boxes.length,1);
  assert.ok(Math.abs(boxes[0][1]-87.8)<1e-6);
  // A delayed page must not override a more recent reset.
  bars.splice(0,400);c.replayIndex=399;
  let release;
  c.loadOlderHistoryNearEdge=()=>new Promise(resolve=>{release=resolve;});
  const pending=c.applyHistoryRange('2年');
  await c.applyHistoryRange('默认');release();await pending;
  assert.equal(c.viewCount,204);

  // Exercise the production live-update and local history paths in all three contexts.
  const live=source.indexOf('window.aplusApplyLiveBars = ');
  vm.runInContext(source.slice(live,source.indexOf('\n};',live)+3)+'\n'+
    extract('prependChartHistory')+'\nasync '+extract('loadOlderHistoryNearEdge'),c);
  Object.assign(c,{readingOlderHistory:null,draftAnchor:null,gesture:null,visibleWindow:()=>({begin:0}),
    repaintCurrentSeries(){bars.splice(0,bars.length,...c.chartBoot.series[c.activeTimeframeUnit]);return true;}});
  const rows=Array.from({length:640},(_,i)=>({date:new Date(Date.UTC(2026,0,1,0,i*5)).toISOString()}));
  for (const kind of ['candidate','watch','holding']) {
    c.activeTimeframeUnit='daily';
    c.chartBoot={embedded:true,contextKind:kind};
    assert.ok(c.window.aplusApplyLiveBars({series:{m5:rows,m15:rows.slice(-212),m60:rows}}));
    assert.equal(c.chartBoot.series.m15.length,212);
    for(const unit of ['m5','m60']){
      c.activeTimeframeUnit=unit;c.repaintCurrentSeries();
      assert.equal(bars.length,500);
      await c.loadOlderHistoryNearEdge();
      assert.deepEqual(bars,rows);
    }
  }
  console.log(JSON.stringify({ok:true}));
})().catch(err=>{console.error(err);process.exitCode=1;});
