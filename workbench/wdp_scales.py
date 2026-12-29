"""Research-only structural observations. No strategy signal, price plan or orders."""

from collections import defaultdict
import numpy as np

REVISION = "WDP-R1"
RADII = (2, 3, 5, 8, 13, 21, 34)


def _turns(h, l, r):
    """Emit a new skeleton no earlier than the last peak's right confirmation."""
    win = np.lib.stride_tricks.sliding_window_view
    hi, lo = win(h, 2 * r + 1), win(l, 2 * r + 1)
    up, down = hi.max(1) == hi[:, r], lo.min(1) == lo[:, r]
    stack = []
    last_in_run = []
    for k in np.flatnonzero(up ^ down):
        j = int(k) + r
        peak = bool(up[k])
        v = h if peak else l
        if v[j] in v[j - r : j]:
            continue
        if stack and stack[-1][0] == peak:
            last = stack[-1][1]
            last_in_run[-1] = j
            if (peak and v[j] <= v[last]) or (not peak and v[j] >= v[last]):
                continue
            stack.pop()
        else:
            last_in_run.append(j)
        stack.append((peak, j))
        if peak:
            if len(stack) >= 6:
                # Keep the last actual opposite before the anchor run. A more
                # extreme low outside the window must not hide this boundary.
                yield j + r, (last_in_run[-6], *(i for _, i in stack[-5:]))


def _balanced(seq):
    return max(seq) <= 4 * min(seq)


def _scan(h, l, c, atr, r, start):
    turns = list(_turns(h, l, r))
    for k, (seen, pts) in enumerate(turns):
        end = turns[k + 1][0] if k + 1 < len(turns) else len(c)
        if end <= start or len(pts) != 6:
            continue
        # The preceding opposite pivot must be visible inside this exact
        # trailing window. Otherwise an older discarded peak could change
        # the first push in a batched historical pass.
        before, *pts = pts
        end = min(end, before + 300 - r)
        a, b, d, e, f = pts
        end = min(end, a + 181)
        if a < 40 or max(seen, start) >= end or min(b - a, d - b, e - d, f - e) < 2:
            continue
        scale = atr[f]
        if not (
            scale > 0
            and h[a] - h[f] >= scale
            and max(h[d] - h[a], h[f] - h[d], l[e] - l[b], l[b] - h[f]) <= 0.5 * scale
        ):
            continue
        bounce = (h[d] - l[b], h[f] - l[e])
        if (
            min(bounce) < 1.25 * scale
            or not _balanced(bounce)
            or not _balanced((d - b, f - e))
        ):
            continue
        drops = (h[a] - l[b], h[d] - l[e])
        if (
            min(drops) < 1.5 * scale
            or not _balanced(drops)
            or not _balanced((b - a, e - d))
        ):
            continue
        if any(
            h[x : y + 1].max() > h[u] or l[x : y + 1].min() < l[v]
            for x, y, u, v in ((a, b, a, b), (b, d, d, b), (d, e, d, e), (e, f, f, e))
        ):
            continue
        base = a - 40 + int(l[a - 40 : a].argmin())
        prior = h[a] > h[a - 20 : a].max() and h[a] - l[base] >= 4 * scale
        g = f
        for i in range(f + 1, end):
            if h[i] >= h[f]:
                break
            if l[i] < l[g]:
                g = i
            if i < max(seen, start) or i - g > 4 or g - f < 2 or l[g] > l[e] + scale:
                continue
            depth = (*drops, h[f] - l[g])
            if (
                depth[-1] < 1.5 * scale
                or not _balanced(depth)
                or not _balanced((b - a, e - d, g - f))
            ):
                continue
            bull = bool(prior and l[a : i + 1].min() > l[base])
            yield i, (*pts, g), bull


def rank(x):
    return (-x["support"], -int(x["bull"]), -x["span"], x.get("code", ""))


def observations(bars, *, start=124):
    """Input array is continuous OHLCV, each index computed with information then visible.

    A pivot confirmed tomorrow never removes today's drawing. The next peak's
    confirmation terminates the prior interval exclusively at that future index.
    """
    if len(bars) < 125:
        return {}
    if not np.isfinite(bars).all():
        raise ValueError("请先按行情缺口分段")
    h, l, c, v = bars[:, 1:].T
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, prev) - np.minimum(l, prev)
    atr = np.r_[np.zeros(13), np.convolve(tr, np.ones(14) / 14, "valid")]
    matches = defaultdict(list)
    for r in RADII:
        for i, p, bull in _scan(h, l, c, atr, r, max(start, 124)):
            if v[i] > 0 and h[i] > l[i]:
                matches[i].append((p, bull, r))
    log = {}
    for i, variants in matches.items():
        options = []
        for p, bull, r in variants:
            support = [
                s for q, _, s in variants if max(abs(x - y) for x, y in zip(p, q)) <= 2
            ]
            options.append(
                dict(
                    p=p,
                    r=r,
                    support=len(support),
                    radii=support,
                    bull=bull,
                    span=p[-1] - p[0],
                )
            )
        log[i] = sorted(options, key=rank)
    return log


def packet(x, bars, days, i):
    h, l = bars[:, 1:3].T
    a, b, d, e, f, g = x["p"]
    first = next((j for j in range(g + 1, i + 1) if h[j] > h[j - 1]), None)
    pull = (
        next((j for j in range(first + 1, i + 1) if h[j] < h[j - 1]), None)
        if first
        else None
    )
    again = (
        next((j for j in range(pull + 1, i + 1) if h[j] > h[j - 1]), None)
        if pull
        else None
    )
    stage = (
        "谷后再上试"
        if again
        else "上试后回落" if pull else "谷后上试" if first else "末谷待定"
    )
    return dict(
        points=[days[j] for j in x["p"]],
        radius=x["r"],
        support=x["support"],
        radii=x["radii"],
        bull=x["bull"],
        span=x["span"],
        visible=days[f + x["r"]],
        phase=stage,
        first=days[first] if first else None,
        pull=days[pull] if pull else None,
        again=days[again] if again else None,
        lower=bool(l[g] < l[e]),
        lengths=[b - a, e - d, g - f],
        converging=bool((h[f] - h[d]) / (f - d) < (l[e] - l[b]) / (e - b)),
    )


def candidates(bars, days, *, start=124):
    """One row per security/day. Keep only scales with a new second attempt today."""
    if len(days) != len(bars) or list(days) != sorted(set(days)):
        raise ValueError("日期必须唯一递增并与行情对齐")
    for i, options in sorted(observations(bars, start=start).items()):
        variants = []
        for x in options:
            detail = packet(x, bars, days, i)
            if detail["again"] == days[i]:
                variants.append(detail)
        if variants:
            yield i, dict(**variants[0], variants=variants)


def current(frame):
    f = frame.tail(300)
    days = f.date.astype(str).tolist()
    bars = f[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
    return next((item for _, item in candidates(bars, days, start=len(days) - 1)), None)
