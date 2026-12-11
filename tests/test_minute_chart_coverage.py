"""Regular time bars on synthetic open/holiday fixtures. No production data, account, or requests."""
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge,workspace_boot
from workbench.live_minutes import (CHINA,IntradaySource,aggregate_minute_bars,cached_tencent_period,
                                  chart_minute_series,coarse_series,merge_live_tail)
from workbench.minute_chart_calendar import calendar_evidence
from workbench.store import Store

CODE='sh.600000'
DAY='2026-12-10'


def frame(times,volumes=None,day=DAY):
    return pd.DataFrame([dict(date=f'{day} {time}',open=10+i,high=11+i,low=9+i,close=10.5+i,
                              volume=volumes[i] if volumes else 10.) for i,time in enumerate(times)])


def test_open_auction_is_decided_by_raw_row_not_the_bucket():
    m1=frame([f'09:{i:02d}' for i in range(30,36)],[500,1,2,3,4,5])
    got=aggregate_minute_bars(m1,5).iloc[0]
    assert (got.date,got.open,got.high,got.low,got.close,got.volume)==(DAY+' 09:35',10,16,9,15.5,515)
    native=frame(['09:35','09:40'],[550,888])
    short=m1.iloc[1:].copy()
    with pytest.raises(ValueError):aggregate_minute_bars(short,5)
    assert merge_live_tail(native,short).equals(native)
    assert aggregate_minute_bars(m1.iloc[[0,2,3,4,5]],5,allow_open_tail=False).empty
    # Earliest pre-close cut: only the actual auction is source evidence.
    before=datetime.fromisoformat(DAY+'T09:32:15+08:00')
    assert aggregate_minute_bars(m1.iloc[:2],5,asof=before).iloc[0].volume==501
    assert aggregate_minute_bars(m1.iloc[:2],5,asof=before,allow_open_tail=False).empty


def test_older_incomplete_fine_tail_does_not_degrade_observed_later_native_candles():
    m5=frame(['14:25','14:30','14:35','14:40'],[900]*4)
    tail=frame(['14:31','14:32'],[100,100])
    assert merge_live_tail(m5,tail).equals(m5)
    local=datetime.fromisoformat(DAY+'T14:35:00+08:00')
    assert merge_live_tail(m5.iloc[:3],tail,asof=local.astimezone(timezone.utc)).equals(m5.iloc[:3])
    # At 14:32, the same two real rows are a legitimate provisional 14:35.
    forming=merge_live_tail(m5.iloc[:2],tail,asof=local.replace(minute=32))
    assert forming.iloc[-1].date==DAY+' 14:35' and forming.iloc[-1].volume==200
    # Include the production IntradaySource (independent mock transport).
    live=IntradaySource(fetch=lambda _code,_now,period,count: (m5 if period=='m5' else tail))
    output=live(CODE,local.replace(minute=40))
    assert output.loc[output.date==DAY+' 14:35','volume'].iloc[0]==900
    assert output.attrs['transport_asof']==local.replace(minute=40)
    assert [r['date'] for r in output.attrs['m1']]==tail.date.tolist()


def test_closed_15_30_60_pages_from_native_five_minutes_and_no_crossing_lunch(tmp_path):
    store=Store(tmp_path)
    am=[f'{h:02d}:{m:02d}' for h,m in [(10,35),(10,40),(10,45),(10,50),(10,55),(11,0),
                                          (11,5),(11,10),(11,15),(11,20),(11,25),(11,30)]]
    pm=[f'13:{i:02d}' for i in range(5,35,5)]
    raw=frame(am+pm)
    store.cache_tencent_minutes(CODE,'m5',raw.to_dict('records'))
    daily=pd.DataFrame([dict(date=d,open=10,high=11,low=9,close=10,volume=10) for d in ('2026-12-09',DAY)])
    boot=workspace_boot(store,dict(frame=daily,code=CODE,context_kind='watch',timeframe='daily',
                                   record={'source':'baostock','adjustment':'前复权'}))
    bridge=ChartBridge(store,boot)
    for unit,n in [('m15',3),('m30',6),('m60',12)]:
        rows=bridge.read_older_minutes(unit,DAY+' 13:22')['rows']
        assert rows and all(r['date']<DAY+' 13:22' for r in rows)
        target=next(r for r in rows if r['date'].endswith('11:30'))
        assert target['volume']==10*n and target['close']==21.5
    # Missing 11:10 invalidates that 15-minute span; intact 11:30 survives.
    other='sh.600001';store.cache_tencent_minutes(other,'m5',raw.loc[raw.date!=DAY+' 11:10'].to_dict('records'))
    assert [r['date'][-5:] for r in cached_tencent_period(store,other,'m15',before=DAY+' 13:16')]==['10:45','11:00','11:30','13:15']
    # No early peep: a partial final bucket is not returned on a closed page.
    assert [r['date'][-5:] for r in bridge.read_older_minutes('m15',DAY+' 11:28')['rows']]==['10:45','11:00','11:15']
    assert not bridge.read_older_minutes('m60',DAY+' 11:28')['rows']


def test_hourly_history_keeps_known_native_bar_not_past_partial():
    hist=frame(['10:30','11:30','14:00','15:00'],[1200]*4)
    short=frame(['13:05','13:10','13:15'],[50]*3)
    assert coarse_series(hist,short,60).equals(hist)
    short.attrs['transport_asof']=datetime.fromisoformat(DAY+'T15:01:00+08:00')
    series=chart_minute_series(short,hist)
    assert next(x for x in series['m60'] if x['date'].endswith('14:00'))['volume']==1200


def test_consumer_clock_uses_exchange_local_date_and_lunch_not_host_timezone():
    from workbench.live_minutes import minute_refresh_phase, expected_minute_close
    china=datetime.fromisoformat(DAY+'T13:03:00+08:00')
    utc=china.astimezone(timezone.utc)
    assert expected_minute_close(china)==expected_minute_close(utc)==DAY+' 11:30'
    assert minute_refresh_phase(china)==minute_refresh_phase(utc)==(DAY,'pm')


def test_open_mask_unknown_holidays_and_verified_weekdays():
    cal=calendar_evidence()
    def day_state(stamp):
        month=stamp[:7];flag=1<<(int(stamp[-2:])-1)
        return bool(cal['open'].get(month,0)&flag) if cal['known'].get(month,0)&flag else None
    assert cal['zone']=='Asia/Shanghai'
    assert day_state('2026-10-02') is False and day_state('2026-10-09') is True
    assert day_state('2016-01-01') is False and day_state('2035-01-02') is None


def test_page_coverage_uses_only_bundled_exchange_calendar_and_real_rows():
    import json,shutil,subprocess
    node=shutil.which('node')
    if not node:pytest.skip('Node unavailable')
    script=Path(__file__).with_name('chart_minute_time_coverage.cjs')
    run=subprocess.run([node,str(script)],input=json.dumps(calendar_evidence()),capture_output=True,
                       encoding='utf-8',timeout=12)
    assert run.returncode==0,run.stdout+run.stderr


@pytest.mark.native_process
def test_regular_minutes_coverage_on_actual_webview2(tmp_path):
    import os,subprocess,sys
    if os.name!='nt':pytest.skip('Windows WebView2 only')
    probe=Path(__file__).with_name('minute_chart_coverage_probe.py')
    # Isolated hidden native view, not the user's visible installation.
    run=subprocess.run([sys.executable,'-B',str(probe),str(tmp_path)],capture_output=True,
                       encoding='utf-8',errors='replace',timeout=85)
    assert run.returncode==0,run.stdout+run.stderr
