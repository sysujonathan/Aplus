"""Exercise the production chart, public tape bridge, native export and replay in WebView2.
Default: deterministic exchange response in a temporary Store. --live: actual anonymous public source.
"""
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def run(folder, live=False):
    import pandas as pd
    import webview
    from gui.chart_bridge import workspace_boot
    from gui.chart_embed import ChartSessionBridge
    from gui.chart_export import export_official_footprint
    from gui.chart_shell import _materialize_page
    from workbench import public_trade_footprint as fp
    from workbench.external_quotes import BTC_CODE,BTC_NAME,candle,history
    from workbench.store import Store
    from tests.test_public_trade_footprint import get_window,T
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True);store=Store(folder/'runtime')
    if live:
        series=history(lambda:None)
    else:
        fixture_window=get_window()
        fp.load_window=lambda:fixture_window
        series={'m1':[candle(T+i*60000,(100,100.06,99.99,100.02,1),end=T+(i+1)*60000-1)
                      for i in range(3)]}
    context=dict(frame=pd.DataFrame(series['m1']),code=BTC_CODE,name=BTC_NAME,timeframe='m1',display_timeframe='m1',
        context_kind='watch',record={'source':'Binance','adjustment':'现货'},external_series=series,minute_source='Binance',
        quote_currency='USDT',market_label='BTC',embedded=True,
        workspace={'layout':'isolated-footprint','pane':'0','defaultScope':'pane','active':True})
    boot=workspace_boot(store,context);boot['sessionToken']=17;boot['embedded']=True
    session=folder/'session.json';page,_=_materialize_page(session,boot)
    bridge=ChartSessionBridge(store,boot,lambda b:_materialize_page(session,b));bridge.active_token=17
    window=webview.create_window('Aplus · 独立 BTC 逐笔来源测试',page.as_uri(),js_api=bridge,width=1000,height=720,hidden=True)
    exported=folder/'footprint.csv'
    def save_chart_data(data,session_token=None):
        bridge._check_token(session_token)
        return export_official_footprint(bridge,data,lambda name:str(exported),session_token)
    window.expose(save_chart_data)
    errors=[]
    def wait(expr,seconds=20):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if window.evaluate_js(expr):return
            time.sleep(.06)
        raise AssertionError('WebView waiting for '+expr+'; '+str(window.evaluate_js("document.querySelector('[data-public-footprint] [role=status]')?.textContent||''")))
    def check(expr):
        if not window.evaluate_js(expr):raise AssertionError(expr)
    def script(expr):return window.evaluate_js(expr)
    def probe():
        try:
            assert window.events.loaded.wait(20)
            wait("typeof window.aplusWorkspaceCommand==='function' && typeof window.pywebview?.api?.read_public_footprint==='function'")
            check("window.aplusWorkspaceCommand({kind:'chartType',value:'footprint'}) && indicatorSettings.chart_type==='footprint'")
            check("openSessionProfileSettings(); !!document.querySelector('[data-public-footprint] button[data-fp-fetch]')")
            check("!document.querySelector('[data-fp-fetch]').disabled && document.querySelector('[data-fp-export]').disabled")
            script("document.querySelector('[data-fp-fetch]').click();true")
            wait("!document.querySelector('[data-fp-export]').disabled",30)
            snap=bridge.read_public_footprint(False,'m1',session_token=17)
            assert snap['count']>0 and snap['lastId']-snap['firstId']+1==snap['count']
            check("document.querySelector('[data-public-footprint]').textContent.includes('主动买')")
            check("document.querySelector('[data-public-footprint]').textContent.includes('非整日')")
            check("document.querySelector('[data-public-footprint] [role=status]').textContent.includes('最新成交距当前')")
            if not live:
                check("document.querySelector('[data-public-footprint] table').textContent.includes('0.10000001')")
                check("(()=>{const c=baseCanvas.getContext('2d'),f=c.fillRect,colors=new Set; c.fillRect=function(...args){colors.add(this.fillStyle);return f.apply(this,args)};try{renderWorkspace();return colors.has('#2dafa4')&&colors.has('#e17479')}finally{c.fillRect=f}})()")
                check("(()=>{const form=document.querySelector('[data-public-footprint] form');form.elements.stacks.value='2';form.requestSubmit();return true;})()")
                wait("!document.querySelector('[data-fp-export]').disabled && document.querySelector('[data-public-footprint] table').textContent.includes('连续买')")
                check("(()=>{const sel=document.querySelector('[aria-label=逐笔显示范围]');sel.value=sel.options[2].value;sel.dispatchEvent(new Event('change'));return sel.selectedOptions[0].textContent.includes('ID完整覆盖');})()")
                def cut(delta):
                    return datetime.fromtimestamp((T+delta)/1000,timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
                script('closeWorkspaceModal();setLinkedReplayClock('+json.dumps(cut(75000))+');openSessionProfileSettings();true')
                wait("document.querySelector('[data-public-footprint] [role=status]').textContent.includes('4 笔')")
                check("document.querySelector('[data-fp-fetch]').disabled && !document.querySelector('[data-public-footprint]').textContent.includes('100.02')")
            script("document.querySelector('[data-fp-export]').click();true")
            until=time.monotonic()+10
            while not exported.exists():
                if time.monotonic()>until:raise AssertionError('native CSV did not arrive')
                time.sleep(.05)
            with exported.open(encoding='utf-8-sig') as stream:rows=list(csv.DictReader(stream))
            assert rows and all('isBuyerMaker' in r['方向口径'] for r in rows)
            assert all(r['读取UTC']==(snap['fetchedUTC'] if live else '') for r in rows)
            if not live:
                assert all(r['窗口末笔ID']=='504' and r['回放截止UTC']==fp.utc_ms(T+75000) for r in rows)
                assert all(r['档首价USDT']!='100.02' for r in rows)
                script('closeWorkspaceModal();setLinkedReplayClock('+json.dumps(cut(58000))+');openSessionProfileSettings();true')
                wait("document.querySelector('[data-public-footprint] [role=status]').textContent.includes('没有可见成交')")
                check("document.querySelector('[data-fp-export]').disabled && !document.querySelector('[data-public-footprint] table')")
                script("closeWorkspaceModal();setLinkedReplayClock(null);openSessionProfileSettings();true")
                wait("document.querySelector('[data-public-footprint] [role=status]').textContent.includes('6 笔')")
                # A real document reload must restore only this pane's display options.
                # The anonymous tape is not a chart setting and must never cross a reload.
                script("""(()=>{const f=document.querySelector('[data-public-footprint] form');
                    for(const [k,v] of Object.entries({ticks:4,ratio:450,stacks:3}))f.elements[k].value=v;
                    f.requestSubmit();savePrototypeState(true).then(()=>window.__footprintSaved=true);return true})()""")
                wait('window.__footprintSaved===true')
                current=store.chart_document(bridge.current.identity)['settings']['pane_states']
                opts={'ticks':4,'ratio':450,'stacks':3}
                assert current['isolated-footprint:0']['indicators']['btc_footprint']==opts
                def reopen(ctx, token):
                    pending=workspace_boot(store,ctx);pending['embedded']=True
                    bridge.pending={'boot':pending,'token':token}
                    script('window.aplusSwitchContext();true')
                    wait("typeof chartBoot!=='undefined' && chartBoot.sessionToken==="+str(token)+
                         " && typeof window.pywebview?.api?.read_public_footprint==='function'")
                def options(expected):
                    check("openSessionProfileSettings(); !!document.querySelector('[data-public-footprint] form')")
                    values=script("(()=>{const f=document.querySelector('[data-public-footprint] form');"+
                        "return ['ticks','ratio','stacks'].map(k=>f.elements[k].valueAsNumber)})()")
                    assert values==expected,('重新打开后的逐笔显示设置',values,expected)
                    check("document.querySelector('[data-fp-export]').disabled")
                    assert bridge.read_public_footprint(False,'m1',session_token=bridge.active_token)['state']=='unread'
                reopen(context,18);options([4,450,3])
                sibling={**context,'workspace':{**context['workspace'],'pane':'1'}}
                reopen(sibling,19);options([1,300,0])
                unrelated={**context,'code':'sh.600000','name':'测试证券','external_series':None,
                           'record':{'source':'离线测试样本','adjustment':'不复权'},'minute_source':'离线测试样本'}
                reopen(unrelated,20)
                check("!window.aplusOfficialFootprint.available() && !indicatorSettings.btc_footprint")
                try:bridge.read_public_footprint(False,'m1',session_token=20)
                except ValueError as exc:assert '仅 Binance' in str(exc)
                else:raise AssertionError('other instrument accepted BTC window')
                reopen(context,21);options([4,450,3])
            print(json.dumps(dict(source=snap['source'],count=snap['count'],firstId=snap['firstId'],lastId=snap['lastId'],
                firstUTC=snap['firstUTC'],lastUTC=snap['lastUTC'],fetchedUTC=snap['fetchedUTC'],tick=snap['tick'],
                priceLevels=len(snap['levels']),exportRows=len(rows),complete=sum(b['complete'] for b in snap['bars']),
                partial=sum(not b['complete'] for b in snap['bars']),
                hasBuy=any(float(t['buy'])>0 for t in snap['levels']),hasSell=any(float(t['sell'])>0 for t in snap['levels'])),ensure_ascii=False))
        except BaseException:
            errors.append(traceback.format_exc())
        finally:window.destroy()
    webview.start(probe,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    if errors:raise AssertionError(errors[0])


if __name__=='__main__':run(sys.argv[1],live='--live' in sys.argv)
