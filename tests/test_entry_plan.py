"""Live plan projection, independent of the frozen signal and legacy archives."""
import json

import pandas as pd
import pytest

from tests.entry_plan_probe import awil_bars, awil_spec
from workbench.h2_plan import project_plan
from workbench.snapshot import _hit
from workbench.strategies import signal_at_end, verify_frozen
from workbench.prices import signal_plan
from workbench.store import Store, dumps


def test_awil_live_and_research():
    verify_frozen()
    bars, spec = awil_bars(), awil_spec()
    raw = signal_at_end(spec, bars, plan_prices=False)
    live = signal_at_end(spec, bars)
    assert 'reference_high' not in raw
    assert raw['entry'] == live['reference_high'] == 151.89
    assert live['entry'] == 151.90
    assert raw['stop'] == live['stop'] == 144.89
    assert live['target'] == 165.92
    assert live['abandon_price'] == 155.40
    assert live['rating'] == raw['rating']
    hit = _hit(dict(id='1', code=bars.attrs['code'], strategy=spec.id, version='v',
                    setup_date=live['setup_date'], timeframe='daily', payload=dumps(live)), {})
    assert hit['entry'] == 151.90
    assert hit['plan']['reference_high'] == 151.89
    assert hit['plan']['abandon_price'] == 155.40


def test_ecovacs_current_tracking_high():
    bars = pd.DataFrame(dict(date=['2026-12-18', '2026-12-21', '2026-12-22'],
                             high=[60., 59., 58.55], low=[57., 56., 56.]))
    structure = dict(h2_setup_date='2026-12-21', bo_date='2026-12-18',
                     gap_floor=55.60, mm_target=70.)
    plan = project_plan(bars, structure, 'sh.603486')
    assert plan['reference_high'] == plan['entry_reference_high'] == 58.55
    assert plan['entry'] == plan['entry_plan_price'] == 58.56
    assert plan['stop'] == 55.59
    assert plan['target'] == plan['two_r_target'] == 64.50
    assert plan['abandon_price'] == 60.04
    assert plan['mm_target'] == 70.


@pytest.mark.parametrize('strategy', ['STRATEGY_STRUCTURAL_GAP', 'STRATEGY_GAP_PINBAR',
                                      'STRATEGY_3K', 'STRATEGY_MONTHLY_RANGE_BREAK'])
def test_fangsheng_and_measured_targets(strategy):
    mm = 13.155647873389997
    plan = signal_plan(strategy, {'code': 'sh.603998'}, 11.93, 11.28, mm)
    assert plan['reference_high'] == 11.93
    assert plan['entry'] == 11.94
    assert plan['target'] == plan['mm_target'] == mm
    assert plan['two_r_target'] == 13.26
    assert plan['mm_r_multiple'] == pytest.approx((mm - 11.94) / .66)
    assert plan['abandon_price'] == 12.27


def test_mtr_adjusted_stop_and_fund_tick():
    plan = signal_plan('MTR_MASTER', {'code': 'sh.601963'}, 10.33, 9.52203542027, 12.)
    assert plan['entry'] == 10.34
    assert plan['target'] == pytest.approx(10.34 + 2 * (10.34 - 9.52203542027))
    fund = signal_plan('STRATEGY_AWIL', {'code': 'sh.510300'}, 3.4561, 3., 4.)
    assert fund['price_tick'] == .001
    assert fund['entry'] == 3.458
    assert signal_plan('plugin', {}, 10., 9., 12.) == {}


def test_scan_keeps_old_observation_and_manual_plan(tmp_path):
    from tests.test_workbench import wait_for
    from workbench.market import save_dataset
    from workbench.service import Service
    from workbench.store import digest, now
    from workbench.strategies import catalog

    store = Store(tmp_path / 'isolated')
    bars = awil_bars()
    code, day = bars.attrs['code'], bars.date.iloc[-1]
    spec = catalog(store)['STRATEGY_AWIL']
    did = save_dataset(store, code, bars, 'csv', '前复权')
    old_id = digest(f'{did}|{spec.id}|{spec.version}|daily|{day}'.encode())
    old = dumps(signal_at_end(spec, bars, plan_prices=False))
    store.execute('INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                  (old_id, 'old', code, spec.id, spec.version, 'daily', day, day, did, old, now()))
    store.save_plan(old_id, '观察', 151.89, 144.89, 165.89, 100, '旧记录')
    before = store.rows('SELECT * FROM plans')
    service = Service(store)
    settings = dict(datasets=[did], strategies=[spec.id], timeframe='daily', asof=day)
    try:
        first = wait_for(store, service.submit('scan', settings))
        new_id, = json.loads(first['result'])['observation_ids']
        assert new_id != old_id
        rows = {r['id']: r['payload'] for r in store.rows('SELECT id,payload FROM observations')}
        assert rows[old_id] == old
        live = json.loads(rows[new_id])
        assert (live['reference_high'], live['entry'], live['target']) == (151.89, 151.90, 165.92)
        second = wait_for(store, service.submit('scan', settings))
        assert json.loads(second['result'])['reused'] == 1
        assert store.rows('SELECT * FROM plans') == before
    finally:
        service.pool.shutdown()


def test_gap_annotation_uses_archived_trigger_without_changing_detector():
    from gui.chart_annotations import gap_annotation_frame, info_panel_lines
    frame = pd.DataFrame([dict(date='2026-12-22', struct_gap_floor_exact=11.28,
                               struct_gap_prior_low=10., struct_gap_top_exact=11.72,
                               entry_struct_gap=11.93)])
    payload = dict(setup_date='2026-12-22', reference_high=11.93, entry=11.94, stop=11.28, target=13.)
    chart = gap_annotation_frame(frame, payload, 'STRATEGY_STRUCTURAL_GAP')
    assert chart.iloc[0].entry_struct_gap == 11.94
    assert frame.iloc[0].entry_struct_gap == 11.93
    assert 'Entry 11.94' in info_panel_lines(payload, {}, frame)[0]
