"""TickFlow price sync and integrity receipts."""
import json
import time
from datetime import datetime, timedelta, timezone

from .market import completed_date, select_board_codes
from .readiness import audit_scope, expected_day, save_directory
from .sources import coverage_state
from .store import dumps
from .sync import sync_stock
from .provider_guard import ProviderGuard, ProviderError, error_detail
from .sync_progress import sync_progress
from .tickflow_recovery import request_with_recovery


def _refresh_retirement_archive(service, job):
    from .provider_process import BaoStock

    service.check_stop(job)
    service.progress(job, 0, 1, 'TickFlow 缺股待核对，正在查询 BaoStock 证券档案')
    guard = ProviderGuard(service.store, 'baostock')
    guard.check()
    provider = BaoStock()
    provider.cancel_event = service.cancel_flags[job]
    provider.login_timeout = 5
    provider.basics_timeout = 15
    try:
        with provider:
            basics = provider.basics()
    except (ProviderError, TimeoutError) as exc:
        if getattr(exc, 'code', None) != 'LOCAL_BUSY':
            guard.failure(exc)
        raise ValueError(str(exc)) from exc
    service.check_stop(job)
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat(), basics


def sync_tickflow(service, job, spec):
    from .tickflow import TickFlow
    from .readiness import extend_exchange_calendar, filter_tickflow_directory
    from .sync import local_history
    start=spec['start']
    repair_scope = spec.get('repair_scope', 'history')
    if repair_scope not in ('scan', 'history'):
        raise ValueError('补拉范围必须为当前扫描或历史核对')
    end=min(spec.get('end') or completed_date(),completed_date())
    if start>end:
        raise ValueError('同步开始日期不能晚于已完成行情日期')
    extend_exchange_calendar(service.store,start,end,job,source='tickflow')
    end=expected_day(service.store,end,'tickflow')
    retirement_receipt = dict(confirmed={})
    provider=TickFlow(); provider.cancel_event=service.cancel_flags[job]
    with provider:
        if 'boards' in spec:
            if not spec['boards']:
                raise ValueError('请至少勾选一个板块')
            service.progress(job,0,1,'TickFlow 核对股票目录')
            from .premarket_resume import certified_scope
            if spec.get('resume_scope') and certified_scope(service.store,'tickflow',end):
                from .sources import directory_file
                import pandas as pd
                directory=pd.read_csv(directory_file(service.store,'tickflow'),dtype=str)
                report_scope_reused=True
            else:
                directory=provider.universe(end)
                report_scope_reused=False
            directory, retired, excluded, metadata = filter_tickflow_directory(
                service.store, directory, end, job, retirement_receipt=retirement_receipt)
            save_directory(service.store, directory, end, job, retired_codes=retired,
                           source='tickflow', metadata_codes=metadata, retirement_receipt=retirement_receipt,
                           refresh_archive=lambda: _refresh_retirement_archive(service, job))
            codes=select_board_codes(directory,spec['boards'])
        else:
            codes=list(dict.fromkeys(spec['codes']))
        repair = set(spec.get('repair_codes') or [])
        increments = set(spec.get('increment_codes') or [])
        if increments:
            if 'boards' not in spec or not increments.issubset(set(codes) | set(metadata)):
                raise ValueError('续做标的必须属于已核验的所选板块')
            codes = [c for c in codes if c in increments]
        selective = bool(repair and spec.get('repair_scope') == 'scan' and not spec.get('force'))
        from .repair_outcomes import before_repair, remember_repairs
        repair_before=before_repair(service.store,'tickflow',repair)
        if repair and ('boards' not in spec or not repair.issubset(set(codes))):
            raise ValueError('补拉标的必须属于已核验的所选板块')
        from .suspensions import announcement_evidence
        proven_halts = [c for c in codes if end in announcement_evidence(c, end, end)[0]]
        codes = [c for c in codes if c not in proven_halts and (not repair or c in repair)]
        report=dict(source='tickflow',requested=len(codes),success=0,errors=[],datasets=[],connections=1,
            end_requested=end,skipped=0,downloaded=0,updated=0,refreshed=0,suspended=0,boards=spec.get('boards',[]),
            excluded_retired=excluded if 'boards' in spec else [],
            excluded_by_metadata=metadata if 'boards' in spec else [], history_warnings=[],
            confirmed_halts=proven_halts, repair_codes=sorted(repair), processed=0,
            timings=dict(planned_batch_requests=0,planned_batch_seconds=0,stock_processing_seconds=0))
        report['scope_reused']=report_scope_reused if 'boards' in spec else False
        if 'boards' in spec:
            report['directory_retirement'] = retirement_receipt
        class RecoveringProvider:
            def fetch(self, code, a, b):
                cache = getattr(provider, 'cache', {})
                if (code,a,b) in cache or any(c == code and left <= a <= b <= right
                                              for c,left,right in cache):
                    return provider.fetch(code,a,b)  # Pure in-memory access, no extra guard query.
                return request_with_recovery(service, job, lambda:provider.fetch(code,a,b),
                                             spec.get('transport_retry_budget'), report)
        recovering = RecoveringProvider()
        last_checkpoint = [0.0]
        def checkpoint(force=False):
            stamp = time.monotonic()
            if force or stamp - last_checkpoint[0] >= 1:
                service.store.execute('UPDATE jobs SET result=? WHERE id=?', (dumps(report), job))
                last_checkpoint[0] = stamp
        groups={}
        for code in codes:
            service.check_stop(job)
            states=coverage_state(service.store,code,'tickflow')
            try:
                if states:
                    state=states[0]
                elif code in repair:
                    # Repair can recover a PR27 snapshot without loading its
                    # possibly missing/corrupt file during request planning.
                    rows=service.store.rows("SELECT * FROM datasets WHERE source='tickflow' AND code=? "
                        "AND adjustment='前复权' AND timeframe='daily' "
                        "ORDER BY end DESC,created DESC,rowid DESC LIMIT 1",(code,))
                    state=dict(dataset_id=rows[0]['id'],start=rows[0]['start'],end=rows[0]['end']) if rows else None
                else:
                    state=local_history(service.store,code,job,source='tickflow')[1]
            except (OSError,ValueError) as exc:
                report['errors'].append(dict(code=code,error=str(exc)))
                report['processed'] += 1
                continue  # One broken cache does not discard the other stocks.
            if state and not spec.get('force') and code not in repair and state['start']<=start and end<=state['end']:
                try:
                    did,outcome=sync_stock(service.store,lambda:provider,code,start,end,job,source='tickflow')
                    report[outcome]+=1; report['success']+=1; report['datasets'].append(did)
                except (OSError, ValueError) as exc:
                    report['errors'].append(dict(code=code,error=str(exc)))
                report['processed'] += 1
                if report['processed'] % 10 == 0:
                    service.progress(job,report['processed'],len(codes),sync_progress('tickflow','cached',code))
                    checkpoint()
                continue
            # First source switch takes a full same-source history, never a BaoStock tail.
            left=min(start,state['start']) if state else start
            right=max(end,state['end']) if state else end
            if state and not spec.get('force') and code not in repair and start>=state['start']:
                left=state['end']
            operation=('repair' if spec.get('force') or code in repair else
                       'history' if not state else 'tail' if left==state['end'] else 'prefix')
            if selective and state:
                # Only unknown holes within the active scan window plus any
                # missing tail; do not preload years of already saved history.
                from .sync import repair_intervals
                try:
                    old, _ = local_history(service.store,code,job,source='tickflow')
                except (OSError,ValueError):
                    # Explicit manual repair still has its original quarantine
                    # and exact-old-hash recovery path; auto repair excludes it.
                    groups.setdefault((left,right,'repair'),[]).append(code)
                    continue
                intervals = repair_intervals(service.store,code,old,state['start'],end,
                                             spec.get('scan_timeframe','daily'),'tickflow')
                if end > state['end']:
                    intervals.append((state['end'],end))
                if intervals:
                    # One batch prefetch/code. fetch() serves narrower anchored
                    # intervals from this bounded same-source range in memory.
                    a,b=min(i[0] for i in intervals),max(i[1] for i in intervals)
                    groups.setdefault((a,b,'repair'),[]).append(code)
                # A cached/confirmed issue may no longer require a request.
                if not intervals:
                    groups.setdefault((end,end,'cached'),[]).append(code)
            else:
                groups.setdefault((left,right,operation),[]).append(code)
        stopped=False
        for (left,right,operation),group in groups.items():
            for offset in range(0,len(group),100):
                service.check_stop(job)
                batch=group[offset:offset+100]
                service.progress(job,report['processed'],len(codes),
                                 sync_progress('tickflow',operation,f'{len(batch)}只',left,right))
                try:
                    if operation != 'cached':
                        def preload():
                            report['timings']['planned_batch_requests']+=1
                            stamp = time.monotonic()
                            try:
                                return provider.preload(batch,left,right)
                            finally:
                                report['timings']['planned_batch_seconds']+=round(time.monotonic()-stamp,3)
                        request_with_recovery(service, job, preload, spec.get('transport_retry_budget'), report)
                except (ProviderError,TimeoutError) as exc:
                    report['cooldown']=getattr(exc,'_provider_guard_state',None) or ProviderGuard(service.store,'tickflow').failure(exc)
                    report['stop_reason']=str(exc); stopped=True
                    report['errors'].extend(dict(code=code,**error_detail(exc,'tickflow')) for code in batch)
                    report['processed'] += len(batch)
                    break  # Recovery exhausted/refused: no additional request.
                save_started=time.monotonic()
                for code in batch:
                    service.check_stop(job)
                    try:
                        if code in repair:
                            from .tickflow_repair import restore_corrupt_snapshot
                            restore_corrupt_snapshot(service.store,provider,code,left,right,job)
                        def requesting(op,a,b):
                            service.progress(job,report['processed'],len(codes),sync_progress('tickflow',op,code,a,b))
                        did,outcome=sync_stock(service.store,lambda:recovering,code,start,end,job,
                                              spec.get('force',False) or (code in repair and not selective),source='tickflow',batch_writes=True,
                                              on_request=requesting,
                                              repair_timeframe=spec.get('scan_timeframe','daily') if selective else None)
                        report[outcome]+=1; report['success']+=1; report['datasets'].append(did)
                    except (ProviderError,TimeoutError) as exc:
                        state=getattr(exc,'_provider_guard_state',None) or ProviderGuard(service.store,'tickflow').failure(exc)
                        report['cooldown']=state; report['stop_reason']=str(exc); stopped=True
                        report['errors'].append(dict(code=code,**error_detail(exc,'tickflow')))
                        report['processed'] += 1
                        break
                    except (ValueError,OSError) as exc:
                        report['errors'].append(dict(code=code,error=str(exc)))
                    report['processed'] += 1
                    # Keep the actual operation/range visible while saving,
                    # rather than replacing it with a generic target range.
                    checkpoint()
                # Includes any same-source full-history refresh triggered by a
                # changed overlap; do not mislabel all of this as pure disk IO.
                report['timings']['stock_processing_seconds']+=round(time.monotonic()-save_started,3)
                checkpoint(force=stopped)
                if stopped: break
            if stopped: break
    report['remaining']=max(0,len(codes)-report['processed'])
    checkpoint(force=True)
    remember_repairs(service.store,'tickflow',end,repair_before,report['datasets'])
    for did in report['datasets']:
        rows = service.store.rows('SELECT value FROM meta WHERE key=?', ('market_quality:'+did,))
        if rows:
            quality = json.loads(rows[0]['value'])
            if quality['missing_dates']:
                report['history_warnings'].append(dict(dataset=did, count=len(quality['missing_dates']),
                    first=quality['missing_dates'][0], last=quality['missing_dates'][-1]))
    if report['errors']:
        report.setdefault('stop_reason',report['errors'][0]['error'])
    if 'boards' in spec:
        audit=audit_scope(service.store,spec['boards'],end,source='tickflow')
        report['coverage']=audit
        from .tickflow_integrity import integrity_report
        report['integrity']=integrity_report(service.store,spec['boards'],end,report['errors'],
                                             timeframe=spec.get('scan_timeframe','daily'))
        report['scan_readiness']=report['integrity']['scan']
        report['scan_periods']=report['integrity']['periods']
        service.store.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                              ('tickflow_integrity',dumps(report['integrity'])))
        service.store.write_artifact(f'reports/{job}-tickflow-integrity.json',dumps(report['integrity']).encode(),job)
        scan_audit=report['scan_readiness']
        if not audit['complete'] or not scan_audit['complete']:
            report.setdefault('stop_reason','TickFlow 部分标的未就绪；可扫描已核验输入，排除项见回执')
            known={e['code'] for e in report['errors']}
            for g in audit['gaps']+scan_audit['gaps']:
                if g['code'] not in known:
                    report['errors'].append(g); known.add(g['code'])
        if repair:
            pending = ({g['code'] for g in report['integrity']['scan']['gaps']} if repair_scope == 'scan'
                       else set(report['integrity']['repair_codes']+report['integrity'].get('unchanged_repair_codes',[])))
            remaining=sorted(repair & pending)
            report['repair_scope']=repair_scope
            report['repair_remaining']=remaining
            report['repair_resolved']=sorted(repair - set(remaining))
            report['repair_history_pending']=sorted(repair & {g['code'] for g in report['integrity']['unknown_history']})
            if remaining:
                known={e['code'] for e in report['errors']}
                report['errors'].extend(dict(code=c,error='补拉后仍有未知缺口；已保留真实数据，需查公告或稍后再试')
                                        for c in remaining if c not in known)
                target='当前扫描' if repair_scope == 'scan' else '历史核对'
                report['stop_reason']=f'定向补拉后仍有 {len(remaining)} 只{target}未齐；没有自动再次请求'
    return report
