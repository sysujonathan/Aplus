"""No production database is involved: isolate the picker, pane and destination."""
import csv
from copy import deepcopy
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from gui.chart_annotation_export import FIELDS, save_chart_annotations


def sample():
    p = {'time': '2026-12-02 09:35:00', 'price': 2.135678901, 'role': 'A', 'offset': 0}
    obj = dict(category='用户绘图', id='kept-uuid', name='=1+2', type='trend', basis='不复权',
               scope='pane', ownerLayout='L', ownerPane='1', available='2026-12-02', anchors=[p])
    mark = dict(obj, category='策略标注', strategy='MTR_MASTER', key='vector:D', name='S', type='marker')
    return dict(symbol='sh.SAMPLE', period='daily', layout='L', pane='1', source='合成测试',
                adjustment='前复权', cutoff='', objects=[obj, mark])


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def test_csv_distinct_stable_ids_precision_and_scope(tmp_path):
    data = sample()
    target, names = tmp_path / 'output.csv', []
    choose = lambda name: names.append(name) or (target,)
    assert save_chart_annotations(data, choose) == {'ok': True, 'count': 2}
    assert names == ['Aplus-sh.SAMPLE-daily-annotations.csv']
    user, marker = read(target)
    assert set(user) == set(FIELDS)
    assert (user['名称'], user['对象ID'], user['价格']) == ("'=1+2", 'kept-uuid', '2.135678901')
    assert (user['对象价格口径'], user['图表复权'], user['归属图格']) == ('不复权', '前复权', '1')
    assert marker['对象ID'].startswith('strategy:')
    data.update(layout='Q', pane='0', cutoff='2026-12-02')
    data['objects'] = [data['objects'][-1]]*2
    assert save_chart_annotations(data, choose)['ok']
    m1, m2 = read(target)
    assert marker['对象ID'] == m1['对象ID'] != m2['对象ID']


def test_cancel_and_failed_save_are_atomic(tmp_path):
    target = tmp_path / 'existing.csv'
    target.write_bytes(b'existing')
    data = sample()
    before = deepcopy(data)
    for cancel in (None, (), '', []):
        assert save_chart_annotations(data, lambda _: cancel) == {'ok': False}
    assert data == before
    data['objects'][-1]['anchors'][0]['price'] = float('inf')
    with pytest.raises(ValueError):
        save_chart_annotations(data, lambda _: target)
    assert target.read_bytes() == b'existing'
    assert list(tmp_path.iterdir()) == [target]


def test_layout_menu_routes_only_to_the_active_host():
    from gui.workspace_controls import WorkspaceControls

    menu, hosts = Mock(), [Mock(), Mock()]
    state = NS(layouts=[], layout_manager=Mock(), current={'name': '测试', 'id': 'L'}, favorite_layouts=[],
               rename=Mock(), save=Mock(), delete=Mock(), _toggle_favorite_layout=Mock(),
               _refresh_layout_shortcuts=Mock(), _show_layout_shape=Mock(), caption=Mock(),
               _menu=lambda _: menu, grid=NS(_active_slot=1, _slots=[NS(_embedded=h) for h in hosts],
                                             current_item=lambda: NS(code='sh.SAMPLE')))
    state.command = lambda kind, val: WorkspaceControls.command(state, kind, val)
    WorkspaceControls._layout_menu(state)
    actions = {c.kwargs['label']: c.kwargs['command'] for c in menu.add_command.call_args_list}
    assert '导出图表数据…' in actions
    actions['导出策略与绘图…']()
    hosts[1].command.assert_called_once_with('action', 'exportAnnotations')
    hosts[0].command.assert_not_called()


def test_rendered_object_export_js_contract():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required for the chart script tests')
    script = Path(__file__).with_name('chart_annotation_export.cjs')
    try:
        run = subprocess.run([node, str(script)], capture_output=True, text=True, encoding='utf-8', timeout=20)
    except subprocess.TimeoutExpired as exc:
        pytest.fail(f'Annotation contract exceeded 20s; stdout={exc.stdout!r}; stderr={exc.stderr!r}')
    assert run.returncode == 0, run.stdout + run.stderr
