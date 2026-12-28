"""Geometry for the Fib Channel and Fib Speed Resistance Fan drawing tools.

Points are (bar index, price) pairs. Both tools are pure functions of their
anchors; degenerate anchors return an empty list instead of raising, matching
the drawing layer's convention of keeping anchors but drawing nothing.
"""
from math import isfinite

CHANNEL_LEVELS = (0.0, 0.382, 0.5, 0.618, 0.786, 1.0)
FAN_LEVELS = (0.382, 0.5, 0.618)


def _point(raw):
    try:
        index, value = float(raw[0]), float(raw[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not (isfinite(index) and isfinite(value)) or value <= 0:
        return None
    return index, value


def fib_channel_lines(a, b, c, levels=CHANNEL_LEVELS):
    """Parallel lines through a + r*(c - a), direction b - a, per ratio r.

    r=0 is the baseline a->b itself; r=1 passes through the width anchor c.
    Returns [{'ratio': r, 'point': (x, y), 'direction': (dx, dy)}, ...].
    Empty when the baseline is a single point or the width is zero
    (c on the baseline line), since no channel is defined then.
    """
    a, b, c = _point(a), _point(b), _point(c)
    if not all((a, b, c)):
        return []
    direction = (b[0] - a[0], b[1] - a[1])
    width = (c[0] - a[0], c[1] - a[1])
    if direction == (0.0, 0.0):
        return []
    # Zero width: c lies on the baseline line (cross product vanishes).
    if direction[0] * width[1] - direction[1] * width[0] == 0.0:
        return []
    return [{'ratio': float(r),
             'point': (a[0] + r * width[0], a[1] + r * width[1]),
             'direction': direction} for r in levels]


def fib_fan_rays(a, b, levels=FAN_LEVELS):
    """Rays from a through (b.x, a.y + r*(b.y - a.y)) per ratio r.

    The a->b trendline itself is not part of the fan (TV draws only the
    speed lines). Rays extend along a->b, so reversed anchors (b left of
    a) fan to the left; callers must not clamp the signed dx. Empty when
    a and b share a bar (no time span to fan over)
    or coincide; a flat b.y == a.y still yields the single horizontal ray
    repeated per ratio, which callers may draw as one line.
    """
    a, b = _point(a), _point(b)
    if not all((a, b)) or a[0] == b[0]:
        return []
    return [{'ratio': float(r), 'origin': a,
             'through': (b[0], a[1] + r * (b[1] - a[1]))} for r in levels]
