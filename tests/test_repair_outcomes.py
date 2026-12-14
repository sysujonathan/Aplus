import json

import pytest

from tests.test_workbench import store, frame
from workbench.market import save_dataset, latest_datasets
from workbench.repair_outcomes import before_repair, remember_repairs, unchanged_repairs


def test_unchanged_attempt_is_source_date_and_snapshot_specific(store,frame):
    code='sh.600000'; day=frame.date.iloc[-1]
    did=save_dataset(store,code,frame,'tickflow','前复权')
    before=before_repair(store,'tickflow',[code])
    remember_repairs(store,'tickflow',day,before,[did])
    records={code:latest_datasets(store,'tickflow')[0]}
    assert unchanged_repairs(store,'tickflow',day,records)==[code]
    assert unchanged_repairs(store,'tencent',day,records)==[]
    assert unchanged_repairs(store,'tickflow','2030-01-01',records)==[]
    changed=save_dataset(store,code,frame.assign(close=frame.close+.01),'tickflow','前复权')
    remember_repairs(store,'tickflow',day,before,[changed])
    assert unchanged_repairs(store,'tickflow',day,{code:latest_datasets(store,'tickflow')[0]})==[]


def test_old_successful_same_snapshot_receipts_are_read_only_evidence(store,frame):
    code='sh.600000'; day=frame.date.iloc[-1]
    did=save_dataset(store,code,frame,'tickflow','前复权')
    def job(name,stamp,repair,ids):
        store.execute('INSERT INTO jobs(id,kind,status,created,spec,result) VALUES(?,?,?,?,?,?)',
            (name,'sync','partial',stamp,json.dumps(dict(source='tickflow',repair_codes=repair)),
             json.dumps(dict(end_requested=day,datasets=ids))))
    job('first','2026-01-01T00:00:00',[],[did])
    job('repair','2026-01-01T00:01:00',[code],[did])
    records={code:latest_datasets(store,'tickflow')[0]}
    before=store.rows('SELECT * FROM meta')
    assert unchanged_repairs(store,'tickflow',day,records)==[code]
    assert unchanged_repairs(store,'tencent',day,records)==[]
    assert unchanged_repairs(store,'tickflow','2030-01-01',records)==[]
    assert unchanged_repairs(store,'tickflow',day,{code:{'id':'other'}})==[]
    newer=save_dataset(store,code,frame.assign(close=frame.close+.01),'tickflow','前复权')
    job('previous-changed','2026-01-01T00:00:30',[],[newer])
    # Returning an older snapshot is a change from the last successful receipt,
    # not proof of an unchanged repair merely because it existed long ago.
    assert unchanged_repairs(store,'tickflow',day,records)==[]
    store.execute("DELETE FROM jobs WHERE id='previous-changed'")
    store.execute("UPDATE jobs SET result=? WHERE id='repair'",(json.dumps(dict(end_requested=day,datasets=[])),))
    assert unchanged_repairs(store,'tickflow',day,records)==[]
    assert store.rows('SELECT * FROM meta')==before


def receipt_window(store, repair, padding):
    code, day, did = 'sh.600000', '2026-01-05', 'snapshot'
    store.execute(
        'INSERT INTO datasets VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        (did, code, 'daily', 'tickflow', '前复权', day, day, 1, 'fixture', 'fixture', day),
    )
    store.execute(
        'INSERT INTO jobs(id,kind,status,created,spec,result) VALUES(?,?,?,?,?,?)',
        ('outside', 'sync', 'completed', '00', json.dumps(dict(source='tickflow', repair_codes=[code])),
         json.dumps(dict(end_requested=day, datasets=[did]))),
    )
    for index in range(1, 13):
        spec = {'source': 'tickflow'}
        if repair and index in (11, 12):
            spec['repair_codes'] = [code]
        store.execute(
            'INSERT INTO jobs(id,kind,status,created,spec,result) VALUES(?,?,?,?,?,?)',
            (f'job-{index}', 'sync', 'completed', f'{index:02}', json.dumps(spec),
             json.dumps(dict(end_requested=day, datasets=[did], padding='x'*padding))),
        )
    return 'tickflow', day, {code: {'id': did}}


@pytest.mark.parametrize('repair', [False, True])
def test_receipt_window_only_transfers_evidence(store, monkeypatch, repair):
    args = receipt_window(store, repair, 1024)
    original_rows = store.rows
    original_loads = json.loads
    payloads = []
    decoded = []

    def rows(sql, params=()):
        result = original_rows(sql, params)
        if 'FROM jobs' in sql:
            payloads.extend(value for row in result for value in row.values() if value is not None)
        return result

    def loads(payload):
        decoded.append(payload)
        return original_loads(payload)

    monkeypatch.setattr(store, 'rows', rows)
    monkeypatch.setattr('workbench.repair_outcomes.json.loads', loads)
    expected = ['sh.600000'] if repair else []
    before = store.rows('SELECT * FROM meta')
    assert unchanged_repairs(store, *args) == expected
    bytes_before = sum(len(value.encode()) for value in payloads)
    assert bytes_before < 1024
    assert all('padding' not in payload for payload in decoded)
    assert len(decoded) <= (14 if repair else 0)

    payloads.clear()
    decoded.clear()
    result = json.dumps(dict(end_requested=args[1], datasets=['snapshot'], padding='x' * 8192))
    store.execute("UPDATE jobs SET result=? WHERE id LIKE 'job-%'", (result,))
    assert unchanged_repairs(store, *args) == expected
    assert sum(len(value.encode()) for value in payloads) == bytes_before
    assert all('padding' not in payload for payload in decoded)
    assert len(decoded) <= (14 if repair else 0)
    if not repair:
        # A malformed result would raise if SQLite tried to extract evidence.
        store.execute("UPDATE jobs SET result='invalid' WHERE id='job-12'")
        assert unchanged_repairs(store, *args) == []
    assert store.rows('SELECT * FROM meta') == before
