from copy import deepcopy
from datetime import datetime, timezone
import json
from threading import RLock
from types import SimpleNamespace

import pytest

from gui.chart_share import SnapshotUI, capture, render, unpack, _pack, FORMAT, MAX_BYTES

BUILD = '2026.12.10.1@' + 'a' * 40
NOW = datetime(2026, 12, 10, 13, tzinfo=timezone.utc)


def sample():
    def row(d, p, v):
        return {'date': d, 'open': p, 'high': p+2, 'low': p-1, 'close': p+1, 'volume': v}
    dates = ['2026-12-04', '2026-12-07', '2026-12-08']
    rows = [row(d, p, v) for d,p,v in zip(dates, [10, 12.12345678, 819243], [0, 39, None])]
    rows[1]['volumePartial'] = True
    return {'symbol':'sh.600000','source':'TickFlow','adjustment':'前复权',
            'broker':'private-broker','account':'private-account','holdings':[1938832],
            'drawings':[{'text':'private-drawing'}],'state':{'secret':'secret-NEVER-export'},
            'series':{'daily':rows}, 'seriesCloseDates':{'daily':{d:d for d in dates}}}


def spec(d, replay=None, unit='daily'):
    return {'unit':unit,'dates':[r['date'] for r in d['series'][unit]],'replay':replay}


def test_replay_mask_same_day_before_and_at_close_and_offline_reproduction():
    d = sample()
    s = spec(d, '2026-12-08 14:59')
    snap = capture(d, s, NOW, BUILD)
    assert [r[0] for r in snap['rows']] == ['2026-12-04', '2026-12-07']
    assert snap['rows'][0][-2:] == [0,'完整'] and snap['rows'][1][-2:] == [39,'部分']
    raw = _pack(snap)
    assert _pack(unpack(raw)) == raw
    html = render(unpack(raw))
    assert '<script' not in html and '2026-12-07' in html and "default-src 'none'" in html
    for private in ('broker','holdings','private-','secret-','819243'):
        assert private not in raw.decode() and private not in html
    # Perturb the entire future and private content; bytes and preview stay the same.
    d['series']['daily'][-1].update(open=120000, high=130000, low=90000, close=123000)
    d['drawings'].append({'secret':'different'})
    assert _pack(capture(d, s, NOW, BUILD)) == raw
    confirmed = capture(d, spec(d,'2026-12-08T15:00:00+08:00'), NOW, BUILD)
    assert confirmed['rows'][-1][5:] == [123000, None, '缺失']
    assert confirmed['producer'] == BUILD and snap['rows'][1][2] == 12.12345678


def test_intraday_excludes_unconfirmed_terminal_even_if_clock_advanced():
    d = sample()
    d['series']['m5'] = [dict(d['series']['daily'][0],date='2026-12-08 '+t) for t in ('14:50','14:55','15:00')]
    d['live']={'source':'腾讯分钟行情'}
    snap = capture(d, spec(d,None,'m5'), NOW, BUILD)
    assert snap['basis']=='不复权' and snap['source']=='腾讯分钟行情'
    assert [r[0][-5:] for r in snap['rows']]==['14:50','14:55']
    for key in ('forming', 'reference', 'closeIsReference'):
        d['series']['m5'][1][key]=True
        assert len(capture(d,spec(d,None,'m5'),NOW,BUILD)['rows'])==1
        del d['series']['m5'][1][key]


def test_aggregate_uses_real_last_exchange_day_and_refuses_partial_period():
    d = sample()
    first = d['series']['daily'][0]
    d['series']['weekly']=[dict(first,date='2026-12-04'),dict(first,date='2026-12-11')]
    d['seriesCloseDates']['weekly']={r['date']:r['date'] for r in d['series']['weekly']}
    later = datetime(2026,12,20,tzinfo=timezone.utc)
    assert len(capture(d,spec(d,None,'weekly'),later,BUILD)['rows'])==1
    d['series']['daily'].append(dict(first,date='2026-12-11'))
    assert len(capture(d,spec(d,None,'weekly'),later,BUILD)['rows'])==2


def test_missing_private_or_unidentified_feed_does_not_guess_or_label_wrong_source():
    d = sample()
    d['source']='C:/Users/Private/person@email'
    with pytest.raises(ValueError,match='来源'):
        capture(d,spec(d),NOW,BUILD)
    d=sample(); d['series']['daily'][0]['low'] = 17
    with pytest.raises(ValueError,match='关系'):
        capture(d,spec(d),NOW,BUILD)


def test_binance_observes_native_close_timestamps_and_preserves_timezone():
    d=sample();d.update(externalMarket=True,symbol='binance.btcusdt',source='Binance',adjustment='现货')
    for r in d['series']['daily']:
        r['closeDate']=r['date']+'T23:59:59+00:00'
    snap=capture(d,spec(d,'2026-12-07T23:59:58Z'),NOW,BUILD)
    assert len(snap['rows'])==1 and snap['rows'][0][1].endswith('07:59:59+08:00')


def test_invalid_or_tampered_input_never_opens_markup_and_never_contacts_a_url():
    d = capture(sample(),spec(sample()),NOW,BUILD)
    tampered = json.loads(_pack(d));tampered['snapshot']['rows'][0][2]=10.1
    invalid = [b'<html><p>not an Aplus record</p></html>',b'{' + b' ' * MAX_BYTES,
        json.dumps(tampered).encode(),b'{"snapshot":{},"snapshot":{},"sha256":""}',b'[]',
        _pack(dict(d,rows=[['2026-12-08','2026-12-09T15:00:00+08:00',10,12,9,11,0,'完整']])),
        _pack(dict(d,source='file://not-market-data')),_pack(dict(d,account='not permitted'))]
    for raw in invalid:
        with pytest.raises(ValueError):
            unpack(raw)


def test_preview_save_open_cancel_and_stale_session_never_overwrites(tmp_path):
    d=sample()
    cur=SimpleNamespace(boot=d,_write_lock=RLock())
    class Host:
        busy=False;current=cur;_lock=RLock();token=7
        def _check_token(self,t):
            if t!=self.token:raise ValueError('图表已切换')
    host=Host();target=tmp_path/'share.apchart'
    ui=SnapshotUI(host,True,lambda mode,name:(),clock=lambda:NOW)
    result=ui.preview_chart_share(spec(d),7)
    assert not ui.save_chart_share(result['sha'],'html',7)['ok']
    assert not list(tmp_path.iterdir())
    ui.choose=lambda mode,name:[target]
    assert ui.save_chart_share(result['sha'],'apchart',7)['ok']
    assert ui.open_chart_share(7)['html']==result['html']
    before=target.read_bytes()
    def switched(mode, name):
        host.token=8
        return [target]
    ui.choose=switched
    with pytest.raises(ValueError,match='切换'):
        ui.save_chart_share(result['sha'],'apchart',7)
    assert before == target.read_bytes()
    with pytest.raises(ValueError):
        ui.save_chart_share(result['sha'],'apchart',8)
