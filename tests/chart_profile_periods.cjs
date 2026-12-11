const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const c=vm.createContext({});
for(const f of ['chart-volume-profile.js','chart-session-profile.js','chart-profile-periods.js'])
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace',f),'utf8'),c);
const model=c.AplusCustomProfiles,st=c.AplusVolumeProfile.minuteStamp,venue=[[570,690],[780,900]];
const ds=['2026-12-03','2026-12-04','2026-12-07'],time=n=>model.clockText(n);
const bar=(d,m,lo=10,hi=lo,n=1)=>({date:d+' '+time(m),low:lo,high:hi,open:lo,close:hi,volume:n});
const opts=(raw={},size=1,block=5)=>model.config(raw,venue,size,block);
const get=(r,cfg,cut=st('2026-12-10 15:00'),size=1,begin=0,end=r.length)=>model.periods(r,r.length-1,size,cut,cfg,venue,begin,end);
const study=(g,cfg,size=1,cand=[],tick=.01)=>model.build(g,size,cand,570,cfg,tick,16,70);
const arr=x=>Array.from(x);
const approximate=(x,y)=>assert.ok(Math.abs(x-y)<1e-8,[x,y]);
for(const raw of [{custom:'09:00-10:00'},{custom:'10:30-13:30'},{custom:'09:45-10:15,10:00-10:30'},
  {custom:'13:00-12:00'},{period:'range',from:ds[0]},{from:'2026-02-30'},{from:ds[2],to:ds[0]},
  {cutDay:ds[0],cutTime:'09:32'},{cutDay:ds[0],cutTime:'12:00'},{cutTime:'10:30'},{ticks:100001},{ib:9}])
  assert.throws(()=>opts(raw));
assert.throws(()=>opts({custom:'09:32-10:02'},5));
const data=[bar(ds[0],570,10,10,7),...Array.from({length:6},(_,i)=>bar(ds[0],571+i,10+(i>2?.01:0),10+(i>2?.02:.01),2)),
  bar(ds[0],600,999,999,4),bar(ds[0],601,10.04,10.04,3),bar(ds[0],603,10.04,10.04,0),bar(ds[0],605,10.04,10.04,6),
  bar(ds[0],720,1000,1000,300),bar(ds[0],781,10.04,10.04,1),bar(ds[0],782,10.05,10.05,1),
  bar(ds[1],571,10.06,10.06,1),bar(ds[2],571,10.07,10.07,1)];
const a=opts({custom:'10:00-10:05',ticks:1}),g=get(data,a);
assert.equal(g.length,1);assert.equal(g[0].observed,3);assert.equal(g[0].expected,5);assert.equal(g[0].missing,true);
const v=study(g[0],a);assert.equal(v.zero,1);assert.equal(v.stats.high,10.04);assert.equal(v.stats.volume,9);
assert.equal(v.stats.total,1);assert.equal(v.tpo.poc,10.04);assert.equal(v.stats.rotation,null); // no 10:00 carried price or inferred zero visit
const sel=opts({custom:'09:30-09:35,13:00-13:05',period:'range',from:ds[0],to:ds[1],ticks:1,ib:2});
let groups=get(data,sel);assert.equal(groups.length,1);assert.equal(groups[0].days.size,2);
let d=study(groups[0],sel);assert.equal(d.stats.high,10.06);assert.equal(d.stats.volume,20);
assert.equal(d.stats.above+d.stats.point+d.stats.below,d.stats.total);assert.ok(d.stats.ibHigh<10.06);
const high=d.tpo.levels.find(t=>Math.abs(t.center-10.06)<1e-6);assert.deepEqual(arr(high.blocks),[2]); // different day -> different block
assert.equal(d.vp.total,20);approximate(d.vp.levels.reduce((s,r)=>s+r.total,0),20);
const justFirst=get(data,sel,st(ds[0]+' 09:35'));assert.equal(justFirst.length,1);
const past=study(justFirst[0],sel);assert.equal(past.stats.high,10.02);assert.equal(past.stats.volume,17);
assert.ok(!past.tpo.levels.some(t=>t.center>10.02));assert.equal(justFirst[0].expected,6);
const each=opts({...{custom:'09:30-09:35,13:00-13:05',period:'range',from:ds[0],to:ds[1]},each:true});
assert.equal(get(data,each).length,2);
const cut=opts({custom:'09:30-09:40',period:'range',from:ds[0],to:ds[1],cutDay:ds[0],cutTime:'09:35',ticks:2});
const split=get(data,cut);assert.equal(split.length,2);assert.equal(study(split[0],cut).stats.high,10.02);
assert.equal(study(split[1],cut).stats.high,10.06);assert.ok(split[1].label.includes('后'));
assert.equal(get(data,opts({period:'week'})).length,2);assert.equal(get(data,opts({period:'month'})).length,1);
assert.equal(get(data,sel,undefined,1,12,14)[0].first,0); // panning does not discard first day of range
const missing=get([data[0],data[0],data[1]],sel)[0];assert.throws(()=>study(missing,sel),/重复/);
assert.throws(()=>study(groups[0],sel,1,[],null),/价格跳/);
const invalid=bar(ds[0],573,10.0001,10.0001,1);
assert.throws(()=>study(get([invalid],sel)[0],sel),/不在该价格跳/);
assert.throws(()=>study(get([bar(ds[0],573,10,1000,1)],sel)[0],sel),/256/);
const bad=study(get([bar(ds[0],571,50,50,0),{...data[1],date:ds[0]+' 09:33',volumePartial:true}],sel)[0],sel);
assert.ok(bad.empty&&bad.zero===1&&bad.bad===1);
const trueFive=[bar(ds[0],575,10,10.02,10)],quick=c.AplusSessionProfile.sources({m1:data.slice(1,6)});
assert.equal(study(get(trueFive,sel,undefined,5)[0],sel,5,quick).source[0],1);
const incompatible=get([bar(ds[0],630),bar(ds[0],690)],opts({},60,30),undefined,60)[0];
assert.throws(()=>study(incompatible,opts({},60,30),60),/区块/);

// Warm repaint reuses the exact output. In-place late fills and clock/identity changes do not.
const cache=model.calculationCache(), local=data.map(x=>({...x}));
const request={rows:local,history:null,series:{m1:local},latest:local.length-1,unit:'m1',size:1,
  asOf:st('2026-12-10 15:00'),cfg:sel,sessions:venue,bins:16,area:70,tick:.01,calendar:null,identity:['one',4],begin:0,end:local.length};
const initial=cache(request)[0].value;
assert.equal(cache(request)[0].value,initial);
local[0].volume+=5;
const refreshed=cache(request)[0].value;assert.notEqual(refreshed,initial);assert.equal(refreshed.stats.volume,25);
const cutReq={...request,asOf:st(ds[0]+' 09:35')};
assert.equal(cache(cutReq)[0].value.stats.volume,22);
const visible=cache({...cutReq,identity:['two',8]})[0].value;
assert.notEqual(visible,initial);
assert.equal(cache({...request,asOf:st(ds[0]+' 09:29')}).length,0);
const calendar={[ds[0]]:true,[ds[1]]:true,'2026-12-05':false};
let delayed=data.filter(r=>r.date.slice(0,10)!==ds[1]);
const need=model.periods(delayed,delayed.length-1,1,request.asOf,sel,venue,0,delayed.length,calendar)[0];
assert.deepEqual(arr(need.calDays),[ds[1]]);
const noFuture=model.periods(delayed,delayed.length-1,1,st(ds[0]+' 15:00'),sel,venue,0,delayed.length,calendar)[0];
assert.deepEqual(arr(noFuture.calDays),[]);
const knownClosed=model.periods(data,data.length-1,1,request.asOf,sel,venue,0,data.length,{[ds[1]]:false})[0];
assert.ok(!knownClosed.days.has(ds[1]));

// Adjacent *observed* list entries can be separated by a lunch break, an overnight or a missing trading day.
// None is a valid rotation comparison. Known missing first trading day cannot donate its initial balance to a later day.
const discontinuous=opts({period:'range',from:ds[0],to:ds[2],custom:'09:30-09:35,13:00-13:05',ticks:1});
const jumps=[bar(ds[0],571),bar(ds[0],781,20,20),bar(ds[2],571,30,30)];
const jumpGroup=model.periods(jumps,2,1,request.asOf,discontinuous,venue,0,3,{[ds[0]]:true,[ds[1]]:true,[ds[2]]:true})[0];
const noRotation=study(jumpGroup,{...discontinuous,tickSpan:0});assert.equal(noRotation.stats.comparisons,0);assert.equal(noRotation.stats.rotation,null);
const startLate=model.periods(jumps.slice(-1),0,1,request.asOf,discontinuous,venue,0,1,{[ds[0]]:true,[ds[1]]:true,[ds[2]]:true})[0];
assert.equal(study(startLate,discontinuous).stats.ibLow,null);
const continuous=opts({custom:'09:30-09:40',ticks:1}), pair=[bar(ds[0],571),bar(ds[0],576,10.01,10.01)];
const active=study(get(pair,continuous)[0],continuous);assert.equal(active.stats.comparisons,1);assert.equal(active.stats.rotation,2);

console.log(JSON.stringify({ok:true}));
