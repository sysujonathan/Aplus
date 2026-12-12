from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
import math
import shutil
import subprocess

import pandas as pd
import pytest
from workbench.chart_workspace import document, validate_document
from workbench.regression_channel import fit_rows, evaluate, dataset_tag, instant
from workbench.store import Store
from gui.chart_bridge import ChartBridge, workspace_boot, drawing_from_frontend, drawing_to_frontend
from gui.chart_embed import ChartSessionBridge

ROOT=Path(__file__).resolve().parents[1]
DAYS=['2026-11-23','2026-11-24','2026-11-25','2026-11-26','2026-11-27']
PRICES=[10.,11.,10.,14.,15.]
ROWS=[[d,c-.25,c+2,c-1,c,100.] for d,c in zip(DAYS,PRICES)]
LIMIT=instant('2026-11-27')


def calc(rows=None,field='close',first=None,last=None,limit=LIMIT,calendar=None):
    r=ROWS if rows is None else rows
    return fit_rows(r,field,first or r[0][0],last or r[-1][0],limit,calendar)


def test_exact_ols_residual_and_r():
    v=calc()
    assert (v['left'],v['right'],v['slope'],v['sigma'],v['r'])==pytest.approx((9.4,14.6,1.3,math.sqrt(1.02),13/math.sqrt(220)))
    assert v['count']==5 and len(v['hash'])==64
    assert calc(field='open')['left']==pytest.approx(9.15)
    assert calc(field='hl2')['left']==pytest.approx(9.9)
    assert calc(field='hlc3')['left']==pytest.approx(9.4+1/3)
    assert calc(field='ohlc4')['left']==pytest.approx(9.4+.75/4)
    changed=deepcopy(ROWS);changed[2][4]+=.25
    assert calc(changed)['hash']!=v['hash'] and calc(deepcopy(ROWS))==v
    flat=[[d,12,12,12,12,100] for d in DAYS]
    assert (calc(flat)['sigma'],calc(flat)['r'])==(0,None)
    neg=[[d,x,x,x,x,10] for d,x in zip(DAYS,[15,14,13,12,11])]
    assert calc(neg)['r']==pytest.approx(-1)


@pytest.mark.parametrize('rows',[ROWS[:2],ROWS[:2]+ROWS[3:],ROWS[:2]+[ROWS[1]]+ROWS[2:],
    list(reversed(ROWS)),[ROWS[0],ROWS[1],['2026-11-25',10,8,7,10,2],*ROWS[3:]],
    [*ROWS[:2],['2026-11-25',10,10,10,10,0],*ROWS[3:]]])
def test_reject_holes_duplicates_short_window_missing_trade_and_bad_ohlc(rows):
    with pytest.raises(ValueError):calc(rows)


def test_shanghai_holiday_not_weekday_and_unknown_calendar_not_guessed():
    holiday=[['2026-09-30',1,1,1,1,1],['2026-10-08',2,2,2,2,1],['2026-10-09',3,3,3,3,1]]
    assert calc(holiday)['count']==3
    unknown=[[d,4,4,4,4,1] for d in ('2016-12-05','2016-12-06','2016-12-07')]
    with pytest.raises(ValueError,match='日历'):calc(unknown)
    calendar={'start':unknown[0][0],'end':unknown[-1][0],'trading_days':[r[0] for r in unknown]}
    assert calc(unknown,calendar=calendar)['count']==3
    with pytest.raises(ValueError,match='未收盘'): calc(limit=instant('2026-11-27 14:59:59'))
    assert calc(limit=instant('2026-11-27T07:00:00Z'))['count']==5


def make(store,basis='不复权',record=None):
    frame=pd.DataFrame(ROWS,columns=['date','open','high','low','close','volume'])
    context={'frame':frame,'code':'sh.600010','timeframe':'daily','context_kind':'watch',
             'record':record or {'source':'fixture','adjustment':basis}}
    b=workspace_boot(store,context)
    req=dict(rows=deepcopy(ROWS),symbol=b['symbol'],identity=b['identity'],source='fixture',basis=basis,unit='daily',
             first=DAYS[0],last=DAYS[-1],field='close',cutoff=None,record=b['regressionRecord'])
    return frame,b,req


def test_catalog_hash_adjustment_vintage_and_mismatched_payload(tmp_path):
    from workbench.market import save_dataset,dataset_records
    st=Store(tmp_path);frame,_,_=make(st)
    key=save_dataset(st,'sh.600010',frame,'fixture','前复权')
    record=dataset_records(st,[key])[key]
    _,b,q=make(st,'前复权',record)
    now=datetime.now(timezone.utc)+timedelta(days=4000)
    assert evaluate(st,b,q,now=now)['hash']==calc()['hash']
    for patch in [{'cutoff':'2026-11-27'}, {'record':None},{'unit':'weekly'},{'symbol':'sh.600011'},
                  {'basis':'不复权'},{'record':{**q['record'],'sha256':'0'*64}}]:
        with pytest.raises(ValueError):evaluate(st,b,{**q,**patch},now=now)
    altered=deepcopy(ROWS);altered[1][4]+=.1
    with pytest.raises(ValueError,match='不一致'):evaluate(st,b,{**q,'rows':altered},now=now)
    assert dataset_tag({'id':'only'}) is None


def test_bridge_token_and_store_reopening(tmp_path):
    st=Store(tmp_path);frame,b,q=make(st)
    api=ChartBridge(st,b)
    result=api.fit_regression_channel(q)
    assert result['ok']
    v=result['fit'];g=dict(version=1,field='close',unit='daily',symbol=b['symbol'],source='fixture',basis='不复权',
        count=v['count'],hash=v['hash'],born=DAYS[-1],upper=2,lower=2,showUpper=True,showLower=True,showR=True,extend=False,fill=True)
    obj=dict(type='regressionTrend',id='reg-1',a=dict(index=0,date=DAYS[0],value=v['left']),
             b=dict(index=4,date=DAYS[-1],value=v['right']),regression=g,createdAtDate=DAYS[-1],createdAtIndex=4,width=2)
    back=drawing_from_frontend(obj,b['bars']);doc=document();doc['drawings']=[back]
    assert validate_document(doc)['drawings'][0]['kind']=='trend'
    assert back['visible'] is False and back['web']['regressionShown'] is True
    assert back['web']['regression']['hash']==v['hash'] and 'rows' not in back['web']['regression']
    reopened=drawing_to_frontend(back,list(pd.to_datetime(frame.date)))
    assert reopened['type']=='regressionTrend' and reopened['visible'] and reopened['regression']==g and reopened['a']['date']==DAYS[0]
    # A down-level client's generic visibility toggle must not discard either
    # the study or an unrelated drawing on the next new-version read.
    legacy=deepcopy(back);legacy['visible']=True
    other=deepcopy(back);other.update(id='ordinary',web={},visible=True)
    compatible=validate_document({**doc,'drawings':[legacy,other]})['drawings']
    assert not compatible[0]['visible'] and compatible[1]['visible']
    for patch in [dict(count=1),dict(upper=-1),dict(hash='wrong'),dict(edited='2026-10-01'),dict(showR='on')]:
        bad=deepcopy(doc);bad['drawings'][0]['web']['regression'].update(patch)
        with pytest.raises(ValueError):validate_document(bad)
    session=ChartSessionBridge(st,b,lambda _:None);session.active_token=7
    with pytest.raises(ValueError):session.fit_regression_channel(q,6)
    assert session.fit_regression_channel(q,7)['ok']


def test_js_interval_guards_and_native_menus():
    from gui.workspace_toolbar import GROUPS,FAVORITE_CHOICES
    assert ('回归趋势','regressionTrend') in GROUPS['trend'] and dict(FAVORITE_CHOICES)['regressionTrend']=='回归趋势'
    node=shutil.which('node')
    if not node: pytest.skip('Node is required to run production JS calculations')
    r=subprocess.run([node,str(ROOT/'tests/chart_regression_channel.cjs')],capture_output=True,encoding='utf8')
    assert r.returncode==0,r.stderr
