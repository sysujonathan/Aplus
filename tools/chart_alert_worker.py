"""Check the current Aplus runtime's alerts from an independent terminal."""
import argparse
import json
from itertools import chain
from pathlib import Path
import sqlite3
import sys
from time import monotonic, sleep

from gui.chart_alerts import ChartAlertMonitor
from workbench.holding_quotes import china_now
from workbench.live_minutes import IntradaySource, minute_refresh_phase
from workbench.alert_worker_status import WorkerReceipt
from workbench.store import Store
from workbench.watchlist_alerts import watchlist_minute_symbols


class ChartAlertWorker:
    def __init__(self, store, *, clock=china_now, tick_clock=monotonic, fetch=None, report=None):
        self.monitor = ChartAlertMonitor(None, store, clock=clock)
        self.clock = clock
        self.tick_clock = tick_clock
        self.fetch = fetch if fetch is not None else IntradaySource(store=store)
        self.report = report or (lambda error: print(error, file=sys.stderr, flush=True))
        self.due = {}
        self.phase = None
        self.failed = set()

    def check_once(self):
        documents = list(self.monitor.documents())
        symbols = set()
        for _, doc in documents:
            symbols.update(alert['code'] for alert in doc['alerts']
                           if alert.get('enabled', True) and alert['source'] == '腾讯分钟行情'
                           and alert['adjustment'] == '不复权')
        symbols.update(watchlist_minute_symbols(self.monitor.store, self.clock()))
        self._refresh_minutes(symbols)
        return chain(self.monitor.check(documents), self.monitor.check_watchlists())

    def _refresh_minutes(self, symbols):
        moment = self.clock()
        phase = minute_refresh_phase(moment)
        if phase != self.phase:
            self.phase = phase
            self.due.clear()
        name = phase[1]
        if name not in ('am', 'noon', 'pm', 'after'):
            return
        self.due = {code: due for code, due in self.due.items() if code in symbols}
        self.failed.intersection_update(symbols)
        ready = (code for code in symbols if self.due.get(code, 0) <= self.tick_clock())
        for code in sorted(ready, key=lambda code: (self.due.get(code, 0), code))[:4]:
            try:
                self.fetch(code, moment)
            except (OSError, ValueError) as exc:
                if code not in self.failed:
                    self.failed.add(code)
                    self.report(f'{code} 分钟行情刷新失败，请核对连接与行情源：{exc}')
                self.due[code] = self.tick_clock() + 60
            else:
                self.failed.discard(code)
                self.due[code] = self.tick_clock() + 20 if name in ('am', 'pm') else float('inf')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', required=True, type=Path, help='已存在的 Aplus 运行数据目录')
    parser.add_argument('--once', action='store_true', help='检查一轮并退出')
    args = parser.parse_args(argv)
    runtime = args.runtime.expanduser().resolve()
    if not (runtime / 'workbench.sqlite3').is_file():
        parser.error('指定的目录没有 Aplus 数据库')
    worker = ChartAlertWorker(Store(runtime))
    receipt = WorkerReceipt(runtime, once=args.once)
    status_write_failed = False

    def mark(state, **values):
        nonlocal status_write_failed
        wrote = receipt.mark(state, **values)
        if not wrote and not status_write_failed:
            print('本机状态回执暂不可写；提醒仍按原规则检查。', file=sys.stderr, flush=True)
        status_write_failed = not wrote

    last_error = None
    try:
        while True:
            mark('checking')
            count = 0
            try:
                for event in worker.check_once():
                    print(json.dumps(event, ensure_ascii=False), flush=True)
                    count += 1
                last_error = None
                mark('ok', minute_failures=len(worker.failed), emitted=count)
            except (OSError, ValueError, sqlite3.Error) as exc:
                fault = ('store' if isinstance(exc, sqlite3.Error) else
                         'io' if isinstance(exc, OSError) else 'source')
                mark('error', issue=fault, minute_failures=len(worker.failed), emitted=count)
                if str(exc) != last_error:
                    last_error = str(exc)
                    print(f'提醒检查失败：{exc}', file=sys.stderr, flush=True)
                if args.once:
                    return 1
            if args.once:
                return 0
            sleep(20)
    except KeyboardInterrupt:
        return 0
    finally:
        if not args.once:
            mark('stopped')


if __name__ == '__main__':
    raise SystemExit(main())
