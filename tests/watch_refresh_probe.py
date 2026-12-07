"""Real WebView + production IPC, synthetic runtime only (standalone child)."""
import json
from pathlib import Path
import sys
import threading
import time
import traceback
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def run(folder):
    import pandas as pd
    import webview
    from gui.chart_bridge import workspace_boot
    from gui.chart_embed import ChartSessionBridge, atomic_json, read_notification, run_embedded_transport
    from gui.chart_shell import _materialize_page
    from workbench.store import Store
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    store=Store(folder/'runtime')
    frame=pd.DataFrame(dict(date=pd.bdate_range('2026-09-01',periods=42).strftime('%Y-%m-%d'),
                            open=1.2,high=1.3,low=1.1,close=1.25,volume=100))
    context=dict(frame=frame,code='sz.159570',timeframe='daily',context_kind='watch',
                 record=dict(source='baostock',adjustment='不复权'))
    workspace = '--workspace' in sys.argv
    if workspace:
        context['workspace']={'layout':'native-test','pane':'0','defaultScope':'pane'}
    boot=workspace_boot(store,context);boot['sessionToken']=1
    session=folder/'session.json';page,_=_materialize_page(session,boot)
    bridge=ChartSessionBridge(store,boot,lambda b:_materialize_page(session,b));bridge.active_token=1
    window=webview.create_window('Aplus isolated watch refresh probe',page.as_uri(),js_api=bridge,hidden=True)
    done=threading.Event();failures=[]
    def check(expression):
        value=window.evaluate_js(expression)
        if not value:raise AssertionError(expression)
        return value
    def wait(expression):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            assert not failures,failures
            if window.evaluate_js(expression):return
            time.sleep(.05)
        raise AssertionError('WebView wait: '+expression)
    def wait_notification(path, matches):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            assert not failures,failures
            value=read_notification(path)
            if value and matches(value):return value
            time.sleep(.05)
        raise AssertionError(f'Notification did not arrive: {path.name}')
    def probe():
        transport=None
        try:
            assert window.events.loaded.wait(15)
            wait("typeof window.aplusApplyHistory === 'function'")
            evaluations=[]
            workspace_commands=[]
            original_eval=window.evaluate_js
            def evaluate(script):
                if 'window.aplusApplyHistory(' in script:evaluations.append(script)
                if 'window.aplusWorkspaceCommand?.(' in script:workspace_commands.append(script)
                return original_eval(script)
            window.evaluate_js=evaluate
            def transport_run():
                try:run_embedded_transport(window,bridge,session,0,native=SimpleNamespace(fit=lambda:not done.is_set()))
                except Exception:
                    failures.append(traceback.format_exc())
                    done.set()
            transport=threading.Thread(target=transport_run);transport.start()
            minutes=[dict(date=f'2026-10-30 10:{n:02d}',open=1.2,high=1.3,low=1.1,close=1.25,volume=100)
                     for n in range(0,60,5)]
            atomic_json(session.with_suffix('.live.json'),dict(id='minutes',token=1,series={'m5':minutes},
                        live={'source':'腾讯分钟行情','asof':minutes[-1]['date']}))
            wait("chartBoot.series.m5?.length === 12")
            check("switchProductionTimeframe('m5',false)")
            window.evaluate_js('viewCount=6;viewOffset=3;priceZoom=1.6;')
            fresh=frame.copy();fresh.loc[len(fresh)]=['2026-10-30',1.2,1.3,1.1,1.25,100]
            new=workspace_boot(store,dict(context,frame=fresh))
            atomic_json(session.with_suffix('.history.json'),dict(id='daily-later',token=1,boot=new))
            wait("chartBoot.latest.date === '2026-10-30'")
            check("activeTimeframeUnit==='m5' && bars.length===12 && viewOffset===3 && priceZoom===1.6")
            check("chartBoot.live.source==='腾讯分钟行情'")
            check("switchProductionTimeframe('daily',false) && bars.at(-1).date==='2026-10-30'")
            check("switchProductionTimeframe('m5',false) && bars.length===12")
            assert bridge.current.rows[-1]['date']=='2026-10-30'
            # A genuine JS refusal gets one terminal receipt, never a 100ms loop.
            bad=json.loads(json.dumps(new));bad['series']['daily'][-1]['low']=999
            atomic_json(session.with_suffix('.history.json'),dict(id='bad-history',token=1,boot=bad))
            receipt=session.with_suffix('.history-status.json')
            def wait_receipt(identity):
                return wait_notification(receipt,lambda value:value.get('id')==identity)
            assert wait_receipt('bad-history')['accepted'] is False
            count=len(evaluations);time.sleep(.35)
            assert len(evaluations)==count
            check("activeTimeframeUnit==='m5' && bars.length===12 && chartBoot.latest.date==='2026-10-30'")
            window.evaluate_js('window.savedHistoryHandler=window.aplusApplyHistory;window.aplusApplyHistory=undefined;')
            atomic_json(session.with_suffix('.history.json'),dict(id='missing-handler',token=1,boot=new))
            assert wait_receipt('missing-handler')['accepted'] is False
            count=len(evaluations);time.sleep(.35)
            assert len(evaluations)==count and not window.events.closed.is_set()
            if workspace:
                # Exercise the actual parent-command transport, not a direct
                # call to the JS adapter. A stale pane token must do nothing.
                atomic_json(session.with_suffix('.commands.json'),dict(token=1,commands=[
                    dict(sequence=1,kind='timeframe',value='weekly')]))
                wait("activeTimeframeUnit==='weekly'")
                atomic_json(session.with_suffix('.commands.json'),dict(token=99,commands=[
                    dict(sequence=2,kind='timeframe',value='m5')]))
                time.sleep(.3);check("activeTimeframeUnit==='weekly'")
                workspace_status=session.with_suffix('.workspace.json')
                wait_notification(workspace_status,lambda value:value.get('ack')==1)
                # A Windows reader can prevent replacement for longer than one atomic write.
                with workspace_status.open('rb'):
                    atomic_json(session.with_suffix('.commands.json'),dict(token=1,commands=[
                        dict(sequence=2,kind='timeframe',value='m5')]))
                    wait("activeTimeframeUnit==='m5'")
                    time.sleep(1)
                    assert read_notification(workspace_status)['ack']==1
                wait_notification(workspace_status,lambda value:value.get('token')==1 and value.get('ack')==2)
                assert len(workspace_commands)==2,workspace_commands
                # Another pane's drawing arrives through the real Store poll.
                from gui.chart_bridge import ChartBridge
                peer = ChartBridge(store, workspace_boot(store, {**context,
                    'workspace':{'layout':'native-test','pane':'1'}}))
                peer.save_state(dict(timeframe='daily',objects=[dict(id='peer',type='trend',
                    a=dict(date='2026-10-29',value=1.2),b=dict(date='2026-10-30',value=1.25),
                    shareScope={'kind':'layout','layout':'native-test'})]))
                wait("userObjects.some(o=>o.id==='peer') && activeTimeframeUnit==='m5'")
            assert not failures,failures
            (folder/'result.json').write_text(json.dumps(dict(ok=True,real_webview=True,
                real_history_ipc=True,minute_period_preserved=True,view_preserved=True,
                daily_updated=True,rejected_once=True,missing_handler_reported=True,synthetic=True)),encoding='utf-8')
        except Exception as exc:
            (folder/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
            failures.append(repr(exc))
        finally:
            done.set()
            if transport:transport.join(5)
            window.destroy()
    webview.start(probe,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    assert not failures,failures


if __name__=='__main__':run(sys.argv[1])
