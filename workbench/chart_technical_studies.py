"""Shared technical-study settings and closed-bar series for local alerts."""

from datetime import date, timedelta
from functools import lru_cache
import math
import re

import pandas as pd

from .exchange_calendar import is_trading_day
from .chart_indicators import EMA_SOURCES, price_source


STUDY_INPUTS = {
    'rsi': dict(length=14, source='close', divergence=False, pivotLeft=5, pivotRight=5, pivotMin=5, pivotMax=60),
    'macd': dict(fast=12, slow=26, signal=9, source='close', method='ema', signalMethod='ema'),
    'atr': dict(length=14, method='rma'),
    'cci': dict(length=20, source='close'),
    'stochastic': dict(length=14, smooth=3, signal=3),
    'sma': dict(length=9, source='close'),
    'wma': dict(length=9, source='close'),
    'bollinger': dict(length=20, source='close', factor=2),
    'obv': {}, 'mfi': dict(length=14), 'dmi': dict(length=14, smooth=14),
    'williams': dict(length=14),
    'stochRsi': dict(length=14, window=14, smooth=3, signal=3, source='close'),
    'supertrend': dict(length=10, factor=3),
    'ichimoku': dict(conversion=9, base=26, spanB=52, displacement=26),
    'dailyPivots': {}, 'weeklyPivots': {}, 'monthlyPivots': {},
}
STUDY_STYLE = {
    'rsi': frozenset(('lower', 'upper')),
    'macd': frozenset(('signalColor',)),
    'atr': frozenset(),
    'cci': frozenset(),
    'stochastic': frozenset(('lower', 'upper', 'signalColor')),
    **{k: frozenset(('signalColor',)) for k in ('bollinger', 'dmi', 'stochRsi', 'supertrend', 'ichimoku')},
}
STUDY_COMMON = frozenset(('enabled', 'color', 'timeframe', 'waitClose', 'paneOrder', 'collapsed', 'scalePct'))
STUDY_PERIODS = frozenset(('chart', 'm1', 'm5', 'm15', 'm30', 'm60', 'm240', 'daily', 'weekly', 'monthly'))
STUDY_PLOTS = {
    'rsi': ('value', 'divergence'),
    'macd': ('main', 'signal', 'histogram'),
    'atr': ('value',),
    'cci': ('value',),
    'stochastic': ('k', 'd'),
    **{k: ('value',) for k in ('sma', 'wma', 'obv', 'mfi', 'williams')},
    'bollinger': ('basis', 'upper', 'lower'), 'dmi': ('adx', 'plus', 'minus'),
    'stochRsi': ('k', 'd'), 'supertrend': ('up', 'down'),
    'ichimoku': ('conversion', 'base', 'a', 'b', 'lag'),
    **{k: ('p','r1','s1','r2','s2','r3','s3','r4','s4','r5','s5')
       for k in ('dailyPivots', 'weeklyPivots', 'monthlyPivots')},
}
RSI_DIVERGENCE_CONDITIONS = {'rsi_bullish_divergence': 'bullish', 'rsi_bearish_divergence': 'bearish'}


def _valid_field(kind, key, value):
    if kind in ('ichimoku', 'dailyPivots', 'weeklyPivots', 'monthlyPivots') and key in ('timeframe', 'waitClose'):
        return value == 'chart' if key == 'timeframe' else value is True
    if key in ('enabled', 'waitClose', 'divergence', 'collapsed'):
        return type(value) is bool
    if key in ('color', 'signalColor'):
        return isinstance(value, str) and bool(re.fullmatch(r'#[0-9a-fA-F]{6}', value))
    if key in ('lower', 'upper'):
        return type(value) is int and 0 <= value <= 100
    if key in ('pivotLeft', 'pivotRight'):
        return type(value) is int and 1 <= value <= 50
    if key == 'paneOrder':
        return type(value) is int and 1 <= value <= 64
    if key == 'scalePct':
        return type(value) is int and 25 <= value <= 400
    if key == 'factor':
        return type(value) in (int, float) and math.isfinite(value) and .01 <= value <= 50
    if key in ('window', 'length', 'fast', 'slow', 'signal', 'smooth', 'pivotMin', 'pivotMax',
               'conversion', 'base', 'spanB', 'displacement'):
        return type(value) is int and 1 <= value <= 500
    if not isinstance(value, str):
        return False
    if key == 'timeframe':
        return value in STUDY_PERIODS
    if key == 'source':
        return value in EMA_SOURCES and value != 'volume'
    if key == 'method' and kind == 'atr':
        return value in ('rma', 'sma', 'ema', 'wma')
    return key in ('method', 'signalMethod') and value in ('ema', 'sma')


def valid_technical_studies(studies):
    if studies is None:
        return True
    if not isinstance(studies, dict) or studies.keys() - STUDY_INPUTS.keys():
        return False
    for kind, options in studies.items():
        fields = STUDY_INPUTS[kind].keys() | STUDY_STYLE.get(kind, frozenset()) | STUDY_COMMON
        if not isinstance(options, dict) or options.keys() - fields:
            return False
        if not all(_valid_field(kind, key, value) for key, value in options.items()):
            return False
        if kind == 'macd' and options.get('fast', 12) >= options.get('slow', 26):
            return False
        if kind in ('rsi', 'stochastic'):
            lower, upper = (30, 70) if kind == 'rsi' else (20, 80)
            if options.get('lower', lower) >= options.get('upper', upper):
                return False
        if kind == 'rsi' and options.get('pivotMin', 5) > options.get('pivotMax', 60):
            return False
    return True


def technical_alert_study(study):
    if not isinstance(study, dict) or study.keys() != {'kind', 'plot', 'settings'}:
        raise ValueError('指标提醒需要有效的指标和参数')
    kind, plot, settings = (study[key] for key in ('kind', 'plot', 'settings'))
    if (not isinstance(kind, str) or plot not in STUDY_PLOTS.get(kind, ())
            or not valid_technical_studies({kind: settings})):
        raise ValueError('指标提醒的指标、曲线或参数无效')
    if plot == 'divergence' and settings.get('divergence') is not True:
        raise ValueError('请先启用 RSI 背离计算')
    return dict(kind=kind, plot=plot,
                settings={key: settings.get(key, default) for key, default in STUDY_INPUTS[kind].items()})


def valid_study_threshold(kind, value):
    if not math.isfinite(value):
        return False
    if kind in ('rsi', 'stochastic', 'mfi', 'dmi', 'stochRsi'):
        return 0 <= value <= 100
    if kind == 'williams':
        return -100 <= value <= 0
    return kind != 'atr' or value >= 0


def _moving(values, length, method):
    if method == 'ema':
        return values.ewm(span=length, adjust=False, ignore_na=True).mean().where(values.notna())
    if method == 'sma':
        return values.rolling(length).mean()
    if method == 'wma':
        weights = list(range(1, length+1))
        total = sum(weights)
        return values.rolling(length).apply(
            lambda window: sum(value*weight for value, weight in zip(window, weights)) / total, raw=True)
    # Wilder RMA starts with a full arithmetic-mean window, then skips gaps.
    seeds = values.rolling(length).mean().to_numpy()
    previous = math.nan
    result = []
    for index, value in enumerate(values):
        if pd.isna(value):
            result.append(math.nan)
            continue
        previous = (seeds[index] if pd.isna(previous)
                    else previous*(1-1/length) + value/length)
        result.append(previous)
    return pd.Series(result, index=values.index, dtype=float)


def _cci_window(values):
    first = values[0]
    offsets = values-first
    mean = offsets.mean()
    denominator = .015*abs(offsets-mean).mean()
    return (offsets[-1]-mean)/denominator if denominator > 0 else math.nan


def _price_valid(frame):
    return (frame.high.map(math.isfinite) & frame.low.map(math.isfinite)
            & frame.close.between(frame.low, frame.high))


def _volume(frame):
    missing = pd.Series(math.nan, index=frame.index, dtype=float)
    values = pd.to_numeric(frame.get('volume', missing), errors='coerce')
    valid = values.ge(0) & values.lt(math.inf)
    for flag in ('volumePartial', 'volume_partial'):
        if flag in frame:
            valid &= ~frame[flag].eq(True)
    return values.where(valid)


def _obv(frame):
    volume = _volume(frame)
    change = frame.close.diff()
    signed = volume.where(change.gt(0), -volume.where(change.lt(0), 0.0))
    # Initial zero is an explicit relative origin, not a volume observation.
    return signed.cumsum().where((volume.notna() & frame.close.map(math.isfinite)).cummin())


def _mfi(frame, length):
    price = ((frame.high + frame.low + frame.close)/3).where(_price_valid(frame))
    flow = price * _volume(frame)
    change = price.diff()
    positive = flow.where(change.gt(0), 0.0).where(flow.notna() & change.notna()).rolling(length).sum()
    negative = flow.where(change.lt(0), 0.0).where(flow.notna() & change.notna()).rolling(length).sum()
    total = positive + negative
    return (100 * positive / total.where(total.gt(0))).clip(0, 100)


def _dmi(frame, settings, plot):
    up, down = frame.high.diff(), -frame.low.diff()
    valid = _price_valid(frame)
    pairs = valid & valid.shift(fill_value=False)
    previous = frame.close.shift()
    tr = pd.concat((frame.high-frame.low, (frame.high-previous).abs(), (frame.low-previous).abs()), axis=1).max(axis=1)
    avg = lambda values: _moving(values.where(pairs), settings['length'], 'rma')
    ranges = avg(tr)
    plus = 100*avg(up.where(up.gt(down) & up.gt(0), 0.0))/ranges.where(ranges.gt(0))
    minus = 100*avg(down.where(down.gt(up) & down.gt(0), 0.0))/ranges.where(ranges.gt(0))
    if plot in ('plus', 'minus'):
        return plus if plot == 'plus' else minus
    total = plus+minus
    dx = (100*(plus-minus).abs()/total.where(total.ne(0))).mask(total.eq(0), 0.0)
    return _moving(dx, settings['smooth'], 'rma')


def _supertrend(frame, settings, plot):
    length, factor = settings['length'], settings['factor']
    upper = lower = previous = atr = math.nan
    count, seed, bullish, values = 0, 0.0, False, []
    for row, valid in zip(frame.itertuples(index=False), _price_valid(frame), strict=True):
        plotted = math.nan
        if not valid:
            upper = lower = previous = atr = math.nan
            count, seed, bullish = 0, 0.0, False
        else:
            span = row.high-row.low
            if math.isfinite(previous):
                span = max(span, abs(row.high-previous), abs(row.low-previous))
            if math.isfinite(atr):
                atr = (atr*(length-1)+span)/length
            else:
                seed += span
                count += 1
                if count == length:
                    atr = seed / count
            if math.isfinite(atr):
                middle = (row.high+row.low)/2
                bu, bl = middle+factor*atr, middle-factor*atr
                first = not math.isfinite(upper)
                upper = bu if first or bu < upper or previous > upper else upper
                lower = bl if first or bl > lower or previous < lower else lower
                bullish = not first and (row.close >= lower if bullish else row.close > upper)
                plotted = lower if bullish else upper
            previous = row.close
        values.append(plotted if bullish == (plot == 'up') else math.nan)
    return pd.Series(values, index=frame.index, dtype=float)


def mainland_symbol(code):
    """Shanghai/Shenzhen/Beijing exchange identifiers; no overseas calendar guesses."""
    return bool(re.fullmatch(r'(?:sh|sz|bj)\.[0-9]{6}', str(code).lower()))


def _ichimoku(frame, cfg, plot):
    valid = _price_valid(frame)
    if 'forming' in frame:
        valid &= ~frame.forming.eq(True).fillna(False)

    def midpoint(n):
        return (frame.high.where(valid).rolling(n).max() + frame.low.where(valid).rolling(n).min()) / 2
    # A lagging curve is drawn backwards, but the alert belongs to its originating close.
    if plot == 'lag':
        return frame.close.where(valid)
    if plot == 'conversion':
        return midpoint(cfg['conversion'])
    if plot == 'base':
        return midpoint(cfg['base'])
    origin = ((midpoint(cfg['conversion']) + midpoint(cfg['base'])) / 2 if plot == 'a'
              else midpoint(cfg['spanB']))
    return origin.shift(cfg['displacement']-1)


PIVOT_KINDS = ('dailyPivots', 'weeklyPivots', 'monthlyPivots')


@lru_cache(maxsize=1024)
def _prior_sessions(monday):
    for back in range(1, 9):
        sessions = []
        for weekday in range(5):
            d = monday + timedelta(days=weekday - 7*back)
            opened = is_trading_day(d)
            if opened is None:
                return None
            if opened:
                sessions.append(d)
        if sessions:
            return sessions
    return None


@lru_cache(maxsize=1024)
def _prior_day_session(stamp):
    for back in range(1, 31):
        d = stamp - timedelta(days=back)
        opened = is_trading_day(d)
        if opened is None:
            return None
        if opened:
            return [d]
    return None


@lru_cache(maxsize=1024)
def _prior_month_sessions(year, month):
    for back in range(1, 4):
        total = year*12 + month - 1 - back
        y, m = divmod(total, 12)
        m += 1
        first = date(y, m, 1)
        following = date(y + (m == 12), m % 12 + 1, 1)
        sessions = []
        d = first
        while d < following:
            opened = is_trading_day(d)
            if opened is None:
                return None
            if opened:
                sessions.append(d)
            d += timedelta(days=1)
        if sessions:
            return sessions
    return None


def _pivot_group(kind, stamp):
    if kind == 'dailyPivots':
        return stamp, _prior_day_session(stamp)
    if kind == 'monthlyPivots':
        return (stamp.year, stamp.month), _prior_month_sessions(stamp.year, stamp.month)
    monday = stamp - timedelta(days=stamp.weekday())
    return monday, _prior_sessions(monday)


def _pivots(frame, plot, kind):
    """Only an earlier complete exchange period can feed the current one.

    Daily pivots use the immediately preceding session, weekly pivots the
    preceding exchange week and monthly pivots the preceding calendar month;
    every open session of that period must be present and confirmed.
    """
    result, known = [], {}
    last = group = levels = None
    for row in frame.itertuples(index=False):
        try:
            stamp = date.fromisoformat(row.date)
            if stamp.isoformat() != row.date:
                raise ValueError
        except (AttributeError, ValueError, TypeError):
            known.clear()
            group = levels = None
            result.append(math.nan)
            continue
        if last and stamp < last:
            known.clear()
            group = levels = None
        current, sessions = _pivot_group(kind, stamp)
        if current != group:
            group, levels = current, None
            if sessions and len(known) == len(sessions) and all(known.get(d) is not None for d in sessions):
                basis = [known[d] for d in sessions]
                h,l,c = max(r.high for r in basis), min(r.low for r in basis), basis[-1].close
                p = (h+l+c)/3
                levels = dict(zip(STUDY_PLOTS[kind], (
                    p,2*p-l,2*p-h,p+h-l,p-h+l,2*p+h-2*l,2*p-2*h+l,
                    3*p+h-3*l,3*p-3*h+l,4*p+h-4*l,4*p-4*h+l), strict=True))
            known.clear()
        anchor = (last is None or stamp > last) and is_trading_day(stamp) is True
        valid = (anchor and all(math.isfinite(v) for v in (row.high, row.low, row.close))
                 and row.low <= row.close <= row.high and not (pd.notna(getattr(row, 'forming', None)) and row.forming))
        known[stamp] = row if valid else None
        last = max(stamp,last) if last else stamp
        result.append(levels[plot] if anchor and levels else math.nan)
    return pd.Series(result, index=frame.index, dtype=float)


def technical_alert_values(frame, study):
    """Match the chart's display calculations on a verified, exposed OHLC prefix."""
    kind, plot, settings = (study[key] for key in ('kind', 'plot', 'settings'))
    if kind == 'ichimoku':
        return _ichimoku(frame, settings, plot)
    if kind in PIVOT_KINDS:
        return _pivots(frame, plot, kind)
    if kind == 'atr':
        previous = frame.close.shift()
        span = pd.concat([frame.high-frame.low, (frame.high-previous).abs(),
                          (frame.low-previous).abs()], axis=1).max(axis=1)
        span = span.where(frame.low.notna() & frame.high.ge(frame.low))
        return _moving(span, settings['length'], settings['method'])
    if kind == 'stochastic':
        length = settings['length']
        low, high = frame.low.rolling(length).min(), frame.high.rolling(length).max()
        span = (high-low).where(high>low)
        k = _moving((frame.close-low)/span*100, settings['smooth'], 'sma')
        return k if plot == 'k' else _moving(k, settings['signal'], 'sma')
    if kind == 'obv':
        return _obv(frame)
    if kind == 'mfi':
        return _mfi(frame, settings['length'])
    if kind == 'dmi':
        return _dmi(frame, settings, plot)
    if kind == 'supertrend':
        return _supertrend(frame, settings, plot)
    if kind == 'williams':
        n = settings['length']
        valid = frame.high.notna() & frame.low.notna() & frame.high.ge(frame.low)
        high, low = frame.high.where(valid).rolling(n).max(), frame.low.where(valid).rolling(n).min()
        return 100*(frame.close-high)/(high-low).where(high.gt(low))
    prices = price_source(frame, settings['source']).astype(float)
    if kind in ('sma', 'wma'):
        return _moving(prices, settings['length'], kind)
    if kind == 'bollinger':
        rolling = prices.rolling(settings['length'])
        mid = rolling.mean()
        if plot == 'basis':
            return mid
        width = settings['factor']*rolling.std(ddof=0)
        return mid + width if plot == 'upper' else mid - width
    if kind in ('rsi', 'stochRsi'):
        change = prices.diff()
        gain = _moving(change.clip(lower=0), settings['length'], 'rma')
        loss = _moving(-change.clip(upper=0), settings['length'], 'rma')
        rsi = (100-100/(1+gain/loss)).mask((gain==0) & (loss==0), 50)
        if kind == 'rsi':
            return rsi
        rolling = rsi.rolling(settings['window'])
        low, high = rolling.min(), rolling.max()
        k = (100*(rsi-low)/(high-low).where(high.gt(low))).rolling(settings['smooth']).mean()
        return k if plot == 'k' else k.rolling(settings['signal']).mean()
    if kind == 'cci':
        return prices.rolling(settings['length']).apply(_cci_window, raw=True)
    fast = _moving(prices, settings['fast'], settings['method'])
    slow = _moving(prices, settings['slow'], settings['method'])
    difference = fast-slow
    if plot == 'main':
        return difference
    signal = _moving(difference, settings['signal'], settings['signalMethod'])
    return signal if plot == 'signal' else difference-signal


def rsi_divergences(frame, values, settings):
    """Return confirmed pivots and their detection bars on the supplied prefix."""
    values = values.to_numpy()
    lows, highs = frame.low.to_numpy(), frame.high.to_numpy()
    left, right = settings['pivotLeft'], settings['pivotRight']
    distance_min, distance_max = settings['pivotMin'], settings['pivotMax']
    previous = {}
    found = []
    for pivot in range(left, len(values)-right):
        value = values[pivot]
        if not math.isfinite(value):
            continue
        neighbors = [values[index] for index in range(pivot-left, pivot+right+1) if index != pivot]
        if not all(math.isfinite(neighbor) for neighbor in neighbors):
            continue
        low = all(value < neighbor for neighbor in neighbors)
        high = all(value > neighbor for neighbor in neighbors)
        if not low and not high:
            continue
        side, price = ('bullish', lows[pivot]) if low else ('bearish', highs[pivot])
        if not math.isfinite(price):
            continue
        prior = previous.get(side)
        previous[side] = (pivot, value, price)
        if prior is None:
            continue
        previous_pivot, previous_value, previous_price = prior
        if not distance_min <= pivot-previous_pivot <= distance_max:
            continue
        disagrees = (price < previous_price and value > previous_value if low
                     else price > previous_price and value < previous_value)
        if disagrees:
            found.append(dict(side=side, pivot=pivot, value=float(value), previous=previous_pivot,
                              previousValue=float(previous_value), confirmed=pivot+right))
    return found
