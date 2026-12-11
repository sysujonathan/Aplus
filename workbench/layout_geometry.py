"""Explicit transport of source-pinned, visible, layout-owned geometry, never a chart document."""

import csv
import io
import json
import re
import uuid
from hashlib import sha256

from .chart_workspace import document, identity
from .layout_exchange import _dataset, _day, _hash, _key, _require, resolve

MAX_LINES = 128
MAX_DATASET_BYTES = 8 * 1024 * 1024
SHAPES = {'trend': 2, 'ray': 1, 'horizontal': 1, 'vertical': 1, 'rectangle': 2, 'channel': 3}
EXCLUDED = (
    '不含全局/本图/旧无范围、隐藏/锁定、文字/自定义名称、持仓测算、提醒或未核实的价格口径；不预览这些内容。'
)


def _binding(pane):
    b = pane.get('binding') or {}
    ds = b.get('dataset') or b.get('base')
    # Pane must refer to the actual historical daily basis, not a live/minute view.
    if (
        pane.get('timeframe') != 'daily'
        or b.get('kind') not in ('candidate', 'watch', 'shape', 'fixed')
        or not _key(ds)
    ):
        return None
    return b, ds


def _source(store, pane, cache):
    info = _binding(pane)
    if not info:
        return None
    b, ds = info
    if resolve(store, b) is None:
        return None
    if ds not in cache:
        record = _dataset(store, ds, b['code'], b['source'])
        values = set()
        if record and record['adjustment'] == '前复权' and record['timeframe'] == 'daily':
            try:
                with (store.root / record['path']).open('rb') as f:
                    raw = f.read(MAX_DATASET_BYTES + 1)
                if len(raw) <= MAX_DATASET_BYTES and sha256(raw).hexdigest() == record['sha256']:
                    values = {row['date'] for row in csv.DictReader(io.StringIO(raw.decode('utf8')))}
            except (OSError, UnicodeError, KeyError, csv.Error):
                pass
        cache[ds] = (record, values)
    record, dates = cache[ds]
    if not dates or record['code'] != b['code'] or record['source'] != b['source']:
        return None
    end = b.get('end') or b.get('asof') or b.get('anchor')
    if not end or end not in dates:
        return None
    return ds, identity(b['code'], b['source'], '前复权'), dates, end


def validate(lines, layout):
    _require(type(lines) is list and len(lines) <= MAX_LINES, '布局几何对象过多')
    seen = set()
    for row in lines:
        _require(
            type(row) is dict
            and set(row) == {'ref', 'pane', 'dataset', 'type', 'created', 'points', 'color', 'width'}
        )
        ref, pane, ds, kind = row['ref'], row['pane'], row['dataset'], row['type']
        _require(_key(ref) and ref not in seen and type(pane) is int and 0 <= pane < len(layout['panes']))
        seen.add(ref)
        binding = _binding(layout['panes'][pane])
        _require(
            binding and ds == binding[1] and type(kind) is str and kind in SHAPES and _day(row['created'])
        )
        _require(type(row['points']) is list and len(row['points']) == SHAPES[kind])
        for p in row['points']:
            _require(
                type(p) is list
                and len(p) == 2
                and _day(p[0])
                and type(p[1]) in (float, int)
                and 0 < p[1] <= 1e12
            )
        _require(
            type(row['color']) is str
            and re.fullmatch('#[0-9a-fA-F]{6}', row['color'])
            and type(row['width']) is int
            and 1 <= row['width'] <= 8
        )


def _safe_rows(store, key, layout_id, pane, ds):
    # SQLite projects geometry only after testing scope. Do not bring other scopes,
    # alerts, notes, price rows, arbitrary web payloads or account data into Python.
    return store.rows(
        """
        SELECT json_extract(d.value,'$.id') AS id, json_extract(d.value,'$.kind') AS kind,
               json_extract(d.value,'$.created_at') AS created, json_extract(d.value,'$.points') AS points,
               json_extract(d.value,'$.color') AS color, json_extract(d.value,'$.width') AS width
        FROM meta m, json_each(m.value,'$.drawings') d
        WHERE m.key=? AND json_extract(d.value,'$.web.shareScope.kind')='layout'
          AND json_extract(d.value,'$.web.shareScope.layout')=? AND json_extract(d.value,'$.web.shareScope.pane')=?
          AND json_extract(d.value,'$.web.priceBasis')='前复权' AND json_extract(d.value,'$.web.priceDataset')=?
          AND json_extract(d.value,'$.kind') IN ('trend','ray','horizontal','vertical','rectangle','channel')
          AND json_extract(d.value,'$.web.type')=json_extract(d.value,'$.kind')
          AND json_extract(d.value,'$.id')=json_extract(d.value,'$.web.id')
          AND json_extract(d.value,'$.visible')=1 AND coalesce(json_extract(d.value,'$.web.visible'),1)=1
          AND coalesce(json_extract(d.value,'$.locked'),0)=0 AND coalesce(json_extract(d.value,'$.web.locked'),0)=0
          AND coalesce(json_extract(d.value,'$.text'),'')='' AND coalesce(json_extract(d.value,'$.web.text'),'')=''
          AND NOT EXISTS(SELECT 1 FROM json_each(d.value) k WHERE k.key NOT IN
            ('id','kind','points','created_at','color','text','visible','locked','width','levels','risk_budget','web'))
          AND NOT EXISTS(SELECT 1 FROM json_each(d.value,'$.web') k WHERE k.key NOT IN
            ('id','type','a','b','c','priceBasis','priceDataset','shareScope','createdAtIndex','createdAtDate',
             'width','visible','locked','text','color','dash','alpha'))
          AND NOT EXISTS(SELECT 1 FROM json_each(d.value,'$.web.shareScope') k WHERE k.key NOT IN ('kind','layout','pane'))
          AND NOT EXISTS(SELECT 1 FROM json_each(m.value,'$.alerts') a
                         WHERE json_extract(a.value,'$.drawing_id')=json_extract(d.value,'$.id'))
        LIMIT ?
    """,
        ('chart_workspace:' + key, layout_id, str(pane), ds, MAX_LINES + 1),
    )


def _eligible(store, layout, pane, ctx):
    ds, key, dates, end = ctx
    result = {}
    rows = _safe_rows(store, key, layout['id'], pane, ds)
    _require(len(rows) <= MAX_LINES, '当前布局内符合筛选范围的几何过多，未截断导出')
    for v in rows:
        identifier = v['id']
        if not isinstance(identifier, str) or not identifier or len(identifier) > 128:
            continue
        try:
            line = {
                'pane': pane,
                'dataset': ds,
                'ref': _hash([layout['id'], key, identifier]),
                'type': v['kind'],
                'points': json.loads(v['points']),
                'color': v['color'],
                'width': v['width'],
                'created': v['created'],
            }
            validate([line], layout)
            if any(t not in dates or t > end for t in [line['created']] + [p[0] for p in line['points']]):
                continue
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        result[identifier] = line
    return result


def collect(store, layout):
    result = []
    cache = {}
    for i, p in enumerate(layout['panes']):
        ctx = _source(store, p, cache)
        if ctx:
            result.extend(_eligible(store, layout, i, ctx).values())
    validate(result, layout)
    return result


def _body(line):
    return {k: v for k, v in line.items() if k != 'ref'}


def _objects_for_plan(store, layout, target, lines):
    sources = {}
    cache = {}
    actions = {}
    known = {}
    pending = identical = copies = 0
    for line in lines:
        i = line['pane']
        if i not in sources:
            sources[i] = _source(store, layout['panes'][i], cache)
        ctx = sources[i]
        if (
            not ctx
            or ctx[0] != line['dataset']
            or any(t not in ctx[2] or t > ctx[3] for t in [line['created']] + [p[0] for p in line['points']])
        ):
            pending += 1
            continue
        ds, key, _, _ = ctx
        if key not in actions:
            r = store.rows(
                "SELECT json_extract(value,'$.revision') AS n,json_type(value,'$.drawings') AS array_type "
                "FROM meta WHERE key=?",
                ('chart_workspace:' + key,),
            )
            _require(
                not r or (type(r[0]['n']) is int and r[0]['array_type'] == 'array'),
                '本机图表文档不完整，未导入',
            )
            actions[key] = {'revision': r[0]['n'] if r else None, 'add': []}
        if i not in known:
            known[i] = _eligible(store, dict(layout, id=target), i, ctx)
        existing = known[i]
        if any(v['ref'] == line['ref'] and _body(v) == _body(line) for v in existing.values()):
            identical += 1
            continue
        common = f"{target}:{key}:{line['ref']}"
        same = False
        for j in range(1, MAX_LINES + 2):
            ident = uuid.uuid5(
                uuid.NAMESPACE_OID, common + ('' if j == 1 else ':' + _hash(_body(line)) + ':' + str(j))
            ).hex
            if ident in existing and _body(existing[ident]) == _body(line):
                same = True
                break
            hit = store.rows(
                "SELECT 1 FROM meta m,json_each(m.value,'$.drawings') d WHERE m.key=? "
                "AND json_extract(d.value,'$.id')=? LIMIT 1",
                ('chart_workspace:' + key, ident),
            )
            if not hit:
                if j > 1:
                    copies += 1
                break
        else:
            raise ValueError('同一图形的独立副本已满，没有写入')
        if same:
            identical += 1
            continue
        web = {
            'id': ident,
            'type': line['type'],
            'shareScope': {'kind': 'layout', 'layout': target, 'pane': str(i)},
            'priceBasis': '前复权',
            'priceDataset': ds,
            'visible': True,
        }
        obj = {
            'id': ident,
            'kind': line['type'],
            'points': line['points'],
            'created_at': line['created'],
            'color': line['color'],
            'width': line['width'],
            'visible': True,
            'locked': False,
            'text': '',
            'web': web,
        }
        actions[key]['add'].append(obj)
    return {
        'actions': actions,
        'added': sum(len(v['add']) for v in actions.values()),
        'unavailable': pending,
        'existing': identical,
        'copies': copies,
    }


def plan(store, layout, target, lines):
    validate(lines, layout)
    return _objects_for_plan(store, layout, target, lines)


def commit(store, changes):
    for key, group in changes['actions'].items():
        if not group['add']:
            continue
        doc_key = 'chart_workspace:' + key
        rev = group['revision']
        if rev is None:
            _require(
                store.execute("INSERT OR IGNORE INTO meta VALUES(?,?)", (doc_key, json.dumps(document())))
                == 1,
                '图表已变更，没有导入',
            )
            rev = 0
        for obj in group['add']:
            changed = store.execute(
                "UPDATE meta SET value=json_insert(value,'$.drawings[#]',json(?)) "
                "WHERE key=? AND json_extract(value,'$.revision')=?",
                (json.dumps(obj, ensure_ascii=False, allow_nan=False), doc_key, rev),
            )
            _require(changed == 1, '图形已在另一窗口更新，所有更改已撤销')
        store.execute("UPDATE meta SET value=json_set(value,'$.revision',?) WHERE key=?", (rev + 1, doc_key))
