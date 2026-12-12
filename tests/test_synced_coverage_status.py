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
def activated(sample, tmp_path):
    _, desktop, source = sample
    # Publish-scope counts belong to the manifest, not a client certificate.
    edit(source, lambda m: m.update(coverage=dict(expected=2, ready=1, suspended=0,
                                                excluded_count=1), complete=False))
    remote = tmp_path / 'packages'
    remote.mkdir()
    item = write_package(source, remote)
    write_latest(remote, item)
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
    bar = SimpleNamespace(_desktop_sync_notice=(ASOF, notice), _integrity_asof=lambda: ASOF,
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
