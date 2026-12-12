const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const stub={addEventListener(){}},w={...stub};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-regression-channel.js'),'utf8'),
  {window:w,document:stub,Date});
const api=w.AplusRegression,dates=['2026-11-23','2026-11-24','2026-11-25','2026-11-26','2026-11-27','2026-11-30'];
const rs=dates.map((date,i)=>({date,open:10+i,close:10+i,high:11+i,low:9+i,volume:20}));
const guard=new Proxy(rs,{get(t,k){if(typeof k==='string'&&Number(k)>4)throw Error('read after blind cutoff');return t[k];}});
const s={id:'id',symbol:'sh.600010',unit:'daily',source:'fixture',basis:'不复权',ok:true,
  rows:guard,last:4,limit:Date.parse('2026-11-27T07:00:00Z'),at:dates[4],blind:true};
const a=api.windowAt(s,dates[0],dates[4],'close');
assert.equal(a.req.rows.length,5);assert.deepEqual(Array.from(a.req.rows,v=>v[0]),dates.slice(0,5));
assert(api.windowAt(s,dates[0],dates[5],'close').error);assert(api.windowAt(s,dates[0],dates[1],'close').error);
assert(api.windowAt(s,'2026-11-22',dates[4],'close').error);
for(const flag of ['partial','forming','volumePartial']){
  const alt=rs.map((q,i)=>i===2?{...q,[flag]:true}:q);assert(api.windowAt({...s,rows:alt},dates[0],dates[4],'close').error);
}
const unavailable=api.windowAt({...s,limit:s.limit-1},dates[0],dates[4],'close');assert(unavailable.error);
const obj={id:'reg',type:'regressionTrend',a:{date:dates[0]},b:{date:dates[4]},regression:{unit:'daily',symbol:s.symbol,
   source:s.source,basis:s.basis,born:dates[4]}};
assert(api.reachable(obj,s));assert(!api.reachable(obj,{...s,limit:s.limit-1}));
assert(!api.reachable({...obj,regression:{...obj.regression,edited:dates[5]}},s));
const model={left:9.4,right:14.6,slope:1.3,sigma:Math.sqrt(1.02)};
const v=api.geometry(model,a,{upper:2,lower:1,extend:true},7);
assert.equal(v.right,7);assert(Math.abs(v.base[1]-18.5)<1e-12);
assert(Math.abs(v.down[0]-(9.4-Math.sqrt(1.02)))<1e-12);
assert.equal(api.geometry(model,a,{upper:2,lower:1,extend:false},77).right,4);
const changed=rs.map((q,i)=>i===2?{...q,volume:q.volume+1}:q);
assert.notEqual(api.windowAt({...s,rows:changed},dates[0],dates[4],'close').key,a.key);
console.log('OLS channel: verified bounded input, actual anchors, missing/partial handling, date/clock and pure right extension');

(async()=>{
  let resolver;
  const ctx={window:{...stub,pywebview:{api:{fit_regression_channel:()=>new Promise(r=>{resolver=r;})}}},document:{...stub,body:{classList:{contains:()=>false}}},
    queueMicrotask,requestAnimationFrame:()=>1,activeTimeframeUnit:'daily',replayActive:true,linkedReplayCutoff:null,
    replayCutoffDate:dates[4],replayIndex:4,bars:rs,chartBoot:{identity:'id',adjustment:'不复权',source:'fixture',production:true,symbol:'sh.600010'},
    indicatorSettings:{},replayPlaying:false,userObjects:[],activeDrawingTool:'regressionTrend',selectedId:null,
    showToast:()=>{},renderWorkspace:()=>{},updateObjectTree:()=>{}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-regression-channel.js'),'utf8'),ctx);
  const a=ctx.window.AplusRegression;
  for(const reason of ['switch away and back','same-token history revision']){
    await a.pick({index:0});const done=a.pick({index:4});await Promise.resolve();assert.equal(typeof resolver,'function');
    if(reason.startsWith('switch')){ctx.activeTimeframeUnit='weekly';a.sync();ctx.activeTimeframeUnit='daily';a.sync();}
    else a.changedSource();
    resolver({ok:true,fit:{...model,first:dates[0],last:dates[4],count:5,hash:'b'.repeat(64)}});await done;
    assert.equal(ctx.userObjects.length,0,'must not add a stale_pending_drawing: '+reason);
    a.changedSource();resolver=null;
  }
  console.log('Old in-flight calculations were dropped after unit round-trip and same-token history replacement.');
})().catch(e=>{console.error(e);process.exitCode=1;});
