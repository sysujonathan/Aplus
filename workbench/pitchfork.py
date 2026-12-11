"""Invariants for a manually anchored native-WebView daily pitchfork."""
from datetime import date, datetime, timedelta, timezone
from math import isfinite


def validate_pitchfork(obj, web):
    msg = '分叉线的三锚点、来源或时间证据无效'
    if not isinstance(web, dict) or web.get('forkVariant') not in (
            'pitchfork', 'schiffPitchfork', 'modifiedSchiffPitchfork'):
        raise ValueError(msg)
    if any(not isinstance(web.get(k), str) or not 0 < len(web[k]) <= 160
           for k in ('forkSource', 'forkIdentity', 'priceBasis')):
        raise ValueError(msg)
    basis = web['priceBasis']
    if basis not in ('不复权', 'none', 'raw', '前复权', '后复权', 'qfq', 'hfq'):
        raise ValueError(msg)
    dataset = web.get('priceDataset')
    if (dataset is not None and (not isinstance(dataset, str) or not 0 < len(dataset) <= 256)
            or basis not in ('不复权', 'none', 'raw') and not dataset):
        raise ValueError(msg)
    spans = web.get('forkSpan')
    if not isinstance(spans, list) or len(spans) != 2 or any(type(n) is not int or n <= 0 for n in spans):
        raise ValueError(msg)
    points = obj.get('points')
    if not isinstance(points, list) or len(points) != 3:
        raise ValueError(msg)
    try:
        dates = [date.fromisoformat(d) for d, v in points]
        good = all(d == dt.isoformat() and isfinite(float(v)) and float(v) > 0 for (d, v), dt in zip(points, dates))
        created_text = obj['created_at']
        local = timezone(timedelta(hours=8))
        created = (datetime.combine(date.fromisoformat(created_text), datetime.min.time(), local)
                   if len(created_text) == 10 else datetime.fromisoformat(created_text.replace('Z', '+00:00')))
        edited = datetime.fromisoformat(web['forkEditedAt'].replace('Z', '+00:00'))
        if not (good and dates[0] < dates[1] < dates[2] and created.tzinfo and edited.tzinfo and edited >= created):
            raise ValueError(msg)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise ValueError(msg) from exc
