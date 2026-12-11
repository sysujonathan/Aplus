"""Anonymous demo-only public snapshots: transport identity, degradation and trade isolation."""
from io import BytesIO
import json
import os
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

from workbench.okx_public_demo import OKXError, public_demo_check


STAMP = '1796911800000'
SEC = int(STAMP) / 1000
SPOT = {'instId':'BTC-USDT','instType':'SPOT','baseCcy':'BTC','quoteCcy':'USDT',
        'state':'live','tickSz':'0.1','minSz':'0.001','lotSz':'0.0001'}
SWAP = {'instId':'BTC-USDT-SWAP','instType':'SWAP','ctType':'linear','ctValCcy':'BTC',
        'settleCcy':'USDT','ctVal':'0.01','ctMult':'1','state':'live','tickSz':'0.1',
        'minSz':'1','lotSz':'1'}


class Reply(BytesIO):
    status = 200


def scripted(rows):
    calls = []
    def open_url(req, timeout):
        assert req.method == 'GET' and req.data is None and timeout <= 8
        assert dict((k.lower(),v) for k,v in req.header_items()) == {
            'accept':'application/json','user-agent':'Aplus/OKX-public-demo','x-simulated-trading':'1'}
        calls.append(urlparse(req.full_url))
        row = rows[len(calls)-1]
        if isinstance(row, BaseException):
            raise row
        if isinstance(row, bytes):
            return Reply(row)
        return Reply(json.dumps({'code':'0','data':[row]}).encode())
    return calls, open_url


def ticker(row=SPOT):
    return {'instId':row['instId'],'instType':row['instType'],'ts':STAMP,'last':'12345.67'}


@pytest.mark.parametrize('region,host,kind,sp,unit',[('全球','openapi.okx.com','SPOT',SPOT,'BTC'),
    ('美国 / 澳大利亚','us.okx.com','SWAP',SWAP,'张'),('欧洲经济区','eea.okx.com','SPOT',SPOT,'BTC')])
def test_expected_host_two_anonymous_demo_gets(region,host,kind,sp,unit):
    calls, read = scripted([sp,ticker(sp)])
    s=public_demo_check(region,kind,opener=read,clock=lambda:SEC)
    assert '12345.67' in s and '账户、权限和费率未验证' in s and unit in s
    assert all(x.netloc==host and x.scheme=='https' for x in calls)
    assert [x.path for x in calls]==['/api/v5/public/instruments','/api/v5/market/ticker']
    assert parse_qs(calls[0].query)=={'instId':[sp['instId']],'instType':[kind]}
    assert parse_qs(calls[1].query)=={'instId':[sp['instId']]}
    if kind=='SWAP': assert '每张 0.01 BTC' in s


@pytest.mark.parametrize('row',[dict(SPOT,instType='SWAP'),dict(SPOT,instId='ETH-USDT'),
    dict(SPOT,quoteCcy='EUR'),dict(SPOT,minSz='0'),dict(SPOT,tickSz=None),
    b'{"code":"0","data":[]}', b'{"code":"50113","data":[]}',pytest.param(b'x'*65537, id='oversized-reply')])
def test_invalid_spec_or_identity_never_loads_quote(row):
    calls,read=scripted([row])
    with pytest.raises(OKXError):
        public_demo_check('全球','SPOT',opener=read)
    assert len(calls)==1


@pytest.mark.parametrize('patch',[{'ctValCcy':'ETH'},{'ctMult':'100'},{'ctType':'inverse'}])
def test_contract_units_not_assumed(patch):
    calls,read=scripted([dict(SWAP,**patch)])
    with pytest.raises(OKXError):
        public_demo_check('全球','SWAP',opener=read)
    assert len(calls)==1


def test_unsupported_region_instrument_cannot_make_requests_or_fallback():
    calls,read=scripted([])
    for region,kind in (('elsewhere','SPOT'),('全球','OTHER')):
        with pytest.raises(OKXError):
            public_demo_check(region,kind,opener=read)
    assert not calls
    calls,read=scripted([dict(SPOT,state='suspend')])
    assert '暂停' in public_demo_check('全球','SPOT',opener=read) and len(calls)==1
    error=HTTPError('https://openapi.okx.com',403,'forbidden',{},BytesIO(b'do not display raw body'))
    calls,read=scripted([error])
    with pytest.raises(OKXError,match='HTTP 403') as caught:
        public_demo_check('全球','SPOT',opener=read)
    assert 'raw body' not in str(caught.value) and len(calls)==1


@pytest.mark.parametrize('row,now',[(ticker(),SEC+61),(ticker(),SEC-6),(dict(ticker(),instType='SWAP'),SEC),
    (dict(ticker(),ts='missing'),SEC),(dict(ticker(),last='NaN'),SEC),(OSError('sensitive network details'),SEC)])
def test_failing_or_stale_quote_preserves_verified_spec_only(row,now):
    calls,read=scripted([SPOT,row])
    text=public_demo_check('全球','SPOT',opener=read,clock=lambda:now)
    assert len(calls)==2 and '步长 0.1 USDT' in text and '参考报价不可用' in text
    assert '12345.67' not in text and 'sensitive' not in text


@pytest.mark.native_process
@pytest.mark.skipif(os.name!='nt',reason='Windows Tk spot and swap')
@pytest.mark.parametrize('kind',['SPOT','SWAP'])
def test_windows_real_menu_no_read_private_fields_no_trade_state(monkeypatch,kind):
    import ttkbootstrap as ttk
    from gui import okx_trade,okx_swap_trade
    used=[]
    def forbidden(*_args,**_kwargs): raise AssertionError('private flow touched')
    def check(region,market):
        used.append((region,market))
        return 'mocked public receipt: BTC only; simulated request'
    monkeypatch.setattr(okx_trade,'public_demo_check',check)
    root=ttk.Window(themename='darkly');root.withdraw()
    cls=okx_trade.OKXTradeDialog if kind=='SPOT' else okx_swap_trade.SwapTradeDialog
    dialog=cls(root,client_factory=forbidden);dialog.withdraw()
    try:
        for entry in dialog._credentials: monkeypatch.setattr(entry,'get',forbidden)
        assert str(dialog.public_button.cget('state'))=='normal'
        dialog.public_button.invoke()
        limit=time.monotonic()+4
        while dialog._future is not None and time.monotonic()<limit:
            root.update();time.sleep(.01)
        assert used==[('全球',kind)] and 'mocked public receipt' in dialog.public_note.get()
        assert dialog._client is dialog._rules is dialog._unconfirmed is None
        assert str(dialog.review_button.cget('state'))=='disabled'
        assert str(dialog.lookup_button.cget('state'))=='disabled'
        dialog.region.set('欧洲经济区');root.update()
        assert 'mocked public receipt' not in dialog.public_note.get()
        dialog.environment.set('实盘');root.update()
        assert str(dialog.public_button.cget('state'))=='disabled'
        dialog._check_public()
        assert len(used)==1
    finally:
        dialog.destroy();root.destroy()
