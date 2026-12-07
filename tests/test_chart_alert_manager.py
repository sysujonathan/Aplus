"""Global alert management uses the same revisions and local close data as the monitor."""

import csv
import os

import pandas as pd
import pytest

from gui.chart_alert_manager import alert_status, export_alert_events, manage_alert
from workbench.chart_workspace import History, create_alert, document, evaluate_alert
from workbench.store import Store


NOW = '2026-11-17T10:03:20+08:00'
EARLY = '2026-11-17T10:03:59+08:00'
CONFIRMED = '2026-11-17T10:04:00+08:00'


def market_rows():
    return [dict(date=f'2026-11-17 10:{i+1:02}', open=price, high=price, low=price, close=price, volume=100)
            for i, price in enumerate((9, 12, 8, 11))]


def add_alert(store, identity, code, name='突破 10', **options):
    alert = create_alert(name=name, code=code, source='腾讯分钟行情', adjustment='不复权',
                         timeframe='1m', target='price', condition='cross_up', value=10,
                         frame=pd.DataFrame(market_rows()[:1]), **options)
    value = document()
    value['alerts'] = [alert]
    store.save_chart_document(identity, value, 0)
    return alert


def test_resume_seeds_last_closed_bar_then_triggers_on_new_close(tmp_path):
    store = Store(tmp_path)
    first = add_alert(store, 'first', 'sh.600000')
    second = add_alert(store, 'second', 'sz.000001')
    assert {(identity, alert['id']) for identity, alert in store.chart_alerts()} == {
        ('first', first['id']), ('second', second['id'])}
    store.cache_tencent_minutes(first['code'], 'm1', market_rows())
    manage_alert(store, 'first', first['id'], 'pause', NOW)
    paused = store.chart_document('first')['alerts'][0]
    assert alert_status(paused, NOW) == '已暂停'
    manage_alert(store, 'first', first['id'], 'resume', NOW)
    resumed = store.chart_document('first')['alerts'][0]
    assert resumed['cursor'] == '2026-11-17 10:03'
    assert resumed['active_after'] == NOW and not resumed['events']
    rows = pd.DataFrame(market_rows())
    assert evaluate_alert(resumed, rows, now=EARLY) == (resumed, None)
    updated, event = evaluate_alert(resumed, rows, now=CONFIRMED)
    assert updated['cursor'] == event['bar'] == '2026-11-17 10:04'
    assert store.chart_document('second')['alerts'] == [second]


def test_pause_retries_after_monitor_writes_and_keeps_event(tmp_path, monkeypatch):
    store = Store(tmp_path)
    alert = add_alert(store, 'race', 'sh.600000')
    real_save = store.save_chart_document
    stored_event = dict(bar='2026-11-17 10:04', time=CONFIRMED, alert=alert['id'], price=11, text=alert['name'])
    writes = 0

    def save(identity, value, expected_revision):
        nonlocal writes
        writes += 1
        if writes == 1:
            other = store.chart_document(identity)
            other['alerts'][0]['events'].append(stored_event)
            other['alerts'][0]['cursor'] = '2026-11-17 10:04'
            real_save(identity, other, other['revision'])
        return real_save(identity, value, expected_revision)

    monkeypatch.setattr(store, 'save_chart_document', save)
    manage_alert(store, 'race', alert['id'], 'pause', CONFIRMED)
    saved = store.chart_document('race')['alerts'][0]
    assert writes == 2 and saved['events'] == [stored_event]
    assert saved['cursor'] == '2026-11-17 10:04' and saved['enabled'] is False


def test_expired_alert_and_missing_quote_do_not_change_document(tmp_path):
    store = Store(tmp_path)
    expired = add_alert(store, 'expired', 'sh.600000', expires='2026-11-17T10:01:00+08:00')
    assert alert_status(expired, NOW) == '已到期'
    with pytest.raises(ValueError, match='到期'):
        manage_alert(store, 'expired', expired['id'], 'resume', NOW)
    paused = add_alert(store, 'missing', 'sz.000001')
    manage_alert(store, 'missing', paused['id'], 'pause', NOW)
    before = store.chart_document('missing')
    with pytest.raises(ValueError, match='缺少'):
        manage_alert(store, 'missing', paused['id'], 'resume', NOW)
    assert store.chart_document('missing') == before


def test_csv_uses_local_time_and_keeps_numeric_study_values(tmp_path):
    path = tmp_path / '提醒记录.csv'
    export_alert_events(path, [({'code': 'sh.600000', 'name': '提醒'}, dict(
        bar='2026-11-17 10:04', time='2026-11-17T02:04:00Z', text='=1+1', timeframe='1m',
        price=11, study_value=-.75, pivot_bar='2026-11-17 10:03'))])
    with path.open(encoding='utf-8-sig', newline='') as source:
        _, event = list(csv.reader(source))
    assert event == ['2026-11-17 10:04:00', 'sh.600000', "'=1+1", '1分钟',
                     '2026-11-17 10:04', '11', '-0.75', '2026-11-17 10:03']


def test_compatible_chart_applies_manager_changes_before_checks_and_saves(tmp_path, monkeypatch):
    from gui.chart_bridge import _edit_fields
    from gui.chart_workspace import ChartWorkspaceDialog

    store = Store(tmp_path)
    alert = add_alert(store, 'compatible', 'sh.600000')
    saved = store.chart_document('compatible')
    chart = ChartWorkspaceDialog.__new__(ChartWorkspaceDialog)
    chart.store, chart.identity = store, 'compatible'
    chart.history, chart.revision = History(saved), saved['revision']
    chart._saved_edit_fields = _edit_fields(saved)
    chart.code, chart.source, chart.adjustment = alert['code'], alert['source'], alert['adjustment']
    chart.replay_index = None

    def unexpected_load(*args):
        pytest.fail('The compatible chart tried to evaluate a paused alert')

    monkeypatch.setattr('gui.chart_alerts.load_alert_frame', unexpected_load)
    manage_alert(store, chart.identity, alert['id'], 'pause', NOW)
    chart.check_alerts(silent=True)
    assert not chart.history.value['alerts'][0]['enabled']

    manage_alert(store, chart.identity, alert['id'], 'delete', NOW)
    chart.history.value['settings']['ema_length'] = 30
    assert chart._save()
    result = store.chart_document(chart.identity)
    assert result['alerts'] == [] and result['settings']['ema_length'] == 30


@pytest.mark.native_process
@pytest.mark.skipif(os.name != 'nt', reason='Windows Tk display required')
def test_native_manager_filters_pauses_exports_and_deletes(tmp_path, monkeypatch):
    import ttkbootstrap as ttk
    from gui.main_window import AplusMainWindow

    store = Store(tmp_path)
    first = add_alert(store, 'first', 'sh.600000')
    add_alert(store, 'second', 'sz.000001', name='回落')
    doc = store.chart_document('first')
    doc['alerts'][0]['events'].append(dict(time=CONFIRMED, bar='2026-11-17 10:04',
                                          price=11, text=first['name'], timeframe='1m'))
    store.save_chart_document('first', doc, doc['revision'])
    root = ttk.Window(themename='darkly')
    root.withdraw()
    try:
        root.store = store
        AplusMainWindow._open_alert_manager(root)
        manager = root._alert_manager
        AplusMainWindow._open_alert_manager(root)
        assert root._alert_manager is manager
        root.update()
        assert len(manager.alert_table.get_children()) == 2
        manager.search.set('600000')
        rows = manager.alert_table.get_children()
        assert len(rows) == 1
        manager.alert_table.selection_set(rows[0])
        root.update()
        manager.pause.invoke()
        assert not store.chart_document('first')['alerts'][0]['enabled']
        assert len(manager.alert_table.selection()) == 1
        manager.tabs.select(1)
        root.update()
        path = tmp_path / '导出.csv'
        monkeypatch.setattr('gui.chart_alert_manager.filedialog.asksaveasfilename', lambda **_: str(path))
        manager.export.invoke()
        assert '突破 10' in path.read_text(encoding='utf-8-sig')
        manager.tabs.select(0)
        root.update()
        monkeypatch.setattr('gui.chart_alert_manager.messagebox.askyesno', lambda *a, **kw: False)
        manager.remove.invoke()
        assert store.chart_document('first')['alerts']
        monkeypatch.setattr('gui.chart_alert_manager.messagebox.askyesno', lambda *a, **kw: True)
        manager.remove.invoke()
        assert store.chart_document('first')['alerts'] == []
        assert len(store.chart_document('second')['alerts']) == 1
    finally:
        root.destroy()
