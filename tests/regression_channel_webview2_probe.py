"""Isolated native Tk menu / real WebView2 / Store check; no production data.

Run: python tests/regression_channel_webview2_probe.py <empty temporary folder>
"""
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INSPECT = """(() => {
  const api=window.AplusRegression,T=window.regProbe||=( {step:'idle'} );
  const item=()=>userObjects.find(o=>o.id===T.id),row=()=>document.querySelector('[data-object-id="'+T.id+'"]');
  const dlg=()=>document.querySelector('dialog[data-regression-dialog]'),field=k=>dlg().querySelector('[data-field="'+k+'"]');
  const submit=()=>dlg().querySelector('[data-reg-save]').click();
  const visible=o=>drawingVisibleInWorkspace(o)&&!!row(),phase=(x)=>{T.step=x;T.since=Date.now();};
  const applyRows=(rows)=>{
    const original=chartBoot.series;const series={daily:structuredClone(rows)};
    for(const unit of ['weekly','monthly'])series[unit]=AplusChartIndicators.aggregate(rows,unit);
    return window.aplusApplyHistory({identity:chartBoot.identity,symbol:chartBoot.symbol,source:chartBoot.source,
      adjustment:chartBoot.adjustment,contextKind:'watch',strategyType:'',timeframe:'daily',series,
      seriesCloseDates:Object.fromEntries(Object.entries(series).map(([k,rs])=>[k,Object.fromEntries(rs.map(r=>[r.date,r.date]))])),
      axisDates:structuredClone(chartBoot.axisDates),regressionRecord:null});
  };
  if(T.step==='idle'&&activeDrawingTool==='regressionTrend'){
    enterReplay(31);
    T.initial=structuredClone(chartBoot.series.daily);
    for(const i of [35,24,20])placeDrawing({index:i,value:11,x:canvas._view.xGlobal(i),y:canvas._view.y(11)},false);
    phase('create');
  }else if(T.step==='create'){
    const o=userObjects.find(x=>x.type==='regressionTrend');
    if(o){T.id=o.id;const s=api.status(o);if(s.state!=='ready'||!visible(o))throw Error('created invisible '+s.state);
      if(Math.abs(s.fit.slope-1.3)>1e-10||Math.abs(s.fit.sigma-Math.sqrt(1.02))>1e-10||o.a.index!==20||o.b.index!==24)
        throw Error('native OLS differs '+JSON.stringify(s.fit));
      T.original=s.fit;openObjectSettings();field('lower').value='-1';submit();phase('badOpt');}
  }else if(T.step==='badOpt'&&!dlg().querySelector('[data-reg-save]').disabled){
    if(!dlg().querySelector('[role=alert]').textContent)throw Error('bad deviation accepted');
    field('lower').value='1';field('upper').value='3';field('extend').checked=true;submit();phase('opt');
  }else if(T.step==='opt'&&!dlg()){
    const o=item();if(o.regression.upper!==3||o.regression.lower!==1||!o.regression.extend)throw Error('settings not applied');
    leaveReplay(false);enterReplay(30);if(visible(o)||row()||window.aplusWorkspaceState().drawingCount!==0)throw Error('blind cutoff leaked');
    removeChartObjects('drawings');if(!item())throw Error('blind bulk delete touched hidden drawing');
    leaveReplay(false);
    switchProductionTimeframe('weekly',false);if(visible(o)||row())throw Error('weekly should not reuse daily regression');
    switchProductionTimeframe('daily',false);if(!visible(o))throw Error('daily did not restore');
    T.changed=structuredClone(T.initial);T.changed[21].close+=1;
    if(!applyRows(T.changed))throw Error('native history refresh failed');phase('revised');
  }else if(T.step==='revised'&&api.status(item()).state==='changed'){
    if(visible(item())||!row()?.querySelector('[data-reg-refit]'))throw Error('stale fit shown, or no explicit refit');
    row().querySelector('[data-reg-refit]').click();submit();phase('noConsent');
  }else if(T.step==='noConsent'&&dlg()&&!dlg().querySelector('[data-reg-save]').disabled){
    if(!dlg().querySelector('[role=alert]').textContent.includes('勾选'))throw Error('revision was not refused');
    field('refit').checked=true;submit();phase('refit');
  }else if(T.step==='refit'&&!dlg()&&api.status(item()).state==='ready'){
    const s=api.status(item());if(s.fit.hash===T.original.hash||Math.abs(s.fit.slope-1.2)>1e-9)throw Error('refit wrong '+JSON.stringify(s.fit));
    T.revised=s.fit;T.day=T.changed[21].date;if(!applyRows(T.changed.filter((_,i)=>i!==22)))throw Error('gap refresh failed');
    phase('missing');
  }else if(T.step==='missing'&&api.status(item()).state==='bad'){
    if(visible(item())||!api.status(item()).error.includes('交易日'))throw Error('missing day interpolated');
    if(!applyRows(T.changed))throw Error('restoration failed');phase('restore');
  }else if(T.step==='restore'&&api.status(item()).state==='ready'){
    const o=item();if(!visible(o))throw Error('correct original source segment failed to restore');
    window.aplusWorkspaceCommand({kind:'linkedReplay',value:'2024-01-01'});phase('linked');
  }else if(T.step==='linked'){
    if(!document.body.classList.contains('linked-replay-pending')||visible(item())||row())throw Error('empty linked pane leaked');
    window.aplusWorkspaceCommand({kind:'linkedReplay',value:null});phase('live');
  }else if(T.step==='live'&&api.status(item()).state==='ready'){
    phase('done');savePrototypeState(true).then(()=>{T.saved=!bridgeSaveFailed;});
  }
  if(T.step!=='idle'&&T.step!=='done'&&Date.now()-T.since>10000){
    throw Error('probe stalled '+T.step+' '+JSON.stringify({scope:api.scope().error,state:item()&&api.status(item()).state,
      msg:item()&&api.status(item()).error,tool:activeDrawingTool,period:activeTimeframeUnit,toast:document.querySelector('#toast')?.textContent,ui:dlg()?.innerText}));}
  return {step:T.step,saved:T.saved,id:T.id,first:T.original,second:T.revised,day:T.day,tool:activeDrawingTool,
    workspace:chartBoot.workspace,agent:navigator.userAgent};
})()"""


def run(folder):
    import pandas as pd
    import tkinter as tk
    import ttkbootstrap as ttk
    from gui.chart_bridge import workspace_boot
    from gui.chart_embed import atomic_json, read_notification
    from gui.chart_items import ChartItem
    from gui.chart_panel import ChartGrid, ChartPanel
    from workbench import process_entry
    from workbench.store import Store

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()): raise ValueError('Use a new, empty test folder')
    store = Store(folder/'runtime')
    process_entry.chart_command = lambda session: [sys.executable, '-u', __file__, '--child', str(session)]
    original = tk.Toplevel.deiconify
    def hidden(window):
        window.attributes('-alpha', 0)
        return original(window)
    tk.Toplevel.deiconify = hidden
    tk.Misc.focus_force = lambda _self: None
    root = ttk.Window(themename='darkly', title='Aplus synthetic OLS acceptance')
    root.attributes('-alpha', 0);root.geometry('1100x800+30000+30000')
    # Keep the software on the supplied synthetic transport: normal watch lists
    # run a real Tencent poller even outside the market session.
    ChartPanel._accept_intraday = lambda self, *args, **kwargs: None
    grid = ChartGrid(root, store, interactive=True);grid.pack(fill='both', expand=True)
    host = None

    def wait(check, label, seconds=35):
        deadline = time.monotonic()+seconds
        while not check():
            root.update()
            if time.monotonic() > deadline: raise RuntimeError(label)
            time.sleep(.03)
        root.update()

    def probe():
        token = str(time.monotonic_ns())
        atomic_json(host.session.with_suffix('.probe-input.json'), dict(id=token, token=host.token, op='inspect'))
        def receive(): return read_notification(host.session.with_suffix('.probe-reply.json')) or {}
        wait(lambda: receive().get('id') == token, 'WebView2 test reply')
        result = receive()
        if result.get('error'): raise RuntimeError(result['error'])
        return result['data']

    try:
        from workbench.exchange_calendar import is_trading_day
        days=[d.date().isoformat() for d in pd.date_range('2026-09-01','2026-11-30') if is_trading_day(d.date())]
        ys=[12+(i%5)*.07 for i in range(len(days))];ys[20:25]=[10,11,10,14,15]
        frame=pd.DataFrame(dict(date=days,open=[v-.25 for v in ys],close=ys,low=[v-1 for v in ys],
                                high=[v+2 for v in ys],volume=100))
        code='sh.600010'
        context=dict(frame=frame,code=code,name='回归合成验收',timeframe='daily',context_kind='watch',
                     record=dict(source='fixture',adjustment='不复权'))
        slot=grid._slots[0];slot._code=code;slot._workspace_context=context;slot._show_interactive()
        host=slot._embedded
        grid._display_items=[ChartItem(code,'回归合成验收',None,'test','watch')]
        grid._active_slot=0;grid._refresh_active_styles()
        tools=grid.controls.drawing_tools
        wait(lambda: host.ready() and tools.ready,'Tk and WebView2 ready')
        kind='regressionTrend';tools.arrows['trend'].invoke()
        button=next(b for _,action,b in tools.popup._entries if action==kind)
        assert str(button.cget('state'))!='disabled'
        star=next(w for w in button.master.winfo_children() if w.winfo_class()=='Button' and w!=button)
        star.invoke();assert kind in tools.favorite_selection
        tools.arrows['trend'].invoke()
        next(b for _,action,b in tools.popup._entries if action==kind).invoke()
        wait(lambda:probe().get('saved'),'regression native draw/revision/flush',65)
        result=probe();revised=frame.copy();revised.loc[revised.date==result['day'],'close']+=1
        reopened=workspace_boot(Store(folder/'runtime'),{**context,'frame':revised,'workspace':result['workspace']})['state']['objects']
        assert len(reopened)==1 and reopened[0]['id']==result['id'] and reopened[0]['regression']['hash']==result['second']['hash']
        assert reopened[0]['regression']['upper']==3 and reopened[0]['regression']['lower']==1
        tools.favorite_buttons[kind].invoke();wait(lambda:probe().get('tool')==kind,'native favorite activates same tool')
        print(json.dumps(dict(real_webview2=True,native_trend_menu=True,favorite=True,persisted=True,
            original={k:result['first'][k] for k in ('left','right','slope','sigma','r','count')},
            revised_slope=result['second']['slope'],refused_missing_and_unapproved_revision=True,
            blind_and_empty_follower=True,agent=result['agent']),ensure_ascii=False))
    finally:
        if host is not None and not host.closed():
            host.request_close();wait(host.closed,'test chart natural exit',30)
        root.destroy()


if __name__=='__main__':
    if sys.argv[1]=='--child':
        import workspace_toolbar_probe
        workspace_toolbar_probe.INSPECT=INSPECT
        workspace_toolbar_probe.child(sys.argv[2])
    else:
        run(sys.argv[1])
