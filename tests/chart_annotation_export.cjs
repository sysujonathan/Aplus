const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const root = path.join(__dirname,'../docs/prototypes/tv-workspace');
const js = file => fs.readFileSync(path.join(root,file),'utf8');
const interact = js('prototype-interactions.js');
console.log('annotation export: Node loaded the workspace script');
function fn(name) {
  const i = interact.indexOf('function '+name+'('); assert.ok(i >= 0);
  return interact.slice(i,interact.indexOf('\n}',i)+2);
}
const days = ['2026-12-01','2026-12-02','2026-12-03','2026-12-04'];
const rows = days.map((date,i)=>({date,high:20+i,close:15+i}));
const p = (i,value) => ({date:days[i],index:i,value});
const w = pane => ({kind:'pane',pane,layout:'L'});
const obj = (id,scope,extras={})=>({id,type:'trend',a:p(0,12.3456789),b:p(1,15),createdAtDate:days[1],
  shareScope:scope,priceBasis:'不复权',...extras});
const objects=[
  obj('own',w('0')),obj('other',w('1')),obj('layout',{kind:'layout',layout:'L'}),
  obj('other-layout',{kind:'layout',layout:'Q'}),obj('global',{kind:'global'}),
  obj('invisible',w('0'),{visible:false}),obj('not-daily',w('0'),{visibility:{daily:false}}),
  obj('late-created',w('0'),{createdAtDate:days[3]}),
  obj('future-path',{kind:'global'},{type:'path',points:[p(0,1),p(3,9999)]}),
  obj('future-c',w('0'),{type:'channel',c:p(3,9998)}),
  obj('position',w('0'),{type:'long',stop:11.222222}),
];
const vec = {availableDate:days[1],items:[
  {kind:'marker',a:p(0,1),text:'结构点'}, {kind:'line',points:[p(0,2),p(1,3)]},
  {kind:'label',a:p(0,3),b:p(3,8888),text:'未来标签'}, {kind:'hline',value:16,text:'SL'},
  {kind:'label',a:{...p(1,8),offset:1},text:'未来偏移'}, {kind:'marker',alpha:0,a:p(0,10),text:'隐藏'}
]};
function make(pane='0') {
  const listeners = {}, calls = [], notes = [];
  const C = {window:{pywebview:{api:{async save_chart_annotations(data,token){
    calls.push([JSON.parse(JSON.stringify(data)),token]);return {ok:true,count:data.objects.length};
  }}}},structuredClone,
    chartBoot:{production:true,sessionToken:17,symbol:'sh.SAMPLE',source:'合成',adjustment:'前复权',
      timeframe:'daily',workspace:{layout:'L',pane,defaultScope:'pane'},strategyType:'测试策略',
      strategyEvidence:structuredClone(vec),tradeEvents:[{date:days[0],label:'绝不导出成交'}],
      holdingLevels:[{price:12345}],evidence:{}},
    userObjects:structuredClone(objects),bars:structuredClone(rows),activeTimeframeUnit:'daily',
    replayActive:false,linkedReplayCutoff:null,replayCutoffDate:null,replayIndex:3,
    closingWorkspace:false,drawingsVisible:true,indicatorSettings:{strategy_visible:true},onePointTools:new Set(['ray']),
    toolNames:{}, document:{body:{classList:{contains:()=>C.pending===true}},
    getElementById:id=>({addEventListener:(e,cb)=>{listeners[id+':'+e]=cb;}})},
    showToast:value=>notes.push(value),closeWorkspaceModal:()=>{},pending:false};
  const ctx = vm.createContext(C);
  vm.runInContext(js('chart-coordinates.js'),ctx); C.chartCoordinates=C.window.AplusChartCoordinates;
  vm.runInContext([fn('objectVisibleAtTimeframe'),fn('drawingVisibleInWorkspace')].join('\n'),ctx);
  vm.runInContext(js('chart-annotation-export.js'),ctx);
  return {C,calls,notes,async save() {const old=calls.length;await C.window.aplusExportAnnotations();
    return old===calls.length?null:calls.at(-1)[0];},listeners};
}
(async()=>{
  const {C,calls,save}=make(), ids=d=>d.objects.filter(o=>o.id).map(o=>o.id);
  const original=JSON.stringify(C.userObjects);
  let d=await save();assert.equal(calls[0][1],17);
  assert.deepEqual(ids(d),['own','layout','global','late-created','future-path','future-c','position']);
  assert.ok(d.objects.some(o=>o.name==='结构点'));assert.doesNotMatch(JSON.stringify(d),/绝不导出成交|holdingLevels|tradeEvents/);
  const own=d.objects.find(o=>o.id==='own');assert.equal(own.anchors[0].price,12.3456789);
  assert.deepEqual([own.basis,d.adjustment,own.ownerPane,d.pane],['不复权','前复权','0','0']);
  assert.equal(d.objects.find(o=>o.id==='position').anchors.at(-1).price,11.222222);
  assert.deepEqual(ids(await make('1').save()),['other','layout','global','future-path']);
  C.drawingsVisible=false; assert.equal(ids(await save()).length,0);
  C.indicatorSettings.strategy_visible=false;assert.equal(await save(),null);
  C.drawingsVisible=true;assert.ok((await save()).objects.every(o=>o.id));
  C.indicatorSettings.strategy_visible=true; C.replayActive=true; C.replayCutoffDate=days[1]; C.replayIndex=1;
  d=await save();assert.deepEqual(ids(d),['own','layout','global','position']);
  assert.doesNotMatch(JSON.stringify(d),/9998|9999|8888|未来标签|未来偏移/);
  C.chartBoot.strategyEvidence.availableDate=days[3]; assert.ok((await save()).objects.every(o=>o.id));
  C.chartBoot.strategyEvidence=structuredClone(vec);C.replayActive=false;
  C.linkedReplayCutoff='2026-12-02 11:30:00'; C.pending=true;assert.equal(await save(),null);
  C.pending=false; assert.equal(await save(),null); // pre-close: no daily evidence from today
  C.linkedReplayCutoff='2026-12-02 15:00:00'; assert.ok((await save()).objects.some(o=>o.name==='结构点'));
  C.linkedReplayCutoff=null;C.replayActive=true;C.chartBoot.strategyEvidence={items:[],planLevels:[
    {label:'Entry',value:7777,availableDate:days[3]}, {label:'MM',value:20}]};
  C.chartBoot.evidence={asof:days[1],h2_setup_date:days[1],plan_kind:'gap-h2-next-session',
    gap_top:12,gap_floor:10,bo_high:12,bo_date:days[0],replay_trigger_date:days[3]};
  d=await save();assert.ok(d.objects.some(o=>o.name==='Gap'));assert.ok(d.objects.some(o=>o.name==='MM'));
  assert.doesNotMatch(JSON.stringify(d),/7777|2026-12-04/);assert.ok(!d.objects.some(o=>o.name==='H2'));
  C.chartBoot.evidence.asof=days[3];assert.ok((await save()).objects.every(o=>o.id));
  C.replayActive=false;C.chartBoot.strategyEvidence.planLevels=[{label:'旧计划',value:12,availableDate:'9999'}];
  d=await save();const undated=d.objects.find(o=>o.name==='旧计划');
  assert.equal(undated.available,'');assert.equal(undated.anchors[0].time,'');
  C.replayActive=true;C.chartBoot.evidence.asof=days[1];assert.ok(!(await save()).objects.some(o=>o.name==='旧计划'));
  assert.equal(JSON.stringify(C.userObjects),original);
  console.log('annotation export: pane, visibility, basis, replay, H2 and no mutation passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
