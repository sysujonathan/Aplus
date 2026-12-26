"""Issue #298: historical chart values do not become scan data."""
from types import SimpleNamespace
import threading

import pandas as pd
import pytest

from gui.chart_bridge import _bars, _resample, workspace_boot
from workbench.market import load_dataset, save_dataset
from workbench.store import Store
from workbench.strategies import prepare
from workbench.weekly_chart_history import (CHART_START, backfill, extended_daily,
                                            invalidate_prefix, _record)


CODE = 'sh.600000'
SOURCE = 'baostock'


def bars(start, end):
    dates = pd.bdate_range(start, end)
    # Deterministic price based on absolute date, not slice origin.
    price = pd.Series((dates - pd.Timestamp(CHART_START)).days / 100 + 12.0)
    return pd.DataFrame(dict(date=dates.strftime('%Y-%m-%d'), open=price,
                             high=price+.2, low=price-.3, close=price+.1, volume=1000.))


def fixture(tmp_path, source=SOURCE):
    store = Store(tmp_path / 'runtime')
    full = bars(CHART_START, '2026-12-25')
    normal = full.loc[full.date >= '2024-12-25'].reset_index(drop=True)
    did = save_dataset(store, CODE, normal, source, '前复权')
    _, record = load_dataset(store, did)
    return store, full, normal, record


def fake_service(store):
    return SimpleNamespace(store=store, check_stop=lambda job: None,
                           progress=lambda *args: None, cancel_flags={'job': threading.Event()})


class FakeProvider:
    def __init__(self, full, calls):
        self.full, self.calls = full, calls

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def fetch(self, code, start, end):
        self.calls.append((code,start,end))
        return self.full[self.full.date.between(start, end)].copy()


def run(store, full, calls):
    return backfill(fake_service(store), 'job',
                    dict(source=SOURCE, codes=[CODE], chart_history_start=CHART_START),
                    {}, factory=lambda: FakeProvider(full, calls))


def assert_series(actual, expected):
    pd.testing.assert_frame_equal(pd.DataFrame(actual), pd.DataFrame(expected),
                                  check_exact=False, check_dtype=False, rtol=1e-10)


def test_chart_prefix_reuses_existing_daily_and_scan_exactly(tmp_path):
    store, full, normal, record = fixture(tmp_path)
    context = dict(code=CODE, timeframe='daily', context_kind='candidate', record=record,
                   embedded=True, frame=prepare(normal, 'daily', normal.date.iloc[-1]),
                   display_frame=normal)
    before = workspace_boot(store, context)
    daily_scan = prepare(normal, 'daily', normal.date.iloc[-1])
    weekly_scan = prepare(normal, 'weekly', normal.date.iloc[-1])
    original = (store.root / record['path']).read_bytes()
    calls = []
    report = run(store, full, calls)
    assert report['complete'] and report['saved'] == 1 and len(calls) == 1
    assert calls[0] == (CODE, CHART_START, normal.date.iloc[4])
    # One actual immutable chart artifact, no second scan dataset or coverage.
    assert len(store.rows('SELECT * FROM datasets')) == 1
    assert (store.root / record['path']).read_bytes() == original
    after = workspace_boot(store, context)
    assert before['series']['daily'] == after['series']['daily']
    assert_series(after['series']['weekly'], _bars(_resample(full, 'W-FRI')))
    assert_series(after['series']['monthly'], _bars(_resample(full, 'ME')))
    assert len(after['series']['weekly']) > 520
    assert before['strategyEvidence'] == after['strategyEvidence']
    latest, _ = load_dataset(store, record['id'])
    pd.testing.assert_frame_equal(prepare(latest, 'daily', normal.date.iloc[-1]), daily_scan, check_dtype=False, check_exact=False)
    pd.testing.assert_frame_equal(prepare(latest, 'weekly', normal.date.iloc[-1]), weekly_scan, check_dtype=False, check_exact=False)
    prefix = _record(store, SOURCE, CODE)
    prefix_path = store.root / prefix['path']
    prefix_bytes = prefix_path.read_bytes()
    # Next normal tail update changes only normal snapshot. No older re-request
    # or re-pack, even when the canonical ID changes.
    newday = bars('2026-12-28','2026-12-28')
    updated = pd.concat([normal,newday], ignore_index=True)
    next_id = save_dataset(store, CODE, updated, SOURCE, '前复权')
    _, current = load_dataset(store, next_id)
    again = run(store, full, calls)
    assert again['reused'] == 1 and again['saved'] == 0 and len(calls) == 1
    assert prefix_path.read_bytes() == prefix_bytes
    extended = extended_daily(store, current, '2026-12-28')
    assert extended.date.iloc[0] == CHART_START
    assert extended.date.iloc[-1] == '2026-12-28'


def test_cutoff_and_source_adjustment_gate(tmp_path):
    store, full, normal, record = fixture(tmp_path)
    calls = []
    assert run(store, full, calls)['complete']
    cutoff = '2025-03-07'
    expected = full[full.date <= cutoff]
    actual = extended_daily(store, record, cutoff)
    pd.testing.assert_frame_equal(actual, expected.reset_index(drop=True), check_exact=False, check_dtype=False)
    assert extended_daily(store, dict(record, source='tickflow'), cutoff) is None
    assert extended_daily(store, dict(record, adjustment='不复权'), cutoff) is None
    # A changed adjustment must never splice旧价 and current prices.
    changed = normal.copy()
    changed.loc[:, ['open','high','low','close']] *= .5
    changed_id = save_dataset(store, CODE, changed, SOURCE, '前复权')
    _, changed_record = load_dataset(store, changed_id)
    assert extended_daily(store, changed_record, cutoff) is None
    invalidate_prefix(store, SOURCE, CODE)
    assert extended_daily(store, record, cutoff) is None
    assert _record(store, SOURCE, CODE)['stale'] is True


def test_wrong_anchor_does_not_register_prefix(tmp_path):
    store, full, normal, record = fixture(tmp_path)
    wrong = full.copy()
    wrong.loc[:, ['open','high','low','close']] *= 2
    calls = []
    report = run(store, wrong, calls)
    assert not report['complete'] and report['saved'] == 0 and report['errors']
    assert _record(store, SOURCE, CODE) is None
    assert extended_daily(store, record, normal.date.iloc[-1]) is None


def test_stale_and_corrupt_prefix_never_displayed(tmp_path):
    store, full, normal, record = fixture(tmp_path)
    assert run(store, full, [])['complete']
    prefix = _record(store, SOURCE, CODE)
    path = store.root / prefix['path']
    path.write_bytes(path.read_bytes()+b'\n')
    assert extended_daily(store, record, normal.date.iloc[-1]) is None


def test_weekly_candidate_uses_full_price_series_but_preserves_original_strategy_frame(tmp_path):
    store, full, normal, record = fixture(tmp_path)
    assert run(store, full, [])['complete']
    weekly = prepare(normal, 'weekly', normal.date.iloc[-1])
    context = dict(code=CODE, timeframe='weekly', context_kind='candidate',
                   record=dict(record, timeframe='weekly'), embedded=True,
                   frame=weekly.copy(), display_frame=weekly)
    before = context['frame'].copy(deep=True)
    boot = workspace_boot(store, context)
    assert_series(boot['bars'], _bars(_resample(full, 'W-FRI')))
    assert boot['series']['weekly'] == boot['bars']
    assert_series(boot['series']['monthly'], _bars(_resample(full, 'ME')))
    pd.testing.assert_frame_equal(context['frame'], before)


def test_first_fill_can_resume_after_cancel_without_redownloading_completed_stock(tmp_path):
    store, full, normal, record = fixture(tmp_path)
    other = 'sz.000001'
    save_dataset(store, other, normal, SOURCE, '前复权')
    svc = fake_service(store)
    calls = []
    class CancelAfterOne(FakeProvider):
        def fetch(self, code, start, end):
            if calls and code != calls[0][0]:
                raise InterruptedError('cancelled')
            return super().fetch(code, start, end)
    spec = dict(source=SOURCE, codes=[CODE,other], chart_history_start=CHART_START)
    with pytest.raises(InterruptedError):
        backfill(svc, 'job', spec, {}, factory=lambda: CancelAfterOne(full, calls))
    assert len(calls) == 1
    assert _record(store, SOURCE, calls[0][0])
    assert backfill(svc, 'job', spec, {}, factory=lambda: FakeProvider(full, calls))['complete']
    assert len(calls) == 2 and len({x[0] for x in calls}) == 2


def test_tickflow_batches_and_daily_scope_remain_independent(tmp_path):
    store, full, normal, record = fixture(tmp_path, 'tickflow')
    other = 'sz.000001'
    save_dataset(store, other, normal, 'tickflow', '前复权')
    calls, batches = [], []
    class Tick(FakeProvider):
        def preload(self, codes, start, end):
            batches.append((tuple(codes), start, end))
    svc = fake_service(store)
    spec = dict(source='tickflow', boards=['沪深主板'], chart_history_start=CHART_START)
    report = backfill(svc, 'job', spec, {}, factory=lambda: Tick(full, calls))
    assert report['saved'] == 2 and len(batches) == 1 and len(batches[0][0]) == 2
    assert not store.rows('SELECT * FROM meta WHERE key LIKE "sync_coverage%"')
    assert backfill(svc, 'job', spec, {}, factory=lambda: pytest.fail('unexpected vendor'))['reused'] == 2


def test_cooldown_or_transport_failure_is_chart_only(tmp_path):
    from workbench.provider_guard import ProviderError, ProviderGuard
    store, full, normal, record = fixture(tmp_path)
    class Bad(FakeProvider):
        def fetch(self,*args):
            raise ProviderError(SOURCE,'fetch','test')
    svc = fake_service(store)
    spec = dict(source=SOURCE, codes=[CODE], chart_history_start=CHART_START)
    ordinary = dict(success=1, errors=[], scan_readiness={'eligible_ids':[record['id']]})
    result = backfill(svc, 'job', spec, ordinary, factory=lambda: Bad(full, []))
    assert not result['complete'] and result['errors'] and ordinary['errors'] == []
    assert ordinary['scan_readiness']['eligible_ids'] == [record['id']]
    assert ProviderGuard(store,SOURCE).state()['until'] > 0
    again = backfill(svc, 'job', spec, ordinary, factory=lambda: pytest.fail('cooldown ignored'))
    assert not again['complete'] and again.get('deferred')


def test_cold_market_has_hard_round_cap_and_failed_anchors_do_not_starve_later_stocks(tmp_path):
    from workbench.weekly_chart_history import MAX_STOCKS_PER_RUN

    store, full, normal, _ = fixture(tmp_path)
    codes = [f'sh.{600000+i}' for i in range(MAX_STOCKS_PER_RUN + 2)]
    for code in codes[1:]:
        save_dataset(store, code, normal, SOURCE, '前复权')
    svc = fake_service(store)
    calls = []
    wrong = full.copy()
    wrong.loc[:, ['open', 'high', 'low', 'close']] *= 2
    spec = dict(source=SOURCE, codes=codes, chart_history_start=CHART_START)
    first = backfill(svc, 'job', spec, {}, factory=lambda: FakeProvider(wrong, calls))
    assert first['attempted'] == MAX_STOCKS_PER_RUN == len(calls)
    assert first['remaining'] == len(codes) and first['saved'] == 0
    assert first['deferred'] and not first['complete']
    attempted = {row[0] for row in calls}
    # Even if every old attempt failed, rotate to never-attempted stocks.
    second = backfill(svc, 'job', spec, {}, factory=lambda: FakeProvider(full, calls))
    later = {row[0] for row in calls[MAX_STOCKS_PER_RUN:]}
    assert len(later) == MAX_STOCKS_PER_RUN and set(codes)-attempted <= later
    assert second['saved'] == MAX_STOCKS_PER_RUN and second['remaining'] == 2
    third = backfill(svc, 'job', spec, {}, factory=lambda: FakeProvider(full, calls))
    assert third['complete'] and third['saved'] == 2 and third['reused'] == MAX_STOCKS_PER_RUN
    assert third['remaining'] == 0
    final = backfill(svc, 'job', spec, {}, factory=lambda: pytest.fail('routine re-fetch'))
    assert final['complete'] and final['reused'] == len(codes) and final['attempted'] == 0


def test_one_click_premarket_scans_all_sources_before_optional_fill_and_receipts_stay_separate(tmp_path, monkeypatch):
    import json
    from tests.test_workbench import wait_for
    from workbench import market, tickflow, premarket_resume, status_maintenance
    from workbench.service import Service

    store, full, normal, record = fixture(tmp_path)
    save_dataset(store, CODE, normal, 'tickflow', '前复权')
    events = []
    # Isolate actual public network and expensive strategy computation; run the
    # real job queue/orchestrator and actual immutable prefix save/read paths.
    def sync(service, job, spec):
        events.append(('sync', spec['source'], spec['end']))
        return dict(source=spec['source'], success=1)
    def scan(service, job, spec):
        events.append(('scan', spec['source'], spec['asof']))
        return dict(source=spec['source'], asof=spec['asof'], success=1, signals=1)
    monkeypatch.setattr(premarket_resume, 'continue_sync', sync)
    monkeypatch.setattr(status_maintenance, 'maintain_daily_status', lambda svc, job, spec, result: result)
    monkeypatch.setattr(Service, '_scan', scan)
    class ChartProvider(FakeProvider):
        def __init__(self, source):
            super().__init__(full, [])
            self.source = source
        def preload(self, *_):
            pass
        def fetch(self, code, start, end):
            # Every scan child must have been emitted and committed before
            # any long-history provider request. Parent report is inspectable.
            assert {e[1] for e in events if e[0] == 'scan'} == {'baostock', 'tickflow'}
            rows = store.rows("SELECT status FROM jobs WHERE kind='scan'")
            assert len(rows) == 2 and all(r['status'] == 'completed' for r in rows)
            parent = store.rows("SELECT status,result FROM jobs WHERE kind='premarket'")[0]
            assert parent['status'] == 'running'
            pending = json.loads(parent['result'])['sources']
            assert pending[self.source]['phase'] == '完成'
            assert pending[self.source]['chart_history_pending']
            events.append(('chart', self.source, code))
            return super().fetch(code, start, end)
    monkeypatch.setattr(market, 'BaoStock', lambda: ChartProvider('baostock'))
    monkeypatch.setattr(tickflow, 'TickFlow', lambda: ChartProvider('tickflow'))
    service = Service(store)
    try:
        spec = dict(sources=['baostock','tickflow'], boards=['沪深主板'],
                    strategies=['STRATEGY_3K'], timeframe='daily', start='2024-12-25',
                    chart_history_start=CHART_START)
        row = wait_for(store, service.submit('premarket', spec))
        assert row['status'] == 'completed', row['result']
        result = json.loads(row['result'])
        assert result['complete'] and sorted(e[0] for e in events) == ['chart','chart','scan','scan','sync','sync']
        for source, receipt in result['sources'].items():
            assert receipt['scan_status'] == 'completed'
            assert receipt['sync_status'] == 'completed'
            assert receipt['sync_result']['chart_history']['saved'] == 1
            assert receipt['sync_result']['chart_history']['error_count'] == 0
            assert not receipt['chart_history_pending']
        assert len(store.rows("SELECT * FROM datasets")) == 2
        assert len(store.rows("SELECT * FROM jobs WHERE kind='sync'")) == 2
    finally:
        service.pool.shutdown()


def test_one_click_target_day_advance_does_not_backfill_twice(tmp_path, monkeypatch):
    import json
    from tests.test_workbench import wait_for
    from workbench import market, premarket_resume, status_maintenance
    from workbench.service import Service

    store, full, _, record = fixture(tmp_path)
    clock = {'day': '2026-12-24'}
    monkeypatch.setattr('workbench.premarket.completed_date', lambda: clock['day'])
    calls = []
    def sync(service, job, spec):
        calls.append(('sync', spec['end']))
        clock['day'] = '2026-12-25'
        return dict(source=SOURCE, success=1)
    def scan(service, job, spec):
        calls.append(('scan', spec['asof']))
        return dict(asof=spec['asof'], success=1, signals=0)
    def chart(service, job, spec, result):
        calls.append(('chart', spec['end']))
        return dict(saved=1, requested=1, complete=True, errors=[])
    monkeypatch.setattr(premarket_resume, 'continue_sync', sync)
    monkeypatch.setattr(status_maintenance, 'maintain_daily_status', lambda svc, job, spec, result: result)
    monkeypatch.setattr(Service, '_scan', scan)
    monkeypatch.setattr(Service, '_chart_history', chart)
    service = Service(store)
    try:
        spec = dict(sources=[SOURCE], boards=['沪深主板'], strategies=['STRATEGY_3K'],
                    timeframe='daily', start='2024-12-25', chart_history_start=CHART_START)
        row = wait_for(store, service.submit('premarket', spec))
        assert row['status'] == 'completed', row['result']
        assert calls == [('sync','2026-12-24'), ('sync','2026-12-25'),
                         ('scan','2026-12-25'), ('chart','2026-12-25')]
        assert json.loads(row['result'])['sources'][SOURCE]['sync_result']['chart_history']['saved'] == 1
    finally:
        service.pool.shutdown()


def test_optional_chart_error_does_not_change_already_completed_candidate_receipts(tmp_path, monkeypatch):
    import json
    from tests.test_workbench import wait_for
    from workbench import premarket_resume, status_maintenance
    from workbench.service import Service

    store, _, _, record = fixture(tmp_path)
    monkeypatch.setattr(premarket_resume, 'continue_sync', lambda svc, job, spec: dict(success=1))
    monkeypatch.setattr(status_maintenance, 'maintain_daily_status', lambda svc, job, spec, result: result)
    monkeypatch.setattr(Service, '_scan', lambda svc, job, spec: dict(asof=spec['asof'], signals=1))
    def fail_chart(*args):
        raise OSError('synthetic optional chart error')
    monkeypatch.setattr(Service, '_chart_history', fail_chart)
    service = Service(store)
    try:
        spec = dict(sources=[SOURCE], boards=['沪深主板'], strategies=['STRATEGY_3K'],
                    timeframe='daily', start='2024-12-25', chart_history_start=CHART_START)
        row = wait_for(store, service.submit('premarket', spec))
        assert row['status'] == 'completed', row['result']
        result = json.loads(row['result'])
        receipt = result['sources'][SOURCE]
        assert result['complete'] and not result['errors']
        assert receipt['scan_status'] == 'completed' and receipt['scan_result']['signals'] == 1
        assert receipt['sync_status'] == 'completed'
        chart = receipt['sync_result']['chart_history']
        assert not chart['complete'] and chart['error_count'] == 1
    finally:
        service.pool.shutdown()
