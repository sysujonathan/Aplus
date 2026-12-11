"""Manual drawing only. Real store/bridge, isolated synthetic identity."""
from copy import deepcopy
from pathlib import Path
import subprocess

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.workspace_toolbar import FAVORITE_CHOICES, GROUPS
from workbench.store import Store


ROOT = Path(__file__).resolve().parents[1]


def scenario(tmp_path):
    frame = pd.DataFrame(dict(date=pd.bdate_range('2025-12-01', periods=60).astype(str),
                              open=[10 + i % 7 for i in range(60)], high=20., low=8., close=15., volume=100))
    store = Store(tmp_path)
    context = dict(frame=frame, code='sz.000001', timeframe='daily',
                   record={'source':'test-tickflow','adjustment':'不复权'}, context_kind='candidate')
    return store, context, workspace_boot(store, context)


def pick(boot, variant):
    asof = '2026-04-01T08:00:00Z'
    ps = [dict(index=i, date=boot['bars'][i]['date'], value=v) for i,v in [(3,11.),(8,16.),(16,12.)]]
    return dict(id='p1', type='pitchfork', forkVariant=variant, a=ps[0], b=ps[1], c=ps[2], forkSpan=[5,8],
                forkIdentity=boot['identity'], forkSource=boot['source'], priceBasis=boot['adjustment'],
                forkEditedAt=asof, createdAtDate=asof, width=2, forkInner=True)


@pytest.mark.parametrize('variant', ['pitchfork','schiffPitchfork','modifiedSchiffPitchfork'])
def test_pitchfork_toolbar_save_and_reopen_from_real_store(tmp_path, variant):
    assert variant in dict(FAVORITE_CHOICES)
    assert variant in [item[1] for item in GROUPS['trend'] if len(item) > 1]
    store, context, boot = scenario(tmp_path)
    item = pick(boot, variant)
    assert ChartBridge(store, boot).save_state(dict(timeframe='daily',objects=[item]), 0)['ok']
    reopened = workspace_boot(Store(store.root), context)['drawings']
    assert len(reopened) == 1
    out = reopened[0]
    assert out['forkVariant'] == variant and out['forkInner'] is True
    assert [(out[k]['date'],out[k]['value']) for k in 'abc'] == [(item[k]['date'],item[k]['value']) for k in 'abc']
    assert out['forkSpan'] == [5,8]
    for key in ('forkIdentity','forkSource','priceBasis','forkEditedAt','createdAtDate'):
        assert out[key] == item[key]


@pytest.mark.parametrize('key,wrong', [('forkVariant','guess'),('forkSpan',[True,3]),('forkSpan',[]),
                                       ('forkSource',''),('forkIdentity',''),('forkEditedAt','2025-01-01'),
                                       ('priceBasis','unknown'),('priceBasis','前复权'),('c',None)])
def test_invalid_fork_does_not_replace_persisted_document(tmp_path,key,wrong):
    store, _, boot = scenario(tmp_path)
    bridge = ChartBridge(store,boot)
    item = pick(boot,'pitchfork')
    bridge.save_state(dict(timeframe='daily',objects=[item]), 0)
    before=deepcopy(store.chart_document(boot['identity']))
    with pytest.raises((ValueError,TypeError)):
        bridge.save_state(dict(timeframe='daily',objects=[{**item,key:wrong}]),1)
    assert store.chart_document(boot['identity']) == before


def test_pitchfork_geometry_and_replay_guards():
    subprocess.run(['node',str(ROOT/'tests/chart_pitchfork.cjs')],cwd=ROOT,check=True)
