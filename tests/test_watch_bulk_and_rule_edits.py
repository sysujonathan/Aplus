"""Isolated full membership, immutable delivery history and native manager entry points."""
from copy import deepcopy
from datetime import datetime
import os

import pytest

from tools.chart_alert_worker import ChartAlertWorker
from workbench.store import Store
from workbench.watch_views import WatchViews
from workbench.watchlist_alerts import (MINUTE_SOURCE, create_watchlist_alert,
                                       manage_watchlist_alert, update_watchlist_alert,
                                       watchlist_minute_symbols)


A, B, C = 'sh.600000', 'sz.000001', 'sh.600001'
BEFORE, AFTER = '2026-11-17T10:01:00+08:00', '2026-11-17T10:06:00+08:00'


def setup(tmp_path):
    store = Store(tmp_path)
    views = WatchViews(store)
    source = views.import_list('来源', [A, B], {A:'科技'}, ['科技', '空组'])
    destination = views.import_list('目标', [A, C], {A:'原分组'}, ['原分组'])
    return store, views, source, destination


def options(list_id, **other):
    return dict(dict(list_id=list_id, name='高于 10', source=MINUTE_SOURCE, adjustment='不复权',
                     timeframe='1m', condition='above', value=10, bars=1, frequency='once', until=''), **other)


def bars(minute=4, price=12):
    return [dict(date='2026-11-17 10:%02d'%m, open=p, high=p, low=p, close=p, volume=0)
            for m,p in [(2, 9), (3, 11), (minute, price)]]


def test_bulk_overlaps_atomic_and_named_only(tmp_path):
    store, views, source, target = setup(tmp_path)
    raw = store.rows('SELECT * FROM watchlist ORDER BY code')
    stale = WatchViews(store)
    oldrev = views.revision
    views.transfer(source, [B, B, A], 'move', target)
    reloaded = WatchViews(store)
    assert reloaded.revision == oldrev+1
    assert reloaded.collection(source)['codes'] == []
    assert reloaded.collection(target)['codes'] == [A, C, B]
    assert reloaded.data['sections'] == {target: {A:'原分组'}, source:{}}
    assert reloaded.data['section_order'][source] == ['科技', '空组']
    assert reloaded.data['order'][target] == [A,C,B]
    assert store.watchlist_alert_members(source) == set()
    assert store.watchlist_alert_members(target) == {A,B,C}
    assert store.rows('SELECT * FROM watchlist ORDER BY code') == raw
    assert store.rows('SELECT * FROM observations') == store.rows('SELECT * FROM plans') == []
    before = deepcopy(stale.data)
    with pytest.raises(ValueError):
        stale.transfer(source, [B], 'copy', target)
    assert stale.data == before
    with pytest.raises(ValueError, match='全部关注'):
        views.transfer('all', [A], 'remove')
    with pytest.raises(ValueError):
        views.transfer('all', [A], 'copy', 'invalid-id')
    reloaded.transfer('all', [B], 'copy', source)
    assert reloaded.collection(source)['codes'] == [B]
    assert reloaded.collection(target)['codes'] == [A,C,B]
    assert store.rows('SELECT * FROM watchlist ORDER BY code') == raw


def test_members_stale_preferences_rollback_and_favorite_order(tmp_path):
    store, views, source, target = setup(tmp_path)
    views.toggle_favorite()
    views.data['active'] = source
    views.toggle_favorite()
    assert [v['id'] for v in views.menu_entries()] == [target, source]
    stale = WatchViews(store)
    views.reorder_favorite(source, -1)
    assert [v['id'] for v in WatchViews(store).menu_entries()] == [source, target]
    with pytest.raises(ValueError, match='另一窗口'):
        stale.transfer(source, [B], 'move', target)
    assert stale.collection(source)['codes'] == [A,B]
    assert views.collection(target)['codes'] == [A,C]


def test_minute_worker_dynamic_members_and_edit_copy_watermarks(tmp_path):
    store, views, source, target = setup(tmp_path)
    store.add_manual_watch('cme.es')
    views.add('cme.es', source)
    form = options(source)
    key = create_watchlist_alert(store, **form, now=BEFORE)
    original = deepcopy(store.watchlist_alert(key))
    calls = []
    def refresh(code, _now):
        calls.append(code)
        store.cache_tencent_minutes(code, 'm1', bars())
    worker = ChartAlertWorker(store, clock=lambda: datetime.fromisoformat(AFTER),
                              tick_clock=lambda: 100, fetch=refresh)
    events = list(worker.check_once())
    assert set(calls) == {A,B}
    assert set(e['code'] for e in events) == {A,B}
    assert all(e['timeframe']=='1m' for e in events)
    assert not list(worker.check_once())
    saved = store.watchlist_alert(key)
    assert saved['waiting'] == 1 and not watchlist_minute_symbols(store, AFTER)

    # Cosmetic edits from an open dialog must retain deliveries that arrived in the meantime.
    update_watchlist_alert(store, original, **{**form, 'name':'改名字'}, now=AFTER)
    changed = store.watchlist_alert(key)
    assert changed['members'] == saved['members'] and changed['events'] == saved['events']
    with pytest.raises(ValueError, match='另一窗口'):
        update_watchlist_alert(store, original, **{**form, 'value':15}, now=AFTER)
    manage_watchlist_alert(store, key, 'pause', AFTER)
    update_watchlist_alert(store, changed, **{**form, 'name':'2号', 'timeframe':'5m'}, now=AFTER)
    edited = store.watchlist_alert(key)
    assert not edited['enabled'] and edited['events'] == events
    assert all(m['active_after'] == AFTER and m['cursor']=='' and not m['triggered'] for m in edited['members'].values())
    assert not list(worker.check_once())
    # Independent duplicate (the create path used by the editor) has no event/cursor history.
    duplicate = create_watchlist_alert(store, **{**form, 'name':'副本', 'list_id':target}, now=AFTER)
    assert duplicate != key and not store.watchlist_alert(duplicate)['events']
    assert set(store.watchlist_alert(duplicate)['members']) == {A,C}
    assert not list(worker.check_once())  # old 10:04 bar is not a new alert for the copy
    assert store.watchlist_alert(key)['events'] == events
    assert store.rows('SELECT * FROM plans') == store.rows('SELECT * FROM observations') == []


def test_edit_rule_conflict_during_monitor_commit_and_source_matrix(tmp_path, monkeypatch):
    store, views, source, _ = setup(tmp_path)
    form = options(source)
    key = create_watchlist_alert(store, **form, now=BEFORE)
    saved = store.watchlist_alert(key)
    for fields in [dict(source='tickflow', timeframe='1m'), dict(timeframe='daily'), dict(adjustment='前复权')]:
        with pytest.raises(ValueError):
            update_watchlist_alert(store, saved, **{**form, **fields}, now=AFTER)
    persisted = store.save_watchlist_alert
    def changed(aid, rule, revision, **kwargs):
        latest = store.watchlist_alert(key)
        latest['enabled'] = False
        persisted(key, latest, latest['revision'])
        return persisted(aid, rule, revision, **kwargs)
    monkeypatch.setattr(store, 'save_watchlist_alert', changed)
    with pytest.raises(ValueError, match='另一窗口'):
        update_watchlist_alert(store, saved, **{**form, 'name':'不应覆盖'}, now=AFTER)
    assert store.watchlist_alert(key)['name'] == saved['name']
    assert not store.watchlist_alert(key)['enabled']


@pytest.mark.native_process
@pytest.mark.skipif(os.name != 'nt', reason='Windows Tk menus')
def test_windows_watch_bulk_search_and_alert_manager_edit_copy(tmp_path, monkeypatch):
    import ttkbootstrap as ttk
    from gui.chart_alert_manager import ChartAlertManager, WatchlistAlertDialog
    from gui.watch_bulk import WatchBulkDialog
    from gui.watch_panel import WatchPanel
    store, views, source, target = setup(tmp_path)
    monkeypatch.setattr(WatchPanel, '_request_quotes', lambda self:None)
    root = ttk.Window(themename='darkly')
    root.withdraw()
    failures = []
    try:
        panel = WatchPanel(root, store)
        panel._choose_list(source)
        panel.query.set(A)
        def interact(parent, dialog_type, operation, invoke):
            def visit():
                dialog = next(w for w in parent.winfo_children() if isinstance(w, dialog_type))
                try:
                    operation(dialog)
                except Exception as exc:
                    failures.append(str(exc))
                finally:
                    if dialog.winfo_exists():
                        dialog.cancel()
            root.after(100, visit)
            invoke()
            assert not failures, failures

        def bulk(dialog):
            assert [r['code'] for r in dialog.rows] == [A]
            dialog.listing.selection_set(0)
            dialog.mode.current(dialog.actions.index('move'))
            dialog.ok()
            assert dialog.result is True
        menu = panel.list_button.nametowidget(panel.list_button.cget('menu'))
        index = next(i for i in range(menu.index('end')+1) if menu.type(i)=='command'
                     and menu.entrycget(i, 'label')=='批量整理当前标的…')
        interact(panel, WatchBulkDialog, bulk, lambda:menu.invoke(index))
        assert store.watchlist_alert_members(source) == {B}
        assert store.watchlist_alert_members(target) == {A,C}
        key = create_watchlist_alert(store, **options(source), now=BEFORE)
        manager = ChartAlertManager(root, store)
        manager.alert_table.selection_set(manager.alert_table.get_children()[0])
        root.update()
        def rename(dialog):
            field, _ = dialog.fields['name']
            field.delete(0, 'end')
            field.insert(0, '新名字')
            assert dialog.fields['source'][0].get() == MINUTE_SOURCE
            assert dialog.fields['timeframe'][0].get() == '1分钟'
            dialog.ok()
            assert dialog.result == key
        interact(manager, WatchlistAlertDialog, rename, manager.edit.invoke)
        assert store.watchlist_alert(key)['name'] == '新名字'
        def duplicate(dialog):
            field, keys = dialog.fields['list_id']
            field.current(keys.index(target))
            dialog.ok()
            assert dialog.result != key
        interact(manager, WatchlistAlertDialog, duplicate, manager.duplicate.invoke)
        clone, = [x for x in store.watchlist_alerts() if x['id'] != key]
        assert clone['name']=='新名字 副本' and clone['list_id']==target and clone['events']==[]
    finally:
        root.destroy()
