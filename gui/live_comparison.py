"""Refresh only the active chart's visible intraday benchmarks."""
from time import monotonic

from .background_status import LatestRefresh
from workbench.holding_quotes import china_now
from workbench.live_minutes import IntradaySource, PERIODS, chart_minute_series, minute_refresh_phase


class LiveComparisonRefresh:
    INTERVAL = 20
    RETRY_INTERVAL = 60

    def __init__(self, grid, *, source=None, clock=china_now, monotonic_clock=monotonic):
        self.grid = grid
        self.source = source or IntradaySource(store=grid.store)
        self.clock = clock
        self.tick_clock = monotonic_clock
        self.worker = LatestRefresh(self._load)
        self.timer = None
        self.active = None
        self.target = None
        self.due = {}
        self.phase = None
        self.boundary = set()
        self.closed = False

    def _load(self, request, check):
        _host, _token, unit, code, moment = request
        check()
        frame = self.source(code, moment)
        check()
        data = chart_minute_series(frame).get(unit)
        if not data:
            raise ValueError('当前周期没有可用行情')
        return {'symbol':code, 'unit':unit, 'rows':data, 'asof':data[-1]['date']}

    def _target(self):
        index = self.grid._active_slot
        if not 0 <= index < len(self.grid._slots):
            return None
        slot = self.grid._slots[index]
        host = slot._embedded
        state = self.grid.controls.states.get(index, {})
        unit = state.get('timeframe')
        symbols = state.get('comparisonSymbols')
        if (not host or not host.ready() or state.get('token') != host.token
                or not slot._auto_quotes_enabled()
                or state.get('replay') or state.get('replayFollower')
                or unit not in PERIODS or not isinstance(symbols, list) or not symbols):
            return None
        return host, host.token, unit, tuple(symbols[:5])

    def wake(self):
        if self.closed:
            return
        target = self._track_target()
        if self.timer is None and target:
            self.timer = self.grid.after(10, self._poll)

    def _track_target(self):
        target = self._target()
        if target != self.target:
            self.target = target
            self.worker.invalidate()
            self.active = None
            self.due.clear()
            self.boundary.clear()
        return target

    def close(self):
        self.closed = True
        self.worker.close()
        if self.timer is not None:
            self.grid.after_cancel(self.timer)
            self.timer = None

    def _poll(self):
        self.timer = None
        target = self._track_target()
        reply = self.worker.poll()
        if reply and reply[1] is self.active:
            _, (host, token, unit, code, _), payload, error = reply
            self.active = None
            if target and target[:3] == (host, token, unit) and code in target[3]:
                self.due[code] = self.tick_clock() + (self.RETRY_INTERVAL if error else self.INTERVAL)
                self.boundary.discard(code)
                host.command('compareLive', payload if not error else {
                    'symbol':code, 'unit':unit, 'unavailable':True,
                })
        if target:
            self._schedule(target)
        if self.active or target:
            self.timer = self.grid.after(200 if self.active else 1000, self._poll)

    def _schedule(self, target):
        host, token, unit, symbols = target
        moment = self.clock()
        slot = self.grid._slots[self.grid._active_slot]
        phase = minute_refresh_phase(moment, slot._intraday_calendar_state())
        if self.phase and phase != self.phase and self.phase[1] in ('am', 'pm'):
            self.boundary = set(symbols) if phase[1] in ('noon', 'after') else set()
        self.phase = phase
        self.due = {symbol: due for symbol, due in self.due.items() if symbol in symbols}
        if self.active:
            return
        if phase[1] in ('am', 'pm'):
            due = [code for code in symbols if self.due.get(code, 0) <= self.tick_clock()]
        else:
            due = [code for code in symbols if code in self.boundary]
        if due:
            code = min(due, key=lambda code: self.due.get(code, 0))
            self.active = (host, token, unit, code, moment)
            self.worker.submit(self.active)
