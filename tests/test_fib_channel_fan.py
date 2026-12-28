"""Fib Channel / Fib Fan geometry (hand-checked) and wiring contracts."""
import pytest

from workbench.fib_channel_fan import CHANNEL_LEVELS, FAN_LEVELS, fib_channel_lines, fib_fan_rays


def test_channel_lines_hand_checked():
    # Baseline (0,10)->(10,20): direction (10,10). Width anchor c=(0,14),
    # so width vector is (0,4); ratio r line passes through (0, 10+4r).
    lines = fib_channel_lines((0, 10), (10, 20), (0, 14))
    assert [line['ratio'] for line in lines] == list(CHANNEL_LEVELS)
    expected_y = {0.0: 10.0, 0.382: 11.528, 0.5: 12.0, 0.618: 12.472, 0.786: 13.144, 1.0: 14.0}
    for line in lines:
        assert line['point'][0] == pytest.approx(0.0)
        assert line['point'][1] == pytest.approx(expected_y[line['ratio']])
        assert line['direction'] == (10.0, 10.0)  # all parallel to baseline
    # r=1 line passes through c=(0,14); at x=10 it is at y=24.
    top = lines[-1]
    slope = top['direction'][1] / top['direction'][0]
    assert top['point'][1] + slope * (10 - top['point'][0]) == pytest.approx(24.0)


def test_channel_lines_time_offset_width():
    # c shifted in time too: width (4,6), r=0.5 passes through a+(2,3).
    lines = fib_channel_lines((0, 10), (10, 20), (4, 16), levels=(0.5,))
    assert lines[0]['point'] == (2.0, 13.0)


def test_channel_degenerate_anchors_draw_nothing():
    assert fib_channel_lines((5, 10), (5, 10), (0, 14)) == []      # baseline is a point
    assert fib_channel_lines((0, 10), (10, 20), (5, 15)) == []      # c on baseline: zero width
    assert fib_channel_lines((0, 10), (10, 20), (0, 10)) == []      # c == a
    assert fib_channel_lines((0, -1), (10, 20), (0, 14)) == []      # non-positive price
    assert fib_channel_lines(None, (10, 20), (0, 14)) == []
    # Reversed baseline still defines the same family (direction flips).
    lines = fib_channel_lines((10, 20), (0, 10), (10, 24))
    assert len(lines) == len(CHANNEL_LEVELS)
    assert lines[0]['direction'] == (-10.0, -10.0)


def test_fan_rays_hand_checked():
    # a=(0,10), b=(10,20): ratio r ray passes through (10, 10+10r).
    rays = fib_fan_rays((0, 10), (10, 20))
    assert [ray['ratio'] for ray in rays] == list(FAN_LEVELS)
    expected = {0.382: 13.82, 0.5: 15.0, 0.618: 16.18}
    for ray in rays:
        assert ray['origin'] == (0.0, 10.0)
        assert ray['through'][0] == pytest.approx(10.0)
        assert ray['through'][1] == pytest.approx(expected[ray['ratio']])


def test_fan_rays_reversed_anchors_fan_left():
    # a=(10,10), b=(0,20): B left of A. Ratio r ray passes through
    # (0, 10+10r); slope (through.y-a.y)/(through.x-a.x) is negative, so
    # extending along A->B to x=-10 lands left of A at y=10+20r.
    rays = fib_fan_rays((10, 10), (0, 20))
    expected = {0.382: (13.82, 17.64), 0.5: (15.0, 20.0), 0.618: (16.18, 22.36)}
    for ray in rays:
        through_y, end_y = expected[ray['ratio']]
        assert ray['origin'] == (10.0, 10.0)
        assert ray['through'][0] == pytest.approx(0.0)
        assert ray['through'][1] == pytest.approx(through_y)
        slope = (ray['through'][1] - 10.0) / (ray['through'][0] - 10.0)
        assert slope < 0
        assert 10.0 + slope * (-10 - 10) == pytest.approx(end_y)


def test_fan_js_paint_reversed_anchors():
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    subprocess.run(['node', str(root / 'tests/chart_fib_channel_fan.cjs')],
                   cwd=root, check=True)


def test_fan_degenerate_anchors_draw_nothing():
    assert fib_fan_rays((5, 10), (5, 20)) == []     # same bar
    assert fib_fan_rays((5, 10), (5, 10)) == []     # coincident
    assert fib_fan_rays((0, 10), (10, float('nan'))) == []
    # Flat anchors: every ratio is the horizontal ray through (10,10).
    rays = fib_fan_rays((0, 10), (10, 10))
    assert all(ray['through'] == (10.0, 10.0) for ray in rays)
    # Downward fan mirrors the ratios.
    rays = fib_fan_rays((0, 20), (10, 10))
    assert rays[0]['through'][1] == pytest.approx(16.18)


def test_wiring_contracts():
    from workbench.chart_workspace import POINT_COUNTS, validate_document, document
    from workbench.layout_exchange import TOOLS as EXCHANGE_TOOLS
    assert POINT_COUNTS['fibChannel'] == 3
    assert POINT_COUNTS['fibFan'] == 2
    assert {'fibChannel', 'fibFan'} <= EXCHANGE_TOOLS

    doc = document()
    doc['drawings'] = [
        {'id': 'ch1', 'kind': 'fibChannel', 'created_at': '2026-12-01',
         'points': [['2026-12-01', 10.0], ['2026-12-10', 20.0], ['2026-12-01', 14.0]]},
        {'id': 'fan1', 'kind': 'fibFan', 'created_at': '2026-12-01',
         'points': [['2026-12-01', 10.0], ['2026-12-10', 20.0]]},
    ]
    validate_document(doc)  # must not raise
    doc['drawings'][0]['points'] = doc['drawings'][0]['points'][:2]
    with pytest.raises(ValueError):
        validate_document(doc)


def test_bridge_round_trip():
    import pandas as pd
    from gui.chart_bridge import _DRAWING_STYLE_TOOLS, drawing_from_frontend, drawing_to_frontend
    assert {'fibChannel', 'fibFan'} <= _DRAWING_STYLE_TOOLS
    rows = [{'date': f'2026-12-{day:02d}'} for day in range(1, 16)]
    dates = [pd.Timestamp(row['date']) for row in rows]
    channel = {'id': 'ch1', 'kind': 'fibChannel', 'created_at': '2026-12-01',
               'points': [['2026-12-01', 10.0], ['2026-12-10', 20.0], ['2026-12-01', 14.0]],
               'web': {}}
    front = drawing_to_frontend(channel, dates)
    assert front['type'] == 'fibChannel' and front['c']['value'] == 14.0
    back = drawing_from_frontend(front, rows)
    assert back['kind'] == 'fibChannel' and len(back['points']) == 3
    assert back['points'][2][1] == 14.0

    fan = {'id': 'fan1', 'kind': 'fibFan', 'created_at': '2026-12-01',
           'points': [['2026-12-01', 10.0], ['2026-12-10', 20.0]], 'web': {}}
    front = drawing_to_frontend(fan, dates)
    assert front['type'] == 'fibFan' and 'c' not in front
    back = drawing_from_frontend(front, rows)
    assert back['kind'] == 'fibFan' and len(back['points']) == 2
