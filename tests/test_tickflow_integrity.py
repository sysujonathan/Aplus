import json
import os

import pandas as pd
import pytest

from tests.test_workbench import store, wait_for
from tests.test_tickflow_scan_readiness import bars, scope, snapshot
from workbench.readiness import save_directory, audit_scope, extend_exchange_calendar
from workbench.sources import source_file, directory_file, directory_date, coverage_state, set_market_source
from workbench.tickflow_integrity import integrity_report
from workbench.provider_guard import ProviderError, ProviderGuard
from workbench.service import Service
from workbench.market import load_dataset, save_dataset
from workbench.suspensions import announcement_evidence
from workbench.history_quality import quality_for


def test_source_directories_and_calendars_are_independent_and_legacy_only_read(store):
    data=bars(); first,last=scope(store,data,['sh.600000'])
    save_directory(store,pd.DataFrame(dict(code=['sh.600000'],tradeStatus=['1'])),last)
    original=(store.root/'universe.csv').read_bytes()
    calendar=(store.root/'trading_calendar.json').read_bytes()
    save_directory(store,pd.DataFrame(dict(code=['sz.000001'],tradeStatus=['unknown'])),last,source='tickflow')
    extend_exchange_calendar(store,first,last,source='tickflow')
    assert (store.root/'universe.csv').read_bytes()==original
    assert (store.root/'trading_calendar.json').read_bytes()==calendar
    assert directory_file(store,'tickflow')==source_file(store,'universe.csv','tickflow')
    assert directory_date(store,'tickflow')==last
    save_directory(store,pd.DataFrame(dict(code=['sh.600000'],tradeStatus=['1'])),last)
    assert 'sz.000001' in directory_file(store,'tickflow').read_text(encoding='utf-8-sig')
    assert 'sh.600000' in directory_file(store,'baostock').read_text(encoding='utf-8-sig')
    store.execute("UPDATE meta SET value='2000-01-01' WHERE key='universe_date'")
    assert directory_date(store,'tickflow')==last


def test_baostock_directory_is_never_used_as_tickflow_directory(store):
    data=bars(); _,last=scope(store,data,['sh.600000'])
    save_directory(store,pd.DataFrame(dict(code=['sh.600000'],tradeStatus=['1'])),last)
    assert not audit_scope(store,['沪深主板'],last,source='tickflow',timeframe='daily')['scope_valid']


def test_switch_preserves_legacy_tickflow_inventory_before_original_source_updates(store):
    data=bars(); first,last=scope(store,data,['sh.600000'])
    calendar=(store.root/'trading_calendar.json').read_bytes()
    set_market_source(store,'baostock')
    own=directory_file(store,'tickflow')
    assert own==source_file(store,'universe.csv','tickflow') and directory_date(store,'tickflow')==last
    save_directory(store,pd.DataFrame(dict(code=['sh.600000','sz.000001'],tradeStatus=['1','1'])),last)
    assert 'sz.000001' not in own.read_text(encoding='utf-8-sig')
    assert source_file(store,'trading_calendar.json','tickflow').read_bytes()==calendar


def test_integrity_classifies_historical_holes_without_turning_them_into_halts(store):
    data=bars(); first,last=scope(store,data,['sh.600000','sh.600001','sh.600002'])
    snapshot(store,'sh.600000',data.drop(index=10),first,last)
    snapshot(store,'sh.600001',data.drop(index=200),first,last)
    report=integrity_report(store,['沪深主板'],last)
    assert report['scan']['ready']==1
    assert set(report['repair_codes'])=={'sh.600000','sh.600001','sh.600002'}
    assert set(report['scan_repair_codes'])=={'sh.600001','sh.600002'}
    assert len(report['evidence_pending'])==2 and not report['confirmed_history']


def test_new_listing_too_short_is_not_a_repair_queue(store):
    data=bars(100); first,last=scope(store,data,['sh.600000'])
    snapshot(store,'sh.600000',data,first,last)
    assert integrity_report(store,['沪深主板'],last)['repair_codes']==[]


def test_confirmed_no_resumption_halt_not_repaired_or_scanned(store):
    data=bars(); first,last=scope(store,data,['sh.601198'])
    # Explicit current-day evidence independently explains stale/no local bars.
    from workbench.readiness import save_calendar
    save_calendar(store,pd.DataFrame(dict(calendar_date=['2026-10-08'],is_trading_day=['1'])),
                  '2026-10-08','2026-10-08')
    save_directory(store,pd.DataFrame(dict(code=['sh.601198'],tradeStatus=['unknown'])),'2026-10-08')
    report=integrity_report(store,['沪深主板'],'2026-10-08')
    assert report['scan']['suspended']==1 and report['scan']['complete']
    assert report['repair_codes']==[]
    days,proof=announcement_evidence('sh.601198','2025-11-19','2025-12-18')
    assert '2025-11-20' in days and '2025-12-18' not in days and proof


def provider_for(monkeypatch,data,fail=False):
    class Fake:
        calls=[]
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def universe(self,end):
            return pd.DataFrame(dict(code=['sh.600000','sh.600001'],tradeStatus=['unknown']*2))
        def preload(self,codes,start,end):
            self.calls.append(list(codes))
            if fail:
                raise ProviderError('tickflow','batch','test HTTP 503','503')
        def fetch(self,code,start,end): return data[data.date.between(start,end)].copy()
    monkeypatch.setattr('workbench.tickflow.TickFlow',Fake)
    monkeypatch.setattr('workbench.service.BaoStock',lambda:pytest.fail('independent path connected to BaoStock'))
    return Fake


def test_targeted_repair_fetches_only_requested_code_then_rechecks(store,monkeypatch):
    data=bars(); first,last=scope(store,data,['sh.600000','sh.600001'])
    old=snapshot(store,'sh.600000',data.drop(index=200),first,last)
    untouched=snapshot(store,'sh.600001',data,first,last)
    fake=provider_for(monkeypatch,data)
    ProviderGuard(store,'baostock').failure(ProviderError('baostock','login','黑名单','10001011'))
    before=ProviderGuard(store,'baostock').state()
    service=Service(store)
    try:
        row=wait_for(store,service.submit('sync',dict(source='tickflow',boards=['沪深主板'],start=first,
            end=last,repair_codes=['sh.600000'])))
        result=json.loads(row['result'])
        assert row['status']=='completed',row['message']
        assert fake.calls==[['sh.600000']] and not result['repair_remaining']
        assert result['integrity']['scan']['ready']==2
        assert load_dataset(store,old)[0].shape[0]==399  # immutable history retained
        assert load_dataset(store,untouched)[0].shape[0]==400
        assert ProviderGuard(store,'baostock').state()==before
        assert not coverage_state(store,'sh.600000')
        assert store.rows("SELECT value FROM meta WHERE key='tickflow_integrity'")
    finally:
        service.pool.shutdown()


def test_failed_batch_is_not_retried_and_still_has_whole_scope_integrity_receipt(store,monkeypatch):
    data=bars(); first,last=scope(store,data,['sh.600000','sh.600001'])
    fake=provider_for(monkeypatch,data,True)
    service=Service(store)
    try:
        row=wait_for(store,service.submit('sync',dict(source='tickflow',boards=['沪深主板'],start=first,end=last)))
        result=json.loads(row['result'])
        assert row['status']=='partial' and len(fake.calls)==1
        assert result['remaining']==0 and len(result['errors'])==2
        assert result['integrity']['scan']['ready']==0
        assert len(result['integrity']['scan_repair_codes'])==2
        assert result['integrity']['request_failures'][0]['error_code']=='503'
    finally:
        service.pool.shutdown()


def test_repair_that_returns_same_hole_is_partial_not_fake_complete(store,monkeypatch):
    data=bars(); first,last=scope(store,data,['sh.600000','sh.600001'])
    snapshot(store,'sh.600000',data.drop(index=10),first,last)
    snapshot(store,'sh.600001',data,first,last)
    fake=provider_for(monkeypatch,data.drop(index=10))
    service=Service(store)
    try:
        row=wait_for(store,service.submit('sync',dict(source='tickflow',boards=['沪深主板'],start=first,
            end=last,repair_codes=['sh.600000'])))
        result=json.loads(row['result'])
        assert row['status']=='partial' and result['repair_remaining']==['sh.600000']
        assert fake.calls==[['sh.600000']] and result['scan_readiness']['scan_allowed']
        assert result['integrity']['unchanged_repair_codes']==['sh.600000']
        assert result['integrity']['repair_codes']==[]
        assert result['repair_resolved']==[]  # Remembered does not mean excused.
        from workbench.tickflow_integrity import integrity_view
        view=integrity_view(result['integrity'],'daily')
        assert view['scan']['scan_allowed']
        assert view['repair_codes']==[]
    finally:
        service.pool.shutdown()


def test_refresh_missing_old_real_bars_does_not_overwrite_usable_snapshot(store,monkeypatch):
    data=bars(); first,last=scope(store,data,['sh.600000','sh.600001'])
    old=snapshot(store,'sh.600000',data.drop(index=200),first,last)
    fake=provider_for(monkeypatch,data.drop(index=[200,201]))
    service=Service(store)
    try:
        row=wait_for(store,service.submit('sync',dict(source='tickflow',boards=['沪深主板'],start=first,
            end=last,repair_codes=['sh.600000'])))
        result=json.loads(row['result'])
        assert row['status']=='partial' and '保留原快照' in result['errors'][0]['error']
        assert load_dataset(store,old)[0].shape[0]==399 and fake.calls==[['sh.600000']]
    finally:
        service.pool.shutdown()


def test_changed_evidence_version_reassesses_quality_instead_of_stale_waiver(store):
    data=bars(); first,last=scope(store,data,['sh.600000'])
    did=snapshot(store,'sh.600000',data.drop(index=200),first,last)
    rows=store.rows('SELECT * FROM datasets WHERE id=?',(did,))
    key='market_quality:'+did
    bad=json.loads(store.rows('SELECT value FROM meta WHERE key=?',(key,))[0]['value'])
    bad['missing_dates']=[]; bad['evidence_version']='outdated'
    store.execute('UPDATE meta SET value=? WHERE key=?',(json.dumps(bad),key))
    assert quality_for(store,rows[0])['missing_dates']==[data.date.iloc[200]]


def test_unchanged_marker_is_not_an_unresolved_issue_for_complete_data(store):
    from workbench.repair_outcomes import before_repair, remember_repairs
    data=bars(); first,last=scope(store,data,['sh.600000'])
    did=snapshot(store,'sh.600000',data,first,last)
    before=before_repair(store,'tickflow',['sh.600000'])
    remember_repairs(store,'tickflow',last,before,[did])
    report=integrity_report(store,['沪深主板'],last)
    assert report['scan']['complete']
    assert report['unchanged_repair_codes']==[] and report['repair_codes']==[]


def test_ui_cache_only_gate_never_parses_legacy_full_history_on_main_thread(store,monkeypatch):
    data=bars(); first,last=scope(store,data,['sh.600000'])
    did=snapshot(store,'sh.600000',data,first,last)
    store.execute('DELETE FROM meta WHERE key=?',('market_quality:'+did,))
    monkeypatch.setattr('workbench.history_quality.load_dataset',lambda *a:pytest.fail('UI parsed full history'))
    audit=audit_scope(store,['沪深主板'],last,source='tickflow',timeframe='daily',history_cache_only=True)
    assert not audit['scan_allowed'] and '后台登记完整性' in audit['gaps'][0]['error']


@pytest.mark.skipif(os.name != 'nt', reason='Windows native Tk window')
@pytest.mark.native_process
def test_integrity_window_repair_selection_is_explicit_and_read_only(store):
    import tkinter as tk
    import ttkbootstrap as ttk
    from gui.tickflow_integrity import show_integrity
    data=bars(); first,last=scope(store,data,['sh.600000'])
    snapshot(store,'sh.600000',data.drop(index=10),first,last)
    report=integrity_report(store,['沪深主板'],last)
    root=ttk.Window(themename='darkly'); root.withdraw()
    before=store.rows('SELECT count(*) AS n FROM datasets')[0]['n']
    calls=[]
    try:
        show_integrity(root,report,lambda codes,tf,historical:calls.append((codes,tf,historical)))
        root.update()
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        widgets=list(descendants(root))
        repair=next(w for w in widgets if isinstance(w,ttk.Button) and str(w.cget('text')).startswith('继续补拉'))
        assert repair.instate(['disabled']) and '0 只' in repair.cget('text')
        checkbox=next(w for w in widgets if isinstance(w,ttk.Checkbutton))
        checkbox.invoke(); root.update()
        assert not repair.instate(['disabled']) and '1 只' in repair.cget('text')
        repair.invoke(); root.update()
        assert calls==[(['sh.600000'],'daily',True)] and store.rows('SELECT count(*) AS n FROM datasets')[0]['n']==before
    finally:
        root.destroy()


def test_directory_metadata_removes_old_members_before_request_and_lists_receipt(store, monkeypatch):
    data = bars()
    codes = ['sh.600000', 'sh.600001', 'sh.600002']
    first, last = scope(store, data, codes)
    save_directory(store, pd.DataFrame({'code': codes, 'tradeStatus': 'unknown'}),
                   last, source='tickflow')
    store.write_artifact(f'directories/{last}-basics.csv',
                         f'code,type,outDate\nsh.600002,1,{last}\n'.encode())
    provider = provider_for(monkeypatch, data)
    monkeypatch.setattr(provider, 'universe', lambda self, end: pd.DataFrame({
        'code': codes, 'tradeStatus': 'unknown', 'code_name': ['正常股', '测试退', '档案股'],
        'total_shares': [100, 100, 0],
    }))
    service = Service(store)
    try:
        row = wait_for(store, service.submit('sync', dict(source='tickflow', boards=['沪深主板'],
                                                          start=first, end=last)))
        result = json.loads(row['result'])
        assert row['status'] == 'completed', row['message']
        assert result['excluded_retired'] == ['sh.600002']
        assert result['excluded_by_metadata'] == ['sh.600001']
        assert provider.calls == [['sh.600000']]
        assert pd.read_csv(directory_file(store, 'tickflow')).code.tolist() == ['sh.600000']
    finally:
        service.pool.shutdown()


@pytest.mark.parametrize('case', ['retired', 'active', 'unknown', 'future', 'unchanged', 'unavailable',
                                 'duplicate', 'mixed', 'newer_local'])
def test_premarket_directory_refresh_before_main_board_daily_update(store, monkeypatch, case):
    from workbench.store import digest

    start, day = '2026-12-04', '2026-12-07'
    old_day = '2026-10-27'
    missing, main = 'sh.688121', 'sh.600000'
    data = bars(2).assign(date=[start, day])
    missing_codes = [missing, 'sh.688122'] if case == 'mixed' else [missing]
    old = pd.DataFrame({'code': [main, *missing_codes], 'tradeStatus': 'unknown'})
    old_path = directory_file(store, 'tickflow')
    save_directory(store, old, old_day, source='tickflow')
    old_archive = f'directories/{old_day}-basics.csv'
    store.write_artifact(old_archive,
                         f'code,ipoDate,outDate,type,status\n{missing},2021-09-06,,1,1\n'.encode())
    if case == 'newer_local':
        store.write_artifact('directories/2026-12-08-basics.csv',
                             f'code,ipoDate,outDate,type,status\n{missing},2021-09-06,{start},1,0\n'.encode())
    historical = save_dataset(store, missing, data.iloc[:1], 'tickflow', '前复权')
    store.execute("INSERT INTO watchlist(code, observation_id, created, updated) VALUES(?,?,?,?)",
                  (missing, 'fixture', old_day, old_day))
    watch_before = store.rows('SELECT * FROM watchlist')
    paths = {path.relative_to(store.root): path.read_bytes()
             for path in old_path.parent.rglob('*.csv')}
    provider = provider_for(monkeypatch, data)
    new = old if case == 'unchanged' else pd.DataFrame({
        'code': [main, 'sh.688123', 'sh.688124', 'sh.688125'], 'tradeStatus': 'unknown',
    })
    monkeypatch.setattr(provider, 'universe', lambda self, end: new)
    monkeypatch.setattr('workbench.premarket.completed_date', lambda: day)
    monkeypatch.setattr('workbench.tickflow_service.completed_date', lambda: day)

    class ArchiveProvider:
        calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def basics(self):
            ArchiveProvider.calls += 1
            if case == 'unavailable':
                raise ProviderError('baostock', 'basics', 'fixture transport error', '503')
            effective = {'retired': start, 'future': '2026-12-08', 'duplicate': start,
                         'mixed': start}.get(case, '')
            row = dict(code=missing if case != 'unknown' else 'sh.688999', ipoDate='2021-09-06',
                       outDate=effective, type='1', status='0' if effective else '1')
            return pd.DataFrame([row, row] if case == 'duplicate' else [row])

    monkeypatch.setattr('workbench.provider_process.BaoStock', ArchiveProvider)
    monkeypatch.setattr(Service, '_scan', lambda *args: dict(success=1))
    service = Service(store)
    try:
        row = wait_for(store, service.submit('premarket', dict(
            sources=['tickflow'], boards=['沪深主板'], strategies=['STRATEGY_3K'],
            timeframe='daily', start=start, end=day)))
    finally:
        service.pool.shutdown()
    child = store.rows("SELECT * FROM jobs WHERE kind='sync'")[0]
    result = json.loads(child['result'])
    if case in {'retired', 'unchanged', 'newer_local'}:
        assert provider.calls == [[main]]
        assert store.rows("SELECT id FROM datasets WHERE code=? AND end=?", (main, day))
        assert set(pd.read_csv(old_path).code) == set(new.code)
        assert child['status'] in {'completed', 'partial'}, child['message']
        assert ArchiveProvider.calls == (case == 'retired')
        if case == 'retired':
            receipt = result['directory_retirement']
            assert receipt['status'] == '已确认退市'
            assert receipt['archive']['archive_date'] == old_day
            evidence = receipt['confirmed'][missing]
            assert evidence['out_date'] == start and evidence['archive_date'] > old_day
            raw = (store.root / evidence['evidence']).read_bytes()
            assert digest(raw) in evidence['evidence']
            assert pd.read_csv(store.root / evidence['evidence']).code.tolist() == [missing]
        if case == 'newer_local':
            evidence = result['directory_retirement']['confirmed'][missing]
            assert evidence['archive_date'] == '2026-12-08'
            assert evidence['evidence'] == 'directories/2026-12-08-basics.csv'
    else:
        assert child['status'] == 'failed' and row['status'] == 'partial'
        assert '缺股待核对' in child['message'] and old_day in child['message']
        assert not provider.calls and ArchiveProvider.calls == 1
        assert {path.relative_to(store.root): path.read_bytes()
                for path in old_path.parent.rglob('*.csv')} == paths
        assert directory_date(store, 'tickflow') == old_day
    assert store.rows('SELECT * FROM watchlist') == watch_before
    assert load_dataset(store, historical)[0].date.tolist() == [start]


@pytest.mark.parametrize('case', ['reuse', 'legacy', 'no_archive', 'other_ipo', 'other_out_date',
                                 'conflicting_archives', 'corrupt'])
def test_tickflow_reuses_retirement_after_security_reappears(store, case):
    from workbench.readiness import filter_tickflow_directory
    from workbench.store import digest

    day, old_day, effective = '2026-12-07', '2026-10-27', '2026-12-04'
    main, missing = 'sh.600000', 'sh.688121'
    current = pd.DataFrame({'code': [main, missing], 'ipoDate': ['1999-11-10', '2021-09-06']})
    reduced = current.iloc[:1]
    archive = pd.DataFrame([dict(code=missing, ipoDate='2021-09-06', outDate=effective,
                                 type='1', status='0')])
    store.write_artifact(f'directories/{old_day}-basics.csv',
                         archive.assign(outDate='', status='1').to_csv(index=False).encode())
    save_directory(store, current, old_day, source='tickflow')
    calls = []

    def unavailable():
        calls.append('offline')
        raise TimeoutError('fixture timeout')

    def sync(directory, refresh=unavailable):
        receipt = dict(confirmed={})
        filtered, retired, _, metadata = filter_tickflow_directory(
            store, directory, day, retirement_receipt=receipt)
        save_directory(store, filtered, day, source='tickflow', retired_codes=retired,
                       metadata_codes=metadata, retirement_receipt=receipt, refresh_archive=refresh)
        return receipt

    original = sync(reduced, lambda: ('2026-12-08', archive))['confirmed'][missing]
    artifact = store.root / original['evidence']
    if case == 'legacy':
        legacy = artifact.with_name(f"2026-12-08-{digest(artifact.read_bytes())}-basics.csv")
        artifact.rename(legacy)
        artifact = legacy
        original.update(evidence=legacy.relative_to(store.root).as_posix(), verified_at='2026-12-08')
    if case == 'conflicting_archives':
        raw = archive.assign(outDate='2026-12-05').to_csv(index=False).encode()
        artifact.with_name(f'2026-12-08-{digest(raw)}-basics.csv').write_bytes(raw)
    if case == 'no_archive':
        artifact.unlink()
    if case == 'corrupt':
        artifact.write_bytes(archive.assign(outDate='2026-12-03').to_csv(index=False).encode())
    if case == 'other_ipo':
        current.loc[1, 'ipoDate'] = '2022-01-01'
    if case == 'other_out_date':
        current['outDate'] = ['', '2026-12-08']
    receipt = sync(current)
    path = directory_file(store, 'tickflow')
    before = {p: p.read_bytes() for p in path.parent.rglob('*.csv')}
    assert not calls

    if case in {'reuse', 'legacy'}:
        assert pd.read_csv(path).code.tolist() == [main]
        assert receipt['status'] == '已确认退市'
        assert receipt['confirmed'][missing] == {**original, 'reused': True}
        sync(reduced)
        assert not calls
        assert pd.read_csv(path).code.tolist() == [main]
        assert digest(artifact.read_bytes()) in artifact.name
    else:
        assert pd.read_csv(path).code.tolist() == [main, missing]
        with pytest.raises(ValueError, match='缺股待核对'):
            sync(reduced)
        assert calls == ['offline']
        assert {p: p.read_bytes() for p in path.parent.rglob('*.csv')} == before
