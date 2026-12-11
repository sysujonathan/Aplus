from copy import deepcopy
from io import BytesIO

import pandas as pd
import pytest

from gui.chart_renderer import render_chart
from gui.chart_workspace import _alert_optional_values, resample_daily
from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_bridge import drawing_to_frontend
from gui.chart_shell import ChartCloseGuard
from workbench.chart_workspace import (
    History, aggregate_minutes, bar_completed, create_alert, document, evaluate_alert, identity,
    make_drawing, minute_frame, risk_readout, session_counts,
)
from workbench.store import Store


def bars(dates=None, closes=None):
    if dates is None:
        periods = len(closes) if closes is not None else 20
        dates = pd.bdate_range('2026-01-05', periods=periods).strftime('%Y-%m-%d').tolist()
    closes = closes or [10+i*.1 for i in range(len(dates))]
    return pd.DataFrame({'date':dates, 'open':closes, 'high':[x+.2 for x in closes],
                         'low':[x-.2 for x in closes], 'close':closes,
                         'volume':[1000]*len(dates)})


@pytest.mark.parametrize('kind', ['dateRange', 'datePriceRange'])
def test_range_measurement_preserves_both_anchors_on_period_switch(tmp_path, kind):
    from gui.chart_workspace import DRAWING_LABELS, _range_readout

    store = Store(tmp_path)
    frame = bars()
    boot = workspace_boot(store, dict(frame=frame, code='sz.000001', timeframe='daily',
        record={'source':'test', 'adjustment':'前复权'}))
    bridge = ChartBridge(store, boot)
    obj = dict(id='range', type=kind, a=dict(index=0, value=10), b=dict(index=5, value=11))
    bridge.save_state(dict(objects=[obj], timeframe='daily'))
    saved = store.chart_document(boot['identity'])['drawings'][0]
    assert saved['points'] == [[frame.date.iloc[0], 10.], [frame.date.iloc[5], 11.]]
    assert kind in DRAWING_LABELS
    assert _range_readout(saved) == ('7天' if kind == 'dateRange' else '7天 · +1.000 (+10.00%)')
    projected = drawing_to_frontend(saved, list(pd.to_datetime(['2026-01-09','2026-01-16'])), 'weekly')
    bridge.save_state(dict(objects=[projected], timeframe='weekly'))
    assert store.chart_document(boot['identity'])['drawings'][0]['points'] == saved['points']


def test_drawing_undo_never_rewinds_alert_cursor():
    frame = bars(closes=[9, 9.5])
    value = document()
    value['alerts'] = [create_alert(name='测试', code='sz.000001', source='s', adjustment='qfq',
                                    timeframe='daily', target='price', condition='cross_up',
                                    value=10, frame=frame)]
    history = History(value)
    changed = deepcopy(history.value)
    changed['drawings'].append(make_drawing('trend', [['2026-01-05',9],['2026-01-06',10]],
        created_at='2026-01-06', settings=changed['settings']))
    assert history.commit(changed)
    history.value['alerts'][0]['cursor'] = '2026-01-09'
    assert history.undo()
    assert history.value['drawings'] == []
    assert history.value['alerts'][0]['cursor'] == '2026-01-09'


def test_closed_bar_alert_is_forward_only_deduplicated_and_replay_safe():
    frame = bars(dates=['2026-01-05','2026-01-06'], closes=[9,9.5])
    alert = create_alert(name='上穿10', code='sz.000001', source='s', adjustment='qfq',
                         timeframe='daily', target='price', condition='cross_up', value=10,
                         frame=frame, frequency='once')
    extended = pd.concat([frame, bars(dates=['2026-01-07'], closes=[10.2])], ignore_index=True)
    updated, event = evaluate_alert(alert, extended, now='2026-01-07T20:00:00+08:00')
    assert event['bar'] == '2026-01-07' and not updated['enabled']
    again, duplicate = evaluate_alert(updated, extended, now='2026-01-07T21:00:00+08:00')
    assert duplicate is None and len(again['events']) == 1
    replay_alert = deepcopy(alert); replay_alert['cursor'] = '2026-01-06'
    replayed, event = evaluate_alert(replay_alert, extended, now='2026-01-07T20:00:00+08:00', replay=True)
    assert event is None and replayed['cursor'] == '2026-01-06'


@pytest.mark.parametrize('condition,closes,kwargs', [
    ('enter_channel', [8, 8, 10], {'upper': 11, 'lower': 9}),
    ('exit_channel', [10, 10, 12], {'upper': 11, 'lower': 9}),
    ('inside_channel', [10, 10, 10.5], {'upper': 11, 'lower': 9}),
    ('outside_channel', [10, 10, 12], {'upper': 11, 'lower': 9}),
    ('rise', [8, 9, 11], {'value': 2, 'bars': 2}),
    ('fall', [12, 11, 9], {'value': 2, 'bars': 2}),
    ('rise_pct', [100, 100, 111], {'value': 10, 'bars': 2}),
    ('fall_pct', [100, 100, 89], {'value': 10, 'bars': 2}),
])
def test_tv_channel_and_movement_alerts_use_completed_bars(condition, closes, kwargs):
    dates = ['2026-01-05', '2026-01-06', '2026-01-07']
    seed = bars(dates=dates[:2], closes=closes[:2])
    alert = create_alert(name='高级提醒', code='sz.000001', source='s', adjustment='qfq',
        timeframe='daily', target='price', condition=condition,
        value=kwargs.get('value', 10), frame=seed, upper=kwargs.get('upper'),
        lower=kwargs.get('lower'), bars=kwargs.get('bars', 1))
    updated, event = evaluate_alert(alert, bars(dates=dates, closes=closes),
                                    now='2026-01-07T20:00:00+08:00')
    assert event['bar'] == '2026-01-07'
    assert event['price'] == closes[-1] and updated['cursor'] == '2026-01-07'


def test_tv_advanced_alert_fields_are_validated():
    frame = bars(closes=[9, 10])
    with pytest.raises(ValueError, match='上下轨'):
        create_alert(name='坏通道', code='sz.000001', source='s', adjustment='qfq',
            timeframe='daily', target='price', condition='enter_channel', value=10,
            frame=frame, upper=9, lower=10)
    with pytest.raises(ValueError, match='K线数量'):
        create_alert(name='坏回看', code='sz.000001', source='s', adjustment='qfq',
            timeframe='daily', target='price', condition='rise', value=1,
            frame=frame, bars=0)


@pytest.mark.parametrize('condition,closes,value,triggered', [
    ('above', [10, 10], 10, False),
    ('below', [10, 10], 10, False),
    ('cross_up', [10, 10.1], 10, True),
    ('cross_down', [10, 9.9], 10, True),
    ('rise_pct', [0, 0, 1], 10, False),
])
def test_alert_equality_and_zero_baseline_boundaries(condition, closes, value, triggered):
    dates = ['2026-01-05', '2026-01-06', '2026-01-07'][-len(closes):]
    seed = bars(dates=dates[:-1], closes=closes[:-1])
    alert = create_alert(name='边界', code='sz.000001', source='s', adjustment='qfq',
        timeframe='daily', target='price', condition=condition, value=value,
        frame=seed, bars=2)
    updated, event = evaluate_alert(alert, bars(dates=dates, closes=closes),
                                    now='2026-01-07T20:00:00+08:00')
    assert (event is not None) is triggered
    assert updated['cursor'] == dates[-1]


def test_compat_alert_panel_only_parses_fields_used_by_selected_condition():
    assert _alert_optional_values('above', '', '', '') == (None, None, 1)
    assert _alert_optional_values('enter_channel', '12', '10', '') == (12, 10, 1)
    assert _alert_optional_values('rise_pct', '', '', '3') == (None, None, 3)


def test_basic_ema_alert_keeps_close_crossing_ema_semantics():
    seed = bars(dates=['2026-01-05', '2026-01-06'], closes=[10, 9])
    alert = create_alert(name='上穿EMA', code='sz.000001', source='s', adjustment='qfq',
        timeframe='daily', target='ema', condition='cross_up', value=99,
        frame=seed, ema_length=2)
    extended = bars(dates=['2026-01-05', '2026-01-06', '2026-01-07'], closes=[10, 9, 11])
    _, event = evaluate_alert(alert, extended, now='2026-01-07T20:00:00+08:00')
    assert event['bar'] == '2026-01-07' and event['price'] == 11


def test_intraday_alert_waits_for_close_and_checks_latest_completed_prefix():
    frame = bars(dates=['2026-10-12 14:45:00', '2026-10-12 14:50:00'], closes=[9, 9.5])
    alert = create_alert(name='上穿10', code='sz.000001', source='s', adjustment='qfq',
                         timeframe='5m', target='price', condition='cross_up', value=10,
                         frame=frame)
    alert['cursor'] = '2026-10-12 14:45:00'
    extended = pd.concat([frame, bars(dates=['2026-10-12 14:55:00'], closes=[10.2])],
                         ignore_index=True)
    waiting, event = evaluate_alert(alert, extended, now='2026-10-12T14:59:59+08:00')
    assert event is None and waiting['cursor'] == '2026-10-12 14:50:00'
    assert bar_completed('2026-10-12 14:55:00', '5m', '2026-10-12T14:59:59+08:00') is False
    triggered, event = evaluate_alert(waiting, extended, now='2026-10-12T15:00:00+08:00')
    assert event['bar'] == '2026-10-12 14:55:00'
    assert triggered['cursor'] == '2026-10-12 14:55:00'
    assert bar_completed('2026-10-12', 'daily', '2026-10-12T18:59:59+08:00') is False
    assert bar_completed('2026-10-12', 'daily', '2026-10-12T19:00:00+08:00') is True


def test_real_five_minute_import_counts_sessions_and_never_bridges_lunch():
    times = [*pd.date_range('2026-10-12 09:30',periods=24,freq='5min'),
             *pd.date_range('2026-10-12 13:00',periods=24,freq='5min')]
    source = pd.DataFrame({'时间':times,'开盘':10.,'最高':10.2,'最低':9.9,
                           '收盘':10.1,'成交量':100})
    frame = minute_frame(BytesIO(source.to_csv(index=False).encode('utf-8')), 5)
    assert session_counts(frame) == list(range(1,49))
    hourly = aggregate_minutes(frame, 60)
    assert hourly.date.tolist() == ['2026-10-12 10:25:00','2026-10-12 11:25:00',
                                    '2026-10-12 13:55:00','2026-10-12 14:55:00']
    # Existing imports and alerts keep one four-hour bar for the whole day.
    half_day = aggregate_minutes(frame, 240)
    assert half_day.date.tolist() == ['2026-10-12 14:55:00']
    assert half_day.volume.tolist() == [4800]


def test_persisted_four_hour_alert_keeps_one_close_per_day():
    from types import SimpleNamespace
    from gui.chart_alerts import load_alert_frame
    times = [*pd.date_range('2026-10-12 09:35', periods=24, freq='5min'),
             *pd.date_range('2026-10-12 13:05', periods=24, freq='5min')]
    frame = pd.DataFrame(dict(date=pd.DatetimeIndex(times).strftime('%Y-%m-%d %H:%M'),
                              open=10., high=11., low=9., close=10.5, volume=100.))
    store = SimpleNamespace(load_chart_series=lambda *_: (frame, {}))
    alert = {'timeframe': '4h'}
    noon = load_alert_frame(store, 'chart', alert, '2026-10-12T11:35:00+08:00')
    closed = load_alert_frame(store, 'chart', alert, '2026-10-12T15:05:00+08:00')
    assert noon.empty
    assert closed.date.tolist() == ['2026-10-12 15:00']
    live = aggregate_minutes(frame, 240, closing_labelled=True)
    assert live.date.tolist() == ['2026-10-12 11:30', '2026-10-12 15:00']


def test_aggregate_keeps_the_forming_bar_only_when_the_session_is_open():
    times = pd.DatetimeIndex([*pd.date_range('2026-10-12 09:35', periods=24, freq='5min'),
                              *pd.date_range('2026-10-12 13:05', periods=24, freq='5min')])
    frame = pd.DataFrame({'date': times.strftime('%Y-%m-%d %H:%M:%S'),
                          'open': 10., 'high': 10.2, 'low': 9.9, 'close': 10.1, 'volume': 100.})
    # A closed view never draws a bar whose slice of the session is missing.
    forming = frame.iloc[:14]                      # 09:35-10:40, second hour still open
    assert aggregate_minutes(forming, 60, closing_labelled=True).date.tolist() == ['2026-10-12 10:30:00']
    live = aggregate_minutes(forming, 60, allow_open_tail=True, closing_labelled=True)
    assert live.date.tolist() == ['2026-10-12 10:30:00', '2026-10-12 11:30:00']


@pytest.mark.parametrize("last, expected", [
    ('13:05', '2026-10-12 14:00:00'),
    ('13:55', '2026-10-12 14:00:00'),
    ('14:05', '2026-10-12 15:00:00'),
    ('14:55', '2026-10-12 15:00:00'),
])
def test_afternoon_forming_hour_closes_at_fourteen_or_fifteen(last, expected):
    """Lunch break means 11:30 + 60 minutes is not a real close.

    Counting one hour at a time across the break labelled the afternoon's first
    forming bar 12:30 and its second 13:30, so they could never replace the
    provider's own 14:00 and 15:00 bars.
    """
    start = pd.Timestamp('2026-10-12 13:05')
    stop = pd.Timestamp(f'2026-10-12 {last}')
    times = pd.DatetimeIndex([*pd.date_range(start, stop, freq='5min')])
    frame = pd.DataFrame({'date': times.strftime('%Y-%m-%d %H:%M:%S'),
                          'open': 10., 'high': 10.2, 'low': 9.9, 'close': 10.1,
                          'volume': 100.})
    live = aggregate_minutes(frame, 60, allow_open_tail=True, closing_labelled=True)
    assert live.date.tolist()[-1] == expected



def test_minute_import_rejects_daily_data_and_duplicate_bars():
    value = bars(dates=['2026-01-05','2026-01-05'])
    with pytest.raises(ValueError, match='唯一'):
        minute_frame(BytesIO(value.to_csv(index=False).encode()), 5)


@pytest.mark.parametrize('dates, message', [
    (['2026-10-12 10:00:00', '2026-10-12 10:20:00'], '缺失或跳跃'),
    (['2026-10-11 09:30:00', '2026-10-11 09:35:00'], '不是交易日'),
    (['2026-10-01 09:30:00', '2026-10-01 09:35:00'], '不是交易日'),
    (['1900-01-01 09:30:00', '1900-01-01 09:35:00'], '有效历史范围'),
    (['09:30', '09:35'], '明确交易日期'),
])
def test_minute_import_rejects_session_gaps_and_invalid_dates(dates, message):
    source = pd.DataFrame({'date': dates, 'open': 10, 'high': 10.2, 'low': 9.9,
                           'close': 10.1, 'volume': 100})
    with pytest.raises(ValueError, match=message):
        minute_frame(BytesIO(source.to_csv(index=False).encode()), 5)


def test_risk_readout_is_explicitly_analysis_only():
    obj = make_drawing('long', [['2026-10-12', 10]], created_at='2026-10-12',
                       settings={'fib_levels': [0, .5, 1], 'risk_budget': 1000})
    text, _, quantity = risk_readout(obj)
    assert quantity == 2000
    assert '分析模拟数量 2000 股' in text and '非交易建议' in text


def test_chart_document_is_optimistic_and_does_not_write_trade_tables(tmp_path):
    store = Store(tmp_path)
    key = identity('sz.000001','test','qfq')
    value = store.chart_document(key)
    assert store.save_chart_document(key, value, 0) == 1
    with pytest.raises(ValueError, match='另一图表窗口'):
        store.save_chart_document(key, value, 0)
    assert store.rows('SELECT COUNT(*) AS n FROM observations')[0]['n'] == 0
    assert store.rows('SELECT COUNT(*) AS n FROM plans')[0]['n'] == 0


def test_imported_series_is_immutable_verified_runtime_artifact(tmp_path):
    store = Store(tmp_path)
    key = identity('sz.000001','test','qfq')
    frame = minute_frame(BytesIO(('date,open,high,low,close,volume\n'
        '2026-10-12 09:30:00,10,11,9,10.5,100\n'
        '2026-10-12 09:35:00,10.5,11,10,10.8,120\n').encode()),5)
    record = store.save_chart_series(key,'5m',frame)
    loaded, loaded_record = store.load_chart_series(key,'5m')
    assert loaded.date.tolist() == frame.date.tolist() and loaded_record['sha256'] == record['sha256']
    (tmp_path/record['path']).write_text('tampered',encoding='utf-8')
    with pytest.raises(ValueError,match='校验失败'):
        store.load_chart_series(key,'5m')


def test_custom_chart_style_can_hide_volume_and_reports_ema_coordinates():
    frame = bars()
    image = render_chart(frame, {}, '', {}, size=(900,500), code='sz.000001',
        display_options={'ema':True,'ema_length':5,'ema_source':'close','ema_offset':0,
                         'ema_color':'#f0a202','volume':False,'up':'#ffffff','down':'#2962ff'})
    info = image.info['replay_view']
    assert len(info['ema_values']) == min(120,len(frame))
    assert info['volume_y'] is None and 'volume' not in info['candles'][0]
    from gui.replay_navigation import candle_readout
    text = candle_readout(info, info['candle_x'][-1], sum(info['price_y'])/2)
    assert 'EMA 5' in text and '成交量' not in text
    assert info['price_bounds'][0] < min(frame.low) and info['price_bounds'][1] > max(frame.high)


@pytest.mark.parametrize('unit', ['weekly', 'monthly'])
@pytest.mark.parametrize('first_period, known_sum', [
    ([float('nan'), float('nan')], None),
    ([float('nan'), 40.], 40.),
    ([0., float('nan')], 0.),
])
def test_chart_boot_retains_missing_volume_in_calendar_bars(tmp_path, unit, first_period, known_sum):
    import math
    frame = bars(['2026-11-02', '2026-11-03', '2026-12-01'], [10., 11., 12.]).assign(
        volume=[*first_period, 100.])
    boot = workspace_boot(Store(tmp_path), dict(frame=frame, code='sz.000001', timeframe='daily',
        record={'source':'tickflow','adjustment':'前复权'}))
    first, second = boot['series'][unit]
    if known_sum is None:
        assert math.isnan(first['volume'])
    else:
        assert first['volume'] == known_sum
    assert first.get('volumePartial', False) == (known_sum is not None)
    assert (first['open'], first['close']) == (frame.iloc[0].open, frame.iloc[1].close)
    assert second['volume'] == 100.
    assert 'volumePartial' not in second


def test_weekly_and_monthly_views_are_derived_only_from_real_daily_bars():
    frame = bars(pd.bdate_range('2026-01-05',periods=30).strftime('%Y-%m-%d').tolist())
    weekly = resample_daily(frame,'weekly'); monthly = resample_daily(frame,'monthly')
    assert weekly.volume.sum() == frame.volume.sum() == monthly.volume.sum()
    assert weekly.iloc[0].open == frame.iloc[0].open


@pytest.mark.parametrize(('period', 'dates'), [
    ('weekly', ['2026-03-02','2026-03-03','2026-03-09','2026-03-16','2026-03-23']),
    ('monthly', ['2026-01-05','2026-01-06','2026-02-02','2026-03-02','2026-04-01']),
])
def test_native_period_readout_keeps_missing_partial_and_real_zero(period, dates):
    from gui.replay_navigation import candle_readout

    frame = bars(dates)
    frame['volume'] = [40., float('nan'), float('nan'), 0., 8.]
    frame['volumePartial'] = [False, False, False, False, True]
    grouped = resample_daily(frame, period)
    info = render_chart(grouped, {}, '', {}, size=(900, 500)).info['replay_view']
    for i, expected in enumerate(('40（部分）','—（缺失）','0（完整）','8（部分）')):
        x = info['candle_x'][i]
        price = candle_readout(info, x, sum(info['price_y'])/2)
        volume = candle_readout(info, x, sum(info['volume_y'])/2)
        assert price == volume and volume.endswith(f'成交量 {expected}')


def test_native_hover_does_not_restore_an_obsolete_action_status():
    from types import SimpleNamespace
    from gui.chart_workspace import ChartWorkspaceDialog

    chart = ChartWorkspaceDialog.__new__(ChartWorkspaceDialog)
    class Status:
        def get(self): return self.value
        def set(self, value): self.value = value
    chart.status = Status()
    chart.status.set('绘图已保存')
    chart._hover_text = chart._status_before_hover = chart._drag = chart.tool = None
    chart._info = dict(price_x=(0,100), price_y=(0,70), volume_y=(70,90), candle_x=[50],
                       candles=[dict(date='2026-11-03', open=1, low=1, high=1, close=1, volume=0)])
    chart._hover(SimpleNamespace(x=50, y=80))
    assert '成交量 0（完整）' in chart.status.get()
    chart._hover(SimpleNamespace(x=50, y=99))
    assert chart.status.get() == '绘图已保存'
    chart._hover(SimpleNamespace(x=50, y=20))
    chart.status.set('对象已锁定')
    chart._clear_hover()
    assert chart.status.get() == '对象已锁定'


def test_production_web_workspace_uses_real_context_and_persists_objects(tmp_path):
    store = Store(tmp_path)
    frame = bars(pd.bdate_range('2026-01-05', periods=40).strftime('%Y-%m-%d').tolist())
    boot = workspace_boot(store, dict(
        frame=frame, record={'source': 'baostock', 'adjustment': '前复权'},
        code='sz.000001', name='平安银行', timeframe='daily', context_kind='watch',
        strategy_type='STRATEGY_GAP_H2',
        payload={'gap_floor': 10.2, 'gap_top': 10.5, 'bo_date': frame.date.iloc[20],
                 'h2_setup_date': frame.date.iloc[30], 'entry_plan_price': 14.2,
                 'sl1_plan_price': 12.8, 'mm_target': 16.4},
    ))
    assert boot['production'] and boot['contextTitle'] == '自选标的'
    assert boot['bars'][-1]['date'] == frame.date.iloc[-1]
    assert set(boot['series']) == {'daily', 'weekly', 'monthly'}
    assert sum(row['volume'] for row in boot['series']['weekly']) == sum(frame.volume)
    assert boot['drawings'] == []

    bridge = ChartBridge(store, boot)
    state = {'objects': [{
        'id': 'trend-web-1', 'type': 'trend',
        'a': {'index': 5, 'value': 10.1}, 'b': {'index': 15, 'value': 12.3},
        'color': '#2962ff', 'width': 2, 'visible': True, 'locked': False,
        'createdAtIndex': 15,
    }], 'toolbar': {'left': '410px', 'top': '58px'},
        'view': {'count': 32, 'offset': 4, 'priceZoom': 1.2}, 'timeframe': 'daily'}
    saved = bridge.save_state(state, 0)
    assert saved['revision'] == 1
    reopened = workspace_boot(store, dict(
        frame=frame, record={'source': 'baostock', 'adjustment': '前复权'},
        code='sz.000001', name='平安银行', timeframe='daily', context_kind='watch'))
    assert reopened['drawings'][0]['a'] == {'index': 5, 'value': 10.1, 'date': frame.date.iloc[5]}
    assert reopened['state']['toolbar']['left'] == '410px'
    assert reopened['state']['view']['count'] == 32
    assert store.rows('SELECT COUNT(*) AS n FROM observations')[0]['n'] == 0
    assert store.rows('SELECT COUNT(*) AS n FROM positions')[0]['n'] == 0


def test_web_workspace_alert_is_forward_only_store_alert(tmp_path):
    store = Store(tmp_path)
    frame = bars()
    from workbench.market import save_dataset
    save_dataset(store, 'sz.000001', frame, 'baostock', '前复权')
    boot = workspace_boot(store, dict(
        frame=frame, record={'source': 'baostock', 'adjustment': '前复权'},
        code='sz.000001', name='平安银行', timeframe='daily'))
    result = ChartBridge(store, boot).create_price_alert(12.5, name='收盘突破')
    assert result['alert']['cursor'] == frame.date.iloc[-1]
    saved = store.chart_document(boot['identity'])
    assert saved['alerts'][0]['name'] == '收盘突破'
    assert saved['alerts'][0]['events'] == []


def test_drawing_alert_tracks_saved_line_without_replaying_old_closes(tmp_path):
    from gui.chart_alerts import load_alert_frame
    from workbench.chart_workspace import evaluate_alert
    from workbench.market import save_dataset

    store = Store(tmp_path)
    frame = bars()
    code = 'sz.000001'
    save_dataset(store, code, frame, 'baostock', '前复权')
    context = dict(frame=frame, record={'source':'baostock','adjustment':'前复权'},
                   code=code, timeframe='daily', context_kind='watch')
    boot = workspace_boot(store, context)
    clock = ['2026-01-30T20:00:00+08:00']
    bridge = ChartBridge(store, boot, clock=lambda:clock[0])
    level = dict(id='support', type='horizontal', a={'index':3, 'value':12.0},
                 priceBasis='前复权', color='#2962ff', width=1)
    bridge.save_state(dict(objects=[level], timeframe='daily'))
    alert = bridge.create_drawing_alert('support', 'daily', 'cross_up', '跟随支撑', 'bar_close', None)['alert']
    assert alert['drawing_id'] == 'support' and alert['value'] == 12.
    clock[0] = '2026-02-02T20:00:00+08:00'
    new_state = bridge.save_state(dict(objects=[{**level, 'a':{'index':3, 'value':12.3}}], timeframe='daily'))
    alert = new_state['alerts'][0]
    assert alert['value'] == 12.3 and alert['active_after'] == clock[0]
    following = pd.concat([frame, pd.DataFrame([
        dict(date='2026-02-02', open=12., high=12.4, low=11.8, close=12.4, volume=1000),
        dict(date='2026-02-03', open=12., high=12.4, low=11.8, close=12.2, volume=1000),
        dict(date='2026-02-04', open=12.2, high=12.6, low=12.2, close=12.5, volume=1000),
    ])], ignore_index=True)
    save_dataset(store, code, following, 'baostock', '前复权')
    reference = load_alert_frame(store, boot['identity'], alert, clock[0])
    alert, event = evaluate_alert(alert, reference, now=clock[0])
    assert event is None
    later = '2026-02-04T20:00:00+08:00'
    reference = load_alert_frame(store, boot['identity'], alert, later)
    _, event = evaluate_alert(alert, reference, now=later)
    assert event['price'] == 12.5
    deleted = bridge.save_state(dict(objects=[], timeframe='daily'))['alerts'][0]
    assert not deleted['enabled'] and '已移除' in deleted['status']


@pytest.mark.parametrize(('kind', 'condition', 'closes'), [
    ('trend', 'cross_down', [11, 12.5, 12.5]),
    ('channel', 'enter_channel', [14, 13.5, 13.5]),
])
def test_drawing_alert_compares_each_close_to_its_own_bounds(tmp_path, kind, condition, closes):
    from workbench.market import save_dataset

    store = Store(tmp_path)
    code = 'sz.000001'
    frame = bars(closes=closes)
    save_dataset(store, code, frame.iloc[:2], 'baostock', '前复权')
    boot = workspace_boot(store, dict(frame=frame.iloc[:2], code=code, timeframe='daily',
        context_kind='watch', record={'source':'baostock', 'adjustment':'前复权'}))
    clock = ['2026-01-06T20:00:00+08:00']
    bridge = ChartBridge(store, boot, clock=lambda: clock[0])
    drawing = dict(id='sloping', type=kind, a={'index':0, 'value':10},
                   b={'index':1, 'value':11.5}, priceBasis='前复权', extendRight=True)
    if kind == 'channel':
        drawing['c'] = {'index':1, 'value':12.5}
    bridge.save_state(dict(objects=[drawing], timeframe='daily', indicators={'price_scale':'log'}))
    with pytest.raises(ValueError, match='线性价格轴'):
        bridge.create_drawing_alert(drawing['id'], 'daily', condition, '', 'bar_close', None)
    bridge.save_state(dict(objects=[drawing], timeframe='daily'))
    alert = bridge.create_drawing_alert(
        drawing['id'], 'daily', condition, '', 'bar_close', None)['alert']
    assert alert['drawing_geometry']['kind'] == kind
    assert 'upper' not in alert
    ending = '2026-01-07T20:00:00+08:00'
    _, event = evaluate_alert(alert, frame, now=ending)
    assert event and event['price'] == closes[-1]
    _, event = evaluate_alert(alert, frame, now='2026-01-07T14:00:00+08:00')
    assert event is None
    missing = frame.iloc[[1, 2]].reset_index(drop=True)
    waiting, event = evaluate_alert(alert, missing, now=ending)
    assert event is None and '锚点' in waiting['status']

    clock[0] = ending
    drawing['extendRight'] = False
    saved = bridge.save_state(dict(objects=[drawing], timeframe='daily'))['alerts'][0]
    assert saved['active_after'] == ending
    assert not saved['drawing_geometry']['extendRight']
    _, event = evaluate_alert(saved, frame, now=ending)
    assert event is None


def test_rectangle_alert_enters_and_exits_across_time_edges():
    from workbench.chart_workspace import drawing_alert_geometry

    geometry = drawing_alert_geometry(dict(kind='rectangle',
        points=[['2026-01-07', 12], ['2026-01-08', 10]]))
    frame = bars(closes=[11, 11, 11, 11, 11])
    def evaluate(condition, count):
        alert = create_alert(name='', code='sz.000001', source='baostock', adjustment='前复权',
            timeframe='daily', target='price', condition=condition, value=12,
            frame=frame.iloc[:2], drawing_id='box', drawing_geometry=geometry)
        now = frame.date.iloc[count - 1] + 'T20:00:00+08:00'
        return evaluate_alert(alert, frame.iloc[:count], now=now)[1]
    assert evaluate('enter_channel', 3)['bar'] == '2026-01-07'
    assert evaluate('inside_channel', 4)['bar'] == '2026-01-08'
    assert evaluate('exit_channel', 5)['bar'] == '2026-01-09'
    assert evaluate('outside_channel', 5) is None
    assert evaluate('exit_channel', 4) is None


def test_fib_alert_follows_selected_log_levels_and_pauses_when_hidden(tmp_path):
    from workbench.market import save_dataset

    store = Store(tmp_path)
    code = 'sz.000001'
    frame = bars(closes=[45, 53, 55, 56, 90])
    save_dataset(store, code, frame.iloc[:2], 'baostock', '前复权')
    clock = ['2026-01-06T20:00:00+08:00']
    boot = workspace_boot(store, dict(frame=frame, code=code, timeframe='daily',
        context_kind='watch', record={'source': 'baostock', 'adjustment': '前复权'}))
    bridge = ChartBridge(store, boot, clock=lambda: clock[0])
    fib = dict(id='fib1', type='fib', a={'index':0, 'value':16}, b={'index':1, 'value':81},
        priceBasis='前复权', fibLog=True, fibReverse=True, fibExtend='right',
        fibLevels=[dict(value=ratio, enabled=enabled) for ratio, enabled in [
            (0, True), (.25, True), (1, True), (.618, False)]])
    def save():
        return bridge.save_state(dict(objects=[fib], timeframe='daily',
                                      indicators={'price_scale': 'log'}))
    save()
    with pytest.raises(ValueError, match='隐藏'):
        bridge.create_drawing_alert('fib1', 'daily', 'above', '', 'bar_close', None, drawing_levels=[3])
    with pytest.raises(ValueError, match='不同档位'):
        bridge.create_drawing_alert('fib1', 'daily', 'enter_channel', '', 'bar_close', None,
                                    drawing_levels=[1, 1])
    alert = bridge.create_drawing_alert('fib1', 'daily', 'cross_up', '', 'bar_close', None,
                                        drawing_levels=[1])['alert']
    assert alert['drawing_geometry']['ratios'] == [.75]
    _, event = evaluate_alert(alert, frame.iloc[:3], now='2026-01-07T20:00:00+08:00')
    assert event and event['price'] == 55

    clock[0] = '2026-01-07T20:00:00+08:00'
    updated = bridge.update_alert(alert['id'], dict(condition='exit_channel',
                                                   drawing_levels=[0, 1]))['alerts'][0]
    assert updated['drawing_levels'] == [0, 1]
    _, event = evaluate_alert(updated, frame, now='2026-01-09T20:00:00+08:00')
    assert event and event['price'] == 90

    clock[0] = '2026-01-09T20:00:00+08:00'
    fib['fibLevels'][1]['value'] = .5
    changed = save()['alerts'][0]
    assert changed['drawing_geometry']['ratios'] == [1, .5]
    assert changed['active_after'] == clock[0]
    assert evaluate_alert(changed, frame, now=clock[0])[1] is None
    fib['fibLevels'][1]['enabled'] = False
    paused = save()['alerts'][0]
    assert not paused['enabled'] and '隐藏' in paused['status']
    assert paused['drawing_levels'] == [0, 1]


def test_trend_fib_extension_round_trips_three_anchors_and_alerts(tmp_path):
    from workbench.market import save_dataset

    store = Store(tmp_path)
    frame = bars(closes=[11, 15, 16, 18])
    code = 'sz.000001'
    save_dataset(store, code, frame.iloc[:3], 'baostock', '前复权')
    boot = workspace_boot(store, dict(frame=frame.iloc[:3], code=code, timeframe='daily',
        context_kind='watch', record={'source': 'baostock', 'adjustment': '前复权'}))
    bridge = ChartBridge(store, boot, clock=lambda: '2026-01-07T20:00:00+08:00')
    extension = dict(id='extension', type='fib', fibExtension=True, fibExtend='right',
        priceBasis='前复权', a={'index':0, 'value':10}, b={'index':1, 'value':15},
        c={'index':2, 'value':12}, fibLevels=[dict(value=1, enabled=True)])
    bridge.save_state(dict(objects=[extension], timeframe='daily'))
    stored = store.chart_document(boot['identity'])['drawings'][0]
    assert stored['points'] == [[date, price] for date, price in zip(frame.date, [10,15,12])]
    restored = drawing_to_frontend(stored, list(pd.to_datetime(frame.date)), 'daily')
    assert restored['fibExtension'] and restored['c'] == {'index':2, 'date':'2026-01-07', 'value':12.}
    alert = bridge.create_drawing_alert('extension', 'daily', 'cross_up', '', 'bar_close', None,
                                        drawing_levels=[0])['alert']
    assert alert['drawing_geometry']['fibExtension']
    _, event = evaluate_alert(alert, frame, now='2026-01-08T20:00:00+08:00')
    assert event and event['price'] == 18


def test_compatible_vwap_uses_weekly_anchor_and_draws_only_visible_prices():
    from gui.chart_workspace import ChartWorkspaceDialog
    from workbench.chart_workspace import _drawing_bounds

    frame = bars(['2026-11-13', '2026-11-20', '2026-11-27'], [10., 12., 14.]).assign(volume=1.)
    chart = ChartWorkspaceDialog.__new__(ChartWorkspaceDialog)
    chart.frame, chart.timeframe, chart.replay_index = frame, 'weekly', 1
    chart._info = dict(candles=frame.to_dict('records'), candle_x=[20, 40, 60],
                       price_bounds=(0, 20), price_y=(0, 100))
    drawing = dict(kind='anchoredVwap', points=[['2026-11-11', 10.]])
    assert chart._anchored_vwap_coordinates(drawing) == [(20., 50.), (40., 45.)]
    assert _drawing_bounds(drawing, frame.iloc[:2], 'weekly') == [(10., 10.), (11., 11.)]


def test_anchored_vwap_alert_follows_weighted_curve_and_waits_for_volume(tmp_path):
    from workbench.chart_workspace import anchored_vwap
    from workbench.market import save_dataset

    store = Store(tmp_path)
    code = 'sz.000001'
    frame = bars(closes=[10., 20., 15.]).assign(volume=[1.,9.,1.])
    save_dataset(store, code, frame.iloc[:2], 'baostock', '前复权')
    boot = workspace_boot(store, dict(frame=frame, code=code, timeframe='daily', context_kind='watch',
        record={'source':'baostock','adjustment':'前复权'}))
    bridge = ChartBridge(store, boot, clock=lambda: '2026-01-06T20:00:00+08:00')
    drawing = dict(id='avwap', type='anchoredVwap', a=dict(index=0,value=10), priceBasis='前复权')
    bridge.save_state(dict(objects=[drawing], timeframe='daily', indicators={'price_scale':'log'}))
    alert = bridge.create_drawing_alert('avwap', 'daily', 'cross_down', '', 'bar_close', None)['alert']
    assert alert['drawing_geometry']['points'] == [['2026-01-05',10]]
    assert anchored_vwap(frame,0).tolist() == pytest.approx([10,19,205/11])
    now = '2026-01-07T20:00:00+08:00'
    _, event = evaluate_alert(alert, frame, now=now)
    assert event and event['price'] == 15

    missing = frame.copy()
    missing.loc[1,'volume'] = float('nan')
    waiting, event = evaluate_alert(alert, missing, now=now)
    assert not event and '成交量' in waiting['status']
    waiting, event = evaluate_alert(alert, frame.iloc[1:], now=now)
    assert not event and '锚点' in waiting['status']


@pytest.mark.parametrize(('kind', 'point_count'), [
    ('fixedVolumeProfile', 2),
    ('anchoredVolumeProfile', 1),
])
def test_volume_profile_drawing_round_trips_anchors_and_settings(tmp_path, kind, point_count):
    store = Store(tmp_path)
    frame = bars(closes=[10, 11])
    context = dict(frame=frame, code='sz.000001', timeframe='daily', context_kind='watch',
                   record={'source': 'baostock', 'adjustment': '前复权'})
    boot = workspace_boot(store, context)
    drawing = dict(id='profile', type=kind, a=dict(index=0, value=10), priceBasis='前复权',
                   profileRows=32, profileArea=75)
    if point_count == 2:
        drawing['b'] = dict(index=1, value=11)
    ChartBridge(store, boot).save_state(dict(objects=[drawing], timeframe='daily'))

    saved = store.chart_document(boot['identity'])['drawings'][0]
    assert saved['points'] == list(map(list, zip(frame.date[:point_count], [10, 11])))
    restored = workspace_boot(store, context)['drawings'][0]
    assert restored['type'] == kind
    assert (restored['profileRows'], restored['profileArea']) == (32, 75)


@pytest.mark.parametrize('timeframe', ['weekly', 'monthly'])
def test_aggregate_view_save_preserves_original_drawing_coordinates(tmp_path, timeframe):
    store = Store(tmp_path)
    frame = bars(pd.bdate_range('2026-01-05', periods=45).strftime('%Y-%m-%d').tolist())
    context = dict(frame=frame, record={'source': 's'}, code='sz.000001', timeframe='daily')
    boot = workspace_boot(store, context)
    value = store.chart_document(boot['identity'])
    # Every supported point shape carries canonical coordinates, including path vertices.
    for kind, points in [
        ('trend', [['2026-01-06', 10.123456789], ['2026-01-12', 11.234567891]]),
        ('path', [['2026-01-06', 10.1], ['2026-01-07', 11.2], ['2026-01-08', 12.3]]),
        ('long', [['2026-01-06', 10.1]]),
        ('channel', [['2026-01-06', 10], ['2026-01-14', 12], ['2026-01-07', 11.35]]),
    ]:
        value['drawings'].append(make_drawing(kind, points, created_at='2026-01-14',
                                              settings=value['settings']))
    store.save_chart_document(boot['identity'], value, 0)
    original = store.chart_document(boot['identity'])['drawings']
    boot = workspace_boot(store, context)
    bridge = ChartBridge(store, boot)
    dates = [pd.Timestamp(row['date']) for row in boot['series'][timeframe]]
    objects = [drawing_to_frontend(obj, dates, timeframe) for obj in original]
    if timeframe == 'weekly':
        assert objects[0]['b']['index'] == 1  # Monday belongs to this Friday, not last Friday.
    bridge.save_state({'timeframe': timeframe, 'objects': objects}, 1)
    aggregate_saved = store.chart_document(boot['identity'])['drawings']
    assert [(o['points'], o['created_at']) for o in aggregate_saved] == [
        (o['points'], o['created_at']) for o in original]
    daily_objects = workspace_boot(store, context)['drawings']
    bridge.save_state({'timeframe': 'daily', 'objects': daily_objects}, 2)
    assert [o['points'] for o in store.chart_document(boot['identity'])['drawings']] == [
        o['points'] for o in original]


@pytest.mark.parametrize('timeframe', ['daily', 'weekly', 'monthly'])
def test_web_alert_uses_selected_period_and_its_last_completed_bar(tmp_path, timeframe):
    store = Store(tmp_path)
    frame = bars(pd.bdate_range('2026-01-05', periods=20).strftime('%Y-%m-%d').tolist())
    from workbench.market import save_dataset
    save_dataset(store, 'sz.000001', frame, 's', 'unknown')
    boot = workspace_boot(store, dict(frame=frame, record={'source': 's'},
                                     code='sz.000001', timeframe='daily'))
    # Historical fixture: all three periods are closed at this explicit clock.
    result = ChartBridge(store, boot, clock=lambda: '2026-02-02T20:00:00+08:00').create_price_alert(
        12.5, timeframe=timeframe)
    saved = store.chart_document(boot['identity'])['alerts'][0]
    assert saved['timeframe'] == timeframe
    assert saved['cursor'] == boot['series'][timeframe][-1]['date']
    assert saved['events'] == result['alert']['events'] == []
    if timeframe == 'monthly':
        assert saved['cursor'] != frame.date.iloc[-1]


def test_web_alert_rejects_unavailable_period_without_writing(tmp_path):
    store = Store(tmp_path)
    boot = workspace_boot(store, dict(frame=bars(), record={'source': 's'},
                                     code='sz.000001', timeframe='daily'))
    with pytest.raises(ValueError, match='该周期的真实行情'):
        ChartBridge(store, boot).create_price_alert(12.5, timeframe='5m')
    assert store.chart_document(boot['identity'])['revision'] == 0


def test_chart_close_waits_for_frontend_ack_and_can_retry_failure(tmp_path):
    import threading

    class Window:
        def __init__(self):
            self.started = threading.Event()
            self.destroyed = False
            self.discard = False

        def evaluate_js(self, script):
            assert 'aplusFlushAndClose' in script
            self.started.set()
            return True

        def destroy(self):
            self.destroyed = True

        def create_confirmation_dialog(self, title, message):
            assert '放弃未保存' in message
            return self.discard

    store = Store(tmp_path)
    bridge = ChartBridge(store, workspace_boot(store, dict(
        frame=bars(), record={'source': 's'}, code='sz.000001', timeframe='daily')))
    window = Window()
    guard = ChartCloseGuard(window, bridge)
    assert guard.request() is False
    assert window.started.wait(2)
    assert guard.request() is False and not window.destroyed
    bridge.cancel_close()
    assert not guard.flushing
    assert guard.request() is False
    bridge.finish_close()
    assert window.destroyed and guard.request() is True
    # Discarding an unsaved edit requires an explicit native-dialog confirmation.
    other = Window()
    other.discard = True
    guard = ChartCloseGuard(other, bridge)
    bridge.cancel_close()
    assert other.destroyed and guard.request() is True


@pytest.mark.parametrize('kind,target,stop', [('long',14,8),('short',6,12)])
def test_native_position_analysis_matches_risk_lot_leverage_and_precision(kind,target,stop):
    from workbench.chart_workspace import document, risk_readout, validate_document
    value = document()
    obj = make_drawing(kind,[['2026-10-15',10]],created_at='2026-10-15',settings=value['settings'])
    obj['points'] = [['2026-10-15',10],['2026-10-15',stop],['2026-10-19',target],['2026-10-19',10]]
    obj['web'] = dict(account_size=5000,risk_value=10,risk_unit='percent',leverage=1,lot_size=1)
    text, ratio, quantity = risk_readout(obj)
    assert ratio == 2 and quantity == 250 and '非交易建议' in text
    obj['web']['leverage'] = .1
    assert risk_readout(obj)[2] == 50
    obj['web'].update(lot_size=3,qty_precision='2')
    assert risk_readout(obj)[2] == 16.66
    obj['web'].update(lot_size=1,point_value=10,qty_precision='default')
    assert risk_readout(obj)[2] == 5
    value['drawings'] = [obj]
    validated_web = validate_document(value)['drawings'][0]['web']
    assert validated_web['lot_size'] == 1 and validated_web['point_value'] == 10
    obj['web']['leverage'] = float('nan')
    with pytest.raises(ValueError,match='有限正数'):
        validate_document(value)


@pytest.mark.native_process
@pytest.mark.parametrize(
    ('scale', 'width', 'height'),
    [(1.25, 1000, 700), (1.5, 1100, 620), (2.0, 1490, 850), (2.0, 1490, 700)],
    ids=['125pct', '150pct', '200pct', '200pct-undo-regression'],
)
def test_compat_chart_toolbar_remains_reachable_when_resized(tmp_path, monkeypatch, scale, width, height):
    import tkinter as tk
    from unittest.mock import Mock

    from gui.chart_workspace import TOOLS, ChartWorkspaceDialog

    root = tk.Tk()
    root.withdraw()
    dialog = None
    try:
        root.tk.call('tk', 'scaling', scale * 96 / 72)
        monkeypatch.setattr(ChartWorkspaceDialog, 'schedule_render', lambda self, event=None: None)
        undo, hide, remove = Mock(), Mock(), Mock()

        def undo_spy(self):
            undo()

        monkeypatch.setattr(ChartWorkspaceDialog, 'undo', undo_spy)
        monkeypatch.setattr(ChartWorkspaceDialog, 'toggle_hide', lambda self, scope: hide(scope))
        monkeypatch.setattr(ChartWorkspaceDialog, 'remove_scope', lambda self, scope: remove(scope))
        dialog = ChartWorkspaceDialog(
            root, Store(tmp_path), frame=bars(), record={'source': 'test'}, code='sz.000001',
            name='测试证券（兼容图表窄窗缩放回归样本）',
        )
        topbar, _, body, _ = dialog.top.winfo_children()
        tools_view, tools_scroll = body.winfo_children()[0].winfo_children()
        tools = tools_view.winfo_children()[0]
        def toolbar_controls(parent):
            for widget in parent.winfo_children():
                if isinstance(widget, (tk.Button, tk.Menubutton)):
                    yield widget
                elif isinstance(widget, tk.Frame):
                    yield from toolbar_controls(widget)

        controls = list(toolbar_controls(topbar))
        left_controls = list(toolbar_controls(tools))
        assert len(controls) == 15
        assert len(left_controls) == len(TOOLS) + 3
        undo_button = next(button for button in controls
                           if isinstance(button, tk.Button) and 'undo_spy' in button.cget('command'))
        eye, trash = [widget for widget in left_controls if isinstance(widget, tk.Menubutton)]
        assert eye.menu.entrycget(0, 'label') == '隐藏／显示所有图形'
        assert trash.menu.entrycget(0, 'label') == '移除所有图形'

        def check_control(widget):
            # Every ancestor must contain the button even when another window covers the dialog.
            assert widget.winfo_ismapped(), widget
            assert widget.winfo_width() >= widget.winfo_reqwidth(), widget
            assert widget.winfo_height() >= widget.winfo_reqheight(), widget
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            parent = widget.master
            while True:
                px, py = parent.winfo_rootx(), parent.winfo_rooty()
                assert px <= x and x + widget.winfo_width() <= px + parent.winfo_width(), widget
                assert py <= y and y + widget.winfo_height() <= py + parent.winfo_height(), widget
                if parent is dialog.top:
                    break
                parent = parent.master

        # Windows 窗口管理器会把超出屏幕的顶层窗口夹到屏宽：CI 上
        # 1850/1490 的请求实际只得到 1028，精确宽度断言因此失败
        # （run 45880715345，两档同错）。先探明本屏实际允许的最大
        # 宽度，再按该上限取目标宽度；大屏上探明值不小于请求值，
        # 不改变原有覆盖。单行断言只在当前宽度确实容得下一行时
        # 才要求，与 fit_topbar 的换行条件是同一口径。
        dialog.top.geometry(f'10000x{height}+0+0')
        root.update()
        max_width = dialog.top.winfo_width()
        wide = min(1850, max_width)
        narrow = min(width, max_width)

        def one_row_fits():
            return sum(child.winfo_reqwidth()
                       for child in topbar.winfo_children()) <= topbar.winfo_width()

        for window_width in (narrow, wide, narrow):
            dialog.top.geometry(f'{window_width}x{height}+0+0')
            root.update()
            assert dialog.top.winfo_width() == window_width
            for widget in controls:
                check_control(widget)
            if window_width == wide and one_row_fits():
                assert len({button.winfo_rooty() for button in controls}) == 1
            content_height = tools.winfo_height()
            overflow = content_height > tools_view.winfo_height()
            assert bool(tools_scroll.winfo_ismapped()) == overflow
            if overflow:
                check_control(tools_scroll)
            for widget in left_controls:
                if overflow:
                    root.tk.call(tools_scroll.cget('command'), 'moveto', widget.winfo_y() / content_height)
                    root.update()
                check_control(widget)

        cover = tk.Toplevel(root)
        cover.overrideredirect(True)
        cover.attributes('-topmost', True)
        cover.geometry(f'{dialog.top.winfo_width()}x{dialog.top.winfo_height()}'
                       f'+{dialog.top.winfo_rootx()}+{dialog.top.winfo_rooty()}')
        cover.lift()
        root.update()
        assert cover.winfo_viewable()
        for widget in [*controls, eye, trash]:
            check_control(widget)
        x, y = undo_button.winfo_width() // 2, undo_button.winfo_height() // 2
        for event in ('<Enter>', '<ButtonPress-1>', '<ButtonRelease-1>', '<Leave>'):
            undo_button.event_generate(event, x=x, y=y)
        undo.assert_called_once_with()
        eye.menu.invoke(0)
        trash.menu.invoke(0)
        hide.assert_called_once_with('drawings')
        remove.assert_called_once_with('drawings')
    finally:
        # ttkbootstrap keeps a process-wide popdown subscription for the
        # replay combobox, keyed by its widget path. The conftest fixture
        # resets Style.instance after each test, so the next case builds a
        # fresh Style and republishes to this destroyed widget, which raises
        # TclError. Drop the stale entry before destroying the root, so the
        # four cases can run in one process (Linux; Windows runs each case
        # in its own process via native_process).
        replaybar = getattr(dialog, 'replaybar', None) if dialog is not None else None
        if replaybar is not None:
            from ttkbootstrap.publisher import Publisher
            for widget in replaybar.winfo_children():
                if widget.winfo_class() == 'TCombobox':
                    Publisher.unsubscribe(widget.winfo_pathname(widget.winfo_id()))
        root.destroy()


@pytest.mark.native_process
@pytest.mark.parametrize('direction', ['forward', 'backward'])
def test_compat_chart_sidebar_keyboard_focus_scrolls_into_view(tmp_path, monkeypatch, direction):
    import tkinter as tk

    from ttkbootstrap.publisher import Publisher

    from gui.chart_workspace import ChartWorkspaceDialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.tk.call('tk', 'scaling', 2 * 96 / 72)
        monkeypatch.setattr(ChartWorkspaceDialog, 'schedule_render', lambda self, event=None: None)
        dialog = ChartWorkspaceDialog(
            root, Store(tmp_path), frame=bars(), record={'source': 'test'}, code='sz.000001',
            name='测试证券',
        )
        replay_combo = next(widget for widget in dialog.replaybar.winfo_children()
                            if widget.winfo_class() == 'TCombobox')
        Publisher.unsubscribe(replay_combo.winfo_pathname(replay_combo.winfo_id()))
        dialog.top.minsize(980, 1)
        dialog.top.geometry('980x300')
        root.update()
        body = dialog.top.winfo_children()[2]
        view = body.winfo_children()[0].winfo_children()[0]
        tools = view.winfo_children()[0]
        buttons = [widget for widget in tools.winfo_children() if isinstance(widget, tk.Button)]
        height = view.winfo_height()
        content_height = tools.winfo_reqheight()
        assert content_height > height

        def bottom(widget):
            return widget.winfo_y() + widget.winfo_height()

        if direction == 'forward':
            target = next(button for button in buttons if button.winfo_y() >= height)
            source = target.tk_focusPrev()
            start = bottom(source) - height
            expected = bottom(target) - height
            assert source.tk_focusNext() is target
        else:
            target = buttons[2]
            source = target.tk_focusNext()
            start = source.winfo_y()
            expected = target.winfo_y()
            assert source.tk_focusPrev() is target

        view.yview_moveto(start / content_height)
        root.update()
        before = view.canvasy(0)
        assert before <= source.winfo_y() < bottom(source) <= before + height
        assert bottom(target) <= before or target.winfo_y() >= before + height
        # Deliver the event from Tk's traversal target without involving window activation.
        source.event_generate('<FocusIn>')
        assert view.canvasy(0) == before
        target.event_generate('<FocusIn>')
        root.update()
        assert view.canvasy(0) == expected
        assert expected <= target.winfo_y() < bottom(target) <= expected + height
    finally:
        root.destroy()
