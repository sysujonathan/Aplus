"""Local preferences and persistent fuse checks for normal accelerated startup; no database writes."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import platform
import re
import sqlite3
import sys
import uuid

import numpy as np
import pandas as pd

from . import mtr_acceleration as mtr
from . import three_k_acceleration as three_k
from . import gap_family_acceleration as family
from .store import ROOT, digest, dumps, resolve_runtime_root
from .strategies import catalog

PROFILE_ENV = 'APLUS_ACCELERATION_PROFILE'
STRATEGIES = {
    'MTR': ('MTR_MASTER', 'APLUS_MTR_FAST_REJECT'),
    '3K': ('STRATEGY_3K', 'APLUS_THREE_K_FAST_REJECT'),
    'Gap Pinbar': ('STRATEGY_GAP_PINBAR', 'APLUS_GAP_PINBAR_FAST_REJECT'),
    'AWIL': ('STRATEGY_AWIL', 'APLUS_AWIL_FAST_REJECT'),
    'Structural Gap': ('STRATEGY_STRUCTURAL_GAP', 'APLUS_STRUCTURAL_GAP_FAST_REJECT'),
}


def profile_path():
    if os.environ.get(PROFILE_ENV):
        return Path(os.environ[PROFILE_ENV]).expanduser().resolve()
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    return base / 'Aplus' / 'acceleration.json'


def startup_binding():
    # Retained for schema-1 snapshots and diagnostics only.
    paths = ('workbench/acceleration_profile.py', 'launch_dashboard.py', 'app.py')
    return digest(dumps({name: digest((ROOT / name).read_bytes()) for name in paths}).encode())


def runtime_identity():
    return dict(system=platform.system(), python=platform.python_version(),
                numpy=np.__version__, pandas=pd.__version__,
                environment=str(Path(sys.prefix).resolve()).casefold())


class ReadOnlyState:
    """Only builtin specs and persisted fuse evidence are needed for mode checks."""
    def __init__(self, root=None):
        self.root = resolve_runtime_root(root)
        self.events = []

    def rows(self, sql, params=()):
        if sql == 'SELECT * FROM registry ORDER BY created':
            return []  # Do not execute research plugins to inspect five builtin modes.
        path = self.root / 'workbench.sqlite3'
        try:
            path.stat()
        except FileNotFoundError:
            return []
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.25)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            return [dict(row) for row in db.execute(sql, params)]

    def event(self, _job, action, _path='', **detail):
        self.events.append(dict(action=action, **detail))


def _controller(name, state, spec):
    if name == 'MTR':
        return mtr.MTRFastRejector(state, None, spec)
    if name == '3K':
        return three_k.ThreeKFastRejector(state, None, spec)
    return family.GapFamilyFastRejector(state, None, spec)


def bindings():
    return {name: (mtr.current_binding_id() if name == 'MTR' else
                   three_k.current_binding_id() if name == '3K' else
                   family.current_binding_id(strategy_id))
            for name, (strategy_id, _prefix) in STRATEGIES.items()}


def _read(path):
    if path.stat().st_size > 65536:
        raise ValueError('授权配置过大')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict) or value.get('schema') != 1:
        raise ValueError('授权配置格式不支持')
    return value


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.approval-' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            stream.write(dumps(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _probe_environment(entries):
    changes = {}
    for name, (_strategy_id, prefix) in STRATEGIES.items():
        entry = entries[name]
        changes.update({prefix + '_MODE': entry['mode'],
                        prefix + '_APPROVED_BINDING': entry['binding'],
                        prefix + '_CANARY_RATE': '0.05'})
    previous = {key: os.environ.get(key) for key in changes}
    try:
        os.environ.update(changes)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def effective_status(root=None, profile=None):
    state = ReadOnlyState(root)
    result = dict(profile=profile or {}, strategies={})
    try:
        specs = catalog(state)  # Includes the existing byte-for-byte frozen check.
        for name, (strategy_id, prefix) in STRATEGIES.items():
            before = len(state.events)
            fast = _controller(name, state, specs[strategy_id])
            events = state.events[before:]
            reason = events[-1].get('reason', '') if events else ''
            if not reason and (profile or {}).get('reasons', {}).get(name):
                reason = profile['reasons'][name]
            if not fast.active and not reason:
                reason = ('OFF 开关生效，执行原版' if (profile or {}).get('loaded')
                          else (profile or {}).get('reason') or 'OFF 开关生效，执行原版')
            result['strategies'][name] = dict(
                requested=os.environ.get(prefix + '_MODE', 'OFF'), effective=fast.mode,
                original_audit_rate=fast.rate, binding=fast.binding_id, reason=reason)
    except Exception as exc:
        # A locked/unreadable state or frozen-check failure is never reported as accelerated.
        reason = f'{type(exc).__name__}: {exc}'
        if profile is not None:
            for _, prefix in STRATEGIES.values():
                os.environ[prefix + '_MODE'] = 'OFF'
        for name in STRATEGIES:
            result['strategies'][name] = dict(effective='OFF', original_audit_rate=0.0, reason=reason)
    return result


def _preferences(path):
    try:
        path.stat()
    except FileNotFoundError:
        return None
    value = _read(path)
    if value.get('original_audit_rate') != .05:
        raise ValueError('稳定快速版要求保留 5% 原版抽查')
    if not isinstance(value.get('strategies'), dict):
        raise ValueError('缺少逐策略授权')
    if not isinstance(value.get('released_fuses', {}), dict):
        raise ValueError('熔断确认记录损坏')
    return value


def _fuse_snapshots(root):
    """Read both independent evidence channels once at startup, across bindings."""
    state = ReadOnlyState(root)
    evidence = {name: [] for name in STRATEGIES}
    prefixes = {prefix.removeprefix('APLUS_').lower() + ':fuse:': name
                for name, (_, prefix) in STRATEGIES.items()}
    for row in state.rows("SELECT key,value FROM meta WHERE key GLOB '*:fuse:*' ORDER BY key"):
        for prefix, name in prefixes.items():
            if row['key'].startswith(prefix):
                evidence[name].append(row)
    actions = {name + '快速拒绝熔断': name for name in STRATEGIES}
    for row in state.rows("SELECT seq,action,detail FROM events WHERE action IN (?,?,?,?,?) ORDER BY seq",
                          tuple(actions)):
        evidence[actions[row['action']]].append(row)
    return {name: digest(dumps([str(state.root), rows]).encode())
            for name, rows in evidence.items() if rows}


def approve(*, confirmed=False, path=None, root=None, release_fuses=False):
    if not confirmed:
        raise ValueError('需要明确人工授权；使用 approve --confirm')
    path = Path(path) if path else profile_path()
    value = _preferences(path) or {}
    snapshots = _fuse_snapshots(root)
    if not release_fuses and snapshots != value.get('released_fuses', {}):
        raise ValueError('未写入授权，历史熔断须排查后明确解除')
    entries = {name: dict(mode='ACCELERATED', binding=value) for name, value in bindings().items()}
    with _probe_environment(entries):
        status = effective_status(root)
    failed = {name: item['reason'] for name, item in status['strategies'].items()
              if item['effective'] != 'ACCELERATED'}
    if failed:
        raise ValueError('未写入授权，以下策略无法启用：' + dumps(failed))
    value.update(schema=1, released_fuses=snapshots, target='ACCELERATED', original_audit_rate=.05,
                 startup_binding=startup_binding(), runtime=runtime_identity(),
                 approved_at=datetime.now(timezone.utc).isoformat(), strategies=entries)
    _write(path, value)
    return value


def apply_profile(path=None, root=None):
    """Refresh in-memory bindings only. Startup never rewrites local preferences."""
    report = dict(loaded=False, reasons={})
    try:
        path = Path(path) if path else profile_path()
        report['path'] = str(path)
        value = _preferences(path)
        entries = value['strategies'] if value is not None else None
        released = (value or {}).get('released_fuses', {})
        snapshots = _fuse_snapshots(root)
        current = bindings()
        for name, (_, prefix) in STRATEGIES.items():
            mode = os.environ.get(prefix + '_MODE', 'ACCELERATED').strip().upper()
            entry = entries.get(name) if entries is not None else None
            if name in snapshots and released.get(name) != snapshots[name]:
                mode, reason = 'OFF', '历史熔断，执行原版，须人工解除'
            elif isinstance(entry, dict) and entry.get('mode') == 'OFF':
                mode, reason = 'OFF', '本机人工关闭 OFF，执行原版'
            elif entries is not None and (
                    not isinstance(entry, dict) or entry.get('mode') != 'ACCELERATED'
                    or not isinstance(entry.get('binding'), str)
                    or not re.fullmatch(r'[0-9a-fA-F]{64}', entry['binding'])):
                mode, reason = 'OFF', '逐策略配置损坏，执行原版'
            elif mode == 'OFF':
                reason = '环境变量人工关闭 OFF，执行原版'
            elif mode == 'ACCELERATED':
                reason = '默认启用加速'
                os.environ[prefix + '_APPROVED_BINDING'] = current[name]
                os.environ[prefix + '_CANARY_RATE'] = '0.05'
            else:
                reason = '显式维护模式'
            os.environ[prefix + '_MODE'] = mode
            report['reasons'][name] = reason
        report.update(loaded=value is not None, reason='按当前绑定核验，以逐策略实际模式为准')
    except Exception as exc:
        report.update(reason=f'授权配置未生效：{exc}', reasons={})
        for _, prefix in STRATEGIES.values():
            os.environ[prefix + '_MODE'] = 'OFF'
    return report


def set_off(name='all', path=None):
    path = Path(path) if path else profile_path()
    value = _preferences(path)
    if value is None:
        value = dict(schema=1, original_audit_rate=.05, strategies={
            key: dict(mode='ACCELERATED', binding=binding) for key, binding in bindings().items()})
    names = tuple(STRATEGIES) if name == 'all' else (name,)
    for selected in names:
        if selected not in STRATEGIES:
            raise ValueError('未知策略：' + selected)
        value.setdefault('strategies', {}).setdefault(selected, {})['mode'] = 'OFF'
    _write(path, value)


def configure_service(store):
    """Shared desktop/web startup entry; scanning and controllers remain unchanged."""
    from .service import Service
    profile = apply_profile(root=store.root)
    service = Service(store)
    service.acceleration_status = effective_status(store.root, profile)
    logging.getLogger(__name__).warning('稳定快速版实际模式：%s', dumps(service.acceleration_status))
    return service
