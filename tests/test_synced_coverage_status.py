"""Activated cloud results must not be confused with local scan permission."""
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gui.background_status import ReadView, load_status
from gui.sync_status import activated_sync_coverage
from gui.toolbar import ToolBar, format_header_data_status
from tests.test_desktop_sync import ASOF, NEXT, edit, sample
from workbench.store import Store
from workbench.sync_activate import _version_manifest
from workbench.sync_client import apply_sync_source
from workbench.sync_packages import write_latest, write_package


@pytest.fixture
def published(sample, tmp_path):
    _, desktop, source = sample
    # Publish-scope counts belong to the manifest, not a client certificate.
    edit(source, lambda m: m.update(coverage=dict(expected=2, ready=1, suspended=0,
                                                excluded_count=1), complete=False))
    remote = tmp_path / 'packages'
    remote.mkdir()
    item = write_package(source, remote)
    write_latest(remote, item)
    return desktop, remote, item


@pytest.fixture
def activated(published):
    desktop, remote, item = published
    assert apply_sync_source(desktop, remote)['status'] == 'applied'
    return desktop, item['version']


def test_restart_shows_activated_coverage_without_certifying_local_inputs(activated, monkeypatch):
    desktop, version = activated
    before = desktop.path.read_bytes()
    opened = []
    read = ReadView.read_artifact

    def manifest_only(view, relative, job=None):
        opened.append(relative)
        assert relative == _version_manifest(version)  # No per-stock CSV/hash walk.
        return read(view, relative, job)

    monkeypatch.setattr(ReadView, 'read_artifact', manifest_only)
    # Fresh display readers, as on two successive application starts.
    for _ in range(2):
        item = load_status(desktop.root, ('tickflow', ('沪深主板',), ASOF, 'daily'), lambda: None)
        assert item['sync_coverage']['version'] == version
        assert item['sync_coverage']['ready'] == 1
        assert item['audit']['ready'] == 0 and not item['audit']['scan_allowed']
        assert item['audit']['eligible_ids'] == []
        assert item['audit']['gaps'][0]['category'] == 'quality_pending'
        header = format_header_data_status(item['market'], item['signal'], ['沪深主板'],
                                           item['audit'], item['sync_coverage'])
        assert '云端扫描 1/2（发布范围） · 排除 1' in header
        assert '⚠部分' in header and '0/1' not in header
    assert len(opened) == 2
    assert desktop.path.read_bytes() == before
    assert desktop.rows('SELECT * FROM jobs') == []


@pytest.mark.parametrize('context', [
    ('baostock', ASOF, 'daily', ASOF),
    ('tickflow', NEXT, 'daily', ASOF),
    ('tickflow', ASOF, 'weekly', ASOF),
    ('tickflow', ASOF, 'daily', NEXT),
])
def test_cloud_counts_are_not_reused_for_another_source_period_or_day(activated, context):
    desktop, _ = activated
    assert activated_sync_coverage(ReadView(desktop.root, context[0]), *context) is None


@pytest.mark.parametrize('complete,mark', [(False, '⚠部分'), (True, '✓')])
def test_scan_completion_uses_published_result_not_only_stock_counts(complete, mark):
    receipt = dict(asof=ASOF, expected=2, ready=2, suspended=0, excluded_count=0, complete=complete)
    text = format_header_data_status(ASOF, ASOF, ['沪深主板'], {}, receipt)
    assert f'信号 {ASOF} {mark}' in text



@pytest.mark.parametrize('complete,mark', [(True, '已完成'), (False, '⚠部分')])
def test_activated_scan_without_hits_is_not_pending(sample, tmp_path, complete, mark):
    _, desktop, source = sample
    edit(source, lambda m: m.update(observations=[], complete=complete,
        coverage=dict(expected=2, ready=2 if complete else 1, suspended=0,
                      excluded_count=0 if complete else 1)))
    remote = tmp_path / 'zero-hit-packages'
    remote.mkdir()
    write_latest(remote, write_package(source, remote))
    assert apply_sync_source(desktop, remote)['status'] == 'applied'
    item = load_status(desktop.root, ('tickflow', ('沪深主板',), ASOF, 'daily'), lambda: None)
    assert item['signal'] is None
    assert not item['audit']['scan_allowed'] and not item['audit']['eligible_ids']
    header = format_header_data_status(item['market'], item['signal'], ['沪深主板'],
                                       item['audit'], item['sync_coverage'])
    assert '信号 无 —' in header and '⚠待扫描' not in header and header.endswith(' · ' + mark)


def test_cloud_receipt_and_previous_signal_still_disclose_current_scan():
    receipt = dict(asof=NEXT, expected=2, ready=1, suspended=0, excluded_count=1, complete=False)
    audit = dict(source='tickflow', gaps=[dict(category='input_gap')])
    header = format_header_data_status(NEXT, ASOF, ['沪深主板'], audit, receipt)
    assert f'信号 {ASOF} —' in header
    assert '⚠待扫描' not in header and header.endswith(' · ⚠部分')


@pytest.mark.parametrize('period,market,reuse', [
    ('daily', ASOF, True), ('weekly', ASOF, False), ('daily', NEXT, False),
])
def test_sync_completion_notice_stays_in_same_daily_context(period, market, reuse):
    texts = []
    notice = '本次同步已完成'
    bar = SimpleNamespace(_desktop_sync_notice=(ASOF, notice, None), _integrity_asof=lambda: ASOF,
                          _display_source=lambda: 'tickflow', _tf_var=SimpleNamespace(get=lambda: period),
                          _header_data_var=SimpleNamespace(set=texts.append),
                          _mkt_var=SimpleNamespace(set=lambda _: None))
    ToolBar._render_market_status(bar, market, ASOF, ['沪深主板'], {})
    assert (texts[-1] == notice) is reuse


@pytest.mark.parametrize('damage', [
    'digest', 'not-activated', 'manifest-missing', 'manifest-corrupt', 'old-format',
    'manifest-array', 'manifest-null',
])
def test_incomplete_or_invalid_receipt_falls_back_without_changing_scan_gate(activated, damage):
    desktop, version = activated
    if damage == 'digest':
        desktop.execute("UPDATE meta SET value=? WHERE key='sync_digest'", ('f' * 64,))
    elif damage == 'not-activated':
        desktop.execute("DELETE FROM meta WHERE key='sync_applied_at'")
    elif damage == 'old-format':
        desktop.execute("DELETE FROM meta WHERE key='sync_version'")
    else:
        path = desktop.root / _version_manifest(version)
        if damage == 'manifest-missing':
            path.unlink()  # Isolated test fixture only.
        elif damage in ('manifest-array', 'manifest-null'):
            path.write_text('[]' if damage == 'manifest-array' else 'null', encoding='utf-8')
        else:
            manifest = json.loads(path.read_bytes())
            manifest['coverage']['ready'] = 999
            path.write_text(json.dumps(manifest), encoding='utf-8')
    before = desktop.path.read_bytes()
    result = load_status(desktop.root, ('tickflow', ('沪深主板',), ASOF, 'daily'), lambda: None)
    assert result['sync_coverage'] is None
    assert not result['audit']['scan_allowed'] and result['audit']['eligible_ids'] == []
    assert desktop.path.read_bytes() == before


@pytest.mark.skipif(os.name != 'nt', reason='Windows native Tk status rendering')
@pytest.mark.native_process
def test_native_toolbar_after_restart_separates_cloud_and_local_status(activated):
    import ttkbootstrap as ttk
    from gui.toolbar import ToolBar

    desktop, _ = activated
    root = ttk.Window(themename='darkly')
    root.withdraw()
    service = Mock()
    try:
        bar = ToolBar(root, store=Store(desktop.root), service=service)
        for var, value in zip((bar.year_var, bar.month_var, bar.day_var), ASOF.split('-')):
            var.set(value)
        for board, var in bar.board_vars.items():
            var.set(board == '沪深主板')
        bar._load_market_status(force=True)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            root.update()
            if '云端扫描' in bar._header_data_var.get():
                break
            time.sleep(.01)
        assert '云端扫描 1/2（发布范围）' in bar._header_data_var.get()
        assert bar.btn_integrity.cget('text') == '本地待核验 1'
        assert '本地扫描资格待核验 1' in bar._mkt_var.get()
        assert not bar._tickflow_audit['scan_allowed']
        service.submit.assert_not_called()
        # A board change never relabels the cloud's publish scope as local scope.
        bar.board_vars['沪深主板'].set(False)
        bar.board_vars['创业板'].set(True)
        bar._load_market_status(force=True)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            root.update()
            if bar._status_snapshot and bar._status_snapshot[0][1] == ('创业板',):
                break
            time.sleep(.01)
        assert '（发布范围）' in bar._header_data_var.get()
        assert '创业 1/2' not in bar._header_data_var.get()
        assert not bar._tickflow_audit['scan_allowed']
    finally:
        root.destroy()


def test_old_package_notice_survives_async_coverage_on_import_and_repeat(published, monkeypatch):
    from collections import deque

    desktop, remote, _ = published
    monkeypatch.setattr('workbench.sync_client.sync_age_days', lambda _: 4)
    monkeypatch.setattr('workbench.sync_client.locate_sync_source', lambda *a, **kw: remote)
    callbacks = deque()
    bar = object.__new__(ToolBar)
    bar.store, bar.service = desktop, Mock()
    bar._job_id = bar._status_reader = bar._status_poll = bar._status_context = None
    bar._desktop_sync_running = bar._source_pending = False
    bar.btn_desktop_sync, bar.btn_integrity, bar.btn_sync = Mock(), Mock(), Mock()
    bar._display_source = lambda: 'tickflow'
    bar._selected_boards = lambda: ['沪深主板']
    bar._integrity_asof = lambda: ASOF
    bar._tf_var = SimpleNamespace(get=lambda: 'daily')
    bar._header_data_var, bar._mkt_var = Mock(), Mock()
    bar.after = lambda delay, callback: callbacks.append(callback) or 'pending'
    bar._on_job_finished = Mock(side_effect=lambda *_: bar._load_status_async(force=True))
    bar.status_label, bar.timing_label = Mock(), Mock()
    bar._timing_var = SimpleNamespace(get=lambda: '')
    bar._status_tips = [Mock(), Mock()]
    bar._w = "."
    bar.tk = Mock()
    bar.tk.call.return_value = 0
    try:
        for expected in ('applied', 'up-to-date'):
            bar._on_desktop_sync()
            deadline = time.monotonic() + 5
            while callbacks and time.monotonic() < deadline:
                time.sleep(.01)
                callbacks.popleft()()
            assert not callbacks
            assert bar._on_job_finished.call_args.args[-1]['status'] == expected
            assert bar._status_snapshot[1]['sync_coverage']['ready'] == 1
            bar._header_data_var.get.return_value = bar._header_data_var.set.call_args.args[0]
            bar._fit_status(320)
            visible = bar.status_label.configure.call_args.kwargs
            assert 0 < visible['wraplength'] <= 320
            assert f'本地同步源停在 {ASOF}' in visible['text']
            assert 'Drive' in visible['text'] and '再点「同步」' in visible['text']
            assert '云端扫描 1/2（发布范围）' in visible['text']
            assert '更新桌面程序' not in visible['text']
    finally:
        if bar._status_reader:
            bar._status_reader.close()


@pytest.mark.parametrize('case, reason', [
    ('expired', '日期已过期'), ('missing', '缺少'), ('boards', '其他板块'),
    ('latest', '日期已过期'), ('fresh', ''),
])
def test_local_pending_before_click(activated, published, monkeypatch, case, reason):
    desktop, _ = activated
    boards = ['沪深主板']
    context = ('tickflow', tuple(boards), ASOF, 'daily')
    if case != 'missing':
        report = dict(asof='2000-01-01' if case in ('expired', 'latest') else ASOF,
                      boards=['创业板'] if case == 'boards' else boards,
                      periods={'daily': load_status(desktop.root, context, lambda: None)['audit']},
                      unchanged_repair_codes=[], repair_codes=[], unknown_history=[])
        desktop.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',
                        ('tickflow_integrity', json.dumps(report)))
    before = desktop.rows("SELECT value FROM meta WHERE key='tickflow_integrity'")
    if case == 'latest':
        assert apply_sync_source(desktop, published[1])['status'] == 'up-to-date'
    item = load_status(desktop.root, context, lambda: None)
    assert not item['audit']['scan_allowed']
    bar = Mock(store=desktop, _source_pending=False, _desktop_sync_running=False,
               _desktop_sync_notice=(ASOF, '已是最新', None) if case == 'latest' else None,
               _status_snapshot=(context, item), _integrity_tip=SimpleNamespace(text=''))
    bar._status_key.return_value = context
    bar._display_source.return_value = 'tickflow'
    bar._tf_var.get.return_value = 'daily'
    bar._integrity_asof.return_value = ASOF
    bar._selected_boards.return_value = boards
    bar._render_market_status.side_effect = lambda *args: ToolBar._render_market_status(bar, *args)
    status = ToolBar._load_status_async(bar, False)
    assert bar.btn_integrity.configure.call_args.kwargs['text'] == '本地待核验 1'
    assert '本地扫描资格待核验 1' in status
    assert '云端成果' in bar._integrity_tip.text
    assert ('先更新行情' in bar._integrity_tip.text) == bool(reason)
    assert reason in bar._integrity_tip.text
    show = Mock()
    monkeypatch.setattr('gui.tickflow_integrity.show_integrity', show)
    ToolBar._show_tickflow_integrity(bar)
    if reason:
        show.assert_not_called()
        assert '更新' in bar.set_status.call_args.args[0]
    else:
        show.assert_called_once()
    assert desktop.rows("SELECT value FROM meta WHERE key='tickflow_integrity'") == before
