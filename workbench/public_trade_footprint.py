"""Read-only, bounded Binance spot footprint; no accounts, order routes or databases."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
import time
from urllib.request import HTTPRedirectHandler, build_opener

CODE = 'binance.btcusdt'
SOURCE = 'Binance BTCUSDT 现货 · 公共逐笔（交易所主动方）'
ORIGIN = 'https://data-api.binance.vision/api/v3/'
LIMIT = 1000
MAX_BODY = 400_000
UNIT_SECONDS = {'m1': 60, 'm5': 300, 'm15': 900, 'm60': 3600, 'm240': 14400, 'daily': 86400}
MAX_SAFE = 2**53 - 1
_DEC = re.compile(r'(?:0|[1-9]\d{0,11})(?:\.\d{1,12})?\Z')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('不使用交易所以外的重定向地址')


def _public_open(url, *, timeout):
    return build_opener(_NoRedirect()).open(url, timeout=timeout)


def _json(url, opener):
    with opener(url, timeout=6) as response:
        if response.geturl() != url:
            raise ValueError('交易所行情接口重定向，未使用其他来源')
        raw = response.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise ValueError('交易所响应超出大小限制')
    return json.loads(raw)


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name}无效')
    return value


def _number(text, name):
    if not isinstance(text, str) or not _DEC.fullmatch(text):
        raise ValueError(f'{name}不是有界十进制数')
    d = Decimal(text)
    if d <= 0:
        raise ValueError(f'{name}必须为正数')
    return d


def _units(d, step, name):
    n = d / step
    if n != n.to_integral_value() or n > MAX_SAFE:
        raise ValueError(f'{name}偏离交易所精度')
    return int(n)


def _fmt(value):
    # No binary float in reported price, volume, delta, POC or exported CSV.
    return format(value, 'f').rstrip('0').rstrip('.') if value.as_tuple().exponent < 0 else str(value)


def utc_ms(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


@dataclass(frozen=True)
class Fill:
    id: int
    ms: int
    price: int
    atoms: int
    buyer_maker: bool


@dataclass(frozen=True)
class Window:
    tick: Decimal
    atom: Decimal
    fetched: int
    rows: tuple[Fill, ...]
    duplicates: int


def load_window(*, opener=_public_open, clock=time.time):
    info = _json(ORIGIN + 'exchangeInfo?symbol=BTCUSDT', opener)
    symbols = info.get('symbols') if isinstance(info, dict) else None
    if not isinstance(symbols, list) or len(symbols) != 1:
        raise ValueError('交易所未证实该现货品种')
    spec = symbols[0]
    if not isinstance(spec, dict) or [spec.get(k) for k in ('symbol', 'baseAsset', 'quoteAsset')] != ['BTCUSDT', 'BTC', 'USDT'] or spec.get('isSpotTradingAllowed') is not True:
        raise ValueError('交易所标的或现货权限不符')
    ticks = [f.get('tickSize') for f in spec.get('filters', []) if isinstance(f, dict) and f.get('filterType') == 'PRICE_FILTER']
    if len(ticks) != 1:
        raise ValueError('交易所未返回唯一价格跳')
    tick = _number(ticks[0], '价格跳')
    precision = _integer(spec.get('baseAssetPrecision'), 0, 12, 'BTC 数量精度')
    atom = Decimal(1).scaleb(-precision)
    payload = _json(ORIGIN + f'trades?symbol=BTCUSDT&limit={LIMIT}', opener)
    fetched = int(clock() * 1000)
    if not isinstance(payload, list) or len(payload) > LIMIT:
        raise ValueError('交易所逐笔响应格式或笔数无效')
    rows = []
    duplicates = 0
    for raw in payload:
        if not isinstance(raw, dict) or type(raw.get('isBuyerMaker')) is not bool:
            raise ValueError('逐笔缺少交易所 maker 方向，不按价格推断')
        fill = Fill(_integer(raw.get('id'), 0, MAX_SAFE, '成交 ID'),
                    _integer(raw.get('time'), 0, min(fetched + 5000, MAX_SAFE), '成交时间'),
                    _units(_number(raw.get('price'), '成交价格'), tick, '成交价格'),
                    _units(_number(raw.get('qty'), '成交量'), atom, 'BTC 成交量'), raw['isBuyerMaker'])
        if rows:
            last = rows[-1]
            if fill == last:
                duplicates += 1
                continue
            if fill.id != last.id + 1 or fill.ms < last.ms:
                raise ValueError('逐笔 ID 缺口、冲突、倒序或时间回退；不能核实方向量')
        rows.append(fill)
    return Window(tick, atom, fetched, tuple(rows), duplicates)


def _levels(group, *, tick, atom, tick_span, ratio, stack_size):
    buckets = defaultdict(lambda: [0, 0])
    for fill in group:
        # isBuyerMaker=True means resting buyer, hence an aggressive sell.
        buckets[fill.price // tick_span][int(fill.buyer_maker)] += fill.atoms
    levels = []
    pocs = max((sum(sides) for sides in buckets.values()), default=0)
    up_run = down_run = 0
    prev = None
    for level, (buy, sell) in sorted(buckets.items()):
        below = buckets.get(level - 1)
        above = buckets.get(level + 1)
        up = bool(below and below[1] and buy * 100 > ratio * below[1])
        down = bool(above and above[0] and sell * 100 > ratio * above[0])
        if prev is None or level != prev + 1:
            up_run = down_run = 0
        up_run = up_run + 1 if up else 0
        down_run = down_run + 1 if down else 0
        levels.append(dict(price=_fmt(level * tick_span * tick),
                           lastPrice=_fmt(((level + 1) * tick_span - 1) * tick),
                           buy=_fmt(buy * atom), sell=_fmt(sell * atom),
                           total=_fmt((buy + sell) * atom), delta=_fmt((buy - sell) * atom),
                           poc=(buy + sell == pocs), up=up, down=down, stackUp=False, stackDown=False))
        for run, key in ((up_run, 'stackUp'), (down_run, 'stackDown')):
            if stack_size and run >= stack_size:
                for row in levels[-stack_size:]:
                    row[key] = True
        prev = level
    return levels


def project(window, unit, cutoff, tick_span=1, ratio=300, stack_size=0):
    if not isinstance(unit, str) or unit not in UNIT_SECONDS:
        raise ValueError('请选择已有 BTC 分钟、小时或日周期')
    span = _integer(tick_span, 1, 100_000, '每档跳数')
    ratio = _integer(ratio, 100, 2000, '失衡阈值')
    if type(stack_size) is not int or not (stack_size == 0 or 2 <= stack_size <= 96):
        raise ValueError('连续失衡档数无效')
    if cutoff is not None:
        _integer(cutoff, 0, MAX_SAFE, '回放截止')
    deadline = min(window.fetched, cutoff) if cutoff is not None else window.fetched
    rows = [f for f in window.rows if f.ms <= deadline]
    result = dict(source=SOURCE, symbol=CODE, unit=unit, tick=_fmt(window.tick), volumeUnit='BTC',
                  fetchedUTC=utc_ms(window.fetched) if cutoff is None else None,
                  cutoffUTC=utc_ms(deadline) if cutoff is not None else None,
                  count=len(rows), levels=[], bars=[], state='empty' if not rows else 'partial-window')
    if not rows:
        return result
    first, last = rows[0], rows[-1]
    result.update(firstId=first.id, lastId=last.id, firstUTC=utc_ms(first.ms), lastUTC=utc_ms(last.ms), intervalBound='局部窗口',
                  ageAtReadMs=max(0, window.fetched - last.ms) if cutoff is None else None,
                  duplicates=window.duplicates if cutoff is None else None)
    kwargs = dict(tick=window.tick, atom=window.atom, tick_span=span, ratio=ratio, stack_size=stack_size)
    result['levels'] = _levels(rows, **kwargs)
    seconds = UNIT_SECONDS[unit] * 1000
    by_bar = defaultdict(list)
    for fill in rows:
        by_bar[fill.ms // seconds * seconds].append(fill)
    for opened, group in by_bar.items():
        buys = sum(f.atoms for f in group if not f.buyer_maker)
        sells = sum(f.atoms for f in group if f.buyer_maker)
        # Strict bracketing proves the complete interval from contiguous exchange IDs.
        # Neither the first nor the truncated terminal candle has this guarantee.
        complete = first.ms < opened and last.ms >= opened + seconds
        result['bars'].append(dict(start=opened, openUTC=utc_ms(opened), endUTC=utc_ms(opened + seconds),
            complete=complete, count=len(group), buy=_fmt(buys * window.atom), sell=_fmt(sells * window.atom),
            delta=_fmt((buys - sells) * window.atom), levels=_levels(group, **kwargs)))
    return result
