"""Hidden Windows WebView2, production period picker / pagination / actual replay, disposable Store."""
import sys,time,traceback
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def run(folder, *, chromium=False):
    import pandas as pd
    from gui.chart_bridge import ChartBridge,workspace_boot
    from gui.chart_shell import _materialize_page
    from workbench.live_minutes import IntradaySource
    from workbench.store import Store
    from datetime import datetime
    from tests.test_minute_chart_coverage import frame,CODE,DAY

    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    store=Store(folder/'isolated')
    # Original 09:35 native disagrees with fixture, forcing true m1 aggregation.
    times=['09:35','09:40','09:45','09:50','10:00','10:05','10:10','10:15',
           '10:20','10:25','10:30','10:35','10:40','10:45']
    native=frame(times,[120.]*len(times))
    m1=frame([f'09:{n:02d}' for n in range(30,36)],[500.,1.,2.,3.,4.,5.])
    source=IntradaySource(fetch=lambda code,now,*,period,count: native if period=='m5' else m1)
    minute=source(CODE,datetime.fromisoformat(DAY+'T11:01:00+08:00'))
    for day in ['2026-12-09']:
        old=frame(['13:05','13:10','13:15','13:20','13:25','13:30'],day=day)
        store.cache_tencent_minutes(CODE,'m5',old.to_dict('records'))
    daily=pd.DataFrame([dict(date=d,open=10,high=12,low=9,close=11,volume=1000) for d in ('2026-12-08','2026-12-09',DAY)])
    context=dict(frame=daily,minute_series=minute,code=CODE,timeframe='daily',context_kind='watch',
                 record=dict(source='baostock',adjustment='前复权'),embedded=True)
    boot=workspace_boot(store,context);bridge=ChartBridge(store,boot)
    page,_=_materialize_page(folder/'session.json',boot)
    def exercise(ev):
        def wait(js):
            end=time.monotonic()+15
            while time.monotonic()<end:
                if ev(js):return
                time.sleep(.07)
            raise AssertionError(js+'; title='+str(ev("document.querySelector('.instrument-title b').innerText")))
        wait("typeof switchProductionTimeframe==='function' && Boolean(window.pywebview?.api?.read_older_minutes) && Boolean(canvas._view)")
        ev("document.querySelector('[data-timeframe=m5]').click()")
        text="document.querySelector('.instrument-title b')"
        wait("activeTimeframeUnit==='m5' && "+text+".textContent.includes('可核时段缺 1 柱')")
        wait("bars.find(b=>b.date.endsWith('09:35')).volume===515 && "+text+".title.includes('上海 UTC+8')")
        initial=ev(text+'.textContent')
        ev("enterReplay(0,'2026-12-10 09:35')")
        wait("replayActive && "+text+".title.includes('隐藏实时覆盖') && !"+text+".title.includes('10:45')")
        ev("leaveReplay(false)")
        wait("!replayActive && "+text+".textContent.includes('缺 1 柱')")
        ev("setLinkedReplayClock('2026-12-07 09:35')")
        wait(text+".title.includes('隐藏实时覆盖')")
        ev("setLinkedReplayClock(null)")
        wait(text+".textContent.includes('缺 1 柱')")
        ev("document.querySelector('#periodPickerButton').click()")
        ev("[...document.querySelectorAll('#periodPicker .period-choice')].find(b=>b.textContent.includes('15')).click()")
        wait("activeTimeframeUnit==='m15' && "+text+".textContent.includes('可核时段缺 1 柱')")
        ev("window.coveragePaged=false;loadOlderHistoryNearEdge('2026-12-09 13:15').then(()=>{window.coveragePaged=true})")
        wait("window.coveragePaged && bars[0].date==='2026-12-09 13:15' && "+text+".title.includes('2026-12-09 13:15')")
        wait("bars.find(b=>b.date==='2026-12-09 13:15').volume===30")
        final=ev(text+'.textContent')
        print('Windows Edge WebView2:' if not chromium else 'Linux Chromium:',initial,'; paged:',final,flush=True)

    if chromium:
        import shutil
        from playwright.sync_api import sync_playwright
        with sync_playwright() as runtime:
            browser=runtime.chromium.launch(executable_path=shutil.which('chromium'),headless=True,
                                            args=['--no-sandbox','--disable-dev-shm-usage'])
            tab=browser.new_page(viewport={'width':1100,'height':800})
            tab.expose_function('aplusOlder',bridge.read_older_minutes)
            tab.add_init_script("window.pywebview={api:{read_older_minutes:(...a)=>window.aplusOlder(...a)}}")
            tab.goto(page.as_uri(),wait_until='load')
            exercise(tab.evaluate)
            browser.close()
        return

    import webview
    window=webview.create_window('Aplus minute coverage isolation',page.as_uri(),js_api=bridge,
                                 width=1100,height=800,hidden=True)
    errors=[]
    def probe():
        try:
            assert window.events.loaded.wait(45)
            exercise(window.evaluate_js)
        except Exception:
            errors.append(traceback.format_exc())
        finally:
            window.destroy()
    webview.start(probe,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    assert not errors,'\n'.join(errors)


if __name__=='__main__':
    run(sys.argv[1],chromium='--chromium' in sys.argv[2:])
