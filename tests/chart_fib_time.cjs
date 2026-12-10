const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const root=path.resolve(__dirname,'../docs/prototypes/tv-workspace'),win={};
const ctx=vm.createContext({window:win,document:{addEventListener(){},body:{classList:{contains:()=>false}}},Date});
vm.runInContext(fs.readFileSync(path.join(root,'chart-fib-time.js'),'utf8'),ctx);
const g=win.AplusFibTime;
const rows=['2026-11-25','2026-11-26','2026-11-27','2026-11-30','2026-12-01','2026-12-02'].map(date=>({date}));
const a=(index,value=10)=>({index,value,date:rows[index].date}),p=[a(2),a(3,11)];
const s={ok:true,rows,unit:'daily',basis:'不复权',source:'离线',last:3,blind:true,limit:g.cnInstant('2026-11-30')};
const zone={type:'path',fibTimeKind:'fibTimeZone',points:p,fibTimeUnit:s.unit,fibTimeBasis:s.basis,
  fibTimeSource:s.source,fibTimeLevels:[0,1,2,5,-1,.5],fibTimeSpan:1,createdAtDate:'2026-11-30',color:'#4782aa',width:2};
const indices=(o,scope=s)=>Array.from(g.projections(o,scope),x=>x.index);
assert.deepEqual(indices(zone),[2,3,4,7,1,2.5]); // Friday -> Monday is 1 observed bar.
const protectedScope={...s,rows:new Proxy(rows,{get(t,k){if(typeof k==='string'&&Number(k)>3)throw Error('future row read');return t[k];}})};
assert.deepEqual(indices(zone,protectedScope),[2,3,4,7,1,2.5]); // projections need no future bar or price
const trend={...zone,fibTimeKind:'fibTrendTime',points:[p[1],p[0],a(1)],fibTimeSpan:-1,fibTimeLevels:[0,1,1.618]};
assert.equal(indices(trend)[1],0);assert(Math.abs(indices(trend)[2]+.618)<1e-12);
assert.equal(g.valid([p[0],p[0]],'fibTimeZone',s),false);
assert.equal(g.valid([p[0],p[0],a(1)],'fibTrendTime',s),false);
assert.equal(g.valid([p[0],p[1]],'fibTrendTime',s),false);
assert.equal(g.valid([p[0],p[1],p[1]],'fibTrendTime',s),true); // C can deliberately start at B
for(const poisoned of [{source:'另一个源'},{basis:'前复权'},{unit:'weekly'},{last:2},{ok:false},
 {limit:g.cnInstant('2026-11-30T14:59:59+08:00')},{rows:rows.map((x,i)=>i===3?{...x,partial:true}:x)},
 {rows:rows.map((x,i)=>i===2?{...x,confirmed:false}:x)}]) assert.deepEqual(indices(zone,{...s,...poisoned}),[]);
for(const altered of [{...zone,fibTimeSpan:2},{...zone,priceDataset:'qfq-A'},{...zone,createdAtDate:'2026-12-01'},
 {...zone,fibTimeEditedAt:'2026-12-01'},{...zone,points:[{...p[0],date:'2026-11-28'},p[1]]}])assert.deepEqual(indices(altered),[]);
assert.equal(g.available({...zone,priceDataset:'qfq-A'},{...s,dataset:'qfq-A'}),true);
assert.deepEqual(indices({...zone,fibTimeBasis:'前复权'},{...s,basis:'前复权',dataset:'A'}),[]);
assert(g.available({...zone,fibTimeBasis:'前复权',priceDataset:'A'},{...s,basis:'前复权',dataset:'A'}));
assert.equal(g.cnInstant('2026-11-30'),Date.parse('2026-11-30T07:00:00Z'));
for(const invalid of [[],[1,1],Array(21).fill(0),[Infinity],[.2,null],['2'],[257]])assert.equal(g.normalizeLevels(invalid),null);
const minuteRows=['2026-11-30 11:30:00','2026-11-30 13:05:00','2026-11-30 13:10:00'].map(date=>({date})),mp=minuteRows.map((row,index)=>({...row,index,value:11}));
const ms={...s,rows:minuteRows,unit:'m5',last:2,limit:g.cnInstant('2026-11-30T13:10:00'),closes:Object.fromEntries(minuteRows.map(r=>[r.date,r.date]))};
const mz={...zone,points:mp.slice(0,2),fibTimeUnit:'m5',createdAtDate:'2026-11-30 13:05:00'};
assert.deepEqual(indices(mz,ms),[0,1,2,5,-1,.5]);assert.deepEqual(indices(mz,{...ms,closes:{}}),[]);
assert.deepEqual(indices(mz,{...ms,last:1,limit:Date.now()}),[]); // stale or blind forming tail is not final
assert.deepEqual(indices(mz,{...ms,limit:g.cnInstant('2026-11-30T13:04:59+08:00')}),[]);
const fields={anchors:p,levels:[0,.382,1],color:'#bad123',width:2,labels:false,base:true,fill:true};
const changed=g.edits(zone,fields,protectedScope);assert(changed.fibTimeFill&&!changed.fibTimeLabels);assert.equal(changed.fibTimeSpan,1);
assert.deepEqual(Object.keys(g.prefs({...zone,...changed})).sort(),['color','width','fibTimeBase','fibTimeFill','fibTimeLabels','fibTimeLevels'].sort());
for(const bad of [{levels:[1,1]},{anchors:[p[0],{date:'2026-12-01',value:5}]},{anchors:[p[0],p[0]]},{color:'red'},{width:10}])
  assert.equal(g.edits(zone,{...fields,...bad},protectedScope),null);
Object.assign(ctx,{activeTimeframeUnit:'daily',replayActive:true,linkedReplayCutoff:null,replayCutoffDate:'2026-11-30',
  bars:rows,replayIndex:3,chartBoot:{production:true,symbol:'sh.600010',identity:'x',source:'离线',adjustment:'不复权'}});
assert(g.scope().ok);ctx.chartBoot.symbol='hk.00700';assert(!g.scope().ok);ctx.chartBoot.symbol='sz.000001';assert(g.scope().ok);assert(Number.isNaN(g.cnInstant('2026-02-30')));ctx.activeTimeframeUnit='weekly';assert(!g.scope().ok);ctx.activeTimeframeUnit='daily';
ctx.chartBoot.externalMarket=true;assert(!g.scope().ok);ctx.chartBoot.externalMarket=false;win.aplusPriceMovementCanvas=()=>true;assert(!g.scope().ok);
console.log('Fib time: checked signed and fractional bar projections, exact local confirmation, origin, edits, replay and fail-closed cases');

const src=fs.readFileSync(path.join(root,'prototype-interactions.js'),'utf8');
const listener=src.slice(src.indexOf('function listenCanvasDrawing('),src.indexOf("listenCanvasDrawing('pointercancel'"));
const ev=(target,n)=>({target,pointerId:n,suppressed:false,preventDefault(){this.suppressed=true;},stopPropagation(){}});
const h={gesture:{original:zone,fibPointerId:7},canvas:{addEventListener(){}},document:{addEventListener(_name,f){this.f=f;}}};
vm.runInNewContext(listener,h);
let hits=0;h.listenCanvasDrawing('pointerup',()=>hits++);
h.document.f(ev({},9));h.document.f(ev(h.canvas,7));assert.equal(hits,0);
const overPalette=ev({},7);h.document.f(overPalette);assert.equal(hits,1);assert(overPalette.suppressed);
h.gesture={original:{type:'path'},fibPointerId:7};h.document.f(ev({},7));assert.equal(hits,1);
win.aplusPriceMovementCanvas=()=>false;ctx.replayPlaying=false;ctx.magnetEnabled=false;ctx.normalizeDrawingPrice=x=>x;
const drag=structuredClone(zone);
assert(g.move(drag,zone,{index:2,value:10},{index:1,value:11},'point:0'));assert.equal(drag.points[0].index,1);
g.finish(drag,zone,{index:2,value:10},{index:4,value:11},'point:0');assert.equal(drag.points[0].index,2);
assert.equal(drag.fibTimeEditedAt,undefined); // invalid release restores original; no partial edit remains
assert(g.move(drag,zone,{index:2,value:10},{index:1,value:11},'point:0'));
g.finish(drag,zone,{index:2,value:10},{index:2,value:10},'point:0');
assert.equal(drag.fibTimeSpan,1);assert.equal(drag.points[0].value,10);

ctx.activeTimeframeUnit='m5';ctx.chartBoot.seriesCloseDates={m5:ms.closes};ctx.chartBoot.live={source:'未知复权的档案'};
assert(!g.scope().ok);ctx.chartBoot.live.adjustment='不复权';assert(g.scope().ok);ctx.chartBoot.live.adjustment='前复权';assert(!g.scope().ok);
