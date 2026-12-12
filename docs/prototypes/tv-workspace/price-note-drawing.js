/* Two canonical anchors: A is the quoted price; B only positions the callout. */
window.AplusPriceNote = (() => {
  const kind='priceNote', label='价格注释', hint='请在普通时间轴的已加载价格图上放置价格点和注释框。';
  const color = (value, fallback) => /^#[0-9a-f]{6}$/i.test(value||'')?value:fallback;
  const clock = () => (typeof linkedReplayCutoff!=='undefined' && linkedReplayCutoff) ||
    (replayActive ? replayCutoffDate || bars[replayIndex]?.date : null);
  function basis(){
    const raw=/^m\d+$/.test(activeTimeframeUnit)?chartBoot.live?.adjustment||'不复权':chartBoot.adjustment;
    return ({raw:'不复权',none:'不复权',qfq:'前复权',hfq:'后复权'})[raw]||raw;
  }
  const stamp = value=>String(value||'').replace(' ','T');
  function available(o){
    if(!o||window.aplusPriceMovementCanvas?.()||!['不复权','前复权','后复权'].includes(basis())||o.priceBasis!==basis()||
        (replayActive&&!clock())||document.body.classList.contains('linked-replay-pending'))return false;
    if(o.priceNoteSource!==source())return false;
    const cutoff=clock();
    const valid=p=>p && Number.isInteger(p.index) && p.index>=0 && p.index<=replayIndex && bars[p.index] &&
      Number.isFinite(p.value) && p.value>0 &&
      chartCoordinates.indexForDate([bars[p.index]],p.date,activeTimeframeUnit)===0;
    return valid(o.a)&&valid(o.b)&&(!cutoff||
      [o.a.date,o.b.date,o.createdAtDate,o.priceNoteEditedAt||o.createdAtDate].every(t=>t&&stamp(t)<=stamp(cutoff)));
  }
  const source=()=>/^m\d+$/.test(activeTimeframeUnit)?chartBoot.live?.source||chartBoot.source:chartBoot.source;
  function anchor(i,price){
    const index=Math.round(i),row=index>=0&&index<=replayIndex?bars[index]:null;
    const cutoff=clock();
    if(!row?.date||!Number.isFinite(price)||price<=0||cutoff&&stamp(row.date)>stamp(cutoff))return null;
    return {index,value:price,date:row.date};
  }
  const distinct=(a,b)=>a.index!==b.index||a.value!==b.value;
  const canEdit=()=>!window.aplusPriceMovementCanvas?.()&&!replayPlaying&&!indicatorSettings.lock_drawings&&
    !document.body.classList.contains('linked-replay-pending')&&(!replayActive||clock())&&Boolean(source())&&
    source()!=='unknown'&&['不复权','前复权','后复权'].includes(basis());
  function start(button){
    if(!canEdit()){showToast(hint);return false;}
    exitDrawingMode();activeDrawingTool=kind;
    selectObject(null);canvas.classList.add('drawing');
    document.querySelector('[data-tool="cross"]')?.classList.remove('active');
    button?.classList.add('active');
    showToast('价格注释：先点价格，再点注释框所在位置。');renderWorkspace('overlay');return true;
  }
  function pick(point, snapPrice){
    const v=canvas._view;
    if(!canEdit()||!v||point.x<v.left||point.x>v.width-v.right||point.y<v.top||point.y>v.top+v.plotHeight){
      showToast(hint);return;
    }
    const p=!draftAnchor&&snapPrice?snapDrawingPoint(point):point;
    const next=anchor(p.index,p.value);
    if(!next){showToast(hint);return;}
    if(!draftAnchor){draftAnchor=next;draftCursor=next;renderWorkspace('overlay');return;}
    if(!distinct(draftAnchor,next)){showToast('注释框不能与价格点重合。');return;}
    const o={id:'priceNote-'+crypto.randomUUID(),type:kind,name:label,a:draftAnchor,b:next,text:'',
      priceBasis:basis(),priceNoteSource:source(),color:'#2962ff',width:2,dash:'solid',alpha:1,
      backgroundColor:'#202631',textColor:'#ecf0f5',fontSize:12,visible:true,
      createdAtIndex:replayIndex,createdAtDate:clock()||bars.at(-1).date};
    if(!available(o)){showToast(hint);return;}
    rememberObjects();userObjects.push(o);exitDrawingMode();savePrototypeState();updateObjectTree();selectObject(o.id,point.x,point.y);
  }
  function draw(ctx,v,o,draft){
    if(!o.b||(!draft&&!available(o)))return;
    const a={x:v.xGlobal(o.a.index),y:v.y(o.a.value)}, b={x:v.xGlobal(o.b.index),y:v.y(o.b.value)};
    const right=v.width-v.right,bottom=v.top+v.plotHeight;
    if([a.x,a.y,b.x,b.y].some(x=>!Number.isFinite(x))||b.x<v.left||b.x>right||b.y<v.top||b.y>bottom)return;
    const px=Number.isInteger(o.fontSize)?clamp(o.fontSize,8,24):12, h=px+12;
    // Text never becomes HTML; clipping preserves the exact price before the note.
    const text=(v.axisPrice||chartPrice)(o.a.value) + (o.text?' · '+o.text.replace(/\s+/g,' '):'');
    ctx.save();ctx.font=px+'px Segoe UI';ctx.textAlign='left';ctx.textBaseline='middle';
    const width=Math.min(Math.max(0,right-v.left),300,ctx.measureText(text).width+14);
    if(width<20){ctx.restore();return;}
    const x=clamp(b.x,v.left,right-width),y=clamp(b.y-h/2,v.top,Math.max(v.top,bottom-h));
    ctx.strokeStyle=color(o.color,'#2962ff');ctx.lineWidth=clamp(Number(o.width)||2,1,8);
    ctx.globalAlpha=draft ? .65 : (o.strokeAlpha??o.alpha??1);ctx.setLineDash(dashPattern(o.dash));
    ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();
    ctx.setLineDash([]);ctx.fillStyle=color(o.backgroundColor,'#202631');ctx.fillRect(x,y,width,h);ctx.strokeRect(x,y,width,h);
    ctx.save();ctx.beginPath();ctx.rect(x+5,y,width-10,h);ctx.clip();
    ctx.fillStyle=color(o.textColor,'#ecf0f5');ctx.fillText(text,x+7,y+h/2);ctx.restore();ctx.restore();
    if(!draft){
      registerSegment(o.id,a.x,a.y,b.x,b.y);registerRect(o.id,x,y,x+width,y+h);
      if(o.id===selectedId)drawSelectionHandles(ctx,o,a.x,a.y,b.x,b.y);
    }
  }
  function move(o,old,startAt,point,handle){
    if(!canEdit()||!available(old)||old.locked)return;
    const deltaIndex=Math.round(point.index-startAt.index),tick=Number(chartBoot.priceStep)||.01;
    const deltaPrice=Math.round((point.value-startAt.value)/tick)*tick;
    const edit=(p,k)=>{
      if(handle && handle!==k)return p;
      const candidate=handle ? (k==='a'?snapDrawingPoint(point):point) : {index:p.index+deltaIndex,value:p.value+deltaPrice};
      const n=anchor(candidate.index,candidate.value);
      if(n&&n.index===p.index)n.date=p.date;
      return n;
    };
    const a=edit(old.a,'a'),b=edit(old.b,'b');
    if(!a||!b||!distinct(a,b)){o.a=structuredClone(old.a);o.b=structuredClone(old.b);return;}
    o.a=a;o.b=b;
  }
  function finish(o,old,p){
    if(!o)return;
    const v=canvas._view;
    if(!v||p.x<v.left||p.x>v.width-v.right||p.y<v.top||p.y>v.top+v.plotHeight||!canEdit()||!available(o)){
      o.a=structuredClone(old.a);o.b=structuredClone(old.b);return;
    }
    if(o.a.date!==old.a.date||o.b.date!==old.b.date||o.a.value!==old.a.value||o.b.value!==old.b.value)edited(o);
  }
  function settings(o){
    if(!canEdit()||o.locked||!available(o))return;
    let dialog=document.querySelector('[data-price-note-dialog]');
    dialog?.close();dialog=document.createElement('dialog');dialog.dataset.priceNoteDialog=o.id;
    dialog.setAttribute('aria-label','价格注释设置');dialog.className='workspace-control price-note-dialog';
    const captured=[o.a.date,o.a.value,o.b.date,o.b.value,clock(),activeTimeframeUnit,chartBoot.sessionToken].join('|');
    function el(tag, parent, text){const n=document.createElement(tag);if(text)n.textContent=text;parent.append(n);return n;}
    function input(name,type,value){
      const wrapper=el('label',dialog,name+' '),i=el('input',wrapper);i.type=type;i.value=value;return i;
    }
    el('h3',dialog,label);
    const coords={};
    for(const [k,title] of [['a','价格锚点'],['b','注释框']]){
      const i=input(title+' K 线序号','number',o[k].index+1),p=input(title+' 价格','number',o[k].value);
      i.min=1;i.max=replayIndex+1;i.step=1;p.min=.000001;p.step='any';coords[k]=[i,p];
    }
    const note=el('textarea',el('label',dialog,'备注 '));note.maxLength=120;note.value=o.text||'';
    const line=input('线条颜色','color',color(o.color,'#2962ff')),background=input('标签背景','color',color(o.backgroundColor,'#202631'));
    const text=input('文字颜色','color',color(o.textColor,'#ecf0f5')), width=input('线宽','number',o.width||2);
    width.min=1;width.max=8;width.step=1;
    const size=input('文字字号','number',o.fontSize||12);size.min=8;size.max=24;size.step=1;
    const styleLabel=el('label',dialog,'线型 '),style=el('select',styleLabel);
    for(const [k,word] of [['solid','实线'],['dashed','虚线'],['dotted','点线']]){const op=el('option',style,word);op.value=k;}
    style.value=o.dash||'solid';
    const visible={};for(const [key,word] of [['daily','日线'],['weekly','周线'],['monthly','月线'],['minutes','分钟']]){
      const i=el('input',el('label',dialog,word+' '));i.type='checkbox';i.checked=o.visibility?.[key]!==false;visible[key]=i;
    }
    const message=el('p',dialog);message.setAttribute('role','status');
    const cancel=el('button',dialog,'取消'),apply=el('button',dialog,'确认');
    cancel.onclick=()=>dialog.close();
    apply.onclick=()=>{
      const live=[o.a.date,o.a.value,o.b.date,o.b.value,clock(),activeTimeframeUnit,chartBoot.sessionToken].join('|');
      if(live!==captured||!userObjects.includes(o)||o.locked||!canEdit()||!available(o)){message.textContent='图格或标注已变化，请重开设置。';return;}
      const resolve=k=>{
        const [i,p]=coords[k], index=Number(i.value)-1;
        if(!Number.isInteger(index))return null;
        const result=anchor(index,Number(p.value));
        if(result&&result.index===o[k].index)result.date=o[k].date;
        return result;
      };
      const a=resolve('a'),b=resolve('b');
      if(!a||!b||!distinct(a,b)||!width.checkValidity()||!size.checkValidity()||!width.value||!size.value){
        message.textContent='请填写两个不同位置的已加载 K 线及有效价格，核对线宽和字号。';return;
      }
      rememberObjects();Object.assign(o,{a,b,text:note.value.slice(0,120),color:line.value,backgroundColor:background.value,
        textColor:text.value,width:Number(width.value),fontSize:Number(size.value),dash:style.value,
        visibility:Object.fromEntries(Object.entries(visible).map(([k,i])=>[k,i.checked]))});
      edited(o);dialog.close();savePrototypeState();updateObjectTree();renderWorkspace('overlay');
    };
    dialog.addEventListener('close',()=>dialog.remove());
    document.body.append(dialog);dialog.showModal();
  }
  function edited(o){
    const at=clock()||bars.at(-1).date;
    if(stamp(at)>stamp(o.priceNoteEditedAt||o.createdAtDate))o.priceNoteEditedAt=at;
  }
  function hidden(objects){return objects.filter(o=>o.type===kind&&clock()&&!available(o));}
  let previous='';
  function sync(){
    const signature=hidden(userObjects).map(o=>o.id).join('|');
    if(signature===previous)return;
    previous=signature;updateObjectTree();
  }
  // The generic template stores object text; Price Note intentionally never enters it.
  document.addEventListener('click',event=>{
    if(!event.target.closest?.('#objectTemplate,#quickTemplate,[data-quick-control="template"],[data-template-action]')||
       objectAtSelection()?.type!==kind)return;
    event.preventDefault();event.stopImmediatePropagation();
    document.querySelector('#templateMenu')?.classList.remove('show');
    showToast('价格注释的正文独立保存，不写入模板。');
  },true);
  return {available,start,pick,draw,move,finish,settings,hidden,sync};
})();
