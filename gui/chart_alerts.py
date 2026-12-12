"""Application-level monitor for persisted, local closed-bar chart alerts."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from queue import Empty, SimpleQueue
from sqlite3 import Error as DatabaseError
from threading import Thread
from tkinter import messagebox

import pandas as pd

from workbench.chart_workspace import (aggregate_minutes, bar_close_time, bar_completed,
                                       evaluate_alert, refresh_drawing_alert, validate_document)


def alert_event_text(event):
    last = (f"指标值 {event['study_value']:.6g}" if 'study_value' in event
            else f"收盘 {event['price']:.3f}")
    pivot = f" · 摆点 {event['pivot_bar']}" if 'pivot_bar' in event else ''
    return f"{event['text']} · {event['bar']} · {last}{pivot}"


def load_alert_frame(store, chart_identity, alert, now):
    """Read verified local source data, never a historical display snapshot."""
    timeframe = alert['timeframe']
    if alert.get('source') == '腾讯分钟行情' and alert.get('adjustment') == '不复权':
        from workbench.live_minutes import cached_tencent_period
        units = {'1m':'m1', '5m':'m5', '15m':'m15', '30m':'m30', '1h':'m60'}
        if timeframe not in units:
            return None
        rows = cached_tencent_period(store, alert['code'], units[timeframe])
        return pd.DataFrame(rows) if rows else None
    if timeframe in ('5m', '1h', '4h'):
        frame, _ = store.load_chart_series(chart_identity, '5m')
        if frame is None:
            return None
        frame = frame if timeframe == '5m' else aggregate_minutes(frame, int(timeframe[:-1])*60)
    else:
        from .data import latest_market_dataset
        from workbench.market import load_dataset
        from workbench.watch_history import cached_history
        record = latest_market_dataset(store, alert['code'], 'daily', alert['source'])
        official = (load_dataset(store, record['id'])
                    if record and str(record.get('adjustment')) == alert['adjustment'] else None)
        try:
            cached = cached_history(store, alert['code'], alert['source'], alert['adjustment'])
        except (OSError, ValueError, KeyError, TypeError):
            # A disposable watch-chart cache must never suppress a verified
            # official snapshot or abort every other alert in this poll.
            cached = None
        candidates = [item for item in (official, cached) if item is not None]
        if not candidates:
            return None
        # Keep each immutable series intact: never splice scan and chart-cache prices.
        frame, _ = max(candidates, key=lambda item: (item[1]['end'], item[1].get('checked_through', '')))
        frame = frame.loc[[bar_completed(day, 'daily', now) for day in frame.date]].reset_index(drop=True)
        if timeframe in ('weekly', 'monthly') and not frame.empty:
            from .chart_workspace import resample_daily
            rule = {'weekly': 'W-FRI', 'monthly': 'M'}[timeframe]
            coverage = frame.groupby(pd.to_datetime(frame.date).dt.to_period(rule)).date.max()
            if alert.get('study', {}).get('kind') in ('obv', 'mfi'):
                # Partial volume must not become a complete week/month in an alert
                # when the chart explicitly marks that exact data as partial.
                from .chart_bridge import _resample, HISTORY_PERIOD_RULES
                result = _resample(frame, HISTORY_PERIOD_RULES[timeframe])
            else:
                result = resample_daily(frame, timeframe)
            # A Friday/month-end label does not prove its daily constituents exist.
            frame = result.loc[[
                str(coverage.loc[pd.Timestamp(day).to_period(rule)])
                >= bar_close_time(day, timeframe).date().isoformat()
                for day in result.date
            ]].reset_index(drop=True)
        elif timeframe not in ('daily', 'weekly', 'monthly'):
            return None
    return frame.loc[[bar_completed(day, timeframe, now) for day in frame.date]].reset_index(drop=True)


class ChartAlertMonitor:
    """Evaluate alerts from verified data and schedule the desktop notification."""
    def __init__(self, root, store, interval_ms=60_000, *, clock=None):
        self.root, self.store, self.interval_ms = root, store, int(interval_ms)
        self.after_id = None
        self.last_error = None
        self.watchlist_error = None
        self.watchlist_results = None
        self.clock = clock or (lambda: datetime.now(timezone.utc).isoformat())

    def start(self):
        if self.store is not None and self.after_id is None:
            self.after_id = self.root.after(3_000, self.poll)

    def poll(self):
        self.after_id = None
        events = []
        try:
            events.extend(self.check())
            self.last_error = None
        except Exception as exc:
            error = str(exc)
            if error != self.last_error:
                self.last_error = error
                messagebox.showwarning('A++ 提醒检查暂停',
                    '本轮提醒没有完成：'+error+'\n\n行情和交易记录未修改；请打开对应图表核对数据。',
                    parent=self.root)
        if events:
            messagebox.showwarning('A++ 行情提醒', '\n'.join(map(alert_event_text, events)),
                parent=self.root)
            self.root.bell()
        if self.root.winfo_exists():
            self.after_id = self.root.after(self.interval_ms, self.poll)
            self._start_watchlist_check()

    def _start_watchlist_check(self):
        if self.watchlist_results is not None:
            return
        try:
            if not self.store.has_watchlist_alerts():
                return
        except (OSError, DatabaseError):
            # Let the background read report the failure without stopping the regular poll.
            pass
        results = self.watchlist_results = SimpleQueue()

        def check():
            events = []
            error = None
            try:
                events.extend(self.check_watchlists())
            except Exception as exc:
                error = str(exc)
            results.put((events, error))

        Thread(target=check, name='watchlist-alerts', daemon=True).start()
        self.root.after(150, self._finish_watchlist_check)

    def _finish_watchlist_check(self):
        try:
            events, error = self.watchlist_results.get_nowait()
        except Empty:
            self.root.after(150, self._finish_watchlist_check)
            return
        self.watchlist_results = None
        previous, self.watchlist_error = self.watchlist_error, error
        if error and error != previous:
            messagebox.showwarning('自选表批量提醒', '本轮检查未完成 · ' + error, parent=self.root)
        if events:
            lines = [f"{event['text']} · {event['bar']} · 收盘 {event['price']:g}" for event in events[:12]]
            if len(events) > 12:
                lines.append(f'本轮共触发 {len(events)} 条，提醒管理显示各规则的近期记录')
            messagebox.showwarning('自选表批量提醒', '\n'.join(lines), parent=self.root)
            self.root.bell()

    def check_watchlists(self):
        from workbench.watchlist_alerts import evaluate_watchlist_alerts
        return evaluate_watchlist_alerts(self.store, load_alert_frame, self.clock())

    def documents(self):
        active = getattr(self.root, '_active_chart_workspaces', set())
        for row in self.store.rows("SELECT key,value FROM meta WHERE key LIKE 'chart_workspace:%'"):
            identity = row['key'].split(':',1)[1]
            if identity not in active:
                yield identity, validate_document(json.loads(row['value']))

    def check(self, documents=None):
        """Yield events only after atomically claiming their document revision."""
        for identity, doc in self.documents() if documents is None else documents:
            revised = deepcopy(doc)
            frames = {}
            document_events = []
            now = self.clock()
            for index, alert in enumerate(doc['alerts']):
                alert = refresh_drawing_alert(alert, doc['drawings'], now)
                revised['alerts'][index] = alert
                if not alert.get('enabled', True):
                    continue
                signature = (alert['code'], alert['source'], alert['adjustment'], alert['timeframe'])
                if signature not in frames:
                    frames[signature] = self._frame(identity, alert)
                frame = frames[signature]
                if frame is None or len(frame) < 2:
                    continue
                revised['alerts'][index], event = evaluate_alert(alert, frame, now=now)
                if event:
                    document_events.append(event)
            if revised['alerts'] != doc['alerts']:
                try:
                    self.store.save_chart_document(identity, revised, doc['revision'])
                except ValueError:
                    continue  # Another observer owns the newer revision.
                yield from document_events

    def _frame(self, chart_identity, alert):
        return load_alert_frame(self.store, chart_identity, alert, self.clock())
