"""Daily coverage gate. Counts stocks, never mistakes processing for completeness."""
import json
import re
from io import BytesIO
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from .market import latest_datasets, select_board_codes, board_of
from .store import digest, dumps
from .sources import market_source, source_file, directory_file, directory_date, calendar_file, FALLBACK_SOURCES, SOURCES


def reusable_baostock_basics(store, directory, day):
    """Return the latest same-source archive only when it proves today's roster.

    BaoStock's dated directory is the current official membership/trading-status
    response.  The larger security archive mostly contains stable IPO, type and
    retirement facts.  Reuse is therefore safe only when those dated facts
    independently produce the exact same active A-share code set.  Any corrupt,
    stale or changed roster falls back to a fresh official archive request.
    """
    if directory.empty or 'code' not in directory or directory.code.duplicated().any():
        return None
    files = sorted((store.root/'directories').glob('*-basics.csv'))
    files = [path for path in files if path.name[:10] <= day]
    if not files:
        return None
    path = files[-1]
    try:
        basics = pd.read_csv(path, dtype=str, keep_default_na=False)
        required = {'code','ipoDate','outDate','type','status'}
        if not required.issubset(basics.columns) or basics.code.duplicated().any():
            return None
        basics = basics.fillna('').astype(str)
        stocks = basics[(basics.type == '1') & basics.code.map(board_of).notna()]
        for column in ('ipoDate','outDate'):
            values = stocks.loc[stocks[column] != '', column]
            if pd.to_datetime(values, format='%Y-%m-%d', errors='coerce').isna().any():
                return None
        eligible = stocks[(stocks.ipoDate != '') & (stocks.ipoDate <= day) &
                          ((stocks.outDate == '') | (stocks.outDate > day))]
        if set(eligible.code) != set(directory.code):
            return None
        basics.attrs['reused_from'] = path.relative_to(store.root).as_posix()
        return basics
    except (OSError, ValueError, KeyError):
        return None


def _confirmed_retirements(archive, old_ipos, missing, day):
    required = {'code', 'ipoDate', 'outDate', 'type', 'status'}
    if not required.issubset(archive.columns) or archive.code.duplicated().any():
        raise ValueError('新证券档案缺字段或有重复代码')
    candidates = archive[archive.code.isin(missing) & archive.type.eq('1') & archive.status.eq('0')]
    confirmed = {}
    for row in candidates.itertuples(index=False):
        try:
            ipo, retired = date.fromisoformat(row.ipoDate), date.fromisoformat(row.outDate)
        except (TypeError, ValueError):
            continue
        if (ipo.isoformat() == row.ipoDate and retired.isoformat() == row.outDate
                and row.ipoDate == old_ipos.get(row.code, row.ipoDate)
                and row.ipoDate <= row.outDate <= day):
            confirmed[row.code] = row.outDate
    return confirmed


_RETIREMENT_ARCHIVE_NAME = re.compile(
    r'(\d{4}-\d{2}-\d{2})(?:_(\d{8}T\d{12}Z))?-([0-9a-f]{64})-basics\.csv'
)


def _saved_tickflow_retirements(store, directory, day, local_evidence):
    # A code alone cannot distinguish a reissued security from its predecessor.
    if 'ipoDate' not in directory:
        return {}
    columns = ['code', 'ipoDate'] + (['outDate'] if 'outDate' in directory else [])
    identities = directory[columns].fillna('')
    identities = identities.loc[identities.ipoDate.ne('') & ~identities.code.duplicated(keep=False)]
    if identities.empty:
        return {}
    current = identities.set_index('code')
    ipos = current.ipoDate.to_dict()
    folder = source_file(store, 'retirement-archives', 'tickflow')
    cutoff = datetime.now(timezone(timedelta(hours=8))).date()
    candidates = {}
    conflicting = set()
    for path in sorted(folder.glob('*-basics.csv')):
        match = _RETIREMENT_ARCHIVE_NAME.fullmatch(path.name)
        if not match:
            continue
        archive_day, checked_at, checksum = match.groups()
        try:
            if date.fromisoformat(archive_day) > cutoff:
                continue
            verified_at = (datetime.strptime(checked_at, '%Y%m%dT%H%M%S%fZ')
                           .replace(tzinfo=timezone.utc).isoformat() if checked_at else archive_day)
            raw = path.read_bytes()
            if digest(raw) != checksum:
                continue
            archive = pd.read_csv(BytesIO(raw), dtype=str).fillna('')
            facts = _confirmed_retirements(archive, ipos, current.index, date.max.isoformat())
        except (OSError, ValueError):
            continue
        for code, effective in facts.items():
            if code in candidates and candidates[code]['out_date'] != effective:
                conflicting.add(code)
            candidates[code] = dict(archive_date=archive_day, verified_at=verified_at,
                                    evidence=path.relative_to(store.root).as_posix(),
                                    out_date=effective, source='BaoStock query_stock_basic', reused=True)
    if not candidates:
        return {}

    local_rows = None
    if local_evidence:
        try:
            local_rows = pd.read_csv(store.root / local_evidence['evidence'], dtype=str).fillna('')
            if not {'code', 'outDate'}.issubset(local_rows.columns) or local_rows.code.duplicated().any():
                return {}
            local_rows = local_rows.set_index('code')
        except (OSError, ValueError):
            return {}
    confirmed = {}
    for code, evidence in candidates.items():
        effective = evidence['out_date']
        if code in conflicting or effective > day or current.loc[code].get('outDate', '') not in ('', effective):
            continue
        if local_rows is not None and code in local_rows.index:
            local = local_rows.loc[code]
            if (local.get('ipoDate', '') not in ('', current.at[code, 'ipoDate'])
                    or local.outDate not in ('', effective)
                    or (local_evidence['archive_date'] >= evidence['archive_date']
                        and (local.outDate != effective or local.get('status', '0') != '0'))):
                continue
        confirmed[code] = evidence
    return confirmed


def _check_tickflow_retirements(store, old, removed, retired, missing, day, job, receipt, refresh_archive):
    archive_payload = None
    evidence = None
    local_evidence = receipt.get('archive')
    confirmed = receipt['confirmed']
    if local_evidence:
        for code in sorted(removed & retired):
            confirmed[code] = dict(local_evidence)
    if missing:
        reused = _saved_tickflow_retirements(store, old.loc[old.code.isin(missing)], day, local_evidence)
        confirmed.update(reused)
        missing = sorted(set(missing) - reused.keys())
    if missing and refresh_archive is not None:
        try:
            archive_day, archive = refresh_archive()
            receipt['checked_archive_date'] = archive_day
            receipt['checked_source'] = 'BaoStock query_stock_basic'
            verified_at = datetime.now(timezone.utc)
            old_ipos = old.set_index('code')['ipoDate'].dropna().to_dict() if 'ipoDate' in old else {}
            fresh = _confirmed_retirements(archive, old_ipos, missing, day)
            archive_payload = archive.to_csv(index=False).encode('utf-8-sig') if fresh else None
            if archive_payload is not None:
                stamp = verified_at.strftime('%Y%m%dT%H%M%S%fZ')
                name = f'retirement-archives/{archive_day}_{stamp}-{digest(archive_payload)}-basics.csv'
                evidence = source_file(store, name, 'tickflow').relative_to(store.root).as_posix()
            for code, effective in fresh.items():
                confirmed[code] = dict(archive_date=archive_day, verified_at=verified_at.isoformat(), evidence=evidence,
                                       out_date=effective, source='BaoStock query_stock_basic')
            missing = sorted(set(missing) - fresh.keys())
        except InterruptedError:
            raise
        except (OSError, ValueError) as exc:
            receipt['refresh_error'] = str(exc)
    if missing:
        archive_day = receipt.get('checked_archive_date') or '无'
        local_day = (local_evidence or {}).get('archive_date', '无')
        reason = receipt.get('refresh_error')
        detail = f'；档案查询失败：{reason}' if reason else ''
        store.event(job, '缺股待核对', missing=missing, local_archive_date=local_day,
                    checked_archive_date=archive_day, refresh_error=reason,
                    confirmed_codes=sorted(confirmed))
        raise ValueError(
            f'缺股待核对 {len(missing)} 只：' + '、'.join(missing[:8])
            + f'。本地档案日期 {local_day}，本次查询档案日期 {archive_day}{detail}。'
            + '未覆盖原目录。请稍后重试，或补入经核验的 BaoStock 证券档案后重试。'
        )
    if archive_payload is not None:
        store.write_artifact(evidence, archive_payload, job)
    if confirmed:
        receipt['status'] = '已确认退市'
        store.event(job, '已确认退市，保留历史与关注记录', date=day, evidence=confirmed)


def save_directory(store, directory, day, job=None, basics=None, retired_codes=None, source='baostock', *,
                   metadata_codes=(), retirement_receipt=None, refresh_archive=None):
    """Never silently reduce an established universe after a short provider reply."""
    if directory.empty or 'code' not in directory or directory.code.duplicated().any():
        raise ValueError('股票目录为空、缺代码或有重复，未覆盖原目录')
    retired = set(retired_codes or [])
    if basics is not None:
        required = {'code','ipoDate','outDate','type','status'}
        if not required.issubset(basics.columns) or basics.code.duplicated().any():
            raise ValueError('证券档案缺字段或重复，不能判断上市与退市')
        basics = basics.fillna('').astype(str)
        stocks = basics[(basics.type == '1') & basics.code.map(board_of).notna()]
        for column in ['ipoDate','outDate']:
            values = stocks.loc[stocks[column] != '',column]
            if pd.to_datetime(values,format='%Y-%m-%d',errors='coerce').isna().any():
                raise ValueError('证券档案日期无效，不能判断上市与退市')
        retired = set(stocks.loc[(stocks.outDate != '') & (stocks.outDate <= day), 'code'])
        eligible = stocks[(stocks.ipoDate != '') & (stocks.ipoDate <= day) &
                          ((stocks.outDate == '') | (stocks.outDate > day))]
        missing_active = sorted(set(eligible.code) - set(directory.code))
        unexplained = sorted(set(directory.code) - set(eligible.code))
        if missing_active or unexplained:
            raise ValueError(f'当日目录与证券档案不一致：应在市却缺少 {len(missing_active)} 只，状态待核对 {len(unexplained)} 只；'
                             + '、'.join((missing_active+unexplained)[:8]) + '。不会自动视为退市，请稍后重试')
        if not {'tradeStatus','code_name'}.issubset(directory.columns) or not directory.tradeStatus.astype(str).isin(['0','1']).all():
            raise ValueError('股票目录缺少名称或有效交易状态，拒绝猜测停牌')
    path = directory_file(store, source)
    if path.exists():
        old = pd.read_csv(path, dtype=str)
        removed = set(old.code) - set(directory.code)
        missing = sorted(removed - retired - set(metadata_codes))
        if retirement_receipt is not None:
            _check_tickflow_retirements(store, old, removed, retired, missing, day, job,
                                        retirement_receipt, refresh_archive)
            missing = []
        if (missing and source == 'baostock' and basics is not None and
                set(old.columns) == {'code','code_name','tradeStatus','ipoDate'} and
                old.tradeStatus.eq('unknown').all()):
            # PR27 stored TickFlow's public all-market catalog in this legacy
            # global path. It is not evidence of BaoStock's supported universe.
            # Do not compare membership across providers: the public catalog
            # also contains obsolete/never-listed identities, not only BJ.
            # The provider's own active basics were validated above; preserve
            # every legacy identity without labelling it retired or suspended.
            from .sources import isolate_tickflow_legacy
            isolate_tickflow_legacy(store)
            store.write_artifact(f'directories/{day}-legacy-public-catalog.csv',
                                 old.to_csv(index=False).encode('utf-8-sig'),job)
            store.event(job,'旧公共目录与BaoStock目录分离，未匹配身份保留待核对',
                        codes=missing, non_bj=[c for c in missing if not c.startswith('bj.')],
                        evidence=f'directories/{day}-basics.csv')
            missing=[]
        if missing:
            store.event(job, '股票目录缩减待核对', expected=len(old), received=len(directory), missing=missing)
            raise ValueError(f'股票目录原有 {len(old)} 只，本次返回 {len(directory)} 只，缺少 {len(missing)} 只：'
                             + '、'.join(missing[:8]) + '。未覆盖原目录；可能是接口不完整或退市变化，需核对，不能自动缩小扫描范围')
        if removed & retired and retirement_receipt is None:
            store.event(job,'确认退市，保留历史与关注记录',date=day,codes=sorted(removed & retired))
        added = set(directory.code) - set(old.code)
        if added:
            store.event(job,'新增上市股票',date=day,codes=sorted(added))
    if basics is not None:
        store.write_artifact(f'directories/{day}-basics.csv', basics.to_csv(index=False).encode('utf-8-sig'), job)
    for name in (f'directories/{day}.csv', 'universe.csv'):
        store.write_artifact(str(source_file(store, name, source).relative_to(store.root)),
                             directory.to_csv(index=False).encode('utf-8-sig'), job)
    key = 'universe_date:'+source if source in FALLBACK_SOURCES else 'universe_date'
    store.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, day))


def save_calendar(store, frame, start, end, job=None):
    days = frame[['calendar_date', 'is_trading_day']].copy()
    days['calendar_date'] = pd.to_datetime(days.calendar_date).dt.strftime('%Y-%m-%d')
    expected = set(pd.date_range(start, end).strftime('%Y-%m-%d'))
    if set(days.calendar_date) != expected or days.calendar_date.duplicated().any():
        raise ValueError('交易日历返回不完整，不能推断行情应有日期')
    flags = days.is_trading_day.astype(str)
    if not flags.isin(['0', '1']).all():
        raise ValueError('交易日历状态无法识别')
    payload = {'start': start, 'end': end,
               'trading_days': sorted(days.loc[flags == '1', 'calendar_date'].tolist())}
    store.write_artifact('trading_calendar.json', dumps(payload).encode(), job)
    return payload


def expected_day(store, asof, source='baostock'):
    try:
        calendar = json.loads(calendar_file(store, source).read_text(encoding='utf-8'))
        # A Friday calendar remains valid over a confirmed closed weekend.
        # Never clamp across an uncovered open/unknown day: that would hide
        # a genuinely stale calendar and silently scan old prices.
        if asof > calendar['end']:
            from datetime import date, timedelta
            from .exchange_calendar import is_trading_day
            cursor = date.fromisoformat(asof)
            last = date.fromisoformat(calendar['end'])
            while cursor > last and is_trading_day(cursor) is False:
                cursor -= timedelta(days=1)
            asof = cursor.isoformat()
        if not calendar['start'] <= asof <= calendar['end']:
            raise ValueError('交易日历尚未覆盖所选日期，请先同步市场数据')
        days = [d for d in calendar['trading_days'] if d <= asof]
        if not days:
            raise ValueError('所选日期之前没有可核验的交易日')
        return max(days)
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError('缺少有效交易日历，请先同步一次市场数据') from exc


def extend_exchange_calendar(store,start,end,job=None,source='baostock'):
    """Keep verified historical dates; extend only published exchange years."""
    if source == 'tickflow':
        from .tickflow_calendar import extend_calendar
        return extend_calendar(store, start, end, job)
    from datetime import date,timedelta
    from .exchange_calendar import is_trading_day, SCHEDULES
    path=calendar_file(store, source)
    old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    if old:
        if old['start']>start:
            raise ValueError('本地已核验交易日历缺少更早区间；不能从缺失 K 线推测休市')
        left=old['start']; days=set(old['trading_days'])
        cursor=date.fromisoformat(old['end'])+timedelta(days=1)
        if old['end']>=end:
            target=source_file(store, 'trading_calendar.json', source)
            if not target.exists():
                store.write_artifact(str(target.relative_to(store.root)),dumps(old).encode(),job)
            return old
    else:
        left=start; days=set(); cursor=date.fromisoformat(start)
    last=date.fromisoformat(end)
    while cursor<=last:
        if cursor.year not in SCHEDULES:
            raise ValueError(f'{cursor.year} 年缺少已核验历史交易日历；请将同步起始日期改为已收录年份（2024–2026）；如需该年历史，请在 BaoStock 可用时同步取得日历，或迁入覆盖该年的已核验 trading_calendar.json；不能把缺数据当休市')
        if is_trading_day(cursor):
            days.add(cursor.isoformat())
        cursor+=timedelta(days=1)
    payload=dict(start=left,end=end,trading_days=sorted(days),extension_source='交易所已公布休市安排')
    store.write_artifact(str(source_file(store,'trading_calendar.json',source).relative_to(store.root)),dumps(payload).encode(),job)
    return payload


def check_response_dates(store, frame, start, end):
    """Reject unexplained holes in returned history; do not invent suspension bars.

    Pre-first-return history is NOT certified: an IPO date is not inferred from
    absence. Legacy caches are not retroactively certified by this check.
    """
    path = store.root/'trading_calendar.json'
    if not path.exists():
        return  # Legacy/direct import callers have no provider calendar evidence.
    calendar = json.loads(path.read_text(encoding='utf-8'))
    if not calendar['start'] <= start <= end <= calendar['end']:
        raise ValueError('交易日历未覆盖本次请求，未推进同步进度')
    received = set(frame.attrs.get('returned_dates', frame.date.tolist() if not frame.empty else []))
    if not received:
        raise ValueError('接口未返回任何交易日记录，不能假定为停牌或同步成功')
    suspended = set(frame.attrs.get('suspended_dates', []))
    actual = set(frame.date) if not frame.empty else set()
    expected = {d for d in calendar['trading_days'] if max(start, min(received)) <= d <= end}
    missing = sorted(expected - actual - suspended)
    if missing:
        raise ValueError(f'行情区间缺少 {len(missing)} 个应有交易日（未获停牌证明）：'
                         + '、'.join(missing[:5]) + '；保留原快照，请重试')


def audit_scope(store, boards, asof, dataset_ids=None, source=None, timeframe=None, history_cache_only=False,
                verify_files=False, check_stop=None, progress=None, codes=None):
    """Cheap UI check; actual files still hash-validated before strategy execution.

    Current halts require this day's directory or explicit dated evidence.
    A period scan checks the same real 300-bar input and 125-bar minimum for
    all three sources. Unknown per-stock holes exclude only that stock.
    """
    source=source or market_source(store)
    report = {'expected': 0, 'ready': 0, 'suspended': 0, 'gaps': [], 'source':source,
              'eligible_ids': [], 'expected_day': None, 'boards': boards,
              'warnings': [], 'scope_valid': False}
    try:
        day = expected_day(store, asof, source)
        report['expected_day'] = day
        directory = pd.read_csv(directory_file(store, source), dtype=str)
        if 'code' not in directory:
            raise ValueError('股票目录缺少代码列，请重新获取目录')
        selected = select_board_codes(directory, boards)
        if codes is not None and not set(codes).issubset(selected):
            raise ValueError('局部核验标的不属于当前已核验范围')
        codes = selected if codes is None else [c for c in selected if c in set(codes)]
        report['expected'] = len(codes)
        directory_day = directory_date(store, source)
        if directory_day != day:
            raise ValueError(f'股票目录日期为 {directory_day or "未核验"}，应为 {day}；请同步该日期行情，避免遗漏新股或误判停牌')
        directory = directory.drop_duplicates('code').set_index('code')
        report['scope_valid'] = True
        pending_members=set()
        if source=='tencent':
            rows=store.rows('SELECT value FROM meta WHERE key=?',('tencent_directory_pending',))
            pending=json.loads(rows[0]['value']) if rows else {}
            if pending.get('day')==day:
                pending_members=set(pending.get('codes',[]))
        if source in SOURCES:
            from .history_quality import calendar_of, quality_for, scan_window_issue
            from .trading_status import refresh_status_index, halt_evidence
            refresh_status_index(store, verify_files=verify_files)
            calendar = calendar_of(store, source)
            if timeframe is not None and timeframe not in ('daily', 'weekly'):
                raise ValueError('日常扫描只支持日线或周线')
        required_day = day
        if source in SOURCES and timeframe == 'weekly':
            from datetime import date, timedelta
            current = date.fromisoformat(day)
            friday = (current-timedelta(days=(current.weekday()-4)%7)).isoformat()
            finished = [d for d in calendar['trading_days'] if d <= friday]
            if not finished:
                raise ValueError('所选日期之前没有已完成周线')
            required_day = max(finished)
        records = latest_datasets(store, source)
        if dataset_ids is not None:
            ids = set(dataset_ids)
            records = store.rows("SELECT * FROM datasets WHERE source=? AND timeframe='daily'",(source,))
            records = [r for r in records if r['id'] in ids]
        records = {r['code']: r for r in records if r['timeframe'] == 'daily'}
        qualities = None
        if source in SOURCES and timeframe is not None:
            # UI refresh must not open one SQLite connection per stock.
            keys = ['market_quality:'+r['id'] for r in records.values()]
            qualities = {}
            for offset in range(0,len(keys),500):
                chunk=keys[offset:offset+500]
                qualities.update((r['key'],r['value']) for r in store.rows(
                    'SELECT key,value FROM meta WHERE key IN ('+','.join('?' for _ in chunk)+')',chunk))
        for index, code in enumerate(codes):
            if check_stop:
                check_stop()
            if progress and index % 10 == 0:
                progress(index, len(codes), code)
            if code in pending_members:
                report['gaps'].append(dict(code=code,category='directory_pending',
                    error='本次公共目录未返回此身份；保留原范围，需核对目录，不自动认作退市或停牌'))
                continue
            if source in SOURCES:
                if day in halt_evidence(store, code, day, day)[0]:
                    report['suspended'] += 1
                    continue
            if 'tradeStatus' in directory.columns and directory.loc[code, 'tradeStatus'] == '0':
                report['suspended'] += 1
                continue
            r = records.get(code)
            reason = None
            issue = {}
            if r is None:
                reason = '本地缺少行情'
                issue['category'] = 'missing_dataset'
            elif not (store.root/r['path']).is_file():
                reason = '行情文件缺失'
                issue['category'] = 'invalid_file'
            elif r['end'] < required_day:
                reason = f"行情只到 {r['end']}，应到 {required_day}（不能自动假定停牌）"
                issue['category'] = 'stale_tail'
            elif r['start'] > day:
                reason = '所选日期尚无本地行情'
                issue['category'] = 'missing_dataset'
            if reason is None and source in SOURCES and verify_files:
                try:
                    from .market import verify_dataset
                    verify_dataset(store, r['id'], record=r)
                except (OSError, ValueError) as exc:
                    reason = str(exc)
                    issue['category'] = 'invalid_file'
            if reason is None and source in SOURCES and timeframe is not None:
                try:
                    quality = quality_for(store, r, day, calendar, cache_only=history_cache_only,prefetched=qualities)
                    issue = scan_window_issue(quality, timeframe) or {}
                    reason = issue.get('error')
                    if quality['missing_dates']:
                        report['warnings'].append(dict(code=code, dataset=r['id'],
                            history_gaps=len(quality['missing_dates']), input_start=quality['windows'][timeframe]['start'],
                            error='历史有未认证缺口；不等于停牌，历史研究仍须核对'))
                except (OSError, ValueError, KeyError) as exc:
                    reason = str(exc)
                    issue['category'] = 'quality_pending'
            if reason:
                report['gaps'].append(dict(code=code, error=reason,
                                          **{k:v for k,v in issue.items() if k != 'error'})
                                      if source in SOURCES else {'code': code, 'error': reason})
            else:
                report['ready'] += 1
                report['eligible_ids'].append(r['id'])
        if progress:
            progress(len(codes), len(codes), '')
    except InterruptedError:
        raise  # Cancellation is not a coverage gap; never continue the batch.
    except (OSError, ValueError, KeyError) as exc:
        report['scope_valid'] = False
        report['gaps'].append({'code': '范围核验', 'error': str(exc)})
    report['complete'] = not report['gaps'] and report['expected'] > 0
    # All three scan sources use one stock-level rule. Coverage-only legacy
    # callers still use strict completeness; invalid scopes always fail closed.
    report['scan_allowed'] = (report['scope_valid'] and (report['ready'] > 0 or report['complete'])) if (
        source in FALLBACK_SOURCES or timeframe is not None) else report['complete']
    return report


# After manual review, add normalized exchange-prefixed codes here to bypass
# metadata only. Dated retirement evidence still takes precedence.
DIRECTORY_METADATA_ALLOWLIST = frozenset()


def filter_tickflow_directory(store, directory, day, job=None, *, retirement_receipt=None):
    """Exclude dated retirements and, separately, names containing 退 or total_shares == 0.

    On 2026-11-12 this rule caught 137/265 zombie codes with zero active-stock
    false positives. 萃华退 (sz.002731) still traded in its delisting period
    and was correctly excluded from buy scans. Metadata is screening evidence,
    not proof of retirement. Missing metadata is allowed and no prices are read.
    """
    files = sorted((store.root/'directories').glob('*-basics.csv'))
    # A newer snapshot can confirm an earlier effective date. Keep Tencent's
    # archive selection unchanged and ignore future-dated local files.
    archive_cutoff = day
    if retirement_receipt is not None:
        archive_cutoff = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    files = [p for p in files if p.name[:10] <= archive_cutoff]
    retired = set()
    if files:
        basics = pd.read_csv(files[-1], dtype=str).fillna('')
        if not {'code', 'outDate', 'type'}.issubset(basics.columns) or basics.code.duplicated().any():
            raise ValueError('本地证券档案缺少退市证据字段或有重复代码')
        rows = basics[(basics.type == '1') & (basics.outDate != '')].copy()
        if pd.to_datetime(rows.outDate, format='%Y-%m-%d', errors='coerce').isna().any():
            raise ValueError('证券档案退市日期无效，未缩小目录')
        effective = rows.loc[rows.outDate <= day]
        if retirement_receipt is not None:
            if 'status' in effective:
                effective = effective.loc[effective.status.eq('0')]
            retirement_receipt['archive'] = dict(
                source='BaoStock query_stock_basic', archive_date=files[-1].name[:10],
                evidence=files[-1].relative_to(store.root).as_posix(),
            )
        retired = set(effective.code)
    excluded = sorted(set(directory.code) & retired) if retired else []
    if excluded:
        store.event(job, 'TickFlow 目录排除已确认退市证券', codes=excluded,
                    evidence=files[-1].relative_to(store.root).as_posix(), archive_date=files[-1].name[:10])
    saved = {}
    if retirement_receipt is not None:
        saved = _saved_tickflow_retirements(
            store, directory.loc[~directory.code.isin(retired)], day, retirement_receipt.get('archive'))
        retirement_receipt['confirmed'].update(saved)
    metadata = set()
    if 'code_name' in directory:
        metadata.update(directory.loc[directory.code_name.str.contains('退', regex=False, na=False), 'code'])
    if 'total_shares' in directory:
        zero_shares = pd.to_numeric(directory.total_shares, errors='coerce').eq(0)
        metadata.update(directory.loc[zero_shares, 'code'])
    metadata.difference_update(retired, saved, DIRECTORY_METADATA_ALLOWLIST)
    if excluded or saved or metadata:
        directory = directory.loc[~directory.code.isin(retired | saved.keys() | metadata)]
    return directory.reset_index(drop=True), retired, sorted(set(excluded) | saved.keys()), sorted(metadata)
