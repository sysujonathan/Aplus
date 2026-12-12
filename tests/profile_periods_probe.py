"""Isolated Windows WebView2: real settings/diagram/account-free public feed or deterministic fixtures."""
from datetime import datetime
import json
from pathlib import Path
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def run(target,live=False):
    import pandas as pd
    import webview
    from gui.chart_bridge import workspace_boot
    from gui.chart_embed import ChartSessionBridge
    from gui.chart_shell import _materialize_page
    from workbench.live_minutes import fetch_minute_bars,minute_rows,aggregate_minute_bars
    from workbench.store import Store
    target=Path(target).resolve();target.mkdir(parents=True,exist_ok=True);store=Store(target/'runtime')
    if live:
        frame=fetch_minute_bars('sh.600000',period='m1',count=640)
        source='腾讯公开 1 分钟';five=fetch_minute_bars('sh.600000',period='m5',count=640)
    else:
        source='腾讯分钟结构的隔离合成样本';data=[]
        for d,day in enumerate(['2026-12-03','2026-12-04']):
            for m in [*range(570,691),*range(781,901)]:
                price=round(10+.2*d+.01*((m//5)%3),2)
                volume=7 if m==570 else 2 if m<=575 else 3 if m<=580 else 4 if 781<=m<=785 else 1
                if d==1 and m==579:volume=0;price=99
                data.append(dict(date=f'{day} {m//60:02}:{m%60:02}',open=price,low=price,high=price,close=price,volume=volume))
        frame=pd.DataFrame(data);five=aggregate_minute_bars(frame,5)
    rows=minute_rows(frame)
    days=sorted({r['date'][:10] for r in rows})[-2:];assert len(days)==2
    five.attrs['m1']=rows
    scope={'layout':'isolated-profile','pane':'0','defaultScope':'pane','active':True}
    ctx=dict(frame=five,code='sh.600000',name='浦发银行' if live else '隔离合成样本',timeframe='m5',display_timeframe='m1',
             context_kind='watch',record={'source':source,'adjustment':'不复权'},minute_series=five,minute_source=source,
             workspace=scope,embedded=True)
    boot=workspace_boot(store,ctx);boot['embedded']=True;boot['sessionToken']=1
    session=target/'session.json';page,_=_materialize_page(session,boot)
    bridge=ChartSessionBridge(store,boot,lambda b:_materialize_page(session,b));bridge.active_token=1
    window=webview.create_window('Aplus：TPO 独立验证',page.as_uri(),js_api=bridge,width=1180,height=820,hidden=True)
    errors=[]
    def run_js(expr):return window.evaluate_js(expr)
    def wait(expr,sec=20):
        stop=time.monotonic()+sec
        while time.monotonic()<stop:
            if run_js(expr):return
            time.sleep(.07)
        observed=run_js("({note:document.querySelector('[data-advanced-profiles] [role=status]')?.textContent, detail:document.querySelector('[data-advanced-stats]')?.textContent,unit:activeTimeframeUnit, source:chartBoot.live?.source,tick:chartBoot.priceStep,begin:baseCanvas._view?.begin,end:baseCanvas._view?.end,latest:replayIndex,bars:bars.length,first:bars[0].date,last:bars.at(-1).date,enabled:indicatorSettings.session_profile})")
        raise AssertionError(('wait',expr,observed))
    def check(expr):
        if not run_js(expr):raise AssertionError(expr)
    def form(values):
        run_js("""(()=>{const f=document.querySelector('[data-advanced-profiles]');for(const [k,v] of Object.entries("""+
            json.dumps(values)+""")){const e=f.elements[k];if(e.type==='checkbox')e.checked=v;else e.value=v}f.requestSubmit();return true})()""")
    def stats():
        return run_js("Object.fromEntries([...document.querySelectorAll('[data-profile-summary] tr')].map(r=>[r.cells[0].textContent,r.cells[1].textContent]))")
    def show():
        check("openSessionProfileSettings(); !!document.querySelector('[data-open-profile-periods]')")
        check("document.querySelector('[data-open-profile-periods]').click(); !!document.querySelector('[data-advanced-profiles]')")
    def expect(key):
        wait("!document.querySelector('[data-advanced-profiles] [role=status]').textContent.includes('无效') && !!document.querySelector('[data-profile-summary]')")
        val=stats()
        actual=float(val['已见成交量（同分钟行情单位）'].replace(',',''))
        assert actual==sum(r['volume'] for r in key),(actual,sum(r['volume'] for r in key),val)
        high,low=val['最高 / 最低'].replace(',','').split(' / ')
        assert abs(float(high)-max(r['high'] for r in key))<1e-6 and abs(float(low)-min(r['low'] for r in key))<1e-6
        parts=[int(a.replace(',','')) for a in val['POC 上 / 本行 / 下'].split(' / ')]
        assert sum(parts)==int(val['总 TPO 数'].replace(',',''))
        return val
    def sample(before=None):
        return [r for r in rows if r['date'][:10] in days and r['volume']>0 and
                ('09:30'<=r['date'][11:16]<='09:40' or '13:01'<=r['date'][11:16]<='13:05') and
                (before is None or r['date'][:16]<=before)]
    def probe():
        try:
            assert window.events.loaded.wait(20)
            wait("typeof window.aplusWorkspaceCommand==='function' && typeof window.pywebview?.api?.save_state==='function'")
            check("window.aplusWorkspaceCommand({kind:'timeframe',value:'m1'}) && activeTimeframeUnit==='m1'")
            # Set the viewport to include at least one sampled row; analytical prefix is independent of panning.
            run_js("viewCount=Math.min(300,bars.length);viewOffset=0;renderWorkspace();true")
            show()
            form(dict(enabled=True,period='range',custom='09:30-09:40,13:00-13:05',
                      **{'from':days[0],'to':days[1]},block='5',ticks=2,ib=2,style='both'))
            full=expect(sample())
            check("indicatorSettings.session_profile.advanced.ticks===2 && indicatorSettings.session_profile.tpo===true")
            form({'custom':'10:30-13:15'})
            check("document.querySelector('[data-advanced-profiles] [role=status]').textContent.includes('午休')")
            check("indicatorSettings.session_profile.advanced.custom==='09:30-09:40,13:00-13:05'")
            form({'custom':'09:30-09:40,13:00-13:05','cutDay':days[1],'cutTime':'09:35'})
            check("document.querySelector('[data-advanced-stats] select').options.length===2")
            check("(()=>{const c=document.querySelector('[data-advanced-stats] select');c.value='0';c.onchange();return c.selectedOptions[0].text.includes('前')})()")
            expect(sample(days[1]+' 09:35'))
            form(dict(cutDay='',cutTime='',each=True,style='blocks',initial=False))
            check("document.querySelector('[data-advanced-stats] select').options.length===2")
            form(dict(each=False,style='letters',initial=True))
            expect(sample())
            # Capture calls from the formal base canvas, never draw artificial pixels to make a test pass.
            check("""(()=>{const c=baseCanvas.getContext('2d'),f=c.fillRect,t=c.fillText;const sw=document.createElement('canvas').getContext('2d'),colors=new Set();
            for(const v of ['#6173ad88','#4f587c66']){sw.fillStyle=v;colors.add(sw.fillStyle)}let marked=0;
            c.fillRect=function(...a){if(colors.has(this.fillStyle))marked++;return f.apply(this,a)};
            c.fillText=function(v,...a){if(/^[A-Za-z]$/.test(v))marked++;return t.call(this,v,...a)};
            try{renderWorkspace();return marked>0}finally{c.fillRect=f;c.fillText=t}})()""")
            if not live:
                # Pick a date in the actually materialized 300-bar slice, with prior day in the known prefix.
                cutoff=days[1]+' 09:35'
                check("closeWorkspaceModal();setLinkedReplayClock("+json.dumps(cutoff)+"); replayActive")
                show();expect(sample(cutoff))
                check("closeWorkspaceModal();setLinkedReplayClock("+json.dumps(days[0]+' 09:29')+"); !document.querySelector('#linkedReplayCurtain').hidden")
                show();check("!document.querySelector('[data-profile-summary]')")
                run_js("closeWorkspaceModal();setLinkedReplayClock(null);true")
                show()
                # The form enqueues an immutable snapshot; a painted result is not a
                # save acknowledgement. Read the Store only once that exact queue drains.
                run_js("window.profileSaveAck=null;bridgeSaveChain.then(()=>{window.profileSaveAck=!bridgeSaveFailed});true")
                wait("window.profileSaveAck !== null")
                assert run_js("window.profileSaveAck === true"), run_js(
                    "document.querySelector('.save-state').textContent")
                # Round-trip through Store/ChartSessionBridge, rather than retaining the JS global.
                current=store.chart_document(bridge.current.identity)['settings']['pane_states']
                assert current['isolated-profile:0']['indicators']['session_profile']['advanced']['ticks']==2
                bridge.pending={'boot':workspace_boot(store,ctx),'token':2}
                run_js("window.aplusSwitchContext();true")
                wait("typeof chartBoot!=='undefined' && chartBoot.sessionToken===2 && typeof window.pywebview?.api?.save_state==='function'")
                check("window.aplusWorkspaceCommand({kind:'timeframe',value:'m1'}) && activeTimeframeUnit==='m1'")
                show();check("document.querySelector('[data-advanced-profiles] [name=ticks]').value==='2'")
            edges=run_js((ROOT/'tests/profile_periods_source_edges.js').read_text(encoding='utf-8')+'('+json.dumps(days)+')')
            assert edges['intact']==edges['restored'] and not edges['replayAffected']
            assert edges['gap']['gap'] and edges['gap']['count']==edges['intact']['count']-1
            assert edges['zero']['zero']==edges['intact']['zero']+1 and edges['invalid']['bad']==edges['intact']['bad']+1
            for variant in ('gap','zero','invalid'):
                assert edges[variant]['volume']==edges['intact']['volume']-edges['removed']
            assert edges['checkedFiner'] and all(p['auction'] and p['lunch'] for p in edges['pairs'])
            rep=dict(source=source,totalMinuteRows=len(rows),fromDay=days[0],toDay=days[1],selectedPositive=len(sample()),
                     volume=full['已见成交量（同分钟行情单位）'],range=full['最高 / 最低'],tpo=full['总 TPO 数'],
                     poc=full['TPO POC'],bounds=full['TPO 价值区上 / 下沿'],zero=full['观测到零量的分钟行'],
                     contrastMinute=edges['at'],removedVolume=edges['removed'],matched5m=edges['verified'])
            print(json.dumps(rep,ensure_ascii=False))
        except BaseException:
            errors.append(traceback.format_exc())
        finally:window.destroy()
    webview.start(probe,gui='edgechromium',private_mode=True,storage_path=str(target/'webview'))
    if errors:raise AssertionError(errors[0])


if __name__=='__main__':run(sys.argv[1],live='--live' in sys.argv)
