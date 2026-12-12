"""Isolated native Tk menu / real WebView2 / Store check; no production data.

Run: python tests/fib_time_webview2_probe.py <empty temporary folder>
"""
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INSPECT = """(() => {
  const api=window.AplusFibTime,kind=activeDrawingTool,own=window.fibProbe||=( {});
  const visible=o=>drawingVisibleInWorkspace(o)&&!!document.querySelector('[data-object-id="'+o.id+'"]');
  if(own.fibTrendTime?.saved&&!own.minuteStarted&&!own.stage){
    own.minuteStarted=true;const dailyId=own.fibTimeZone.id;
    if(!switchProductionTimeframe('m5',false))throw Error('native series did not provide m5');
    if(visible(userObjects.find(x=>x.id===dailyId)))throw Error('daily tool leaked into minutes');
    startTool('fibTimeZone');
    const clk=i=>placeDrawing({index:i,value:10.36,x:canvas._view.xGlobal(i),y:canvas._view.y(10.36)},false);
    clk(replayIndex);if(draftPoints.length)throw Error('last forming/stale minute accepted');
    clk(1);clk(4);const o=userObjects.at(-1);
    if(o?.fibTimeUnit!=='m5'||o.fibTimeSpan!==3||!visible(o))throw Error('failed to draw using confirmed minutes');
    const snap=api.scope(),ls=api.projections(o,snap).map(x=>x.index);
    if(api.valid(o.points,'fibTimeZone',{...snap,last:4}))throw Error('borrowed unseen successor at replay cutoff');
    if(!api.valid(o.points,'fibTimeZone',{...snap,last:5}))throw Error('confirmed minute anchors unavailable');
    if(!switchProductionTimeframe('weekly',false)||visible(o))throw Error('minute tool leaked into weekly');
    if(!switchProductionTimeframe('m5',false)||!visible(o))throw Error('matching minute history did not restore');
    if(!switchProductionTimeframe('daily',false)||visible(o))throw Error('minute tool leaked into daily');
    own.minute={id:o.id,projections:ls};savePrototypeState(true).then(()=>{own.minute.saved=!bridgeSaveFailed;});
  }else if(api.isTool(kind)&&!own[kind]&&!own.stage){
    const isTrend=kind==='fibTrendTime';
    if(isTrend)enterReplay(45);
    const coords=isTrend?[[35,10.7],[27,10.25],[31,10.65]]:[[21,10.25],[26,10.6]];
    const click=([i,v])=>placeDrawing({index:i,value:v,x:canvas._view.xGlobal(i),y:canvas._view.y(v)},false);
    // A future/free-space click must not be constrained to the last known candle.
    click([isTrend?47:bars.length+70,10.5]);if(draftPoints.length)throw Error('future anchor accepted');
    coords.forEach(click);const o=userObjects.at(-1);
    if(o?.fibTimeKind!==kind||!visible(o))throw Error('native menu failed to create visible projection '+JSON.stringify({kind,scope:api.scope().unit,source:api.scope().source,objects:userObjects.map(x=>x.fibTimeKind),draft:draftPoints.length,toast:document.querySelector('#toast')?.textContent}));
    const now=api.scope(),want=isTrend?[31,23,15]:[21,26,31];
    if(o.fibTimeSpan!==(isTrend?-8:5))throw Error('wrong signed span');
    openObjectSettings();const dlg=document.querySelector('dialog[data-fib-time-settings]');if(!dlg?.open)throw Error('settings not opened');
    dlg.querySelector('[data-field=levels]').value='0, 0';dlg.querySelector('[data-fib-apply]').click();
    if(!dlg.open||!dlg.querySelector('[role=alert]').textContent)throw Error('duplicate levels accepted');
    dlg.querySelector('[data-field=levels]').value='0, 1, 2';
    for(const k of ['fill','preset'])dlg.querySelector('[data-field='+k+']').checked=true;
    const priceField=dlg.querySelector('[data-field=price1]');priceField.value='10.47';
    dlg.querySelector('[data-fib-apply]').click();
    if(dlg.open||!o.fibTimeFill||o.points[1].value!==10.47||drawingTemplates[kind]?.fibTimeLevels.length!==3||
        JSON.stringify(api.projections(o,now).map(v=>v.index))!==JSON.stringify(want))throw Error('settings not applied '+(dlg.querySelector('[role=alert]')?.textContent||''));
    const last=o.points.length-1,orig=structuredClone(o),p=o.points[last],old=p.index;
    const to=i=>({index:i,value:p.value,x:canvas._view.xGlobal(i),y:canvas._view.y(p.value)});
    const magnet=magnetEnabled;magnetEnabled=false;
    moveObjectFromOriginal(o,orig,to(old),to(999),'point:'+last);
    if(o.points[last].index!==old)throw Error('out-of-range drag accepted');
    rememberObjects();moveObjectFromOriginal(o,orig,to(old),to(old+1),'point:'+last);magnetEnabled=magnet;
    if(o.points[last].index!==old+1)throw Error('valid handle drag rejected');
    const check=api.projections(o,now).map(v=>v.index);
    if(JSON.stringify(check)!==JSON.stringify(isTrend?[32,24,16]:[21,27,33]))throw Error('edited projection incorrect');
    own[kind]={id:o.id,projections:check};own.stage=kind+':rewind';own.key=kind;
    if(isTrend)leaveReplay(false);
    enterReplay(40);
  }else if(own.stage?.endsWith(':rewind')){
    const o=userObjects.find(x=>x.id===own[own.key].id);
    if(visible(o)||document.querySelector('[data-object-id="'+o.id+'"]')||window.aplusWorkspaceState().drawingCount!==0)throw Error('earlier cutoff exposed object');
    const countBefore=userObjects.length;removeChartObjects('drawings');
    if(userObjects.length!==countBefore)throw Error('bulk remove touched an invisible drawing');
    leaveReplay(false);if(!visible(o))throw Error('end replay failed to restore');
    window.aplusWorkspaceCommand({kind:'linkedReplay',value:'2024-01-01'});own.stage=own.key+':pending';
  }else if(own.stage?.endsWith(':pending')){
    const o=userObjects.find(x=>x.id===own[own.key].id);
    if(!document.body.classList.contains('linked-replay-pending')||visible(o)||document.querySelector('[data-object-id="'+o.id+'"]'))throw Error('pending follower leaked object');
    window.aplusWorkspaceCommand({kind:'linkedReplay',value:null});own.stage=own.key+':return';
  }else if(own.stage?.endsWith(':return')){
    const o=userObjects.find(x=>x.id===own[own.key].id);
    if(!visible(o))throw Error('failed to restore after empty timeframe');
    own.stage=null;const key=own.key;
    savePrototypeState(true).then(()=>{own[key].saved=!bridgeSaveFailed;});
  }
  return {zone:own.fibTimeZone,trend:own.fibTrendTime,minute:own.minute,stage:own.stage,tool:activeDrawingTool,agent:navigator.userAgent,workspace:chartBoot.workspace};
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
    root = ttk.Window(themename='darkly', title='Aplus synthetic Fib time acceptance')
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
        frame = pd.DataFrame(dict(date=pd.bdate_range('2026-09-01', periods=70).strftime('%Y-%m-%d'),
                                  open=10.5, close=10.5, low=10, high=11, volume=100))
        minutes=pd.DataFrame(dict(date=pd.date_range('2026-11-30 09:35', periods=24, freq='5min').strftime('%Y-%m-%d %H:%M:%S'),
            open=10.5,close=10.5,low=10,high=11,volume=100))
        code='sh.600010'
        context=dict(frame=frame, code=code, name='时间投影合成验收', timeframe='daily', context_kind='watch',
                     record=dict(source='test', adjustment='不复权'),minute_series=minutes,minute_source='腾讯分钟行情')
        slot=grid._slots[0];slot._code=code;slot._workspace_context=context;slot._show_interactive()
        host=slot._embedded
        grid._display_items=[ChartItem(code,'时间投影合成验收',None,'test','watch')]
        grid._active_slot=0;grid._refresh_active_styles()
        tools=grid.controls.drawing_tools
        wait(lambda: host.ready() and tools.ready,'Tk and WebView2 ready')
        for prop,kind in [('zone','fibTimeZone'), ('trend','fibTrendTime')]:
            tools.arrows['fib'].invoke()
            button=next(b for _,action,b in tools.popup._entries if action==kind)
            assert str(button.cget('state')) != 'disabled'
            star=next(w for w in button.master.winfo_children() if w.winfo_class()=='Button' and w!=button)
            star.invoke();assert kind in tools.favorite_selection
            tools.arrows['fib'].invoke()
            next(b for _,action,b in tools.popup._entries if action==kind).invoke()
            wait(lambda:(probe().get(prop) or {}).get('saved'), kind+' draw/settings/flush')
        wait(lambda:(probe().get('minute') or {}).get('saved'),'confirmed synthetic minute sample')
        result=probe()
        reopened=workspace_boot(Store(folder/'runtime'),{**context,'workspace':result['workspace']})['state']['objects']
        assert {o['fibTimeKind'] for o in reopened}=={'fibTimeZone','fibTrendTime'}
        assert len(reopened)==3
        minute=next(o for o in reopened if o['fibTimeUnit']=='m5')
        assert minute['id']==result['minute']['id'] and minute['points'][1]['date']=='2026-11-30 09:55:00', minute
        for o in (o for o in reopened if o['fibTimeUnit']=='daily'):
            key='zone' if o['fibTimeKind']=='fibTimeZone' else 'trend'
            assert o['id']==result[key]['id'] and o['fibTimeFill'] and o['fibTimeLevels']==[0,1,2]
            assert o['points'][1]['value']==10.47
            tools.favorite_buttons[o['fibTimeKind']].invoke()
            wait(lambda:probe().get('tool')==o['fibTimeKind'],'favorite maps to saved tool')
        print(json.dumps(dict(real_webview2=True, native_fib_menu=True, favorites=True,
            zone=result['zone']['projections'], trend=result['trend']['projections'], minute=result['minute']['projections'], persisted=len(reopened),
            invalid_then_valid_settings=True, replay_and_empty_follower=True,agent=result['agent']),ensure_ascii=False))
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
