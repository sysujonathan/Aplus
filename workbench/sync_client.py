"""Apply shared server results, keeping desktop trading state untouched."""
from datetime import date
from errno import ENOSPC
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from zipfile import BadZipFile

from .snapshot import snapshot_digest
from .sources import calendar_file, directory_date, directory_file
from .store import digest, dumps, now
from .strategies import scan_engine_version
from .sync_source import DATASET_COLUMNS, OBSERVATION_COLUMNS, DIRECTORY, frozen_sha256

logger = logging.getLogger(__name__)


def _has_sync_pointer(root):
    return (root / 'latest.json').is_file() or (root / 'manifest.json').is_file()


def find_sync_source(root) -> Path | None:
    """Locate a direct source or the latest named child, without reading it."""
    if not root:
        return None
    try:
        root = Path(root)
        if _has_sync_pointer(root):
            return root
        return max(
            (child for child in root.iterdir()
             if child.is_dir() and _has_sync_pointer(child)),
            key=lambda child: child.name,
            default=None,
        )
    except (OSError, ValueError):
        return None


def _sync_search_roots():
    """Probe drive roots only; never traverse the filesystem."""
    if sys.platform != 'win32':
        return []
    roots = []
    for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
        root = Path(f'{letter}:\\')
        try:
            if root.is_dir():
                roots.append(root)
        except OSError:
            continue
    return roots


def _sync_candidates(roots):
    """Known layouts only, including the verified server-side backup parent."""
    for root in roots:
        for layer in ('', '我的云端硬盘', 'My Drive'):
            for parent in ('', 'CyberMe原件备份'):
                yield Path(root) / layer / parent / '02-交易原件' / 'Aplus桌面同步源'


def start_google_drive():
    """Start an installed Windows Drive client if it is not already running."""
    if sys.platform != 'win32':
        return False
    programs = 'Microsoft/Windows/Start Menu/Programs'
    for key in ('APPDATA', 'ProgramData'):
        folder = os.environ.get(key)
        if not folder:
            continue
        shortcut = Path(folder) / programs / 'Google Drive.lnk'
        if shortcut.is_file():
            break
    else:
        return False

    tasklist = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/tasklist.exe'
    try:
        running = subprocess.run(
            [str(tasklist), '/FI', 'IMAGENAME eq GoogleDriveFS.exe', '/FO', 'CSV', '/NH'],
            capture_output=True, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW, check=True,
        )
        if b'"googledrivefs.exe"' in running.stdout.lower():
            return False
        os.startfile(shortcut)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning('Could not start Google Drive for desktop: %s', exc)
        return False


def _windows_shortcut_target(shortcut):
    """Read a Windows shell link without executing its target or arguments."""
    if sys.platform != 'win32' or not shortcut.is_file():
        return None
    from workbench.windows_shell_link import read_target

    try:
        target = Path(os.path.expandvars(read_target(shortcut)))
        if target.is_absolute():
            return target
    except (OSError, ValueError) as exc:
        logger.warning('Could not read desktop synchronization shortcut %s: %s', shortcut, exc)
    return None


def remember_sync_source(store, source):
    source = source.resolve()
    store.execute(
        "INSERT INTO meta(key,value) VALUES('sync_dir',?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(source),))
    return source


def locate_sync_source(store, search_roots=None, *, remember=True) -> Path | None:
    """Prefer an explicit override, then memory, then known Drive locations."""
    if 'APLUS_SYNC_DIR' in os.environ:
        return find_sync_source(os.environ['APLUS_SYNC_DIR'])

    saved = store.rows("SELECT value FROM meta WHERE key='sync_dir'")
    if saved:
        source = find_sync_source(saved[0]['value'])
        if source is not None:
            return remember_sync_source(store, source) if remember else source.resolve()
    roots = _sync_search_roots() if search_roots is None else list(search_roots)
    candidates = list(_sync_candidates(roots))
    candidates.extend(Path(root) / layer / 'Aplus桌面同步源'
                      for root in roots for layer in ('我的云端硬盘', 'My Drive'))
    for candidate in candidates:
        try:
            if _has_sync_pointer(candidate):
                return remember_sync_source(store, candidate) if remember else candidate.resolve()
        except OSError:
            continue
    for candidate in candidates:
        try:
            target = _windows_shortcut_target(candidate.with_suffix('.lnk'))
            if target is not None and _has_sync_pointer(target):
                return remember_sync_source(store, target) if remember else target.resolve()
        except OSError:
            continue
    return None


def missing_sync_message(store, search_roots=None):
    """Explain discovery failure without changing locator precedence or layout."""
    if 'APLUS_SYNC_DIR' in os.environ:
        return ('指定的同步来源不可用：请检查 APLUS_SYNC_DIR，或清除该设置后重试；'
                '来源根目录必须有 manifest.json')
    saved = store.rows("SELECT value FROM meta WHERE key='sync_dir'")
    candidates = [Path(saved[0]['value'])] if saved else []
    roots = _sync_search_roots() if search_roots is None else search_roots
    candidates.extend(_sync_candidates(roots))
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return ('同步源为空或不完整：根目录缺少 manifest.json；'
                        '请等待 Google Drive 下载完成，仍缺少时请联系服务端重新发布')
        except OSError:
            continue
    return ('未找到同步源文件夹：请确认 Google Drive 已登录并同步了 '
            '02-交易原件/Aplus桌面同步源；镜像到其他位置时请设置 APLUS_SYNC_DIR')


def rejection_message(store, reason=None):
    rows = store.rows("SELECT value FROM meta WHERE key='sync_asof'")
    message = f"同步失败，仍为 {rows[0]['value']} 数据" if rows else '同步失败，已保留原有数据'
    reason = reason or '请检查 Google Drive 连接和磁盘空间后重试'
    return f'{message}。{reason}'


def sync_age_days(asof):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone(timedelta(hours=8))).date() - date.fromisoformat(asof)).days


class _AppliedEngineMismatch(ValueError):
    """The selected source still points at the version activated before upgrade."""


def _rejection_reason(exc):
    if isinstance(exc, _AppliedEngineMismatch):
        return '同步源仍是已保存的旧引擎版本。请等待发布方提供匹配当前引擎的新数据包后再同步。'
    if isinstance(exc, OSError) and exc.errno == ENOSPC:
        return '本地磁盘空间不足；释放空间后重试'
    if isinstance(exc, FileNotFoundError):
        return '同步源文件未下载齐；请将同步源设为“可离线使用”，等待 Drive 下载完成后重试'
    if isinstance(exc, PermissionError):
        return '电脑无法读写同步数据，请确认 Aplus 的数据文件夹可以正常读写后重试'
    if isinstance(exc, OSError):
        return '无法读取同步源；请检查 Google Drive 连接并等待下载完成后重试'
    detail = str(exc)
    if detail.startswith('version mismatch'):
        return '同步包与本机的策略或计算引擎版本不一致。请更新桌面程序后再点「同步」，仍失败请联系发布方核对版本'
    if detail.startswith(('同步源日期在未来', '本地同步源停在')):
        return detail
    if detail == 'stale or invalid asof':
        return '同步源日期无效或早于本地数据；请联系服务端发布最新同步源'
    return '同步数据不完整或有误，请稍后重试。若仍失败，请联系发布方重新发布'


def _sync_rejected(store, source_dir, exc):
    if isinstance(exc, PermissionError) and exc.filename:
        if Path(exc.filename).absolute().is_relative_to(source_dir.absolute()):
            return dict(status='rejected', source_access_denied=True, message=rejection_message(
                store, '打不开同步数据，请按提示检查 Google Drive 访问权限'))
    return dict(status='rejected', message=rejection_message(store, _rejection_reason(exc)))


def _validate_manifest(manifest):
    if manifest['kind'] != 'aplus-sync-source' or type(manifest['schema']) is not int or manifest['schema'] != 1 or manifest['sha256'] != snapshot_digest(manifest):
        raise ValueError('manifest identity/digest mismatch')
    _validate_manifest_compatibility(manifest)


def _validate_manifest_compatibility(manifest, *, already_applied=False):
    engine, frozen = scan_engine_version(), frozen_sha256()
    if manifest['engine'] != engine or manifest['frozen_sha256'] != frozen:
        error = _AppliedEngineMismatch if already_applied and manifest['frozen_sha256'] == frozen else ValueError
        raise error(f"version mismatch: source={manifest['engine']}/{manifest['frozen_sha256']}, local={engine}/{frozen}")
    if manifest['source'] != 'tickflow' or manifest['timeframe'] != 'daily':
        raise ValueError('unsupported source/timeframe')


def _source_lagging(asof):
    # Yesterday's close is normal before today's publication.
    return sync_age_days(asof) >= 2


def _sync_message(asof, applied, *, lagging=None):
    if lagging is None:
        lagging = _source_lagging(asof)
    if lagging:
        prefix = '已同步，' if applied else ''
        return (f'{prefix}本地同步源停在 {asof}，Drive 可能还没下载完。'
                '请等下载完成再点「同步」')
    return f'已同步到 {asof} 数据' if applied else f'已是最新（{asof}）'


def _validate_day(asof, saved):
    if date.fromisoformat(asof).isoformat() != asof or asof < saved.get('sync_asof', ''):
        raise ValueError('stale or invalid asof')
    age = sync_age_days(asof)
    if age < 0:
        raise ValueError('同步源日期在未来；请核对电脑日期及服务端快照日期')
    if age > 7:
        raise ValueError(f'本地同步源停在 {asof}，已过期 {age} 天。Drive 可能还没下载完，请等下载完成再点「同步」，仍未更新请联系发布方')


def _apply_legacy(store, source_dir, saved, report):
    try:
        report('读取旧格式清单（无 latest 或父版本）', force=True)
        manifest = json.loads((source_dir / 'manifest.json').read_text(encoding='utf-8'))
        _validate_manifest(manifest)
        asof = manifest['asof']
        _validate_day(asof, saved)
        if saved.get('sync_version'):
            raise ValueError('同步源缺少已启用的版本包入口')
        unchanged = asof == saved.get('sync_asof') and manifest['sha256'] == saved.get('sync_digest')
        datasets, observations = manifest['datasets'], manifest['observations']
        existing = {r['id']: r for r in store.rows('SELECT * FROM datasets')}
        ids = set()
        writes = []
        dataset_columns = set(DATASET_COLUMNS)
        valid_id = re.compile('[0-9a-f]{64}').fullmatch
        report(f'读取并校验旧格式行情 0/{len(datasets)}', force=True)
        for index, row in enumerate(datasets):
            report(f'读取并校验旧格式行情 {index}/{len(datasets)}')
            if row.keys() != dataset_columns or not valid_id(row['id']) or row['path'] != f"market/{row['id']}.csv" or row['source'] != 'tickflow':
                raise ValueError('invalid dataset row')
            if row['id'] in ids:
                raise ValueError('duplicate dataset')
            ids.add(row['id'])
            if row['id'] in existing:
                local = existing[row['id']]
                if local['path'] != row['path']:
                    raise ValueError('registered market path mismatch')
                try:
                    content = (store.root / local['path']).read_bytes()
                except OSError:
                    pass  # Recover from the validated source below.
                else:
                    if digest(content) != row['sha256']:
                        raise ValueError('existing market file modified externally')
                    continue
            content = (source_dir / row['path']).read_bytes()
            if digest(content) != row['sha256']:
                raise ValueError('market digest mismatch')
            target = store.root / row['path']
            if target.exists():
                if digest(target.read_bytes()) != row['sha256']:
                    raise ValueError('existing market file modified externally')
            else:
                writes.append((row['path'], content))
        report(f'校验旧格式候选与目录 · 行情 {len(datasets)}/{len(datasets)}', force=True)
        for row in observations:
            if set(row) != set(OBSERVATION_COLUMNS) or row['dataset_id'] not in ids:
                raise ValueError('invalid observation row')
            json.loads(row['payload'])
        for row in manifest['directories']:
            if row['path'] != DIRECTORY:
                raise ValueError('unsupported directory file')
            content = (source_dir / DIRECTORY).read_bytes()
            if digest(content) != row['sha256']:
                raise ValueError('directory digest mismatch')
            target = store.root / DIRECTORY
            if not target.exists() or target.read_bytes() != content:
                writes.append((DIRECTORY, content))
        if 'calendar' in manifest:
            row = manifest['calendar']
            relative = row['path']
            if relative not in ('trading_calendar.json', 'sources/tickflow/trading_calendar.json'):
                raise ValueError('unsupported calendar file')
            content = (source_dir / relative).read_bytes()
            if digest(content) != row['sha256']:
                raise ValueError('calendar digest mismatch')
            # Publish to TickFlow's effective calendar; preserve other sources.
            relative = 'sources/tickflow/trading_calendar.json'
            target = store.root / relative
            if not target.exists() or target.read_bytes() != content:
                writes.append((relative, content))
        if unchanged and not writes:
            return dict(status='up-to-date', message=_sync_message(asof, False), asof=asof, datasets_added=0, observations_added=0)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.warning('Synchronization rejected: %s', exc)
        return _sync_rejected(store, source_dir, exc)
    # Mutable inventories share the artifact/DB failure boundary.
    previous = {}
    for relative, _ in writes:
        if relative == DIRECTORY or relative.endswith('trading_calendar.json'):
            target = store.root / relative
            previous[relative] = target.read_bytes() if target.exists() else None
    try:
        report(f'写入本地文件 0/{len(writes)}', force=True)
        market_written = False
        for index, (relative, content) in enumerate(writes):
            report(f'写入本地文件 {index}/{len(writes)}')
            if relative.startswith('market/'):
                store.write_immutable_sync_file(relative, content)
                market_written = True
            else:
                store.write_artifact(relative, content)
        if market_written:
            store.flush_sync_directories(manifest['sha256'])
        report('登记旧格式行情与候选，激活本地版本', force=True)
        counts, removed = _commit(store, manifest, saved, check_cancel=lambda: report(None))
    except Exception as exc:
        for relative, content in previous.items():
            if content is None:
                (store.root / relative).unlink(missing_ok=True)
            else:
                store.write_artifact(relative, content)
        logger.exception('Synchronization failed; DB rolled back, unreferenced market artifacts may remain')
        if isinstance(exc, OSError) and exc.errno == ENOSPC:
            return dict(status='rejected', message=rejection_message(store, _rejection_reason(exc)))
        raise
    return dict(status='applied', message=_sync_message(asof, True), asof=asof, datasets_added=counts[0], observations_added=counts[1], observations_removed=removed)


def _commit(store, manifest, saved, inventory=None, *, check_cancel=None):
    asof = manifest['asof']
    datasets, observations = manifest['datasets'], manifest['observations']
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if check_cancel:
            check_cancel()
        current = db.execute("SELECT value FROM meta WHERE key='sync_digest'").fetchone()
        if (current['value'] if current else None) != saved.get('sync_digest'):
            raise ValueError('同步源激活前已应用版本变化，请重试')
        current_ids = {row['id'] for row in observations}
        tracked = db.execute("SELECT value FROM meta WHERE key='sync_observation_ids'").fetchone()
        tracked = json.loads(tracked['value']) if tracked else {}
        withdrawn = db.execute("SELECT value FROM meta WHERE key='sync_withdrawn_observation_ids'").fetchone()
        withdrawn = set(json.loads(withdrawn['value'])) if withdrawn else set()
        removed_ids = set(tracked['ids']) - current_ids if tracked.get('asof') == asof else set()
        removed = len(removed_ids)
        # Keep archives addressable by watchlists, plans and charts.
        # Retain withdrawals across revisions/days; reintroduced IDs reactivate.
        withdrawn = (withdrawn | removed_ids) - current_ids
        counts = []
        for table, columns, rows in [('datasets', DATASET_COLUMNS, datasets), ('observations', OBSERVATION_COLUMNS, observations)]:
            if inventory is not None:
                # An existing immutable ID must describe the same chart/observation.
                fields = set(columns) - {'created', 'job_id'}
                for offset in range(0, len(rows), 500):
                    batch = rows[offset:offset + 500]
                    incoming = {row['id']: row for row in batch}
                    placeholders = ','.join('?' for _ in incoming)
                    for old in db.execute(f'SELECT * FROM {table} WHERE id IN ({placeholders})', tuple(incoming)):
                        new = incoming[old['id']]
                        if any(old[key] != new[key] for key in fields):
                            raise ValueError('同步源与本地既有行情或候选记录冲突')
            counts.append(db.executemany(
                f"INSERT OR IGNORE INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                (tuple(row[k] for k in columns) for row in rows)).rowcount)
        metadata = dict(sync_asof=asof, sync_digest=manifest['sha256'], sync_applied_at=now(),
                        sync_coverage=dumps(manifest['coverage']), daily_market_source=manifest['source'],
                        sync_withdrawn_observation_ids=dumps(sorted(withdrawn)),
                        sync_observation_ids=dumps({'asof': asof, 'ids': sorted(current_ids)}))
        if inventory is not None:
            metadata.update(sync_version=manifest['sha256'], sync_inventory=dumps(inventory),
                            sync_universe_date=manifest['universe_date'])
        if 'universe_date' in manifest:
            metadata['universe_date:tickflow'] = manifest['universe_date']
        for key, value in metadata.items():
            db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, value))
        if check_cancel:
            check_cancel()
    return counts, removed


def apply_sync_source(store, source_dir, *, progress=None, cancelled=None):
    source_dir = Path(source_dir)
    saved = {r['key']: r['value'] for r in store.rows("SELECT * FROM meta WHERE key LIKE 'sync_%'")}
    started = time.monotonic()
    last_update = started - 1

    def report(message, force=False):
        nonlocal last_update
        if cancelled and cancelled():
            raise InterruptedError('桌面同步已取消')
        tick = time.monotonic()
        if message and progress and (force or tick - last_update >= 0.5):
            progress(f'{message} · {tick - started:.1f} 秒')
            last_update = tick

    report('检查同步源发布指针 latest.json', force=True)
    if not (source_dir / 'latest.json').is_file():
        return _apply_legacy(store, source_dir, saved, report)

    try:
        from .sync_activate import _inventory_path, prepare_activation
        report('读取 latest 并校验父版本链', force=True)
        manifest, inventory = prepare_activation(
            store, source_dir, saved, _validate_manifest_compatibility,
            lambda asof: _validate_day(asof, saved), report)
        asof = manifest['asof']
        version = manifest['sha256']
        directory = store.root / _inventory_path(version, DIRECTORY)
        calendar = store.root / _inventory_path(version, manifest['calendar']['path'])
        if not manifest['directories'] or manifest['universe_date'] != asof:
            raise ValueError('同步源目录缺失或目录日期与版本不一致')
        calendar_bytes = calendar.read_bytes()
        if digest(calendar_bytes) != manifest['calendar']['sha256']:
            raise ValueError('同步源交易日历 SHA 不一致')
        payload = json.loads(calendar_bytes)
        last_day = max(payload['trading_days'], default=None)
        if last_day != asof or not payload['start'] <= asof <= payload['end']:
            raise ValueError('同步源交易日历末日与版本不一致')
        counts, removed = [0, 0], 0
        if inventory is not None:
            store.flush_sync_directories(version)
            report('登记行情与候选，激活完整版本', force=True)
            counts, removed = _commit(store, manifest, saved, inventory, check_cancel=lambda: report(None))
        # The paths bind the effective inventory to the bytes verified above.
        # Checking the committed routing needs no directory or calendar scan.
        effective_calendar = calendar_file(store, 'tickflow')
        effective_last_day = last_day if effective_calendar == calendar and calendar.is_file() else None
        if (directory_date(store, 'tickflow') != asof
                or directory_file(store, 'tickflow') != directory
                or effective_last_day != asof or not directory.is_file()):
            raise ValueError('同步源激活后目录或交易日历与已应用版本不一致')
        lagging = _source_lagging(asof)
        message = _sync_message(asof, inventory is not None, lagging=lagging)
        lag_notice = message if lagging else None
        coverage = manifest['coverage']
        if manifest.get('complete') is not True:
            reasons = coverage.get('error_categories') or {}
            labels = dict(input_gap='历史缺口', missing_dataset='缺行情', stale_tail='尾日过期',
                          insufficient_bars='长度不足')
            detail = '、'.join(f'{labels.get(key, key)} {value}' for key, value in reasons.items())
            message += (f" · 部分扫描 {coverage.get('ready', '?')}/{coverage.get('expected', '?')}，"
                        f"停牌 {coverage.get('suspended', '?')}，排除 {coverage.get('excluded_count', '?')}")
            if detail:
                message += f'（{detail}）'
        message += f' · {time.monotonic() - started:.1f} 秒'
        return dict(status='applied' if inventory is not None else 'up-to-date', message=message, asof=asof,
                    version=version, lag_notice=lag_notice, datasets_added=counts[0], observations_added=counts[1], observations_removed=removed)
    except FileNotFoundError as exc:
        logger.warning('Versioned synchronization package unavailable: %s', exc)
        return dict(status='rejected', message=rejection_message(
            store, '同步数据还未下载完成，请稍后重试'))
    except InterruptedError:
        return dict(status='rejected', message=rejection_message(store, '同步已取消'))
    except sqlite3.Error as exc:
        logger.exception('Versioned sync transaction failed: %s', exc)
        return dict(status='rejected', message=rejection_message(
            store, '无法保存同步结果，请稍后重试'))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, BadZipFile) as exc:
        logger.warning('Versioned synchronization rejected: %s', exc)
        return _sync_rejected(store, source_dir, exc)
