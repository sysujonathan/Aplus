const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname,'../docs/prototypes/tv-workspace');
const context = vm.createContext({});
for (const name of ['chart-volume-profile.js','chart-session-profile.js']) {
  vm.runInContext(fs.readFileSync(path.join(root,name),'utf8'),context);
}
const {cutoffMinute,sessionGroups,sources,bestFiner,tpo,footprint} = context.AplusSessionProfile;
const {stackedImbalances,stackSize} = context.AplusSessionProfile;
const sessions = [[570,690],[780,900]];
const day = '2026-11-05', now = Date.parse(day+'T15:00:00+08:00');
const bar = (time,open=10,close=open,volume=25) => ({
  date:day+' '+time,open,close,low:Math.min(open,close),high:Math.max(open,close),volume
});
const hours = [bar('10:30'),bar('11:30'),bar('14:00'),bar('15:00')];
const noon = cutoffMinute(now,day+' 13:00',sessions);
const full = cutoffMinute(now,null,sessions);
assert.equal(full,cutoffMinute(now,day,sessions));
assert.equal(cutoffMinute(now,day+' 15:01',sessions),full);
assert.equal(sessionGroups(hours,1,3,3,60,sessions,noon,false)[0].rows.length,2);
assert.equal(sessionGroups(hours,1,3,3,60,sessions,noon,false)[0].gaps,false);
assert.equal(sessionGroups(hours,1,3,3,60,sessions,noon,false)[0].forming,true);
assert.equal(sessionGroups(hours,1,3,3,60,sessions,full,true).length,2);
assert.equal(sessionGroups(hours.slice(1),0,3,2,60,sessions,full,false)[0].gaps,true);
assert.equal(sessionGroups(hours,0,4,3,60,sessions,NaN,false).length,0);

const parts = [bar('09:31',10,11,9),bar('09:32',11,10,8),bar('09:33',10,10,7),
  bar('09:34',11,11,6),bar('09:35',11,11,5),bar('09:36',200,200,50)];
const aggregate = {...bar('09:35',10,11,35),high:11,low:10};
const fine = sources({m1:parts});
const recovered = bestFiner([aggregate],5,fine);
assert.equal(recovered.size,1);
assert.equal(recovered.rows.length,5);
assert.equal(bestFiner([{...aggregate,volume:36}],5,fine),null);
assert.equal(bestFiner([{...aggregate,volumePartial:true}],5,fine),null);
assert.equal(bestFiner([aggregate],5,sources({m1:parts.slice(1)})),null);
assert.equal(bestFiner([aggregate],5,sources({m1:parts.concat(parts[0])})),null);
assert.equal(bestFiner([parts[0]],1,fine),null);
const auction=bar('09:30',9,10,4);
const auctionAggregate={...aggregate,open:9,low:9,volume:39};
const auctionSource=sources({m1:[auction,...parts]});
assert.equal(bestFiner([auctionAggregate],5,auctionSource,570).rows.length,6);
assert.equal(bestFiner([aggregate],5,auctionSource,570).rows.length,5);
const firstFive=cutoffMinute(now,day+' 09:35',sessions);
assert.equal(sessionGroups([auction,...parts],0,7,6,1,sessions,firstFive,false)[0].gaps,false);
assert.deepEqual([...tpo([auction],1,sessions,15,8,70).levels[0].blocks],[0]);
const footprintResult = footprint(recovered.rows,8,70,3);
assert.ok(Math.abs(footprintResult.total-35)<1e-9);
assert.ok(Math.abs(footprintResult.delta-5)<1e-9);
assert.equal(footprintResult.levels.at(-1).high,11);
assert.ok(footprintResult.levels.at(-1).upImbalance);

const visits = tpo([bar('09:31',10),bar('09:32',10),bar('09:46',10,11),
  bar('13:01',11)],1,sessions,15,8,70);
assert.deepEqual([...visits.levels[0].blocks],[0,1]);
assert.deepEqual([...visits.levels.at(-1).blocks],[1,8]);
assert.equal(visits.total,10);
assert.equal(visits.firstLow,10);
assert.equal(visits.firstHigh,10);
assert.equal(tpo(hours,60,sessions,30,24,70),null);
assert.deepEqual([...tpo(hours,60,sessions,60,24,70).levels[0].blocks],[0,1,2,3]);

// One run is one same-side maximal sequence in adjacent prices of this bar only.
const level=(i,side)=>({low:10+i,high:11+i,up:.5,down:.5,total:1,upImbalance:side.includes('u'),downImbalance:side.includes('d')});
const runs=(cells,n)=>Array.from(stackedImbalances(cells,n),r=>[r.side,r.first,r.last,r.low,r.high]);
assert.deepEqual([stackSize(undefined),stackSize(1),stackSize(97),stackSize(2.5),stackSize(2),stackSize(96)],
  [3,3,3,3,2,96]);
const levels=s=>Array.from(s,(mode,i)=>level(i,mode==='b'?'ud':mode));
assert.deepEqual(runs(levels('uu-dduuuu'),3),[['up',5,8,15,19]]);
assert.deepEqual(runs(levels('uuddbdd'),3),[['down',2,6,12,17]]);
assert.deepEqual(runs(levels('ubbdd'),3),[['up',0,2,10,13],['down',1,4,11,15]]);
assert.deepEqual(runs(levels('uu-uu'),3),[]);
assert.deepEqual(runs(levels('uu-dd'),2),[['up',0,1,10,12],['down',3,4,13,15]]);
for (const damaged of [null,{...level(2,'u'),total:0},{...level(2,'u'),total:NaN},
    {...level(2,'u'),high:NaN},{...level(2,'u'),low:0},{...level(2,'u'),down:-1},{...level(2,'u'),up:Infinity}]) {
  const rows=levels('uuuuu');rows[2]=damaged;
  assert.deepEqual(runs(rows,3),[]);
}
assert.deepEqual(runs([level(0,'u'),level(1,'u'),level(3,'u')],3),[]);

// Eight bins with exactly 100 estimated up and 10 down in each. No zero denominator
// at either outer edge, no >= substitution for the existing strict diagonal threshold.
const up=bar('09:31',10,18,800),down=bar('09:32',18,10,80);
assert.deepEqual(runs(footprint([up,down],8,70,3).levels,3),[['up',1,7,11,18]]);
assert.deepEqual(runs(footprint([{...up,volume:80},{...down,volume:800}],8,70,3).levels,3),
  [['down',0,6,10,17]]);
assert.deepEqual(runs(footprint([{...up,volume:240},down],8,70,3).levels,3),[]);
assert.deepEqual(runs(footprint([up],8,70,3).levels,3),[]);
assert.deepEqual(runs(footprint([down],8,70,3).levels,3),[]);
assert.equal(footprint([{...up,volume:NaN}],8,70,3),null);
const future=bar('09:36',99,100,1);
const replaySource=sources({m1:[...parts.slice(0,5),future,future]},null,firstFive);
assert.equal(bestFiner([aggregate],5,replaySource).rows.length,5);
const pastDuplicate=sources({m1:[...parts,parts[0]]},null,firstFive);
assert.equal(bestFiner([aggregate],5,pastDuplicate),null);
assert.equal(bestFiner([aggregate],5,sources({m1:[...parts,{...future,date:'unknown'}]},null,firstFive)),null);

console.log(JSON.stringify({ok:true}));
