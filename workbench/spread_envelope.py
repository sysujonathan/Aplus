"""Conservative daily research envelope using only verified component OHLC, not synthetic candles."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math


MODEL = 'APLUS-CN-DAILY-OHLC-BOX-v1'
ZERO = Fraction(0)
ONE = Fraction(1)


class NoEnvelope(ValueError):
    """No defensible daily price box for this expression."""


def _finite(value, lower):
    # Float conversion must not move a certified boundary toward the interior.
    try:
        x = float(value)
        if not math.isfinite(x):
            raise OverflowError
        if lower and Fraction.from_float(x) > value:
            x = math.nextafter(x, -math.inf)
        elif not lower and Fraction.from_float(x) < value:
            x = math.nextafter(x, math.inf)
        if not math.isfinite(x):
            raise OverflowError
        return x
    except (OverflowError, ValueError) as exc:
        raise NoEnvelope('数值超出可核对范围') from exc


def _affine_value(coeff, point):
    return coeff.get(None, ZERO) + sum((w * point[s] for s,w in coeff.items() if s is not None), ZERO)


def _fractional_extreme(a,b,box,variables,den_sign,want_max):
    # The denominator has the same non-zero sign throughout the box. At a
    # trial ratio r, maximize (or minimize) sign(D)*(N-rD), a LINEAR form:
    # each coordinate independently selects one endpoint. Ratios improve
    # monotonically; a coordinate can change ends only when its coefficient
    # a_i-r*b_i crosses its one breakpoint. Exact fractions keep the stop exact.
    point = {s:box[s][0] for s in variables}
    ratio = _affine_value(a,point) / _affine_value(b,point)
    sense = den_sign if want_max else -den_sign
    for _ in range(len(variables)+3):
        point = {s:box[s][int(sense*(a.get(s,ZERO)-ratio*b.get(s,ZERO)) > 0)] for s in variables}
        new = _affine_value(a,point) / _affine_value(b,point)
        if new == ratio:
            return ratio
        if (new > ratio) != want_max:
            break
        ratio = new
    raise NoEnvelope('相关分式未收敛到可核对边界，未估算')


def _linear(coeff):
    coeff = {s:w for s,w in coeff.items() if w}
    legs = frozenset(s for s in coeff if s is not None)
    def evaluate(box):
        low = high = coeff.get(None, ZERO)
        for s in legs:
            a,b = box[s]
            w = coeff[s]
            low += w * (a if w > 0 else b)
            high += w * (b if w > 0 else a)
        return low, high
    return _Plan(legs, coeff, evaluate)


@dataclass(frozen=True)
class _Plan:
    legs: frozenset
    affine: dict | None
    evaluate: object


def _scaled(coeff, factor):
    return {s:factor*w for s,w in coeff.items()}


def _merge(a, b, sign):
    return {s:a.get(s,ZERO) + sign*b.get(s,ZERO) for s in a.keys() | b.keys()}


def _compile(tree):
    op, *args = tree
    if op == 'leg':
        return _linear({args[0]:ONE})
    if op == 'num':
        return _linear({None:Fraction(str(args[0]))})
    if op == 'sign':
        return _compile(args[1]) if args[0] == '+' else _compile(('*', ('num',-1), args[1]))
    left, right = _compile(args[0]), _compile(args[1])
    a, b = left.affine, right.affine
    if a is not None and b is not None:
        # Combine coefficients of the SAME symbol before enclosing: X-X is zero.
        if op in ('+','-'):
            return _linear(_merge(a,b, ONE if op == '+' else -ONE))
        ac = a.get(None,ZERO) if not left.legs else None
        bc = b.get(None,ZERO) if not right.legs else None
        if op == '*' and ac is not None:
            return _linear(_scaled(b,ac))
        if op == '*' and bc is not None:
            return _linear(_scaled(a,bc))
        if op == '/' and bc:
            return _linear(_scaled(a,ONE/bc))

    deps = left.legs | right.legs
    overlap = left.legs & right.legs
    same = args[0] == args[1]
    variables = tuple(sorted(deps))
    def evaluate(box):
        # Evaluate children BEFORE simplifying. For instance 0*(1/X) has no
        # whole-day enclosure if X can cross zero, even if the endpoints exist.
        l,h = left.evaluate(box)
        u,v = (l,h) if same else right.evaluate(box)
        if op == '/' and u <= 0 <= v:
            raise NoEnvelope('除数区间包含零，不能估算')
        if same:
            if op == '-': return ZERO, ZERO
            if op == '/': return ONE, ONE
            if op == '*':
                return (ZERO if l <= 0 <= h else min(l*l,h*h)), max(l*l,h*h)
            return l*2,h*2
        if overlap:
            if op == '/' and a is not None and b is not None:
                # Bind every occurrence of each symbol to one coordinate.
                sign = 1 if u > 0 else -1
                return (_fractional_extreme(a,b,box,variables,sign,False),
                        _fractional_extreme(a,b,box,variables,sign,True))
            # Never silently replace dependent legs with independent variables.
            raise NoEnvelope('重复成分的非线性关系未覆盖，未估算')
        if op == '+': return l+u, h+v
        if op == '-': return l-v, h-u
        if op == '*':
            vals = (l*u,l*v,h*u,h*v)
        else:
            vals = (l/u,l/v,h/u,h/v)
        return min(vals),max(vals)
    return _Plan(deps, None, evaluate)


def daily_envelope(tree):
    """Compile once. A box is independent per distinct A share, not per occurrence."""
    plan = _compile(tree)
    def bounds(bars):
        box = {s:(Fraction(str(ohlc[2])),Fraction(str(ohlc[1]))) for s,ohlc in bars.items()}
        lo,hi = plan.evaluate(box)
        return _finite(lo,True), _finite(hi,False)
    return bounds
