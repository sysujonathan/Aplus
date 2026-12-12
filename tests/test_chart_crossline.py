"""The canonical crossline persists as a hidden single-anchor legacy carrier."""
from copy import deepcopy

import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.workspace_toolbar import FAVORITE_CHOICES, GROUPS
from tests.test_chart_pitchfork import scenario
from workbench.chart_workspace import validate_document
from workbench.store import Store


def test_crossline_is_one_tool_and_round_trips_through_the_store(tmp_path):
    assert dict(FAVORITE_CHOICES)['crossLine'] == '交叉线'
    assert ('交叉线', 'crossLine') in GROUPS['trend']
    store, ctx, boot = scenario(tmp_path)
    a = {'index': 17, 'date': boot['bars'][17]['date'], 'value': 16.25}
    obj = dict(id='cross-1', name='交叉线', type='crossLine', priceBasis='不复权', a=a,
               b={**a, 'value': 13}, crossLineShowPrice=False, crossLineShowTime=True,
               color='#123456', dash='dashed', width=3, createdAtDate=boot['bars'][-1]['date'])
    assert ChartBridge(store, boot).save_state({'timeframe': 'daily', 'objects': [obj]}, 0)['ok']
    doc = store.chart_document(boot['identity'])
    carrier, = doc['drawings']
    assert carrier['kind'] == 'vertical' and carrier['visible'] is False
    assert carrier['points'] == [[a['date'], a['value']]]
    value, = workspace_boot(Store(tmp_path), ctx)['drawings']
    assert value['type'] == 'crossLine' and value['visible'] is True
    assert value['a'] == value['b'] == a
    assert (value['crossLineShowPrice'], value['crossLineShowTime']) == (False, True)
    assert (value['color'], value['dash'], value['width']) == ('#123456', 'dashed', 3)
    # Old readers may change the hidden flag. The next current read must
    # re-hide the carrier, without discarding the original interactive shape.
    old = deepcopy(doc)
    old['drawings'][0]['visible'] = True
    assert validate_document(old)['drawings'][0]['visible'] is False
    old['drawings'][0]['web']['crossLineVersion'] = True
    with pytest.raises(ValueError, match='交叉线格式'):
        validate_document(old)


def test_crossline_rejects_non_boolean_display_switch_without_losing_old_drawings(tmp_path):
    store, _, boot = scenario(tmp_path)
    a = {'index': 5, 'date': boot['bars'][5]['date'], 'value': 15}
    bridge = ChartBridge(store, boot)
    drawing = dict(id='cross2', type='crossLine', a=a, priceBasis='不复权')
    assert bridge.save_state({'timeframe': 'daily', 'objects': [drawing]}, 0)['ok']
    before = store.chart_document(boot['identity'])
    with pytest.raises(ValueError, match='交叉线显示设置'):
        bridge.save_state({'timeframe': 'daily', 'objects': [
            {**drawing, 'crossLineShowPrice': 'yes'}]}, before['revision'])
    assert store.chart_document(boot['identity']) == before
