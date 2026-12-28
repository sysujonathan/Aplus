"""Chart-only early daily bars used to build complete week/month candles.

The existing scan snapshot and coverage remain untouched. Prefix artifacts are
immutable, source/adjustment-bound and overlap-checked; normal tail updates do
not re-fetch or rewrite them. A changed adjustment invalidates the prefix.
"""
from __future__ import annotations

import io
import json
from collections import defaultdict

import numpy as np
import pandas as pd

from .market import FIELDS, board_of, latest_datasets, load_dataset, validate_bars
from .provider_guard import ProviderError, ProviderGuard, error_detail
from .sources import ADJUSTMENTS, UPDATE_SOURCES, directory_file
from .store import digest, dumps

CHART_START = '2016-01-01'
KEY_PREFIX = 'weekly_chart_prefix:'
BATCH_SIZE = 20
MAX_STOCKS_PER_RUN = 20  # Bound each optional fill even for a cold full market.
CURSOR_PREFIX = 'weekly_chart_cursor:'


def _key(source, code):
    return KEY_PREFIX + source + ':' + code


def _record(store, source, code):
    rows = store.rows('SELECT value FROM meta WHERE key=?', (_key(source, code),))
    return json.loads(rows[0]['value']) if rows else None


def invalidate_prefix(store, source, code):
    """Only the normal factor-change/full-refresh path invalidates the pointer."""
    record = _record(store, source, code)
    if record and not record.get('stale'):
        record['stale'] = True
        store.execute('UPDATE meta SET value=? WHERE key=?',
                      (dumps(record), _key(source, code)))


def _read_prefix(store, record, base):
    if (record.get('stale') or record.get('source') != base['source']
            or record.get('code') != base['code']
            or record.get('adjustment') != base['adjustment']
            or record.get('requested_start') != CHART_START):
        raise ValueError('图表长历史版本或复权口径不匹配')
    sha = record['sha256']
    path = f"weekly_chart_history/{base['source']}/{base['code']}/{sha}.csv"
    if (len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha)
            or record['path'] != path):
        raise ValueError('图表长历史路径无效')
    raw = store.read_artifact(path)
    if digest(raw) != sha:
        raise ValueError('图表长历史校验失败')
    frame = validate_bars(pd.read_csv(io.BytesIO(raw)))
    if (frame.date.iloc[0] != record['first'] or frame.date.iloc[-1] != record['last']
            or frame.date.iloc[0] < CHART_START):
        raise ValueError('图表长历史日期不匹配')
    return frame


def _check_overlap(prefix, base):
    # The prefix includes real daily anchor bars so neither a different price
    # basis nor a truncated response can be spliced by date alone.
    anchor = base.iloc[:min(5, len(base))]
    shared = prefix.merge(anchor, on='date', suffixes=('_prefix', '_base'))
    if len(shared) != len(anchor):
        raise ValueError('图表长历史缺少衔接行情，未拼接')
    for column in FIELDS[1:]:
        if not np.allclose(shared[column+'_prefix'], shared[column+'_base'],
                           rtol=1e-9, atol=1e-8):
            raise ValueError('图表长历史复权衔接不一致，未拼接')


def _save_prefix(store, job, base_record, base, fetched, requested_end, listing=''):
    prefix = validate_bars(fetched)
    if prefix.date.iloc[0] < CHART_START or prefix.date.iloc[-1] > requested_end:
        raise ValueError('图表长历史日期超出请求范围')
    _check_overlap(prefix, base)
    # State records the actual first bar, not a fictional 2016 start for a
    # newly listed or suspended security. A late unknown prefix stays limited.
    target = max(CHART_START, listing) if listing else CHART_START
    limited = (pd.Timestamp(prefix.date.iloc[0]) - pd.Timestamp(target)).days > 31
    content = prefix.to_csv(index=False, float_format='%.12g', lineterminator='\n').encode('utf-8')
    sha = digest(content)
    source, code = base_record['source'], base_record['code']
    path = f'weekly_chart_history/{source}/{code}/{sha}.csv'
    record = dict(source=source, code=code, adjustment=base_record['adjustment'],
                  requested_start=CHART_START, first=prefix.date.iloc[0],
                  last=prefix.date.iloc[-1], anchor_start=base.date.iloc[0],
                  source_dataset=base_record['id'], sha256=sha, path=path,
                  limited=bool(limited), stale=False)
    with store.atomic_write():
        if (store.root / path).exists() and digest((store.root / path).read_bytes()) != sha:
            raise ValueError('已有图表长历史文件被修改，拒绝覆盖')
        store.write_artifact(path, content, job)
        store.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                      (_key(source, code), dumps(record)))
    return record


def _valid_pointer(store, prior, base):
    sha = prior.get('sha256', '')
    if not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha):
        return False
    path = f"weekly_chart_history/{base['source']}/{base['code']}/{sha}.csv"
    return prior.get('path') == path and (store.root / path).is_file()


def _listings(store, source):
    try:
        directory = pd.read_csv(directory_file(store, source), dtype=str).fillna('')
        if {'code', 'ipoDate'} <= set(directory):
            return dict(zip(directory.code, directory.ipoDate))
    except (OSError, ValueError):
        pass
    return {}


def backfill(service, job, spec, result, *, factory=None):
    """One resumable, bounded first fill after the ordinary price update.

    No calls for pre-existing complete / checked prefixes. The vendor uses its
    existing rate limits, one session, bounded TickFlow preloads, and guard.
    Failures are reported separately from scan qualifications.
    """
    store, source = service.store, spec['source']
    report = dict(requested=0, reused=0, saved=0, limited=0, attempted=0, remaining=0,
                  max_stocks=MAX_STOCKS_PER_RUN, errors=[], complete=True)
    if source not in UPDATE_SOURCES or spec.get('chart_history_start') != CHART_START:
        return report
    if result.get('cooldown') or result.get('remaining', 0) or result.get('network_failures'):
        report.update(complete=False, deferred='普通行情更新未完成或数据源冷却')
        return report
    records = [r for r in latest_datasets(store, source) if r['timeframe'] == 'daily'
               and r['adjustment'] == ADJUSTMENTS[source]
               and (board_of(r['code']) in spec['boards'] if 'boards' in spec
                    else r['code'] in spec.get('codes', []))]
    # One metadata lookup; never parse/repack all stocks on a routine evening.
    old = {}
    for row in store.rows('SELECT key,value FROM meta WHERE key LIKE ?', (KEY_PREFIX + source + ':%',)):
        try:
            old[row['key']] = json.loads(row['value'])
        except (ValueError, TypeError):
            continue
    pending = []
    report['requested'] = len(records)
    for base in records:
        service.check_stop(job)
        prior = old.get(_key(source, base['code']), {})
        if base['start'] <= CHART_START:
            report['reused'] += 1
        elif (not prior.get('stale') and prior.get('requested_start') == CHART_START
              and prior.get('adjustment') == base['adjustment']
              and prior.get('source') == source and prior.get('code') == base['code']
              and prior.get('anchor_start') == base['start']
              and _valid_pointer(store, prior, base)):
            report['reused'] += 1
            report['limited'] += int(bool(prior.get('limited')))
        else:
            pending.append(base)
    if not pending:
        report['complete'] = not report['limited']
        return report
    # At most MAX_STOCKS_PER_RUN provisional symbols per invocation.
    # A source-local rotating cursor prevents persistent bad anchors at the
    # head of the queue starving later symbols. Valid immutable pointers
    # remain the authority for completion; the cursor is only scheduling.
    cursor_rows = store.rows('SELECT value FROM meta WHERE key=?', (CURSOR_PREFIX + source,))
    cursor = cursor_rows[0]['value'] if cursor_rows else ''
    pending.sort(key=lambda r: (r['code'] <= cursor, r['code']))
    selected = pending[:MAX_STOCKS_PER_RUN]
    report['remaining'] = len(pending)
    listings = _listings(store, source)
    guard = ProviderGuard(store, source)
    if factory is None:
        if source == 'tickflow':
            from .tickflow import TickFlow as factory
        else:
            from .market import BaoStock as factory
    try:
        guard.check()
    except ValueError as exc:
        report.update(complete=False, deferred=str(exc))
        return report
    last_attempted = None
    try:
        provider = factory()
        provider.cancel_event = service.cancel_flags[job]
        with provider:
            for offset in range(0, len(selected), BATCH_SIZE):
                service.check_stop(job)
                groups = defaultdict(list)
                for base_record in selected[offset:offset+BATCH_SIZE]:
                    service.check_stop(job)
                    try:
                        base, _ = load_dataset(store, base_record['id'], job, record=base_record)
                        anchor_end = base.date.iloc[min(4, len(base)-1)]
                        groups[anchor_end].append((base_record, base))
                    except (OSError, ValueError) as exc:
                        last_attempted = base_record['code']
                        report['attempted'] += 1
                        report['errors'].append(dict(code=last_attempted, error=str(exc)))
                for anchor_end, group in groups.items():
                    service.check_stop(job)
                    if source == 'tickflow':
                        provider.preload([r['code'] for r, _ in group], CHART_START, anchor_end)
                    for base_record, base in group:
                        service.check_stop(job)
                        code = base_record['code']
                        last_attempted = code
                        report['attempted'] += 1
                        service.progress(job, report['reused']+report['saved']+len(report['errors']), len(records),
                                         f'补齐周/月线看图历史（不参与扫描） · {code}')
                        try:
                            fetched = provider.fetch(code, CHART_START, anchor_end)
                            service.check_stop(job)
                            saved = _save_prefix(store, job, base_record, base, fetched,
                                                 anchor_end, listings.get(code, ''))
                            report['saved'] += 1
                            report['limited'] += int(saved['limited'])
                        except (ProviderError, TimeoutError, InterruptedError):
                            raise
                        except (OSError, ValueError) as exc:
                            report['errors'].append(dict(code=code, error=str(exc)))
                # Every stock is already checkpointed. A cancelled run resumes
                # from saved pointers; never batch-commit the whole market.
    except InterruptedError:
        raise
    except (ProviderError, TimeoutError, OSError) as exc:
        if getattr(exc, 'code', None) != 'LOCAL_BUSY':
            report['cooldown'] = guard.failure(exc)
        report['errors'].append(error_detail(exc, source))
    except ValueError as exc:
        report['errors'].append(dict(error=str(exc)))
    finally:
        if last_attempted is not None:
            # Grouping by anchor date can change request order; if the batch
            # was fully visited advance past the actual chosen slice.
            cursor = selected[-1]['code'] if report['attempted'] == len(selected) else last_attempted
            store.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                          (CURSOR_PREFIX + source, cursor))
    report['remaining'] = len(pending) - report['saved']
    if len(pending) > len(selected):
        report.setdefault('deferred', f'单轮最多补齐 {MAX_STOCKS_PER_RUN} 只，未补齐的下轮续做')
    report['complete'] = (not report['errors'] and not report['limited']
                          and report['remaining'] == 0)
    return report


def extended_daily(store, record, cutoff):
    """Return chart-only full daily series, or None without an eligible prefix.

    The result is used exclusively to aggregate weekly/monthly display bars.
    It is never saved as a dataset or passed to a strategy.
    """
    if (record.get('source') not in UPDATE_SOURCES or record.get('adjustment') != ADJUSTMENTS[record['source']]
            or not record.get('id')):
        return None
    try:
        prior = _record(store, record['source'], record['code'])
        if not prior and (not record.get('start') or record['start'] > CHART_START):
            return None
        base, current = load_dataset(store, record['id'])
        if (current['timeframe'] != 'daily' or any(current[k] != record[k]
                for k in ('source','code','adjustment'))):
            return None
        if base.date.iloc[0] > CHART_START:
            if not prior:
                return None
            prefix = _read_prefix(store, prior, current)
            _check_overlap(prefix, base)
            base = pd.concat([prefix[prefix.date < base.date.iloc[0]], base], ignore_index=True)
        return base.loc[base.date <= cutoff].reset_index(drop=True)
    except (OSError, ValueError, KeyError, TypeError):
        return None
