// Run inside a real production chart (WebView2 or Chromium), never as a mock.
(() => {
  const saved=structuredClone(indicatorSettings.technical_studies||{});
  function ensure(value,reason){if(!value)throw Error(reason);}
  try {
    indicatorSettings.technical_studies={};renderWorkspace();
    for (const kind of ['sma','wma','bollinger','obv','mfi','dmi','williams','stochRsi','supertrend']) {
      document.querySelector('[title="技术指标"]').click();
      const def=AplusTechnicalStudies.definitions[kind];
      const choice=[...document.querySelectorAll('#chartControlBody button')].find(b=>b.textContent===def.label);
      ensure(choice && choice.getClientRects().length,kind+' missing from live menu');choice.click();
      const form=document.querySelector('#chartControlBody form');
      ensure(form && form.getClientRects().length,kind+' form unavailable');
      if(kind==='bollinger') {form.elements.factor.value=1.5;form.elements.namedItem('length').value=3;}
      form.requestSubmit();ensure(indicatorSettings.technical_studies[kind]?.enabled,kind+' not enabled');
    }
    const snap=()=>canvas._view.technicalPanes;
    ensure(snap().length===9,'missing or suppressed small panes');
    ensure(snap().every((p,i,all)=>i===0 || p.top===all[i-1].bottom),'pane gap or overlap');
    const wm=snap().find(p=>p.id==='wma'), rect=canvas.getBoundingClientRect();
    const click=(pane,label)=>{
      const view=canvas._view;
      canvas.dispatchEvent(new MouseEvent('contextmenu',{clientX:rect.left+view.xGlobal(view.end-1),clientY:rect.top+pane.top+2,
        button:2,bubbles:true,cancelable:true}));
      const b=[...document.querySelectorAll('#plotContextMenu.show button')].find(b=>b.textContent===label);
      ensure(b,label+' not available');b.click();
    };
    click(wm,'上移副图');ensure(snap()[0].id==='wma','reorder did not apply');
    click(snap()[0],'收起副图');ensure(snap()[0].collapsed,'did not collapse');
    const readings=aplusTechnicalPanes.readouts(), csv=collectChartData(), idx=csv.rows.length-1;
    ensure(idx>=3,'too few real rows to exercise rolling values');
    const b=bollinger=>readings.find(x=>x.label.includes('BB 独立布林带 · '+bollinger));
    const mid=b('中轨'),upper=b('上轨'),lower=b('下轨');
    const vals=bars.slice(idx-2,idx+1).map(x=>x.close), avg=vals.reduce((a,b)=>a+b)/3;
    const sigma=Math.sqrt(vals.reduce((a,v)=>a+(v-avg)**2,0)/3);
    ensure(Math.abs(mid.values[idx]-avg)<1e-8 && Math.abs(upper.values[idx]-avg-1.5*sigma)<1e-8 &&
      Math.abs(lower.values[idx]-avg+1.5*sigma)<1e-8,'chart Bollinger math '+JSON.stringify({idx,values:vals,avg,sigma,shown:[mid.values[idx],upper.values[idx],lower.values[idx]],n:bars.length,replayIndex,options:indicatorSettings.technical_studies.bollinger,exported:csv.rows[idx].slice(0,6)}));
    ensure(readings.length===15,'wrong number of catalog plots: '+readings.length);
    ensure(readings.every(x=>csv.indicators.includes(x.label) && csv.rows[idx][10+csv.indicators.indexOf(x.label)]===(x.values[idx]??null)),'CSV vs pane divergence');
    window.aplusChartDataWindow.open(idx);
    const shown=Object.fromEntries([...document.querySelectorAll('#chartDataValues>div')]
      .map(el=>[el.firstElementChild.textContent,el.lastElementChild.textContent]));
    ensure(readings.every(x=>shown[x.label]===(Number.isFinite(x.values[idx])?String(x.values[idx]):'—')),'hover vs pane divergence');
    document.querySelector('#closeChartDataWindow').click();
    ensure(snap()[0].collapsed && readings.some(x=>x.label.startsWith('WMA')),'collapse dropped data');
    click(snap()[0],'展开副图');ensure(!snap()[0].collapsed,'did not unfold');
    return true;
  } finally {
    indicatorSettings.technical_studies=saved;renderWorkspace();savePrototypeState();
  }
})()