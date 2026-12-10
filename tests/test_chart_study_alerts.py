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
