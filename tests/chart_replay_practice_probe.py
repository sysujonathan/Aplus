"""Native end-to-end isolated WebView2 probe for a paper account on the actual packaged chart."""
import json
from pathlib import Path
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from gui.chart_shell import _materialize_page
from tests.test_chart_replay_practice import fixture


def exercise(js, folder, store, boot, other, pause=time.sleep):
    results={}
    def until(expr):
        end=time.monotonic()+12
        while True:
            if js(expr):return
            if time.monotonic()>=end:
                raise AssertionError(expr+' | '+str(js("document.querySelector('dialog[aria-label=当前回放独立练单]')?.textContent?.slice(-400)")))
            pause(.06)
    until("!!window.aplusWorkspaceCommand && !!canvas._view && typeof window.pywebview?.api?.chart_paper==='function'")
    js("""window.probePaper={
     d:()=>document.querySelector('dialog[aria-label="当前回放独立练单"]'),
     o:()=>document.getElementById('replayPractice').click(),
     b:n=>[...probePaper.d().querySelectorAll('button')].find(b=>b.textContent===n).click(),
     t:()=>probePaper.d().innerText};""")
    # Use the real selected-pane header command and date dialog.
    js("""aplusWorkspaceCommand({kind:'action',value:'replay'});
      document.querySelector('#replayStartDate').value='2025-09-01';
      document.querySelector('#confirmReplayStart').click();probePaper.o();""")
    until("probePaper.d().open && probePaper.t().includes('截止 2025-09-01')")
    js("probePaper.b('预览新单')");until("probePaper.t().includes('参考 11.000')")
    js("probePaper.b('确认本次模拟操作')");until("probePaper.t().includes('待成交')")
    assert '2025-09-02' not in js('probePaper.t()')
    results['source_close']=11
    js("probePaper.b('返回图表')")
    named = js("typeof window.aplusNamedReplayMarks==='function'")  # combined #261 checkout
    if named:
        js('aplusWorkspaceCommand({kind:"replayLedger"});window.markDialog=document.querySelector("#namedReplayLedger");window.markButton=n=>[...markDialog.querySelectorAll("button")].find(b=>b.textContent===n).click();markDialog.querySelector("input").value="起点";markButton("保存当前回放点");markButton("关闭");')
    js("document.querySelector('#replayStep').click();probePaper.o();")
    until("probePaper.t().includes('2025-09-02 #1 买 100 股 @ 14.000')")
    assert '2025-09-03' not in js('probePaper.t()')
    results['next_fill']=14
    js("aplusWorkspaceCommand({kind:'active',value:false})")
    until("!probePaper.d().open")
    js("probePaper.o()");assert not js("probePaper.d().open")
    js("aplusWorkspaceCommand({kind:'active',value:true})")
    if named:
        js('aplusWorkspaceCommand({kind:"replayLedger"});window.markDialog=document.querySelector("#namedReplayLedger");markButton("恢复");probePaper.o()')
        results['named_bookmark']='earlier independent account'
    else:
        js("""document.querySelector('#replayDatePicker').click();
           document.querySelector('#replayStartDate').value='2025-09-01';
           document.querySelector('#confirmReplayStart').click();probePaper.o();""")
    until("probePaper.d().open && probePaper.t().includes('截止 2025-09-01')")
    assert '2025-09-02' not in js('probePaper.t()') and '#1' not in js('probePaper.t()')
    results['rewind']='empty'
    js("probePaper.b('返回图表');startReplayTimer();probePaper.o();")
    assert not js('probePaper.d().open')
    js("stopReplayTimer()")
    # History applied on the open page must invalidate its frozen session even when
    # symbol, basis, dates and most bars look identical.
    # In production all daily/weekly/monthly series arrive in one accepted refresh.
    from workbench.market import load_dataset
    from gui.chart_bridge import workspace_boot
    frame,rec=load_dataset(store,other['id'])
    newer=workspace_boot(store,dict(embedded=True,code=rec['code'],record=rec,frame=frame,
                               timeframe='daily',context_kind='watch',workspace=boot['workspace']))
    data={k:newer[k] for k in ('identity','symbol','source','adjustment','contextKind',
                               'strategyType','timeframe','series','seriesCloseDates','axisDates','paperDataset')}
    assert js('aplusApplyHistory('+json.dumps(data)+')')
    js('probePaper.o()');assert not js('probePaper.d().open')
    results['revision']='rejected'; results['inactive_and_playing']='rejected'
    return results


def run(folder, chromium=None):
    store,boot,bridge,other=fixture(folder/'db')
    html,_=_materialize_page(folder/'page.json',bridge.bootstrap())
    if chromium:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=chromium,headless=True)
            page=browser.new_page(viewport={'width':1100,'height':760})
            page.expose_function('paperRPC',bridge.chart_paper)
            # Optional Chromium transport only; the same production Python method
            # backs this page. Normal Windows CI uses the actual WebView2 RPC.
            page.add_init_script("window.pywebview={api:{chart_paper:(...a)=>window.paperRPC(...a),notify_active:async()=>true}}")
            page.goto(html.as_uri())
            return exercise(page.evaluate,folder,store,boot,other,lambda sec:page.wait_for_timeout(sec*1000))
    import webview
    window=webview.create_window('Aplus 隔离回放练单验收',html.as_uri(),js_api=bridge,width=1100,height=760)
    failed=[];results={}
    def work():
        try:
            assert window.events.loaded.wait(30)
            results.update(exercise(window.evaluate_js,folder,store,boot,other))
        except Exception:
            failed.append(traceback.format_exc())
        finally:
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'isolated-webview'))
    if failed:raise AssertionError(failed[0])
    return results


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]).resolve(),sys.argv[2] if len(sys.argv)>2 else None),ensure_ascii=False))
