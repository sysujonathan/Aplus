"""Production page in hidden WebView2; no live app, real data, native chooser, or account touched."""
import csv
from pathlib import Path
import sys,time,traceback
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main(folder):
    import webview
    from gui.chart_embed import ChartSessionBridge
    from gui.chart_export import save_chart_csv
    from gui.chart_shell import _materialize_page
    from workbench.store import Store
    from tests.test_custom_minute_view import AFTER,CODE,DAY,boot_for,seed

    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    st=seed(Store(folder/'scratch'));boot=boot_for(st)
    bridge=ChartSessionBridge(st,boot,lambda *_:None);bridge.active_token=47;bridge.current._clock=lambda:AFTER
    page,_=_materialize_page(folder/'page.json',bridge.bootstrap())
    path=folder/'selected-output.csv'
    def save_chart_data(data,session_token=None):
        bridge._check_token(session_token)
        return save_chart_csv(data,lambda _:path)  # use the real serializer but no live native dialog
    window=webview.create_window('Aplus isolated read-only minute viewer',page.as_uri(),js_api=bridge,width=1050,height=775,hidden=True)
    window.expose(save_chart_data);errors=[]
    def run():
        try:
            assert window.events.loaded.wait(45);ev=window.evaluate_js
            def wait(js):
                end=time.monotonic()+10
                while time.monotonic()<end:
                    if ev(js):return
                    time.sleep(.08)
                raise AssertionError(js+' status='+str(ev("document.getElementById('customMinuteStatus')?.textContent")))
            wait("Boolean(window.pywebview?.api?.read_custom_minute_view)&&Boolean(canvas._view)")
            ev("document.getElementById('periodPickerButton').click();document.getElementById('openCustomMinute').click()")
            wait("document.getElementById('customMinuteDialog').open && document.querySelectorAll('#customMinuteChart [data-candle]').length>=2 && document.getElementById('customMinuteReadout').textContent.includes('股')")
            assert ev("document.querySelectorAll('#customMinuteChart [data-candle], #customMinuteChart [data-gap]').length")==80
            assert ev("document.querySelector('#customMinuteChart svg').getBoundingClientRect().width")>500
            assert ev("document.querySelector('#customMinuteChart svg').getBoundingClientRect().height")>140
            assert ev("activeTimeframeUnit")== 'daily'
            ev("window.customKeyLeaked=false;window.addEventListener('keydown',()=>{window.customKeyLeaked=true},{once:true});document.getElementById('customMinuteChart').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true}))")
            assert not ev("window.customKeyLeaked")
            ev("document.getElementById('customMinuteCsv').click()")
            wait("document.getElementById('customMinuteStatus').textContent.includes('CSV 已导出 80')")
            with path.open(encoding='utf-8-sig',newline='') as h: csvrows=list(csv.DictReader(h))
            by_time={row['时间'][-5:]:row for row in csvrows}
            assert len(csvrows)==80 and by_time['09:33']['标的']==CODE and float(by_time['09:33']['收盘'])==13.5
            assert by_time['09:36']['开盘']=='' and by_time['13:03']['成交量']=='' and by_time['13:03']['K线状态']=='午后首窗量待证'
            ev("document.getElementById('customMinuteSpan').value='10';document.getElementById('customMinuteSpan').dispatchEvent(new Event('change'))")
            wait("document.getElementById('customMinuteStatus').textContent.includes('10 分钟') && document.querySelectorAll('#customMinuteChart [data-candle]').length===1")
            ev("document.getElementById('customMinuteDay').value='2026-12-08';document.getElementById('customMinuteDay').dispatchEvent(new Event('change'))")
            wait("document.getElementById('customMinuteStatus').textContent.includes('12-08') && document.querySelectorAll('#customMinuteChart [data-candle]').length===2")
            ev("setLinkedReplayClock('2026-12-07 09:35')")
            wait("!document.getElementById('customMinuteDialog').open && !document.querySelector('#customMinuteChart [data-candle]') && document.getElementById('customMinuteCsv').disabled")
            ev("document.getElementById('periodPickerButton').click()")
            wait("document.getElementById('openCustomMinute')?.disabled")
            print('real hidden WebView2: daily untouched; 3-minute OHLC and 80-row CSV verified; 10-minute/date switch; blind follower blocked',flush=True)
        except Exception: errors.append(traceback.format_exc())
        finally:window.destroy()
    webview.start(run,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    assert not errors,'\n'.join(errors)


if __name__=='__main__': main(sys.argv[1])
