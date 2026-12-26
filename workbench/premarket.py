"""Independent vendor downloads, bounded local scans and durable child receipts."""
import copy
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from .market import BOARDS, board_of, completed_date, latest_datasets
from .provider_guard import ProviderError, ProviderGuard, error_detail
from .sources import SOURCES, isolate_tickflow_legacy, require_update_source
from .store import dumps, now
from .premarket_store import PremarketStore
from .scan_receipt import persist_rebuilt_receipt


def validate_spec(spec):
    sources = spec.get('sources', [])
    if not sources or len(sources) != len(set(sources)) or any(s not in SOURCES for s in sources):
        raise ValueError('请至少选择一个有效数据源，不能重复')
    for source in sources:
        require_update_source(source)
    if not spec.get('boards') or any(b not in BOARDS for b in spec['boards']):
        raise ValueError('请选择有效板块')
    if not spec.get('strategies') or spec.get('timeframe') not in ('daily', 'weekly'):
        raise ValueError('请选择策略与日线／周线周期')


def run_premarket(service, job, spec):
    validate_spec(spec)
    submit_completed = completed_date()
    end = min(spec.get('end') or submit_completed, submit_completed)
    stop = service.cancel_flags[job]
    report = dict(sources={}, asof=end, complete=False, errors=[])
    notice_lock, scan_lock = threading.Lock(), threading.Lock()
    last_notice = [0.0]
    # Finish any legacy inventory migration before independent vendors write.
    isolate_tickflow_legacy(service.store)

    # Parent and child progress share the same short-connection coordinator.
    # Never wait for its artifact/DB lock while holding notice_lock.
    receipt_store = PremarketStore(service.store.root)
    receipt_store._files_lock = service.store._files_lock

    def notice(source, phase, done=None, total=None, message='', force=False):
        with notice_lock:
            item = report['sources'].setdefault(source, {})
            item.update(phase=phase, message=message)
            if done is not None: item['progress'] = done
            if total is not None: item['total'] = total
            stamp = time.monotonic()
            publish = force or stamp - last_notice[0] >= .5
            if publish: last_notice[0] = stamp
        if publish:
            with receipt_store.connect() as db:
                with notice_lock:
                    snapshot = copy.deepcopy(report)
                text = ' · '.join(f'{SOURCES[s]} {i["phase"]} {i.get("progress",0)}/{i.get("total",0)}'
                                  + ('（逐股回退）' if '整日回退逐股' in i.get('message','') else '')
                                  + (f'：{i.get("message", "")[:75]}' if i['phase'] in ('失败','等待续做') else '')
                                  for s, i in snapshot['sources'].items())
                done_sources = sum(i['phase'] in ('完成','部分完成','未完成','失败','已停止')
                                   for i in snapshot['sources'].values())
                db.execute('UPDATE jobs SET progress=?,total=?,message=?,result=? WHERE id=?',
                           (done_sources,len(spec['sources']),text,dumps(snapshot),job))

    # Separate Store caches per source; same durable database and file lock.
    stores = {}
    post_scan = {}  # Optional chart-only work; all candidate scans take priority.
    for source in spec['sources']:
        child_store = PremarketStore(service.store.root)
        child_store._files_lock = service.store._files_lock
        stores[source] = child_store
        notice(source, '等待', force=True)

    def work(source):
        proxy = copy.copy(service)
        proxy.store = stores[source]
        receipt = report['sources'][source]

        def stage(kind, stage_spec, phase, handler=None):
            child = uuid.uuid4().hex[:16]
            stage_spec = dict(stage_spec, premarket_parent=job)
            proxy.cancel_flags = {child: stop}
            last_progress = [0.0]
            pending_progress = [None]
            def progress(_job, done, total, msg):
                pending_progress[0] = (done, total, msg, child)
                stamp = time.monotonic()
                if stamp - last_progress[0] >= 1 or (total and done >= total):
                    proxy.store.execute('UPDATE jobs SET progress=?,total=?,message=? WHERE id=?', pending_progress[0])
                    last_progress[0] = stamp
                display_phase = ('等待续做' if phase == '更新' and '临时断网，等待' in msg else
                                 '核对缓存' if phase == '更新' and msg.startswith('核对已保存行情') else phase)
                notice(source, display_phase, done, total, msg)
            proxy.progress = progress
            proxy.store.execute('INSERT INTO jobs(id,kind,status,created,spec) VALUES(?,?,?,?,?)',
                                (child, kind, 'running', now(), dumps(stage_spec)))
            proxy.store.event(child, '一键盘前子任务', parent=job, source=source)
            with notice_lock:
                receipt[kind+'_job'] = child
                receipt.setdefault(kind+'_jobs', []).append(child)
            if kind == 'verify_status':
                # Silent maintenance does not call progress; publish the phase boundary.
                notice(source, phase, 0, 0, force=True)
            started = time.monotonic()
            metrics_before = proxy.store.metrics()
            try:
                proxy.check_stop(child)
                result = (handler(child, stage_spec) if handler else
                          getattr(proxy, '_'+kind)(child, stage_spec))
                status = 'partial' if result.get('errors') or result.get('complete') is False else 'completed'
                if stop.is_set(): status = 'cancelled'
                message = result.get('stop_reason', '完成')
            except InterruptedError as exc:
                result = persist_rebuilt_receipt(proxy.store, child) if kind == 'scan' else None
                result, status, message = result or {}, 'cancelled', str(exc)
            except Exception as exc:
                detail = error_detail(exc, source)
                if kind == 'sync' and isinstance(exc, (ProviderError, TimeoutError)):
                    detail['cooldown'] = getattr(exc, '_provider_guard_state', None) or ProviderGuard(proxy.store,source).failure(exc)
                result, status, message = {'errors':[detail]}, 'failed', str(exc)
                proxy.store.event(child,'一键盘前子任务异常',kind=kind,
                                  **detail,traceback=traceback.format_exc())
            finally:
                proxy.store.flush_reads()
                if pending_progress[0]:
                    proxy.store.execute('UPDATE jobs SET progress=?,total=?,message=? WHERE id=?', pending_progress[0])
            elapsed = time.monotonic() - started
            result['local_io'] = {key: round(value - metrics_before[key], 4)
                                  for key, value in proxy.store.metrics().items()}
            proxy.store.execute('UPDATE jobs SET status=?,finished=?,message=?,result=? WHERE id=?',
                                (status, now(), message, dumps(result), child))
            with notice_lock:
                summary = {k: result[k] for k in ('asof','success','signals','reused','calculated','stage_reused','daily_batch','batch_fallback_reason','skipped','note','stop_reason','local_io','transport_recovery','status_maintenance_summary','status_maintenance_pending','execution','parallel_decisions','chart_history') if k in result}
                if result.get('chart_history'):
                    chart = result['chart_history']
                    summary['chart_history'] = {k: chart[k] for k in ('requested','saved','reused','limited','complete','deferred','seconds') if k in chart}
                    summary['chart_history']['error_count'] = len(chart.get('errors', []))
                if result.get('resume'):
                    summary['resume'] = resume_summary(result['resume'])
                if kind == 'scan':
                    audits = result.get('coverage_by_timeframe', {}) or {'current': result.get('coverage', {})}
                    excluded = {g['code'] for a in audits.values() for g in a.get('gaps', [])}
                    summary['not_scanned_count'] = len(excluded)
                previous = receipt.get(kind+'_result')
                if previous is None:
                    receipt[kind+'_seconds'] = elapsed
                    receipt[kind+'_status'] = status
                    if result.get('errors'):
                        # Full diagnostics already live in the child receipt.
                        # Do not rewrite thousands of stock errors every .5s.
                        summary.update(error_count=len(result['errors']),
                                       errors=result['errors'][:3])
                else:
                    # A second bounded pass of the same stage (the target-day
                    # advance re-sync) merges into the first pass's receipt
                    # instead of overwriting it: numeric counts add up, the
                    # worse status wins, and a clean tail pass never erases
                    # the first pass's partial status or error evidence.
                    rank = {'completed': 0, 'partial': 1, 'failed': 2, 'cancelled': 3}
                    prior_status = receipt.get(kind+'_status', 'completed')
                    receipt[kind+'_status'] = (status if kind == 'scan' else
                        max((prior_status, status), key=lambda s: rank.get(s, 1)))
                    receipt[kind+'_seconds'] = receipt.get(kind+'_seconds', 0.0) + elapsed
                    for key in ('success', 'signals', 'reused', 'calculated', 'stage_reused', 'skipped'):
                        if (kind != 'scan' and isinstance(previous.get(key), (int, float))
                                and isinstance(summary.get(key), (int, float))):
                            summary[key] = previous[key] + summary[key]
                    if isinstance(previous.get('local_io'), dict) and isinstance(summary.get('local_io'), dict):
                        merged_io = dict(previous['local_io'])
                        for key, value in summary['local_io'].items():
                            merged_io[key] = round(merged_io.get(key, 0) + value, 4)
                        summary['local_io'] = merged_io
                    new_errors = list(result.get('errors') or [])
                    total_errors = previous.get('error_count', len(previous.get('errors', []))) + len(new_errors)
                    if kind == 'scan':
                        # Final full-scope scan owns current qualification and
                        # counts. Earlier partial evidence stays in its child.
                        total_errors = len(new_errors)
                    if total_errors:
                        summary.update(error_count=total_errors,
                                       errors=(new_errors if kind == 'scan' else
                                               list(previous.get('errors', [])) + new_errors)[:6])
                receipt[kind+'_result'] = summary
            return result, status, message

        target = end
        sync_spec = dict(source=source, boards=list(spec['boards']), start=spec['start'],
                         end=target, force=False, scan_timeframe=spec['timeframe'], resume=True,
                         full_history=spec.get('full_history', False),
                         chart_history_start=spec.get('chart_history_start'),
                         _defer_daily_status=spec['timeframe'] == 'daily')
        result, status, message = stage('sync', sync_spec, '更新')
        if status in ('failed','cancelled'):
            notice(source, '失败' if status=='failed' else '已停止', message=message, force=True)
            return
        # A full-market sync can run across the completed-date boundary
        # (19:00 Asia/Shanghai): the newest claimable trading day may advance
        # while this source downloads. The separate GUI entries re-resolve
        # completed_date() at every click, so a one-click run must do the
        # same before scanning; otherwise it silently scans the day that was
        # current at submit time. One bounded resume pass fetches only the
        # new tail (resume=True), then the scan targets the advanced day.
        now_completed = completed_date()
        advanced = min(spec.get('end') or now_completed, now_completed)
        if advanced > target:
            result, status, message = stage('sync', dict(sync_spec, end=advanced), '更新')
            if status in ('failed','cancelled'):
                notice(source, '失败' if status=='failed' else '已停止', message=message, force=True)
                return
            target = advanced
        sync_result = result
        with notice_lock:
            receipt['asof'] = target
        notice(source, '等待扫描', 0, 0, force=True)
        # A slow vendor never holds this lock while waiting on its network.
        with scan_lock:
            if stop.is_set():
                notice(source, '已停止', force=True)
                return
            ids = [r['id'] for r in latest_datasets(proxy.store,source)
                   if r['timeframe']=='daily' and board_of(r['code']) in spec['boards']]
            if (not sync_result.get('status_maintenance_pending')
                    or sync_result['scan_readiness'].get('eligible_ids')):
                result, status, message = stage('scan', dict(source=source, boards=list(spec['boards']),
                    datasets=ids, strategies=list(spec['strategies']), timeframes=[spec['timeframe']], asof=target), '扫描')
            else:
                # No qualified stock yet: do not start an empty/blocked scan.
                # The unchanged status/price closure must qualify input first.
                result = dict(datasets=[], coverage=sync_result['scan_readiness'])
                status, message = 'partial', '暂无合格行情，先核验缺日'
        if (sync_result.get('status_maintenance_pending') and status not in ('failed', 'cancelled')
                and not stop.is_set()):
            # Coverage is authoritative for scan receipts that do not repeat
            # the dataset list. A complete receipt must not trigger a second
            # scan merely because that optional top-level field is absent.
            scanned = set(result.get('datasets', result.get('coverage', {}).get('eligible_ids', [])))
            from .status_maintenance import maintain_daily_status
            def close_status(child, request):
                updated = maintain_daily_status(proxy, child, request, copy.deepcopy(sync_result))
                updated.pop('status_maintenance_pending', None)
                updated['complete'] = bool(updated.get('scan_readiness', {}).get('complete'))
                return updated
            maintained, maintenance_status, maintenance_message = stage(
                'verify_status', dict(sync_spec, end=target, _defer_daily_status=False),
                '核验缺日', handler=close_status)
            if maintenance_status in ('failed', 'cancelled'):
                notice(source, '已停止' if maintenance_status == 'cancelled' else '未完成',
                       message=maintenance_message, force=True)
                with notice_lock:
                    receipt['scan_status'] = maintenance_status
                return
            sync_result = maintained
            # Evidence can qualify an existing snapshot; positive trading
            # evidence can produce a repaired same-source snapshot. Only then
            # run the normal full qualification gate again; cache answers for
            # unchanged inputs are reused by the original Service.
            ready = set(maintained.get('scan_readiness', {}).get('eligible_ids', []))
            if (ready - scanned or
                    (maintained.get('scan_readiness', {}).get('complete')
                     and not result.get('coverage', {}).get('complete', True))):
                with scan_lock:
                    if stop.is_set():
                        notice(source, '已停止', force=True)
                        return
                    ids = [r['id'] for r in latest_datasets(proxy.store,source)
                           if r['timeframe']=='daily' and board_of(r['code']) in spec['boards']]
                    result, status, message = stage('scan', dict(source=source, boards=list(spec['boards']),
                        datasets=ids, strategies=list(spec['strategies']), timeframes=['daily'],
                        asof=target), '补扫')
        if (sync_spec.get('chart_history_start') and status in ('completed', 'partial')
                and receipt.get('scan_status') in ('completed', 'partial') and not stop.is_set()):
            with notice_lock:
                post_scan[source] = (proxy, dict(sync_spec, end=target), sync_result)
                receipt['chart_history_pending'] = True
        notice(source, '完成' if status=='completed' else '部分完成' if status=='partial' else '已停止' if status=='cancelled' else '未完成',
               message=message, force=True)

    with ThreadPoolExecutor(max_workers=len(spec['sources']), thread_name_prefix='premarket-source') as pool:
        futures = [pool.submit(work, s) for s in spec['sources']]
        for future in futures:
            future.result()

    def chart_work(source):
        proxy, request, sync_result = post_scan[source]
        receipt = report['sources'][source]
        proxy.cancel_flags = {job: stop}
        # Do not overwrite scan counts/status or duplicate a scan child.
        # As soon as a source's scan is done its terminal phase is already
        # published, so the UI can display the candidates during this work.
        proxy.progress = lambda *_: None
        try:
            if stop.is_set():
                raise InterruptedError('看图历史尚未启动')
            chart = proxy._chart_history(job, request, sync_result)
        except InterruptedError:
            chart = dict(complete=False, deferred='用户已停止，保存的周/月图历史下轮续做')
        except Exception as exc:
            chart = dict(complete=False, errors=[dict(error=str(exc))])
        try:
            proxy.store.flush_reads()
        except Exception as exc:
            chart['complete'] = False
            chart.setdefault('errors', []).append(dict(error=str(exc)))
        summary = {k: chart[k] for k in ('requested', 'saved', 'reused', 'limited',
                   'attempted', 'remaining', 'max_stocks', 'complete', 'deferred', 'seconds') if k in chart}
        summary['error_count'] = len(chart.get('errors', []))
        # Full diagnostics stay in an event; only bounded summary in parent.
        try:
            proxy.store.event(job, '盘前候选已生成；独立周/月图回填', source=source, chart_history=chart)
        except Exception:
            # Do not invalidate committed scans because auxiliary event
            # recording failed. Parent receipt still exposes the failure.
            summary['complete'] = False
            summary['deferred'] = '看图历史诊断未能写入，已提交候选不受影响'
            summary['error_count'] += 1
        with notice_lock:
            receipt['chart_history_pending'] = False
            receipt.setdefault('sync_result', {})['chart_history'] = summary
        notice(source, receipt['phase'], message=receipt['message'], force=True)

    # ALL sources, including post-maintenance rescans, are finished before
    # optional vendor connections are opened. Per-source caps apply only once
    # per parent, not once for every target-date/resume pass.
    if post_scan:
        with ThreadPoolExecutor(max_workers=len(post_scan), thread_name_prefix='premarket-chart-history') as pool:
            futures = [pool.submit(chart_work, s) for s in post_scan]
            for future in futures:
                future.result()
    targets = [i['asof'] for i in report['sources'].values() if i.get('asof')]
    if targets:
        report['asof'] = max(targets)
        # Divergence honesty: sources run in parallel, so a fast source may
        # legitimately have scanned the pre-boundary day while a slow one
        # crossed the boundary and scanned the new day. The top-level asof
        # (max) must not dress the lagging source up as current: mark it
        # partial with the reason instead of letting complete=True hide it.
        for item in report['sources'].values():
            if item.get('asof') and item['asof'] != report['asof']:
                item['asof_mismatch'] = True
                item['scan_status'] = 'partial'
                item['phase'] = '部分完成'
                item['message'] = (f"该源仅扫到 {item['asof']}，最新源已到 {report['asof']}，"
                                   '该源结果不完整')
    report['complete'] = all(i.get('scan_status') == 'completed' for i in report['sources'].values())
    report['errors'] = [dict(source=s, error=i.get('message','未完成')) for s,i in report['sources'].items()
                        if i.get('scan_status') != 'completed']
    return report


def resume_summary(resume):
    """Parent progress stays bounded; full lists live only in the child receipt."""
    result = {key: resume[key] for key in ('reused', 'scope_reused', 'ordinary_increment',
              'repair_attempted', 'waiting_for_cooldown') if key in resume}
    result.update(repair_count=len(resume.get('repair_codes', [])),
                  unchanged_count=len(resume.get('unchanged', [])))
    return result
