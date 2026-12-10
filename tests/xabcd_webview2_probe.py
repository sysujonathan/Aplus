"""Opt-in Windows Tk menu -> real embedded WebView2 -> isolated Store acceptance.

Run: python tests/xabcd_webview2_probe.py <new empty temporary directory>.
The WebView child reuses the project's existing isolated inspection transport.
"""
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INSPECT = """(() => {
  const shapes={xabcd:[10.1,10.8,10.4,10.7,10.2],abcd:[10.1,10.8,10.4,10.7],
    headShoulders:[10.1,10.65,10.32,10.89,10.36,10.72,10.16]};
  if (Object.hasOwn(shapes,activeDrawingTool) && !window.xabcdProbeDone && !window.patternProbePhase) {
    const tool=activeDrawingTool, sample=shapes[tool],at=20;
    sample.forEach((price,i)=>{
      placeDrawing({index:at+i*4,value:price,x:120+i*40,y:150},false);
    });
    const object=userObjects.at(-1);
    if(object?.path_pattern!==tool || object.points.length!==sample.length)throw Error('native menu did not place all points');
    if(tool!=='xabcd'){
      const i=tool==='abcd'?2:5, q=object.points[i], bad=tool==='abcd'?10.81:10.96;
      const to=value=>({index:q.index,value,x:canvas._view.xGlobal(q.index),y:canvas._view.y(value)});
      const original=structuredClone(object);
      // Geometry validation is tested with free positioning. Magnet behavior
      // is a separate tool: a nearby H/L/C could otherwise replace this price.
      const magnetBefore=magnetEnabled;magnetEnabled=false;
      moveObjectFromOriginal(object,original,to(q.value),to(bad),'point:'+i);
      if(JSON.stringify(object.points)!==JSON.stringify(original.points))throw Error('invalid pivot move was accepted');
      moveObjectFromOriginal(object,original,to(q.value),to(q.value+.02),'point:'+i);
      if(Math.abs(object.points[i].value-q.value-.02)>1e-6)throw Error('valid pivot move failed '+JSON.stringify({old:q,after:object.points[i],
        rounded:snapDrawingPoint(to(q.value+.02)),tick:chartBoot.priceStep}));
      magnetEnabled=magnetBefore;stampPatternEdit(object);savePrototypeState();window.patternEditsVerified=true;
    }
    const beforeLast=object.points.at(-2).index;
    enterReplay(beforeLast);
    if(drawingVisibleInWorkspace(object) || document.querySelector('[data-object-id="'+object.id+'"]'))
      throw Error('blind replay exposed future pattern');
    leaveReplay(false);
    window.patternProbeId=object.id;window.patternProbePhase='pending';
    window.aplusWorkspaceCommand({kind:'linkedReplay',value:'2024-01-01'});
    if(drawingVisibleInWorkspace(object))throw Error('synchronous lookup accepted pending pane');
  }else if(window.patternProbePhase==='pending'){
    const object=userObjects.find(o=>o.id===window.patternProbeId);
    if(!document.body.classList.contains('linked-replay-pending') || drawingVisibleInWorkspace(object) ||
        document.querySelector('[data-object-id="'+object.id+'"]'))throw Error('empty linked pane exposed old shape');
    window.patternProbePhase='live';window.aplusWorkspaceCommand({kind:'linkedReplay',value:null});
  }else if(window.patternProbePhase==='live'){
    const object=userObjects.find(o=>o.id===window.patternProbeId);
    if(!drawingVisibleInWorkspace(object) || !document.querySelector('[data-object-id="'+object.id+'"]'))
      throw Error('returning from an empty linked pane failed to restore live shapes');
    window.xabcdProbeDone=object.id;window.patternProbePhase=null;
    savePrototypeState(true).then(()=>{window.xabcdProbeSaved=!bridgeSaveFailed;});
  }
  return {done:window.xabcdProbeDone, saved:window.xabcdProbeSaved, active:activeDrawingTool,
    points:userObjects.find(o=>o.id===window.xabcdProbeDone)?.points,identity:chartBoot.identity,
    editsVerified:!!window.patternEditsVerified,agent:navigator.userAgent,workspace:chartBoot.workspace};
})()"""


def run(folder,kind='xabcd'):
    assert kind in ('xabcd','abcd','headShoulders')
    import pandas as pd
    import ttkbootstrap as ttk
    from gui.chart_bridge import workspace_boot
    from gui.chart_embed import atomic_json, read_notification
    from gui.chart_items import ChartItem
    from gui.chart_panel import ChartGrid
    from workbench import process_entry
    from workbench.store import Store

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError('Provide a new, empty temporary directory')
    store = Store(folder/'runtime')
    process_entry.chart_command = lambda session: [sys.executable, '-u', str(Path(__file__).resolve()), '--child', str(session)]
    # Keep the synthetic window and popup invisible/offscreen on the user's desktop.
    # Menu commands are invoked through their real widgets; no keyboard focus is needed.
    import tkinter as tk
    original_deiconify = tk.Toplevel.deiconify
    def invisible_popup(window):
        window.attributes('-alpha', 0)
        return original_deiconify(window)
    tk.Toplevel.deiconify = invisible_popup
    tk.Misc.focus_force = lambda _self: None
    root = ttk.Window(themename='darkly', title='Aplus XABCD synthetic acceptance')
    root.attributes('-alpha', 0)
    root.geometry('1100x800+30000+30000')
    grid = ChartGrid(root, store, interactive=True)
    grid.pack(fill='both', expand=True)
    host = None

    def wait(fn, label, seconds=35):
        until = time.monotonic()+seconds
        while not fn():
            root.update()
            if time.monotonic() > until: raise RuntimeError(label)
            time.sleep(.03)
        root.update()

    def probe():
        stamp = str(time.monotonic_ns())
        atomic_json(host.session.with_suffix('.probe-input.json'), dict(id=stamp, token=host.token, op='inspect'))
        receive = lambda: read_notification(host.session.with_suffix('.probe-reply.json')) or {}
        wait(lambda: receive().get('id')==stamp, 'WebView probe reply')
        result=receive()
        if result.get('error'): raise RuntimeError(result['error'])
        return result['data']

    try:
        dates = pd.bdate_range('2026-09-01', periods=70).strftime('%Y-%m-%d')
        frame = pd.DataFrame(dict(date=dates,open=10.5,close=10.5,low=10,high=11,volume=100))
        code='sh.600010'
        context=dict(frame=frame,code=code,name='XABCD 合成验收',timeframe='daily',context_kind='watch',
                     record=dict(source='test',adjustment='不复权'))
        slot=grid._slots[0];slot._code=code;slot._workspace_context=context;slot._show_interactive()
        host=slot._embedded
        grid._display_items=[ChartItem(code,'XABCD 合成验收',None,'test','watch')]
        grid._active_slot=0;grid._refresh_active_styles()
        tools=grid.controls.drawing_tools
        wait(lambda: host.ready() and tools.ready,'Tk and WebView2 ready')
        tools.arrows['patterns'].invoke()
        rows=tools.popup._entries
        button=next(b for _,action,b in rows if action==kind)
        assert str(button.cget('state'))!='disabled'
        assert all(str(b.cget('state'))=='disabled' for _,action,b in rows if action is None)
        # Use the real favorite star widget, not a mutation of the preference.
        star=next(w for w in button.master.winfo_children() if w.winfo_class()=='Button' and w!=button)
        star.invoke()
        assert kind in tools.favorite_selection
        tools.arrows['patterns'].invoke()
        next(b for _,action,b in tools.popup._entries if action==kind).invoke()
        wait(lambda: probe().get('saved'), 'XABCD draw/flush')
        result=probe()
        reopened=workspace_boot(Store(folder/'runtime'),{**context,'workspace':result['workspace']})['state']['objects']
        assert len(reopened)==1 and result['done']==reopened[0]['id']
        assert reopened[0]['path_pattern']==kind and reopened[0]['points']==result['points'], (kind,reopened[0]['path_pattern'],reopened[0]['points'],result['points'])
        if kind!='xabcd': assert result['editsVerified']
        tools.favorite_buttons[kind].invoke()
        wait(lambda: probe().get('active')==kind,'native favorite used the same tool')
        print(json.dumps(dict(real_webview2=True, native_pattern_menu=True, favorite=True,
                              kind=kind, points=len(reopened[0]['points']), persisted_id=result['done'],
                              valid_edit_and_invalid_refusal=result['editsVerified'],
                              hidden_in_replay=True, linked_empty_then_restore=True, agent=result['agent']),ensure_ascii=True))
    finally:
        if host is not None and not host.closed():
            host.request_close()
            wait(host.closed,'XABCD isolated chart natural exit',30)
        root.destroy()


def pointer_fixture(folder):
    """Prepare a local production chart with synthetic prices for real pointer checks."""
    import pandas as pd
    from gui.chart_bridge import workspace_boot
    from gui.chart_shell import _materialize_page
    from workbench.store import Store
    folder=Path(folder).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError('Use a new empty temporary directory')
    st=Store(folder/'runtime')
    frame=pd.DataFrame(dict(date=pd.bdate_range('2026-09-01',periods=70).strftime('%Y-%m-%d'),open=10.5,close=10.5,low=10,high=11,volume=100))
    boot=workspace_boot(st,dict(frame=frame,code='sh.600010',name='几何样本',timeframe='daily',
                        record=dict(source='fixture',adjustment='不复权'),
                        workspace=dict(layout='pointer-test',pane='0',defaultScope='pane',active=True)))
    page,_=_materialize_page(folder/'page.json',boot)
    print(page)


if __name__=='__main__':
    if sys.argv[1]=='--child':
        import workspace_toolbar_probe
        workspace_toolbar_probe.INSPECT=INSPECT
        workspace_toolbar_probe.child(sys.argv[2])
    elif sys.argv[1]=='--pointer-fixture':
        pointer_fixture(sys.argv[2])
    else:
        run(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else 'xabcd')
