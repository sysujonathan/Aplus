const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const context = vm.createContext({window:{}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-range.js'),'utf8'),context);
const {measure,duration} = context.window.AplusChartRanges;
const lookup = (rows,date) => rows.findIndex(row=>row.date===date);
const minutes = ['09:31','09:32','09:33','09:34'].map((time,index)=>({date:'2026-11-17 '+time,volume:index*10}));
const points = {a:{date:minutes[0].date,value:1.120},b:{date:minutes[3].date,value:1.126}};
const read = (rows,end=rows.length,anchors=points) => measure(anchors,rows,'m1',lookup,end,.001,'+08:00');

const result = read(minutes);
assert.equal(result.elapsed,180_000);
assert.equal(duration(result.elapsed),'3分');
assert.equal(result.bars,3);
assert.equal(result.volume,30);
assert.equal(result.ticks,6);
const indexed = {a:{...points.a,index:0},b:{...points.b,index:3}};
const unexpectedLookup = () => assert.fail('visible canonical anchors should use their verified indexes');
assert.equal(measure(indexed,minutes,'m1',unexpectedLookup,4,.001,'+08:00').bars,3);
assert.equal(read(minutes,4,{...indexed,b:{...indexed.b,index:2}}).bars,3,
  'a stale projected index must fall back to the canonical date');
assert.ok(Math.abs(result.percent-.5357142857)<1e-9);
const reverse = read(minutes,4,{a:points.b,b:points.a});
assert.equal(reverse.volume,30);
assert.equal(reverse.ticks,-6);
assert.equal(reverse.elapsed,result.elapsed);
assert.equal(read(minutes.slice(1)).bars,null,'paging cannot synthesize a missing endpoint');
assert.equal(read(minutes.slice(1)).elapsed,result.elapsed);
assert.equal(read([minutes[0],minutes[2],minutes[3]]).volume,null,'a missing minute invalidates the total');
assert.equal(read([minutes[0],{...minutes[1],volume:NaN},minutes[2],minutes[3]]).volume,null);
assert.equal(read(minutes,3).volume,null,'replay cannot read future volume');
assert.equal(read(minutes,3).bars,null);
assert.equal(duration(25*3600_000+1000),'1天 1小时 1秒');
const mixed = measure({a:{date:'2026-11-17 09:30',value:10},b:{date:'2026-11-17T03:30:00Z',value:11}},
  [],'m1',lookup,0,undefined,'+08:00');
assert.equal(mixed.elapsed,2*3600_000);
assert.equal(mixed.ticks,null);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/chart-coordinates.js'),'utf8'),context);
const {indexForDate} = context.window.AplusChartCoordinates;
const weeks = ['2026-11-06','2026-11-13','2026-11-20'].map(date => ({date}));
const weeklyMeasure = (a,b) => measure({a:{date:a,value:10},b:{date:b,value:11}},
  weeks,'weekly',indexForDate,weeks.length,.01,'+08:00');
const projected = weeklyMeasure('2026-11-04','2026-11-18');
assert.equal(projected.elapsed,14*86400_000);
assert.equal(projected.bars,null);
assert.equal(weeklyMeasure(weeks[0].date,weeks[2].date).bars,2);
console.log(JSON.stringify({ok:true}));
