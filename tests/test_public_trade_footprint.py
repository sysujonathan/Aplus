"""Public source, exact taker volumes and the current chart bridge (no live calls in CI)."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from gui.chart_bridge import ChartBridge
from gui.chart_embed import ChartSessionBridge
from gui.chart_export import export_official_footprint, save_footprint_csv
from workbench import public_trade_footprint as fp

T = 1_797_120_000_000  # intentionally fixed, UTC day at 00:00
T -= T % 86_400_000
INFO = {'symbols':[{'symbol':'BTCUSDT','baseAsset':'BTC','quoteAsset':'USDT','isSpotTradingAllowed':True,
                    'baseAssetPrecision':8,'filters':[{'filterType':'PRICE_FILTER','tickSize':'0.01000000'}]}]}


def fill(i, at, price, qty, sell):
    return dict(id=i, time=T+at, price=price, qty=qty, isBuyerMaker=sell)


ROWS = [fill(501,59_999,'100.00','0.00000001',True), fill(502,60_000,'100.00','0.01234999',True),
        fill(503,60_000,'100.01','0.10000001',False), fill(504,75_000,'100.01','0.01000000',True),
        fill(505,89_000,'100.02','0.08000000',False), fill(506,120_010,'100.03','0.00000001',False)]


class Reply(io.BytesIO):
    def __init__(self, url, data):
        super().__init__(data)
        self.url=url
    def geturl(self):
        return self.url


def get_window(rows=ROWS, info=INFO, *, now=None):
    def op(url,timeout):
        assert timeout==6
        if url==fp.ORIGIN+'exchangeInfo?symbol=BTCUSDT':data=info
        elif url==fp.ORIGIN+'trades?symbol=BTCUSDT&limit=1000':data=rows
        else:raise AssertionError(url)
        return Reply(url,json.dumps(data).encode())
    return fp.load_window(opener=op,clock=lambda:(T+180000 if now is None else now)/1000)


def bridge(source='Binance', symbol=fp.CODE):
    return ChartBridge(None,dict(identity='isolated',bars=[],revision=0,externalMarket=True,source=source,symbol=symbol))


def test_official_maker_flags_exact_units_sparse_levels_and_scope():
    data=fp.project(get_window(),'m1',None,1,300,2)
    assert (data['count'],data['firstId'],data['lastId'],data['tick'])==(6,501,506,'0.01')
    assert (data['firstUTC'],data['lastUTC'])==(fp.utc_ms(T+59999),fp.utc_ms(T+120010))
    assert [row['complete'] for row in data['bars']]==[False,True,False]
    middle=data['bars'][1]
    assert (middle['buy'],middle['sell'],middle['delta'])==('0.18000001','0.02234999','0.15765002')
    a,b,c=middle['levels']
    assert (a['price'],a['buy'],a['sell'],a['delta'])==('100','0','0.01234999','-0.01234999')
    assert b['total']=='0.11000001' and b['poc'] and not a['poc']
    assert b['up'] and c['up'] and b['stackUp'] and c['stackUp']
    assert not a['down'] and not c['down']
    larger=fp.project(get_window(),'m1',None,10,300,0)['bars'][1]['levels']
    assert len(larger)==1 and larger[0]['price']=='100' and larger[0]['lastPrice']=='100.09'
    assert larger[0]['total']=='0.20235'
    # Missing price ticks are not contiguous for diagonal/stack comparisons.
    sparse=[fill(20,1000,'100.00','1',True),fill(21,1000,'100.02','9',False)]
    assert not any(x['up'] or x['stackUp'] for x in fp.project(get_window(sparse),'m1',None,1,300,2)['levels'])


def test_replay_never_exposes_future_ids_or_closes_unseen_bar():
    w=get_window()
    earlier=fp.project(w,'m1',T+59998)
    assert earlier['state']=='empty' and 'lastId' not in earlier and 'duplicates' not in earlier
    assert earlier['fetchedUTC'] is None
    at=fp.project(w,'m1',T+60000)
    assert [b['count'] for b in at['bars']]==[1,2] and at['lastId']==503
    assert not any(b['complete'] for b in at['bars']) and '100.02' not in [r['price'] for r in at['levels']]
    assert at['ageAtReadMs'] is None and at['duplicates'] is None
    assert not fp.project(w,'m1',T+120009)['bars'][1]['complete']
    assert fp.project(w,'m1',T+120010)['bars'][1]['complete']
    assert fp.project(get_window([]),'m1',None)['state']=='empty'
    stale=fp.project(get_window(now=T+500000),'m1',None)
    assert stale['ageAtReadMs']==379990


@pytest.mark.parametrize('bad,why',[
    ([ROWS[0],ROWS[2]],'ID'),([ROWS[1],ROWS[0]],'ID'),
    ([ROWS[0],dict(ROWS[0],qty='1')],'ID'),([dict(ROWS[0],isBuyerMaker=1)],'maker'),
    ([dict(ROWS[0],price='100.00019')],'精度'),([dict(ROWS[0],qty='0.000000019')],'精度'),
    ([dict(ROWS[0],qty='0')],'正数'),([dict(ROWS[0],time=T+200000)],'成交时间'),
    ([dict(ROWS[0],time=True)],'成交时间'),([dict(ROWS[0],id=True)],'成交 ID'),
    ([dict(ROWS[0],qty='1e-3')],'十进制'),(ROWS*167,'笔数')])
def test_rejects_bad_exchange_rows(bad,why):
    with pytest.raises(ValueError,match=why):get_window(bad)


def test_explicit_duplicates_grid_metadata_source_and_caps():
    w=get_window([ROWS[0],ROWS[0],*ROWS[1:]])
    assert fp.project(w,'m1',None)['duplicates']==1 and len(w.rows)==6
    for changes in ({'filters':[]},{'baseAssetPrecision':99},{'baseAsset':'ETH'},{'isSpotTradingAllowed':False}):
        with pytest.raises(ValueError):get_window(info={'symbols':[{**INFO['symbols'][0],**changes}]})
    for value in (dict(tick_span=0),dict(ratio=True),dict(stack_size=1),dict(stack_size=97)):
        with pytest.raises(ValueError):fp.project(w,'m1',None,**value)
    with pytest.raises(ValueError):fp.project(w,'m30',None)
    with pytest.raises(ValueError):fp.project(w,'m1',-1)
    with pytest.raises(ValueError,match='重定向'):
        fp.load_window(opener=lambda url,timeout:Reply('https://invalid.example/',b'{}'))
    with pytest.raises(ValueError,match='大小'):
        fp.load_window(opener=lambda url,timeout:Reply(url,b'0'*(fp.MAX_BODY+1)))


def test_bridge_refresh_is_manual_throttled_and_export_cannot_forge_or_leak(monkeypatch,tmp_path):
    w=get_window()
    calls=[]
    def load():
        calls.append(1);return w
    monkeypatch.setattr(fp,'load_window',load);b=bridge()
    assert b.read_public_footprint(False,'m1')['state']=='unread' and calls==[]
    for obj in (bridge('not-binance'),bridge(symbol='sh.600001')):
        with pytest.raises(ValueError,match='仅 Binance'):obj.read_public_footprint(True,'m1')
    with pytest.raises(ValueError,match='回放'):b.read_public_footprint(True,'m1',T)
    assert calls==[]
    assert b.read_public_footprint(True,'m1')['count']==6
    with pytest.raises(ValueError,match='15 秒'):b.read_public_footprint(True,'m1')
    replay=b.read_public_footprint(False,'m1',T+60000)
    assert replay['lastId']==503 and calls==[1]
    out=tmp_path/'out.csv'
    base=dict(unit='m1',ticks=1,ratio=300,stacks=2,cutoff=T+60000,firstId=501,lastId=503)
    result=export_official_footprint(b,{**base,'rows':[['forged']]},lambda _:out)
    assert result['ok']
    rows=list(csv.DictReader(out.open(encoding='utf-8-sig')))
    assert all(r['读取UTC']=='' for r in rows)
    assert len(rows)==3 and all(r['窗口末笔ID']=='503' and r['方向口径'].startswith('交易所') for r in rows)
    assert rows[-1]['主动买BTC']=='0.10000001' and rows[-1]['档首价USDT']=='100.01'
    assert not any('forged' in str(r) or '100.02' in str(r) for r in rows)
    with pytest.raises(ValueError,match='窗口已改变'):
        export_official_footprint(b,dict(base,lastId=999),lambda _:pytest.fail('must reject before dialog'))
    assert not save_footprint_csv(replay,lambda _:None)['ok']
    b._public_next=0
    def fail():raise ValueError('bad')
    monkeypatch.setattr(fp,'load_window',fail)
    with pytest.raises(ValueError,match='bad'):b.read_public_footprint(True,'m1')
    assert b.read_public_footprint(False,'m1')['lastId']==506


def test_old_embed_token_and_switched_chart_cannot_publish_results(monkeypatch):
    obj=ChartSessionBridge.__new__(ChartSessionBridge);obj.current=bridge()
    obj._lock=threading.RLock();obj.active_token=17
    with pytest.raises(ValueError,match='图表页面已切换'):
        obj.read_public_footprint(False,'m1',session_token=3)
    def changed(*args):
        obj.current=bridge(symbol='sh.600001')
        return {}
    monkeypatch.setattr(obj.current,'read_public_footprint',changed)
    with pytest.raises(ValueError,match='图格已切换'):
        obj.read_public_footprint(False,'m1',session_token=17)


@pytest.mark.native_process
@pytest.mark.skipif(os.name!='nt', reason='Real Windows Edge WebView2')
def test_official_public_footprint_webview(tmp_path):
    subprocess.run([sys.executable, str(Path(__file__).with_name('public_footprint_probe.py')), str(tmp_path/'probe')],
                   check=True, timeout=90)
