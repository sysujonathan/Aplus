"""Verified closed-bar technical alert tests shared with the chart calculations."""

import json
from pathlib import Path
import shutil
import subprocess

import pandas as pd
import pytest

from gui.chart_alerts import alert_event_text
from gui.chart_bridge import ChartBridge, workspace_boot
from workbench.chart_technical_studies import rsi_divergences, technical_alert_study, technical_alert_values
from workbench.chart_workspace import create_alert, evaluate_alert
from workbench.market import save_dataset
from workbench.store import Store


def test_alert_formulas_match_chart_display():
    node = shutil.which('node')
    if not node:
        pytest.skip('Side-by-side chart comparison requires Node.js')
    script = Path(__file__).with_name('chart_technical_studies.cjs')
    result = subprocess.run([node, str(script)], check=True, capture_output=True, encoding='utf-8', timeout=20)
    oracle = json.loads(result.stdout)
    frame = pd.DataFrame(oracle['parityRows'])
    for case in oracle['parity']:
        study = technical_alert_study(case['study'])
        values = technical_alert_values(frame, study)
        for actual, expected in zip(values, case['values'], strict=True):
            if expected is None:
                assert pd.isna(actual), study
            else:
                assert actual == pytest.approx(expected, abs=1e-9), study
    frame = pd.DataFrame(oracle['pRows'])
    for case in oracle['pOracle']:
        snap = technical_alert_study(dict(kind='weeklyPivots', plot=case['plot'], settings={}))
        result = technical_alert_values(frame, snap)
        for actual, expected in zip(result, case['values'], strict=True):
            if expected is None:
                assert pd.isna(actual)
            else:
                assert actual == pytest.approx(expected)
    for kind, rows_key, oracle_key in (('dailyPivots', 'pRows', 'dOracle'),
                                       ('monthlyPivots', 'mRows', 'mOracle')):
        frame = pd.DataFrame(oracle[rows_key])
        for case in oracle[oracle_key]:
            snap = technical_alert_study(dict(kind=kind, plot=case['plot'], settings={}))
            result = technical_alert_values(frame, snap)
            for actual, expected in zip(result, case['values'], strict=True):
                if expected is None:
                    assert pd.isna(actual), (kind, case['plot'])
                else:
                    assert actual == pytest.approx(expected), (kind, case['plot'])
    frame = pd.DataFrame(oracle['divergenceRows'])
    study = technical_alert_study(dict(kind='rsi', plot='divergence', settings=oracle['divergenceConfig']))
    events = rsi_divergences(frame, technical_alert_values(frame, study), study['settings'])
    assert len(events) == len(oracle['bullish']) == 1
    for key, expected in oracle['bullish'][0].items():
        assert events[0][key] == (pytest.approx(expected) if isinstance(expected, float) else expected)
    seed = frame.iloc[:6]
    alert = create_alert(name='底背离', code='sh.600000', source='腾讯分钟行情', adjustment='不复权',
                         timeframe='5m', target='technical', condition='rsi_bullish_divergence', value=0,
                         frame=seed, study=study)
    before = '2026-11-05T10:04:59+08:00'
    confirmed = '2026-11-05T10:05:00+08:00'
    assert evaluate_alert(alert, frame, now=before) == (alert, None)
    assert evaluate_alert(alert, frame, now=confirmed, replay=True) == (alert, None)
    checked, event = evaluate_alert(alert, frame, now=confirmed)
    assert event['pivot_bar'] == frame.date.iloc[5] and event['bar'] == frame.date.iloc[6]
    assert event['study_value'] == pytest.approx(events[0]['value'])
    assert '摆点' in alert_event_text(event)
    assert evaluate_alert(checked, frame, now=confirmed) == (checked, None)
    with pytest.raises(ValueError,match='启用 RSI 背离'):
        technical_alert_study(dict(kind='rsi',plot='divergence',settings={'length':2}))


def sample_frame(minutes=False):
    dates = (['2026-11-17 10:01', '2026-11-17 10:02', '2026-11-17 10:03', '2026-11-17 10:04']
             if minutes else ['2026-11-17', '2026-11-18', '2026-11-19', '2026-11-20'])
    close = [10, 11, 10, 12]
    return pd.DataFrame(dict(date=dates, open=close, high=close, low=close, close=close, volume=100))


def test_rsi_alert_ignores_replay_forming_and_already_checked_bars():
    rows = sample_frame(minutes=True)
    alert = create_alert(name='RSI 70', code='sh.600000', source='腾讯分钟行情', adjustment='不复权',
                         timeframe='1m', target='technical', condition='cross_up', value=70,
                         frame=rows.iloc[:3], active_after='2026-11-17T10:03:01+08:00',
                         study={'kind':'rsi', 'plot':'value', 'settings':{'length':2}})
    early = '2026-11-17T10:03:59+08:00'
    now = '2026-11-17T10:04:00+08:00'
    assert evaluate_alert(alert, rows, now=early) == (alert, None)
    assert evaluate_alert(alert, rows, now=now, replay=True) == (alert, None)
    checked, event = evaluate_alert(alert, rows, now=now)
    assert checked['cursor'] == rows.date.iloc[-1]
    assert event['price'] == 12 and event['study_value'] == pytest.approx(83.3333333)
    assert '指标值' in alert_event_text(event)
    assert evaluate_alert(checked, rows, now=now) == (checked, None)


def test_lag_alert_timestamps_the_new_close_not_its_left_shifted_drawing():
    frame = sample_frame(minutes=True)
    alert = create_alert(name='迟行原柱', code='sh.600000', source='腾讯分钟行情', adjustment='不复权',
                         timeframe='1m', target='technical', condition='cross_up', value=11,
                         frame=frame.iloc[:3], study={'kind':'ichimoku','plot':'lag','settings':{'displacement':3}})
    assert evaluate_alert(alert, frame, now='2026-11-17T10:03:59+08:00') == (alert,None)
    now = '2026-11-17T10:04:00+08:00'
    assert evaluate_alert(alert, frame, now=now, replay=True) == (alert,None)
    checked,event = evaluate_alert(alert,frame,now=now)
    assert event['bar'] == '2026-11-17 10:04' and event['study_value'] == 12
    assert evaluate_alert(checked,frame,now=now) == (checked,None)


def test_weekly_pivot_alert_real_bridge_closed_sessions_and_exact_coverage(tmp_path):
    from workbench.exchange_calendar import SCHEDULES
    store=Store(tmp_path); code='sh.600000'
    days=['2026-09-'+d for d in ('21','22','23','24','28')]
    frame=pd.DataFrame(dict(date=days,open=10.,high=15.,low=5.,close=10.,volume=100))
    study=dict(kind='weeklyPivots',plot='r5',settings={})
    assert technical_alert_values(frame,study).iloc[-1] == 35
    # A holiday row is not evidence for a complete exchange week.
    closed_day=frame.iloc[[3]].assign(date='2026-09-25')
    assert pd.isna(technical_alert_values(pd.concat([frame.iloc[:4],closed_day,frame.iloc[4:]]),study).iloc[-1])
    for broken in (frame.drop(index=1),frame.drop(index=3),
                   pd.concat([frame.iloc[:2],frame.iloc[1:]],ignore_index=True),
                   frame.assign(forming=[False,True,False,False,False])):
        assert pd.isna(technical_alert_values(broken,study).iloc[-1])
    save_dataset(store,code,frame,'test','qfq')
    ctx=dict(frame=frame,code=code,timeframe='daily',record=dict(source='test',adjustment='qfq'))
    boot=workspace_boot(store,ctx)
    assert boot['studyCalendar'] == SCHEDULES
    assert workspace_boot(store,{**ctx,'code':'us.AAPL'})['studyCalendar'] is None
    bridge=ChartBridge(store,boot,clock=lambda:'2026-09-24T19:00:00+08:00')
    alert=bridge.create_study_alert(study,'daily','above',30,'前周R5','bar_close',None)['alert']
    assert alert['cursor']==days[-2] and not alert['events']
    now='2026-09-28T19:00:00+08:00'
    assert evaluate_alert(alert,frame,now='2026-09-28T18:59:59+08:00') == (alert,None)
    assert evaluate_alert(alert,frame,now=now,replay=True)==(alert,None)
    checked,event=evaluate_alert(alert,frame,now=now)
    assert event['study_value']==35 and event['bar']==days[-1]
    assert evaluate_alert(checked,frame,now=now)==(checked,None)
    for code,unit in [('us.AAPL','daily'),('sh.600000','weekly'),('sh.600000','1m')]:
        with pytest.raises(ValueError,match='周枢轴'):
            create_alert(name='不支持',code=code,source='test',adjustment='qfq',timeframe=unit,
                         target='technical',condition='above',value=1,frame=frame,study=study)


def test_daily_and_monthly_pivot_hand_checked_complete_periods_only():
    # Hand check, daily: prior session H=15, L=5, C=10 -> P=(15+5+10)/3=10,
    # R1=2P-L=15, S1=2P-H=5, R5=4P+H-4L=35, S5=4P-4H+L=-15.
    days = ['2026-09-' + d for d in ('21', '22', '23', '24', '28')]  # 25th closed
    frame = pd.DataFrame(dict(date=days, open=10., high=15., low=5., close=10., volume=100))
    for plot, expected in (('p', 10), ('r1', 15), ('s1', 5), ('r5', 35), ('s5', -15)):
        values = technical_alert_values(frame, dict(kind='dailyPivots', plot=plot, settings={}))
        assert pd.isna(values.iloc[0]) and values.iloc[1:].eq(expected).all(), plot
        # Replay prefix: truncating never changes earlier values (no look-ahead).
        for k in range(1, len(frame) + 1):
            prefix = technical_alert_values(frame.iloc[:k], dict(kind='dailyPivots', plot=plot, settings={}))
            pd.testing.assert_series_equal(prefix, values.iloc[:k])
    daily = dict(kind='dailyPivots', plot='p', settings={})
    # Missing prior session (23rd) leaves the 24th blank; no older day substitutes.
    assert pd.isna(technical_alert_values(frame.drop(index=2), daily).iloc[2])
    # A forming prior session is not evidence either.
    assert pd.isna(technical_alert_values(
        frame.assign(forming=[False, True, False, False, False]), daily).iloc[2])
    # Hand check, monthly: complete October 2026 with H=15, L=5, last C=10
    # gives the same levels as above for November.
    from datetime import date, timedelta
    from workbench.exchange_calendar import is_trading_day
    october = [date(2026, 10, 1) + timedelta(days=i) for i in range(31)]
    sessions = [d.isoformat() for d in october if is_trading_day(d) is True]
    month = pd.DataFrame(dict(date=[*sessions, '2026-11-02'], open=10., high=15.,
                              low=5., close=10., volume=100))
    monthly = dict(kind='monthlyPivots', plot='r5', settings={})
    values = technical_alert_values(month, monthly)
    assert values.iloc[:-1].isna().all() and values.iloc[-1] == 35
    for k in range(1, len(month) + 1):
        prefix = technical_alert_values(month.iloc[:k], monthly)
        pd.testing.assert_series_equal(prefix, values.iloc[:k])
    # One missing October session blanks the whole of November.
    assert pd.isna(technical_alert_values(month.drop(index=3), monthly).iloc[-1])
    assert pd.isna(technical_alert_values(
        month.assign(forming=[i == 3 for i in range(len(month))]), monthly).iloc[-1])
    # Alert gate mirrors weekly pivots, with per-period wording.
    for kind, label in (('dailyPivots', '日枢轴'), ('monthlyPivots', '月枢轴')):
        with pytest.raises(ValueError, match=label):
            create_alert(name='不支持', code='us.AAPL', source='test', adjustment='qfq',
                         timeframe='daily', target='technical', condition='above', value=1,
                         frame=frame, study=dict(kind=kind, plot='p', settings={}))


def test_cci_negative_threshold_fires_once_at_close():
    rows = sample_frame(minutes=True)
    rows.loc[:, 'close'] = [1.0, 2.0, 3.0, 1.0]
    alert = create_alert(name='CCI -50', code='sh.600000', source='腾讯分钟行情', adjustment='不复权',
                         timeframe='1m', target='technical', condition='cross_down', value=-50,
                         frame=rows.iloc[:3], active_after='2026-11-17T10:03:01+08:00',
                         study={'kind':'cci', 'plot':'value', 'settings':{'length':3}})
    early = '2026-11-17T10:03:59+08:00'
    now = '2026-11-17T10:04:00+08:00'
    assert evaluate_alert(alert, rows, now=early) == (alert, None)
    assert evaluate_alert(alert, rows, now=now, replay=True) == (alert, None)
    checked, event = evaluate_alert(alert, rows, now=now)
    assert event['study_value'] == pytest.approx(-100)
    assert evaluate_alert(checked, rows, now=now) == (checked, None)


def test_bridge_saves_immutable_parameters_and_reseeds_on_edit(tmp_path):
    store = Store(tmp_path)
    code = 'sh.600000'
    rows = sample_frame()
    save_dataset(store, code, rows, 'test', 'qfq')
    boot = workspace_boot(store, dict(frame=rows, code=code, timeframe='daily',
                                     record={'source':'test', 'adjustment':'qfq'}))
    bridge = ChartBridge(store, boot, clock=lambda:'2026-11-21T20:00:00+08:00')
    study = {'kind':'macd', 'plot':'histogram', 'settings':{'fast':2, 'slow':3, 'timeframe':'daily'}}
    with pytest.raises(ValueError, match='计算周期'):
        bridge.create_study_alert(study, 'weekly', 'cross', 0, 'MACD', 'once', None)
    created = bridge.create_study_alert(study, 'daily', 'cross', -.1, 'MACD', 'once', None)['alert']
    assert created['value'] == -.1 and created['events'] == []
    study['settings']['fast'] = 1
    result = bridge.update_alert(created['id'], {'condition':'cross_down', 'value':0})['alerts'][0]
    assert result['value'] == 0 and result['study']['plot'] == 'histogram'
    assert result['study']['settings']['fast'] == 2
    assert result['cursor'] == rows.date.iloc[-1]
    with pytest.raises(ValueError, match='新提醒'):
        bridge.update_alert(created['id'], {'timeframe':'weekly'})
    with pytest.raises(ValueError, match='阈值'):
        bridge.create_study_alert({'kind':'rsi', 'plot':'value', 'settings':{}},
                                  'daily', 'above', 101, 'RSI', 'once', None)

def test_volume_and_negative_williams_alerts_reject_partial_data_and_replay():
    rows = sample_frame(minutes=True)
    rows['volume'] = [0.0, 10., 30., 50.]
    rows['close'] = [7., 8., 7., 6.]
    rows['open'] = rows.close
    rows['high'], rows['low'] = rows.close + 1, rows.close - 1
    now = '2026-11-17T10:04:00+08:00'
    for kind, threshold, options in [('obv', -40, {}), ('williams', -60, {'length':2})]:
        alert = create_alert(name=kind, code='sh.600000', source='腾讯分钟行情', adjustment='不复权',
                             timeframe='1m', target='technical', condition='below', value=threshold,
                             frame=rows.iloc[:3], study={'kind':kind,'plot':'value','settings':options})
        assert evaluate_alert(alert, rows, now=now, replay=True) == (alert, None)
        checked, event = evaluate_alert(alert, rows, now=now)
        assert event is not None and event['study_value'] < threshold
        assert evaluate_alert(checked, rows, now=now) == (checked, None)
        if kind == 'obv':
            bad = rows.copy()
            bad['volume_partial'] = [False,True,False,False]
            assert evaluate_alert(alert, bad, now=now)[1] is None
