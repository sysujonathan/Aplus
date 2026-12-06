const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '../docs/prototypes/tv-workspace');
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(root, 'chart-price-movement.js'), 'utf8'), context);
const {build, defaultBox, eligibleCount} = context.AplusPriceMovement;
const bars = prices => prices.map((close, index) => ({
  date: '2026-11-' + String(index+1).padStart(2,'0'),
  close, open: close, high: close+1, low: close-1
}));
const settings = {box:1,lines:3,reversal:3};
const plot = (kind, source, count=source.length) => build(kind,source,count,settings);
const spans = columns => Array.from(columns, col => [col.open,col.close]);

const bricks = bars([10, 11, 13.2, 12, 11, 9.8]);
assert.deepEqual(spans(plot('renko',bricks)), [[10,11],[11,12],[12,13],[12,11],[11,10]]);
assert.deepEqual(spans(plot('renko',bricks,4)), [[10,11],[11,12],[12,13]]);
assert.equal(plot('renko',bricks)[1].date,plot('renko',bricks)[2].date);

const lines = bars([10, 11, 12, 13, 12, 10.5, 10, 9, 8]);
assert.deepEqual(spans(plot('lineBreak',lines)), [[10,11],[11,12],[12,13],[12,9],[9,8]]);

const points = plot('pointFigure',bars([10,11,13,11,10,9,13]));
assert.deepEqual(spans(points), [[11,13],[12,9],[10,13]]);
assert.deepEqual(Array.from(points,col=>col.direction), [1,-1,1]);
assert.equal(plot('pointFigure',bars([10,11,12]))[0].direction,1);

const swings = plot('kagi',bars([10,12,11.5,10,13,11,9]));
assert.deepEqual(spans(swings), [[10,12],[12,10],[10,13],[13,9]]);
assert.deepEqual(Array.from(swings,col=>[col.thick,col.turn]),
  [[false,null],[false,null],[false,12],[true,10]]);

const minutes = [{date:'2026-11-05 10:04'}, {date:'2026-11-05 10:05'}];
const lastMinute = Date.parse('2026-11-05T10:05:00+08:00');
assert.equal(eligibleCount(minutes,'m1',1,null,null,lastMinute-1),1);
assert.equal(eligibleCount(minutes,'m1',1,null,null,lastMinute),2);
assert.equal(eligibleCount(minutes,'m1',1,null,'2026-11-05 10:04',lastMinute),1);
assert.equal(eligibleCount(minutes,'m1',0,null,null,lastMinute),1);
assert.equal(eligibleCount(minutes,'m1',-1,null,null,lastMinute),0);

const dailyClose = Date.parse('2026-11-05T15:00:00+08:00');
assert.equal(eligibleCount([{date:'2026-11-05'}],'daily',0,null,null,dailyClose-1),0);
assert.equal(eligibleCount([{date:'2026-11-05'}],'daily',0,null,null,dailyClose),1);
assert.equal(eligibleCount([{date:'2026-11-07',closeDate:'2026-11-05T07:00:00Z'}],
  'daily',0,null,null,dailyClose),1);
const weekly = [{date:'2026-10-30'}, {date:'2026-11-06'}];
const closes = {'2026-11-06':'2026-11-05'};
assert.equal(eligibleCount(weekly,'weekly',1,closes,'2026-11-05 14:59',dailyClose),1);
assert.equal(eligibleCount(weekly,'weekly',1,closes,'2026-11-05',dailyClose),2);
assert.equal(eligibleCount(weekly,'weekly',1,null,'2026-11-05',dailyClose),1);
assert.equal(defaultBox(bars([2.14]),.001),.021);
assert.throws(()=>build('renko',bars([10,15]),2,{...settings,box:.00001}),/方格过小/);
assert.equal(bricks[1].close,11);

console.log(JSON.stringify({ok:true}));
