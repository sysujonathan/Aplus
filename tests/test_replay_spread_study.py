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


def test_daily_bounds_are_not_traded_highs_and_fail_closed_on_undefined_days(tmp_path):
    from workbench.spread_envelope import MODEL
    from workbench.spread_study import export_envelope
    st=Store(tmp_path/'run')
    sessions=[sample(2),sample(3),sample(4)]
    for code,bar,volume in ((A,(12,16,10,14),[50,50,50]),(B,(6,8,4,7),[70,0,70])):
        o,h,l,c=bar
        k=save_dataset(st,code,pd.DataFrame(dict(date=sessions,open=o,high=h,low=l,close=c,volume=volume)),
                       'feed','不复权')
        st.execute('UPDATE datasets SET created=? WHERE id=?',('2026-01-01T00:00:00+00:00',k))
    expr=A+'-2*'+B
    study=read_spread(st,expr,'feed','不复权',sample(4)+' 14:59',replay=True)
    assert len(study.rows)==2 and study.rows[0][1]==0.
    assert study.bounds[0][:3]==(0.,-6.,8.) and '非实际' in study.bounds[0][-1]
    assert study.bounds[1][:3]==(None,None,None) and B in study.bounds[1][-1] and '零成交量' in study.bounds[1][-1]
    assert study.rows[1][1] is None
    assert not export_envelope(study,'') and export_envelope(study,tmp_path/'range.csv')
    records=list(csv.reader((tmp_path/'range.csv').read_text(encoding='utf-8-sig').splitlines()))
    assert records[1][1:5]==['0.0','0.0','-6.0','8.0']
    assert records[1][7]==MODEL and records[1][12]==sample(4)+' 14:59'
    assert study.snapshots[0][1] in records[1][-1] and records[2][1:5]==['']*4
    ratio=read_spread(st,A+'/('+A+'-12.5)','feed','不复权',sample(2),replay=True)
    # The open and close denominators are nonzero, but the day's range crosses zero.
    assert ratio.bounds[0][:3]==(-24.,None,None) and '包含零' in ratio.bounds[0][-1]
    assert ratio.rows[0][1]==pytest.approx(14/1.5)
    pinned={s:k for s,k,_ in study.snapshots}
    assert read_spread(st,expr,'feed','不复权',study.input_clock,pinned=pinned,replay=True).bounds==study.bounds


def test_correlated_symbols_negative_weights_and_conservative_rounded_edges():
    from fractions import Fraction as F
    from workbench.spread_envelope import daily_envelope,NoEnvelope
    box={A:(12,16,10,14), B:(6,8,4,7)}
    def interval(text):
        return daily_envelope(parse_formula(text).tree)(box)
    assert interval(A+'-'+A)==(0.,0.)
    assert interval('2*'+A+'-'+A)==(10.,16.)
    assert interval(A+'*-2+'+B)==(-28.,-12.)
    assert interval('('+A+'-12)*('+A+'-12)')==(0.,16.)
    assert interval(A+'/(2*'+A+')')==(.5,.5)
    assert interval('('+A+'-'+B+')/('+A+'-'+B+')')==(1.,1.)
    limits=interval('('+A+'+'+B+')/'+A)
    assert limits[0]==1.25 and F.from_float(limits[1])>=F(9,5)
    assert interval('('+A+'-'+B+')*('+A+'-'+B+')')==(4.,144.)
    for t in [A+'/('+A+'-12)', '0*(1/('+A+'-12))', '('+A+'-12)/('+A+'-12)']:
        with pytest.raises(NoEnvelope,match='包含零'):
            interval(t)
    with pytest.raises(NoEnvelope,match='非线性'):
        interval(A+'*('+A+'-'+B+')')
    with pytest.raises(NoEnvelope,match='范围'):
        daily_envelope(parse_formula(A+'*'+A).tree)({A:(1e180,1e181,1e179,1e180)})


def test_ohlc_boxes_enclose_a_grid_without_claiming_that_leg_extrema_coincide():
    from itertools import product
    from workbench.spread_envelope import daily_envelope
    from workbench.spread_study import _value
    box={A:(12,16,10,14),B:(6,8,4,7),C:(3,6,2,5)}
    for raw in (A+'-'+B+'*'+C, '('+A+'+'+B+')/('+A+'+'+C+')','('+A+'-13)*('+B+'-6)',
                '('+A+'-'+B+')/('+C+'-10)'):
        formula=parse_formula(raw)
        lo,hi=daily_envelope(formula.tree)(box)
        grid=[_value(formula.tree,dict(zip((A,B,C),p))) for p in product(range(10,17), range(4,9), range(2,7))]
        assert lo <= min(grid) and max(grid) <= hi
    # A and B may reach their intraday highs at different times. This sampled
    # path fits both OHLC boxes but does NOT attain the component-box extremes.
    observed=[a-b for a,b in ((12,6),(16,8),(10,4),(14,7))]
    assert (min(observed),max(observed))!=(2,12)
    assert daily_envelope(parse_formula(A+'-'+B).tree)(box)==(2.,12.)


def test_fractional_extrema_match_exhaustive_vertices_with_reused_legs_of_either_sign():
    from fractions import Fraction as F
    from itertools import product
    from random import Random
    from workbench.spread_envelope import _fractional_extreme
    rnd=Random(20261210)
    for n in (1,2,3,6,10):
        names=tuple(range(n))
        box={k:(F(2+rnd.randrange(3)),F(6+rnd.randrange(5))) for k in names}
        vertices=list(product(*(box[k] for k in names)))
        for sign in (-1,1):
            for _ in range(3):
                a={k:F(rnd.randrange(-8,9)) for k in names}; a[None]=F(rnd.randrange(-10,11))
                b={k:F(rnd.randrange(-4,5)) for k in names}; b[None]=sign*sum(abs(b[k])*box[k][1] for k in names)+sign
                values=[(a[None]+sum(a[k]*point[k] for k in names)) /
                        (b[None]+sum(b[k]*point[k] for k in names)) for point in vertices]
                assert _fractional_extreme(a,b,box,names,sign,False)==min(values)
                assert _fractional_extreme(a,b,box,names,sign,True)==max(values)
