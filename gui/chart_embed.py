"""A persistent WebView child in a Tk chart slot, with acknowledged switches.

IPC files are disposable session transport. Store remains the only owner of
drawings/settings/alerts. A selection cannot replace an unsaved document.
"""
from __future__ import annotations

from copy import deepcopy
import ctypes
from ctypes import wintypes
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

from .chart_bridge import (
    ChartBridge, HISTORY_PERIOD_RULES, _bars, _resample, calendar_close_dates,
    chart_visibility_scope, refresh_workspace_boot, workspace_boot,
)


HISTORY_PAGE = 400


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'{path.name}.{uuid.uuid4().hex}.writing')
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        # Windows surfaces both a reader holding the previous notification and a
        # concurrent writer holding the file being replaced as PermissionError
        # (WinError 5 or 32). A fixed 50 ms budget is not enough once several
        # sessions write at once, so back off instead of losing the refresh.
        delay = .005
        for attempt in range(12):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 11:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, .05)
    finally:
        temporary.unlink(missing_ok=True)


def read_notification(path):
    """A transient Windows sharing conflict must not end the IPC reader.

    These files are replaceable notifications, not saved analysis. Keep the
    last acknowledged page and retry on the next tick if a writer, antivirus,
    or replacement briefly makes a notification unavailable.
    """
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (FileNotFoundError, PermissionError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


_EMBEDDED_IPC_SUFFIXES = (
    '.control.json', '.status.json', '.actions.json', '.navigation.json',
    '.live.json', '.history.json', '.history-status.json', '.focus.json',
    '.json', '.commands.json', '.workspace.json',
)


def cleanup_embedded_ipc(session, *, include_handoff=True):
    suffixes = _EMBEDDED_IPC_SUFFIXES + (('.exit-handoff.json',) if include_handoff else ())
    failures = []
    for suffix in suffixes:
        path = session.with_suffix(suffix)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            failures.append((path, exc))
    if failures:
        details = '; '.join(f'{path}: {exc}' for path, exc in failures)
        raise OSError(f'图表 IPC 文件清理失败：{details}') from failures[0][1]


def _accept_close_request(bridge, request):
    bridge.pending = None
    bridge.close_requested = True
    bridge.close_token = request.get('token')
    request_id = request.get('id')
    bridge.exit_handoff = ((bridge.close_token, request_id)
        if request.get('exitHandoff') is True and type(bridge.close_token) is int
        and isinstance(request_id, str) and request_id else None)


def adopt_parent_dpi(parent):
    """Match DPI before WinForms creates any HWND; avoid cross-process reset."""
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.GetWindowDpiAwarenessContext.argtypes = [wintypes.HWND]
    user.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
    user.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    context = user.GetWindowDpiAwarenessContext(int(parent))
    if not context:
        raise RuntimeError('无法核对主图的显示缩放')
    if not user.SetProcessDpiAwarenessContext(context):
        raise ctypes.WinError(ctypes.get_last_error())


class ChartSessionBridge:
    """The JS bridge object lives as long as the embedded browser process."""
    def __init__(self, store, boot, materialize):
        self.store, self.materialize = store, materialize
        self.current = ChartBridge(store, refresh_workspace_boot(store, boot)) if boot else None
        self.active_token = 0
        self.pending = None
        self.busy = False
        self.failed_token = None
        self.close_requested = False
        self.close_token = None
        self.exit_handoff = None
        self._lock = threading.RLock()
        self._close_window = self._cancel_close = None

    def bootstrap(self):
        if not self.current:
            return None
        boot = self.current.bootstrap()
        boot['sessionToken'] = self.active_token
        return boot

    def chart_paper(self, request, action, args, session_token):
        from workbench.chart_replay_practice import ChartReplayDesk
        from .background_status import ReadView
        with self._lock:
            if (type(session_token) is not int or session_token != self.active_token
                    or (self.pending and self.pending.get('token') != self.active_token)
                    or self.busy or self.close_requested or self.current is None):
                raise ValueError('图格正在切换，旧回放请求未执行')
            chart = self.current
            with chart._write_lock:
                if not hasattr(chart, '_paper_desk'):
                    chart._paper_desk = ChartReplayDesk()
                return chart._paper_desk.handle(ReadView(self.store.root, chart.boot.get('source')),
                                               chart.boot, request, action, args)

    def read_chart_period_favorites(self):
        from workbench.workspace_layouts import load_period_favorites
        return load_period_favorites(self.store)

    def read_drawing_styles(self, session_token=None):
        # This preference is local to the Store and independent of chart identity.
        return self.store.load_ui_preferences('chart_drawing_styles')['data']

    def read_indicator_templates(self):
        from workbench.indicator_templates import read_indicator_templates
        return read_indicator_templates(self.store)

    def change_indicator_template(self, name, settings, revision):
        from workbench.indicator_templates import change_indicator_template
        return change_indicator_template(self.store, name, settings, revision)

    def set_chart_period_favorite(self, period, favorite):
        from workbench.workspace_layouts import save_period_favorite
        return save_period_favorite(self.store, period, favorite)

    def fit_regression_channel(self, request, session_token=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                return {'ok': False, 'message': '当前没有已选择的真实行情'}
            current = self.current
        # A slow offline dataset verification must not hold the switching lock.
        result = current.fit_regression_channel(request)
        with self._lock:
            self._check_token(session_token)
            if current is not self.current:
                raise ValueError('已切换图格；旧回归结果无效')
        return result

    def _check_token(self, session_token):
        if self.active_token and session_token != self.active_token:
            raise ValueError('图表页面已切换，旧页面修改未写入当前标的')

    def save_state(self, state, expected_revision=None, session_token=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                raise ValueError('尚未选择真实行情')
            return self.current.save_state(state, expected_revision)

    def read_older_history(self, unit, before, session_token=None):
        from workbench.market import load_dataset
        from .background_status import display_store

        with self._lock:
            self._check_token(session_token)
            current = self.current
            history = current.boot.get('snapshotHistory') if current else None
            initial = history['initial'].get(unit) if history and isinstance(unit, str) else None
            if (not initial or not isinstance(before, str) or before > initial
                    or not any(row['date'] == before for row in current.boot['series'][unit])):
                raise ValueError('当前图表没有可读取的该周期历史')
        frame, record = load_dataset(display_store(self.store), history['dataset'])
        if any(record.get(field) != current.boot[key] for field, key in (
            ('code', 'symbol'), ('source', 'source'), ('adjustment', 'adjustment'),
        )) or record['timeframe'] not in ('daily', unit):
            raise ValueError('行情快照与当前图表不匹配')
        older = frame.loc[frame.date < before]
        if not older.empty and record['timeframe'] == 'daily' and unit in HISTORY_PERIOD_RULES:
            older = _resample(older, HISTORY_PERIOD_RULES[unit])
        page = older.loc[older.date < before].tail(HISTORY_PAGE)
        rows = _bars(page) if not page.empty else []
        close_dates = calendar_close_dates(rows, unit)
        with self._lock:
            self._check_token(session_token)
            if self.current is not current:
                raise ValueError('图表页面已切换')
            with current._write_lock:
                # A page can be requested again if the browser deferred it while editing.
                current_rows = current.boot['series'][unit]
                prefix = [row for row in rows if row['date'] < current_rows[0]['date']]
                if prefix:
                    current.boot['series'][unit] = prefix + current_rows
                    current.boot['seriesCloseDates'][unit].update(close_dates)
                    if unit == current.boot['timeframe']:
                        current.rows = current.boot['bars'] = current.boot['series'][unit]
        return {'rows': rows, 'closeDates': close_dates}

    def read_comparison_history(self, symbol, dataset, unit, start, before, session_token=None):
        from .background_status import display_store
        from .comparison_history import comparison_page

        with self._lock:
            self._check_token(session_token)
            current = self.current
            if current is None:
                raise ValueError('尚未选择真实行情')
        # ReadView makes snapshot reads read-only; the Tencent Store accessor itself is read-only.
        from workbench.live_minutes import PERIODS
        reader = self.store if unit in PERIODS else display_store(self.store)
        result = comparison_page(reader, current.boot, symbol, dataset, unit, start, before)
        with self._lock:
            self._check_token(session_token)
            if self.current is not current:
                raise ValueError('图表页面已切换')
        return result

    def read_older_minutes(self, unit, before, session_token=None):
        with self._lock:
            self._check_token(session_token)
            current = self.current
        result = current.read_older_minutes(unit, before) if current else {'rows': []}
        with self._lock:
            self._check_token(session_token)
            if self.current is not current:
                return {'rows': []}
        return result

    def read_estimated_footprint(self, request, session_token=None):
        with self._lock:
            self._check_token(session_token)
            current = self.current
            if current is None:
                raise ValueError('没有当前足迹图格')
        result = current.read_estimated_footprint(request)
        with self._lock:
            self._check_token(session_token)
            if self.current is not current:
                raise ValueError('图格已切换，不接收旧估算')
            return result

    def read_public_footprint(self, reload, unit, cutoff=None, ticks=1, ratio=300, stacks=0, session_token=None):
        with self._lock:
            self._check_token(session_token)
            current = self.current
            if current is None:
                raise ValueError('没有当前图格')
        result = current.read_public_footprint(reload, unit, cutoff, ticks, ratio, stacks)
        with self._lock:
            self._check_token(session_token)
            if current is not self.current:
                raise ValueError('图格已切换，不接收旧逐笔响应')
            return result

    def create_price_alert(self, value, condition='cross_up', name='', target='price',
                           timeframe=None, ema_length=20, frequency='bar_close', expires=None,
                           upper=None, lower=None, bars=1, session_token=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                raise ValueError('尚未选择真实行情')
            return self.current.create_price_alert(value, condition, name, target, timeframe,
                                                    ema_length, frequency, expires,
                                                    upper, lower, bars)

    def create_drawing_alert(self, drawing_id, timeframe, condition, name, frequency, expires,
                             session_token=None, drawing_levels=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                raise ValueError('尚未选择真实行情')
            return self.current.create_drawing_alert(
                drawing_id, timeframe, condition, name, frequency, expires, drawing_levels=drawing_levels)

    def create_study_alert(self, study, timeframe, condition, value, name, frequency, expires,
                           session_token=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                raise ValueError('尚未选择真实行情')
            return self.current.create_study_alert(study, timeframe, condition, value, name, frequency, expires)

    def preview_drawing_price_basis(self, drawing_id, unit, session_token=None):
        with self._lock:
            self._check_token(session_token)
            current = self.current
        if current is None:
            raise ValueError('尚未选择真实行情')
        result = current.preview_drawing_price_basis(drawing_id, unit)
        with self._lock:
            self._check_token(session_token)
            return result if self.current is current else None

    def activate_context(self):
        with self._lock:
            request = deepcopy(self.pending)
            if not request:
                raise ValueError('切换请求已失效')
            boot = request.get('boot')
            boot = refresh_workspace_boot(self.store, boot) if boot else None
            if boot:
                if (self.current and chart_visibility_scope(self.current.boot.get('workspace'))
                        == chart_visibility_scope(boot.get('workspace'))):
                    # The outgoing page flushes before activation. Keep its
                    # display choice even when the incoming document is legacy.
                    outgoing = self.current.boot['state']['indicators']
                    incoming = boot['state']['indicators']
                    if 'strategy_visible' in outgoing or 'strategy_visible' in incoming:
                        incoming['strategy_visible'] = outgoing.get('strategy_visible') is not False
                boot['sessionToken'] = request['token']
            self.materialize(boot)
            self.current = ChartBridge(self.store, boot) if boot else None
            self.active_token = request['token']
            self.failed_token = None
            return {'token': self.active_token}

    def update_alert(self, alert_id, changes, session_token=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                raise ValueError('尚未选择真实行情')
            return self.current.update_alert(alert_id, changes)

    def delete_alert(self, alert_id, session_token=None):
        with self._lock:
            self._check_token(session_token)
            if self.current is None:
                raise ValueError('尚未选择真实行情')
            return self.current.delete_alert(alert_id)

    def read_alerts(self, session_token=None):
        with self._lock:
            self._check_token(session_token)
            return self.current.read_alerts() if self.current else {'alerts': []}

    def notify_active(self):
        callback = getattr(self, '_notify_active', None)
        if callback:
            callback(self.active_token)
        return True

    def cancel_context_switch(self, error=''):
        self.failed_token = (self.pending or {}).get('token')
        self.busy = False

    def retry_context_switch(self):
        self.failed_token = None

    def finish_close(self):
        if self._close_window:
            self._close_window()

    def read_custom_minute_view(self, minutes, day=None, session_token=None):
        with self._lock:
            self._check_token(session_token)
            current = self.current
        if current is None:
            raise ValueError('尚未选择真实行情')
        result = current.read_custom_minute_view(minutes, day)
        with self._lock:
            self._check_token(session_token)
            if self.current is not current:
                raise ValueError('已切换标的，请重新读取')
        return result

    def copy_snapshot(self, data_url):
        if not getattr(self, '_copy_snapshot', None):
            raise RuntimeError('快照剪贴板尚未就绪')
        return self._copy_snapshot(data_url)

    def request_layout(self, count, session_token=None):
        self._check_token(session_token)
        if type(count) is not int or count not in (1, 4, 6, 9):
            raise ValueError('只支持单图、4图、6图和9图')
        callback = getattr(self, '_request_layout', None)
        if callback is None:
            raise ValueError('请在主工作区切换多图布局')
        callback(count)
        return {'ok': True}

    def request_workspace_shortcut(self, action, session_token=None):
        self._check_token(session_token)
        if action not in ('search','fullscreen','leaveFullscreen'):
            raise ValueError('工作区快捷键无效')
        callback = getattr(self, '_request_workspace_shortcut', None)
        if callback is None:
            return False
        callback(action, session_token)
        return True

    def cancel_close(self):
        if self._cancel_close:
            self._cancel_close()


class NativeChild:
    """Windows-supported child parenting; never enumerates unrelated windows."""
    def __init__(self, child, parent):
        self.child, self.parent = int(child), int(parent)
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.user.IsWindow.argtypes = [wintypes.HWND]
        self.user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.user.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
        self.user.SetParent.restype = wintypes.HWND
        self.user.GetParent.argtypes = [wintypes.HWND]
        self.user.GetParent.restype = wintypes.HWND
        self.user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
        self.user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        if not self.user.IsWindow(self.parent):
            raise RuntimeError('主图容器已经关闭')
        style = self.user.GetWindowLongW(self.child, -16)
        style = (style & ~0x80CF0000) | 0x40000000  # remove popup/caption/frame, add WS_CHILD
        self.user.SetWindowLongW(self.child, -16, style)
        ctypes.set_last_error(0)
        old = self.user.SetParent(self.child, self.parent)
        if not old and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
        if self.user.GetParent(self.child) != self.parent:
            raise RuntimeError('交互图表没有嵌入主图容器')
        self.size = None
        self.fit()

    def fit(self):
        if not self.user.IsWindow(self.parent) or not self.user.IsWindow(self.child):
            return False
        rect = wintypes.RECT()
        if not self.user.GetClientRect(self.parent, ctypes.byref(rect)):
            return False
        size = (max(1, rect.right), max(1, rect.bottom))
        if size != self.size:
            if not self.user.SetWindowPos(self.child, None, 0, 0, *size, 0x0034):
                raise ctypes.WinError(ctypes.get_last_error())
            self.size = size
        return True


class EmbeddedChartHost:
    """Tk-side controller. Starting WebView never blocks Tk's first paint."""
    def __init__(self, parent, store, on_error=None, on_layout=None, on_ready=None, on_active=None,
                 on_history_result=None, workspace=None, on_workspace_state=None, on_workspace_shortcut=None):
        self.parent, self.store, self.on_error = parent, store, on_error
        self.on_layout = on_layout
        self.on_ready = on_ready
        self.on_active = on_active
        self.on_history_result = on_history_result
        self.workspace = workspace
        self.on_workspace_state = on_workspace_state
        self.on_workspace_shortcut = on_workspace_shortcut
        self.commands = []
        self._command_number = 0
        self._last_workspace_state = None
        self._ready_token = None
        self.process = None
        self.token = 0
        self.session = store.root / 'chart_sessions' / f'embedded-{uuid.uuid4().hex}.json'
        self.control = self.session.with_suffix('.control.json')
        self.status = self.session.with_suffix('.status.json')
        self.actions = self.session.with_suffix('.actions.json')
        self.navigation = self.session.with_suffix('.navigation.json')
        self.live = self.session.with_suffix('.live.json')
        self.history = self.session.with_suffix('.history.json')
        self.history_status = self.session.with_suffix('.history-status.json')
        self._history_request_id = self._last_history_status = None
        self._history_identity = None
        self.focus = self.session.with_suffix('.focus.json')
        self._last_focus = None
        self._last_action = None
        self.closing = False
        self.error = None
        self._timer = None
        self._started = None
        self._exit_handoff_id = None
        self._queued_context = None
        self._queued_boot = None

    @staticmethod
    def available():
        from .chart_shell import webview_available
        return os.name == 'nt' and webview_available() and os.environ.get('APLUS_TK_CHART_FALLBACK') != '1'

    def show(self, context, *, prepared_boot=None):
        if self.closing and not self.closed():
            self._queued_context = context
            self._queued_boot = prepared_boot
            return
        if context and self.workspace:
            context = {**context, 'workspace': self.workspace}
        boot = (prepared_boot if prepared_boot is not None else
                workspace_boot(self.store, {**context, 'embedded': True}) if context else None)
        self._history_identity = boot['identity'] if boot else None
        if boot:
            boot['embedded'] = True
            boot['layoutSupported'] = self.on_layout is not None
        self.token += 1
        self.commands = []
        request = dict(token=self.token, boot=boot)
        atomic_json(self.control, request)
        self._started = time.monotonic()
        if self.closed():
            self.closing = False
            self.error = None
            self.status.unlink(missing_ok=True)
            atomic_json(self.session, dict(runtime_root=str(self.store.root), boot=boot,
                parent_hwnd=int(self.parent.winfo_id()), token=self.token))
            from workbench.process_entry import chart_command
            self.process = subprocess.Popen(chart_command(self.session),
                cwd=Path(__file__).resolve().parents[1], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self._started = time.monotonic()
            self._timer = self.parent.after(100, self._poll)
        elif self._timer is None:
            self._timer = self.parent.after(100, self._poll)

    def command(self, kind, value=None):
        if self.closed() or self.closing or not self.ready():
            return False
        if len(self.commands) >= 128:
            return False
        self._command_number += 1
        self.commands.append(dict(sequence=self._command_number, kind=kind, value=value))
        atomic_json(self.session.with_suffix('.commands.json'), dict(token=self.token, commands=self.commands))
        return True

    def navigate(self, day=None):
        """A UI-only command scoped to this exact displayed symbol request."""
        if self.closed() or self.closing:
            return False
        if day is not None:
            from datetime import date
            day = date.fromisoformat(str(day)).isoformat()
        atomic_json(self.navigation, dict(id=uuid.uuid4().hex, token=self.token, date=day))
        return True

    def push_live(self, payload):
        """Hand new intraday bars to the open page without reloading it.

        The page keeps its own viewport and scroll position; the transport only
        replaces the tail series. Nothing here can write Store history.
        """
        if self.closed() or self.closing or not payload:
            return False
        atomic_json(self.live, dict(id=uuid.uuid4().hex, token=self.token, **payload))
        return True

    def push_history(self, context, *, prepared_boot=None):
        """Refresh this manual watch's daily history without replacing its page."""
        if self.closed() or self.closing or context.get('context_kind') != 'watch' or context.get('strategy_type'):
            return False
        boot = prepared_boot if prepared_boot is not None else workspace_boot(self.store, context)
        if boot['identity'] != self._history_identity:
            return False
        # Market data only: saved drawings/settings/baselines never travel here.
        tag = boot.get('regressionRecord')
        paper_dataset = boot.get('paperDataset')
        boot = {key: boot[key] for key in ('identity', 'symbol', 'source', 'adjustment',
                'contextKind', 'strategyType', 'timeframe', 'series', 'seriesCloseDates', 'axisDates')}
        boot['paperDataset'] = paper_dataset
        boot['regressionRecord'] = tag
        request = dict(id=uuid.uuid4().hex, token=self.token, boot=boot)
        atomic_json(self.history, request)
        self._history_request_id = request['id']
        return True

    def ready(self):
        """A queued write is not an acknowledgement that this page is visible."""
        return (getattr(self, '_ready_token', None) == self.token
                and not self.closed() and not self.closing and not getattr(self, 'error', None))

    def _run_workspace_shortcut(self, action, token):
        if token == self.token and not self.closing and self.ready():
            self.on_workspace_shortcut(action)

    def _poll(self):
        self._timer = None
        if not self.parent.winfo_exists():
            return
        try:
            state = read_notification(self.session.with_suffix('.workspace.json'))
            if state and state.get('token') == self.token:
                ack = state.get('ack', 0)
                self.commands = [cmd for cmd in self.commands if cmd['sequence'] > ack]
                if state != self._last_workspace_state:
                    self._last_workspace_state = state
                    if self.on_workspace_state:
                        self.on_workspace_state(state)
            history = read_notification(self.history_status)
            if (history and history.get('token') == self.token
                    and history.get('id') == self._history_request_id
                    and history.get('id') != self._last_history_status):
                self._last_history_status = history['id']
                if self.on_history_result:
                    self.on_history_result(history.get('accepted') is True, history.get('message', ''))
            focus = read_notification(self.focus)
            if focus is not None:
                if focus.get('id') != self._last_focus:
                    self._last_focus = focus.get('id')
                    if focus.get('token') == self.token and self.on_active and not self.closing:
                        self.on_active()
            action = read_notification(self.actions)
            if action is not None:
                if action.get('id') != self._last_action:
                    self._last_action = action.get('id')
                    if self.on_layout and action.get('layout') in (1, 4, 6, 9) and not self.closing:
                        self.on_layout(action['layout'])
                    shortcut = action.get('shortcut')
                    if (shortcut in ('search','fullscreen','leaveFullscreen')
                            and self.on_workspace_shortcut and action.get('token') == self.token and not self.closing):
                        self.parent.after_idle(self._run_workspace_shortcut, shortcut, self.token)
            result = read_notification(self.status)
            if result is not None:
                owns_page = result.get('token') == self.token
                if result.get('error') and (owns_page or result.get('scope') == 'process'):
                    raise RuntimeError(result['error'])
                if result.get('ready') and owns_page:
                    self._started = None
                    if result.get('token') == self.token and self._ready_token != self.token:
                        self._ready_token = self.token
                        if self.on_ready:
                            self.on_ready()
                if result.get('closeCancelled') and owns_page:
                    self.closing = False
                    self._exit_handoff_id = None
            if self.process.poll() is not None and not self.closing:
                raise RuntimeError('交互图表进程已退出；已保存的分析对象仍在本机')
            if self._started and time.monotonic() - self._started > 30:
                raise RuntimeError('交互图表启动超时，请重开图表；未删除任何分析对象')
        except Exception as exc:
            error = str(exc)
            changed = error != self.error
            self.error = error
            if self.on_error and changed:
                self.on_error(self.error)
            if not self.closed():
                self._timer = self.parent.after(250, self._poll)
            return
        if self.closed() and self.closing and self._queued_context is not None:
            context, self._queued_context = self._queued_context, None
            boot, self._queued_boot = self._queued_boot, None
            self.cleanup()
            self.closing = False
            if boot is None:
                self.show(context)
            else:
                self.show(context, prepared_boot=boot)
            return
        if self.closed() and self.closing:
            self.cleanup()
            return
        self.error = None
        if not self.closed():
            self._timer = self.parent.after(100, self._poll)

    def request_close(self):
        self._request_close(False)

    def request_application_exit(self):
        self._request_close(True)

    def _request_close(self, handoff):
        self._queued_context = None
        self._queued_boot = None
        # A late chart callback (for example, a just-retired preview) may ask
        # to close again while the app is exiting. Do not overwrite the
        # pending handoff request or invalidate its matching receipt.
        if self.closing and getattr(self, '_exit_handoff_id', None) is not None:
            return
        if not self.closing:
            self.token += 1
        self.closing = True
        self._exit_handoff_id = None
        if self.process is not None and self.process.poll() is None:
            request_id = uuid.uuid4().hex
            request = dict(token=self.token, close=True, id=request_id)
            if handoff:
                request['exitHandoff'] = True
            atomic_json(self.control, request)
            if handoff:
                self._exit_handoff_id = request_id

    def exit_handoff_ready(self):
        expected_id = getattr(self, '_exit_handoff_id', None)
        if not self.closing or expected_id is None:
            return False
        try:
            receipt = read_notification(self.session.with_suffix('.exit-handoff.json'))
        except OSError:
            return False
        return (receipt is not None and type(receipt.get('token')) is int
                and receipt['token'] == self.token and receipt.get('id') == expected_id)

    def closed(self):
        return self.process is None or self.process.poll() is not None

    def cleanup(self):
        if self._timer:
            self.parent.after_cancel(self._timer)
            self._timer = None
        if self.closed():
            cleanup_embedded_ipc(self.session)


def run_embedded_transport(window, bridge, session, parent_hwnd, native=None):
    """Only this chart's native handle is used; keep a separate UI event loop."""
    native = native or NativeChild(int(window.native.Handle.ToInt64()), parent_hwnd)
    control = session.with_suffix('.control.json')
    bridge._request_layout = lambda count: atomic_json(session.with_suffix('.actions.json'),
        dict(id=uuid.uuid4().hex, layout=count))
    bridge._request_workspace_shortcut = lambda action, token: atomic_json(session.with_suffix('.actions.json'),
        dict(id=uuid.uuid4().hex, shortcut=action, token=token))
    bridge._notify_active = lambda token: atomic_json(session.with_suffix('.focus.json'),
        dict(id=uuid.uuid4().hex, token=token))
    last_mtime = None
    last_navigation = None
    last_live = None
    last_history = None
    last_command = 0
    last_workspace = 0
    last_workspace_value = None
    workspace_write_blocked = False
    last_document_read = 0
    while native.fit():
        try:
            modified = control.stat().st_mtime_ns
        except (FileNotFoundError, PermissionError):
            modified = None
        if modified is not None and modified != last_mtime:
            request = read_notification(control)
            if request is not None:
                last_mtime = modified
                if request.get('close'):
                    _accept_close_request(bridge, request)
                    window.destroy()  # ChartCloseGuard waits for the last Store save
                else:
                    bridge.pending = request
        pending = bridge.pending or {}
        if not bridge.busy and window.events.loaded.is_set() and getattr(bridge, 'current', None) and bridge.current.boot.get('workspace'):
            request = read_notification(session.with_suffix('.commands.json'))
            if request and request.get('token') == bridge.active_token:
                for command in request.get('commands', [])[:128]:
                    if command.get('sequence', 0) <= last_command:
                        continue
                    result = window.evaluate_js('window.aplusWorkspaceCommand?.(' + json.dumps(command, ensure_ascii=False) + ')')
                    # A rejection is terminal and visible, never an unbounded eval retry.
                    last_command = command['sequence']
                    if result is not True:
                        window.evaluate_js("showToast('该操作暂不可用：请等待图表就绪或补齐对应周期行情')")
            if time.monotonic() - last_workspace > .1:
                last_workspace = time.monotonic()
                state = window.evaluate_js('window.aplusWorkspaceState?.()')
                if isinstance(state, dict):
                    value = dict(token=bridge.active_token, ack=last_command, **state)
                    if value != last_workspace_value:
                        try:
                            atomic_json(session.with_suffix('.workspace.json'), value)
                        except PermissionError as exc:
                            # Retry the state on a later tick. The command's sequence
                            # stays acknowledged in this process, even if the file is locked.
                            if not workspace_write_blocked:
                                logging.getLogger(__name__).warning('工作区状态回执暂不可写，稍后重试（%s）', exc)
                                workspace_write_blocked = True
                        else:
                            last_workspace_value = value
                            workspace_write_blocked = False
            if time.monotonic() - last_document_read > .7:
                last_document_read = time.monotonic()
                current = bridge.current
                with current._write_lock:
                    document = bridge.store.chart_document(current.identity)
                    if document['revision'] != current.revision:
                        from .chart_bridge import drawing_to_frontend, _edit_fields
                        from workbench.workspace_layouts import drawing_visible
                        import pandas as pd
                        dates = [pd.Timestamp(row['date']) for row in current.rows]
                        objects = [drawing_to_frontend(obj, dates, current.boot['timeframe']) for obj in document['drawings']
                                   if drawing_visible(obj, current.boot.get('workspace'))]
                        if window.evaluate_js('window.aplusWorkspaceDrawings?.(' + json.dumps(objects, ensure_ascii=False) + ',' + str(document['revision']) + ')'):
                            current.revision = document['revision']
                            current._baseline = _edit_fields(document)
        if (pending.get('token') != bridge.active_token and pending
            and pending.get('token') != bridge.failed_token and not bridge.busy
            and window.events.loaded.is_set()):
            bridge.busy = True
            installed = window.evaluate_js(
                "typeof window.aplusSwitchContext === 'function' ? (window.aplusSwitchContext(), true) : false")
            if not installed:
                bridge.busy = False
        navigation = session.with_suffix('.navigation.json')
        if not bridge.busy and window.events.loaded.is_set():
            request = read_notification(navigation)
            if request is not None and request.get('id') != last_navigation and request.get('token') == bridge.active_token:
                accepted = window.evaluate_js(
                    "typeof window.aplusNavigateChart === 'function' && window.aplusNavigateChart("
                    + json.dumps(request, ensure_ascii=False) + ")")
                if accepted:
                    last_navigation = request['id']
        history_path = session.with_suffix('.history.json')
        if not bridge.busy and window.events.loaded.is_set():
            request = read_notification(history_path)
            if request is not None and request.get('id') != last_history and request.get('token') == bridge.active_token:
                last_history = request.get('id')  # Reject/error is terminal for this notification too.
                accepted = False
                message = '日K刷新未通过当前图表校验'
                try:
                    boot = request.get('boot')
                    current = bridge.current
                    if (isinstance(boot, dict) and current is not None and boot.get('identity') == current.identity
                            and boot.get('contextKind') == 'watch' and not boot.get('strategyType')):
                        accepted = bool(window.evaluate_js(
                            "typeof window.aplusApplyHistory === 'function' && window.aplusApplyHistory("
                            + json.dumps(boot, ensure_ascii=False) + ")"))
                    if accepted:
                        # Keep drawing coordinates current without resetting the editor's
                        # revision, save baseline, pending objects, or session token.
                        with current._write_lock:
                            rows = boot['series']['daily']
                            current.boot.update(bars=rows, latest=rows[-1], paperDataset=boot.get('paperDataset'))
                            for key in ('series', 'seriesCloseDates', 'axisDates'):
                                current.boot.setdefault(key, {}).update(boot[key])
                            current.rows = rows
                except Exception as exc:
                    accepted = False
                    message = str(exc)
                try:
                    atomic_json(session.with_suffix('.history-status.json'),
                        dict(id=last_history, token=bridge.active_token, accepted=accepted,
                             message='' if accepted else message))
                except OSError:
                    logging.getLogger(__name__).warning('日K刷新回执暂不可写；当前图表保留')
        live_path = session.with_suffix('.live.json')
        if not bridge.busy and window.events.loaded.is_set():
            request = read_notification(live_path)
            if request is not None and request.get('id') != last_live:
                if request.get('token') == bridge.active_token:
                    # A page that cannot accept intraday rows keeps its current
                    # frame; the next tick retries after the page reloads.
                    accepted = window.evaluate_js(
                        "typeof window.aplusApplyLiveBars === 'function' && window.aplusApplyLiveBars("
                        + json.dumps(request, ensure_ascii=False) + ")")
                    if accepted:
                        last_live = request['id']
        time.sleep(.1)


def run_embedded_close_recovery(window, bridge, session):
    """Keep ordinary save/close available after the chart transport has failed.

    This deliberately does not resume market updates or switch pages. Destroy
    still passes through ChartCloseGuard and the page's save acknowledgement;
    no worker is terminated and no unsaved document is silently discarded.
    """
    control = session.with_suffix('.control.json')
    last_close = None
    while not window.events.closed.is_set():
        request = read_notification(control)
        if request and request.get('close'):
            identity = (request.get('token'), request.get('id'))
            if identity != last_close:
                last_close = identity
                _accept_close_request(bridge, request)
                window.destroy()
        time.sleep(.1)
