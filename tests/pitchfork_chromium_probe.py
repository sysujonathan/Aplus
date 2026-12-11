"""Explicit Linux/Chromium probe of the materialized desktop chart, with real Store persistence.
Usage: python -m tests.pitchfork_chromium_probe [path/to/chromium]
"""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_shell import _materialize_page
from tests.test_chart_pitchfork import scenario
from workbench.store import Store


def probe(tmp, chromium=None):
    store, context, _ = scenario(tmp/'runtime')
    with sync_playwright() as api:
        browser=api.chromium.launch(executable_path=chromium,headless=True)
        def open_chart():
            layout=dict(layout='fixture-layout',pane='pane-1',defaultScope='pane',active=True)
            boot=workspace_boot(Store(store.root),{**context,'workspace':layout})
            page_path,_=_materialize_page(tmp/'fixture.json',boot)
            bridge=ChartBridge(Store(store.root),boot)
            tab=browser.new_page(viewport={'width':1320,'height':830})
            tab.expose_function('storeSave',bridge.save_state)
            tab.add_init_script("window.pywebview={api:{save_state:(...a)=>storeSave(...a),read_alerts:async()=>({alerts:[]}),read_indicator_templates:async()=>({}),read_chart_period_favorites:async()=>({})}};")
            tab.on('pageerror',lambda error: errors.append(str(error)))
            tab.goto(page_path.as_uri())
            tab.wait_for_function("typeof window.aplusWorkspaceCommand==='function' && !!canvas._view")
            return tab
        errors=[]
        tab=open_chart()
        def cmd(kind,value=None):return tab.evaluate('([kind,value])=>window.aplusWorkspaceCommand({kind,value})',[kind,value])
        def coord(i,v):return tab.evaluate('([i,v])=>{const r=canvas.getBoundingClientRect(),g=canvas._view;return [r.left+g.xGlobal(i),r.top+g.y(v)];}',[i,v])
        def flush():tab.evaluate('()=>savePrototypeState(true)')
        assert cmd('magnetMode','off')
        for j,kind in enumerate(['pitchfork','schiffPitchfork','modifiedSchiffPitchfork']):
            assert cmd('tool',kind)
            assert tab.evaluate('activeDrawingTool')==kind
            for i,v in ((22+j,13),(32+j,16),(44+j,12)):
                tab.mouse.click(*coord(i,v))
            tab.wait_for_function('(j)=>userObjects.length===j',arg=j+1,timeout=3200)
            flush()
        doc=store.chart_document(tab.evaluate('chartBoot.identity'))
        assert len(doc['drawings'])==3
        assert [a['web']['forkVariant'] for a in doc['drawings']]==['pitchfork','schiffPitchfork','modifiedSchiffPitchfork']
        ids=[obj['id'] for obj in doc['drawings']]
        # Real canvas hit target / drag, then use tool-specific price and bar-coordinate editors.
        def price(k):return tab.evaluate('k=>objectAtSelection()[k].value',k)
        assert tab.evaluate("objectAtSelection().id")==ids[-1]
        assert tab.evaluate("ids=>ids.map(id=>hitRegions.filter(h=>h.id===id&&!h.handle).length)",ids)==[3,3,3]
        start=coord(46,price('c')); dest=coord(49,14)
        tab.mouse.move(*start);tab.mouse.down();tab.mouse.move(*dest,steps=7);tab.mouse.up()
        assert tab.evaluate('objectAtSelection().c.index')==49
        # A final pointer-up above the price pane must not save the last valid intermediate position.
        raw_before=tab.evaluate('structuredClone(objectAtSelection().c)')
        start=coord(49,price('c')); midway=coord(50,13)
        tab.mouse.move(*start);tab.mouse.down();tab.mouse.move(*midway);tab.mouse.move(midway[0],1);tab.mouse.up()
        assert tab.evaluate('objectAtSelection().c')==raw_before
        assert cmd('action','undo');assert tab.evaluate('userObjects.at(-1).c.index')==46
        assert cmd('action','redo');assert tab.evaluate('userObjects.at(-1).c.index')==49
        tab.evaluate("() => {selectObject(userObjects.at(-1).id,350,300);openObjectSettings();}")
        tab.locator('[data-fork-opt=forkInner]').check()
        tab.locator('#objectTabs [data-tab=coordinates]').click()
        inp=tab.locator('[data-fork-i=b]');inp.fill('35');inp.press('Tab')
        val=tab.locator('[data-fork-p=b]');val.fill('17.25');val.press('Tab')
        tab.evaluate('()=>closeObjectSettings(false)');flush()
        before=tab.evaluate('userObjects.at(-1).b');assert before['index']==34 and before['value']==17.25
        tab.close();tab=open_chart()
        state=tab.evaluate('userObjects.map(o=>[o.id,o.forkVariant,o.c.index,o.b.value,!!o.forkInner,AplusPitchfork.available(o)])')
        assert [o[0] for o in state]==ids and all(o[-1] for o in state), (ids,state,tab.evaluate("userObjects.map(o=>[o.a,o.b,o.c,o.forkSpan,o.priceBasis,o.forkIdentity,o.forkSource,o.forkEditedAt])"))
        assert state[-1][2:5]==[49,17.25,True]
        assert tab.evaluate("id=>hitRegions.filter(h=>h.id===id&&!h.handle).length",ids[-1])==5
        assert tab.evaluate("userObjects.every(o=>o.createdAtDate.length===10)")
        # Enter actual linked clock before creation; no pixels/hit, tree entries or remove-dialog leakage.
        assert cmd('linkedReplay',context['frame']['date'].iloc[33])
        assert tab.evaluate("userObjects.every(o=>!drawingVisibleInWorkspace(o))")
        assert tab.evaluate("ids=>!hitRegions.some(h=>ids.includes(h.id))",ids)
        assert tab.evaluate("document.querySelectorAll('.object-tree [data-object-id]').length")==0
        assert tab.evaluate("window.aplusWorkspaceState().drawingCount")==0
        assert tab.evaluate("()=>{refreshRemoveMenu();let row=document.querySelector('#removeModal .remove-option');return [row.textContent,row.disabled]}")==['移除0个绘图',True]
        tab.evaluate("()=>removeChartObjects('drawings')");flush()
        assert len(store.chart_document(tab.evaluate('chartBoot.identity'))['drawings'])==3
        assert cmd('linkedReplay',None)
        assert tab.evaluate("userObjects.every(o=>drawingVisibleInWorkspace(o))")
        # Create a fourth object historically. Day-of-creation is visible, earlier is not.
        days=context['frame']['date'].tolist()
        assert cmd('linkedReplay',days[49]);assert cmd('tool','schiffPitchfork')
        for i,v in ((21,13),(33,16),(41,12)): tab.mouse.click(*coord(i,v))
        tab.wait_for_function('userObjects.length===4',timeout=3200);flush()
        assert tab.evaluate('drawingVisibleInWorkspace(userObjects.at(-1))')
        assert cmd('linkedReplay',days[48])
        assert not tab.evaluate('drawingVisibleInWorkspace(userObjects.at(-1))')
        assert cmd('linkedReplay',days[51])
        # Rename in a later observed session: newest annotation must no longer leak at day 49.
        tab.evaluate("()=>{rememberObjects();userObjects.at(-1).name='后来才写的注记';savePrototypeState();}");flush()
        assert cmd('linkedReplay',days[49])
        assert not tab.evaluate('drawingVisibleInWorkspace(userObjects.at(-1))')
        assert cmd('linkedReplay',days[51])
        assert tab.evaluate('drawingVisibleInWorkspace(userObjects.at(-1))')
        assert not errors,errors
        browser.close()
        print('Three live placements plus one blind-replay fork; ray hit regions, drag/release, undo/redo, coordinate/levels, Store reopen, hidden deletion and timestamped rename verified.')


if __name__=='__main__':
    with TemporaryDirectory(prefix='aplus-fork-') as path:probe(Path(path),sys.argv[1] if len(sys.argv)>1 else None)
