import io
import json
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest

from gui.chart_bridge import workspace_boot
from gui.es_watch_chart import ES_CHART_TITLE, ES_URL, is_es_page
from gui.startup_reads import watch_rows
from tests.test_workbench import store
from workbench.external_quotes import (BTC_CODE, BTC_NAME, ES_CODE, ES_NAME, PERIODS, candle, history,
                                       merge_candle, stream_update)
from workbench.market import code_of
from workbench.watch_views import WatchViews, import_codes
from workbench.workspace_layouts import new_layout, validate_layout


def test_btc_persists_in_watchlist_without_a_stock_dataset(store):
    assert store.add_manual_watch('BTC') == BTC_CODE
    views = WatchViews(store)
    views.create('海外')
    views.add('BTC/USDT')
    assert WatchViews(store).collection()['codes'] == [BTC_CODE]
    assert import_codes('代码\nBTC\n600000\n') == [BTC_CODE, 'sh.600000']
    rows = watch_rows(store.root)
    assert [(r['code'], r['name'], r['source'], r['manual']) for r in rows] == [
        (BTC_CODE, BTC_NAME, 'binance', True),
    ]
    assert not store.rows('SELECT id FROM datasets')
    assert not store.rows('SELECT id FROM observations')


def test_es_persists_as_watch_only_with_delayed_chart_source(store):
    assert store.add_manual_watch('ES') == ES_CODE
    views = WatchViews(store)
    views.create('海外')
    views.add('ESMAIN-US')
    assert WatchViews(store).collection()['codes'] == [ES_CODE]
    assert import_codes('代码\nES\nBTC\n600000\n') == [ES_CODE, BTC_CODE, 'sh.600000']
    rows = watch_rows(store.root)
    assert [(r['code'], r['name'], r['source'], r['manual'], r['market_dataset_id']) for r in rows] == [
        (ES_CODE, ES_NAME, 'futunn', True, None),
    ]
    with pytest.raises(ValueError):
        code_of(ES_CODE)
    assert not store.rows('SELECT id FROM datasets')
    assert not store.rows('SELECT id FROM observations')


def test_es_view_is_labeled_and_restricted_to_provider_instrument_page():
    assert '富途牛牛（CME）· 延迟 10 分钟' in ES_CHART_TITLE
    assert is_es_page(ES_URL)
    assert not is_es_page('https://www.futunn.com/futures/MESMAIN-US')
    assert not is_es_page('https://www.futunn.com.example/futures/ESMAIN-US')
    assert not is_es_page('file:///futures/ESMAIN-US')


@pytest.mark.parametrize('code,name,source', [(ES_CODE, ES_NAME, 'futunn'), (BTC_CODE, BTC_NAME, 'binance')])
def test_external_pane_can_restore_only_as_manual_watch(code, name, source):
    item = dict(code=code, name=name, source=source, mode='watch', manual=True, observation_id=None)
    layout = new_layout()
    layout['panes'] = [dict(timeframe='m240' if code == BTC_CODE else 'daily', item=item)]
    assert validate_layout(layout)['panes'][0]['item'] == item
    assert validate_layout(layout)['panes'][0]['timeframe'] == layout['panes'][0]['timeframe']
    item['mode'] = 'candidate'
    with pytest.raises(ValueError, match='手动关注'):
        validate_layout(layout)


def test_two_crypto_periods_boot_without_stock_calendar(store):
    bar = candle(1_798_000_000_000, (20, 22, 18, 21, 2))
    series = {period: [bar] for period in ('m1', 'm5')}
    boot = workspace_boot(store, dict(
        frame=pd.DataFrame([bar]), code=BTC_CODE, name=BTC_NAME,
        timeframe='m1', display_timeframe='m1', context_kind='watch',
        record={'source': 'Binance', 'adjustment': '现货'}, external_series=series,
        minute_source='Binance', embedded=True,
    ))
    assert boot['barClock'] is None
    assert boot['startTimeframe'] == 'm1'
    assert boot['series'] == series
    assert boot['live']['source'] == 'Binance'


def test_stream_replaces_current_bar_and_ignores_older_updates():
    opened = 1_798_000_000_000
    raw = dict(data=dict(e='kline', s='BTCUSDT', E=opened + 300, k=dict(
        i='1m', t=opened, T=opened + 59_999, o='20', h='22', l='18', c='21', v='2')))
    unit, bar, stamp = stream_update(json.dumps(raw))
    before = candle(opened - 60_000, (20, 22, 18, 21, 2))
    assert unit == 'm1' and stamp.endswith('+08:00')
    assert merge_candle([bar], before) == [bar]
    assert merge_candle([before], bar) == [before, bar]
    assert merge_candle([before, bar], dict(bar, close=22))[-1]['close'] == 22


def test_binance_history_and_stream_use_same_native_buckets(store):
    opened = 1_798_000_000_000 // 86_400_000 * 86_400_000
    durations = {'1m': 60, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400}

    def opener(url, timeout):
        period = parse_qs(urlsplit(url).query)['interval'][0]
        row = [opened, '20', '22', '18', '21', '2', opened + durations[period] * 1000 - 1]
        return io.StringIO(json.dumps([row]))

    series = history(lambda: None, opener=opener)
    assert set(series) == {'m1', 'm5', 'm15', 'm60', 'm240', 'daily'}
    for period, unit in PERIODS.items():
        event = dict(e='kline', s='BTCUSDT', E=opened + 1, k=dict(
            i=period, t=opened, T=opened + durations[period] * 1000 - 1,
            o='20', h='22', l='18', c='21', v='2'))
        actual_unit, bar, _ = stream_update(json.dumps(dict(data=event)))
        assert actual_unit == unit and series[unit] == [bar]
    assert len(series['daily'][0]['date']) == 10
    assert series['daily'][0]['closeDate'].endswith('T08:00:00+08:00')
    boot = workspace_boot(store, dict(frame=pd.DataFrame(series['m1']), code=BTC_CODE,
        timeframe='m1', display_timeframe='m240', context_kind='watch',
        record={'source': 'Binance', 'adjustment': '现货'}, external_series=series))
    assert boot['externalMarket'] and boot['axisDates'] == {}
    assert boot['startTimeframe'] == 'm240' and set(boot['series']) == set(series)
    row = series['daily'][0]
    assert boot['seriesCloseDates']['daily'] == {row['date']: row['closeDate']}
