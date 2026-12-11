import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from gui.chart_bridge import drawing_from_frontend, drawing_to_frontend
from gui.workspace_toolbar import FAVORITE_CHOICES, GROUPS
from workbench.chart_workspace import validate_document

ROOT = Path(__file__).resolve().parents[1]


def drawing(kind='fibTimeZone'):
    dates = ['2026-11-27', '2026-11-30', '2026-12-01']
    rows = [{'date': d} for d in dates]
    ps = [dict(index=i, date=d, value=10.0+i) for i, d in enumerate(dates[:2 if kind == 'fibTimeZone' else 3])]
    return drawing_from_frontend(dict(type='path', id=kind, path_version=1, fibTimeKind=kind,
        a=ps[0], b=ps[-1], points=ps, color='#4488aa', width=2, fibTimeUnit='daily',
        createdAtIndex=2, createdAtDate=dates[-1], fibTimeBasis='不复权', fibTimeSource='合成',
        fibTimeSpan=1, fibTimeLevels=[0, .618, 1, 3], fibTimeFill=True), rows)


@pytest.mark.parametrize('kind', ['fibTimeZone', 'fibTrendTime'])
def test_native_menu_store_points_and_frontend(kind):
    titles = {action: title for entry in GROUPS['fib'] if len(entry) == 2 for title, action in (entry,)}
    assert kind in titles and dict(FAVORITE_CHOICES)[kind] == titles[kind]
    item = drawing(kind)
    assert validate_document({'drawings': [item]})['drawings'][0] == item
    dates = list(pd.to_datetime(['2026-11-27', '2026-11-30', '2026-12-01']))
    front = drawing_to_frontend(item, dates)
    assert front['fibTimeFill'] and front['fibTimeSpan'] == 1
    assert [(p['date'], p['index']) for p in front['points']] == [(d, i) for i, (d, _) in enumerate(item['points'])]


@pytest.mark.parametrize('field,value', [('fibTimeSpan', -1), ('fibTimeSpan', 0), ('fibTimeSpan', True),
    ('fibTimeLevels', []), ('fibTimeLevels', [1, 1]), ('fibTimeLevels', [float('nan')]),
    ('fibTimeLevels', [257]), ('fibTimeLevels', [False]), ('fibTimeUnit', 'weekly'), ('fibTimeBasis', '?'),
    ('fibTimeSource', '  '), ('fibTimeBasis', '前复权'), ('fibTimeKind', 'unregistered'), ('fibTimeKind', 'fibTrendTime'),
    ('fibTimeFill', 'on'), ('fibTimeEditedAt', '2026-10-26')])
def test_invalid_metadata_refused_atomically(field, value):
    item = drawing()
    item['web'][field] = value
    with pytest.raises(ValueError): validate_document({'drawings':[item]})


def test_no_writing_fallback_dates_or_minutes_into_daily():
    item = drawing();item['points'][0][0] = '2026-11-27 12:00:00'
    with pytest.raises(ValueError): validate_document({'drawings':[item]})
    item = drawing();item['created_at'] = '2026-11-29'
    with pytest.raises(ValueError): validate_document({'drawings':[item]})
    item['web']['fibTimeEditedAt'] = '2026-11-30T07:00:00Z'
    assert validate_document({'drawings':[item]})['drawings'][0]['web']['fibTimeEditedAt']


def test_legacy_renderer_does_not_draw_or_bulk_delete_as_an_ordinary_path():
    from types import SimpleNamespace
    from gui.chart_workspace import ChartWorkspaceDialog
    item=drawing()
    legacy=SimpleNamespace(value={'drawings':[item]},replay_index=None,
        history=SimpleNamespace(value={'drawings':[item]}))
    assert ChartWorkspaceDialog._visible_drawings(legacy)==[]
    # No corresponding reachable item: no delete, commit, GUI confirmation or write.
    ChartWorkspaceDialog.remove_scope(legacy,'drawings')
    assert legacy.history.value['drawings']==[item]


@pytest.mark.parametrize('script', ['chart_fib_time.cjs', 'chart_tv_bundle_regression.cjs'])
def test_native_asset_and_meaningful_javascript_cases(script):
    node = shutil.which('node')
    if not node: pytest.skip('Node is needed for canvas-geometry tests')
    result = subprocess.run([node, str(ROOT/'tests'/script)], capture_output=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
