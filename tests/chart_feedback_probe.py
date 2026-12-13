"""Real WebView2 feedback regression, with a new isolated Store and synthetic bars."""
import json
from pathlib import Path
import sys
import time
from threading import Event

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def save_and_read_document(window, store, identity, edit_script=''):
    previous_revision = store.chart_document(identity)['revision']
    acknowledged = Event()
    response = {}

    def accept(result):
        response['page'] = result
        acknowledged.set()

    # Wait for the final save in the current page before loading another page
    # with its own save queue. An earlier edit can acknowledge the same data.
    window.evaluate_js(f"""(async () => {{
      {edit_script}
      await savePrototypeState();
      return {{revision:bridgeRevision, failed:bridgeSaveFailed,
        status:document.querySelector('.save-state')?.textContent}};
    }})()""", callback=accept)
    assert acknowledged.wait(10), window.evaluate_js("document.querySelector('.save-state')?.textContent")
    page = response['page']
    saved = store.chart_document(identity)
    assert isinstance(page, dict) and not page['failed'], page
    assert saved['revision'] == page['revision'] > previous_revision, (page, saved['revision'])
    return saved


def verify_zone_alerts(window, store, boot, market, clock):
    from unittest.mock import Mock, patch

    from gui.chart_alerts import ChartAlertMonitor
    from workbench.market import save_dataset

    fixture = market.tail(8).reset_index(drop=True).copy()
    prices = [20, 21, 21, 21, 21, 23, 27, 19]
    fixture = fixture.assign(open=prices, close=prices,
                             high=[p + .1 for p in prices], low=[p - .1 for p in prices])
    date = fixture.date.tolist()
    monitor = ChartAlertMonitor(Mock(_active_chart_workspaces=set()), store, clock=lambda: clock[0])

    def load_through(index):
        save_dataset(store, boot['symbol'], fixture.iloc[:index + 1],
                     boot['source'], boot['adjustment'])

    def alerts():
        return {alert['name']: alert for alert in store.chart_document(boot['identity'])['alerts']}

    def wait_page(expression):
        deadline = time.monotonic() + 12
        while not window.evaluate_js(expression):
            assert time.monotonic() < deadline, (expression,
                window.evaluate_js("document.querySelector('#toast')?.textContent"))
            time.sleep(.05)

    def wait_alert(name, condition, slots=None):
        expected = json.dumps([name, condition, slots], ensure_ascii=False)
        wait_page(f"""(() => {{
          const [name,condition,slots]={expected};
          return chartAlerts.some(alert=>alert.name===name&&alert.condition===condition&&
            (slots===null||JSON.stringify(alert.drawing_levels)===JSON.stringify(slots)))&&
            !document.querySelector('#modalBackdrop').classList.contains('show');
        }})()""")

    def submit(condition, name=None, slots=()):
        window.evaluate_js(f"""(() => {{
          const condition=document.querySelector('#alertCondition');
          condition.value={json.dumps(condition)};
          condition.dispatchEvent(new Event('change'));
          if(condition.selectedOptions[0]?.disabled)throw Error('alert condition disabled');
          const name={json.dumps(name, ensure_ascii=False)};
          if(name!==null)document.querySelector('#alertName').value=name;
          const slots={json.dumps(list(slots))};
          const fields=[...document.querySelectorAll('#alertFibFields select')];
          slots.forEach((slot,index)=>{{
            fields[index].value=String(slot);
            if(fields[index].value!==String(slot)||fields[index].parentElement.hidden)
              throw Error('requested Fibonacci slot is unavailable');
          }});
          document.querySelector('#createAlert').click();
        }})()""")

    load_through(1)
    clock[0] = date[1] + 'T19:00:10+08:00'
    saved = save_and_read_document(window, store, boot['identity'], """
      const view=canvas._view, start=bars.length-8;
      const point=(index,value)=>({index,value,x:view.xGlobal(index),y:view.y(value)});
      magnetEnabled=false;
      startTool('rectangle');placeDrawing(point(start+2,22));placeDrawing(point(start+3,20));
      const box=userObjects.at(-1);
      startTool('fib');placeDrawing(point(start,18));placeDrawing(point(start+1,26));
      const fib=userObjects.at(-1);
      fib.fibExtend='right';
      fib.fibLevels=[0,.5,1].map(value=>({value,enabled:true,color:'#2962ff'}));
      window.zoneProbe={box:box.id,fib:fib.id};
    """)
    assert set(window.evaluate_js('Object.values(zoneProbe)')) <= {
        drawing['id'] for drawing in saved['drawings']
    }

    def quick_alert(tool):
        window.evaluate_js(f"""(() => {{
          const object=userObjects.find(item=>item.id===zoneProbe[{json.dumps(tool)}]);
          selectObject(object.id,canvas._view.xGlobal(object.b.index),canvas._view.y(bars.at(-1).close));
          const button=document.querySelector('#selectedObject [data-quick-control="alert"]');
          if(!button||button.disabled)throw Error('drawing quickbar alert button missing');
          button.click();
        }})()""")

    quick_alert('box')
    submit('enter_channel', '矩形左界')
    wait_alert('矩形左界', 'enter_channel')
    window.evaluate_js("""(() => {
      const box=userObjects.find(item=>item.id===zoneProbe.box);
      const view=canvas._view, rect=canvas.getBoundingClientRect();
      canvas.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2,
        clientX:rect.left+view.xGlobal((box.a.index+box.b.index)/2),
        clientY:rect.top+view.y((box.a.value+box.b.value)/2)}));
      const item=[...document.querySelectorAll('#plotContextMenu.show button')]
        .find(button=>button.textContent==='添加跟随此绘图的收盘提醒');
      if(!item)throw Error('rectangle context alert entry missing');
      item.click();
    })()""")
    submit('exit_channel', '矩形右界')
    wait_alert('矩形右界', 'exit_channel')

    with patch('gui.chart_alerts.messagebox.showwarning') as notice:
        def verify_close(index, triggered):
            load_through(index)
            snapshot = {name: len(alert['events']) for name, alert in alerts().items()}
            clock[0] = date[index] + 'T18:59:59+08:00'
            monitor.poll()
            assert monitor.last_error is None, monitor.last_error
            assert {name: len(alert['events']) for name, alert in alerts().items()} == snapshot

            clock[0] = date[index] + 'T19:00:00+08:00'
            notice.reset_mock()
            monitor.poll()
            assert monitor.last_error is None, monitor.last_error
            updated = alerts()
            assert {name for name, alert in updated.items()
                    if len(alert['events']) > snapshot[name]} == set(triggered)
            assert notice.call_count == bool(triggered)
            for name in triggered:
                event = updated[name]['events'][-1]
                assert event['bar'] == date[index] and event['price'] == prices[index]
            monitor.poll()
            assert alerts() == updated
            assert notice.call_count == bool(triggered)

        verify_close(2, ['矩形左界'])
        verify_close(3, [])
        verify_close(4, ['矩形右界'])

        quick_alert('fib')
        submit('cross_up', '斐波那契档位', [1])
        wait_alert('斐波那契档位', 'cross_up', [1])
        verify_close(5, ['斐波那契档位'])
        wait_page("chartAlerts.find(a=>a.name==='斐波那契档位')?.events.length===1")
        edit = "openAlertEditor(chartAlerts.find(a=>a.name==='斐波那契档位').id)"
        window.evaluate_js(edit)
        assert window.evaluate_js(f"document.querySelector('#alertStatus').textContent.includes('{date[5]}')")
        submit('exit_channel', slots=[0, 2])
        wait_alert('斐波那契档位', 'exit_channel', [0, 2])
        assert len(alerts()['斐波那契档位']['events']) == 1
        verify_close(6, ['斐波那契档位'])
        wait_page("chartAlerts.find(a=>a.name==='斐波那契档位')?.events.length===2")
        window.evaluate_js(edit)
        submit('cross_down', slots=[1])
        wait_alert('斐波那契档位', 'cross_down', [1])
        assert len(alerts()['斐波那契档位']['events']) == 2

        window.evaluate_js("""(() => {
          selectObject(zoneProbe.fib,200,180);
          openObjectSettings();
          const slot=document.querySelector('[data-fib-level-enabled="1"]');
          if(!slot?.checked)throw Error('active Fibonacci slot checkbox is missing');
          slot.click();
          closeObjectSettings();
        })()""")
        wait_page("chartAlerts.find(a=>a.name==='斐波那契档位')?.enabled===false")
        paused = alerts()['斐波那契档位']
        assert '隐藏' in paused['status']
        window.evaluate_js(edit)
        assert window.evaluate_js("document.querySelector('#alertStatus').textContent.includes('已暂停')")
        window.evaluate_js('closeWorkspaceModal()')
        verify_close(7, [])
        assert alerts()['斐波那契档位'] == paused
    return {'rectangleEdges': date[2:5:2], 'fibEvents': date[5:7], 'paused': True}


def run(folder):
    import math
    import pandas as pd
    import webview
    from gui.chart_bridge import ChartBridge, workspace_boot
    from gui.chart_shell import _materialize_page
    from workbench.store import Store

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    store = Store(folder / 'isolated-store')
    dates = pd.bdate_range('2026-01-05', periods=180).strftime('%Y-%m-%d')
    values = [20 + math.sin(i / 10) + i / 100 for i in range(len(dates))]
    frame = pd.DataFrame(dict(date=dates, open=values, close=values,
        high=[v + .3 for v in values], low=[v - .3 for v in values], volume=1000))
    context = dict(code='sh.600000', name='合成标的·使用反馈验收', timeframe='daily',
        frame=frame, record=dict(source='synthetic-feedback', adjustment='qfq'))
    boot = workspace_boot(store, context)
    clock = ['2026-12-02T18:00:00+08:00']
    bridge = ChartBridge(store, boot, clock=lambda: clock[0])
    page, _ = _materialize_page(folder / 'chart.json', boot)
    window = webview.create_window('Aplus isolated feedback verification', page.as_uri(),
        js_api=bridge, hidden=False, width=1100, height=760, min_size=(200, 200))
    results, failures = {}, []

    def probe():
        try:
            assert window.events.loaded.wait(20)
            deadline = time.monotonic() + 15
            while not window.evaluate_js("typeof setChartCursor==='function'&&!!canvas._view&&typeof window.pywebview?.api?.save_state==='function'"):
                assert time.monotonic() < deadline, 'chart did not initialize'
                time.sleep(.05)
            results['workflow'] = window.evaluate_js(r"""(() => {
              const check=(v,message)=>{if(!v)throw Error(message);};
              window.feedbackErrors=[];addEventListener('error',e=>feedbackErrors.push(e.message));
              const p=(index,value)=>({index,value,x:canvas._view.xGlobal(index),y:canvas._view.y(value)});
              magnetEnabled=false;undoStack=[];indicatorUndoStack=[];
              startTool('channel');placeDrawing(p(110,20));
              check(draftAnchor&&!draftPoints.length&&!userObjects.length,'channel first point');
              const beforeRejected=undoStack.length;
              placeDrawing(p(110,22));
              check(draftAnchor.index===110&&!draftPoints.length&&!userObjects.length&&undoStack.length===beforeRejected,'same-bar channel rejected before commit');
              placeDrawing(p(140,22));
              check(draftPoints.length===2&&!userObjects.length,'channel waits for width point');
              placeDrawing(p(135,20));
              check(userObjects.length===1&&!activeDrawingTool,'third point commits once');
              const channel=userObjects[0];
              check(hitRegions.filter(r=>r.id===channel.id&&r.handle).length===6,'six channel handles');
              const initial=structuredClone(channel),g=channelGeometry(channel);
              check(moveObjectFromOriginal(channel,initial,{},p(initial.b.index,21),'channel-a')===false&&JSON.stringify(channel)===JSON.stringify(initial),'same-bar corner drag rejected');
              const collapsed=channelGeometry({...channel,b:{index:channel.a.index,value:23}});
              check(collapsed.degenerate&&collapsed.slope===0&&Number.isFinite(collapsed.delta),'collapsed projection cannot invent slope');
              const mid=(g.a.index+g.b.index)/2;
              const widthPoint=p(mid,g.at(mid)+g.delta+.5),snappedWidth=snapDrawingPoint(widthPoint);
              moveObjectFromOriginal(channel,initial,{},widthPoint,'channel-mid-1');
              check(Math.abs(channelGeometry(channel).delta-(snappedWidth.value-g.at(mid)))<1e-8,'width handle');
              const beforeCorner=structuredClone(channel),oldDelta=channelGeometry(channel).delta;
              moveObjectFromOriginal(channel,beforeCorner,{},p(115,21),'channel-a');
              check(Math.abs(channelGeometry(channel).delta-oldDelta)<1e-8,'parallel corner adjustment');
              channel.text='沿线文字验收';
              channel.textVertical='top';channel.textAlign='left';renderWorkspace('overlay');
              check(document.querySelectorAll('.chart-watermark').length===0,'no watermark');
              const r=canvas.getBoundingClientRect();
              // Synthetic DOM pointers have no OS capture. Only that platform
              // precondition is replaced; production gesture handlers run intact.
              canvas.setPointerCapture=()=>{};canvas.releasePointerCapture=()=>{};
              const fire=(type,x,y,button=0)=>canvas.dispatchEvent(new PointerEvent(type,
                {bubbles:true,clientX:r.left+x,clientY:r.top+y,button,pointerId:1}));
              const menu=()=>canvas.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2}));
              selectedId=channel.id;openObjectSettings();
              const coordinate=document.querySelector('[data-coordinate-point="a"][data-coordinate-field="index"]');
              const beforeCoordinate=JSON.stringify(channel),coordinateHistory=undoStack.length;
              coordinate.value=channel.b.index+1;coordinate.dispatchEvent(new Event('change'));
              check(JSON.stringify(channel)===beforeCoordinate&&undoStack.length===coordinateHistory,'same-bar coordinate edit rejected');
              check(Number(coordinate.value)===channel.a.index+1,'rejected coordinate is restored');
              closeObjectSettings();
              for(const phase of [0,1,2]){
                const count=userObjects.length,hist=undoStack.length;
                startTool('channel');
                if(phase>0)placeDrawing(p(90,21));
                if(phase>1)placeDrawing(p(120,22));
                fire('pointerdown',150,200,2);fire('pointerup',150,200,2);menu();
                check(!activeDrawingTool&&!draftAnchor&&!draftPoints.length,'right cancel phase '+phase);
                check(cursorMode==='arrow'&&userObjects.length===count&&undoStack.length===hist,'cancel is not a drawing/edit');
              }
              const count=userObjects.length,hist=undoStack.length;
              startTool('ruler');
              fire('pointerdown',200,250);fire('pointermove',360,340);fire('pointerup',360,340);
              check(rulerMeasurement&&!activeDrawingTool,'ruler finishes as temporary measurement');
              check(!document.querySelector('#selectedObject').classList.contains('visible'),'ruler has no settings toolbar');
              check(userObjects.length===count&&undoStack.length===hist,'ruler never enters history or objects');
              menu();check(!rulerMeasurement,'right button clears measurement');
              startTool('ruler');fire('pointerdown',210,250);fire('pointerup',210,250);
              check(!rulerMeasurement,'zero-distance ruler disappears');
              startTool('ruler');fire('pointerdown',210,250);fire('pointermove',350,340);fire('pointerup',350,340);
              switchProductionTimeframe('weekly');check(!rulerMeasurement,'timeframe switch clears ruler through existing gesture cancellation');
              switchProductionTimeframe('daily');
              startTool('ruler');fire('pointerdown',210,250);fire('pointermove',350,340);fire('pointerup',350,340);
              document.querySelector('#favoriteTools').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0}));
              check(!rulerMeasurement,'outside click clears measurement');
              for(const mode of ['dot','arrow','highlight','eraser']){
                startTool('cursor-'+mode);check(cursorMode===mode&&canvas.dataset.cursor===mode,'cursor '+mode);
                if(mode==='eraser')check(indicatorSettings.cursor_mode==='highlight','eraser is not persisted');
              }
              menu();check(cursorMode==='arrow'&&indicatorSettings.cursor_mode==='arrow','right click disarms eraser');
              for(const mode of ['cross','dot','arrow','highlight']){
                setChartCursor(mode);startTool('trend');
                placeDrawing(p(80,21));placeDrawing(p(100,20));
                check(cursorMode===mode&&indicatorSettings.cursor_mode===mode,'normal completion preserves '+mode);
                // Remove only this isolated fixture while preserving normal history behavior.
                userObjects.pop();selectedId=null;renderWorkspace('overlay');
              }
              setChartCursor('dot');startTool('trend');
              document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
              check(cursorMode==='arrow'&&indicatorSettings.cursor_mode==='arrow','Escape explicitly cancels to arrow');
              startTool('cross',document.querySelector('[data-tool="cross"]'));
              check(cursorMode==='cross'&&indicatorSettings.cursor_mode==='cross','explicit crosshair selection is persisted');
              selectedId=channel.id;openObjectSettings();
              const modal=document.querySelector('#objectModal');
              modal.style.position='fixed';modal.style.left='5000px';modal.style.top='5000px';fitWorkspaceModal(modal);
              const bounds=modal.getBoundingClientRect();
              check(bounds.right<=innerWidth&&bounds.bottom<=innerHeight,'modal remains reachable');
              closeObjectSettings();
              startTool('trend');placeDrawing(p(80,21));placeDrawing(p(100,20));
              const trend=userObjects.at(-1),hint=document.querySelector('#drawingTextHint');
              const at=p(90,20.5);updateDrawingTextHint(at);
              check(!hint.hidden&&hint.dataset.objectId===trend.id,'text hint appears');
              canvas.dispatchEvent(new MouseEvent('mouseleave',{relatedTarget:hint}));
              check(!hint.hidden,'canvas to sibling hint keeps it clickable');
              hint.click();check(document.querySelector('#drawingTextSettings textarea')===document.activeElement,'text hint opens and focuses text input');
              closeObjectSettings();
              openObjectSettings();
              check(document.querySelector('.line-setting-row [data-setting="startStyle"]'),'inline start control');
              check(document.querySelector('.line-setting-row [data-setting="endStyle"]'),'inline end control');
              closeObjectSettings();
              check(commitQuickDrawingStyle(trend,'lineColor','#ff9800'),'quick color commit');
              check(commitQuickDrawingStyle(trend,'width',4),'quick width commit');
              openObjectSettings();
              const end=document.querySelector('.line-setting-row [data-setting="endStyle"]');
              end.value='arrow';end.dispatchEvent(new Event('change'));
              document.querySelector('#confirmObjectSettings').click();
              startTool('trend');placeDrawing(p(84,21));placeDrawing(p(104,20));
              const next=userObjects.at(-1);
              check(next.color==='#ff9800'&&next.width===4&&next.endStyle==='arrow','next trend uses committed style');
              check(next.a.index===84&&!next.text,'new trend keeps its own anchors and text');
              openObjectSettings();
              const canceled=document.querySelector('.line-setting-row [data-setting="endStyle"]');
              canceled.value='none';canceled.dispatchEvent(new Event('change'));
              document.querySelector('#cancelObjectSettings').click();
              check(window.AplusDrawingStyles.forTool('trend').endStyle==='arrow','cancel cannot teach the default');
              check(!Object.keys(window.AplusDrawingStyles.forTool('ray')).length,'styles stay per tool');
              deleteSelectedDrawing();
              return {channelStages:3,channelHandles:6,rejectSameBar:true,textHintBoundary:true,rightCancelPhases:3,temporaryRuler:true,
                cursorModes:5,endpointLayout:true,modalBounds:true,styleMemory:true,objects:userObjects.length};
            })()""")
            identity = boot['identity']
            saved = save_and_read_document(window, store, identity)
            assert len(saved['drawings']) == 2
            assert all(d['kind'] != 'ruler' for d in saved['drawings'])
            reopened = workspace_boot(store, context)
            assert reopened['drawings'][0]['text'] == '沿线文字验收'
            assert reopened['drawingStyles']['trend'] == {'color': '#ff9800', 'width': 4, 'endStyle': 'arrow'}
            assert reopened['state']['indicators']['cursor_mode'] == 'cross'
            results['reopened'] = True
            assert window.evaluate_js('feedbackErrors') == []
            # Save through the real bridge, then rebuild and reload the production
            # page. Eraser must not leak into the boot whitelist or startup mode.
            for mode in ('cross', 'dot', 'arrow', 'highlight'):
                saved = save_and_read_document(window, store, identity,
                    f"setChartCursor('{mode}');setChartCursor('eraser');")
                assert saved['settings']['web_state']['indicators']['cursor_mode'] == mode
                reopened = workspace_boot(store, context)
                assert reopened['state']['indicators']['cursor_mode'] == mode
                fresh, _ = _materialize_page(folder / f'reload-{mode}' / 'chart.json', reopened)
                html = fresh.read_text(encoding='utf-8').replace('<body', f'<body data-feedback-reload="{mode}"', 1)
                html = html.replace('<head>', "<head><script>window.feedbackErrors=[];addEventListener('error',e=>feedbackErrors.push(e.message));</script>", 1)
                fresh.write_text(html, encoding='utf-8')
                window.load_url(fresh.as_uri())
                deadline = time.monotonic() + 10
                while not window.evaluate_js(
                    f"document.body?.dataset.feedbackReload==='{mode}'&&typeof canvas!=='undefined'"
                    f"&&!!canvas._view&&canvas.dataset.cursor==='{mode}'"
                    "&&typeof window.pywebview?.api?.save_state==='function'"
                ):
                    assert time.monotonic() < deadline, f'{mode} startup did not restore'
                    time.sleep(.05)
                assert window.evaluate_js('feedbackErrors') == []
                assert window.evaluate_js("window.AplusDrawingStyles.forTool('trend').width") == 4
            results['cursorReopened'] = ['cross', 'dot', 'arrow', 'highlight']
            results['zoneAlerts'] = verify_zone_alerts(window, store, boot, frame, clock)
            for width, height in ((480, 360), (800, 520)):
                previous = window.evaluate_js('innerWidth')
                window.resize(width, height)
                deadline = time.monotonic() + 5
                while window.evaluate_js('innerWidth') == previous:
                    assert time.monotonic() < deadline, (
                        'native window did not resize', width, previous,
                        window.evaluate_js('({width:innerWidth,height:innerHeight,ratio:devicePixelRatio})'),
                        window.width, window.height)
                    time.sleep(.05)
                results[f'width-{width}'] = window.evaluate_js("""(() => {
                  renderWorkspace();const r=wrap.getBoundingClientRect();
                  if(Math.abs(canvas.width-r.width*devicePixelRatio)>2)throw Error('canvas width');
                  if(Math.abs(canvas.height-r.height*devicePixelRatio)>2)throw Error('canvas height');
                  if(!canvas._view||canvas._view.plotHeight<=0)throw Error('missing plot');
                  return {width:r.width,height:r.height,backing:canvas.width};
                })()""")
            assert window.evaluate_js('feedbackErrors') == []
            assert store.rows('SELECT * FROM observations') == []
            assert store.rows('SELECT * FROM plans') == []
            results['ok'] = True
        except BaseException as exc:
            import traceback
            failures.append(traceback.format_exc())
        finally:
            (folder / 'result.json').write_text(json.dumps(dict(results, failures=failures),
                ensure_ascii=False, indent=2), encoding='utf-8')
            window.destroy()

    webview.start(probe, gui='edgechromium', debug=False, private_mode=True,
        storage_path=str(folder / 'webview'))
    if failures:
        raise AssertionError('; '.join(failures))


if __name__ == '__main__':
    run(sys.argv[1])
