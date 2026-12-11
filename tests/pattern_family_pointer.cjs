/* Optional real Chromium pointer test for an isolated Aplus fixture page (no user browser profile). */
'use strict';
const fs=require('node:fs'),path=require('node:path'),{pathToFileURL}=require('node:url');
const {spawn}=require('node:child_process'),assert=require('node:assert/strict');
const [binary,page,annotation]=process.argv.slice(2);
if(!binary||!page)throw Error('Usage: node pattern_family_pointer.cjs <Chromium executable> <isolated fixture index.html>');
const profile=fs.mkdtempSync(path.join(path.dirname(page),'isolated-pointer-profile-'));
const child=spawn(binary,['--headless=new','--disable-background-networking','--disable-sync','--no-first-run',
  '--disable-default-apps','--disable-extensions','--no-default-browser-check','--remote-debugging-pipe',
  '--user-data-dir='+profile,'--window-size=1180,850','about:blank'],
  {stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,msg){for(let i=0;i<160;i++){const x=await fn();if(x)return x;await delay(100);}throw Error(msg);}
let seq=0,requests=new Map(),stash=Buffer.alloc(0);
const timer=setTimeout(()=>{for(const [,no] of requests.values())no(Error('isolated input test timed out'));child.kill();},30000);
child.stdio[4].on('data',data=>{
  stash=Buffer.concat([stash,data]);let at;
  while((at=stash.indexOf(0))>=0){
    const m=JSON.parse(stash.subarray(0,at).toString('utf8'));stash=stash.subarray(at+1);
    if(m.id&&requests.has(m.id)){const [ok,no]=requests.get(m.id);requests.delete(m.id);
      m.error?no(Error(m.error.message)):ok(m.result);}
  }
});
child.on('exit',()=>{for(const [,no] of requests.values())no(Error('isolated browser closed'));requests.clear();});
const send=(method,params={},sessionId)=>new Promise((res,rej)=>{
  const id=++seq;requests.set(id,[res,rej]);child.stdio[3].write(JSON.stringify({id,method,params,sessionId})+'\0');
});
(async()=>{
  const {targetId}=await send('Target.createTarget',{url:pathToFileURL(page).href});
  const {sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
  const call=(method,params={})=>send(method,params,sessionId);
  const expr=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;};
  const mouse=(type,pt,held=false)=>call('Input.dispatchMouseEvent',{type,x:pt.x,y:pt.y,button:type==='mouseMoved'?'none':'left',
    buttons:held?1:0,clickCount:1});
  const coords=(i,price)=>expr('(()=>{const v=canvas._view,r=canvas.getBoundingClientRect();return {x:r.left+v.xGlobal('+i+'),y:r.top+v.y('+price+')}})()');
  try{await until(()=>expr('typeof window.aplusWorkspaceCommand==="function" && typeof canvas!=="undefined" && !!canvas._view'),'chart ready');}
  catch(e){throw Error('chart ready: '+JSON.stringify(await expr("({href:location.href,title:document.title,stage:document.readyState,canvasN:document.querySelectorAll('canvas').length,cmd:typeof window.aplusWorkspaceCommand,c:typeof canvas,chart:typeof chartBoot,loaded:document.scripts.length,summary:document.body.innerText.slice(0,180)})")));}
  await expr("window.aplusWorkspaceCommand({kind:'magnetMode',value:'off'})");
  // Optional interoperability check against the production annotation exporter
  // of another verified branch. Only the native file-dialog receiver is stubbed.
  if(annotation){
    await expr(`(()=>{if(!document.getElementById('exportChartAnnotationsButton')){
      const el=document.createElement('button');el.id='exportChartAnnotationsButton';document.body.append(el);}
      window.pywebview={api:{save_chart_annotations:async d=>{window.receivedAnnotations=d;return {ok:true,count:d.objects.length}}}};})()`);
    await expr(fs.readFileSync(annotation,'utf8'));
  }
  const exportItems=async()=>{await expr("window.receivedAnnotations=null;window.aplusExportAnnotations()");
    return await expr("window.receivedAnnotations?.objects||[]");};
  const output={};
  for(const [kind,prices] of Object.entries({abcd:[10.1,10.8,10.4,10.7],headShoulders:[10.1,10.65,10.32,10.89,10.36,10.72,10.16]})){
    assert.equal(await expr(`window.aplusWorkspaceCommand({kind:'tool',value:${JSON.stringify(kind)}})`),true);
    const start=kind==='abcd'?14:36;
    for(const [j,price] of prices.entries()){
      const p=await coords(start+j*3,price);await mouse('mouseMoved',p);await mouse('mousePressed',p,true);await mouse('mouseReleased',p);
    }
    const obj=await expr('structuredClone(userObjects.at(-1))');
    assert.equal(obj?.path_pattern,kind);assert.equal(obj.points.length,prices.length);
    const i=kind==='abcd'?2:5,old=obj.points[i],dest=old.value+.07;const traces=[];
    const drag=async price=>{const a=await coords(old.index,old.value),b=await coords(old.index,price);
      await mouse('mouseMoved',a);await delay(80);
      traces.push(await expr(`(()=>{const e=document.elementFromPoint(${a.x},${a.y}),r=canvas.getBoundingClientRect(),h=hitRegion(${a.x}-r.left,${a.y}-r.top);return {tag:e?.id||e?.className,hit:[h?.id,h?.handle],selectedId,canvasBox:[r.left,r.top],from:${JSON.stringify(a)},to:${JSON.stringify(b)}}})()`));
      await mouse('mousePressed',a,true);traces.push(await expr('gesture?.mode'));
      for(const t of [.3,.65,1])await mouse('mouseMoved',{x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t},true);
      await delay(60);traces.push(await expr('({mode:gesture?.mode,moved:gesture?.moved,price:userObjects.at(-1).points.map(p=>p.value)})'));await mouse('mouseReleased',b);await delay(120);};
    // The canvas uses the same geometry/handle hit map as the production host.
    await drag(dest);
    const moved=await expr('structuredClone(userObjects.at(-1))');assert.equal(moved.points[i].index,old.index);
    assert(moved.points[i].value>old.value && Math.abs(moved.points[i].value-dest)<.012,JSON.stringify([old,moved.points[i],dest,traces]));
    await expr("document.querySelector('#undoAction').click()");
    assert.equal(await expr('userObjects.at(-1).points['+i+'].value'),old.value);
    await expr("document.querySelector('#redoAction').click()");
    assert.equal(await expr('userObjects.at(-1).points['+i+'].value'),moved.points[i].value);
    if(annotation){const matching=(await exportItems()).find(o=>o.id===obj.id);
      assert.equal(matching?.name,kind==='abcd'?'ABCD 形态':'头肩形态');
      assert.deepEqual(matching.anchors.map(a=>[a.time,a.price]),moved.points.map(p=>[p.date,p.value]));}
    await expr('enterReplay('+obj.points.at(-2).index+')');
    assert.equal(await expr('drawingVisibleInWorkspace(userObjects.at(-1))'),false);
    if(annotation)assert.equal((await exportItems()).some(o=>o.id===obj.id),false);
    await expr('leaveReplay(false)');
    output[kind]={points:obj.points.length,movedFrom:old.value,movedTo:moved.points[i].value,undoRedo:true,futureHidden:true,...(annotation?{exportedAnchors:prices.length,blindExportHidden:true}:{})};
  }
  console.log(JSON.stringify(output));
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{clearTimeout(timer);child.kill();});
