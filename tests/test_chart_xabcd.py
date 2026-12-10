"""One manual five-point path; storage, backward compatibility and renderer checks."""
from copy import deepcopy
from pathlib import Path
import shutil
import subprocess

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.workspace_toolbar import FAVORITE_CHOICES, FAVORITES, GROUPS
from workbench.chart_workspace import validate_document, document
from workbench.store import Store


def rows():
    return [dict(index=i, value=p, date=f'2026-11-10 10:{i*5:02d}:00')
            for i, p in enumerate([10., 20., 15., 18., 12.])]


def test_xabcd_reopens_from_store_five_distinct_minute_anchors(tmp_path):
    points = rows()
    frame = pd.DataFrame([dict(date='2026-11-10', open=15., high=20., low=10., close=12., volume=10.)])
    context = dict(code='sz.000001', record=dict(source='test', adjustment='不复权'),
                   timeframe='daily', frame=frame, context_kind='watch')
    store = Store(tmp_path)
    boot = workspace_boot(store, context)
    front = dict(id='xabcd-test', type='path', path_pattern='xabcd', path_version=1,
                 a=points[0], b=points[-1], points=points, createdAtDate=points[-1]['date'],
                 color='#34abca', locked=True, showRatios=False, endStyle='none')
    ChartBridge(store, boot).save_state(dict(objects=[front]))
    reopened = workspace_boot(Store(tmp_path), context)['state']['objects'][0]
    assert [(p['date'], p['value']) for p in reopened['points']] == [(p['date'], p['value']) for p in points]
    assert all(p['index'] == 0 for p in reopened['points'])
    assert all(reopened[key] == front[key] for key in ('id', 'type', 'path_pattern', 'showRatios', 'locked', 'color'))
    canonical = store.chart_document(boot['identity'])['drawings'][0]
    assert canonical['kind'] == 'path' and canonical['points'] == [[p['date'], p['value']] for p in points]
    # Removing metadata (as an older renderer would when opening a path) still
    # leaves an ordinary path with the complete five-point geometry.
    canonical.pop('web')
    assert validate_document({**document(), 'drawings': [canonical]})['drawings'][0]['kind'] == 'path'


@pytest.mark.parametrize('change', ['short','long','backwards','same_time','same_price','no_turn','nan','no_creation','wrong_kind'])
def test_xabcd_rejects_malformed_shape_without_tightening_legacy_paths(change):
    points = [[p['date'],p['value']] for p in rows()]
    draw = dict(id='abc', kind='path', points=deepcopy(points), web={'path_pattern':'xabcd'}, created_at=points[-1][0])
    p = draw['points']
    if change == 'short': p.pop()
    elif change == 'long': p.append(deepcopy(p[-1]))
    elif change == 'backwards': p[2][0] = p[0][0]
    elif change == 'same_time': p[2][0] = p[1][0]
    elif change == 'same_price': p[2][1] = p[1][1]
    elif change == 'no_turn': p[2][1] = 21
    elif change == 'nan': p[3][1] = float('nan')
    elif change == 'no_creation': del draw['created_at']
    elif change == 'wrong_kind': draw['kind'] = 'trend'
    with pytest.raises(ValueError, match='XABCD'):
        validate_document({**document(), 'drawings': [draw]})
    if change == 'same_price':
        draw['web'] = {}
        assert validate_document({**document(), 'drawings':[draw]})['drawings'][0]['points'] == p


def test_xabcd_toolbar_is_opt_in_and_other_placeholders_stay_disabled():
    assert ('XABCD 形态', 'xabcd') in GROUPS['patterns']
    assert dict(FAVORITE_CHOICES)['xabcd'] == 'XABCD 形态' and 'xabcd' not in dict(FAVORITES)
    assert dict(GROUPS['patterns'][1:])['头肩形态'] is None


@pytest.mark.skipif(not shutil.which('node'), reason='Node.js not installed')
def test_xabcd_geometry_and_blind_replay():
    subprocess.run(['node', str(Path(__file__).with_name('chart_xabcd.cjs'))], check=True)
