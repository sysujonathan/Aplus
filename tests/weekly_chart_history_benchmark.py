"""Synthetic Aplus #298 timing probe in throwaway Store; no real market data.

Run the SAME script with each source tree on PYTHONPATH, e.g. (Linux):
    PYTHONPATH=. python /path/to/updated/tests/weekly_chart_history_benchmark.py
One-click job queue, chart artifacts, request counts and metadata are real
code; normal daily updates and strategy computations are deterministic
fixtures. The report does not represent real data-source or Windows latency.
"""
import argparse
import json
from pathlib import Path
import statistics
import tempfile
import time

from tests.test_weekly_chart_history import bars, FakeProvider, fake_service
from workbench.market import save_dataset, load_dataset
from workbench.store import Store
from workbench.service import Service
from workbench.weekly_chart_history import CHART_START, backfill, _record
from workbench import market, premarket, premarket_resume, status_maintenance
from gui.chart_bridge import _resample


def benchmark(count):
    full = bars(CHART_START, '2026-12-25')
    tail = full[full.date >= '2024-12-25'].reset_index(drop=True)
    codes = [f'sh.{600000+i}' for i in range(count)]
    premarket.completed_date = lambda: '2026-12-25'
    premarket_resume.continue_sync = lambda service, job, spec: dict(source='baostock', success=count)
    status_maintenance.maintain_daily_status = lambda service, job, spec, result: result
    with tempfile.TemporaryDirectory(prefix='aplus298-benchmark-') as root:
        store = Store(Path(root) / 'runtime')
        for code in codes:
            save_dataset(store, code, tail, 'baostock', '前复权')
        calls, scan_seconds = [], []
        class Provider(FakeProvider):
            def fetch(self, code, start, end):
                return super().fetch(code, start, end)
        market.BaoStock = lambda: Provider(full, calls)
        def scan(service, job, spec):
            scan_seconds.append(time.perf_counter() - t0)
            return dict(asof=spec['asof'], success=count, signals=1)
        Service._scan = scan
        svc = Service(store)
        try:
            spec = dict(sources=['baostock'], boards=['沪深主板'], strategies=['STRATEGY_3K'],
                        timeframe='daily', start='2024-12-25', chart_history_start=CHART_START)
            def run(with_chart):
                nonlocal t0
                req = dict(spec)
                if not with_chart:
                    req.pop('chart_history_start')
                old_calls = len(calls)
                t0 = time.perf_counter()
                job = svc.submit('premarket', req)
                deadline = t0 + 90
                while time.perf_counter() < deadline:
                    row = store.rows('SELECT * FROM jobs WHERE id=?', (job,))[0]
                    if row['status'] not in ('queued','running'):
                        break
                    time.sleep(.005)
                else:
                    raise AssertionError('benchmark timeout')
                seconds = time.perf_counter()-t0
                assert row['status'] == 'completed', row['result']
                assert row['result']
                result = json.loads(row['result'])
                item = result['sources']['baostock']
                assert item['scan_result']['signals'] == 1
                return dict(total_s=round(seconds, 4),
                            scan_entry_s=round(scan_seconds[-1], 4),
                            chart_requests=len(calls)-old_calls,
                            chart=item['sync_result'].get('chart_history', {}))
            t0 = 0
            cold = run(True)
            # Bring both source trees to exactly the same fully-filled state.
            direct_spec = dict(source='baostock', codes=codes, chart_history_start=CHART_START)
            for _ in range(count + 1):
                if all(_record(store, 'baostock', c) for c in codes):
                    break
                prior = backfill(fake_service(store), 'job', direct_spec, {},
                                 factory=lambda: Provider(full, calls))
                assert prior['saved'] > 0, prior
            assert all(_record(store, 'baostock', c) for c in codes)
            artifact = _record(store, 'baostock', codes[0])
            path = store.root / artifact['path']
            data_before, stamp_before = path.read_bytes(), path.stat().st_mtime_ns
            without, with_chart = [], []
            # Alternate to reduce ordering/warm-up bias in the same process.
            for i in range(7):
                for flag in ([False,True] if i % 2 == 0 else [True,False]):
                    result = run(flag)
                    assert result['chart_requests'] == 0
                    (with_chart if flag else without).append(result)
            assert path.read_bytes() == data_before and path.stat().st_mtime_ns == stamp_before
            print(json.dumps(dict(scope=count, weekly_synthetic=len(_resample(full,'W-FRI')),
                                  monthly_synthetic=len(_resample(full,'ME')), cold=cold,
                                  routine_without_chart=without, routine_with_chart=with_chart,
                                  medians={k:round(statistics.median(r['total_s'] for r in rows),4)
                                           for k,rows in (('without_chart',without),('with_chart',with_chart))}),
                             ensure_ascii=False))
        finally:
            svc.pool.shutdown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=64)
    args = parser.parse_args()
    benchmark(args.count)
