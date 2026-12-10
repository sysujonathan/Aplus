import csv
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest
from gui.chart_bridge import ChartBridge, workspace_boot, refresh_workspace_boot
from gui.replay_spread_lab import active_context, pane_clocks
from workbench.market import save_dataset
from workbench.spread_study import export_spread, last_close_day, parse_formula, read_spread
from workbench.store import Store


A,B,C = 'sh.600000','sz.000001','sz.000002'


def register(store, code, pairs, *, source='tickflow', adj='不复权', created='2026-01-01T01:23:45+00:00'):
    data = pd.DataFrame([dict(date=d,open=v,high=v,low=v,close=v,volume=100) for d,v in pairs])
    k = save_dataset(store,code,data,source,adj)
    store.execute('UPDATE datasets SET created=? WHERE id=?',(created,k))
    return k


def sample(day):
    return '2026-11-%02d' % day


def test_parsing_rejects_unsupported_language_and_keeps_stock_identity():
    p = parse_formula(' (' + A + ' - 2.0 * ' + B.upper() + ') / ' + A)
    assert p.legs == (A,B)
    for x in [A+' // '+B,'sh.900001', A+'(x)', 'sh. 600000', '0','1/0','math.nan','[]', A+' * (',A+' + 1e4', '('*17+A+')'*17, A+'+'+'7'*221]:
        with pytest.raises(ValueError):
            parse_formula(x)


def test_day_close_boundaries():
    assert last_close_day('2026-11-02T06:59:59+00:00') == date(2026,11,1)
    assert last_close_day('2026-11-02T07:00:00Z') == date(2026,11,2)
    assert last_close_day('2026-11-02 14:59:59') == date(2026,11,1)
    assert last_close_day('2026-11-02') == date(2026,11,2)


def test_arithmetic_gaps_zero_replay_provenance_export(tmp_path):
    st = Store(tmp_path/'run')
    a = register(st,A,[(sample(2),12),(sample(3),13),(sample(4),14),(sample(5),16)])
    b = register(st,B,[(sample(2),8), (sample(4),14),(sample(5),15)])
    # Later unadjusted revision cannot alter blind replay either.
    register(st,A,[(sample(2),212),(sample(3),213),(sample(4),214),(sample(5),215),(sample(6),216)],
             created='2026-12-10T00:00:00+00:00')
    for expr, first in ((A+'-'+B,4),(B+'-'+A,-4),(A+'/-2',-6),('(2*'+A+'+'+B+')/'+B,4)):
        study = read_spread(st,expr,'tickflow','不复权',sample(4)+' 15:00',replay=True)
        assert study.rows[0][1] == first
    f = A+'/('+A+'-'+B+')'
    r = read_spread(st,f,'tickflow','不复权',sample(5)+' 14:59:59',replay=True)
    assert r.rows == ((sample(2),3.,'已对齐收盘',12.,8.),(sample(3),None,'缺收盘：'+B,13.,None),
                      (sample(4),None,'除数为零',14.,14.))
    assert not export_spread(r,None)
    assert export_spread(r,tmp_path/'out.csv')
    out = list(csv.reader((tmp_path/'out.csv').read_text(encoding='utf-8-sig').splitlines()))
    assert out[1][1]=='3.0' and out[2][1]=='' and a in out[1][-1] and b in out[1][-1]
    pinned = {symbol:key for symbol,key,_ in r.snapshots}
    rr = read_spread(st,f,'tickflow','不复权',sample(4),pinned=pinned)
    assert rr.id==r.id and rr.rows==r.rows and rr.snapshots==r.snapshots
    with pytest.raises(ValueError,match='缺少'):
        read_spread(st,f,'other','不复权',sample(5),pinned=pinned)
    with pytest.raises(ValueError,match='不一致'):
        read_spread(st,f,'tickflow','不复权',sample(5),pinned={})


def test_adjusted_vintages_and_observable_available_prefix(tmp_path):
    st = Store(tmp_path)
    register(st,A,[(sample(2),10)],adj='前复权',created=sample(2)+'T07:01:00+00:00')
    with pytest.raises(ValueError,match='缺少'):
        read_spread(st,A,'tickflow','前复权',sample(2)+' 15:00',replay=True)
    r = read_spread(st,A,'tickflow','前复权',sample(2)+' 15:01',replay=True)
    assert r.rows[0][1]==10.
    assert r.input_clock==sample(2)+' 15:01'
    register(st,A,[(sample(2),20),(sample(3),25)],adj='前复权',created=sample(2)+'T06:00:00+00:00')
    assert read_spread(st,A,'tickflow','前复权',sample(2)+' 15:01',replay=True).rows==r.rows
    register(st,B,[(sample(2),20)],adj='后复权')
    with pytest.raises(ValueError,match=B):
        read_spread(st,A+'+'+B,'tickflow','前复权',sample(2))


def test_pane_bookmarks_restore_after_store_reopen_and_remain_layout_scoped(tmp_path):
    st=Store(tmp_path)
    v=[10.,11.,12.]
    frame=pd.DataFrame(dict(date=[sample(i) for i in (2,3,4)],open=v,high=v,low=v,close=v,volume=100))
    ctx=dict(frame=frame,code=A,timeframe='daily',record=dict(source='tickflow',adjustment='不复权'),
             workspace=dict(layout='L1',pane='0',defaultScope='pane'))
    boot=workspace_boot(st,ctx)
    mark=dict(name='十一月',unit='daily',clock=sample(3))
    stale = ChartBridge(st,boot)
    ChartBridge(st,boot).save_state(dict(timeframe='daily',objects=[],replayMarks=[mark]))
    with pytest.raises(ValueError,match='另一窗口'):
        stale.save_state(dict(timeframe='daily',objects=[],replayMarks=[dict(mark,name='另一项')]))
    with pytest.raises(ValueError,match='格式'):
        stale.save_state(dict(timeframe='daily',objects=[],replayMarks=[dict(mark,name='x'*41)]))
    # A writer without named-bookmark support preserves the on-disk list.
    stale.save_state(dict(timeframe='daily',objects=[]))
    s2=Store(tmp_path)
    assert workspace_boot(s2,ctx)['state']['replayMarks']==[mark]
    assert refresh_workspace_boot(s2,boot)['state']['replayMarks']==[mark]
    other=dict(ctx,workspace=dict(layout='L1',pane='1',defaultScope='pane'))
    assert workspace_boot(s2,other)['state']['replayMarks']==[]


def test_chart_clock_is_failclosed_for_pending_hidden_or_stale_panes():
    host=SimpleNamespace(token=7,ready=lambda:True)
    slot=SimpleNamespace(_embedded=host)
    st=dict(identity='sig',token=7,symbol=A,timeframe='daily',dataSource='tickflow',dataAdjustment='前复权',
            replayFollower=True,researchClock=sample(4)+' 14:59',asof=sample(10),researchVisibleDate=sample(3))
    c=SimpleNamespace(grid=SimpleNamespace(_active_slot=0,_slots=[slot]),states={0:st})
    assert active_context(c)[6:]==(sample(4)+' 14:59', True)
    assert pane_clocks(c)[0][-2:]==(sample(4)+' 14:59',sample(3))
    for name in ('replayUnavailable','replayPlaying','externalMarket'):
        st[name]=True
        with pytest.raises(ValueError):
            active_context(c)
        st[name]=False
    st.update(token=6)
    with pytest.raises(ValueError):
        active_context(c)
    assert '未就绪' in pane_clocks(c)[0][3]
