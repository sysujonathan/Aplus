from copy import deepcopy

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from workbench.drawing_price_basis import copy_to_price_basis
from workbench.market import save_dataset
from workbench.store import Store


def test_drawing_price_copy_verifies_each_anchor_and_keeps_original(tmp_path):
    store = Store(tmp_path)
    code = 'sh.600000'
    raw = pd.DataFrame(dict(date=['2026-11-16','2026-11-17'], open=[10,12],
                            high=[11,13], low=[9,11], close=[10,12], volume=500))
    adjusted = raw.copy()
    prices = ['open','high','low','close']
    adjusted[prices] = raw[prices].mul([.5, .8], axis=0)
    save_dataset(store, code, raw, 'baostock', '不复权')
    snapshot = save_dataset(store, code, adjusted, 'baostock', '前复权')
    boot = workspace_boot(store, dict(frame=adjusted, code=code, timeframe='daily',
        record=dict(source='baostock', adjustment='前复权', id=snapshot)))
    bridge = ChartBridge(store, boot)
    line = dict(id='line', type='trend', priceBasis='不复权',
                a=dict(index=0,value=11), b=dict(index=1,value=14))
    bridge.save_state(dict(timeframe='daily', objects=[line]))
    saved = store.chart_document(boot['identity'])
    copy = bridge.preview_drawing_price_basis('line', 'daily')
    assert copy['id'] != 'line' and copy['priceDataset'] == snapshot
    assert [copy['a']['value'], copy['b']['value']] == pytest.approx([5.5, 11.2])
    assert store.chart_document(boot['identity']) == saved
    bridge.save_state(dict(timeframe='daily', objects=[line, copy]))
    drawings = store.chart_document(boot['identity'])['drawings']
    assert next(obj for obj in drawings if obj['id'] == 'line') == saved['drawings'][0]
    converted = next(obj for obj in drawings if obj['id'] == copy['id'])
    back = copy_to_price_basis(store, converted, code=code, source='baostock',
        target='不复权', adjusted_snapshot=snapshot, created_at='2026-11-17')
    assert [price for _,price in back['points']] == pytest.approx([11, 14])
    older = deepcopy(converted)
    older['web'].pop('priceDataset')
    with pytest.raises(ValueError, match='绘图创建时'):
        copy_to_price_basis(store, older, code=code, source='baostock',
            target='不复权', adjusted_snapshot=snapshot, created_at='2026-11-17')


def test_rejects_same_day_prices_without_one_verified_factor(tmp_path):
    store = Store(tmp_path)
    code = 'sh.600000'
    raw = pd.DataFrame(dict(date=['2026-11-17'], open=[12], high=[13],
                            low=[11], close=[12], volume=[500]))
    save_dataset(store, code, raw, 'baostock', '不复权')
    snapshot = save_dataset(store, code, raw.assign(close=11), 'baostock', '前复权')
    line = dict(kind='ray', points=[['2026-11-17 10:00', 8]], web=dict(priceBasis='不复权'))
    with pytest.raises(ValueError, match='开高低收'):
        copy_to_price_basis(store, line, code=code, source='baostock', target='前复权',
                            adjusted_snapshot=snapshot, created_at='2026-11-17')
