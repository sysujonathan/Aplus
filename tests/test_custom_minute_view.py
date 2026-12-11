"""A non-native, data-backed viewer must not leak into native or trading APIs."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_embed import ChartSessionBridge
from workbench.custom_minute_view import read_custom_minutes
from workbench.live_minutes import CHINA, CUSTOM_MINUTE_WINDOWS, PERIODS, aggregate_minute_bars
from workbench.store import Store
from workbench.workspace_layouts import validate_layout, save_period_favorite

DAY='2026-12-10'
CODE='sh.600000'
OTHER='sz.000001'
AFTER=datetime.fromisoformat(DAY+'T15:02:00+08:00')


def samples(day=DAY, base=10, hole=True):
    values=[]
    for start,n in [('09:30',21),('13:01',12)]:
        t=datetime.fromisoformat(day+'T'+start)
        for i in range(n):
            d=(t+timedelta(minutes=i)).strftime('%Y-%m-%d %H:%M')
            if hole and d.endswith('09:35'):continue
            values.append(dict(date=d,open=base+i,high=base+i+1,low=base+i-1,
                               close=base+i+.5,volume=0 if i==0 else 10.))
    return values


def boot_for(store, code=CODE, *, external=False):
    frame=pd.DataFrame([dict(date=d,open=9.,high=15.,low=8.,close=11.,volume=99.) for d in ('2026-12-08','2026-12-09',DAY)])
    context=dict(frame=frame,code=code,timeframe='daily',context_kind='watch',embedded=True,
                 record=dict(source='baostock',adjustment='前复权'))
    if external:context.update(external_series={'daily':frame.to_dict('records')},price_step=.01)
    return workspace_boot(store,context)


def seed(store):
    for d,b,hole in [('2026-12-08',70,False),(DAY,10,True)]:
        store.cache_tencent_minutes(CODE,'m1',samples(d,b,hole))
    store.cache_tencent_minutes(OTHER,'m1',samples(DAY,350))
    store.cache_tencent_minutes(CODE,'m5',[dict(date=DAY+' 13:05',open=900,high=901,low=899,close=900,volume=123456)])
    return store


def test_selected_symbol_confirmed_clock_coverage_and_never_borrows_other_unit(tmp_path):
    st=seed(Store(tmp_path));state=deepcopy(st.cached_tencent_minutes(CODE,'m1'))
    got=read_custom_minutes(st,CODE,3,None,AFTER.astimezone(timezone.utc))
    assert got['day']==DAY and len(got['slots'])==80 and got['sessionDays']==['2026-12-08','2026-12-09',DAY]
    get=lambda hh:next(s for s in got['slots'] if s['date'].endswith(hh))
    a=get('09:33');assert (a['observed'],a['required'],a['bar']['volume'],a['bar']['open'],a['bar']['close'])==(4,4,30,10,13.5)
    assert get('09:36')['status']=='来源行不完整' and get('09:36')['bar'] is None
    assert get('13:03')['status']=='午后首窗量待证' and get('13:03')['bar'] is None
    assert get('13:06')['bar']['open']==13 and get('13:06')['bar']['volume']==30
    missing_day=read_custom_minutes(st,CODE,10,'2026-12-09',AFTER)
    assert missing_day['selectedRaw']==0 and all(s['bar'] is None for s in missing_day['slots'])
    assert read_custom_minutes(st,OTHER,3,DAY,AFTER)['slots'][0]['bar']['open']==350
    edge=datetime.fromisoformat(DAY+'T09:33:59+08:00')
    assert read_custom_minutes(st,CODE,3,DAY,edge)['slots']==[]
    assert len(read_custom_minutes(st,CODE,3,DAY,edge+timedelta(seconds=1))['slots'])==1
    assert state==st.cached_tencent_minutes(CODE,'m1')


@pytest.mark.parametrize('minutes',CUSTOM_MINUTE_WINDOWS)
def test_each_duration_stays_within_session_no_native_or_frozen_period(tmp_path,minutes):
    store=seed(Store(tmp_path));result=read_custom_minutes(store,CODE,minutes,DAY,AFTER)
    assert 120%minutes==0 and len(result['slots'])==240//minutes
    assert all(not ('11:30'<s['date'][-5:]<'13:00') for s in result['slots'])
    assert 'm'+str(minutes) not in PERIODS
    with pytest.raises(ValueError):aggregate_minute_bars(pd.DataFrame(samples()),minutes)
    with pytest.raises(ValueError):save_period_favorite(store,'m'+str(minutes),True)
    with pytest.raises(ValueError):validate_layout(dict(id='test',name='test',rows=1,columns=1,panes=[dict(timeframe='m'+str(minutes))]))


def test_unverified_calendar_corruption_market_and_unsupported(tmp_path):
    class Cache:
        def __init__(self,rows):self.rows=rows
        def cached_tencent_minutes(self,s,u):assert u=='m1';return self.rows
    raw=samples(hole=False);bad=deepcopy(raw);bad[0]['volume']=-1;bad.append(deepcopy(raw[1]))
    r=read_custom_minutes(Cache(bad),CODE,3,DAY,AFTER)
    assert r['invalidRaw']==3 and r['slots'][0]['bar'] is None
    # No closed-day reconstruction or guessed future calendar.
    future=read_custom_minutes(Cache(samples('2035-01-02')),CODE,3,None,datetime(2035,1,3,tzinfo=CHINA))
    assert future['unknownSourceDays']==1 and future['slots']==[] and not future['sessionDays']
    mixed=read_custom_minutes(Cache(raw+samples('2035-01-02')),CODE,3,None,datetime(2035,1,3,tzinfo=CHINA))
    assert mixed['unknownSourceDays']==1 and mixed['day']==DAY and mixed['complete']>0
    assert not read_custom_minutes(Cache(samples('2026-10-02')),CODE,2,None,AFTER)['sessionDays']
    with pytest.raises(ValueError):read_custom_minutes(Cache(raw),'sh.510300',3,None,AFTER)
    for badspan in (True,'3',0,-3,5,7,250):
        with pytest.raises(ValueError):read_custom_minutes(Cache(raw),CODE,badspan,None,AFTER)
    st=Store(tmp_path);b=boot_for(st,CODE);assert b['customMinuteView']==list(CUSTOM_MINUTE_WINDOWS)
    assert not boot_for(st,'sh.510300')['customMinuteView'] and not boot_for(st,CODE,external=True)['customMinuteView']
    c=ChartBridge(st,{**b,'externalMarket':True});doc=st.chart_document(b['identity'])
    with pytest.raises(ValueError):c.read_custom_minute_view(3)
    assert st.chart_document(b['identity'])==doc


def test_current_slot_before_and_after_read_guards_switch(tmp_path):
    st=seed(Store(tmp_path));b=boot_for(st);session=ChartSessionBridge(st,b,lambda *_:None)
    session.active_token=7;session.current._clock=lambda:AFTER;doc=st.chart_document(b['identity'])
    assert session.read_custom_minute_view(3,DAY,7)['symbol']==CODE
    with pytest.raises(ValueError):session.read_custom_minute_view(3,DAY,6)
    previous=session.current;read=previous.read_custom_minute_view
    def switching(*args):
        ans=read(*args);session.active_token=8
        session.current=ChartBridge(st,boot_for(st,OTHER));return ans
    previous.read_custom_minute_view=switching
    with pytest.raises(ValueError):session.read_custom_minute_view(3,DAY,7)
    assert st.chart_document(b['identity'])==doc


@pytest.mark.native_process
def test_native_picker_svg_csv_and_blind_replay(tmp_path):
    if os.name!='nt': pytest.skip('Windows WebView2 only')
    run=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('custom_minute_view_probe.py')),str(tmp_path)],
                       capture_output=True,text=True,encoding='utf-8',timeout=95)
    assert run.returncode==0,run.stdout+run.stderr
