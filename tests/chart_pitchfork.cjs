const assert=require('node:assert/strict'),fs=require('fs'),path=require('path'),vm=require('vm');
const c=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-pitchfork.js'),'utf8'),c);
const f=c.AplusPitchfork, pts=[{index:1,value:12},{index:5,value:24},{index:9,value:16}];
const eq=(x,y)=>assert.ok(Math.abs(x-y)<1e-10,`${x} != ${y}`);
for(const [kind,ox,oy,slope] of [['pitchfork',1,12,4/3],['schiffPitchfork',1,18,1/3],['modifiedSchiffPitchfork',3,18,1/2]]){
  const g=f.geometry(kind,pts);eq(g.O.x,ox);eq(g.O.y,oy);eq(g.M.x,7);eq(g.M.y,20);eq(g.slope,slope);
  eq(g.O.y+(7-g.O.x)*slope,20);const [top,bottom]=[g.ray(1),g.ray(-1)];eq(top.x,5);eq(top.y,24);eq(bottom.x,9);eq(bottom.y,16);
  const topY=i=>top.y+(i-top.x)*slope, lowY=i=>bottom.y+(i-bottom.x)*slope;
  eq(topY(14)-lowY(14),topY(87)-lowY(87));eq((topY(17)+lowY(17))/2,20+(17-7)*slope);
  const inner=g.ray(.5);eq(inner.x,6);eq(inner.y,22);
  const log=f.geometry(kind,pts,true);eq(log.M.y,(Math.log(24)+Math.log(16))/2);
}
for(const [k,expected] of [['pitchfork',-4/3],['schiffPitchfork',-1/3],['modifiedSchiffPitchfork',-1/2]]){
  const reflected=pts.map(p=>({...p,value:50-p.value}));eq(f.geometry(k,reflected).slope,expected);
}
assert.equal(f.geometry('pitchfork',[pts[0],pts[0],pts[2]]),null);
assert.equal(f.geometry('pitchfork',[{index:0,value:1},{index:1,value:2},{index:2,value:3}]),null);
assert.equal(f.geometry('pitchfork',[pts[0],{index:5,value:NaN},pts[2]]),null);
const rows=Array.from({length:12},(_,i)=>({date:`2026-01-${String(i+1).padStart(2,'0')}`}));
const stage={ok:true,blind:true,identity:'fixture',source:'TickFlow',basis:'不复权',dataset:null,limit:Date.parse('2026-01-12T07:00:00Z'),last:11,rows};
const ps=pts.map(p=>({...p,date:rows[p.index].date})),o={type:'pitchfork',forkVariant:'schiffPitchfork',a:ps[0],b:ps[1],c:ps[2],forkSpan:[4,4],forkIdentity:'fixture',forkSource:'TickFlow',priceBasis:'不复权',createdAtDate:'2026-01-11T07:00:00Z',forkEditedAt:'2026-01-11T07:00:00Z'};
assert.ok(f.available(o,stage));
assert.equal(f.pointAt(11,20,stage),null); // no successor at cutoff
assert.equal(f.pointAt(10,20,{...stage,limit:Date.parse('2026-01-11T07:00:00Z')}),null);
for(const b of [{identity:'other'},{source:'other'},{basis:'前复权'},{dataset:'new'},
  {last:9},{limit:Date.parse('2026-01-10T07:00:00Z')},{ok:false}])assert.equal(f.available(o,{...stage,...b}),false);
assert.equal(f.available({...o,b:{...o.b,date:'2026-02-01'}},stage),false);
assert.equal(f.available({...o,forkSpan:[4,2]},stage),false);
assert.equal(f.available({...o,forkEditedAt:'2026-01-13T00:00:00Z'},stage),false);
console.log('pitchfork geometry, three different slopes, exact anchor and replay/clock checks passed');
