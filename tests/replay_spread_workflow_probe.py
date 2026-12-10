"""Isolated synthetic smoke at the native GUI and rendered page; no production account/runtime."""
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_shell import _materialize_page
from workbench.market import save_dataset
from workbench.store import Store
import pandas as pd


def seed(path, *, ranges=False):
    store = Store(path/'runtime')
    days = pd.bdate_range('2026-10-06',periods=25).strftime('%Y-%m-%d').tolist()
    records = []
    for i,symbol in enumerate(('sh.600000','sz.000001')):
        v = [float(10+i+n) for n in range(len(days))]
        frame=pd.DataFrame(dict(date=days,open=[x-.5 for x in v] if ranges else v,
                                high=[x+1 for x in v] if ranges else v,
                                low=[x-1 for x in v] if ranges else v,close=v,volume=12000))
        if i==1: frame=frame.drop(index=3).reset_index(drop=True)
        k=save_dataset(store,symbol,frame,'test-spread','不复权')
        store.execute("UPDATE datasets SET created='2026-10-01T00:00:00+00:00' WHERE id=?",(k,))
        records.append((frame,store.rows('SELECT * FROM datasets WHERE id=?',(k,))[0]))
    ctx=dict(frame=records[0][0],record=records[0][1],code='sh.600000',name='合成验收样本',
             timeframe='daily', workspace=dict(layout='test',pane='0',defaultScope='pane',active=True))
    boot=workspace_boot(store,ctx)
    return store,ctx,boot,days


ADD="""(() => { const s = chartBoot.series.daily;
enterReplay(8,s[8].date); window.aplusWorkspaceCommand({kind:'replayLedger'});
const d=document.querySelector('#namedReplayLedger'), n=d.querySelector('input');
n.value='盘中笔记'; [...d.querySelectorAll('button')].find(b=>b.textContent==='保存当前回放点').click();
return window.aplusNamedReplayMarks(); })()"""
RESTORE="""(() => { const d=document.querySelector('#namedReplayLedger');
if(d?.open)d.close(); if(replayActive)leaveReplay(false);
window.aplusWorkspaceCommand({kind:'replayLedger'});
const mark=document.querySelector('#namedReplayLedger');
[...mark.querySelectorAll('button')].find(b=>b.textContent==='恢复').click();
return {clock:replayCutoffDate,visible:bars[replayIndex].date,playing:replayPlaying,
        showing:document.querySelector('#namedReplayLedger')?.open||false}; })()"""
MISSING="""(() => {
const d=document.querySelector('#namedReplayLedger');if(d?.open)d.close();
leaveReplay(false);
const saved=structuredClone(chartBoot.series.daily),day=window.aplusNamedReplayMarks()[0].clock;
chartBoot.series.daily=chartBoot.series.daily.filter(row=>row.date!==day);
window.aplusWorkspaceCommand({kind:'replayLedger'});
const dlg=document.querySelector('#namedReplayLedger');
[...dlg.querySelectorAll('button')].find(b=>b.textContent==='恢复').click();
const ok=!replayActive && dlg.open;
chartBoot.series.daily=saved;dlg.close();return ok;
})()"""


def native_spread_check(evaluate, store, boot, days):
    from workbench.spread_study import read_spread
    study=read_spread(store,'sh.600000-2*sz.000001','test-spread','不复权',days[8],replay=True)
    payload=dict(id=study.id,formula=study.formula.label,source=study.source,adjustment=study.adjustment,
                 identity=boot['identity'],blind=True,clock=days[8],through=study.cutoff,
                 rows=[list(row[:3]) for row in study.rows])
    assert evaluate("window.aplusWorkspaceCommand({kind:'spreadCloseStudy',value:"+json.dumps(payload)+"})")
    invalid={**payload,'through':days[9]}
    assert evaluate("window.aplusWorkspaceCommand({kind:'spreadCloseStudy',value:"+json.dumps(invalid)+"})") is False
    result=evaluate("""(() => { const v=canvas._view,p=v.spreadPane;
      if(!p)return {error:'no pane'};
      const i=p.values.findLastIndex(Number.isFinite),j=p.values.findIndex(value=>value===null);
      const point=canvas.getBoundingClientRect(), move=k=>canvas.dispatchEvent(new MouseEvent('mousemove',{
        bubbles:true,clientX:point.left+v.xGlobal(v.begin+k),clientY:point.top+p.top+8}));
      move(i);const last=document.querySelector('#spreadStudyReadout')?.textContent;
      move(j);const missing=document.querySelector('#spreadStudyReadout')?.textContent;
      return {last,missing,initialLow:p.lo,initialHigh:p.hi,n:p.n,identity:chartBoot.symbol,
        // The spread has its own (negative) scale; original price axis remains positive.
        originalLow:v.low,subplotTop:p.top,mainBottom:v.top+v.plotHeight};
    })()""")
    assert result['n']==8 and result['initialLow']==-20 and result['initialHigh']==-12,result
    assert result['originalLow']>0 and result['identity']=='sh.600000' and result['subplotTop']>=result['mainBottom']-1,result
    assert days[8] in result['last'] and '-20' in result['last'] and '缺收盘' in result['missing'],result
    assert evaluate("""(() => { enterReplay(6,chartBoot.series.daily[6].date);
      return !canvas._view.spreadPane && document.querySelector('#spreadStudyReadout').hidden; })()""")
    return result


def windows_webview(path):
    import webview
    st,ctx,boot,days=seed(path)
    b=ChartBridge(st,boot)
    page,_=_materialize_page(path/'web.json',boot)
    # Never expose real account/Store state to a test page.
    w=webview.create_window('Aplus 隔离回放书签探针',page.as_uri(),js_api=b,hidden=True)
    result={}
    def body():
        try:
            assert w.events.loaded.wait(25)
            marks=w.evaluate_js(ADD)
            assert marks[0]['clock']==days[8],marks
            limit=time.monotonic()+20
            while not workspace_boot(st,ctx)['state']['replayMarks']:
                assert time.monotonic()<limit,'Store write not acknowledged'
                time.sleep(.05)
            rt=w.evaluate_js(RESTORE)
            assert rt==dict(clock=days[8],visible=days[8],playing=False,showing=False),rt
            assert w.evaluate_js(MISSING) is True
            new,_=_materialize_page(path/'reopen.json',workspace_boot(st,ctx))
            w.load_url(new.as_uri())
            while time.monotonic()<limit:
                try:
                    got=w.evaluate_js('window.aplusNamedReplayMarks?.()')
                    if got==marks:break
                except Exception: pass
                time.sleep(.05)
            assert got==marks
            rt=w.evaluate_js(RESTORE)
            assert rt['clock']==days[8] and not rt['showing'],rt
            result['nativeFormulaPane']=native_spread_check(w.evaluate_js,st,boot,days)
            result['nativeWebView2']=rt
        except BaseException:
            result['error']=traceback.format_exc()
        finally:
            w.destroy()
    webview.start(body,gui='edgechromium',private_mode=True,storage_path=str(path/'webview-profile'))
    assert 'error' not in result,result
    print(json.dumps(result,ensure_ascii=False))


def chromium(path):
    from playwright.sync_api import sync_playwright
    import shutil
    store,ctx,boot,days=seed(path)
    page,_=_materialize_page(path/'web.json',boot)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True, executable_path=shutil.which('chromium'),args=['--no-sandbox'])
        tab=browser.new_page()
        tab.goto(page.as_uri())
        tab.wait_for_function('typeof window.aplusWorkspaceCommand==="function"')
        assert tab.evaluate(ADD)==[dict(name='盘中笔记',unit='daily',clock=days[8])]
        rt=tab.evaluate(RESTORE)
        assert rt == dict(clock=days[8],visible=days[8],playing=False,showing=False),rt
        assert tab.evaluate(MISSING)
        assert tab.evaluate(RESTORE)['clock']==days[8]
        print(json.dumps(native_spread_check(tab.evaluate,store,boot,days)))
        print(json.dumps(rt))
        browser.close()


def native_tk(path):
    import ttkbootstrap as ttk
    import tkinter as tk
    from types import SimpleNamespace
    from gui.chart_panel import ChartGrid
    from gui.chart_items import ChartItem
    from gui import replay_spread_lab as lab
    store,ctx,boot,days=seed(path,ranges=True)
    root=ttk.Window(themename='darkly');root.withdraw()
    grid=ChartGrid(root,store,interactive=True)
    grid.pack(fill='both',expand=True)
    controls=grid.controls
    # Exercise the actual native menu callbacks with an isolated ready pane.
    sent=[]
    host=SimpleNamespace(token=1,ready=lambda:True,command=lambda k,v:(sent.append((k,v)),True)[1])
    slot=grid._slots[0]
    old_host=slot._embedded
    slot._embedded=host
    controls.states[0]=dict(identity=boot['identity'],token=1,symbol=ctx['code'],timeframe='daily',
                             replay=True,researchClock=days[12]+' 15:01',dataSource='test-spread',dataAdjustment='不复权')
    callback_errors=[]
    root.report_callback_exception=lambda *error:callback_errors.append(str(error[1]))
    created=[]
    real=lab.SpreadDialog
    lab.SpreadDialog=lambda *a,**kw: created.append(real(*a,**kw))
    try:
        menu=root.nametowidget(str(controls.sync_button['menu']))
        menu.invoke('公式价差研究（本地日收盘）')
        dlg=created[0]
        dlg.text.set('sh.600000 - 2 * sz.000001')
        dlg.run()
        limit=time.monotonic()+12
        while time.monotonic()<limit and dlg.study is None:
            root.update();time.sleep(.02)
        assert dlg.study is not None,dlg.status.get()
        assert dlg.study.rows[-1][:2]==(days[12],-24.0),dlg.study.rows[-1]
        assert len(dlg.table.get_children())==13 and dlg.canvas.find_all()
        # Actual UI table separates official fields from an independent OHLC envelope.
        cells=dlg.table.item(dlg.table.get_children()[0],'values')
        assert tuple(map(float,cells[1:5]))==(-23.5,-24,-27,-21) and '非实际' in cells[-1],cells
        assert dlg.attach() and sent[-1][0]=='spreadCloseStudy' and sent[-1][1]['rows'][-1][1]==-24.
        lab.filedialog.asksaveasfilename=lambda **kw:str(path/('saved'+kw['defaultextension']))
        dlg.export();dlg.pin()
        assert (path/'saved.csv').exists() and json.loads((path/'saved.json').read_text(encoding='utf-8'))['clock']==days[12]+' 15:01'
        lab.filedialog.asksaveasfilename=lambda **_:str(path/'envelope.csv')
        dlg.export(True)
        import csv
        exported=list(csv.reader((path/'envelope.csv').read_text(encoding='utf-8-sig').splitlines()))
        assert '非实际最低' in exported[0][3] and tuple(map(float,exported[-1][1:5]))==(-23.5,-24.,-27.,-21.),exported[-1]
        lab.filedialog.askopenfilename=lambda **kw:str(path/'saved.json')
        dlg.reopen()
        limit=time.monotonic()+12
        while time.monotonic()<limit and dlg.study is None:
            root.update();time.sleep(.02)
        assert dlg.study and dlg.study.rows[-1][1]==-24.0,dlg.status.get()
        newer=json.loads((path/'saved.json').read_text(encoding='utf-8'))
        newer['clock']=days[12]+' 15:02'
        (path/'saved.json').write_text(json.dumps(newer),encoding='utf-8')
        dlg.reopen()
        assert '无法复现' in dlg.status.get()
        controls.states[0]['researchClock']=days[8]
        assert not dlg.valid() # old plot cannot leak across an earlier replay point
        root.update_idletasks()
        assert not callback_errors,callback_errors
        print(json.dumps({'nativeMenu':True,'history':13,'last':-24.,'csv':True,'pinned':True,'clockGuard':True,'boundTableAndCSV':[-23.5,-24.,-27.,-21.]}))
    finally:
        lab.SpreadDialog=real
        slot._embedded=old_host
        # Destroy only this withdrawn test root after its queued layout work is drained.
        for w in (controls.top,controls.left_actions,controls.right):
            w.unbind('<Configure>')
        root.update_idletasks()
        root.destroy()


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='aplus-spread-bookmark-') as directory:
        {'webview':windows_webview,'chromium':chromium,'tk':native_tk}[sys.argv[1]](Path(directory))
