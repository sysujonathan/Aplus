"""Gann fan/box: anchor-relative geometry, toolbar wiring, real store round-trip."""
from copy import deepcopy
from pathlib import Path
import subprocess

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.workspace_toolbar import FAVORITE_CHOICES, GROUPS
from workbench.gann import BOX_RATIOS, FAN_RATIOS, box_lines, fan_rays, validate_gann
from workbench.store import Store

ROOT = Path(__file__).resolve().parents[1]


def test_fan_geometry_hand_checked():
    # A(0,10), B(10,20): 1x1 slope is 1 price/bar by anchor definition.
    rays = {label: price_at(20) for label, _ratio, price_at in fan_rays((0, 10), (10, 20))}
    assert [label for _ratio, label in FAN_RATIOS] == [
        '1x8', '1x4', '1x3', '1x2', '1x1', '2x1', '3x1', '4x1', '8x1']
    assert rays == {'1x8': 12.5, '1x4': 15.0, '1x3': pytest.approx(10 + 20 / 3),
                    '1x2': 20.0, '1x1': 30.0, '2x1': 50.0, '3x1': 70.0,
                    '4x1': 90.0, '8x1': 170.0}


def test_box_geometry_hand_checked():
    horizontals, verticals = box_lines((0, 10), (10, 30))
    assert BOX_RATIOS == (0.0, 0.25, 0.382, 0.5, 0.618, 0.75, 1.0)
    assert horizontals == pytest.approx([10, 15, 17.64, 20, 22.36, 25, 30])
    assert verticals == pytest.approx([0, 2.5, 3.82, 5, 6.18, 7.5, 10])
    # Reversed anchors give the identical box.
    assert box_lines((10, 30), (0, 10)) == (horizontals, verticals)


def test_degenerate_anchors_do_not_crash():
    assert fan_rays((5, 10), (5, 20)) == []            # same bar: no slope
    assert all(price_at(99) == 10 for _l, _r, price_at in fan_rays((0, 10), (10, 10)))
    reversed_rays = {label: price_at(-10)
                     for label, _r, price_at in fan_rays((10, 20), (0, 10))}
    assert reversed_rays['1x1'] == 0                    # fan reverses with anchors
    assert box_lines((5, 10), (5, 30))[1] == [5.0] * 7  # same-bar box: verticals coincide
    assert box_lines(None, (1, 2)) == ([], [])


def test_coincident_anchors_rejected():
    with pytest.raises(ValueError):
        validate_gann({'points': [['2025-12-01', 10.0], ['2025-12-01', 10.0]]})
    validate_gann({'points': [['2025-12-01', 10.0], ['2025-12-01', 12.0]]})  # same bar ok
    validate_gann({'points': [['2025-12-10', 20.0], ['2025-12-01', 10.0]]})  # reversed ok


def test_toolbar_placeholders_connected():
    choices = dict(FAVORITE_CHOICES)
    assert choices['gannFan'] == '江恩扇' and choices['gannBox'] == '江恩箱'
    fib_tools = [row[1] for row in GROUPS['fib'] if len(row) > 1]
    assert 'gannFan' in fib_tools and 'gannBox' in fib_tools


def scenario(tmp_path):
    frame = pd.DataFrame(dict(date=pd.bdate_range('2025-12-01', periods=60).astype(str),
                              open=[10 + i % 7 for i in range(60)], high=20., low=8.,
                              close=15., volume=100))
    store = Store(tmp_path)
    context = dict(frame=frame, code='sz.000001', timeframe='daily',
                   record={'source': 'test-tickflow', 'adjustment': '不复权'},
                   context_kind='candidate')
    return store, context, workspace_boot(store, context)


@pytest.mark.parametrize('kind', ['gannFan', 'gannBox'])
def test_save_and_reopen_from_real_store(tmp_path, kind):
    store, context, boot = scenario(tmp_path)
    item = dict(id='g1', type=kind,
                a=dict(index=3, date=boot['bars'][3]['date'], value=11.),
                b=dict(index=16, date=boot['bars'][16]['date'], value=16.),
                color='#29b8b3', width=2, dash='dashed', visible=True, locked=False)
    assert ChartBridge(store, boot).save_state(
        dict(timeframe='daily', objects=[item]), 0)['ok']
    reopened = workspace_boot(Store(store.root), context)['drawings']
    assert len(reopened) == 1
    out = reopened[0]
    assert out['type'] == kind
    assert [(out[k]['date'], out[k]['value']) for k in 'ab'] == [
        (item[k]['date'], item[k]['value']) for k in 'ab']
    assert out['color'] == '#29b8b3' and out['width'] == 2


def test_coincident_save_does_not_replace_persisted_document(tmp_path):
    store, _context, boot = scenario(tmp_path)
    bridge = ChartBridge(store, boot)
    good = dict(id='g1', type='gannFan',
                a=dict(index=3, date=boot['bars'][3]['date'], value=11.),
                b=dict(index=16, date=boot['bars'][16]['date'], value=16.),
                color='#29b8b3', width=2, visible=True)
    bridge.save_state(dict(timeframe='daily', objects=[good]), 0)
    before = deepcopy(store.chart_document(boot['identity']))
    bad = {**good, 'b': dict(good['a'])}
    with pytest.raises((ValueError, TypeError)):
        bridge.save_state(dict(timeframe='daily', objects=[bad]), 1)
    assert store.chart_document(boot['identity']) == before


def test_frontend_geometry_matches_python():
    subprocess.run(['node', str(ROOT / 'tests/chart_gann.cjs')], cwd=ROOT, check=True)
