"""Materialized production chart + browser pointer and real local Store.
Usage: python -m tests.price_note_chromium_probe /path/to/chromium
"""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_shell import _materialize_page
from tests.test_chart_pitchfork import scenario
from workbench.store import Store


def probe(folder, executable):
    store, ctx, _ = scenario(folder/'runtime')
    days = ctx['frame']['date'].tolist()
    ctx = {**ctx, 'workspace':dict(layout='note-layout',pane='a',defaultScope='pane',active=True)}
    errors = []
    with sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable,headless=True)
        def open_page():
            boot = workspace_boot(Store(store.root),ctx)
            html,_ = _materialize_page(folder/'note-fixture.json',boot)
            bridge = ChartBridge(Store(store.root),boot)
            page = browser.new_page(viewport={'width':1320,'height':830}, device_scale_factor=1.5)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.expose_function('storeSave',bridge.save_state)
            page.add_init_script("window.pywebview={api:{save_state:(...a)=>storeSave(...a),read_alerts:async()=>({alerts:[]}),read_indicator_templates:async()=>({}),read_chart_period_favorites:async()=>({}),save_chart_annotations:async d=>{window.testExport=d;return {ok:true,count:d.objects.length}}}};")
            page.goto(html.as_uri())
            page.wait_for_function("!!window.aplusWorkspaceCommand && !!canvas._view")
            return page,boot['identity']
        page,identity=open_page()
        def cmd(k,v):
            return page.evaluate('([k,v])=>aplusWorkspaceCommand({kind:k,value:v})',[k,v])
        def coord(i,p):
            return page.evaluate('([i,p])=>{const r=canvas.getBoundingClientRect(),v=canvas._view;return [r.left+v.xGlobal(i),r.top+v.y(p)]}',[i,p])
        def save():
            page.evaluate('()=>savePrototypeState(true)')
        def price_label():
            return page.evaluate("""() => {
                const ctx=canvas.getContext('2d'),fill=ctx.fillText, out=[];
                ctx.fillText=t=>out.push(t);
                try { AplusPriceNote.draw(ctx,canvas._view,userObjects[0],false); }
                finally {ctx.fillText=fill;}
                return out;
            }""")
        assert cmd('magnetMode','off') and cmd('tool','priceNote')
        page.mouse.click(*coord(30, 13));page.mouse.click(*coord(39, 17))
        page.wait_for_function("userObjects[0]?.type==='priceNote'")
        a=page.evaluate('userObjects[0].a')
        assert a['date']==days[30]
        first=price_label()
        assert len(first)==1
        page.mouse.move(*coord(39,17));page.mouse.down();page.mouse.move(*coord(44,16),steps=8);page.mouse.up()
        assert page.evaluate('userObjects[0].a')==a
        assert page.evaluate('userObjects[0].b.date')==days[44]
        assert price_label()==first
        assert cmd('action','undo')
        assert page.evaluate('userObjects[0].b.date')==days[39]
        assert cmd('action','redo')
        assert page.evaluate('userObjects[0].b.date')==days[44]
        page.evaluate("()=>{selectObject(userObjects[0].id,420,210);openObjectSettings();}")
        dialog=page.get_by_role('dialog',name='价格注释设置')
        note='<img src=x onerror=window.injected=true>'
        dialog.locator('textarea').fill(note)
        dialog.get_by_role('button',name='确认').click()
        assert price_label()==[first[0]+' · '+note]
        assert page.evaluate("!window.injected && !document.querySelector('img[src=x]')")
        assert page.evaluate("""()=>{selectObject(userObjects[0].id,410,230);
          const save=document.querySelector('[data-template-action="save"]');save.click();
          return !drawingTemplates.priceNote;}""")
        assert page.evaluate("Object.keys(window.AplusDrawingStyles?.changes(window.AplusDrawingStyles.snapshot()) || {}).length") == 0
        save()
        assert store.chart_document(identity)['drawings'][0]['text']==note
        page.close();page,identity=open_page()
        assert page.evaluate('userObjects[0].a')==a and price_label()==[first[0]+' · '+note]
        page.evaluate('()=>window.aplusExportAnnotations()')
        exported=page.evaluate("testExport.objects.find(o=>o.type==='priceNote')")
        assert exported['name']=='价格注释' and note not in str(exported)
        assert [p['time'] for p in exported['anchors']]==[days[30],days[44]]
        assert cmd('linkedReplay',days[43])
        assert page.evaluate("!drawingVisibleInWorkspace(userObjects[0])")
        assert page.evaluate("!document.querySelector('.object-tree [data-object-id]')")
        assert page.evaluate('window.aplusWorkspaceState().drawingCount')==0
        page.evaluate("()=>removeChartObjects('drawings')");save()
        assert len(store.chart_document(identity)['drawings'])==1
        assert cmd('linkedReplay',None) and page.evaluate("drawingVisibleInWorkspace(userObjects[0])")
        assert not errors,errors
        browser.close()
    print('Price note DOM: pointer A/B, label drag preserves A, undo, escaped note, real Store, CSV and replay guard.')


if __name__=='__main__':
    with TemporaryDirectory(prefix='aplus-price-note-') as d:
        probe(Path(d),sys.argv[1])
