const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assets = path.join(__dirname,'../docs/prototypes/tv-workspace');
const source = fs.readFileSync(path.join(assets,'prototype-interactions.js'),'utf8');
function extract(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0,name);
  return source.slice(start,source.indexOf('\n}',start)+2);
}

const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(assets,'chart-volume-profile.js'),'utf8'),context);
const {estimateVolumeProfile,verifiedProfileMinutes} = context.AplusVolumeProfile;
const close = (value, expected) => assert.ok(Math.abs(value-expected) < 1e-9,`${value} ≠ ${expected}`);
const range = {open:10,high:18,low:10,close:17,volume:80};
const down = {open:13,high:13,low:12,close:12,volume:20};
const result = estimateVolumeProfile([range,down],8,70);
close(result.total,100);
close(result.levels.reduce((s,x)=>s+x.total,0),100);
close(result.levels[2].up,10);
close(result.levels[2].down,20);
close(result.poc,12.5);
close(result.covered,70);
assert.ok(result.val <= result.poc && result.poc <= result.vah);
const flat = {open:12,high:12,low:12,close:12,volume:10};
const single = estimateVolumeProfile([flat]);
assert.equal(single.levels.length,1);
assert.equal(single.poc,12);
assert.equal(estimateVolumeProfile([{...flat,volume:null}]),null);
assert.equal(estimateVolumeProfile([{...flat,volume:0}]),null);

const fine = Array.from({length:5}, (_,i) => ({
  ...flat,date:`2026-11-06 09:3${i+1}:00`,
}));
const coarse = {...flat,date:'2026-11-06 09:35',volume:50};
assert.equal(verifiedProfileMinutes([coarse],fine,5,1).length,5);
assert.equal(verifiedProfileMinutes([coarse],fine.slice(1),5,1),null);
assert.equal(verifiedProfileMinutes([{...coarse,volume:49}],fine,5,1),null);
assert.equal(verifiedProfileMinutes([{...coarse,close:11}],fine,5,1),null);
assert.equal(verifiedProfileMinutes([coarse],fine.concat(fine[0]),5,1),null);

const display = [coarse,{...coarse,date:'2026-11-06 09:40',volume:700}];
const labels = [];
const marks = [];
const view = {
  left:0, width:200, right:30, top:0, plotWidth:170, plotHeight:100, candleWidth:20,
  begin:0, end:2, y:value=>80-value, xGlobal:index=>20+index*40,
};
const ctx = {
  globalAlpha:1,
  fillText(value){labels.push(value);},
  fillRect(...args){marks.push(args);},
  beginPath(){}, moveTo(){}, lineTo(){}, stroke(){},
};
Object.assign(context,{
  bars:display, activeTimeframeUnit:'m5', replayIndex:0,
  chartBoot:{live:{source:'腾讯分钟行情'},series:{m1:fine}},
  chartCoordinates:{indexForDate: (bars,date)=>bars.findIndex(row=>row.date===date)},
  chartPrice:String, periodLabel:String, registerRect(){}, registerSegment(){},drawSelectionHandles(){},
});
vm.runInContext("const volumeProfileCache = new WeakMap();"+extract('volumeProfileForRange')+extract('drawVolumeProfile'),context);
const anchored = {id:'anchored',type:'anchoredVolumeProfile',a:{index:0,date:coarse.date,value:12}};
context.drawVolumeProfile(ctx,view,anchored,false,false);
assert.ok(labels.some(label=>label.includes('估算 · m1')));
assert.equal(context.volumeProfileForRange(anchored,{start:0,end:0}).total,50);
assert.ok(marks.every(mark=>mark[0]+mark[2]<=30),'replay histogram ends at the visible candle');
assert.equal(context.volumeProfileForRange(anchored,{start:0,end:1}).sourceUnit,'m5');
assert.equal(context.volumeProfileForRange(anchored,{start:0,end:0}).total,50);
display.splice(0,1,{...display[0],volume:65});
const refreshed = context.volumeProfileForRange(anchored,{start:0,end:0});
assert.equal(refreshed.total,65,'replacement rows must invalidate the cached profile at unchanged indexes');
assert.equal(refreshed.sourceUnit,'m5','the revised bar no longer matches the finer cache');
labels.length = 0;
context.drawVolumeProfile(ctx,view,{...anchored,type:'fixedVolumeProfile',b:{index:1,date:display[1].date}},true,false);
assert.ok(labels.some(label=>label.includes('未加载锚点')));
process.stdout.write(JSON.stringify({ok:true}));
