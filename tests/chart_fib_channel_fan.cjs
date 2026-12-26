const assert=require('node:assert/strict'),fs=require('fs'),path=require('path'),vm=require('vm');
const c=vm.createContext({dashPattern:()=>[],registerSegment:()=>{}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-fib-channel-fan.js'),'utf8'),c);
const f=c.AplusFibChannelFan;
const eq=(x,y)=>assert.ok(Math.abs(x-y)<1e-10,`${x} != ${y}`);

// Reversed anchors: a=(10,10), b=(0,20) -> through (0, 10+10r), rays fan left.
const rays=f.fanRays({index:10,value:10},{index:0,value:20});
assert.equal(rays.length,3);
for(const [ray,y] of [[rays[0],13.82],[rays[1],15],[rays[2],16.18]]){
  eq(ray.index,0);eq(ray.value,y);
  assert.ok((ray.value-10)/(ray.index-10)<0,'slope must keep its sign');
}

// Paint: capture segment endpoints. x = index*10, y = 1000 - value*10,
// visible index range 0..90 (left edge 0px, right edge 900px).
function paintEnds(a,b){
  const ends=[];let from=null;
  const ctx={save(){},restore(){},beginPath(){},stroke(){},fillText(){},
    setLineDash(){},moveTo(x,y){from=[x,y];},lineTo(x,y){ends.push([from,[x,y]]);}};
  const view={left:0,width:1000,right:100,begin:0,candleWidth:10,
    xGlobal:i=>i*10,y:v=>1000-v*10};
  f.paint(ctx,view,{id:'fan',type:'fibFan',a,b});
  return ends;
}
// B left of A: every ray ends at the left edge (x=0), left of origin x=100,
// at value 10+10r (the through point itself sits on the left edge here).
const left=paintEnds({index:10,value:10},{index:0,value:20});
assert.equal(left.length,3);
for(const [[x1,y1],[x2,y2]] of left){eq(x1,100);eq(y1,900);eq(x2,0);assert.ok(x2<x1);}
eq(left[0][1][1],1000-13.82*10);eq(left[1][1][1],850);eq(left[2][1][1],1000-16.18*10);
// Forward anchors unchanged: rays end at the right edge (x=900).
const right=paintEnds({index:0,value:10},{index:10,value:20});
assert.equal(right.length,3);
for(const [[x1],[x2]] of right){eq(x1,0);eq(x2,900);}
console.log('fib fan reversed-anchor direction checks passed');
