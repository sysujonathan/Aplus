from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from tools.chart_alert_worker import ChartAlertWorker
from workbench.chart_workspace import create_alert, document
from workbench.store import Store


def test_independent_worker_fetches_closed_bars_and_delivers_once(tmp_path):
    store = Store(tmp_path)
    code = 'sh.600000'
    identity = 'isolated'
    zone = ZoneInfo('Asia/Shanghai')
    moment = datetime(2026, 11, 17, 10, 5, tzinfo=zone)
    timestamps = ['2026-11-17 10:02', '2026-11-17 10:03', '2026-11-17 10:04']
    rows = [dict(date=stamp, close=price, open=price, high=price, low=price, volume=1)
            for stamp, price in zip(timestamps, [9, 9, 11])]
    alert = create_alert(name='离线检查', code=code, source='腾讯分钟行情', adjustment='不复权',
                         timeframe='1m', target='price', condition='cross_up', value=10,
                         frame=pd.DataFrame(rows[:2]))
    value = document()
    value['alerts'] = [alert]
    store.save_chart_document(identity, value, 0)
    checks = []
    def download(symbol, now):
        checks.append((symbol, now))
        store.cache_tencent_minutes(symbol, 'm1', rows)
    worker = ChartAlertWorker(store, clock=lambda: moment, tick_clock=lambda: 100, fetch=download)
    events = list(worker.check_once())
    assert checks == [(code, moment)]
    assert len(events) == 1 and events[0]['bar'] == timestamps[-1]
    assert list(worker.check_once()) == []
    assert len(checks) == 1
    assert store.chart_document(identity)['alerts'][0]['events'] == events


def test_worker_does_not_request_minutes_before_open(tmp_path):
    store = Store(tmp_path)
    calls = []
    worker = ChartAlertWorker(store, clock=lambda: datetime(2026, 11, 17, 8, 45),
                             fetch=lambda *request: calls.append(request))
    worker._refresh_minutes({'sh.600000'})
    assert calls == []


def test_worker_delivers_technical_indicator_once(tmp_path):
    store = Store(tmp_path)
    code = 'sh.600000'
    identity = 'indicator-alert-worker'
    now = datetime(2026, 11, 17, 10, 6, tzinfo=ZoneInfo('Asia/Shanghai'))
    rows = [dict(date=f'2026-11-17 10:{i+1:02}', close=close, open=close, high=close, low=close, volume=1)
            for i, close in enumerate([10, 11, 10, 12])]
    alert = create_alert(name='RSI', code=code, source='腾讯分钟行情', adjustment='不复权',
                         timeframe='1m', target='technical', condition='cross_up', value=70,
                         frame=pd.DataFrame(rows[:3]), frequency='once',
                         study={'kind':'rsi', 'plot':'value', 'settings':{'length':2}})
    initial = document()
    initial['alerts'] = [alert]
    store.save_chart_document(identity, initial, 0)
    worker = ChartAlertWorker(store, clock=lambda:now, tick_clock=lambda:100,
                              fetch=lambda symbol, _: store.cache_tencent_minutes(symbol, 'm1', rows))
    events = list(worker.check_once())
    assert len(events) == 1 and events[0]['study_value'] > 70
    assert not list(worker.check_once())
    assert not store.chart_document(identity)['alerts'][0]['enabled']
