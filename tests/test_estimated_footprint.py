"""The native export must be reproducible from the exact lower-minute chart sample, never its pasted CSV."""
import csv
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import threading

import pytest

from gui.estimated_footprint import CN, COLS, METHOD, export, price_rows, project
from gui.chart_embed import ChartSessionBridge


NOW = datetime(2026,12,10,16,tzinfo=CN)
ROOT = Path(__file__).resolve().parents[1]


def fixture():
    def row(m,o,h,l,c,v):
        return dict(date='2026-12-10 09:'+str(m),open=o,high=h,low=l,close=c,volume=v)
    sub=[row(30,10,10,10,10,5),row(31,10,11,10,11,100),row(32,11,11,10,10,70),
         row(33,10.5,10.5,10.5,10.5,20),row(34,10.5,10.5,10.5,10.5,0),row(35,10.5,10.5,10.5,10.5,45)]
    parent=row(35,10,11,10,10.5,240)
    pack=lambda r:[r['date'],*[r[k] for k in COLS]]
    boot=dict(identity='unit:A',symbol='sh.600000',externalMarket=False,live={'source':'腾讯分钟行情'},
              barClock={'sessions':[[570,690],[780,900]],'days':{'2026-12-10':True}},series={'m5':[parent],'m1':sub})
    req=dict(symbol='sh.600000',identity='unit:A',unit='m5',end=parent['date'],finer=1,cutoff=None,
             parent=pack(parent),children=[pack(r) for r in sub],bins=8,area=70,ratio=300,stacks=2)
    return boot,req


def test_genuine_native_data_only_and_atomic_csv(tmp_path):
    b,r=fixture();s=project(b,r,NOW)
    assert (s['total'],s['count'],s['zero'],s['method'])==(240,6,1,METHOD)
    assert sum(row['total'] for row in s['levels'])==pytest.approx(240)
    assert sum(row['delta'] for row in s['levels'])==pytest.approx(100)
    assert sum(row['poc'] for row in s['levels'])==1
    class Bridge:
        def read_estimated_footprint(self,q,tok):
            assert tok==5
            return project(b,q,NOW)
    out=tmp_path/'a.csv';query=dict(r,token=s['token'],rows=[['forged']],source='wrong')
    good=lambda token: token==s['token']
    assert export(Bridge(),query,lambda _:out,5,good)=={'ok':True,'rows':8}
    with out.open(encoding='utf-8-sig') as fp:rows=list(csv.DictReader(fp))
    assert all(METHOD==q['方向和分档口径'] and q['行情来源']=='腾讯分钟行情' and q['已核对子柱数']=='6' for q in rows)
    assert not any('forged' in str(q) or '主动买' in str(list(q)) for q in rows)
    assert sum(float(q['估算合计（股）']) for q in rows)==pytest.approx(240)
    assert not export(Bridge(),query,lambda _:None,5,good)['ok']
    content=out.read_bytes();checks=iter([True,False])
    with pytest.raises(ValueError,match='已改变'):
        export(Bridge(),query,lambda _:out,5,lambda _:next(checks))
    assert out.read_bytes()==content
    with pytest.raises(ValueError,match='已改变'):
        export(Bridge(),dict(query,token='old'),lambda _:pytest.fail('must not show dialog'),5,good)
    assert project(b,dict(r,cutoff='2026-12-10 09:35'),NOW)['token']!=s['token']


@pytest.mark.parametrize('mode', ['parent_missing','partial_parent','volume_mismatch','sub_missing','partial_child','duplicate',
                                  'wrong_instrument','wrong_proof','foreign','wrong_source','wrong_identity','bad_time',
                                  'lunch','future','closed_day','zero_denominator_input','after_cutoff','bad_bins','bad_ratio','bad_stacks'])
def test_unverified_no_levels(mode):
    b,r=fixture();sub=b['series']['m1'];parent=b['series']['m5'][0];now=NOW
    if mode=='parent_missing':b['series']['m5']=[]
    if mode=='partial_parent':parent['volumePartial']=True
    if mode=='volume_mismatch':parent['volume']=239;r['parent'][-1]=239
    if mode=='sub_missing':sub.pop(2)
    if mode=='partial_child':sub[2]['volumePartial']=True
    if mode=='duplicate':sub.append(dict(sub[2]))
    if mode=='wrong_instrument':r.update(symbol='sz.000001')
    if mode=='wrong_proof':r['children'][1][-1]=0
    if mode=='foreign':b['externalMarket']=True
    if mode=='wrong_source':b['live']['source']='Binance'
    if mode=='wrong_identity':r['identity']='another pane'
    if mode=='bad_time':r['end']='2026-02-30 09:35'
    if mode=='lunch':r['end']='2026-12-10 12:00'
    if mode=='future':now=NOW.replace(hour=9,minute=34)
    if mode=='closed_day':b['barClock']['days']['2026-12-10']=False
    if mode=='zero_denominator_input':
        for row in sub:row['volume']=0
        for row in r['children']:row[-1]=0
        parent['volume']=0;r['parent'][-1]=0
    if mode=='after_cutoff':r['cutoff']='2026-12-10 09:34'
    if mode=='bad_bins':r['bins']=True
    if mode=='bad_ratio':r['ratio']=99
    if mode=='bad_stacks':r['stacks']=1
    with pytest.raises(ValueError):project(b,r,now)


def test_cached_proof_allowed_for_paging_but_never_repairs_known_bad_or_changed_native_rows():
    b,r=fixture();cached=deepcopy(b['series'])
    b['series']['m1'].pop(1)
    assert project(b,r,NOW,cached.__getitem__)['total']==240
    b['series']['m1'][1]['volumePartial']=True
    with pytest.raises(ValueError,match='缺量'):project(b,r,NOW,cached.__getitem__)
    del b['series']['m1'][1]['volumePartial'];b['series']['m1'][1]['volume']=5
    with pytest.raises(ValueError,match='依据不同'):project(b,r,NOW,cached.__getitem__)


def test_zero_placeholder_does_not_flip_a_later_traded_doji():
    rows=[['t',10,10,10,10,100],['t',99,99,99,99,0],['t',10,10,10,10,100]]
    v=price_rows(rows,8,70,300,0)
    assert v==price_rows([rows[0],rows[2]],8,70,300,0)
    assert (v['levels'][0]['up'],v['levels'][0]['down'],v['delta'])==(200,0,200)


@pytest.mark.parametrize('size,source_size', [(15,5),(30,5),(60,1),(60,5)])
def test_longer_period_keeps_its_true_lower_source_or_refuses_the_gap(size,source_size):
    b,r=fixture();start=NOW.replace(hour=13,minute=0);low=[]
    for ix in range(1,size//source_size+1):
        t=start+timedelta(minutes=ix*source_size);p=10+ix/100;o=p-.01
        low.append(dict(date=t.strftime('%Y-%m-%d %H:%M'),open=o,high=p,low=o,close=p,volume=20))
    pack=lambda row:[row['date'],*[row[k] for k in COLS]]
    parent=dict(date=low[-1]['date'],open=low[0]['open'],high=low[-1]['high'],low=low[0]['low'],close=low[-1]['close'],volume=20*len(low))
    b['series']={'m'+str(size):[parent],'m'+str(source_size):low}
    r.update(unit='m'+str(size),finer=source_size,end=parent['date'],parent=pack(parent),children=list(map(pack,low)))
    v=project(b,r,NOW);assert v['finer']==source_size and v['delta']==pytest.approx(parent['volume'])
    low.pop(1)
    with pytest.raises(ValueError,match='不完整'):project(b,r,NOW)


def test_actual_chart_algorithm_and_native_match_every_bin():
    # Use the JS code called by the canvas, not a handwritten JS copy of the Python implementation.
    rng=random.Random(4206);cases=[]
    for i in range(55):
        rows=[];point=rng.randint(960,1040)
        for j in range(rng.randint(5,62)):
            o=point;c=o+rng.choice([-4,-1,0,0,1,4]);l=min(o,c)-rng.randint(0,2);h=max(o,c)+rng.randint(0,2);point=c
            rows.append([str(j),o/100,h/100,l/100,c/100,rng.choice([0,1,20,200,700])])
        if not any(r[5] for r in rows):rows[0][5]=1
        cases.append(dict(rows=rows,bins=rng.choice([8,13,24,96]),area=rng.choice([1,67,70,100]),
                          ratio=rng.choice([100,150,450]),stacks=rng.choice([0,2,3,7])))
    cases.append(dict(rows=[['t',10,10,10,10,100],['z',99,99,99,99,0],['t',10,10,10,10,100]],bins=8,area=70,ratio=300,stacks=0))
    exe=subprocess.run(['node',str(ROOT/'tests/estimated_footprint_oracle.cjs')],input=json.dumps(cases),
        capture_output=True,text=True,encoding='utf-8',check=True,timeout=30)
    out=json.loads(exe.stdout)
    for case,reference in zip(cases,out):
        actual=price_rows(**case)
        for key in ['total','delta','poc','val','vah']:assert actual[key]==pytest.approx(reference[key],abs=1e-8)
        assert len(reference['levels'])==len(actual['levels'])
        for expected,received in zip(reference['levels'],actual['levels']):
            for key,num in received.items():
                if isinstance(num,bool):assert expected[key] is num
                else:assert num==pytest.approx(expected[key],abs=1e-8)


def test_stale_token_and_switch_during_native_read_rejected():
    obj=ChartSessionBridge.__new__(ChartSessionBridge);obj._lock=threading.RLock();obj.active_token=9
    class Switched:
        def read_estimated_footprint(self,req):obj.current=None;return {}
    obj.current=Switched()
    with pytest.raises(ValueError,match='图表页面已切换'):obj.read_estimated_footprint({},7)
    with pytest.raises(ValueError,match='图格已切换'):obj.read_estimated_footprint({},9)


@pytest.mark.native_process
@pytest.mark.skipif(os.name!='nt',reason='Requires Windows WebView2')
def test_estimated_footprint_real_webview_and_native_save(tmp_path):
    subprocess.run([sys.executable,str(Path(__file__).with_name('estimated_footprint_probe.py')),str(tmp_path/'view')],
                   check=True,timeout=90)
