import os
from pathlib import Path

import pytest

from workbench import sync_client
from workbench.store import Store

RELATIVE = Path('02-交易原件') / 'Aplus桌面同步源'


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv('APLUS_SYNC_DIR', raising=False)
    return Store(tmp_path / 'desktop')


def source(path):
    path.mkdir(parents=True)
    (path / 'manifest.json').write_text('{}', encoding='utf-8')
    return path


def remembered(store):
    return store.rows("SELECT value FROM meta WHERE key='sync_dir'")


def remember(store, path):
    store.execute("INSERT INTO meta(key,value) VALUES('sync_dir',?)", (str(path),))


@pytest.mark.parametrize('layer', ['', '我的云端硬盘', 'My Drive'])
def test_discover_and_remember(store, tmp_path, layer):
    expected = source(tmp_path / layer / RELATIVE)
    assert sync_client.locate_sync_source(store, [tmp_path]) == expected
    assert remembered(store) == [{'value': str(expected.resolve())}]
    assert sync_client.locate_sync_source(store, []) == expected


def test_priority(store, tmp_path, monkeypatch):
    discovered = source(tmp_path / RELATIVE)
    saved = source(tmp_path / 'saved')
    override = source(tmp_path / 'override' / '2026-11-13')
    remember(store, saved)
    monkeypatch.setenv('APLUS_SYNC_DIR', str(override.parent))
    assert sync_client.locate_sync_source(store, [tmp_path]) == override
    assert remembered(store) == [{'value': str(saved)}]
    monkeypatch.delenv('APLUS_SYNC_DIR')
    assert sync_client.locate_sync_source(store, [tmp_path]) == saved
    assert discovered != saved


@pytest.mark.parametrize('override', ['', 'missing'])
def test_explicit_invalid_override_does_not_fall_back(store, tmp_path, monkeypatch, override):
    remember(store, source(tmp_path / 'saved'))
    source(tmp_path / RELATIVE)
    monkeypatch.setenv('APLUS_SYNC_DIR', override)
    assert sync_client.locate_sync_source(store, [tmp_path]) is None


def test_stale_memory_falls_back(store, tmp_path):
    remember(store, tmp_path / 'gone')
    expected = source(tmp_path / RELATIVE)
    assert sync_client.locate_sync_source(store, [tmp_path]) == expected
    assert remembered(store) == [{'value': str(expected.resolve())}]


@pytest.mark.parametrize('kind', ['empty', 'missing-manifest', 'child-only'])
def test_reject_wrong_candidate(store, tmp_path, kind):
    candidate = tmp_path / RELATIVE
    candidate.mkdir(parents=True)
    if kind == 'missing-manifest':
        (candidate / 'market.csv').write_text('incomplete', encoding='utf-8')
    elif kind == 'child-only':
        source(candidate / 'dated')
    assert sync_client.locate_sync_source(store, [tmp_path]) is None
    assert remembered(store) == []


def test_skip_empty_candidate(store, tmp_path):
    (tmp_path / RELATIVE).mkdir(parents=True)
    expected = source(tmp_path / 'My Drive' / RELATIVE)
    assert sync_client.locate_sync_source(store, [tmp_path]) == expected


@pytest.mark.parametrize('subfolder', [RELATIVE, Path('Aplus桌面同步源')])
def test_discover_and_remember_shared_drive_shortcut(store, tmp_path, monkeypatch, subfolder):
    target = source(tmp_path / '共享目标')
    folder = tmp_path / '我的云端硬盘' / subfolder
    folder.parent.mkdir(parents=True)
    shortcut = folder.with_suffix('.lnk')
    shortcut.touch()
    monkeypatch.setattr(sync_client, '_windows_shortcut_target',
                        lambda path: target if path == shortcut else None)

    assert sync_client.locate_sync_source(store, [tmp_path]) == target
    assert sync_client.locate_sync_source(store, []) == target


@pytest.mark.skipif(os.name != 'nt', reason='Windows shell link')
def test_real_windows_shortcut_is_resolved_without_opening_it(store, tmp_path):
    import subprocess

    target = source(tmp_path / '共享同步文件')
    shortcut = (tmp_path / RELATIVE).with_suffix('.lnk')
    shortcut.parent.mkdir(parents=True)
    # CI starts pytest from pwsh. Its PSModulePath is not the module path
    # for the Windows PowerShell process used to create this real shell link.
    env = {key: value for key, value in os.environ.items() if key.casefold() != 'psmodulepath'}
    env.update(APLUS_TEST_SHORTCUT=str(shortcut), APLUS_TEST_SHORTCUT_TARGET=str(target))
    powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    created = subprocess.run(
        [str(powershell), '-NoProfile', '-NonInteractive', '-Command',
         '[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); '
         "$ErrorActionPreference = 'Stop'; "
         '$s = New-Object -ComObject WScript.Shell; '
         '$link = $s.CreateShortcut($env:APLUS_TEST_SHORTCUT); '
         '$link.TargetPath = $env:APLUS_TEST_SHORTCUT_TARGET; $link.Save()'],
        env=env, capture_output=True, encoding='utf-8', errors='replace',
        timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert created.returncode == 0, f'Creating .lnk failed: {created.stderr or created.stdout}'
    assert shortcut.is_file(), 'WScript.Shell did not write the .lnk fixture'
    assert sync_client.locate_sync_source(store, [tmp_path]) == target


def test_non_windows(store, monkeypatch):
    monkeypatch.setattr(sync_client.sys, 'platform', 'linux')
    assert sync_client.locate_sync_source(store) is None


def test_windows_existing_drives_only(monkeypatch):
    monkeypatch.setattr(sync_client.sys, 'platform', 'win32')
    probes = []

    class Drive:
        def __init__(self, name):
            self.name = name
            probes.append(name)

        def is_dir(self):
            if self.name.startswith('D:'):
                raise OSError('unavailable drive')
            return self.name[0] in 'CG'

    monkeypatch.setattr(sync_client, 'Path', Drive)
    assert [root.name for root in sync_client._sync_search_roots()] == ['C:\\', 'G:\\']
    assert len(probes) == 26


@pytest.mark.skipif(os.name != 'nt', reason='Windows Google Drive startup')
@pytest.mark.parametrize('running', [False, True])
def test_start_google_drive_only_when_installed_and_stopped(tmp_path, monkeypatch, running):
    from types import SimpleNamespace
    from unittest.mock import Mock

    shortcut = tmp_path / 'Microsoft/Windows/Start Menu/Programs/Google Drive.lnk'
    monkeypatch.setenv('APPDATA', str(tmp_path))
    monkeypatch.delenv('ProgramData', raising=False)
    startfile = Mock()
    tasklist = Mock(return_value=SimpleNamespace(stdout=b'"GoogleDriveFS.exe",1' if running else b''))
    monkeypatch.setattr(sync_client.os, 'startfile', startfile)
    monkeypatch.setattr(sync_client.subprocess, 'run', tasklist)

    assert not sync_client.start_google_drive()
    tasklist.assert_not_called()
    shortcut.parent.mkdir(parents=True)
    shortcut.touch()
    assert sync_client.start_google_drive() is (not running)
    if running:
        startfile.assert_not_called()
    else:
        startfile.assert_called_once_with(shortcut)


def test_corrupt_manifest_rejected_after_discovery(store, tmp_path):
    expected = source(tmp_path / RELATIVE)
    (expected / 'manifest.json').write_text('{broken', encoding='utf-8')
    located = sync_client.locate_sync_source(store, [tmp_path])
    before = {table: store.rows(f'SELECT * FROM {table}')
              for table in ('meta', 'datasets', 'observations')}
    assert sync_client.apply_sync_source(store, located)['status'] == 'rejected'
    assert {table: store.rows(f'SELECT * FROM {table}') for table in before} == before


@pytest.fixture(scope='module')
def tcl_event_loop():
    import tkinter as tk

    # Keep one real Tcl queue for the module. Each toolbar case below still
    # owns its callbacks and cancels them before the next case.
    return tk.Tcl()


@pytest.fixture
def toolbar(store, tcl_event_loop):
    import threading
    from types import SimpleNamespace
    from unittest.mock import Mock

    root = tcl_event_loop
    main_thread = threading.get_ident()

    def after(*args):
        assert threading.get_ident() == main_thread
        return root.after(*args)

    from workbench.service import Service
    service = Service(store)
    bar = SimpleNamespace(service=service, _job_id=None, _desktop_sync_running=False,
                          store=store, _header_data_var=Mock(),
                          btn_desktop_sync=Mock(), _on_job_finished=Mock(), after=after)
    yield bar, root
    for timer in root.tk.call('after', 'info'):
        root.after_cancel(timer)


def drain(toolbar):
    import time
    bar, root = toolbar
    deadline = time.monotonic() + 4
    while bar._desktop_sync_running and time.monotonic() < deadline:
        root.eval('update')
        time.sleep(.005)
    assert not bar._desktop_sync_running
    bar.btn_desktop_sync.state.assert_called_with(['!disabled'])


def test_toolbar_explains_missing_source_without_showing_diagnostics(toolbar, monkeypatch, caplog):
    from tkinter import filedialog
    from unittest.mock import Mock
    from ttkbootstrap.dialogs import Messagebox
    from gui.toolbar import ToolBar

    bar, _ = toolbar
    locator = Mock(return_value=None)
    guide = Mock(return_value='稍后')
    chooser = Mock()
    monkeypatch.setattr(sync_client, 'start_google_drive', lambda: False)
    monkeypatch.setattr(Messagebox, 'show_question', guide)
    monkeypatch.setattr(filedialog, 'askdirectory', chooser)
    monkeypatch.setattr(sync_client, 'locate_sync_source', locator)
    ToolBar._on_desktop_sync(bar)
    drain(toolbar)
    locator.assert_called_once_with(bar.store)
    bar._header_data_var.set.assert_called_with(
        '同步失败，已保留原有数据。没找到同步文件夹。请打开电脑上的 Google Drive 并登录，再点「同步」')
    assert sync_client.missing_sync_message(bar.store) in caplog.text
    guide.assert_called_once()
    message = guide.call_args.args[0]
    for action in ('登录', '与我共享', '添加快捷方式', '我的云端硬盘', '请发布数据的同事'):
        assert action in message
    assert '打开共享网页:primary' in guide.call_args.kwargs['buttons']
    assert 'APLUS_SYNC_DIR' not in message
    chooser.assert_not_called()
    assert remembered(bar.store) == []
    bar._on_job_finished.assert_not_called()
    locator.reset_mock()
    bar._job_id = 'busy'
    ToolBar._on_desktop_sync(bar)
    locator.assert_not_called()
    bar._header_data_var.set.assert_called_with('正在忙，稍后再试')


@pytest.mark.parametrize('outcome', ['applied', 'rejected'])
def test_toolbar_chooses_folder_and_remembers_only_success(toolbar, tmp_path, monkeypatch, outcome):
    from tkinter import filedialog
    from unittest.mock import Mock
    from ttkbootstrap.dialogs import Messagebox
    from gui.toolbar import ToolBar

    bar, _ = toolbar
    chosen = source(tmp_path / '手动选择')
    bar._on_desktop_sync = lambda **kwargs: ToolBar._on_desktop_sync(bar, **kwargs)
    monkeypatch.setattr(sync_client, 'locate_sync_source', lambda _: None)
    chooser = Mock(return_value=str(chosen))
    monkeypatch.setattr(sync_client, 'start_google_drive', lambda: False)
    monkeypatch.setattr(Messagebox, 'show_question', lambda *args, **kwargs: '选择文件夹')
    monkeypatch.setattr(filedialog, 'askdirectory', chooser)
    apply = Mock(return_value={'status': outcome, 'message': '同步结果'})
    monkeypatch.setattr(sync_client, 'apply_sync_source', apply)

    bar._on_desktop_sync()
    drain(toolbar)

    chooser.assert_called_once()
    apply.assert_called_once()
    assert apply.call_args.args == (bar.store, chosen)
    assert remembered(bar.store) == ([{'value': str(chosen.resolve())}] if outcome == 'applied' else [])


@pytest.mark.parametrize(('choice', 'url', 'next_step'), [
    ('打开共享网页', 'https://drive.google.com/drive/shared-with-me', '添加快捷方式后'),
    ('下载 Drive', 'https://www.google.com/drive/download/', '安装并登录 Google Drive 后'),
])
def test_toolbar_opens_requested_drive_page(toolbar, monkeypatch, choice, url, next_step):
    import webbrowser
    from unittest.mock import Mock
    from ttkbootstrap.dialogs import Messagebox
    from gui.toolbar import ToolBar

    bar, _ = toolbar
    browser = Mock(return_value=True)
    monkeypatch.setattr(sync_client, 'locate_sync_source', lambda _: None)
    monkeypatch.setattr(sync_client, 'start_google_drive', lambda: False)
    monkeypatch.setattr(Messagebox, 'show_question', lambda *args, **kwargs: choice)
    monkeypatch.setattr(webbrowser, 'open', browser)

    ToolBar._on_desktop_sync(bar)
    drain(toolbar)

    browser.assert_called_once_with(url)
    assert bar._header_data_var.set.call_args.args[0].startswith(next_step)
    assert remembered(bar.store) == []


def test_toolbar_shows_access_help_when_drive_rejects_read(toolbar, tmp_path, monkeypatch):
    import webbrowser
    from unittest.mock import Mock
    from ttkbootstrap.dialogs import Messagebox
    from gui.toolbar import ToolBar

    bar, _ = toolbar
    chosen = source(tmp_path / '权限测试')
    guide = Mock(return_value='打开共享网页')
    browser = Mock(return_value=True)
    monkeypatch.setattr(sync_client, 'locate_sync_source', lambda _: chosen)
    monkeypatch.setattr(sync_client, 'apply_sync_source', lambda *args, **kwargs: dict(
        status='rejected', message='打不开同步数据', source_access_denied=True))
    monkeypatch.setattr(Messagebox, 'show_question', guide)
    monkeypatch.setattr(webbrowser, 'open', browser)

    ToolBar._on_desktop_sync(bar)
    drain(toolbar)

    guide.assert_called_once()
    assert guide.call_args.kwargs['title'] == '打不开同步数据'
    assert '请发布数据的同事' in guide.call_args.args[0]
    assert '同一个账号' in guide.call_args.args[0]
    browser.assert_called_once_with('https://drive.google.com/drive/shared-with-me')
    assert '确认能打开共享文件夹后' in bar._header_data_var.set.call_args.args[0]


def test_toolbar_starts_drive_and_continues_without_opening_prompt(toolbar, tmp_path, monkeypatch):
    from unittest.mock import Mock
    from ttkbootstrap.dialogs import Messagebox
    from gui.toolbar import ToolBar

    bar, _ = toolbar
    path = source(tmp_path / '启动后可用')
    start = Mock(return_value=True)
    locate = Mock(side_effect=[None, path])
    apply = Mock(return_value={'status': 'applied', 'message': '同步成功'})
    guide = Mock()
    monkeypatch.setattr(sync_client, 'start_google_drive', start)
    monkeypatch.setattr(sync_client, 'locate_sync_source', locate)
    monkeypatch.setattr(sync_client, 'apply_sync_source', apply)
    monkeypatch.setattr(Messagebox, 'show_question', guide)

    ToolBar._on_desktop_sync(bar)
    drain(toolbar)

    start.assert_called_once()
    assert locate.call_count == 2
    apply.assert_called_once()
    assert apply.call_args.args == (bar.store, path)
    guide.assert_not_called()


@pytest.mark.parametrize('slow', ['database', 'drive'])
def test_toolbar_locator_io_keeps_tk_responsive(toolbar, tmp_path, monkeypatch, slow):
    import sqlite3
    import threading
    import time
    from gui.toolbar import ToolBar

    bar, root = toolbar
    expected = source(tmp_path / RELATIVE)
    entered = threading.Event()
    released = threading.Event()
    worker_threads = []
    main_thread = threading.get_ident()
    original_rows, original_execute = bar.store.rows, bar.store.execute

    def rows(*args, **kwargs):
        worker_threads.append(threading.get_ident())
        entered.set()
        return original_rows(*args, **kwargs)

    def execute(*args, **kwargs):
        worker_threads.append(threading.get_ident())
        return original_execute(*args, **kwargs)

    monkeypatch.setattr(bar.store, 'rows', rows)
    monkeypatch.setattr(bar.store, 'execute', execute)

    def roots():
        worker_threads.append(threading.get_ident())
        if slow == 'drive':
            entered.set()
            time.sleep(.7)
            released.set()
        return [tmp_path]

    monkeypatch.setattr(sync_client, '_sync_search_roots', roots)
    applied = []

    def apply(store, path, *, progress, cancelled):
        worker_threads.append(threading.get_ident())
        applied.append(path)
        return {'status': 'applied', 'message': '同步完成'}

    monkeypatch.setattr(sync_client, 'apply_sync_source', apply)
    locker = None
    if slow == 'database':
        locked = threading.Event()

        def lock():
            with sqlite3.connect(bar.store.path) as db:
                db.execute('BEGIN EXCLUSIVE')
                locked.set()
                time.sleep(.7)
                db.rollback()
            released.set()

        locker = threading.Thread(target=lock)
        locker.start()
        assert locked.wait(1)

    started = time.monotonic()
    ToolBar._on_desktop_sync(bar)
    elapsed = time.monotonic() - started
    assert elapsed < .2, elapsed
    assert bar._desktop_sync_running
    assert entered.wait(.2)
    # Repeated clicks must not launch another locator while this one is blocked.
    ToolBar._on_desktop_sync(bar)
    heartbeats = []
    root.after(20, lambda: heartbeats.append((time.monotonic(), released.is_set())))
    drain(toolbar)
    if locker:
        locker.join(1)
    assert heartbeats and heartbeats[0][1] is False
    assert heartbeats[0][0] - started < .3
    assert released.is_set()
    assert applied == [expected.resolve()]
    assert all(thread != main_thread for thread in worker_threads)
    assert original_rows("SELECT value FROM meta WHERE key='sync_dir'") == [{'value': str(expected.resolve())}]
    bar._on_job_finished.assert_called_once_with('同步', 'completed', {'status': 'applied', 'message': '同步完成'})
    bar._header_data_var.set.assert_called_with('同步完成')


@pytest.mark.parametrize('stage', ['locate', 'remember', 'apply', 'failure-message', 'thread-start'])
def test_toolbar_sync_failures_restore_button(toolbar, monkeypatch, stage):
    from unittest.mock import Mock
    from gui.toolbar import ToolBar
    import gui.toolbar as module

    bar, _ = toolbar
    if stage == 'thread-start':
        monkeypatch.setattr(module.threading, 'Thread', Mock(side_effect=RuntimeError('start')))
    elif stage in ('locate', 'failure-message'):
        monkeypatch.setattr(sync_client, 'locate_sync_source', Mock(side_effect=OSError('drive')))
    elif stage == 'remember':
        monkeypatch.setattr(bar.store, 'execute', Mock(side_effect=OSError('write')))
        # Exercise the real remembered-path persistence.
        saved = source(bar.store.root / 'saved')
        original_rows = bar.store.rows
        monkeypatch.setattr(bar.store, 'rows', lambda sql: [{'value': str(saved)}]
                            if "key='sync_dir'" in sql else original_rows(sql))
    else:
        monkeypatch.setattr(sync_client, 'locate_sync_source', Mock(return_value=bar.store.root))
        monkeypatch.setattr(sync_client, 'apply_sync_source', Mock(side_effect=OSError('apply')))
    if stage == 'failure-message':
        monkeypatch.setattr(bar.store, 'rows', Mock(side_effect=OSError('database')))
    ToolBar._on_desktop_sync(bar)
    drain(toolbar)
    message = bar._header_data_var.set.call_args.args[0]
    assert message.startswith('同步失败，已保留原有数据。')
    assert '重试' in message
    bar._on_job_finished.assert_called_once_with('同步', 'failed', {'status': 'rejected', 'message': message})


@pytest.mark.parametrize('outcome', ['applied', 'rejected', 'exception', 'closed'])
def test_sync_reserves_shared_service_until_worker_exits(toolbar, monkeypatch, outcome):
    import threading
    import time
    from unittest.mock import Mock
    from gui.toolbar import ToolBar

    bar, root = toolbar
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(sync_client, 'locate_sync_source', lambda _: bar.store.root)

    def apply(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        if outcome == 'exception':
            raise OSError('injected')
        return dict(status='rejected' if outcome == 'rejected' else 'applied', message='done', asof='2026-11-11')

    monkeypatch.setattr(sync_client, 'apply_sync_source', apply)
    ToolBar._on_desktop_sync(bar)
    assert entered.wait(2)
    try:
        bar.set_status = Mock()
        ToolBar._submit_job(bar, 'scan', '扫描策略', {})
        assert '正在同步' in bar.set_status.call_args.args[0]
        assert not bar.store.rows('SELECT * FROM jobs')
        with pytest.raises(ValueError):
            bar.service.reserve_code_update()
        if outcome == 'closed':
            # Destroying Tk removes timers; it must not release a live writer.
            for timer in root.tk.call('after', 'info'):
                root.after_cancel(timer)
            assert bar.service._code_update_reserved
    finally:
        release.set()
    deadline = time.monotonic() + 3
    while bar.service._code_update_reserved and time.monotonic() < deadline:
        time.sleep(.005)
    assert not bar.service._code_update_reserved
    if outcome != 'closed':
        drain(toolbar)
    bar.service.reserve_code_update()
    bar.service.release_code_update()


def test_desktop_sync_cannot_release_another_reservation(toolbar, monkeypatch):
    from unittest.mock import Mock
    from gui.toolbar import ToolBar
    bar, _ = toolbar
    locate = Mock()
    monkeypatch.setattr(sync_client, 'locate_sync_source', locate)
    bar.service.reserve_code_update()
    try:
        ToolBar._on_desktop_sync(bar)
        drain(toolbar)
        locate.assert_not_called()
        assert bar.service._code_update_reserved
    finally:
        bar.service.release_code_update()
