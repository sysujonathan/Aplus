"""Price note keeps a precise quoted A, independent box B and safe legacy carrier."""
from copy import deepcopy

import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.workspace_toolbar import FAVORITE_CHOICES, GROUPS
from tests.test_chart_pitchfork import scenario
from workbench.chart_workspace import validate_document


def test_price_note_round_trip_preserves_two_anchors_and_verbatim_text(tmp_path):
    store, context, boot = scenario(tmp_path)
    assert dict(FAVORITE_CHOICES)['priceNote'] == '价格注释'
    assert ('价格注释', 'priceNote') in GROUPS['text']
    a = {'index': 8, 'date': boot['bars'][8]['date'], 'value': 13.25}
    b = {'index': 13, 'date': boot['bars'][13]['date'], 'value': 16}
    item = dict(id='note1', name='价格注释', type='priceNote', a=a, b=b,
                priceBasis='不复权', priceNoteSource='test-tickflow', text='<b>验收\n线</b>',
                color='#3268aa', backgroundColor='#282828', createdAtDate=boot['bars'][-1]['date'])
    bridge = ChartBridge(store, boot)
    assert bridge.save_state({'timeframe': 'daily', 'objects': [item]}, 0)['ok']
    doc = store.chart_document(boot['identity'])
    carrier, = doc['drawings']
    assert carrier['kind'] == 'trend' and carrier['visible'] is False
    assert carrier['points'] == [[a['date'], a['value']], [b['date'], b['value']]]
    drawing, = workspace_boot(store, context)['drawings']
    assert (drawing['a'], drawing['b'], drawing['text'], drawing['type'], drawing['visible']) == (a,b,item['text'],'priceNote',True)
    old = deepcopy(doc)
    old['drawings'][0]['visible'] = True
    assert validate_document(old)['drawings'][0]['visible'] is False
    rev = doc['revision']
    for change in [{'b':a}, {'text':'x'*121}]:
        with pytest.raises(ValueError,match='价格注释'):
            bridge.save_state({'timeframe':'daily','objects':[{**item,**change}]}, rev)
        assert store.chart_document(boot['identity']) == doc
