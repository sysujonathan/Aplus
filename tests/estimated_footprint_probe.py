"""Real desktop chart and native Save pipeline, isolated Store. Optional public provider control (--live)."""
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def run(folder,live=False):
    import pandas as pd
    import webview
    from gui.chart_bridge import workspace_boot
    from gui.chart_embed import ChartSessionBridge
    from gui.chart_shell import _materialize_page
    from gui.estimated_footprint import METHOD,export
    from workbench.live_minutes import fetch_minute_bars,minute_rows
    from workbench.store import Store

    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True);store=Store(folder/'runtime')
    if live:
        frame=fetch_minute_bars('sh.600000',period='m1',count=640)
        five=fetch_minute_bars('sh.600000',period='m5',count=640)
        source='腾讯公开分钟行情'
    else:
        base=[]
        for d in ['2026-12-03','2026-12-04']:
            for m in [*range(570,691),*range(781,901)]:
                p=10 if m<=575 else round(10+(m%7)/100,2)
                v=100
                if m==573:p,v=99,0
                base.append(dict(date=f'{d} {m//60:02}:{m%60:02}',open=p,high=p,low=p,close=p,volume=v))
        # Our fixture has independent expected OHLCV for every five-minute closing label.
        # Include 09:30 only in the first morning parent, and never invent a 13:00 print.
        frame=pd.DataFrame(base);parents=[]
        for d in ['2026-12-03','2026-12-04']:
            for end in [*range(575,691,5),*range(785,901,5)]:
                def include(r):
                    ds,ts=r['date'].split();hh,mm=map(int,ts.split(':'));m=hh*60+mm
                    return ds==d and (end-5<m<=end or end==575 and m==570)
                group=[r for r in base if include(r)]
                parents.append(dict(date=group[-1]['date'],open=group[0]['open'],high=max(r['high'] for r in group),
                    low=min(r['low'] for r in group),close=group[-1]['close'],volume=sum(r['volume'] for r in group)))
        five=pd.DataFrame(parents);source='腾讯分钟结构的隔离合成样本'
    rows=minute_rows(frame);five.attrs['m1']=rows
    days=sorted({r['date'][:10] for r in rows});day=days[-1];wanted=day+' 09:35';last=day+' 13:05'
    ctx=dict(frame=five,code='sh.600000',name='浦发银行' if live else '估算足迹隔离样本',timeframe='m5',display_timeframe='m5',
             record={'source':source,'adjustment':'不复权'},context_kind='watch',minute_series=five,minute_source=source,
             workspace={'layout':'estimate-proof','pane':'0','defaultScope':'pane','active':True},embedded=True)
    boot=workspace_boot(store,ctx);boot['sessionToken']=7;boot['embedded']=True
    session=folder/'session.json';page,_=_materialize_page(session,boot)
    bridge=ChartSessionBridge(store,boot,lambda b:_materialize_page(session,b));bridge.active_token=7
    window=webview.create_window('Aplus：当前 K 线估算分档验收',page.as_uri(),js_api=bridge,width=1150,height=840,hidden=True)
    paths=[];captured=[];errors=[];selected=window.evaluate_js
    def save_chart_data(data,session_token=None):
        bridge._check_token(session_token)
        snap=bridge.read_estimated_footprint(data,session_token)
        file=folder/f'estimate{len(paths)}.csv'
        result=export(bridge,data,lambda _:file,session_token,
                      lambda token:selected('Boolean(window.AplusEstimatedFootprint?.selected('+json.dumps(token)+'))'))
        if result['ok']:paths.append(file);captured.append((snap,data))
        return result
    window.expose(save_chart_data)
    def wait(expr,seconds=14):
        stop=time.monotonic()+seconds
        while time.monotonic()<stop:
            if selected(expr):return
            time.sleep(.05)
        diag=selected("({status:document.querySelector('[data-estimated-footprint] [role=status]')?.textContent,typ:indicatorSettings.chart_type,unit:activeTimeframeUnit,source:chartBoot.live?.source,selected:document.querySelector('[data-estimated-bar]')?.value,dates:[...(document.querySelector('[data-estimated-bar]')?.options||[])].map(o=>o.value).slice(-3)})")
        raise AssertionError((expr,diag))
    def check(expr):assert selected(expr),expr
    have="!!document.querySelector('[data-estimated-levels]') && !document.querySelector('[data-estimated-footprint] button').disabled"
    def reopen_if_closed():
        if not selected("document.querySelector('#modalBackdrop').classList.contains('show') && document.querySelector('#chartControlModal').classList.contains('show')"):
            check("openSessionProfileSettings();!!document.querySelector('[data-open-estimated-footprint]')")
            selected("document.querySelector('[data-open-estimated-footprint]').click();true")
    def choose(when):
        s=json.dumps(when)
        check("(()=>{const p=document.querySelector('[data-estimated-bar]');p.value="+s+";p.onchange();return p.value==="+s+"})()")
        wait(have)
    def save(n):
        selected("document.querySelector('[data-estimated-footprint] button').click();true")
        wait(f"document.querySelector('[data-estimated-footprint] [role=status]').textContent.includes('已导出')")
        assert len(paths)==n, (paths,captured)
        snap,data=captured[-1]
        with paths[-1].open(encoding='utf-8-sig') as f:out=list(csv.DictReader(f))
        assert len(out)==len(snap['levels']) and all(r['方向和分档口径']==METHOD for r in out)
        assert all(r['父柱收盘（北京时间）']==data['end'] for r in out)
        assert abs(sum(float(r['估算合计（股）']) for r in out)-data['parent'][-1])<1e-5
        prev=None;side=1;delta=0
        for _,o,_h,_l,c,v in data['children']:
            if not v:continue
            mov=c-o or c-(prev if prev is not None else c)
            if mov:side=1 if mov>0 else -1
            delta+=v*side;prev=c
        assert abs(delta-snap['delta'])<1e-5 and abs(delta-sum(float(r['估算 Delta（股）']) for r in out))<1e-5
        assert sum(int(r['POC']) for r in out)==1
        return snap
    def probe():
        try:
            assert window.events.loaded.wait(20)
            wait("typeof window.aplusWorkspaceCommand==='function' && typeof window.pywebview?.api?.read_estimated_footprint==='function'")
            check("window.aplusWorkspaceCommand({kind:'timeframe',value:'m5'}) && activeTimeframeUnit==='m5'")
            check("window.aplusWorkspaceCommand({kind:'chartType',value:'footprint'}) && indicatorSettings.chart_type==='footprint'")
            selected("viewCount=Math.min(300,bars.length);viewOffset=0;renderWorkspace();true")
            check("openSessionProfileSettings();!!document.querySelector('[data-open-estimated-footprint]')")
            selected("document.querySelector('[data-open-estimated-footprint]').click();true")
            wait("document.querySelector('[data-estimated-bar]')?.options.length>0")
            choose(wanted);first=save(1)
            if not live:assert first['zero']==1 and first['delta']==first['total'],first
            # Negative controls operate on copies of actual data in the chart; no change to the source database.
            clone_script="window._efpOriginal=chartBoot.minuteHistory?.m1||chartBoot.series.m1;window._efpReplace=(array)=>{if(chartBoot.minuteHistory?.m1)chartBoot.minuteHistory.m1=array;else chartBoot.series.m1=array;renderWorkspace()};true"
            selected(clone_script);victim=day+' 09:32'
            for kind,expr in [('missing',"filter(r=>r.date!=="+json.dumps(victim)+")"),
                              ('partial',"map(r=>r.date==="+json.dumps(victim)+"?{...r,volumePartial:true}:r)"),
                              ('zero',"map(r=>r.date==="+json.dumps(victim)+"?{...r,volume:0}:r)")]:
                selected("window._efpReplace(window._efpOriginal."+expr+");true")
                wait("!document.querySelector('[data-estimated-levels]') && document.querySelector('[data-estimated-footprint] button').disabled")
                selected("window._efpReplace(window._efpOriginal);true");wait(have)
            restored=save(2);assert first==restored
            choose(last);afternoon=save(3);assert afternoon['count']==5
            natural=None;zero_date=None
            if live:
                # Prefer the most recent naturally observed zero-volume minute. A recent rolling
                # sample may contain none; do not fabricate one or claim the test exercised it.
                for row in reversed(rows):
                    if row['volume']!=0:continue
                    dt=datetime.fromisoformat(row['date']);bar=(dt+timedelta(minutes=(-dt.minute)%5)).strftime('%Y-%m-%d %H:%M')
                    available=selected("[...document.querySelector('[data-estimated-bar]').options].some(o=>o.value==="+json.dumps(bar)+")")
                    if not available:continue
                    choose(bar);natural=save(4);assert natural['zero']>=1;zero_date=row['date'];break
            selected("setLinkedReplayClock("+json.dumps(wanted)+");true")
            check("!window.AplusEstimatedFootprint.selected("+json.dumps(afternoon['token'])+")")
            reopen_if_closed()
            wait("[...document.querySelector('[data-estimated-bar]').options].every(o=>o.value<="+json.dumps(wanted)+")")
            choose(wanted);past=save(5 if natural else 4);assert past['levels']==first['levels'] and past['cutoff']==wanted
            selected("setLinkedReplayClock('2000-01-01 09:30');true")
            reopen_if_closed()
            wait("!document.querySelector('[data-estimated-levels]') && document.querySelector('[data-estimated-footprint] button').disabled")
            check("!window.AplusEstimatedFootprint.selected("+json.dumps(past['token'])+")")
            if not live:
                # Even an identically named symbol in a second pane must invalidate a previous native token.
                sibling={**ctx,'workspace':{**ctx['workspace'],'pane':'1'}}
                bridge.pending={'boot':workspace_boot(store,sibling),'token':8}
                selected('window.aplusSwitchContext();true');wait('typeof chartBoot!=="undefined" && chartBoot.sessionToken===8')
                check("!document.querySelector('[data-estimated-levels]')")
                try:bridge.read_estimated_footprint(captured[0][1],7)
                except ValueError as exc:assert '图表页面已切换' in str(exc)
                else:raise AssertionError('旧图格不应能导出到同名标的的新图格')
            print(json.dumps(dict(source=source,raw1m=len(rows),raw5m=len(five),observedZero=sum(r['volume']==0 for r in rows),
                naturalZeroAt=zero_date,naturalZeroParent=natural['end'] if natural else None,naturalZeroTotal=natural['total'] if natural else None,
                naturalZeroDelta=natural['delta'] if natural else None,
                selected=first['end'],sub=first['count'],zero=first['zero'],levels=len(first['levels']),total=first['total'],delta=first['delta'],
                poc=first['poc'],valueArea=[first['val'],first['vah']],afternoon=afternoon['end'],afternoonDelta=afternoon['delta'],
                csvRows=[sum(1 for _ in p.open(encoding='utf-8-sig'))-1 for p in paths],cutoff=past['cutoff']),ensure_ascii=False))
        except BaseException:errors.append(traceback.format_exc())
        finally:window.destroy()
    webview.start(probe,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    if errors:raise AssertionError(errors[0])


if __name__=='__main__':run(sys.argv[1],live='--live' in sys.argv)
