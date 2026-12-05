"""Portable display-indicator settings stored as versioned UI preferences."""
import math
import re

from .chart_indicators import EMA_SOURCES

NAMESPACE = 'chart_indicator_templates'
MAX_TEMPLATES = 30
MAX_EXTRA_EMAS = 4
FLAGS = frozenset((
    'ema', 'ema_wait_close', 'ema_smooth_visible', 'ema_bb_visible', 'ema_price_labels',
    'ema_values', 'ema_inputs', 'ema_daily', 'ema_weekly', 'ema_monthly', 'volume',
))
COLORS = frozenset(('ema_color', 'ema_smooth_color', 'ema_bb_upper_color', 'ema_bb_lower_color', 'ema_bb_fill_color'))
RANGES = {
    'ema_length': (1, 500), 'ema_offset': (-500, 500), 'ema_width': (1, 8),
    'ema_smooth_length': (1, 500), 'ema_bb_deviation': (.001, 50), 'ema_alpha': (0, 1),
    'ema_smooth_alpha': (0, 1), 'ema_bb_upper_alpha': (0, 1),
    'ema_bb_lower_alpha': (0, 1), 'ema_bb_fill_alpha': (0, 1),
}
CHOICES = {
    'ema_source': EMA_SOURCES,
    'ema_timeframe': ('chart', 'daily', 'weekly', 'monthly'),
    'ema_smoothing': ('none', 'ema', 'rma', 'sma', 'sma_bb', 'wma', 'vwma'),
    'ema_precision': ('default', *(str(i) for i in range(9))),
}
STUDY_FIELDS = {
    'rsi': frozenset(('length', 'source', 'lower', 'upper')),
    'macd': frozenset(('fast', 'slow', 'signal', 'source', 'method', 'signalMethod', 'signalColor')),
    'atr': frozenset(('length', 'method')),
    'stochastic': frozenset(('length', 'smooth', 'signal', 'lower', 'upper', 'signalColor')),
}
STUDY_COMMON = frozenset(('enabled', 'color', 'timeframe', 'waitClose'))
STUDY_PERIODS = frozenset(('chart', 'm1', 'm5', 'm15', 'm30', 'm60', 'm240', 'daily', 'weekly', 'monthly'))


def _color(value):
    return isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value)


def _valid_study_field(kind, key, value):
    if key in ('enabled', 'waitClose'):
        return type(value) is bool
    if key in ('color', 'signalColor'):
        return bool(_color(value))
    if key in ('lower', 'upper'):
        return type(value) is int and 0 <= value <= 100
    if key in ('length', 'fast', 'slow', 'signal', 'smooth'):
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


def _valid_technical_studies(studies):
    if studies is None:
        return True
    if not isinstance(studies, dict) or studies.keys() - STUDY_FIELDS.keys():
        return False
    for kind, options in studies.items():
        if not isinstance(options, dict) or options.keys() - (STUDY_FIELDS[kind] | STUDY_COMMON):
            return False
        if not all(_valid_study_field(kind, key, value) for key, value in options.items()):
            return False
        if kind == 'macd' and options.get('fast', 12) >= options.get('slow', 26):
            return False
        if kind in ('rsi', 'stochastic'):
            lower, upper = (30, 70) if kind == 'rsi' else (20, 80)
            if options.get('lower', lower) >= options.get('upper', upper):
                return False
    return True


def indicator_template_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError('指标模板格式无效')
    checked = {}
    for key, value in settings.items():
        valid = False
        if key in FLAGS:
            valid = type(value) is bool
        elif key in COLORS:
            valid = _color(value)
        elif key in RANGES:
            lo, hi = RANGES[key]
            valid = (type(value) in (int, float) and math.isfinite(value) and lo <= value <= hi
                     and (key not in ('ema_length', 'ema_smooth_length', 'ema_offset') or int(value) == value))
        elif key in CHOICES:
            valid = isinstance(value, str) and value in CHOICES[key]
        elif key == 'extra_emas':
            valid = isinstance(value, list) and len(value) <= MAX_EXTRA_EMAS and all(
                isinstance(ema, dict) and ema.keys() == {'length', 'color'}
                and type(ema['length']) is int and 1 <= ema['length'] <= 500 and _color(ema['color'])
                for ema in value
            )
            if valid:
                value = [dict(ema) for ema in value]
        elif key == 'technical_studies':
            valid = _valid_technical_studies(value)
            if valid and value is not None:
                value = {kind:dict(options) for kind, options in value.items()}
        if not valid:
            raise ValueError(f'指标模板设置无效：{key}')
        checked[key] = value
    return checked


def read_indicator_templates(store):
    return store.load_ui_preferences(NAMESPACE)


def change_indicator_template(store, name, settings, revision):
    name = name.strip() if isinstance(name, str) else ''
    if not 1 <= len(name) <= 40 or name in ('__proto__', 'constructor', 'prototype'):
        raise ValueError('模板名称须为 1–40 个字符')
    current = read_indicator_templates(store)
    if current['revision'] != revision:
        raise ValueError('指标模板已在另一窗口更新，请重新打开模板菜单')
    templates = dict(current['data'])
    if settings is None:
        if name not in templates:
            raise ValueError('模板已删除')
        del templates[name]
    else:
        if name in templates or len(templates) >= MAX_TEMPLATES:
            raise ValueError('模板名称重复或已达数量上限')
        templates[name] = indicator_template_settings(settings)
    return store.save_ui_preferences(NAMESPACE, templates, revision)
