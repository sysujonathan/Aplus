"""Materialized chart + real Store + browser pointer/keyboard; not Windows installation.
Run: python -m tests.crossline_chromium_probe /usr/bin/chromium
"""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_shell import _materialize_page
from tests.test_chart_pitchfork import scenario
from workbench.store import Store


def probe(tmp, executable):
    store, ctx, _ = scenario(tmp/'runtime')
    days = ctx['frame']['date'].tolist()
    ctx = {**ctx, 'workspace': dict(layout='cross-fixture', pane='a', defaultScope='pane', active=True)}
    errors = []
    with sync_playwright() as api:
        browser = api.chromium.launch(executable_path=executable, headless=True)

        def open_page():
            boot = workspace_boot(Store(store.root), ctx)
            html, _ = _materialize_page(tmp/'fixture.json', boot)
            bridge = ChartBridge(Store(store.root), boot)
            page = browser.new_page(viewport={'width': 1320,'height': 830}, device_scale_factor=1.5)
            page.expose_function('storeSave', bridge.save_state)
            page.add_init_script('window.pywebview={api:{save_state:(...a)=>storeSave(...a),read_alerts:async()=>({alerts:[]}),read_indicator_templates:async()=>({}),read_chart_period_favorites:async()=>({}),save_chart_annotations:async d=>{window.testExport=d;return {ok:true,count:d.objects.length}}}};')
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(html.as_uri())
            page.wait_for_function("!!window.aplusWorkspaceCommand && !!canvas._view")
            return page, boot['identity']

        page, identity = open_page()
        def coord(i, v):
            return page.evaluate('([i,v])=>{const r=canvas.getBoundingClientRect(),g=canvas._view;return [r.left+g.xGlobal(i),r.top+g.y(v)];}', [i, v])
        def cmd(k, v):
            return page.evaluate('([k,v])=>window.aplusWorkspaceCommand({kind:k,value:v})', [k,v])
        assert cmd('magnetMode', 'off')
        assert cmd('tool','crossLine')
        page.mouse.click(*coord(35, 15))
        page.wait_for_function("userObjects.length===1 && userObjects[0].type==='crossLine'")
        assert page.evaluate("(()=>{const o=userObjects[0],v=canvas._view;return hitObject(v.xGlobal(o.a.index),v.top+22)===o.id && hitObject(v.left+16,v.y(o.a.value))===o.id})()")
        start, drag = coord(35, 15), coord(37, 14)
        page.mouse.move(*start);page.mouse.down();page.mouse.move(*drag,steps=8);page.mouse.up()
        assert page.evaluate('userObjects[0].a.index') == 37
        assert cmd('action','undo')
        assert page.evaluate('userObjects[0].a.index') == 35
        assert cmd('action','redo')
        assert page.evaluate('userObjects[0].a.index') == 37
        assert page.evaluate("()=>{selectObject(userObjects[0].id,400,250);return commitQuickDrawingStyle(userObjects[0],'lineColor','#fa8c22')}")
        assert page.evaluate("Object.keys(window.AplusDrawingStyles?.changes(window.AplusDrawingStyles.snapshot()) || {}).length") == 0
        def labels():
            return page.evaluate('''() => {
              const ctx=canvas.getContext('2d'), original=ctx.fillText, output=[];
              ctx.fillText=(label)=>output.push(label);
              try {drawUserObject(ctx,canvas._view,userObjects[0]);} finally {ctx.fillText=original;}
              return output;
            }''')
        assert len(labels()) == 2 and labels()[0] == days[37]
        assert page.evaluate('()=>{panChart(5);const o=userObjects[0],v=canvas._view;return hitObject(v.xGlobal(o.a.index),v.top+22)===o.id}')
        page.evaluate("()=>{selectObject(userObjects[0].id,400,250);openObjectSettings();}")
        page.locator('[data-setting=crossLineShowPrice]').uncheck()
        page.locator('[data-setting=crossLineShowTime]').uncheck()
        page.evaluate('()=>closeObjectSettings(false)')
        assert labels() == []
        page.evaluate('()=>savePrototypeState(true)')
        assert len(store.chart_document(identity)['drawings'][0]['points']) == 1
        page.close();page, identity = open_page()
        assert page.evaluate('userObjects[0].a.date') == days[37]
        assert page.evaluate('userObjects[0].color') == '#fa8c22'
        assert page.evaluate("userObjects[0].crossLineShowPrice===false && userObjects[0].crossLineShowTime===false")
        page.mouse.move(*coord(42, 15))
        page.keyboard.press('Alt+c')
        page.wait_for_function("userObjects.length===2")
        assert page.evaluate('userObjects[1].a.date') == days[42]
        page.evaluate('()=>window.aplusExportAnnotations()')
        exported=page.evaluate('testExport.objects.filter(o=>o.type==="crossLine")')
        assert [o['anchors'][0]['time'] for o in exported] == [days[37],days[42]]
        assert all(len(o['anchors'])==1 and o['name']=='交叉线' for o in exported)
        page.evaluate('()=>savePrototypeState(true)')
        assert cmd('linkedReplay', days[41])
        assert page.evaluate('userObjects.every(o=>!drawingVisibleInWorkspace(o))')
        assert page.evaluate("document.querySelectorAll('.object-tree [data-object-id]').length") == 0
        page.evaluate("()=>removeChartObjects('drawings')")
        page.evaluate('()=>savePrototypeState(true)')
        assert len(store.chart_document(identity)['drawings']) == 2
        assert cmd('linkedReplay', None)
        assert page.evaluate('userObjects.every(o=>drawingVisibleInWorkspace(o))')
        assert not errors,errors
        browser.close()
    print('Crossline: both arm hit regions, real drag, undo/redo, label toggles, Store reopen, Alt+C, replay visibility & bulk deletion guard.')


if __name__ == '__main__':
    with TemporaryDirectory(prefix='aplus-crossline-') as d:
        probe(Path(d), sys.argv[1])
