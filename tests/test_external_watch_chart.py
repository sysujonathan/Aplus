import json

import pandas as pd
import pytest

from gui.chart_bridge import workspace_boot
from gui.es_watch_chart import ES_CHART_TITLE, ES_URL, is_es_page
from gui.startup_reads import watch_rows
from tests.test_workbench import store
from workbench.external_quotes import BTC_CODE, BTC_NAME, ES_CODE, ES_NAME, candle, merge_candle, stream_update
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
    layout['panes'] = [dict(timeframe='daily', item=item)]
    assert validate_layout(layout)['panes'][0]['item'] == item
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
        i='1m', t=opened, o='20', h='22', l='18', c='21', v='2')))
    unit, bar, stamp = stream_update(json.dumps(raw))
    before = candle(opened - 60_000, (20, 22, 18, 21, 2))
    assert unit == 'm1' and stamp.endswith('+08:00')
    assert merge_candle([bar], before) == [bar]
    assert merge_candle([before], bar) == [before, bar]
    assert merge_candle([before, bar], dict(bar, close=22))[-1]['close'] == 22
