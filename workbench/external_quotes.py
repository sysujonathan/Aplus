"""Read-only external instruments for the desktop watch chart."""
from datetime import datetime, timedelta, timezone
import json
import math
from urllib.request import urlopen

BTC_CODE = 'binance.btcusdt'
BTC_NAME = 'BTC/USDT 现货'
ES_CODE = 'cme.es'
ES_NAME = 'E-mini 标普500期货主连'
EXTERNAL_WATCH_NAMES = {BTC_CODE: BTC_NAME, ES_CODE: ES_NAME}
PERIODS = {'1m': 'm1', '5m': 'm5', '15m': 'm15', '1h': 'm60', '4h': 'm240', '1d': 'daily'}
TIMEOUT = 6
LIMIT = 300
REST = 'https://data-api.binance.vision/api/v3/klines'
STREAM = ('wss://data-stream.binance.vision/stream?streams='
          + '/'.join(f'btcusdt@kline_{period}' for period in PERIODS))
DISPLAY_ZONE = timezone(timedelta(hours=8))


def watch_code(value):
    symbol = value.strip().upper() if isinstance(value, str) else ''
    if symbol in {'BTC', 'BTCUSDT', 'BTC/USDT', 'BINANCE:BTCUSDT', BTC_CODE.upper()}:
        return BTC_CODE
    if symbol in {'ES', 'ESMAIN', 'ESMAIN-US', ES_CODE.upper()}:
        return ES_CODE
    from .market import code_of
    return code_of(value)


def display_time(milliseconds):
    return datetime.fromtimestamp(int(milliseconds) / 1000, DISPLAY_ZONE).isoformat(timespec='seconds')


def candle(start, values, *, period='1m', end=None):
    opened, high, low, close, volume = map(float, values)
    if (not all(math.isfinite(n) for n in (opened, high, low, close, volume))
            or low <= 0 or volume < 0 or not low <= min(opened, close) <= max(opened, close) <= high):
        raise ValueError('Binance K线字段无效')
    stamp = display_time(start)
    row = dict(date=stamp[:10] if period == '1d' else stamp,
               open=opened, high=high, low=low, close=close, volume=volume)
    if end is not None:
        # The exchange end is inclusive (xx:xx:59.999); replay advances at the next second.
        row['closeDate'] = display_time(int(end) + 1)
    return row


def history(check, *, opener=urlopen):
    series = {}
    for period, unit in PERIODS.items():
        check()
        with opener(f'{REST}?symbol=BTCUSDT&interval={period}&limit={LIMIT}', timeout=TIMEOUT) as response:
            rows = json.load(response)
        if not rows or not isinstance(rows, list):
            raise ValueError('Binance 未返回K线')
        bars = {int(row[0]): candle(row[0], row[1:6], period=period, end=row[6]) for row in rows}
        series[unit] = [bars[key] for key in sorted(bars)]
    check()
    return series


def stream_update(message):
    event = json.loads(message)['data']
    bar = event['k']
    if event['e'] != 'kline' or event['s'] != 'BTCUSDT' or bar['i'] not in PERIODS:
        raise ValueError('Binance 推送的标的或周期不匹配')
    return (PERIODS[bar['i']], candle(bar['t'], (bar[k] for k in ('o', 'h', 'l', 'c', 'v')),
                                    period=bar['i'], end=bar['T']),
            display_time(event['E']))


def merge_candle(bars, bar):
    if bars and bar['date'] < bars[-1]['date']:
        return bars
    prior = bars if not bars or bar['date'] > bars[-1]['date'] else bars[:-1]
    return [*prior[-(LIMIT - 1):], bar]
