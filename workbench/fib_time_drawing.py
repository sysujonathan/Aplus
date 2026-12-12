"""Validate the persisted, source-scoped bar-count drawings, not generic paths."""
from __future__ import annotations

from datetime import datetime, time, timezone, timedelta
import math
import re

_CN = timezone(timedelta(hours=8))
_SIZES = {'fibTimeZone': 2, 'fibTrendTime': 3}
_UNITS = {'daily', 'm1', 'm5', 'm15', 'm30', 'm60'}
_BASIS = {'不复权', '前复权', '后复权', 'qfq', 'hfq', 'raw', 'none'}


def _clock(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('时间投影需要有效的确认时戳')
    if re.fullmatch(r'\d{4}-\d\d-\d\d', value):
        return datetime.combine(datetime.fromisoformat(value).date(), time(15), _CN)
    if not re.fullmatch(r'\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?', value):
        raise ValueError('时间投影时戳无效')
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return dt if dt.tzinfo else dt.replace(tzinfo=_CN)


def validate_fib_time(obj):
    web = obj.get('web') or {}
    if 'fibTimeKind' not in web:
        return
    kind, unit, points = web.get('fibTimeKind'), web.get('fibTimeUnit'), obj['points']
    if (not isinstance(kind, str) or kind not in _SIZES or obj['kind'] != 'path'
            or len(points) != _SIZES[kind] or not isinstance(unit, str) or unit not in _UNITS
            or not isinstance(web.get('fibTimeSource'), str)
            or not 0 < len(web['fibTimeSource'].strip()) <= 160
            or not isinstance(web.get('fibTimeBasis'), str) or web['fibTimeBasis'] not in _BASIS):
        raise ValueError('时间投影需要原周期、来源、复权和完整的锚点')
    if (web['fibTimeBasis'] in {'qfq','hfq','前复权','后复权'} and
            (not isinstance(web.get('priceDataset'), str) or not 0 < len(web['priceDataset'].strip()) <= 160)):
        raise ValueError('调整价格的时间投影须绑定原快照')
    stamps = []
    for day, _price in points:
        dt = _clock(day)
        if (len(day) == 10) != (unit == 'daily'):
            raise ValueError('时间投影锚点周期不一致')
        stamps.append(dt)
    span, levels = web.get('fibTimeSpan'), web.get('fibTimeLevels')
    if (type(span) is not int or not 0 < abs(span) <= 10_000_000
            or (stamps[1] - stamps[0]).total_seconds() * span <= 0):
        raise ValueError('时间投影的基准柱数及方向无效')
    if (not isinstance(levels, list) or not 1 <= len(levels) <= 20
            or any(type(k) not in (int, float) or not math.isfinite(k) or abs(k) > 256 for k in levels)
            or len(set(levels)) != len(levels)):
        raise ValueError('时间投影倍率必须为不重复的有限数')
    if any(flag in web and type(web[flag]) is not bool for flag in ('fibTimeLabels', 'fibTimeBase', 'fibTimeFill')):
        raise ValueError('时间投影显示设置无效')
    born = _clock(obj.get('created_at'))
    edit = _clock(web['fibTimeEditedAt']) if 'fibTimeEditedAt' in web else born
    if edit < born or max(stamps) > edit:
        raise ValueError('时间投影不能先于锚点确认或出生时点')
