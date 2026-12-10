"""Shared technical-study settings and closed-bar series for local alerts."""

import math
import re

import pandas as pd

from .chart_indicators import EMA_SOURCES, price_source


STUDY_INPUTS = {
    'rsi': dict(length=14, source='close', divergence=False, pivotLeft=5, pivotRight=5, pivotMin=5, pivotMax=60),
    'macd': dict(fast=12, slow=26, signal=9, source='close', method='ema', signalMethod='ema'),
    'atr': dict(length=14, method='rma'),
    'cci': dict(length=20, source='close'),
    'stochastic': dict(length=14, smooth=3, signal=3),
}
STUDY_STYLE = {
    'rsi': frozenset(('lower', 'upper')),
    'macd': frozenset(('signalColor',)),
    'atr': frozenset(),
    'cci': frozenset(),
    'stochastic': frozenset(('lower', 'upper', 'signalColor')),
}
STUDY_COMMON = frozenset(('enabled', 'color', 'timeframe', 'waitClose'))
STUDY_PERIODS = frozenset(('chart', 'm1', 'm5', 'm15', 'm30', 'm60', 'm240', 'daily', 'weekly', 'monthly'))
STUDY_PLOTS = {
    'rsi': ('value', 'divergence'),
    'macd': ('main', 'signal', 'histogram'),
    'atr': ('value',),
    'cci': ('value',),
    'stochastic': ('k', 'd'),
}
RSI_DIVERGENCE_CONDITIONS = {'rsi_bullish_divergence': 'bullish', 'rsi_bearish_divergence': 'bearish'}


def _valid_field(kind, key, value):
    if key in ('enabled', 'waitClose', 'divergence'):
        return type(value) is bool
    if key in ('color', 'signalColor'):
        return isinstance(value, str) and bool(re.fullmatch(r'#[0-9a-fA-F]{6}', value))
    if key in ('lower', 'upper'):
        return type(value) is int and 0 <= value <= 100
    if key in ('pivotLeft', 'pivotRight'):
        return type(value) is int and 1 <= value <= 50
    if key in ('length', 'fast', 'slow', 'signal', 'smooth', 'pivotMin', 'pivotMax'):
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
        fields = STUDY_INPUTS[kind].keys() | STUDY_STYLE[kind] | STUDY_COMMON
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
    if kind in ('rsi', 'stochastic'):
        return 0 <= value <= 100
    return kind in ('macd', 'cci') or value >= 0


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


def technical_alert_values(frame, study):
    """Match the chart's display calculations on a verified, exposed OHLC prefix."""
    kind, plot, settings = (study[key] for key in ('kind', 'plot', 'settings'))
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
    prices = price_source(frame, settings['source']).astype(float)
    if kind == 'rsi':
        change = prices.diff()
        gain = _moving(change.clip(lower=0), settings['length'], 'rma')
        loss = _moving(-change.clip(upper=0), settings['length'], 'rma')
        return (100-100/(1+gain/loss)).mask((gain==0) & (loss==0), 50)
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
