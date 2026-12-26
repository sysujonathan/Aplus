"""Gann fan/box geometry for manually anchored chart drawings.

Scale convention (anchor-relative, not a fixed price-per-bar unit): the two
anchors A(x1, p1) and B(x2, p2), with x a bar ordinal, define the 1x1 line
slope s = (p2 - p1) / (x2 - x1) in price per bar.  Switching timeframe
changes the ordinal distance between the same anchor dates, so the fan
angle changes with it; that is expected and must not be presented as a
true time/price ratio.
"""
from math import isfinite

# (ratio, label) pairs; the frontend chart-gann.js carries the same table.
FAN_RATIOS = (
    (1 / 8, '1x8'), (1 / 4, '1x4'), (1 / 3, '1x3'), (1 / 2, '1x2'),
    (1.0, '1x1'),
    (2.0, '2x1'), (3.0, '3x1'), (4.0, '4x1'), (8.0, '8x1'),
)
BOX_RATIOS = (0.0, 0.25, 0.382, 0.5, 0.618, 0.75, 1.0)


def _finite_point(point):
    try:
        x, price = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError):
        return None
    return (x, price) if isfinite(x) and isfinite(price) and price > 0 else None


def fan_rays(a, b):
    """Return [(label, ratio, price_at)] rays from anchor A.

    price_at(x) is the ray price at bar ordinal x.  Same-bar anchors have
    no defined slope and return an empty list (render anchors only);
    same-price anchors collapse all rays onto one horizontal line.
    Reversed anchors (B left of A) reverse the fan direction naturally.
    """
    pa, pb = _finite_point(a), _finite_point(b)
    if pa is None or pb is None or pa[0] == pb[0]:
        return []
    slope = (pb[1] - pa[1]) / (pb[0] - pa[0])
    return [
        (label, ratio, lambda x, r=ratio: pa[1] + r * slope * (x - pa[0]))
        for ratio, label in FAN_RATIOS
    ]


def box_lines(a, b):
    """Return (horizontal_prices, vertical_ordinals) inside the anchor box.

    Anchor order does not matter.  Degenerate boxes (same bar or same
    price) still return their ratio lines; coincident lines are harmless.
    Invalid anchors return two empty lists.
    """
    pa, pb = _finite_point(a), _finite_point(b)
    if pa is None or pb is None:
        return [], []
    x_lo, x_hi = sorted((pa[0], pb[0]))
    p_lo, p_hi = sorted((pa[1], pb[1]))
    horizontals = [p_lo + ratio * (p_hi - p_lo) for ratio in BOX_RATIOS]
    verticals = [x_lo + ratio * (x_hi - x_lo) for ratio in BOX_RATIOS]
    return horizontals, verticals


def validate_gann(obj):
    """Reject only the fully coincident anchor pair; other degeneracies
    (same bar, same price, reversed) are drawable and must not crash."""
    points = obj.get('points')
    if not isinstance(points, list) or len(points) != 2:
        raise ValueError('江恩工具需要两个锚点')
    (day_a, price_a), (day_b, price_b) = points
    if str(day_a) == str(day_b) and float(price_a) == float(price_b):
        raise ValueError('江恩工具的两个锚点不能重合')
