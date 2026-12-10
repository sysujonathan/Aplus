/* Canonical times/price ratios, normal paths, and blind replay visibility. */
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const dir=path.join(__dirname,'../docs/prototypes/tv-workspace');
const ctx=vm.createContext({window:{}});
for(const name of ['chart-xabcd','chart-coordinates'])
  vm.runInContext(fs.readFileSync(path.join(dir,name+'.js'),'utf8'),ctx);
const pat=ctx.window.AplusXabcd, coords=ctx.window.AplusChartCoordinates;
const points=[10,20,15,18,12].map((value,i)=>({index:i,value,date:`2026-11-10 10:${String(i*5).padStart(2,'0')}:00`}));
const rows=points.map(({date})=>({date})),obj={type:'path',path_pattern:'xabcd',createdAtDate:points[0].date,points};
assert.equal(pat.valid(points),true);
assert.equal(pat.valid(points.map(p=>({...p,value:30-p.value}))),true);
assert.deepEqual([...pat.ratios(points)],[.5,.6,2,.8]);
assert.equal(pat.available(obj,rows,4,points[3].date),false,'D is future despite early creation and in-range projected index');
assert.equal(pat.available(obj,rows,4,points[4].date),true);
assert.equal(pat.available({...obj,patternEditedAt:'2026-11-11'},rows,4,points[4].date),false,'do not reveal later retrospective edits');
assert.equal(pat.available({...obj,createdAtDate:'2026-11-10'},rows,4,points[4].date),false,'daily-created drawing must not leak into same-day minute replay');
assert.equal(pat.available(obj,rows,3,'2026-11-10'),false,'never extrapolate into absent bars');
const daily=coords.projectObject(structuredClone({...obj,a:points[0],b:points[4]}),[{date:'2026-11-10'}],'daily');
assert.deepEqual(daily.points.map(p=>p.date),points.map(p=>p.date));
assert.equal(pat.available(daily,[{date:'2026-11-10'}],0,null),false,'do not draw/edit a collapsed time projection');
const back=coords.projectObject(daily,rows,'m5');
assert.equal(pat.available(back,rows,4,points[4].date),true);
for(const bad of [[],points.slice(0,4),[...points,points[4]],
  points.map((p,i)=>i===2?{...p,value:20}:p),points.map((p,i)=>i===2?{...p,value:22}:p),
  points.map((p,i)=>i===3?{...p,date:points[1].date}:p),points.map((p,i)=>i===2?{...p,index:1}:p),
  points.map((p,i)=>i===2?{...p,value:NaN}:p)])assert.equal(pat.valid(bad),false);
const texts=[],segs=[];const drawing=new Proxy({fillText:(s)=>texts.push(s)},{get:(obj,key)=>key in obj?obj[key]:()=>{}});
pat.draw(drawing,{xGlobal:i=>i*119,y:p=>300/Math.log(p)},obj,false,(...s)=>segs.push(s));
assert.deepEqual(texts,['X','A','B','C','D','AB/XA 0.500','BC/AB 0.600','CD/BC 2.000','AD/XA 0.800']);
assert.equal(segs.length,4);
texts.length=0;segs.length=0;pat.draw(drawing,{xGlobal:i=>i,y:p=>p},{...obj,points:points.slice(0,3)},true,(...s)=>segs.push(s));
assert.deepEqual(texts,['X','A','B']);assert.equal(segs.length,0);

// ABCD measures hand-selected legs; it must not turn harmonic ratios into a signal.
const money=[10,16,13,19], times=['2026-11-06','2026-11-09','2026-11-10','2026-11-12'];
const four=money.map((value,i)=>({date:times[i],index:i,value})), fourObj={...obj,path_pattern:'abcd',points:four,createdAtDate:times[3]};
assert.deepEqual([...pat.labels('abcd')],[...'ABCD']);
assert.equal(pat.isType('toString'),false);
assert.equal(pat.valid(four,true,'abcd'),true);
assert.equal(pat.valid(four,true,'xabcd'),false);
assert.deepEqual([...pat.abcdRatios(four)],[.5,2,1,2/3]);
assert.equal(pat.available(fourObj,four,3,times[2]),false);
assert.equal(pat.available(fourObj,four,3,times[3]),true);
texts.length=0;segs.length=0;pat.draw(drawing,{xGlobal:i=>i*2,y:x=>Math.log(x)},fourObj,false,(...p)=>segs.push(p));
assert.deepEqual(texts,['A','B','C','D','BC/AB 0.500','CD/BC 2.000','CD/AB 1.000','历时 CD/AB 0.667']);assert.equal(segs.length,3);
texts.length=0;pat.draw(drawing,{xGlobal:i=>i,y:x=>x},{...fourObj,showRatios:false},false,()=>{});
assert.deepEqual(texts,['A','B','C','D']);
const ticks=[10,15,12,19,13,16,11].map((value,i)=>({value,date:'2026-11-'+String(i+10).padStart(2,'0'),index:i}));
const neck={...obj,path_pattern:'headShoulders',points:ticks,createdAtDate:ticks[6].date};
const down=ticks.map(p=>({...p,value:30-p.value}));
assert.equal(pat.valid(ticks,true,'headShoulders'),true);assert.equal(pat.valid(down,true,'headShoulders'),true);
for(const tested of [ticks.map((p,i)=>i===3?{...p,value:14}:p),ticks.map((p,i)=>i===5?{...p,value:20}:p),
  ticks.map((p,i)=>i===3?{...p,value:15}:p),ticks.slice(0,6)])assert.equal(pat.valid(tested,true,'headShoulders'),false);
assert.equal(pat.available(neck,ticks,6,ticks[5].date),false);
assert.equal(pat.available({...neck,patternEditedAt:'2026-11-20'},ticks,6,ticks[6].date),false);
assert.equal(pat.available(neck,ticks,6,ticks[6].date),true);
texts.length=0;segs.length=0;
pat.draw(drawing,{xGlobal:i=>i,y:x=>x},neck,false,(...p)=>segs.push(p));
assert.deepEqual(texts,['起点','左肩','颈1','头','颈2','右肩','终点','颈线']);
assert.equal(segs.length,7);assert.deepEqual(segs.at(-1).slice(1),[2,12,4,13]);
texts.length=0;segs.length=0;
pat.draw(drawing,{xGlobal:i=>i,y:x=>x},{...neck,showNeckline:false},false,(...p)=>segs.push(p));
assert.equal(texts.includes('颈线'),false);assert.equal(segs.length,6);
