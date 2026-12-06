import csv
import os
from threading import Thread
from unittest.mock import Mock

import pandas as pd
import pytest

from gui.chart_alert_manager import alert_status, export_alert_events
from gui.chart_alerts import ChartAlertMonitor
from tools.chart_alert_worker import ChartAlertWorker
from workbench.market import save_dataset
from workbench.store import Store
from workbench.watch_views import WatchViews
from workbench.watchlist_alerts import (create_watchlist_alert, evaluate_watchlist_alerts,
                                       manage_watchlist_alert, watchlist_alert_rows)


A, B, C = 'sh.600000', 'sz.000001', 'sh.600001'
START = '2026-11-10T09:00:00+08:00'
AFTER = '2026-11-10T19:05:00+08:00'


def frame(days, prices):
    return pd.DataFrame(dict(date=days, open=prices, high=prices, low=prices, close=prices, volume=100))


def setup_list(store):
    views = WatchViews(store)
    list_id = views.create('关注试验')
    for code in (A, B):
        store.add_manual_watch(code)
        views.add(code)
    return views, list_id


def add_rule(store, list_id, *, frequency='once', until=''):
    return create_watchlist_alert(store, list_id, '突破 10', 'tickflow', '前复权', 'daily',
                                  'cross_up', 10, 1, frequency, until, START)


def test_worker_tracks_current_members_individually(tmp_path):
    store = Store(tmp_path)
    views, list_id = setup_list(store)
    rule_id = add_rule(store, list_id)
    days = ['2026-11-09', '2026-11-10']
    save_dataset(store, A, frame(days, [9, 11]), 'tickflow', '前复权')
    save_dataset(store, B, frame(days, [9, 11]), 'baostock', '前复权')
    now = AFTER
    worker = ChartAlertWorker(store, clock=lambda: pd.Timestamp(now).to_pydatetime(),
                              fetch=lambda *_: pytest.fail('daily batch asked for minutes'))
    events = list(worker.check_once())
    assert [event['code'] for event in events] == [A]
    assert list(worker.check_once()) == []
    assert store.watchlist_alert(rule_id)['waiting'] == 1

    views.remove(B)
    store.add_manual_watch(C)
    views.add(C)
    save_dataset(store, C, frame(days, [9, 11]), 'tickflow', '前复权')
    assert list(worker.check_once()) == []
    assert set(store.watchlist_alert(rule_id)['members']) == {A, C}
    assert pd.Timestamp(store.watchlist_alert(rule_id)['members'][C]['active_after']) == pd.Timestamp(AFTER)
    save_dataset(store, C, frame(days + ['2026-11-11', '2026-11-12'], [9, 11, 8, 12]), 'tickflow', '前复权')
    now = '2026-11-12T19:05:00+08:00'
    events += list(worker.check_once())
    assert [event['code'] for event in events] == [A, C]
    _, display = next(watchlist_alert_rows(store))
    assert alert_status(display, now) == '已触发'
    path = tmp_path / 'alerts.csv'
    export_alert_events(path, [(display, event) for event in events])
    with path.open(encoding='utf-8-sig', newline='') as stream:
        assert [row['标的'] for row in csv.DictReader(stream)] == [A, C]
    assert store.rows('SELECT * FROM observations') == store.rows('SELECT * FROM plans') == []


def test_pause_and_member_removal_win_over_concurrent_evaluation(tmp_path):
    store = Store(tmp_path)
    views, list_id = setup_list(store)
    rule_id = add_rule(store, list_id, frequency='bar_close')
    prices = frame(['2026-11-09', '2026-11-10'], [9, 12])

    def removed(_store, _identity, alert, _now):
        if alert['code'] == A:
            views.remove(B)
        return prices

    assert list(evaluate_watchlist_alerts(store, removed, AFTER)) == []
    assert store.watchlist_alert(rule_id)['events'] == []

    def paused(*_args):
        manage_watchlist_alert(store, rule_id, 'pause', AFTER)
        return prices

    assert list(evaluate_watchlist_alerts(store, paused, AFTER)) == []
    assert not store.watchlist_alert(rule_id)['enabled']
    manage_watchlist_alert(store, rule_id, 'resume', AFTER)
    assert list(evaluate_watchlist_alerts(store, lambda *_: prices, AFTER)) == []
    assert store.watchlist_alert(rule_id)['members'][A]['active_after'] == AFTER
    views.delete()
    assert list(evaluate_watchlist_alerts(store, lambda *_: pytest.fail('deleted list read data'), AFTER)) == []
    with pytest.raises(ValueError, match='自选表已删除'):
        manage_watchlist_alert(store, rule_id, 'resume', AFTER)
    manage_watchlist_alert(store, rule_id, 'delete', AFTER)
    assert store.watchlist_alert(rule_id) is None


def test_expiry_and_unclosed_latest_bar(tmp_path):
    store = Store(tmp_path)
    _, list_id = setup_list(store)
    rule_id = add_rule(store, list_id, until='2026-11-10')
    data = frame(['2026-11-09', '2026-11-10'], [9, 11])
    loader = lambda *_: data
    assert list(evaluate_watchlist_alerts(store, loader, '2026-11-10T18:59:59+08:00')) == []
    late = '2026-11-11T00:00:00+08:00'
    assert list(evaluate_watchlist_alerts(store, loader, late)) == []
    with pytest.raises(ValueError, match='到期'):
        manage_watchlist_alert(store, rule_id, 'resume', late)


def test_desktop_poll_starts_watchlist_worker_when_a_rule_is_added(tmp_path, monkeypatch):
    store = Store(tmp_path)
    _, list_id = setup_list(store)
    root = Mock(_active_chart_workspaces=set())
    root.winfo_exists.return_value = True
    monitor = ChartAlertMonitor(root, store, clock=lambda: AFTER)
    workers = []

    def track_worker(*args, **kwargs):
        worker = Thread(*args, **kwargs)
        workers.append(worker)
        return worker

    monkeypatch.setattr('gui.chart_alerts.Thread', track_worker)
    warning = Mock()
    monkeypatch.setattr('gui.chart_alerts.messagebox.showwarning', warning)

    monitor.poll()
    root.after.assert_called_once_with(monitor.interval_ms, monitor.poll)
    assert workers == []

    rule_id = add_rule(store, list_id)
    save_dataset(store, A, frame(['2026-11-09', '2026-11-10'], [9, 11]), 'tickflow', '前复权')
    root.after.reset_mock()
    monitor.poll()
    root.after.assert_any_call(monitor.interval_ms, monitor.poll)
    root.after.assert_any_call(150, monitor._finish_watchlist_check)
    worker, = workers
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert [event['code'] for event in store.watchlist_alert(rule_id)['events']] == [A]
    warning.assert_not_called()

    finish = root.after.call_args_list[-1].args[1]
    finish()
    warning.assert_called_once()
    assert A in warning.call_args.args[1]
    root.bell.assert_called_once()

    manage_watchlist_alert(store, rule_id, 'delete', AFTER)
    root.after.reset_mock()
    monitor.poll()
    root.after.assert_called_once_with(monitor.interval_ms, monitor.poll)
    assert workers == [worker]


@pytest.mark.native_process
@pytest.mark.skipif(os.name != 'nt', reason='Windows Tk display required')
def test_native_list_alert_creation_and_group_actions(tmp_path):
    import ttkbootstrap as ttk
    from gui.chart_alert_manager import ChartAlertManager, WatchlistAlertDialog

    store = Store(tmp_path)
    _, list_id = setup_list(store)
    root = ttk.Window(themename='darkly')
    root.withdraw()
    manager = ChartAlertManager(root, store)
    errors = []

    def fill():
        dialog = next(widget for widget in manager.winfo_children() if isinstance(widget, WatchlistAlertDialog))
        try:
            assert dialog.fields['list_id'][0].get() == '关注试验'
            dialog.fields['value'][0].insert(0, '10')
            dialog.ok()
            if not dialog.result:
                raise AssertionError('dialog did not create a rule')
        except Exception as error:
            errors.append(error)
            dialog.cancel()

    try:
        root.after(100, fill)
        manager._new_watchlist_alert()
        assert not errors, errors
        rule, = store.watchlist_alerts()
        assert rule['list_id'] == list_id
        manager.alert_table.selection_set(manager.alert_table.get_children()[0])
        root.update()
        manager.pause.invoke()
        assert not store.watchlist_alert(rule['id'])['enabled']
        manager.resume.invoke()
        assert store.watchlist_alert(rule['id'])['enabled']
    finally:
        root.destroy()
