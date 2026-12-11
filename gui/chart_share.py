"""Portable, read-only quote snapshots. No HTML imports, service login, or Store writes."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, time, timezone, timedelta
from functools import lru_cache
from hashlib import sha256
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
import hmac
import json
import math
import os
import re

FORMAT = 'aplus.chart-snapshot/1'
MAX_ROWS = 2000
MAX_BYTES = 1024 * 1024
CN = timezone(timedelta(hours=8))
PERIODS = {'m1', 'm5', 'm15', 'm30', 'm60', 'm240', 'daily', 'weekly', 'monthly'}
SOURCES = {'baostock', 'tickflow', 'tencent', '腾讯分钟行情', '腾讯日线', 'binance', 'csv', '本地csv'}
BASES = {'前复权', '后复权', '不复权', 'qfq', 'hfq', 'raw', 'none', '现货'}
SYMBOL = re.compile(r'(?:sh|sz|bj)\.\d{6}|binance\.btcusdt', re.ASCII)
FIELD_NAMES = {'format', 'symbol', 'period', 'source', 'basis', 'zone', 'producer',
               'mode', 'cutoff', 'rows'}


def _encoded(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _fail(message='快照数据或格式不受支持'):
    raise ValueError(message)


def _time(value, *, day_end=False, require_offset=False):
    if not isinstance(value, str) or not re.fullmatch(
        r'\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?', value, re.ASCII
    ):
        _fail('快照时间无效')
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if require_offset and dt.tzinfo is None:
        _fail('快照截止时间缺少时区')
    if len(value) == 10 and day_end:
        dt = datetime.combine(dt.date(), time(23, 59, 59))
    return dt.replace(tzinfo=CN) if dt.tzinfo is None else dt.astimezone(CN)


@lru_cache(maxsize=1)
def _producer():
    from workbench.release_identity import read_identity
    try:
        value = read_identity()
        return f"{value['version']}@{value['commit']}"
    except (OSError, AttributeError, KeyError, ValueError, TypeError):
        # A source checkout is not an installed build. This is the exporter
        # version, never a guessed version number from the release catalogue.
        return 'source-exporter@' + sha256(Path(__file__).read_bytes()).hexdigest()


def _prices(values):
    if len(values) != 4 or any(type(n) not in (int, float) or not 0 < n <= 1e15 for n in values):
        _fail('快照含无效价格')
    o, h, l, c = values
    if not l <= min(o, c) <= max(o, c) <= h:
        _fail('快照开高低收关系无效')


def _validate(d):
    if type(d) is not dict or set(d) != FIELD_NAMES or d.get('format') != FORMAT:
        _fail()
    if (not isinstance(d['symbol'], str) or not SYMBOL.fullmatch(d['symbol'])
            or d['period'] not in PERIODS or d['source'] not in SOURCES or d['basis'] not in BASES
            or d['zone'] != 'UTC+08:00' or d['mode'] not in ('回放', '历史行情')
            or not isinstance(d['producer'], str) or not re.fullmatch(
                r'(?:source-exporter@[a-f0-9]{64}|\d{4}\.\d{2}\.\d{2}\.\d{1,4}@[a-f0-9]{40})', d['producer'])):
        _fail()
    cutoff = _time(d['cutoff'], require_offset=True)
    if not isinstance(d['rows'], list) or not 0 < len(d['rows']) <= MAX_ROWS:
        _fail('快照数据量不在支持范围内')
    previous_date = previous_close = None
    for r in d['rows']:
        if not isinstance(r, list) or len(r) != 8:
            _fail()
        dt = _time(r[0])
        closed = _time(r[1], require_offset=True)
        if (previous_date is not None and (dt <= previous_date or closed <= previous_close)) or closed > cutoff:
            _fail('快照时间倒序、重复或超过截止时刻')
        previous_date, previous_close = dt, closed
        _prices(r[2:6])
        amount, quality = r[6:]
        if quality not in ('完整', '部分', '缺失') or not (
                (quality == '缺失' and amount is None) or
                (quality != '缺失' and type(amount) in (int, float) and 0 <= amount <= 1e30)):
            _fail('快照成交量口径无效')
    return d


def _closed_at(boot, row, unit):
    if boot.get('externalMarket'):
        return _time(row['closeDate'], require_offset=True) if row.get('closeDate') else None
    if unit.startswith('m') and unit != 'monthly':
        return _time(row['date'])
    boundary = (boot.get('seriesCloseDates') or {}).get(unit, {}).get(row['date'])
    if not isinstance(boundary, str) or len(boundary) != 10:
        return None
    # The day alone at midnight is NOT a confirmed Shanghai market close.
    return datetime.combine(_time(boundary).date(), time(15), tzinfo=CN)


def capture(boot, spec, now, producer=None):
    """Take values from the host feed, not a screenshot or JS-supplied prices."""
    if type(spec) is not dict or set(spec) != {'unit', 'dates', 'replay'}:
        _fail('快照请求无效')
    unit, requested, replay = spec['unit'], spec['dates'], spec['replay']
    if unit not in PERIODS or not isinstance(requested, list) or not 0 < len(requested) <= MAX_ROWS:
        _fail('当前图格没有可保存的行情或超过 2000 根')
    keys = set()
    for stamp in requested:
        _time(stamp)
        if stamp in keys:
            _fail('图格行情日期重复')
        keys.add(stamp)
    if now.tzinfo is None:
        _fail('快照时钟缺少时区')
    edge = now.astimezone(CN) if replay is None else min(_time(replay, day_end=True), now.astimezone(CN))
    symbol = boot.get('symbol')
    minute = unit.startswith('m') and unit != 'monthly'
    live = boot.get('live') or {}
    source = str(live.get('source') if minute else boot.get('source')).casefold()
    basis = live.get('adjustment') if minute else boot.get('adjustment')
    if minute and source == '腾讯分钟行情' and not basis:
        basis = '不复权'
    if source not in SOURCES or basis not in BASES or not isinstance(symbol, str) or not SYMBOL.fullmatch(symbol):
        _fail('该标的、来源或复权口径尚未支持固定快照，未导出')
    series = (boot.get('series') or {}).get(unit) or []
    # Page-back for minute candles may extend minuteHistory before series.
    book = {r['date']: r for r in (boot.get('minuteHistory') or {}).get(unit, [])}
    book.update((r['date'], r) for r in series)
    if not book:
        _fail('没有可核对的原始行情')
    terminal = max(book)
    daily = {r['date'] for r in boot.get('series', {}).get('daily', ()) if not r.get('forming')}
    rows = []
    for stamp in requested:
        r = book.get(stamp)
        if not r or r.get('forming') or r.get('reference') or r.get('closeIsReference'):
            continue
        closed = _closed_at(boot, r, unit)
        if closed is None or closed > edge:
            continue
        if (minute or boot.get('externalMarket')) and stamp == terminal:
            # A stale last frame is never promoted from forming to confirmed
            # simply because the recipient's wall clock later passed its end.
            continue
        if not boot.get('externalMarket') and unit in ('weekly', 'monthly') and closed.date().isoformat() not in daily:
            continue  # period label alone is not evidence of its final trading day
        price = [r.get(n) for n in ('open','high','low','close')]
        _prices(price)
        vol = r.get('volume')
        known = type(vol) in (int, float) and math.isfinite(vol) and vol >= 0
        rows.append([stamp, closed.isoformat(), *price, vol if known else None,
                     ('部分' if r.get('volumePartial') else '完整') if known else '缺失'])
    if not rows:
        _fail('当前可见范围内没有可核对的已收盘行情；不会以实时参考或未来行情代替')
    return _validate(dict(format=FORMAT, symbol=symbol, period=unit, source=source, basis=basis,
                          zone='UTC+08:00', producer=producer or _producer(),
                          mode='回放' if replay is not None else '历史行情',
                          cutoff=edge.isoformat() if replay is not None else rows[-1][1], rows=rows))


def _digest(data):
    return sha256(_encoded(data)).hexdigest()


def _pack(data):
    return _encoded({'snapshot': data, 'sha256': _digest(data)})


def unpack(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        _fail('快照包超过大小限制')
    def unique(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            _fail('快照包包含重复字段')
        return d
    try:
        pkg = json.loads(raw.decode('utf-8'), object_pairs_hook=unique,
                         parse_constant=lambda _: _fail('快照含非法数字'))
        if type(pkg) is not dict or set(pkg) != {'snapshot', 'sha256'}:
            _fail()
        d = _validate(pkg['snapshot'])
        if (type(pkg['sha256']) is not str or not re.fullmatch(r'[a-f0-9]{64}', pkg['sha256'])
                or not hmac.compare_digest(_digest(d), pkg['sha256'])):
            _fail('内容摘要不符，不能打开这份快照')
        return d
    except (TypeError, KeyError, UnicodeError, RecursionError, OverflowError, json.JSONDecodeError):
        raise ValueError('无法读取该快照；只支持受限的行情数据包') from None


LABELS = {'m1': '1 分钟', 'm5': '5 分钟', 'm15': '15 分钟', 'm30': '30 分钟',
          'm60': '1 小时', 'm240': '4 小时', 'daily': '日线', 'weekly': '周线', 'monthly': '月线'}


def render(d):
    """One static HTML representation for both sender preview and recipient."""
    rows = d['rows']
    header = ' · '.join(escape(v) for v in (d['symbol'], LABELS[d['period']], d['source'], d['basis']))
    low, high = min(r[4] for r in rows), max(r[3] for r in rows)
    def y(v):
        return 77 - (v - low) * 64 / (high - low) if high != low else 45
    step = 680 / len(rows)
    # The SVG contains validated numbers only. Raw source, account text, chart
    # overlays, broker details, images and personal layouts never enter it.
    bars = []
    for i, (_, _, o, h, l, c, _, _) in enumerate(rows):
        x = 10 + (i + .5) * step
        col = '#a73930' if c >= o else '#196950'
        bars.append(f'<path stroke="{col}" d="M{x:.3f},{y(h):.3f}V{y(l):.3f}"/>'
                    f'<path stroke="{col}" stroke-width="{min(12,step*.68):.3f}" '
                    f'd="M{x:.3f},{y(o):.3f}v{(y(c)-y(o)) or .65:.3f}"/>')
    trs = ''.join('<tr>' + ''.join('<td>' + (escape(str(v)) if v is not None else '—') + '</td>'
                                    for v in [r[0], *r[2:]]) + '</tr>' for r in rows)
    digest = _digest(d)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
            'base-uri \'none\'; form-action \'none\'"><title>Aplus · 固定行情快照</title>'
            '<style>body{font:15px/1.55 system-ui,sans-serif;color:#203040;background:#fcfcfa;'
            'max-width:64rem;margin:2rem auto;padding:0 1rem}h1{font-size:1.6rem}small,code{overflow-wrap:anywhere}'
            'table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ddd;padding:.35em;text-align:right}'
            'th:first-child,td:first-child{text-align:left}details{overflow:auto}summary{cursor:pointer;font-weight:bold}'
            'svg{width:100%;min-height:6em}code{font-size:.8em}</style></head><body>'
            f'<h1>固定行情快照</h1><p><b>{header}</b></p><p>{escape(d["mode"])}截止：{escape(d["cutoff"])}'
            f'<br>数据区间：{escape(rows[0][0])} 至 {escape(rows[-1][0])}（{len(rows)} 根已核对基础 K 线；'
            f'{escape(d["zone"])}）</p><svg viewBox="0 0 700 88" role="img" aria-label="区间基础 K 线">'
            + ''.join(bars) + '</svg><details open><summary>逐柱 OHLC 与成交量</summary>'
            '<table><thead><tr><th>行情时间</th><th>开</th><th>高</th><th>低</th><th>收</th><th>量</th><th>量口径</th></tr>'
            f'</thead><tbody>{trs}</tbody></table></details><p><small>只包含基础行情，不含账户、账本、策略、绘图、'
            '未确认尾柱或实时参考。副本离线可读，无法通过 Aplus 撤回。请只向有权获取该行情的人提供。</small></p>'
            f'<p><small>生成端：{escape(d["producer"])}<br>数据摘要 SHA-256：<code>{digest}</code>'
            '（用于核对内容，不是签名）</small></p></body></html>')


def _write(path, raw):
    path = Path(path)
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix='.aplus-snapshot-', delete=False) as out:
            tmp = Path(out.name)
            out.write(raw)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class SnapshotUI:
    """Native file selection only; never accept a remote path or markup from JS."""
    def __init__(self, bridge, embedded, choose, clock=None):
        self.bridge, self.embedded, self.choose = bridge, embedded, choose
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.pending = None
        self.lock = RLock()

    def _current(self, token):
        if self.embedded:
            self.bridge._check_token(token)
            current = self.bridge.current
            if current is None or self.bridge.busy:
                _fail('活动图已切换，请重新预览快照')
            return current
        return self.bridge

    def _set(self, data, token):
        self.pending = (_digest(data), data, token)
        return {'ok': True, 'sha': self.pending[0], 'html': render(data)}

    def preview_chart_share(self, spec, token=None):
        with self.lock, (self.bridge._lock if self.embedded else nullcontext()):
            cur = self._current(token)
            with cur._write_lock:
                return self._set(capture(cur.boot, spec, self.clock()), token)

    def open_chart_share(self, token=None):
        self._current(token)
        paths = self.choose('open', '')
        if not paths:
            return {'ok': False}
        with Path(paths[0]).open('rb') as f:
            data = unpack(f.read(MAX_BYTES + 1))
        with self.lock, (self.bridge._lock if self.embedded else nullcontext()):
            self._current(token)
            return self._set(data, token)

    def save_chart_share(self, digest, kind, token=None):
        if kind not in ('html', 'apchart'):
            _fail()
        with self.lock:
            self._current(token)
            if not self.pending or (self.pending[0], self.pending[2]) != (digest, token):
                _fail('预览已改变，请重新打开')
            data = self.pending[1]
        paths = self.choose(kind, f"Aplus-{data['symbol']}-{data['rows'][-1][0][:10]}.{kind}")
        if not paths:
            return {'ok': False}
        path = Path(paths[0])
        if path.suffix.lower() != '.' + kind:
            _fail('请保留快照文件后缀')
        with self.lock, (self.bridge._lock if self.embedded else nullcontext()):
            self._current(token)
            if not self.pending or self.pending[0] != digest:
                _fail('预览已改变，未写入文件')
            _write(path, render(data).encode('utf-8') if kind == 'html' else _pack(data))
        return {'ok': True}
