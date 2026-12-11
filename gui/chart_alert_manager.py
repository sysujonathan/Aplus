"""Manage local alerts across charts using the existing Store and monitor."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import math
from sqlite3 import Error as DatabaseError
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import pandas as pd
import ttkbootstrap as ttk

from workbench.chart_workspace import bar_completed, refresh_drawing_alert, validate_document
from workbench.sources import SOURCES, UPDATE_SOURCES, market_source
from workbench.watchlist_alerts import (ADJUSTMENTS, CONDITIONS, MINUTE_FRAMES, MINUTE_SOURCE, TIMEFRAMES,
                                       create_watchlist_alert, update_watchlist_alert,
                                       list_names, manage_watchlist_alert, watchlist_alert_rows)
from workbench.alert_worker_status import status_text
from .chart_alerts import load_alert_frame


PERIODS = {'1m': '1分钟', '5m': '5分钟', '15m': '15分钟', '30m': '30分钟',
           '1h': '1小时', '4h': '4小时', 'daily': '日线', 'weekly': '周线', 'monthly': '月线'}
STATUSES = ('全部', '已启用', '已暂停', '已触发', '已到期')


def _stamp(value):
    try:
        stamp = pd.Timestamp(value)
        if pd.isna(stamp):
            return None
        return (stamp.tz_localize('Asia/Shanghai') if stamp.tzinfo is None
                else stamp.tz_convert('Asia/Shanghai'))
    except (TypeError, ValueError):
        return None


def local_time(value):
    stamp = _stamp(value)
    return stamp.strftime('%Y-%m-%d %H:%M:%S') if stamp is not None else ''


def alert_status(alert, now):
    expires, current = _stamp(alert.get('expires')), _stamp(now)
    if expires is not None and current is not None and expires <= current:
        return '已到期'
    if alert.get('enabled', True):
        return '已启用'
    if alert.get('frequency') == 'once' and str(alert.get('status', '')).startswith('已触发'):
        return '已触发'
    return '已暂停'


def manage_alert(store, identity, alert_id, action, now):
    """Apply one edit to a fresh document, retaining concurrent monitor writes."""
    if action not in ('pause', 'resume', 'delete'):
        raise ValueError('提醒操作无效')
    for attempt in range(3):
        doc = store.chart_document(identity)
        index = next((i for i, item in enumerate(doc['alerts']) if item['id'] == alert_id), None)
        if index is None:
            raise ValueError('提醒已删除，请刷新列表')
        alert = doc['alerts'][index]
        if action == 'delete':
            del doc['alerts'][index]
        elif action == 'pause':
            if not alert.get('enabled', True):
                return
            alert.update(enabled=False, status='手动暂停')
        else:
            status = alert_status(alert, now)
            if status == '已到期':
                raise ValueError('请在原图表修改到期时间后再恢复')
            if status == '已启用':
                return
            current = refresh_drawing_alert({**alert, 'enabled': True}, doc['drawings'], now)
            if not current.get('enabled', True):
                raise ValueError(current['status'])
            frame = load_alert_frame(store, identity, current, now)
            cursor = (next((stamp for stamp in reversed(frame.date.tolist())
                            if bar_completed(stamp, current['timeframe'], now, current['source'])), None)
                      if frame is not None else None)
            if cursor is None:
                raise ValueError('缺少同源、同复权的已收盘行情，暂不能恢复')
            current.update(cursor=str(cursor), active_after=str(now), status='等待下一根已收盘 K 线')
            doc['alerts'][index] = current
        checked = validate_document(doc)
        try:
            store.save_chart_document(identity, checked, doc['revision'])
        except ValueError:
            if attempt == 2:
                raise
        else:
            return


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else ''


def _csv_text(value):
    text = str(value or '')
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) or text[:1] in ('\t', '\r', '\n') else text


def export_alert_events(path, events):
    """Write the displayed log with China time and spreadsheet-safe text cells."""
    with open(path, 'w', encoding='utf-8-sig', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(('触发时间（上海）', '标的', '提醒', '周期', 'K线', '收盘', '指标值', '摆点'))
        for alert, event in events:
            writer.writerow((local_time(event.get('time')), _csv_text(event.get('code') or alert.get('code')),
                             _csv_text(event.get('text') or alert.get('name')),
                             _csv_text(_event_period(alert, event)),
                             _csv_text(event.get('bar')), _number(event.get('price')),
                             _number(event.get('study_value')), _csv_text(event.get('pivot_bar'))))


def _event_period(alert, event):
    timeframe = event.get('timeframe') or alert.get('timeframe')
    return PERIODS.get(timeframe, timeframe)


def open_watchlist_alert(parent, store, *, list_id=None):
    """One local rule editor for the global manager and named-list menu."""
    try:
        WatchlistAlertDialog(parent, store, list_id=list_id)
    except (OSError, DatabaseError, ValueError, TypeError) as error:
        messagebox.showerror('无法打开自选表', str(error), parent=parent)


class WatchlistAlertDialog(simpledialog.Dialog):
    def __init__(self, parent, store, *, list_id=None, template=None, edit=False):
        self.store = store
        self.list_id = list_id
        self.template = template or {}
        self.edit = edit
        self.lists = list_names(store)
        if list_id is not None:
            if list_id not in self.lists:
                raise ValueError('当前自选表已删除，请刷新后重试')
            self.lists = {list_id: self.lists[list_id]}
        self.fields = {}
        super().__init__(parent, '编辑自选表批量提醒' if edit else '复制自选表批量提醒' if template else '新建自选表批量提醒')

    def body(self, parent):
        active = self.list_id
        if active is None:
            active = self.store.load_ui_preferences('watch_views')['data'].get('active', 'all')
        source = market_source(self.store)
        source_labels = {**{key: SOURCES[key] for key in UPDATE_SOURCES}, MINUTE_SOURCE: MINUTE_SOURCE}
        frequencies = {'bar_close': '每根收盘', 'once': '每只仅触发一次'}
        entries = (
            ('list_id', '自选表', self.lists, active),
            ('name', '提醒名称（可留空）', None, ''),
            ('source', '行情来源', source_labels, source),
            ('adjustment', '复权', dict(zip(ADJUSTMENTS, ADJUSTMENTS)), '前复权'),
            ('timeframe', '周期', TIMEFRAMES, 'daily'),
            ('condition', '条件', CONDITIONS, 'cross_up'),
            ('value', '价格或涨跌百分比', None, ''),
            ('bars', '涨跌回看根数', None, '1'),
            ('frequency', '频率', frequencies, 'bar_close'),
            ('until', '到期日（可留空）', None, ''),
        )
        initial = dict(self.template)
        if initial:
            initial['until'] = ((_stamp(initial['expires']) - pd.Timedelta(days=1)).date().isoformat()
                                if initial.get('expires') else '')
            if not self.edit:
                initial['name'] = initial['name'][:77] + ' 副本'
        for row, (key, label, choices, default) in enumerate(entries):
            if key == 'timeframe' and initial.get('source') == MINUTE_SOURCE:
                choices = MINUTE_FRAMES
            default = initial.get(key, default)
            ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=3)
            if choices is None:
                widget = ttk.Entry(parent, width=23)
                widget.insert(0, default)
            else:
                widget = ttk.Combobox(parent, values=list(choices.values()), state='readonly', width=21)
                keys = list(choices)
                widget.current(keys.index(default) if default in keys else 0)
            widget.grid(row=row, column=1, sticky='ew', pady=3)
            self.fields[key] = (widget, list(choices) if choices is not None else None)
        self.fields['source'][0].bind('<<ComboboxSelected>>', self._source_changed)
        self._source_changed()
        note = ('修改条件将从保存时重新监测；改名称保留进度。' if self.edit else
                '副本从现在开始，不复制旧日志。' if initial else '')
        ttk.Label(parent, text=note+' 只核对同源已收盘 K 线。腾讯仅支持 A 股不复权分钟缓存，独立监控运行时才主动刷新。'
                  '到期日：YYYY-MM-DD。', wraplength=380).grid(row=len(entries), columnspan=2, sticky='w', pady=(8, 0))
        return self.fields['value'][0]

    def _source_changed(self, _event=None):
        picker, keys = self.fields['source']
        minute = keys[picker.current()] == MINUTE_SOURCE
        for field, options in [('timeframe', MINUTE_FRAMES if minute else TIMEFRAMES),
                               ('adjustment', {'不复权':'不复权'} if minute else dict(zip(ADJUSTMENTS, ADJUSTMENTS)))]:
            widget, old = self.fields[field]
            index = widget.current()
            previous = old[index] if index >= 0 else None
            keys = list(options)
            widget.configure(values=list(options.values()))
            widget.current(keys.index(previous) if previous in keys else 0)
            self.fields[field] = widget, keys

    def validate(self):
        options = {key: keys[widget.current()] if keys is not None else widget.get().strip()
                   for key, (widget, keys) in self.fields.items()}
        try:
            now = datetime.now(timezone.utc).isoformat()
            self.result = (update_watchlist_alert(self.store, self.template, **options, now=now) if self.edit
                           else create_watchlist_alert(self.store, **options, now=now))
        except (OSError, DatabaseError, TypeError, ValueError) as error:
            messagebox.showerror('批量提醒未保存', str(error), parent=self)
            return False
        return True


class ChartAlertManager(tk.Toplevel):
    def __init__(self, root, store):
        super().__init__(root)
        self.title('提醒管理')
        self.geometry('1040x620')
        self.minsize(760, 420)
        self.store = store
        self.search = tk.StringVar(self)
        self.status = tk.StringVar(self, '全部')
        self.log_window = tk.StringVar(self, '全部日期')
        self.summary = tk.StringVar(self)
        self.monitor_status = tk.StringVar(self)
        self.now = datetime.now(timezone.utc).isoformat()
        self.alerts = None
        self.refresh_failed = False
        self.visible_alerts = {}
        self.visible_events = []
        self.sort_alerts = (4, True)
        self.sort_log = (0, True)
        self.after_id = None

        header = ttk.Frame(self, padding=(14, 12))
        header.pack(fill=tk.X)
        ttk.Label(header, text='搜索标的或提醒').pack(side=tk.LEFT)
        ttk.Entry(header, textvariable=self.search, width=24).pack(side=tk.LEFT, padx=(8, 12))
        self.status_picker = ttk.Combobox(header, values=STATUSES, textvariable=self.status,
                                         state='readonly', width=9)
        self.status_picker.pack(side=tk.LEFT)
        self.log_picker = ttk.Combobox(header, textvariable=self.log_window, width=10, state='disabled',
                                       values=('全部日期', '上海今天', '近7个自然日', '近30个自然日'))
        self.log_picker.pack(side=tk.LEFT, padx=(5, 0))
        self.log_picker.bind('<<ComboboxSelected>>', lambda _: self._render())
        ttk.Button(header, text='刷新', command=self.refresh, bootstyle='secondary').pack(side=tk.RIGHT)
        ttk.Button(header, text='新建自选表提醒…', command=self._new_watchlist_alert).pack(side=tk.RIGHT, padx=8)

        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill=tk.BOTH, expand=True, padx=14)
        self.alert_table = self._table('提醒', ('标的', '名称', '周期', '状态', '最近触发'), (95, 280, 70, 90, 170))
        self.log_table = self._table('触发记录', ('触发时间（上海）', '标的', '名称', '周期', 'K线', '收盘', '指标值'),
                                     (160, 80, 160, 60, 135, 65, 65), log=True)

        footer = ttk.Frame(self, padding=14)
        footer.pack(fill=tk.X)
        self.pause = ttk.Button(footer, text='暂停', command=lambda: self._manage('pause'), bootstyle='secondary')
        self.resume = ttk.Button(footer, text='恢复', command=lambda: self._manage('resume'), bootstyle='secondary')
        self.remove = ttk.Button(footer, text='删除', command=lambda: self._manage('delete'), bootstyle='danger-outline')
        self.export = ttk.Button(footer, text='导出 CSV', command=self._export, bootstyle='secondary')
        self.edit = ttk.Button(footer, text='编辑名单规则…', command=lambda: self._rule_dialog(True), bootstyle='secondary')
        self.duplicate = ttk.Button(footer, text='复制名单规则…', command=lambda: self._rule_dialog(False), bootstyle='secondary')
        for button in (self.pause, self.resume, self.edit, self.duplicate, self.remove, self.export):
            button.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(self, textvariable=self.summary, padding=(14, 0, 14, 12)).pack(fill=tk.X)

        ttk.Label(self, textvariable=self.monitor_status, wraplength=820, justify='left',
                  padding=(14, 0, 14, 8)).pack(fill=tk.X)

        self.alert_table.bind('<<TreeviewSelect>>', lambda _: self._buttons())
        self.tabs.bind('<<NotebookTabChanged>>', lambda _: self._buttons())
        self.search.trace_add('write', lambda *_: self._render())
        self.status_picker.bind('<<ComboboxSelected>>', lambda _: self._render())
        self.bind('<Destroy>', self._on_destroy, add='+')
        self._buttons()
        self._tick()

    def _table(self, title, columns, widths, log=False):
        page = ttk.Frame(self.tabs)
        self.tabs.add(page, text=title)
        keys = tuple(str(i) for i in range(len(columns)))
        table = ttk.Treeview(page, columns=keys, show='headings', selectmode='browse')
        for i, (name, width) in enumerate(zip(columns, widths)):
            table.heading(keys[i], text=name, command=lambda column=i: self._sort(column, log))
            table.column(keys[i], width=width, minwidth=55, stretch=i == (2 if log else 1))
        scrollbar = ttk.Scrollbar(page, orient=tk.VERTICAL, command=table.yview)
        table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        return table

    def _sort(self, column, log):
        current = self.sort_log if log else self.sort_alerts
        order = (column, not current[1] if current[0] == column else False)
        if log:
            self.sort_log = order
        else:
            self.sort_alerts = order
        self._render()

    def refresh(self):
        self.monitor_status.set(status_text(self.store.root) +
                                ' 桌面只在应用打开时检查；本机日志或终端输出不等于外部送达。')
        try:
            alerts = [*self.store.chart_alerts(), *watchlist_alert_rows(self.store)]
        except (OSError, DatabaseError, ValueError, TypeError) as error:
            self.refresh_failed = True
            self.summary.set(f'读取提醒失败 · {error}')
            return
        recovered, self.refresh_failed = self.refresh_failed, False
        previous, self.now = self.now, datetime.now(timezone.utc).isoformat()
        if alerts != self.alerts or local_time(previous)[:10] != local_time(self.now)[:10] or any(alert.get('expires') and alert_status(alert, previous) != alert_status(alert, self.now)
                                       for _, alert in alerts):
            self.alerts = alerts
            self._render()
        elif recovered:
            self._buttons()

    def _tick(self):
        self.after_id = None
        self.refresh()
        self.after_id = self.after(5000, self._tick)

    def _on_destroy(self, event):
        if event.widget is self and self.after_id is not None:
            self.after_cancel(self.after_id)
            self.after_id = None

    def _selected(self):
        selected = self.alert_table.selection()
        return self.visible_alerts.get(selected[0]) if selected else None

    def _matches(self, alert, name=''):
        query = self.search.get().strip().casefold()
        return any(query in str(value).casefold() for value in (alert.get('code'), alert.get('name'), name))

    def _render(self):
        selected = self._selected()
        selected_key = (selected[0], selected[1]['id']) if selected else None
        entries, events = [], []
        for identity, alert in self.alerts or []:
            if self._matches(alert):
                status = alert_status(alert, self.now)
                if self.status.get() in ('全部', status):
                    log = alert.get('events', [])
                    values = (alert['code'], alert['name'], PERIODS.get(alert['timeframe'], alert['timeframe']),
                              status, local_time(log[-1].get('time')) if log else '')
                    entries.append((values, identity, alert))
            for event in alert.get('events', []):
                days = {'上海今天':1, '近7个自然日':7, '近30个自然日':30}.get(self.log_window.get())
                if days is not None:
                    stamp, now = _stamp(event.get('time')), _stamp(self.now)
                    if stamp is None or now is None or not 0 <= (now.date()-stamp.date()).days < days:
                        continue
                code = event.get('code') or alert['code']
                if self._matches({**alert, 'code': code}, event.get('text', '')) or self._matches(alert):
                    values = (local_time(event.get('time')), code, event.get('text') or alert['name'],
                              _event_period(alert, event), event.get('bar', ''), _number(event.get('price')),
                              _number(event.get('study_value')))
                    events.append((values, alert, event))

        alert_position, log_position = self.alert_table.yview()[0], self.log_table.yview()[0]
        self.alert_table.delete(*self.alert_table.get_children())
        self.log_table.delete(*self.log_table.get_children())
        self.visible_alerts = {}
        self.visible_events = []
        column, reverse = self.sort_alerts
        for values, identity, alert in sorted(entries, key=lambda item: str(item[0][column]).casefold(), reverse=reverse):
            iid = self.alert_table.insert('', tk.END, values=values)
            self.visible_alerts[iid] = (identity, alert)
            if (identity, alert['id']) == selected_key:
                self.alert_table.selection_set(iid)
        column, reverse = self.sort_log
        for values, alert, event in sorted(events, key=lambda item: self._log_key(item[0][column]), reverse=reverse):
            self.log_table.insert('', tk.END, values=values)
            self.visible_events.append((alert, event))
        self.alert_table.yview_moveto(alert_position)
        self.log_table.yview_moveto(log_position)
        self._buttons()

    @staticmethod
    def _log_key(value):
        return (1, value) if type(value) in (int, float) else (0, str(value).casefold())

    def _buttons(self):
        showing_log = self.tabs.index('current') == 1
        selected = None if showing_log else self._selected()
        alert = selected[1] if selected else None
        status = alert_status(alert, self.now) if alert else ''
        self.pause.configure(state='normal' if status == '已启用' else 'disabled')
        can_resume = status in ('已暂停', '已触发') and alert.get('list_exists', True)
        self.resume.configure(state='normal' if can_resume else 'disabled')
        batch = selected and selected[0] is None and alert.get('list_exists', False)
        for button in (self.edit, self.duplicate):
            button.configure(state='normal' if batch else 'disabled')
        self.remove.configure(state='normal' if alert else 'disabled')
        self.export.configure(state='normal' if showing_log and self.visible_events else 'disabled')
        self.status_picker.configure(state='disabled' if showing_log else 'readonly')
        self.log_picker.configure(state='readonly' if showing_log else 'disabled')
        if alert:
            self.summary.set(f"{alert['source']} · {alert['adjustment']} · {alert.get('status', '')}")
        elif showing_log:
            self.summary.set(f'{len(self.visible_events)} 条触发记录')
        else:
            self.summary.set(f'{len(self.visible_alerts)} 条提醒')

    def _manage(self, action):
        selected = self._selected()
        if not selected:
            return
        identity, alert = selected
        if action == 'delete' and not messagebox.askyesno(
                '删除提醒', f"删除「{alert['name']}」和它的本机触发记录？", parent=self):
            return
        try:
            now = datetime.now(timezone.utc).isoformat()
            if identity is None:
                manage_watchlist_alert(self.store, alert['id'], action, now)
            else:
                manage_alert(self.store, identity, alert['id'], action, now)
        except (OSError, DatabaseError, ValueError, TypeError) as error:
            messagebox.showerror('提醒操作未完成', str(error), parent=self)
        self.refresh()

    def _rule_dialog(self, edit):
        selected = self._selected()
        if not selected or selected[0] is not None:
            return
        try:
            template = self.store.watchlist_alert(selected[1]['id'])
            if template is None:
                raise ValueError('原提醒已删除，请刷新')
            WatchlistAlertDialog(self, self.store, list_id=template['list_id'] if edit else None,
                                 template=template, edit=edit)
        except (OSError, DatabaseError, ValueError, TypeError) as error:
            messagebox.showerror('无法打开规则', str(error), parent=self)
        self.refresh()

    def _new_watchlist_alert(self):
        open_watchlist_alert(self, self.store)
        self.refresh()

    def _export(self):
        if not self.visible_events:
            return
        path = filedialog.asksaveasfilename(parent=self, title='保存触发记录',
                                            defaultextension='.csv', filetypes=[('CSV', '*.csv')])
        if not path:
            return
        try:
            export_alert_events(path, self.visible_events)
        except OSError as error:
            messagebox.showerror('导出未完成', str(error), parent=self)
        else:
            self.summary.set(f'已导出 {len(self.visible_events)} 条触发记录')
