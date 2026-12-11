"""Real WebView2 and isolated synthetic stores. No Google network or desktop data."""
import json
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def run(folder, mode):
    import webview
    from workbench.store import Store

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    checks, errors = [], []
    if mode == 'chart':
        import pandas as pd
        from gui.chart_bridge import ChartBridge, workspace_boot
        from gui.chart_shell import _materialize_page
        from gui.chart_share import SnapshotUI, unpack, render
        store = Store(folder/'only-synthetic')
        dates = pd.bdate_range('2026-05-01','2026-06-05').strftime('%Y-%m-%d')
        frame = pd.DataFrame(dict(date=dates,open=10.,high=12.,low=9.,close=11.,volume=0.))
        boot = workspace_boot(store,dict(frame=frame,record=dict(source='tickflow',adjustment='前复权'),
                           code='sh.600000',name='隔离样本',context_kind='watch',timeframe='daily'))
        boot['test_private']='NEVER_IN_SHARE'
        bridge=ChartBridge(store,boot)
        page,_=_materialize_page(folder/'page.json',boot)
        window=webview.create_window('Aplus isolated chart share',page.as_uri(),js_api=bridge,width=1360,height=960,hidden=True)
        def choose(kind, name):
            file=folder/('result.apchart' if kind in ('open','apchart') else 'result.html')
            return (str(file),)
        share=SnapshotUI(bridge,False,choose)
        window.expose(share.preview_chart_share,share.save_chart_share,share.open_chart_share)
    elif mode == 'pa':
        from gui.growth_bridge import GrowthBridge
        from gui.growth_shell import ASSETS
        from workbench.pa_shared import Workspace
        from tests.test_pa_shared import Cloud, make_case
        from tests.test_pa_collaboration import TeamDrive
        cloud=Cloud()
        a,b=(Workspace(Store(folder/s),TeamDrive(cloud,s)) for s in ('owner','member'))
        case_id=a.publish(make_case(a.store)[0]['id'])['case_id']
        a.refresh();b.refresh()
        bridge=GrowthBridge(b.store);bridge._drive=b.drive
        window=webview.create_window('Aplus isolated PA reader',(ASSETS/'index.html').as_uri(),js_api=bridge,
                                     width=1360,height=960,hidden=True)
        bridge._window=window
    else:
        raise ValueError('unknown test')

    def wait(expr, timeout=25):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if window.evaluate_js(expr):
                return
            time.sleep(.09)
        raise AssertionError(expr+': '+str(window.evaluate_js('document.body.innerText.slice(-1500)')))

    def click(selector):
        expr='document.querySelector('+json.dumps(selector)+')'
        wait('!!'+expr+' && !'+expr+'.disabled')
        window.evaluate_js(expr+'.click()')

    def probe():
        try:
            assert window.events.loaded.wait(30)
            if mode=='chart':
                click('#standalonePortableSnapshot')
                wait('!document.querySelector("#portableSnapshotDialog [data-html]").disabled')
                pre=window.evaluate_js('document.querySelector("#portableSnapshotDialog iframe").srcdoc')
                assert 'NEVER_IN_SHARE' not in pre and 'tickflow' in pre
                click('#portableSnapshotDialog [data-data]')
                wait('document.querySelector("#portableSnapshotDialog [data-status]").textContent.includes("已保存")')
                d=unpack((folder/'result.apchart').read_bytes())
                assert d['rows'] and d['rows'][-1][6:]==[0,'完整']
                checks.append('actual chart button -> preview -> export only confirmed quote rows')
                click('#portableSnapshotDialog [data-html]')
                end=time.monotonic()+10
                while not (folder/'result.html').exists() and time.monotonic()<end:time.sleep(.05)
                assert (folder/'result.html').read_text(encoding='utf-8')==pre==render(d)
                click('#portableSnapshotDialog [data-open]')
                wait('document.querySelector("#portableSnapshotDialog [data-status]").textContent.startsWith("下方")')
                assert window.evaluate_js('document.querySelector("#portableSnapshotDialog iframe").srcdoc')==pre
                checks.append('confirmed HTML is byte-equivalent to preview; safe package open recreates it')
            else:
                wait('document.querySelectorAll(".case-card").length===1')
                click('.case-menu-trigger')
                click('[data-command="reference"]')
                wait('!!document.querySelector("#pa-reference-value")')
                ref=window.evaluate_js('document.querySelector("#pa-reference-value").value')
                assert ref==a.case_reference('make',case_id)['reference']
                checks.append('team account A/B same fixed revision; no new permission or uploads')
                def open_ref():
                    click('[data-action="enter-pa-reference"]')
                    window.evaluate_js('document.querySelector("#pa-reference-input").value='+json.dumps(ref))
                    click('[data-action="open-pa-reference"]')
                click('#overlay-root [data-action="close-overlay"]')
                open_ref()
                wait('!!document.querySelector("#overlay-root img")')
                assert window.evaluate_js('document.querySelector("#overlay-root img").src.startsWith("data:image/jpeg;base64,")')
                assert not window.evaluate_js('document.querySelector("#overlay-root").innerText.includes("私密笔记")')
                checks.append('recipient opens publication text and thumbnail only')
                click('#overlay-root [data-action="close-overlay"]')
                a.collaborate(case_id,'visibility',a.case(case_id)['visibility_version'],True)
                open_ref()
                wait('document.querySelector("#overlay-root").innerText.includes("无法打开团队引用")')
                assert not window.evaluate_js('!!document.querySelector("#overlay-root img") || document.querySelector("#overlay-root").innerText.includes("microDB")')
                checks.append('hidden source re-open: no former text/thumbnail rehydrated')
        except BaseException:
            errors.append(traceback.format_exc())
        finally:
            window.destroy()
    webview.start(probe,gui='edgechromium',private_mode=True,storage_path=str(folder/'webprofile'))
    print(json.dumps(dict(mode=mode,checks=checks,failures=errors,real_google=False),ensure_ascii=False))
    if errors: raise AssertionError(errors[0])


if __name__=='__main__':
    run(sys.argv[1],sys.argv[2])
