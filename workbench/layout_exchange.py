"""Owner-initiated offline exchange of one named layout. No network or market writes."""

from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import hmac
import json
import os
import re
import uuid
from tempfile import NamedTemporaryFile

from .external_quotes import EXTERNAL_WATCH_NAMES
from .indicator_templates import MAX_TEMPLATES, indicator_template_settings
from .workspace_layouts import DEFAULT_PERIOD_FAVORITES, LINK_GROUPS, PERIODS, SYNC_KEYS, validate_layout

NAMES = ('chart_layouts', 'chart_periods', 'chart_indicator_templates')
FORMAT = 'aplus.personal-layout/1'
GEOMETRY_FORMAT = 'aplus.personal-layout/2'
CHART_TYPES = set(
    'candles hollowCandles heikinAshi volumeCandles footprint ohlcBars hlcBars highLow line stepLine markedLine area hlcArea baseline columns renko lineBreak kagi pointFigure'.split()
)
LIMIT = 512 * 1024
TOOLS = set(
    'fib long short trend ray up down rectangle channel arrow path fibExtension anchoredVwap horizontal vertical crossLine text smile ruler zoom zoomOut fixedVolumeProfile anchoredVolumeProfile dateRange datePriceRange fibChannel fibFan'.split()
)
TOOLS.add('priceNote')
HEX = re.compile(r'[a-f0-9]{64}')
SOURCES = {'baostock', 'tickflow', 'binance', 'futunn', 'csv', 'tencent'}
LAYOUT_KEYS = {
    'id',
    'name',
    'rows',
    'columns',
    'active',
    'panes',
    'sync',
    'linkGroups',
    'drawingScope',
    'replayAll',
}


def _require(flag, msg='布局包字段或格式无效'):
    if not flag:
        raise ValueError(msg)


def _json(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False
    ).encode()


def _hash(value):
    return sha256(_json(value)).hexdigest()


def _name(name):
    _require(
        isinstance(name, str)
        and name == name.strip()
        and 1 <= len(name) <= 40
        and all(c.isprintable() for c in name)
        and name not in ('__proto__', 'constructor', 'prototype'),
        '布局或模板名称无效',
    )
    return name


def _day(stamp, allow_time=False):
    if stamp is not None:
        _require(
            isinstance(stamp, str)
            and re.fullmatch(
                r'\d{4}-\d\d-\d\d'
                + (r'(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?' if allow_time else ''),
                stamp,
            )
        )
        datetime.fromisoformat(stamp)
    return stamp


def _dates(span):
    if span is not None:
        _require(type(span) is list and len(span) == 2)
        for value in span:
            _day(value, True)
    return span


def _key(value):
    return isinstance(value, str) and bool(HEX.fullmatch(value))


def _instrument(code):
    return isinstance(code, str) and (
        bool(re.fullmatch(r'(?:sh|sz|bj)\.\d{6}', code)) or code in EXTERNAL_WATCH_NAMES
    )


def binding(store, item):
    if not item:
        return None
    code = item['code']
    _require(_instrument(code))
    ref = {'code': code, 'kind': 'unbound'}
    src, obs, market = item.get('source'), item.get('observation_id'), item.get('market_dataset_id')
    if src not in SOURCES:
        return ref
    shape = item.get('shape')
    if (
        shape
        and shape.get('kind') == 'layout-pinned'
        and _key(shape.get('dataset_id'))
        and _day(shape.get('end'))
    ):
        return dict(code=code, kind='fixed', source=src, dataset=shape['dataset_id'], end=shape['end'])
    if shape and _key(shape.get('dataset_id')) and _day(shape.get('end')):
        return dict(
            code=code,
            kind='shape',
            source=src,
            dataset=shape['dataset_id'],
            end=shape['end'],
            start=_day(shape.get('start')),
            score=shape.get('score', 100),
        )
    if item.get('manual'):
        # Manual renderers pick the latest local/provider data, never immutable history.
        # Keep the symbol as a visibly pending binding, do not start a live feed.
        if _key(market) and _day(item.get('market_asof')):
            return dict(code=code, kind='fixed', source=src, dataset=market, end=item['market_asof'])
        return dict(code=code, kind='manual', source=src)
    if not _key(obs):
        return ref
    row = store.rows('SELECT code,dataset_id,asof FROM observations WHERE id=?', (obs,))
    if not row or row[0]['code'] != code or not _key(row[0]['dataset_id']):
        return ref
    m = item['mode']
    if m not in ('watch', 'candidate') or (market is not None and not _key(market)):
        return ref
    return dict(
        code=code,
        kind=m,
        source=src,
        obs=obs,
        base=row[0]['dataset_id'],
        dataset=market if m == 'watch' else None,
        asof=_day(item.get('market_asof')) if m == 'watch' else None,
        anchor=_day(item.get('anchor_asof') or row[0]['asof']),
    )


def _check_binding(b):
    if b is None:
        return
    _require(type(b) is dict and _instrument(b.get('code')))
    k = b.get('kind')
    fields = {
        'unbound': set(),
        'manual': {'source'},
        'fixed': {'source', 'dataset', 'end'},
        'shape': {'source', 'dataset', 'start', 'end', 'score'},
        'watch': {'source', 'obs', 'base', 'dataset', 'anchor', 'asof'},
        'candidate': {'source', 'obs', 'base', 'dataset', 'anchor', 'asof'},
    }
    _require(isinstance(k, str) and k in fields and set(b) == {'code', 'kind'} | fields[k])
    if k != 'unbound':
        _require(isinstance(b['source'], str) and b['source'] in SOURCES)
    if k == 'fixed':
        _require(_key(b['dataset']) and _day(b['end']))
    if k == 'shape':
        _require(
            _key(b['dataset'])
            and _day(b['end'])
            and type(b['score']) in (float, int)
            and 0 <= b['score'] <= 100
        )
        _day(b['start'])
    if k in ('watch', 'candidate'):
        _require(_key(b['base']) and _key(b['obs']) and (b['dataset'] is None or _key(b['dataset'])))
        _day(b['asof'])
        _day(b['anchor'])
        if k == 'candidate':
            _require(b['dataset'] is None and b['asof'] is None)


def _dataset(store, key, code, source=None):
    rows = store.rows(
        'SELECT id,code,timeframe,source,adjustment,sha256,start,end,path FROM datasets WHERE id=?', (key,)
    )
    if not rows:
        return None
    d = rows[0]
    # The database owns its local paths. Never accept paths from an exchange file.
    stamp = sha256(
        f"{code}|{d['timeframe']}|{d['source']}|{d['adjustment']}|{d['sha256']}".encode()
    ).hexdigest()
    p = (store.root / d['path']).resolve()
    if (
        stamp != key
        or d['code'] != code
        or not _key(d['sha256'])
        or (source and d['source'] != source)
        or not p.is_relative_to(store.root.resolve())
        or not p.is_file()
    ):
        return None
    return d


def resolve(store, b):
    """Only bind exact existing local metadata; normal renderer verifies file content before display."""
    if not b or b['kind'] in ('unbound', 'manual'):
        return None
    code, src, kind = b['code'], b['source'], b['kind']
    if kind in ('shape', 'fixed'):
        d = _dataset(store, b['dataset'], code, src)
        if not d or d['timeframe'] != 'daily' or not d['start'] <= b['end'] <= d['end']:
            return None
        if kind == 'fixed':
            return dict(
                code=code,
                name=code,
                source=src,
                observation_id=None,
                mode='watch',
                shape=dict(kind='layout-pinned', dataset_id=d['id'], sha256=d['sha256'], end=b['end']),
            )
        return dict(
            code=code,
            name=code,
            source=src,
            observation_id=None,
            mode='candidate',
            shape=dict(
                dataset_id=d['id'], sha256=d['sha256'], start=b['start'], end=b['end'], score=b['score']
            ),
        )
    rows = store.rows(
        'SELECT code,dataset_id,asof,timeframe,strategy FROM observations WHERE id=?', (b['obs'],)
    )
    if (
        not rows
        or rows[0]['code'] != code
        or rows[0]['dataset_id'] != b['base']
        or rows[0]['asof'] != b['anchor']
    ):
        return None
    base = _dataset(store, b['base'], code, None if b['dataset'] else src)
    d = _dataset(store, b['dataset'], code, src) if b['dataset'] else base
    if not base or not d or (b['asof'] and not d['start'] <= b['asof'] <= d['end']):
        return None
    return dict(
        code=code,
        name=code,
        source=src,
        mode=kind,
        observation_id=b['obs'],
        strategy=rows[0]['strategy'],
        timeframe=rows[0]['timeframe'],
        market_dataset_id=b['dataset'],
        market_asof=b['asof'],
        anchor_asof=b['anchor'],
    )


def _seq(values, options):
    _require(
        type(values) is list
        and len(values) <= len(options)
        and all(isinstance(x, str) and x in options for x in values)
        and len(set(values)) == len(values)
    )
    return list(values)


def _toolbar(value):
    _require(type(value) is dict and not set(value) - {'favorites', 'position', 'favoritesVisible'})
    if 'favorites' in value:
        _seq(value['favorites'], TOOLS)
    if 'favoritesVisible' in value:
        _require(type(value['favoritesVisible']) is bool)
    if 'position' in value:
        x = value['position']
        _require(type(x) is list and len(x) == 2 and all(type(n) in (int, float) and 0 <= n <= 1 for n in x))
    return deepcopy(value)


def portable(store, layout):
    result = {k: deepcopy(v) for k, v in layout.items() if k in LAYOUT_KEYS}
    result.setdefault('linkGroups', {})
    result.setdefault('drawingScope', 'pane')
    result.setdefault('replayAll', False)
    result['panes'] = [
        {
            'timeframe': p.get('timeframe', 'daily'),
            'range': _dates(p.get('range')),
            'chartType': p.get('chartType'),
            'binding': binding(store, p['item']) if p.get('item') else p.get('pendingBinding'),
        }
        for p in layout.get('panes', [])
    ]
    return result


def _layout(lay):
    _require(type(lay) is dict and set(lay) == LAYOUT_KEYS)
    _name(lay['name'])
    _require(
        isinstance(lay['id'], str)
        and re.fullmatch(r'[a-f0-9]{32}', lay['id'])
        and type(lay['rows']) is int
        and type(lay['columns']) is int
        and 1 <= lay['rows'] <= 3
        and 1 <= lay['columns'] <= 4
        and lay['rows'] * lay['columns'] <= 9
    )
    count = lay['rows'] * lay['columns']
    _require(
        type(lay['active']) is int
        and 0 <= lay['active'] < count
        and type(lay['panes']) is list
        and len(lay['panes']) <= count
    )
    _require(
        type(lay['sync']) is dict
        and set(lay['sync']) == set(SYNC_KEYS)
        and all(type(v) is bool for v in lay['sync'].values())
        and type(lay['linkGroups']) is dict
        and all(
            k in map(str, range(9)) and isinstance(v, str) and v in LINK_GROUPS
            for k, v in lay['linkGroups'].items()
        )
        and lay['drawingScope'] in ('pane', 'layout', 'global')
        and type(lay['replayAll']) is bool
    )
    for p in lay['panes']:
        _require(
            type(p) is dict
            and set(p) == {'timeframe', 'range', 'binding', 'chartType'}
            and isinstance(p['timeframe'], str)
            and p['timeframe'] in PERIODS
        )
        _require(p['chartType'] is None or (type(p['chartType']) is str and p['chartType'] in CHART_TYPES))
        _dates(p['range'])
        _check_binding(p['binding'])
        if p['timeframe'] == 'm240':
            _require(p['binding'] and p['binding']['code'] == 'binance.btcusdt')
    return lay


def _checked(value):
    fields = {'format', 'layout', 'star', 'toolbar', 'periods', 'templates', 'revisions'}
    drawings = type(value) is dict and value.get('format') == GEOMETRY_FORMAT
    _require(
        type(value) is dict
        and set(value) == (fields | {'geometry'} if drawings else fields)
        and value['format'] in (FORMAT, GEOMETRY_FORMAT)
        and type(value['star']) is bool
    )
    _layout(value['layout'])
    _toolbar(value['toolbar'])
    _seq(value['periods'], PERIODS)
    _require(
        type(value['templates']) is dict
        and len(value['templates']) <= MAX_TEMPLATES
        and type(value['revisions']) is list
        and len(value['revisions']) == 3
        and all(type(r) is int and 0 <= r < 2**63 for r in value['revisions'])
    )
    for n, v in value['templates'].items():
        _name(n)
        indicator_template_settings(v)
    if drawings:
        from .layout_geometry import validate

        validate(value['geometry'], value['layout'])
    return value


def read_docs(store):
    return [store.load_ui_preferences(n) for n in NAMES]


def export(store, layout_id, current=None, expected_revision=None, *, include_geometry=False):
    docs = read_docs(store)
    ld, periods, templates = [d['data'] for d in docs]
    if current is not None:
        _require(docs[0]['revision'] == expected_revision, '本机布局已在另一窗口更改，请重新打开')
        ld = current
    lay = next((x for x in ld.get('layouts', []) if x['id'] == layout_id), None)
    _require(lay, '请先保存当前布局')
    toolbar = ld.get('toolbar', {})
    value = _checked(
        dict(
            format=FORMAT,
            layout=portable(store, lay),
            star=layout_id in toolbar.get('favoriteLayouts', []),
            toolbar={k: v for k, v in toolbar.items() if k in ('favorites', 'position', 'favoritesVisible')},
            periods=periods.get('favorites', list(DEFAULT_PERIOD_FAVORITES)),
            templates=templates,
            revisions=[d['revision'] for d in docs],
        )
    )
    if include_geometry is True:
        from .layout_geometry import collect

        value.update(format=GEOMETRY_FORMAT, geometry=collect(store, value['layout']))
        _checked(value)
    raw = _json({'value': value, 'sha256': _hash(value)})
    _require(len(raw) <= LIMIT, '布局包过大')
    return raw


def read(path):
    with Path(path).open('rb') as src:
        return decode(src.read(LIMIT + 1))


def save(path, raw):
    target = Path(path)
    with NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def decode(raw):
    _require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT, '布局包为空或过大')

    def pairs(items):
        d = {}
        for k, v in items:
            _require(k not in d, '布局包出现重复字段')
            d[k] = v
        return d

    try:
        env = json.loads(raw.decode('utf8'), object_pairs_hook=pairs)
        _require(
            type(env) is dict
            and set(env) == {'value', 'sha256'}
            and _key(env['sha256'])
            and hmac.compare_digest(_hash(env['value']), env['sha256']),
            '格式或内容摘要不符',
        )
        return _checked(env['value'])
    except (TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise ValueError('布局包格式无效') from exc


def _copy_name(name, num):
    suffix = f'（导入{num}）'
    return name[: 40 - len(suffix)] + suffix


def plan(store, value, pristine=None, *, include_geometry=False):
    """Dry run. Only local, current, reversible UI changes appear in writes."""
    _checked(value)
    docs = read_docs(store)
    ld, per, templates = [deepcopy(d['data']) for d in docs]
    if pristine is not None and not ld and docs[0]['revision'] == 0:
        # Only an empty Store needs the existing, not-yet-saved local default.
        ld = deepcopy(pristine)
        _require(isinstance(ld.get('layouts'), list) and len(ld['layouts']) == 1)
        validate_layout(ld['layouts'][0])
        _require(ld['active'] == ld['layouts'][0]['id'])
    layouts = ld.setdefault('layouts', [])
    _require(isinstance(layouts, list) and len(layouts) <= 100, '本机布局集合不完整，未覆盖')
    local_ids = set()
    for x in layouts:
        validate_layout(x)
        _require(x['id'] not in local_ids, '本机布局编号重复，未覆盖')
        local_ids.add(x['id'])
    _require(not layouts or ld.get('active') in local_ids, '本机活动布局无效，未覆盖')
    toolbar = ld.get('toolbar', {})
    _require(type(toolbar) is dict)
    _toolbar({k: v for k, v in toolbar.items() if k in ('position', 'favoritesVisible', 'favorites')})
    stars = toolbar.get('favoriteLayouts', [])
    _require(
        type(stars) is list and len(stars) <= 4 and all(x in local_ids for x in stars),
        '本机常用布局已失效，未写入，请先核对',
    )
    if 'favorites' in per:
        _seq(per['favorites'], PERIODS)
    for n, settings in templates.items():
        _name(n)
        indicator_template_settings(settings)
    original = value['layout']
    template_names = []
    signature = _hash(original)
    notices = []
    pending = []

    def same(x):
        stamp = x.get('exchangeStamp', {})
        now = portable(store, x)
        if stamp.get('source') == signature and stamp.get('local') == _hash(now):
            return True
        return now == original

    prior = next(
        (
            x
            for x in layouts
            if (x['id'] == original['id'] or x.get('exchangeStamp', {}).get('source') == signature)
            and same(x)
        ),
        None,
    )
    if prior is None:
        _require(len(layouts) < 100, '本机布局数量已满，没有更改')
        lay = deepcopy(original)
        names = {v['name'] for v in layouts}
        duplicate = lay['id'] in {v['id'] for v in layouts} or lay['name'] in names
        if duplicate:
            for n in range(1, 102):
                name = _copy_name(original['name'], n)
                if name not in names:
                    break
            # Stable between preview and commit; never overwrite someone else's UUID.
            lay['name'] = name
            ids = {v['id'] for v in layouts}
            for n in range(1, 102):
                candidate = uuid.uuid5(uuid.NAMESPACE_OID, signature + ':' + str(n)).hex
                if candidate not in ids:
                    break
            lay['id'] = candidate
            notices.append('本机同编号或同名；保留原布局，另存“' + name + '”')
        layouts.append(lay)
    else:
        lay = prior
        notices.append('本机已有相同布局；不覆盖现有图格')
    new = prior is None
    # Reread unresolved references, never replace a populated local pane on repeated import.
    for i, p in enumerate(original['panes']):
        if not new and not lay['panes'][i].get('pendingBinding'):
            continue
        b = p['binding']
        item = resolve(store, b)
        if new:
            lay['panes'][i] = {'timeframe': p['timeframe'], 'range': p['range'], 'item': item}
            if p.get('chartType'):
                lay['panes'][i]['chartType'] = p['chartType']
        elif item:
            lay['panes'][i]['item'] = item
        pane = lay['panes'][i]
        if b and not item:
            pane['pendingBinding'] = deepcopy(b)
            pending.append(
                f"图格 {i + 1} · {b['code']}（原{'动态源' if b['kind'] == 'manual' else '行情/信号'}未绑定）"
            )
        elif item:
            pane.pop('pendingBinding', None)
    if new or (prior and any(p.get('binding') for p in original['panes']) and lay.get('exchangeStamp')):
        lay['exchangeStamp'] = {'source': signature, 'local': _hash(portable(store, lay))}
    if new:
        validate_layout(lay)
    ld.setdefault('active', lay['id'])
    toolbar = ld.setdefault('toolbar', {})
    for k, v in value['toolbar'].items():
        if k not in toolbar:
            toolbar[k] = deepcopy(v)
        elif k == 'favorites':
            toolbar[k] = list(dict.fromkeys(toolbar[k] + v))
        elif toolbar[k] != v:
            notices.append('保留本机收藏工具栏位置/显隐，不替换')
    if value['star']:
        stars = toolbar.setdefault('favoriteLayouts', [])
        if lay['id'] not in stars:
            if len(stars) < 4:
                stars.append(lay['id'])
            else:
                notices.append('本机四个常用布局已满，导入布局可在菜单中使用')
    incoming = value['periods']
    if 'favorites' not in per:
        per['favorites'] = incoming
    elif set(per['favorites']) != set(incoming):
        per['favorites'] = [p for p in PERIODS if p in set(per['favorites']) | set(incoming)]
        notices.append('收藏周期取并集，不删除本机原有项目')
    for name, settings in value['templates'].items():
        target = name
        if target in templates and templates[target] != settings:
            for n in range(1, MAX_TEMPLATES + 2):
                target = _copy_name(name, n)
                if target not in templates or templates[target] == settings:
                    break
            notices.append(f'同名指标模板“{name}”保留，导入为“{target}”')
        templates[target] = settings
        template_names.append(target)
    _require(len(templates) <= MAX_TEMPLATES, '本机指标模板会超过上限，没有更改')
    payload = [ld, per, templates]
    expected = [d['revision'] for d in docs]
    _require(all(len(_json(x)) <= 1024 * 1024 for x in payload), '本机界面设置过大，没有更改')
    geometry = None
    if include_geometry is True and 'geometry' in value:
        from .layout_geometry import plan as geometry_plan

        geometry = geometry_plan(store, original, lay['id'], value['geometry'])
    return {
        'geometry': geometry,
        'expected': expected,
        'payload': payload,
        'id': lay['id'],
        'name': lay['name'],
        'notices': list(dict.fromkeys(notices)),
        'pending': pending,
        'templates': template_names,
        'digest': _hash([expected, payload, geometry]),
    }
