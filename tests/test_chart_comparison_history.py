"""Production comparison loader, guarded paging, and the native chart's real render/readout/CSV."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_chart_history_paging import chart_fixture
from gui.chart_panel import ChartGrid
from gui.comparison_history import comparison_payload
from workbench.market import save_dataset


SYMBOL = 'sh.600000'


def fixture(root):
    dates, _, bridge = chart_fixture(root)
    prices = pd.Series(range(len(dates))).map(lambda i: 10 + i / 100)
    frame = pd.DataFrame(dict(date=dates, open=prices, high=prices+.1, low=prices-.1, close=prices, volume=500))
    # Two holes in the independent symbol, plus a terminal Wednesday (not a confirmed week or month).
    snapshot = frame.loc[~frame.date.isin([dates[-600], dates[-30], '2026-10-01', '2026-10-02'])].iloc[:-2]
    dataset = save_dataset(bridge.store, SYMBOL, snapshot, 'test', '前复权')
    # Newer source/basis copies must not displace the pinned, matching snapshot.
    save_dataset(bridge.store, SYMBOL, frame.assign(close=prices+.05), 'test', '不复权')
    save_dataset(bridge.store, SYMBOL, frame.assign(close=prices-.05), 'other', '前复权')
    response = ChartGrid._load_comparison(SimpleNamespace(store=bridge.store),
                                          (None, 1, 'test', SYMBOL, '前复权'), lambda: None)
    assert response['history']['dataset'] == dataset
    return dates, prices, bridge, response


def test_comparison_paging_provenance_and_gaps(tmp_path):
    dates, prices, bridge, packet = fixture(tmp_path)
    old = packet['history']['older']['daily']
    dataset = packet['history']['dataset']
    assert len(packet['series']['daily']) == 400 and old['before'] == packet['series']['daily'][0]['date']
    page = bridge.read_comparison_history(SYMBOL, dataset, 'daily', dates[-712], old['before'], 1)
    by_date = {p['date']: p for p in page['rows']}
    assert page['before'] == dates[-712] and dates[-600] not in by_date
    assert by_date[dates[-650]] == dict(date=dates[-650], close=prices.iloc[-650], confirmedAt=dates[-650]+' 15:00')
    assert old['before'] not in by_date
    assert 'confirmedAt' not in packet['series']['weekly'][-1] and 'confirmedAt' not in packet['series']['monthly'][-1]
    holiday = next(p for p in packet['series']['weekly'] if p['date'] == '2026-10-02')
    assert holiday['confirmedAt'] == '2026-09-30 15:00'
    for symbol, wrong in [('sz.000001', dataset), (SYMBOL, 'nonexistent')]:
        with pytest.raises(ValueError, match='口径'):
            bridge.read_comparison_history(symbol, wrong, 'daily', dates[-712], old['before'], 1)
    with pytest.raises(ValueError, match='切换'):
        bridge.read_comparison_history(SYMBOL, dataset, 'daily', dates[-712], old['before'], 99)
    # Even with the right ID, a modified artifact must fail rather than serving cached prices.
    record = bridge.store.rows('SELECT path FROM datasets WHERE id=?',(dataset,))[0]
    path = bridge.store.root / record['path']
    path.write_bytes(path.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='校验不一致'):
        bridge.read_comparison_history(SYMBOL, dataset, 'daily', dates[-712], old['before'], 1)


def test_period_close_never_predates_constituents_or_a_real_close(monkeypatch):
    from datetime import datetime
    import gui.comparison_history as history
    monkeypatch.setattr(history, 'china_now', lambda: datetime(2026,10,2,14,59))
    days = ['2026-09-30','2026-10-02']
    frame = pd.DataFrame(dict(date=days,open=[10,20],high=[10,20],low=[10,20],close=[10,20],volume=[1,1]))
    rows = history._prices(frame, 'weekly')
    assert 'confirmedAt' not in history._compact(rows, 'weekly', days[-1])[0]
    monkeypatch.setattr(history, 'china_now', lambda: datetime(2026,10,2,15,0))
    assert history._compact(rows, 'weekly', days[-1])[0]['confirmedAt'] == '2026-10-02 15:00'


def test_minute_pages_are_closing_labelled_and_bounded(tmp_path):
    dates, _, bridge = chart_fixture(tmp_path)
    times = [dt.strftime('%Y-%m-%d %H:%M') for d in dates[-5:]
             for dt in pd.date_range(d+' 09:31', periods=120, freq='min')]
    bridge.store.cache_tencent_minutes(SYMBOL, 'm1', [
        dict(date=t, open=2, high=2.2, low=1.9, close=2.123, volume=0) for t in times if t!=times[14]])
    packet = comparison_payload(bridge.store, 'test', SYMBOL, lambda: None)
    before = packet['history']['older']['m1']['before']
    page = bridge.read_comparison_history(SYMBOL, None, 'm1', times[0], before, 1)
    assert len(packet['series']['m1']) == 400 and len(page['rows']) == 199
    assert all(row['confirmedAt'] == row['date'] < before for row in page['rows'])
    assert times[14] not in {row['date'] for row in page['rows']}


@pytest.mark.skipif(os.name != 'nt', reason='Windows WebView2')
def test_native_comparison_page_and_replay(tmp_path):
    import subprocess
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    result = subprocess.run([sys.executable, str(Path(__file__)), str(tmp_path)],
                            capture_output=True, encoding='utf-8', errors='replace', env=env, timeout=75)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'comparison-native-ok' in result.stdout


def native(root):
    import json
    import time
    import traceback
    import webview
    from gui.chart_shell import _materialize_page

    dates, prices, bridge, packet = fixture(root)
    bridge.current.boot['workspace'] = dict(layout='compare-acceptance', pane='0', active=True, multi=False)
    page, _ = _materialize_page(root / 'comparison.json', bridge.bootstrap())
    win = webview.create_window('Aplus comparison acceptance', page.as_uri(), js_api=bridge,
                                width=1180, height=820, hidden=True)
    from gui.chart_export import save_chart_csv
    output = root / 'comparison.csv'

    def save_chart_data(data, session_token=None):
        bridge._check_token(session_token)
        return save_chart_csv(data, lambda _name: output)

    win.expose(save_chart_data)
    failures = []

    def wait(test):
        limit = time.monotonic() + 12
        while time.monotonic() < limit:
            if win.evaluate_js(test):
                return
            time.sleep(.03)
        raise AssertionError(test)

    def probe():
        try:
            assert win.events.loaded.wait(15)
            wait("!!window.aplusWorkspaceCommand && !!window.pywebview?.api?.read_comparison_history")
            assert win.evaluate_js('window.aplusWorkspaceCommand('+json.dumps({'kind':'compare','value':packet})+')')
            win.evaluate_js('panChart(panLimits().max)')
            stamp, gap = dates[-650], dates[-600]
            wait(f"bars.length===700 && aplusComparisonColumns()[0]?.closes?.has('{stamp}')")
            win.evaluate_js(f"""
                window.isoStamp='{stamp}'; window.gap='{gap}'; window.amount={prices.iloc[-650]};
                window.targetIndex=bars.findIndex(row=>row.date===isoStamp);
                viewCount=145; viewOffset=bars.length-1-(targetIndex+78);
                const select=document.querySelector('.comparison-legend select');
                select.value='price';select.dispatchEvent(new Event('change'));
                window.csvRow=(day)=>{{const data=collectChartData(), col=data.indicators.indexOf('{SYMBOL} 收盘');
                  return col<0?undefined:data.rows.find(row=>row[0]===day)?.[10+col];}};
                window.detail=(day)=>{{window.aplusChartDataWindow.open(bars.findIndex(row=>row.date===day));
                  return [...document.querySelectorAll('#chartDataValues>div')].find(line=>
                    line.firstElementChild.textContent==='{SYMBOL} 收盘')?.lastElementChild.textContent;}};
            """)
            assert win.evaluate_js("""canvas._view.comparisonScales[0].points.some(p=>p.date===isoStamp && p.price===amount)
                && !canvas._view.comparisonScales[0].points.some(p=>p.date===gap)
                && csvRow(isoStamp)===amount && csvRow(gap)===null
                && Number(detail(isoStamp))===amount && detail(gap)==='—'""")
            win.evaluate_js('enterReplay(targetIndex)')
            assert win.evaluate_js("""collectChartData().rows.at(-1)[0]===isoStamp && csvRow(isoStamp)===amount
                && Number(detail(isoStamp))===amount && !aplusComparisonColumns()[0].closes.has(gap)""")
            win.evaluate_js('leaveReplay(false);setLinkedReplayClock(isoStamp+" 14:59")')
            assert win.evaluate_js("""collectChartData().rows.at(-1)[0]<isoStamp &&
                !aplusComparisonColumns()[0].closes.has(isoStamp)""")
            win.evaluate_js('setLinkedReplayClock(isoStamp+" 15:00")')
            assert win.evaluate_js("csvRow(isoStamp)===amount && Number(detail(isoStamp))===amount")
            # Exercise the same download entry and Python CSV writer. Only the file dialog is substituted.
            win.evaluate_js("window.exported=false; downloadChartData().then(()=>{window.exported=true}); true")
            wait("window.exported")
            import csv
            with output.open(encoding='utf-8-sig', newline='') as stream:
                exported = list(csv.DictReader(stream))
            assert exported[-1]['时间'] == stamp and exported[-1]['K线状态'] == '回放'
            assert float(exported[-1][SYMBOL+' 收盘']) == prices.iloc[-650]
            assert all(row['时间'] <= stamp for row in exported)
            win.evaluate_js("setLinkedReplayClock('2000-01-01 10:00')")
            assert win.evaluate_js("collectChartData().rows.length===0 && !aplusComparisonColumns()[0].closes.size")
            print('comparison-native-ok')
        except Exception:
            failures.append(traceback.format_exc())
        finally:
            win.destroy()

    webview.start(probe, gui='edgechromium', private_mode=True, storage_path=str(root / 'webview'))
    assert not failures, ''.join(failures)


if __name__ == '__main__':
    native(Path(sys.argv[1]))
