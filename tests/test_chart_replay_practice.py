"""The selected renderer hands only an identified, confirmed replay to paper."""
from copy import deepcopy
import json
import os

import pandas as pd
import pytest

from gui.chart_bridge import workspace_boot
from gui.chart_embed import ChartSessionBridge
from workbench.chart_replay_practice import OHLCV, provenance
from workbench.market import save_dataset
from workbench.research_lab import get_document, save_document
from workbench.store import Store


def fixture(root):
    s = Store(root)
    frame = pd.DataFrame(dict(date=['2025-09-01','2025-09-02','2025-09-03','2025-09-04'],
        open=[10,14,17,151],low=[9,13,16,150],high=[12,16,20,160],close=[11,15,19,159],volume=[90,100,150,200]))
    def register(f):
        ident = save_dataset(s, 'sh.600000', f, 'tickflow', '前复权')
        return s.rows('SELECT * FROM datasets WHERE id=?',(ident,))[0]
    record = register(frame)
    other = frame.copy()
    other.loc[0,['high','close']] = [14,13]
    rival = register(other)  # Same symbol/day/source/basis; different true close.
    boot = workspace_boot(s,dict(embedded=True,frame=frame,record=record,code=record['code'],timeframe='daily',
        context_kind='watch',workspace={'layout':'paper-test','pane':'0','active':True}))
    boot['embedded'] = True
    bridge = ChartSessionBridge(s, boot, lambda _:None)
    bridge.active_token = 3
    # The real transport retains the accepted control request until the next selection.
    bridge.pending = {'token':3, 'boot':boot}
    return s, boot, bridge, rival


def request(boot, i=0, generation=1, anchor=None):
    row=boot['series']['daily'][i]
    return dict(generation=generation,anchor=anchor or boot['series']['daily'][0]['date'],cutoff=row['date'],
                bar={k:row[k] for k in ('date',*OHLCV)},snapshot=deepcopy(boot['paperDataset']),
                paused=True,unit='daily',identity=boot['identity'])


def test_exact_renderer_does_not_use_newest_snapshot_or_standalone_diary(tmp_path):
    store,boot,bridge,_=fixture(tmp_path)
    key='replay:sh.600000';save_document(store,key,{'date':'2025-09-04','secret':'future journal'},0)
    before=store.path.read_bytes()
    r=request(boot)
    x=bridge.chart_paper(r,'open',None,3)
    assert x['source']['id']==r['snapshot']['id'] and x['anchor']==r['cutoff']
    assert x['account']['date']==r['cutoff'] and not x['orders'] and not x['fills']
    assert len(bridge.current._paper_desk.practice.bars)==1
    assert '2025-09-04' not in json.dumps(x) and 'future journal' not in json.dumps(x)
    quote=bridge.chart_paper(r,'preview',{'op':'submit','values':['buy','market',100,None]},3)
    assert quote['quote']['reference']==11   # NOT 13 from latest same-day revision
    order=bridge.chart_paper(r,'confirm',quote['receipt'],3)
    assert order['orders'][0]['state']=='pending' and not order['fills']
    with pytest.raises(ValueError):bridge.chart_paper(r,'confirm',quote['receipt'],3)
    day2=request(boot,1)
    x=bridge.chart_paper(day2,'open',None,3)
    assert x['account']['date']=='2025-09-02' and x['fills'][0]['price']==14 and len(x['marks'])==2
    assert '2025-09-03' not in json.dumps(x) and '2025-09-04' not in json.dumps(x)
    with pytest.raises(ValueError,match='倒退'):bridge.chart_paper(r,'open',None,3)
    fresh=bridge.chart_paper(request(boot,generation=2),'open',None,3)
    assert not fresh['fills'] and not fresh['orders'] and '2025-09-02' not in json.dumps(fresh)
    with pytest.raises(ValueError,match='旧回放'):bridge.chart_paper(day2,'open',None,3)
    assert get_document(store,key)['revision']==1 and store.path.read_bytes()==before


@pytest.mark.parametrize('field,value', [('paused',False),('unit','weekly'),('generation',True),('identity','elsewhere')])
def test_wrong_context_is_not_actionable(tmp_path,field,value):
    _,boot,bridge,_=fixture(tmp_path)
    with pytest.raises(ValueError):bridge.chart_paper(dict(request(boot),**{field:value}),'open',None,3)
    assert getattr(bridge.current,'_paper_desk',None) is None or not bridge.current._paper_desk.practice


def test_revised_same_day_changed_ohlcv_bad_token_and_switch(tmp_path):
    s,boot,b,rival=fixture(tmp_path);r=request(boot)
    forged=deepcopy(r);forged['snapshot']=provenance(rival,'sh.600000','daily',False)
    with pytest.raises(ValueError):b.chart_paper(forged,'open',None,3)
    forged=deepcopy(r);forged['bar']['close']=13
    with pytest.raises(ValueError):b.chart_paper(forged,'open',None,3)
    for token in (None,True,2):
        with pytest.raises(ValueError):b.chart_paper(r,'open',None,token)
    b.pending={'token':4}
    with pytest.raises(ValueError):b.chart_paper(r,'open',None,3)
    b.pending=None
    b.chart_paper(r,'open',None,3)
    b.current.boot['paperDataset']=provenance(rival,'sh.600000','daily',False)
    with pytest.raises(ValueError):b.chart_paper(r,'open',None,3)
    b.current.boot['paperDataset']=r['snapshot'].copy()
    rec=s.rows('SELECT path FROM datasets WHERE id=?',(r['snapshot']['id'],))[0]
    (s.root/rec['path']).write_bytes(b'broken snapshot')
    with pytest.raises(ValueError,match='校验'):b.chart_paper(r,'open',None,3)


def test_paper_preview_consumed_on_step_and_generation(tmp_path):
    _,boot,b,_=fixture(tmp_path);r=request(boot)
    b.chart_paper(r,'open',None,3)
    q=b.chart_paper(r,'preview',{'op':'submit','values':['buy','limit',100,9]},3)
    later=request(boot,1);b.chart_paper(later,'open',None,3)
    with pytest.raises(ValueError):b.chart_paper(later,'confirm',q['receipt'],3)
    q=b.chart_paper(later,'preview',{'op':'submit','values':['buy','limit',200,9]},3)
    result=b.chart_paper(later,'confirm',q['receipt'],3)
    ident=result['active'][0]['id']
    q=b.chart_paper(later,'preview',{'op':'amend','values':[ident,100,8]},3)
    x=b.chart_paper(later,'confirm',q['receipt'],3)
    assert x['orders'][0]['state']=='cancelled'
    q=b.chart_paper(later,'preview',{'op':'cancel','values':[x['active'][0]['id']]},3)
    assert b.chart_paper(later,'confirm',q['receipt'],3)['active']==[]


def test_ineligible_sources_and_incomplete_snapshots(tmp_path):
    _,boot,b,_=fixture(tmp_path)
    m=boot['paperDataset']
    assert provenance(m,m['code'],'daily',False)==m
    for change in ({'id':'bad'},{'sha256':None},{'adjustment':'unknown'},{'timeframe':'weekly'},{'source':'other'}):
        assert provenance(m|change,m['code'],'daily',False) is None
    assert provenance(m,m['code'],'daily',True) is None
    assert provenance(m,'sh.600001','daily',False) is None
    b.current.boot['workspace']=None
    with pytest.raises(ValueError):b.chart_paper(request(boot),'open',None,3)

def test_undated_or_not_yet_confirmed_row_is_never_passed_to_the_account(tmp_path,monkeypatch):
    _,boot,b,_=fixture(tmp_path)
    monkeypatch.setattr('workbench.market.completed_date',lambda:'2025-09-01')
    first=request(boot)
    assert b.chart_paper(first,'open',None,3)['account']['date']=='2025-09-01'
    with pytest.raises(ValueError):b.chart_paper(request(boot,1),'open',None,3)
    assert len(b.current._paper_desk.practice.bars)==1
    with pytest.raises(ValueError):b.chart_paper(first|{'cutoff':None},'open',None,3)


def test_in_page_history_transport_carries_only_its_new_snapshot_identity(tmp_path):
    from gui.chart_embed import EmbeddedChartHost, read_notification
    _,boot,_,rival=fixture(tmp_path)
    host=EmbeddedChartHost.__new__(EmbeddedChartHost)
    host.closed=lambda:False
    host.closing=False;host.token=7;host._history_identity=boot['identity']
    host.history=tmp_path/'history.json'
    newmeta=provenance(rival,boot['symbol'],'daily',False)
    assert host.push_history({'context_kind':'watch'},prepared_boot=boot|{'paperDataset':newmeta})
    sent=read_notification(host.history)
    assert sent['token']==7 and sent['boot']['paperDataset']==newmeta
    assert 'drawings' not in sent['boot'] and 'workspace' not in sent['boot']


@pytest.mark.skipif(os.name!='nt',reason='actual Windows WebView2 renderer')
def test_native_replay_can_place_paper_order_without_future_ledger(tmp_path):
    from pathlib import Path
    import subprocess
    import sys
    probe=Path(__file__).with_name('chart_replay_practice_probe.py')
    done=subprocess.run([sys.executable,str(probe),str(tmp_path)],capture_output=True,timeout=100)
    assert done.returncode==0,(done.stdout+done.stderr).decode('utf-8',errors='replace')
