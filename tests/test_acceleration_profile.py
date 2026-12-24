import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from workbench import acceleration_profile as profile
from workbench.store import Store
from workbench.strategies import catalog, prepare_indicators, verify_frozen
from tests.test_workbench import frame
from tests.test_gap_family_fast_reject import reject_frame


@pytest.fixture
def local_profile(tmp_path, monkeypatch, verified_acceleration_runtime):
    # Configuration activation changes process environment only; never inherit a
    # trader's real local authorization, and restore all keys after this test.
    monkeypatch.setattr(os, 'environ', dict(os.environ))
    for _strategy, prefix in profile.STRATEGIES.values():
        for suffix in ('_MODE', '_APPROVED_BINDING', '_CANARY_RATE'):
            os.environ.pop(prefix + suffix, None)
    path = tmp_path/'local-approval.json'
    os.environ[profile.PROFILE_ENV] = str(path)
    return path


def test_no_approval_is_manufactured_by_normal_startup(local_profile, tmp_path):
    report = profile.apply_profile()
    assert not report['loaded'] and not local_profile.exists()
    assert all(row['effective'] == 'ACCELERATED' and row['original_audit_rate'] == .05
               and '默认启用' in row['reason'] for row in
               profile.effective_status(tmp_path, report)['strategies'].values())
    with pytest.raises(ValueError, match='明确人工授权'):
        profile.approve(path=local_profile, root=tmp_path)
    assert not local_profile.exists()


def test_unreadable_profile_directory_falls_back_without_breaking_startup(
        local_profile, tmp_path, monkeypatch):
    original_stat = Path.stat
    def stat(path, *args, **kwargs):
        if path == local_profile:
            raise PermissionError('profile directory unavailable')
        return original_stat(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'stat', stat)
    report = profile.apply_profile()
    assert not report['loaded'] and 'profile directory unavailable' in report['reason']
    assert all(row['effective'] == 'OFF' for row in
               profile.effective_status(tmp_path, report)['strategies'].values())


def test_default_real_desktop_backend(local_profile, tmp_path):
    from launch_dashboard import build_backend
    original = verify_frozen()
    service, store = build_backend()
    assert service is not None
    try:
        rows = service.acceleration_status['strategies']
        assert len(rows) == 5
        assert all(row['effective'] == 'ACCELERATED' for row in rows.values())
        assert all(row['original_audit_rate'] == .05 for row in rows.values())
        assert all(sid != 'STRATEGY_GAP_H2' for sid, _ in profile.STRATEGIES.values())
        assert verify_frozen() == original
        assert not store.rows('SELECT * FROM observations')
        assert not store.rows('SELECT * FROM plans')
    finally:
        service.pool.shutdown()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows python.exe/pythonw.exe')
@pytest.mark.parametrize('python_name', ['python.exe', 'pythonw.exe'])
def test_clean_process_restart_reuses_file_without_five_environment_sets(
        local_profile, tmp_path, python_name):
    profile.approve(confirmed=True, root=tmp_path)
    environment = dict(os.environ)
    for _strategy, prefix in profile.STRATEGIES.values():
        for suffix in ('_MODE', '_APPROVED_BINDING', '_CANARY_RATE'):
            environment.pop(prefix + suffix, None)
    output = tmp_path/'started.json'
    script = (
        'import json,sys; from pathlib import Path; from launch_dashboard import build_backend; '
        's,db=build_backend(); assert s is not None; '
        'Path(sys.argv[1]).write_text(json.dumps(s.acceleration_status)); s.pool.shutdown()'
    )
    executable = Path(sys.executable).with_name(python_name)
    result = subprocess.run([str(executable), '-c', script, str(output)], cwd=profile.ROOT,
                            env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    status = json.loads(output.read_text())
    assert all(row['effective'] == 'ACCELERATED' for row in status['strategies'].values())


@pytest.mark.parametrize('expired_strategy', [*profile.STRATEGIES, None])
def test_desktop_restart_refreshes_stale_binding_or_rejects_damage(
        local_profile, tmp_path, expired_strategy):
    runtime = tmp_path/'desktop-runtime'
    profile.approve(confirmed=True, root=runtime)
    environment = dict(os.environ, A_WORKBENCH_HOME=str(runtime))
    for _strategy, prefix in profile.STRATEGIES.values():
        for suffix in ('_MODE', '_APPROVED_BINDING', '_CANARY_RATE'):
            environment.pop(prefix + suffix, None)
    script = '''
import json, sys
from pathlib import Path
from launch_dashboard import build_backend
from workbench.acceleration_profile import STRATEGIES
from workbench.mtr_acceleration import MTRFastRejector
from workbench.three_k_acceleration import ThreeKFastRejector
from workbench.gap_family_acceleration import GapFamilyFastRejector
from workbench.strategies import catalog

service, store = build_backend()
assert service is not None, 'Desktop backend did not start'
try:
    specs = catalog(store)
    actual = {}
    for name, (strategy_id, _prefix) in STRATEGIES.items():
        controller_type = (MTRFastRejector if name == 'MTR' else
                           ThreeKFastRejector if name == '3K' else GapFamilyFastRejector)
        controller = controller_type(store, None, specs[strategy_id])
        actual[name] = dict(effective=controller.mode, rate=controller.rate)
    Path(sys.argv[1]).write_text(json.dumps(dict(
        startup=service.acceleration_status, actual=actual)))
finally:
    service.pool.shutdown()
'''

    if sys.platform != 'win32':
        script = ("from workbench import acceleration_profile as p\n"
                  "for m in (p.mtr,p.three_k,p.family): "
                  "m._runtime=lambda: ('Windows','3.12','2.5.3','2.3.3')\n" + script)

    def restart(name):
        output = tmp_path/name
        result = subprocess.run(
            [str(Path(sys.executable).with_name('pythonw.exe')) if sys.platform == 'win32' else sys.executable, '-c', script, str(output)],
            cwd=profile.ROOT, env=environment, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert output.exists(), 'Desktop worker did not produce its actual-mode report'
        return json.loads(output.read_text())

    baseline = restart('before.json')
    assert all(row['effective'] == 'ACCELERATED' and row['rate'] == .05
               for row in baseline['actual'].values())
    assert all(row['effective'] == 'ACCELERATED'
               for row in baseline['startup']['strategies'].values())
    if expired_strategy is None:
        local_profile.write_text('{broken-authorization', encoding='utf-8')
    else:
        value = json.loads(local_profile.read_text(encoding='utf-8'))
        binding = value['strategies'][expired_strategy]['binding']
        # A stale but well-formed snapshot must be refreshed in memory.
        stale = ('1' if binding[0] != '1' else '2') + binding[1:]
        assert len(stale) == 64 and stale != binding and int(stale, 16) >= 0
        value['strategies'][expired_strategy]['binding'] = stale
        local_profile.write_text(json.dumps(value), encoding='utf-8')
    damaged = local_profile.read_bytes()
    restarted = restart('after.json')
    assert local_profile.read_bytes() == damaged  # No automatic repair/re-approval.
    rows = restarted['startup']['strategies']
    for name in profile.STRATEGIES:
        expected = 'OFF' if expired_strategy is None else 'ACCELERATED'
        assert rows[name]['effective'] == expected, (name, rows[name])
        assert restarted['actual'][name]['effective'] == expected
        if expected == 'ACCELERATED':
            assert rows[name]['original_audit_rate'] == restarted['actual'][name]['rate'] == .05
        else:
            assert '授权配置未生效' in rows[name]['reason']
    assert restarted['startup']['profile']['loaded'] is (expired_strategy is not None)


@pytest.mark.parametrize('mutation', ['json', 'audit_rate'])
def test_invalid_global_authorization_fails_closed(local_profile, tmp_path, mutation):
    profile.approve(confirmed=True, root=tmp_path)
    value = json.loads(local_profile.read_text(encoding='utf-8'))
    if mutation == 'json':
        local_profile.write_text('{bad', encoding='utf-8')
    else:
        key = 'original_audit_rate' if mutation == 'audit_rate' else mutation
        value[key] = 'changed'
        local_profile.write_text(json.dumps(value), encoding='utf-8')
    report = profile.apply_profile()
    assert not report['loaded'] and '未生效' in report['reason']
    assert all(row['effective'] == 'OFF' for row in
               profile.effective_status(tmp_path, report)['strategies'].values())


def test_one_stale_binding_and_one_off_do_not_disable_other_strategies(local_profile, tmp_path):
    profile.approve(confirmed=True, root=tmp_path)
    value = json.loads(local_profile.read_text(encoding='utf-8'))
    value['strategies']['3K']['binding'] = '0' * 64
    local_profile.write_text(json.dumps(value), encoding='utf-8')
    profile.set_off('AWIL')
    report = profile.apply_profile()
    rows = profile.effective_status(tmp_path, report)['strategies']
    assert rows['3K']['effective'] == 'ACCELERATED'
    assert rows['AWIL']['effective'] == 'OFF'
    assert 'OFF' in rows['AWIL']['reason']
    for name in ('MTR', 'Gap Pinbar', 'Structural Gap'):
        assert rows[name]['effective'] == 'ACCELERATED'


def test_explicit_environment_off_always_wins(local_profile, tmp_path):
    profile.approve(confirmed=True, root=tmp_path)
    os.environ['APLUS_MTR_FAST_REJECT_MODE'] = 'OFF'
    profile.apply_profile()
    rows = profile.effective_status(tmp_path)['strategies']
    assert rows['MTR']['effective'] == 'OFF'
    assert all(row['effective'] == 'ACCELERATED' for name, row in rows.items() if name != 'MTR')


@pytest.mark.parametrize('bad_entry', ['corrupt', {'mode': []}, {'mode': 'ACCELERATED', 'binding': 'z' * 64}])
def test_one_corrupt_entry_is_off_without_partially_loading_global_state(
        local_profile, tmp_path, bad_entry):
    profile.approve(confirmed=True, root=tmp_path)
    value = json.loads(local_profile.read_text(encoding='utf-8'))
    value['strategies']['AWIL'] = bad_entry
    local_profile.write_text(json.dumps(value), encoding='utf-8')
    report = profile.apply_profile()
    assert report['loaded']
    rows = profile.effective_status(tmp_path, report)['strategies']
    assert rows['AWIL']['effective'] == 'OFF'
    assert all(row['effective'] == 'ACCELERATED' for name, row in rows.items() if name != 'AWIL')


def test_unknown_environment_cannot_be_approved(local_profile, tmp_path, monkeypatch):
    monkeypatch.setattr(profile.mtr, '_runtime', lambda: ('Unknown', '0', '0', '0'))
    with pytest.raises(ValueError, match='未写入授权'):
        profile.approve(confirmed=True, root=tmp_path)
    assert not local_profile.exists()


def test_local_off_beats_inherited_accelerated_and_default_audit_is_kept(local_profile, tmp_path):
    profile.approve(confirmed=True, root=tmp_path)
    profile.set_off('MTR')
    os.environ['APLUS_MTR_FAST_REJECT_MODE'] = 'ACCELERATED'
    os.environ['APLUS_THREE_K_FAST_REJECT_CANARY_RATE'] = '0'
    report = profile.apply_profile()
    rows = profile.effective_status(tmp_path, report)['strategies']
    assert rows['MTR']['effective'] == 'OFF'
    assert rows['3K']['effective'] == 'ACCELERATED'
    assert rows['3K']['original_audit_rate'] == .05


@pytest.mark.parametrize('name', tuple(profile.STRATEGIES))
def test_five_percent_original_audit_and_independent_fuse(local_profile, tmp_path, frame, name, monkeypatch):
    store = Store(tmp_path/'isolated')
    profile.approve(confirmed=True, root=store.root)
    profile.apply_profile()
    spec_id, _prefix = profile.STRATEGIES[name]
    fast = profile._controller(name, store, catalog(store)[spec_id])
    assert fast.mode == 'ACCELERATED' and fast.rate == .05
    samples = [f'stock-{i}' for i in range(4096)]
    selected = [key for key in samples if fast._sampled(key)]
    assert .035 < len(selected) / len(samples) < .065
    original_key = selected[0]
    fast_key = next(key for key in samples if not fast._sampled(key))
    raw = reject_frame(frame)
    prepared = prepare_indicators(raw)
    calls = []
    fast.run(lambda: calls.append(True), raw, prepared, original_key)
    assert calls == [True]
    fast.run(lambda: pytest.fail('未抽中原版复核的安全拒绝样本不应调用原版'),
             raw, prepared, fast_key)
    fast.run(lambda: {'real': 'business-difference'}, raw, prepared, original_key)
    assert fast.fused and fast.mode == 'OFF'
    rows = profile.effective_status(store.root)['strategies']
    assert rows[name]['effective'] == 'OFF' and '熔断' in rows[name]['reason']
    assert all(row['effective'] == 'ACCELERATED' for key, row in rows.items() if key != name)
    assert store.rows('SELECT * FROM events WHERE action=?', (name + '快速拒绝熔断',))
    assert store.rows('SELECT * FROM meta WHERE key=?', (fast._fuse_key,))
    with pytest.raises(ValueError, match='熔断'):
        profile.approve(confirmed=True, root=store.root, release_fuses=True)
    module = profile.mtr if name == 'MTR' else profile.three_k if name == '3K' else profile.family
    original = module.current_binding_id
    def changed(*args):
        return 'a' * 64 if not args or args[0] == spec_id else original(*args)
    monkeypatch.setattr(module, 'current_binding_id', changed)
    before = local_profile.read_bytes()
    report = profile.apply_profile(root=store.root)
    row = profile.effective_status(store.root, report)['strategies'][name]
    assert row['effective'] == 'OFF' and '历史熔断' in row['reason']
    assert profile._controller(name, store, catalog(store)[spec_id]).mode == 'OFF'
    with pytest.raises(ValueError, match='历史熔断'):
        profile.approve(confirmed=True, root=store.root)
    assert local_profile.read_bytes() == before
    profile.approve(confirmed=True, root=store.root, release_fuses=True)
    os.environ.pop(_prefix + '_MODE')
    profile.apply_profile(root=store.root)
    assert profile._controller(name, store, catalog(store)[spec_id]).mode == 'ACCELERATED'
    assert store.rows('SELECT * FROM meta WHERE key=?', (fast._fuse_key,))
    assert not store.rows('SELECT * FROM observations')


def test_status_is_read_only_and_preserves_database_and_fuse(local_profile, tmp_path):
    store = Store(tmp_path/'isolated')
    profile.approve(confirmed=True, root=store.root)
    profile.apply_profile()
    before = store.path.read_bytes()
    result = profile.effective_status(store.root)
    assert all(row['effective'] == 'ACCELERATED' for row in result['strategies'].values())
    assert store.path.read_bytes() == before


def test_command_status_reports_real_modes_in_utf8(local_profile, tmp_path):
    profile.approve(confirmed=True, root=tmp_path)
    result = subprocess.run(
        [sys.executable, str(profile.ROOT/'tools/acceleration_settings.py'), 'status'],
        cwd=profile.ROOT, env=dict(os.environ), capture_output=True, encoding='utf-8', timeout=30,
    )
    if sys.platform != 'win32':
        assert result.returncode == 2 and result.stdout.count('"effective": "OFF"') == 5
        assert '未经绑定验证' in result.stdout
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count('"effective": "ACCELERATED"') == 5
    assert '本机配置' in result.stdout and 'GAP H2：保持原版' in result.stdout


def test_old_startup_and_runtime_snapshot_preserves_off(local_profile, tmp_path):
    value = profile.approve(confirmed=True, root=tmp_path)
    value.pop('released_fuses')
    value.update(startup_binding='0' * 64, runtime={'environment': 'old'})
    value['strategies']['MTR']['mode'] = 'OFF'
    local_profile.write_text(json.dumps(value))
    before = local_profile.read_bytes()
    rows = profile.effective_status(tmp_path, profile.apply_profile())['strategies']
    assert rows['MTR']['effective'] == 'OFF' and '人工关闭' in rows['MTR']['reason']
    assert all(row['effective'] == 'ACCELERATED' for n, row in rows.items() if n != 'MTR')
    assert before == local_profile.read_bytes()


@pytest.mark.parametrize('selected', ['MTR', 'all'])
def test_off_without_profile_and_explicit_restore(local_profile, tmp_path, selected):
    profile.set_off(selected)
    rows = profile.effective_status(tmp_path, profile.apply_profile())['strategies']
    for name, row in rows.items():
        if selected in ('all', name):
            assert row['effective'] == 'OFF' and '人工关闭' in row['reason']
        else:
            assert row['effective'] == 'ACCELERATED'
    profile.approve(confirmed=True, root=tmp_path)
    for _, prefix in profile.STRATEGIES.values():
        os.environ.pop(prefix + '_MODE')
    assert all(row['effective'] == 'ACCELERATED' for row in
               profile.effective_status(tmp_path, profile.apply_profile())['strategies'].values())


def test_frozen_failure_disables_requested_modes(local_profile, tmp_path, monkeypatch):
    def fail():
        raise ValueError('frozen mismatch')

    monkeypatch.setattr('workbench.strategies.verify_frozen', fail)
    service = profile.configure_service(Store(tmp_path))
    try:
        rows = service.acceleration_status['strategies']
        assert all(row['effective'] == 'OFF' and 'frozen mismatch' in row['reason']
                   for row in rows.values())
        assert all(os.environ[prefix + '_MODE'] == 'OFF'
                   for _, prefix in profile.STRATEGIES.values())
    finally:
        service.pool.shutdown()


def test_controller_source_change_refreshes_binding(local_profile, tmp_path, monkeypatch):
    old = profile.approve(confirmed=True, root=tmp_path)
    source = Path(profile.mtr.__file__)
    read = Path.read_bytes
    monkeypatch.setattr(Path, 'read_bytes', lambda path: read(path) + (
        b'\n# controller revision' if path == source else b''))
    rows = profile.effective_status(tmp_path, profile.apply_profile(root=tmp_path))['strategies']
    assert rows['MTR']['binding'] != old['strategies']['MTR']['binding']
    assert all(row['effective'] == 'ACCELERATED' and row['original_audit_rate'] == .05
               for row in rows.values())


@pytest.mark.parametrize('channel', ['meta', 'events'])
def test_old_fuse_without_profile_requires_release_and_new_evidence_reblocks(
        local_profile, tmp_path, channel):
    store = Store(tmp_path)
    old = '0' * 64
    if channel == 'meta':
        store.execute('INSERT INTO meta(key,value) VALUES(?,?)',
                      ('mtr_fast_reject:fuse:' + old, json.dumps({'binding': old})))
    else:
        store.event(None, 'MTR快速拒绝熔断', binding=old)

    def restart():
        for _, prefix in profile.STRATEGIES.values():
            os.environ.pop(prefix + '_MODE', None)
        report = profile.apply_profile(root=store.root)
        return profile.effective_status(store.root, report)['strategies']['MTR']

    assert '历史熔断' in restart()['reason']
    assert not local_profile.exists()
    profile.approve(confirmed=True, root=store.root, release_fuses=True)
    assert restart()['effective'] == 'ACCELERATED'
    store.event(None, 'MTR快速拒绝熔断', binding='1' * 64)
    assert '历史熔断' in restart()['reason']
