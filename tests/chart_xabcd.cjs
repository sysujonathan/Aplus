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
