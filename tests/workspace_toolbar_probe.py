"""Actual Tk + isolated child WebViews; test-only inspection, no production hooks."""
import csv
import json
import math
from pathlib import Path
import sys
import threading
import time
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


INSPECT="""(() => ({tool:activeDrawingTool||'cross',count:userObjects.length,
 types:userObjects.map(o=>o.type),identity:chartBoot.identity,
 colors:userObjects.map(o=>drawingQuickbar.value(o,drawingQuickbar.controls(o).find(k=>k.endsWith('Color')))),
 top:getComputedStyle(document.querySelector('.topbar')).display,
 left:getComputedStyle(document.querySelector('.leftbar')).display,
 favorites:getComputedStyle(document.querySelector('#favoriteTools')).display,
 selected:getComputedStyle(document.querySelector('#selectedObject')).display,
 reference:document.querySelector('#referenceQuote').textContent,
 bidAsk:getComputedStyle(document.querySelector('.quote-buttons')).display,
 iconPicker:document.querySelector('#modalBackdrop').classList.contains('show') &&
   document.querySelector('#chartControlModal').classList.contains('show') &&
   document.querySelector('#chartControlTitle').textContent==='选择图标',
 settingsOpen:Boolean(document.querySelector('#workspaceChartSettings[open]')),
 chartWidth:canvas._view.width,
 horizontalGrid:indicatorSettings.horizontal_grid,
 state:window.aplusWorkspaceState()}))()"""


def capture_own_client(root, path):
    """Screen capture is only safe when the entire sample is our test window."""
    import ctypes
    from ctypes import wintypes
    from PIL import ImageGrab
    user=ctypes.WinDLL('user32')
    user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
    user.GetAncestor.restype=wintypes.HWND
    user.WindowFromPoint.argtypes=[wintypes.POINT]
    user.WindowFromPoint.restype=wintypes.HWND
    user.GetForegroundWindow.restype=wintypes.HWND
    hwnd=user.GetAncestor(root.winfo_id(),2)
    root.attributes('-topmost',True);root.lift();root.focus_force();root.update()
    x,y=root.winfo_rootx(),root.winfo_rooty()
    width,height=root.winfo_width(),root.winfo_height()
    samples=[(x+a,y+b) for a in (4,width//2,width-4) for b in (4,height//2,height-4)]
    if user.GetForegroundWindow()!=hwnd or any(
        user.GetAncestor(user.WindowFromPoint(wintypes.POINT(*point)),2)!=hwnd for point in samples):
        return False
    image=ImageGrab.grab(bbox=(x,y,x+width,y+height),all_screens=True)
    if user.GetForegroundWindow()!=hwnd:return False
    image.save(path)
    return True


def child(session):
    from gui import chart_embed, chart_shell, chart_snapshot
    chart_snapshot.copy_snapshot_link = lambda uri, _owner: {'ok':uri.startswith('file:')}
    chart_snapshot.open_snapshot_in_browser = lambda uri: uri.startswith('file:')
    original=chart_embed.run_embedded_transport
    session=Path(session)

    def transport(window,bridge,*args,**kwargs):
        original_dialog = window.create_file_dialog

        def test_file_dialog(*values, **options):
            if options.get('file_types') == ('CSV 数据 (*.csv)',):
                return [str(session.with_suffix('.export.csv'))]
            return original_dialog(*values, **options)

        window.create_file_dialog = test_file_dialog
        stop=threading.Event()
        def inspect():
            last=None
            while not stop.wait(.05):
                request=chart_embed.read_notification(session.with_suffix('.probe-input.json'))
                if not request or request.get('id')==last or request.get('token')!=bridge.active_token:continue
                last=request['id']
                try:
                    operation=request['op']
                    if operation=='place':
                        kind=request['tool']
                        color=request['color']
                        assert color in ('#cc33aa','#236cb2','#13865a','#a65b26')
                        assert kind in ('fib','long','short','trend','ray','up','down','rectangle','channel','arrow','path')
                        expression="""(() => {
                          const kind=KIND;
                          if(activeDrawingTool!==kind)throw Error('wrong active native tool '+activeDrawingTool);
                          const at=Math.max(0,bars.length-40),price=bars[at].close;
                          placeDrawing({index:at,value:price,x:100,y:150});
                          if(kind==='path'){placeDrawing({index:at+5,value:price+.2,x:160,y:140});finishPath();}
                          else if(!['long','short','ray','up','down'].includes(kind)){
                            placeDrawing({index:at+12,value:price+.2,x:240,y:130});
                            if(kind==='channel')placeDrawing({index:at+6,value:price+.35,x:180,y:110});
                          }
                          const obj=userObjects.at(-1);
                          if(obj?.type!==kind)throw Error('tool did not create expected object');
                          selectedId=obj.id;renderWorkspace();
                          const control=drawingQuickbar.controls(obj).find(k=>k.endsWith('Color'));
                          const color=PROBE_COLOR;
                          if(drawingQuickbar.value(obj,control)===color)throw Error('probe color already present');
                          if(!commitQuickDrawingStyle(obj,control,color))throw Error('quick property edit refused');
                          return true;
                        })()""".replace('KIND',json.dumps(kind)).replace('PROBE_COLOR',json.dumps(color))
                        assert window.evaluate_js(expression)
                        window.evaluate_js('window.toolbarSaved=false;savePrototypeState(true).then(()=>window.toolbarSaved=!bridgeSaveFailed);')
                        deadline=time.monotonic()+12
                        while not window.evaluate_js('window.toolbarSaved'):
                            assert time.monotonic()<deadline,'drawing save timed out'
                            time.sleep(.05)
                    elif operation=='export-studies':
                        window.evaluate_js("setTechnicalStudy('atr',{enabled:true,length:2})")
                    elif operation=='export-replay':
                        window.evaluate_js('enterReplay(2)')
                    elif operation=='leave-export-replay':
                        window.evaluate_js('leaveReplay(false)')
                    elif operation=='select':
                        window.evaluate_js('selectedId=userObjects.at(-1)?.id;renderWorkspace();')
                    elif operation=='place-icon':
                        assert window.evaluate_js("""(() => {
                          const star=[...document.querySelectorAll('#chartControlBody button')].find(button=>button.textContent==='★');
                          if (!star || !star.getClientRects().length) return false;
                          star.click();
                          if (activeDrawingTool!=='text') return false;
                          const index=bars.length-40;
                          placeDrawing({index,value:bars[index].close,x:100,y:150});
                          const object=userObjects.at(-1);
                          return object?.type==='text' && object.text==='★';
                        })()""")
                    elif operation=='key':
                        key = json.dumps(request['key'])
                        window.evaluate_js(
                            f"canvas.dispatchEvent(new KeyboardEvent('keydown',{{key:{key},bubbles:true,cancelable:true}}));"
                        )
                    elif operation=='technical-studies':
                        result=window.evaluate_js("""(() => {
                          const originalVolume=indicatorSettings.volume;
                          try {
                            for (const [name,key,value] of [
                              ['RSI 相对强弱','length','9'],['MACD','fast','10'],
                              ['ATR 平均真实波幅','method','wma'],['随机指标 %K / %D','smooth','2'],
                              ['CCI 商品通道指数','length','3']
                            ]) {
                              document.querySelector('[title="技术指标"]').click();
                              const button=[...document.querySelectorAll('#chartControlBody button')]
                                .find(item=>item.textContent===name);
                              if (!button) return 'indicator menu: '+name;
                              button.click();
                              const form=document.querySelector('#chartControlBody form');
                              form.elements.namedItem(key).value=value;
                              if (name.startsWith('RSI')) {
                                form.elements.namedItem('timeframe').value='weekly';
                                form.elements.namedItem('waitClose').checked=true;
                              }
                              form.requestSubmit();
                            }
                            indicatorSettings.volume=true;
                            renderWorkspace();
                            let view=canvas._view;
                            if (view.technicalPanes?.map(pane=>pane.id).join(',')!=='rsi,macd,atr,cci,stochastic'
                                || view.technicalPanes.at(-1).bottom!==view.volumePane.top) return 'pane stack';
                            const rsi=view.technicalPanes[0];
                            const rsiValues=rsi.plots[0].values;
                            // The daily fixture ends on Wednesday, November 4.
                            const index=bars.length-3;
                            const previous=rsiValues[index-1];
                            if (rsi.period!=='周线' || index<view.begin || !Number.isFinite(previous)
                                || rsiValues.slice(index).some(value=>value!==previous))
                              return 'weekly confirmed value not carried forward';
                            const x=view.xGlobal(index), y=rsi.top+4;
                            updateCrosshair({x,y,index,value:view.priceAtY(y)});
                            if (document.querySelector('#crossPrice').textContent!==aplusTechnicalPanes.primary(rsi,index)
                                || aplusTechnicalPanes.primary(rsi,index)==='—') return 'study crosshair';
                            if (document.querySelector('.object-tree').querySelectorAll('[data-technical-study]').length!==5)
                              return 'study object tree';
                            const rect=canvas.getBoundingClientRect();
                            canvas.dispatchEvent(new MouseEvent('contextmenu',{clientX:rect.left+x,clientY:rect.top+y,
                              button:2,bubbles:true,cancelable:true}));
                            const menu=[...document.querySelectorAll('#plotContextMenu.show button')];
                            const remove=menu.find(button=>button.textContent==='移除指标');
                            const dataWindow=menu.find(button=>button.textContent==='打开数据窗口');
                            if (!remove || !dataWindow || menu.some(button=>button.textContent.includes('价格提醒')))
                              return 'study context menu';
                            dataWindow.click();
                            const readouts=aplusTechnicalPanes.readouts();
                            const rows=Object.fromEntries([...document.querySelectorAll('#chartDataValues>div')]
                              .map(row=>[row.firstElementChild.textContent,row.lastElementChild.textContent]));
                            const exported=collectChartData();
                            if (readouts.length!==8 || readouts.some(({label,values})=>
                              rows[label] !== (Number.isFinite(values[index]) ? String(values[index]) : '—')
                              || exported.indicators.indexOf(label)<0
                              || exported.rows[index][10+exported.indicators.indexOf(label)] !== (values[index] ?? null)))
                              return 'indicator readout and CSV diverged';
                            document.querySelector('#closeChartDataWindow').click();
                            remove.click();
                            if (canvas._view.technicalPanes.length!==4) return 'remove';
                            document.querySelector('#undoAction').click();
                            if (canvas._view.technicalPanes.length!==5) return 'undo';
                            if (!switchProductionTimeframe('weekly',false) || canvas._view.technicalPanes.length!==5 ||
                                !switchProductionTimeframe('daily',false)) return 'timeframe';
                            enterReplay(35);
                            view=canvas._view;
                            if (!replayActive || replayIndex!==35 ||
                                !view.technicalPanes.every(pane=>pane.plots.every(plot=>plot.values.length===36)))
                              return 'replay prefix';
                            const replayCsv=collectChartData();
                            if (replayCsv.rows.length!==36 || !aplusTechnicalPanes.readouts().every(plot=>plot.values.length===36))
                              return 'CSV replay prefix';
                            if (cleanSnapshotCanvas().width!==canvas.width) return 'snapshot';
                            return true;
                          } catch (error) {
                            return String(error)+' '+error.stack;
                          } finally {
                            if (replayActive) leaveReplay(false);
                            indicatorSettings.volume=originalVolume;
                            renderWorkspace();
                            savePrototypeState();
                          }
                        })()""")
                        assert result is True,result
                        catalog_path=Path(__file__).with_name('technical_catalog_workflow.js')
                        assert window.evaluate_js(catalog_path.read_text(encoding='utf-8')) is True
                        window.evaluate_js("""window.studyTemplateResult=null;
                          (async () => {
                            await openIndicatorTemplates();
                            document.querySelector('#indicatorTemplateName').value='合成副图组合';
                            await document.querySelector('#saveIndicatorTemplate').onclick();
                            indicatorSettings.technical_studies=null;
                            renderWorkspace();
                            const row=[...document.querySelectorAll('#indicatorTemplateList button')]
                              .find(button=>button.textContent==='合成副图组合');
                            if (!row) return document.querySelector('#indicatorTemplateStatus').textContent;
                            row.click();
                            const config=indicatorSettings.technical_studies?.rsi;
                            return config?.timeframe==='weekly' && config?.waitClose===true &&
                              config?.length===9 && indicatorSettings.technical_studies?.cci?.length===3 &&
                              canvas._view.technicalPanes.length===5;
                          })().then(value=>window.studyTemplateResult=value,error=>window.studyTemplateResult=String(error));""")
                        deadline=time.monotonic()+15
                        while (template := window.evaluate_js('window.studyTemplateResult')) is None:
                            assert time.monotonic()<deadline,'indicator template save timed out'
                            time.sleep(.05)
                        assert template is True,template
                        # Applying the template updates the canvas immediately, but the
                        # Store can still be draining earlier intermediate snapshots.
                        window.evaluate_js('''window.studySaveResult=null;
                            savePrototypeState(true).then(() => {
                              window.studySaveResult=bridgeSaveFailed
                                ? document.querySelector('.save-state').textContent : true;
                            });''')
                        deadline=time.monotonic()+15
                        while (study_save := window.evaluate_js('window.studySaveResult')) is None:
                            assert time.monotonic()<deadline,'indicator template state save timed out'
                            time.sleep(.05)
                        assert study_save is True,study_save
                    elif operation=='study-alert':
                        window.evaluate_js("""window.studyAlertResult=null;
                          (async () => {
                            const view=canvas._view;
                            const pane=view.technicalPanes.find(item=>item.id==='macd');
                            const rect=canvas.getBoundingClientRect();
                            canvas.dispatchEvent(new MouseEvent('contextmenu',{
                              clientX:rect.left+view.xGlobal(view.end-1),clientY:rect.top+pane.top+5,
                              button:2,bubbles:true,cancelable:true
                            }));
                            const item=[...document.querySelectorAll('#plotContextMenu button')]
                              .find(button=>button.textContent==='添加指标提醒');
                            if (!item) return 'no study alert action';
                            item.click();
                            const target=document.querySelector('#alertTarget');
                            const plot=document.querySelector('#alertStudyPlot');
                            const price=document.querySelector('#alertPrice');
                            if (target.value!=='technical' || document.querySelector('#alertStudyKind').value!=='macd'
                                || document.querySelector('#alertTimeframe').value!=='daily' || price.value!=='0')
                              return 'study defaults';
                            plot.value='histogram';
                            price.value='-.1';
                            document.querySelector('#createAlert').click();
                            await bridgeSaveChain;
                            const alert=chartAlerts.find(item=>item.target==='technical');
                            if (!alert || alert.study.plot!=='histogram' || alert.value!==-.1 ||
                                alert.study.settings.fast!==10 || alert.events.length) return 'study alert save';
                            setTechnicalStudy('macd',{fast:8});
                            window.openAlertEditor(alert.id);
                            if (!plot.disabled || !document.querySelector('#alertTimeframe').disabled ||
                                !document.querySelector('#alertStudySettings').textContent.includes('快线周期 10'))
                              return 'snapshot edit form';
                            price.value='0';
                            document.querySelector('#createAlert').click();
                            await bridgeSaveChain;
                            const edited=chartAlerts.find(item=>item.id===alert.id);
                            if (edited.value!==0 || edited.study.settings.fast!==10) return 'edit mutated snapshot';
                            await window.writeAlertChange('delete_alert',alert.id);
                            setTechnicalStudy('rsi',{divergence:true,pivotLeft:2,pivotRight:3});
                            window.openAlertEditor(null,null,'rsi');
                            plot.value='divergence';
                            plot.dispatchEvent(new Event('change'));
                            const condition=document.querySelector('#alertCondition');
                            if (!document.querySelector('#alertValueField').hidden ||
                                condition.value!=='rsi_bullish_divergence') return 'divergence alert form';
                            condition.value='rsi_bearish_divergence';
                            document.querySelector('#createAlert').click();
                            await bridgeSaveChain;
                            const divergence=chartAlerts.find(item=>item.study?.plot==='divergence');
                            if (!divergence || divergence.condition!=='rsi_bearish_divergence' ||
                                divergence.study.settings.pivotRight!==3 || divergence.events.length)
                              return 'divergence alert save';
                            setTechnicalStudy('rsi',{divergence:false});
                            window.openAlertEditor(divergence.id);
                            if (plot.value!=='divergence' || !plot.disabled || !document.querySelector('#alertValueField').hidden)
                              return 'saved divergence settings';
                            closeWorkspaceModal();
                            await window.writeAlertChange('delete_alert',divergence.id);
                            return true;
                          })().then(value=>window.studyAlertResult=value,error=>window.studyAlertResult=String(error));""")
                        deadline=time.monotonic()+20
                        while (study_alert := window.evaluate_js('window.studyAlertResult')) is None:
                            assert time.monotonic()<deadline,'study alert edit timed out'
                            time.sleep(.05)
                        assert study_alert is True,study_alert
                    elif operation=='clear-technical-studies':
                        window.evaluate_js("indicatorSettings.technical_studies=null;renderWorkspace();savePrototypeState();")
                    elif operation=='toggle-grid':
                        assert window.evaluate_js("""(() => {
                          const dialog=document.querySelector('#workspaceChartSettings[open]');
                          dialog.querySelector('[data-grid="horizontal_grid"]').click();
                          dialog.close();
                          return indicatorSettings.horizontal_grid===false;
                        })()""")
                    elif operation=='data-window':
                        result = window.evaluate_js("""(() => {
                          function pointerSample(EventType, type, fraction, options = {}) {
                            const view = canvas._view, rect = canvas.getBoundingClientRect();
                            const first = view.xGlobal(view.begin), last = view.xGlobal(view.end - 1);
                            const event = new EventType(type, {
                              clientX:Math.round(rect.left + first + fraction * (last - first)),
                              clientY:Math.round(rect.top + view.top + view.plotHeight / 2),
                              bubbles:true, ...options
                            });
                            // Compact panes can draw several candles in one CSS pixel.
                            // The expected candle is the nearest painted center to the
                            // event's actual coordinate, not a chosen fractional center.
                            const distance = index => Math.abs(event.clientX - rect.left - view.xGlobal(index));
                            let index = view.begin;
                            for (let current = view.begin + 1; current < view.end; current++) {
                              if (distance(current) <= distance(index)) index = current;
                            }
                            return {event,index};
                          }

                          const saveQueue = bridgeSaveChain;
                          const view = canvas._view;
                          const opening = pointerSample(MouseEvent, 'contextmenu', .3, {button:2,cancelable:true});
                          const index = opening.index;
                          canvas.dispatchEvent(opening.event);
                          const option = [...document.querySelectorAll('#plotContextMenu.show button')]
                            .find(button => button.textContent === '打开数据窗口');
                          if (!option) return {step:'context menu', width:view.width,
                            x:opening.event.clientX, y:opening.event.clientY};
                          option.click();
                          const panel = document.querySelector('#chartDataWindow');
                          const stamp = document.querySelector('#chartDataSelection');
                          const fields = () => Object.fromEntries([...panel.querySelectorAll('dl>div')]
                            .map(line => [line.firstElementChild.textContent, line.lastElementChild.textContent]));
                          const matches = index => stamp.textContent.includes(bars[index].date) &&
                            fields().收盘 === chartPrice(bars[index].close) && fields().成交量 === '1,000';
                          if (!panel.offsetWidth || !matches(index))
                            return {step:'opening readout', candleWidth:view.candleWidth, chartWidth:view.width,
                              expected:bars[index].date, stamp:stamp.textContent, fields:fields()};
                          renderWorkspace();
                          const resized = canvas._view;
                          const hover = pointerSample(PointerEvent, 'pointermove', .65);
                          canvas.dispatchEvent(hover.event);
                          if (hover.index === index || !matches(hover.index))
                            return {step:'hover readout', candleWidth:resized.candleWidth, chartWidth:resized.width,
                              expected:bars[hover.index].date, stamp:stamp.textContent, fields:fields(),
                              point:eventPoint(hover.event), view:{left:resized.left,right:resized.right,
                                height:resized.height,top:resized.top,bottom:resized.bottom,plotHeight:resized.plotHeight}};
                          canvas.dispatchEvent(new MouseEvent('mouseleave'));
                          if (!stamp.textContent.includes(bars[replayIndex].date))
                            return {step:'leave readout', expected:bars[replayIndex].date, stamp:stamp.textContent};
                          document.querySelector('#closeChartDataWindow').click();
                          return panel.hidden && bridgeSaveChain === saveQueue
                            ? true : {step:'closing panel', hidden:panel.hidden, queued:bridgeSaveChain !== saveQueue};
                        })()""")
                        assert result is True,result
                    elif operation=='floating-data-window':
                        enabled = 'true' if request['enabled'] else 'false'
                        expression = """window.floatingProbe=null;
                          (async () => {
                            const popup=document.querySelector('#floatingChartData');
                            const panel=document.querySelector('#chartDataWindow');
                            const originalCapture=canvas.setPointerCapture;
                            const pause=()=>new Promise(resolve=>setTimeout(resolve,430));
                            const view=canvas._view, rect=canvas.getBoundingClientRect();
                            const rows=view.rows.map((_,i)=>Math.round(rect.left+view.xGlobal(view.begin+i)));
                            const heights=[.1,.2,.35,.5,.65,.8,.9].map(fraction=>
                              Math.round(rect.top+view.top+view.plotHeight*fraction));
                            const sample=heights.flatMap(y=>rows.map(x=>({x,y}))).find(({x,y})=>
                              x-rect.left>=view.left && x-rect.left<=view.width-view.right-10 &&
                              !hitRegion(x-rect.left,y-rect.top));
                            if(!sample) return {step:'empty plot point',width:view.width,left:view.left,right:view.right,
                              top:view.top,height:view.plotHeight,rows:rows.length,span:[rows[0],rows.at(-1)]};
                            const {x,y}=sample;
                            const send=(type,delta=0)=>canvas.dispatchEvent(new PointerEvent(type,{
                              button:0,pointerId:12,pointerType:'mouse',
                              clientX:x+delta,clientY:y,
                              bubbles:true
                            }));
                            canvas.setPointerCapture=()=>{};
                            try {
                              const saveQueue=bridgeSaveChain;
                              send('pointerdown');send('pointerup');await pause();
                              if(!popup.hidden) return 'short click opened tooltip';
                              send('pointerdown');
                              if(!popup.hidden) return 'tooltip opened immediately';
                              await pause();
                              if(popup.hidden===ENABLED) return 'hold preference';
                              if(ENABLED) {
                                const point=eventPoint({clientX:x,clientY:y});
                                const index=Math.round(point.index);
                                if(!popup.querySelector('p').textContent.includes(bars[index].date)) return 'hover date';
                                const fields=Object.fromEntries([...popup.querySelectorAll('dl>div')]
                                  .map(line=>[line.firstElementChild.textContent,line.lastElementChild.textContent]));
                                if(fields.收盘!==chartPrice(bars[index].close)) return 'hold close';
                                const bounds=popup.getBoundingClientRect();
                                if(bounds.left<rect.left || bounds.right>rect.right || bounds.bottom>rect.bottom)
                                  return 'floating window clipped';
                              }
                              send('pointerup');
                              if(!popup.hidden) return 'release leaves tooltip visible';
                              send('pointerdown');send('pointermove',12);send('pointercancel',12);
                              await pause();
                              if(!popup.hidden || !panel.hidden || bridgeSaveChain!==saveQueue)
                                return 'pan, panel or save side effect';
                              return true;
                            } finally { canvas.setPointerCapture=originalCapture; }
                          })().then(value=>window.floatingProbe=value,error=>window.floatingProbe=String(error));"""
                        window.evaluate_js(expression.replace('ENABLED',enabled))
                        deadline=time.monotonic()+8
                        while (result := window.evaluate_js('window.floatingProbe')) is None:
                            assert time.monotonic()<deadline,'floating data window probe timed out'
                            time.sleep(.05)
                        assert result is True,result
                    elif operation=='relative-price-axis':
                        assert window.evaluate_js("""(() => {
                          function selectMode(label) {
                            const view=canvas._view, rect=canvas.getBoundingClientRect();
                            canvas.dispatchEvent(new MouseEvent('contextmenu',{
                              clientX:rect.left+view.width-view.right/2,
                              clientY:rect.top+view.top+view.plotHeight/2,
                              bubbles:true,cancelable:true,button:2
                            }));
                            const menu=document.querySelector('#plotContextMenu.show');
                            const item=[...(menu?.querySelectorAll('button') || [])].find(button=>button.textContent===label);
                            if (!item) throw Error('Missing price axis menu option '+label);
                            item.click();
                            const activeView=canvas._view;
                            const price=activeView.rows[0].close;
                            if(Math.abs(activeView.priceAtY(activeView.y(price))-price)>1e-8) return null;
                            return activeView.axisPrice(price);
                          }
                          const actual=selectMode('百分比');
                          const normalized=selectMode('100 基准');
                          selectMode('线性价格轴');
                          return actual==='0.00%' && normalized==='100.00' && indicatorSettings.price_scale==='linear';
                        })()""")
                    elif operation=='session-studies':
                        result=window.evaluate_js("""(() => {
                          const ctx=baseCanvas.getContext('2d'), drawText=ctx.fillText;
                          const original={series:chartBoot.series,history:chartBoot.minuteHistory,
                            live:chartBoot.live,options:indicatorSettings.session_profile,margin:RIGHT_MARGIN_BARS};
                          const texts=[];
                          ctx.fillText=function(text,...args){texts.push(String(text));return drawText.call(this,text,...args);};
                          try {
                            const m1=Array.from({length:30},(_,i)=>{
                              const time=String(i<29?9:10).padStart(2,'0')+':'+String((31+i)%60).padStart(2,'0');
                              const open=10+(i%3)*.1,close=open+(i%2 ? .12 : -.08);
                              return {date:'2026-10-12 '+time,open,close,high:Math.max(open,close),low:Math.min(open,close),volume:100+i};
                            });
                            const m5=Array.from({length:6},(_,i)=>{
                              const group=m1.slice(i*5,i*5+5);
                              return {date:group.at(-1).date,open:group[0].open,close:group.at(-1).close,
                                low:Math.min(...group.map(row=>row.low)), high:Math.max(...group.map(row=>row.high)),
                                volume:group.reduce((sum,row)=>sum+row.volume,0)};
                            });
                            chartBoot.series={...original.series,m1,m5};
                            chartBoot.minuteHistory={};
                            chartBoot.live={source:'腾讯分钟行情',stale:true};
                            if (!switchProductionTimeframe('m5',false)) return 'minute switch failed';
                            RIGHT_MARGIN_BARS=2;
                            document.querySelector('[title="技术指标"]').click();
                            const item=[...document.querySelectorAll('#chartControlBody button')]
                              .find(button=>button.textContent==='会话成交量分布与 TPO');
                            if (!item) return 'study settings menu entry missing';
                            item.click();
                            const form=document.querySelector('#chartControlBody form');
                            form.elements.volume.checked=true;
                            form.elements.tpo.checked=true;
                            form.elements.bins.value='8';
                            form.requestSubmit();
                            renderWorkspace();
                            if (!texts.some(text=>text.includes('会话量分布 / TPO / 成交量足迹') && text.includes('1分行情估算')) ||
                                !texts.some(text=>text==='A') || !texts.some(text=>text.startsWith('Δ '))) {
                              return {stage:'initial studies',texts:texts.slice(-80),options:indicatorSettings.session_profile};
                            }
                            texts.length=0;
                            enterReplay(1);
                            if (!replayActive || replayIndex!==1 ||
                                texts.filter(text=>text.startsWith('Δ ')).length!==2) {
                              return {stage:'replay',index:replayIndex,texts:texts.slice(-30)};
                            }
                            leaveReplay(false);
                            chartBoot.series.m1=[];
                            texts.length=0;
                            renderWorkspace();
                            if (texts.some(text=>text.includes('足迹缺少可核对的低周期数据'))
                                && !texts.some(text=>text.startsWith('Δ '))) return true;
                            return {stage:'unverified bars',texts:texts.slice(-30)};
                          } catch(error) {
                            return {stage:'browser error',message:String(error),stack:error.stack};
                          } finally {
                            ctx.fillText=drawText;
                            if (replayActive) leaveReplay(false);
                            chartBoot.series=original.series;
                            chartBoot.minuteHistory=original.history;
                            chartBoot.live=original.live;
                            indicatorSettings.session_profile=original.options;
                            RIGHT_MARGIN_BARS=original.margin;
                            switchProductionTimeframe('daily',false);
                          }
                        })()""")
                        assert result is True,result
                        assert window.evaluate_js((ROOT/'tests/footprint_stack_workspace.js').read_text(encoding='utf-8')) is True
                    elif operation=='normalize-shared-comparison':
                        assert window.evaluate_js("""(() => {
                          const check=(value,message)=>{if(!value)throw Error(message);};
                          const axisMenu=()=>{
                            const view=canvas._view, rect=canvas.getBoundingClientRect();
                            canvas.dispatchEvent(new MouseEvent('contextmenu',{
                              clientX:rect.left+view.width-view.right/2,
                              clientY:rect.top+view.top+view.plotHeight/2,
                              bubbles:true,cancelable:true,button:2
                            }));
                            const menu=document.querySelector('#plotContextMenu.show');
                            return Object.fromEntries([...menu.querySelectorAll('button')]
                              .map(button=>[button.textContent,button]));
                          };
                          axisMenu()['对数价格轴'].click();
                          priceZoom=1.5;
                          priceCenterOffset=.03;
                          renderWorkspace();
                          const rows=canvas._view.rows.slice(2);
                          for (const [symbol,factor] of [['fixtureA',4],['fixtureB',7]]) {
                            check(window.aplusWorkspaceCommand({kind:'compare',value:{
                              symbol,source:chartBoot.source,adjustment:chartBoot.adjustment,
                              series:{daily:rows.filter((_,i)=>symbol!=='fixtureB'||i!==1)
                                .map(row=>({date:row.date,close:row.close*factor}))}
                            }}),'comparison command');
                          }
                          const legend=document.querySelector('.comparison-legend');
                          const pickers=[...legend.querySelectorAll('select')];
                          for(const picker of pickers){
                            picker.value='shared';
                            picker.dispatchEvent(new Event('change'));
                          }
                          const first=canvas._view;
                          const base=first.sharedComparison.base;
                          check(base===rows[0].close&&first.axisPrice(base)==='0.00%','common return basis');
                          const menu=axisMenu();
                          check(menu['对数价格轴'].disabled&&menu['百分比'].getAttribute('aria-pressed')==='true','shared mode selection');
                          menu['100 基准'].click();
                          const index=canvas._view;
                          const expected=(100*rows.at(-1).close/base).toFixed(2);
                          check(index.axisPrice(base)==='100.00','indexed common basis');
                          check(index.y(base)===first.y(base),'indexed view preserves position');
                          for(const symbol of ['fixtureA','fixtureB']){
                            check(legend.textContent.includes(symbol+' '+expected),'indexed legend '+symbol);
                          }
                          check(indicatorSettings.price_scale==='log'&&indicatorSettings.comparison_scale==='index100',
                            'shared choice preserved independently');
                          const {indicators,rows:exported}=collectChartData();
                          const a=indicators.indexOf('fixtureA 收盘')+10, b=indicators.indexOf('fixtureB 收盘')+10;
                          const aligned=exported.find(row=>row[0]===rows[1].date);
                          check(a>=10 && b>=10 && aligned[a]===rows[1].close*4 && aligned[b]===null,'comparison CSV date alignment');
                          const indexOfRow=bars.findIndex(row=>row.date===rows[1].date);
                          window.aplusChartDataWindow.open(indexOfRow);
                          const fields=Object.fromEntries([...document.querySelectorAll('#chartDataValues>div')]
                            .map(row=>[row.firstElementChild.textContent,row.lastElementChild.textContent]));
                          check(fields['fixtureA 收盘']===String(aligned[a]) && fields['fixtureB 收盘']==='—','side panel comparison');
                          document.querySelector('#closeChartDataWindow').click();
                          enterReplay(indexOfRow);
                          const replay=collectChartData();
                          check(replay.rows.length===indexOfRow+1 && !replay.indicators.includes('fixtureA 收盘'),'no live comparison in replay');
                          leaveReplay(false);
                          for(const button of [...legend.querySelectorAll('button')])button.click();
                          check(canvas._view.logarithmic&&priceZoom===1.5&&priceCenterOffset===.03,'restored price viewport');
                          axisMenu()['线性价格轴'].click();
                          return true;
                        })()""")
                    elif operation=='change-baseline':
                        assert window.evaluate_js("""(() => {
                          const view=canvas._view, rect=canvas.getBoundingClientRect();
                          canvas.dispatchEvent(new MouseEvent('contextmenu',{
                            clientX:rect.left+view.left+view.plotWidth/2,
                            clientY:rect.top+view.top+view.plotHeight/2,
                            bubbles:true,cancelable:true,button:2
                          }));
                          const item=[...document.querySelectorAll('#plotContextMenu.show button')]
                            .find(button=>button.textContent==='图表样式设置');
                          if (!item) return false;
                          item.click();
                          const value=document.querySelector('#chartControlBody input[type="number"]');
                          const source=document.querySelector('#chartControlBody select');
                          value.value='35';value.dispatchEvent(new Event('change'));
                          source.value='high';source.dispatchEvent(new Event('change'));
                          closeWorkspaceModal();
                          return indicatorSettings.baseline_level===35 && indicatorSettings.baseline_source==='high';
                        })()""")
                    elif operation=='price-driven':
                        setting, value = {
                            'renko': ('renko_box', .12), 'lineBreak': ('lineBreak_lines', 4),
                            'kagi': ('kagi_box', .12), 'pointFigure': ('pointFigure_box', .12),
                        }[request['kind']]
                        expression = """(() => {
                          const panel=document.querySelector('#priceMovementView');
                          const surface=window.aplusPriceMovementCanvas();
                          if(panel.hidden || surface!==panel.querySelector('canvas') || surface.width<100) return false;
                          panel.querySelector('button').click();
                          const value=document.querySelector('#chartControlBody input[type="number"]');
                          if (!value) return false;
                          value.value=VALUE;
                          value.dispatchEvent(new Event('change'));
                          if(SETTING!=='lineBreak_lines'){
                            const mode=()=>document.querySelector('#chartControlBody select');
                            for(const key of ['initialATR','lastPercent','fixed']){
                              const choice=mode();if(!choice)return false;
                              choice.value=key;choice.dispatchEvent(new Event('change'));
                              const title=surface.getAttribute('aria-label')||'';
                              if(!title.includes({initialATR:'起始 ATR',lastPercent:'截至当前收盘 1%',fixed:'固定步长'}[key]))return false;
                            }
                          }
                          closeWorkspaceModal();
                          const full=surface.toDataURL('image/png');
                          enterReplay(24);
                          if (!replayActive || replayIndex!==24 || panel.hidden ||
                              cleanSnapshotCanvas().width!==surface.width ||
                              surface.toDataURL('image/png')===full) return false;
                          leaveReplay(false);
                          return indicatorSettings[SETTING]===VALUE && !panel.hidden;
                        })()""".replace('SETTING', json.dumps(setting)).replace('VALUE', json.dumps(value))
                        assert window.evaluate_js(expression)
                    elif operation=='trade-tape':
                        window.evaluate_js("window.aplusTestTapeResult = null; true")
                        window.evaluate_js((ROOT/'tests'/'trade_tape_workflow.js').read_text(encoding='utf-8'))
                        result=None
                        for _ in range(80):
                            result=window.evaluate_js("window.aplusTestTapeResult")
                            if result:break
                            time.sleep(.04)
                        assert result and result.get('ok'),result
                    elif operation=='time-chart':
                        assert window.evaluate_js("document.querySelector('#priceMovementView').hidden")
                    elif operation!='inspect':raise AssertionError('unknown probe operation')
                    data=window.evaluate_js(INSPECT)
                    chart_embed.atomic_json(session.with_suffix('.probe-reply.json'),dict(id=last,data=data))
                except BaseException:
                    chart_embed.atomic_json(session.with_suffix('.probe-reply.json'),dict(id=last,error=traceback.format_exc()))
        worker=threading.Thread(target=inspect,daemon=True);worker.start()
        try:return original(window,bridge,*args,**kwargs)
        finally:stop.set();worker.join(2)
    chart_embed.run_embedded_transport=transport
    chart_shell.run_session(str(session))


def run(folder):
    import pandas as pd
    import ttkbootstrap as ttk
    from gui.chart_panel import ChartGrid
    from gui.chart_items import ChartItem
    from gui.chart_embed import atomic_json,read_notification
    from gui.chart_bridge import workspace_boot
    from gui.workspace_toolbar import FAVORITES
    from workbench.store import Store
    from workbench.market import save_dataset
    from workbench import process_entry
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    store=Store(folder/'runtime')
    process_entry.chart_command=lambda session:[sys.executable,'-u',str(Path(__file__).resolve()),'--child',str(session)]
    root=ttk.Window(themename='darkly',title='Aplus synthetic shared toolbar acceptance')
    root.tk.call('tk','scaling',96/72)
    root.geometry('1800x1100+30+30')
    grid=ChartGrid(root,store,interactive=True);grid.pack(fill='both',expand=True)
    all_hosts=[];records=[];forced=[]
    def wait(predicate,label,seconds=45):
        deadline=time.monotonic()+seconds
        while not predicate():
            root.update()
            if time.monotonic()>deadline:raise AssertionError(label)
            time.sleep(.03)
        root.update()
    def ask(host,op='inspect',**values):
        identity=str(time.monotonic_ns())
        atomic_json(host.session.with_suffix('.probe-input.json'),dict(id=identity,token=host.token,op=op,**values))
        def reply():
            value=read_notification(host.session.with_suffix('.probe-reply.json'))
            return value if value and value.get('id')==identity else None
        wait(reply,'child inspection '+op,20)
        result=reply()
        assert not result.get('error'),result
        return result['data']
    try:
        dates=pd.bdate_range('2026-01-05','2026-11-04').strftime('%Y-%m-%d')
        for count, probe_color in ((1,'#cc33aa'),(4,'#236cb2'),(6,'#13865a'),(9,'#a65b26')):
            # Each layout shares the Store; a tool now inherits the previous
            # layout's color. Use a different color to test a real undoable edit.
            root.update()
            grid.controls.layout_button.invoke()
            grid.controls._layout_popup.choices[count].invoke()
            contexts=[];items=[]
            for index,slot in enumerate(grid._slots):
                code=f'sh.{600000+count*10+index:06d}'
                close=[17.4+index*.6-(len(dates)-i-1)*.008+math.sin(i*.11+index)*.36+
                       math.sin(i*.61+index)*.10 for i in range(len(dates))]
                opening=[v+math.sin(i*.73)*.08 for i,v in enumerate(close)]
                frame=pd.DataFrame(dict(date=dates,open=opening,close=close,
                    high=[max(o,c)+.06 for o,c in zip(opening,close)],
                    low=[min(o,c)-.06 for o,c in zip(opening,close)],volume=1000))
                context=dict(frame=frame,code=code,name=f'合成图格 {index+1}',timeframe='daily',
                    context_kind='watch',record=dict(source='tickflow',adjustment='前复权'))
                if count==1:
                    save_dataset(store,code,frame,'tickflow','前复权')
                contexts.append(context);items.append(ChartItem(code,f'合成图格 {index+1}',None,'tickflow','watch'))
                slot._code=code;slot._workspace_context=context
                slot._title_var.set(f'{code} 合成图格 {index+1} · 历史日K')
                slot._show_interactive()
                if slot._embedded not in all_hosts:all_hosts.append(slot._embedded)
            grid._display_items=items
            grid._active_slot=0;grid._refresh_active_styles()
            wait(lambda:all(h.ready() and (h._last_workspace_state or {}).get('token')==h.token for h in grid.embedded_hosts()),'all real renderers ready',60)
            if count==4:
                grid._active_slot=1
                grid._refresh_active_styles()
                export_host=grid._slots[1]._embedded
                file=export_host.session.with_suffix('.export.csv')
                ask(export_host,'export-studies')
                comparison='sh.513000'
                label=comparison+' 收盘'
                assert export_host.command('compare',dict(symbol=comparison,source='tickflow',adjustment='前复权',
                    series={'daily':[dict(date=dates[1],close=2.135123456),dict(date=dates[-1],close=2.144)]}))
                wait(lambda:(export_host._last_workspace_state or {}).get('comparisonSymbols')==[comparison],
                     'comparison confirmed on second chart')
                menu=grid.controls._saved_layout_menu
                item=next(i for i in range(menu.index('end')+1) if menu.type(i)=='command'
                          and menu.entrycget(i,'label')=='导出图表数据…')
                menu.invoke(item)
                wait(file.exists,'CSV export of second chart')
                with file.open(encoding='utf-8-sig',newline='') as stream:
                    exported=list(csv.DictReader(stream))
                assert len(exported)==len(dates) and exported[0]['标的']==items[1].code
                assert exported[-1]['时间']==dates[-1] and exported[0]['行情来源']=='tickflow'
                atr = next(column for column in exported[0] if column.startswith('ATR 平均真实波幅'))
                assert exported[0][atr] == '' and float(exported[-1][atr]) > 0
                assert [row[label] for row in exported[:3]] == ['', '2.135123456', '']
                assert exported[-1][label] == '2.144'
                file.unlink()
                ask(export_host,'export-replay')
                menu.invoke(item)
                wait(file.exists,'replay CSV export of second chart')
                with file.open(encoding='utf-8-sig',newline='') as stream:
                    replay_export=list(csv.DictReader(stream))
                assert [row['时间'] for row in replay_export]==list(dates[:3])
                assert all(row['K线状态']=='回放' and row['标的']==items[1].code for row in replay_export)
                assert [row[atr] for row in replay_export] == [row[atr] for row in exported[:3]]
                assert label not in replay_export[0]
                assert not grid._slots[0]._embedded.session.with_suffix('.export.csv').exists()
                ask(export_host,'leave-export-replay')
                grid._active_slot=0
                grid._refresh_active_styles()
            tools=grid.controls.drawing_tools;tools.refresh()
            wait(lambda:tools.ready and tools.favorites.winfo_ismapped(),f'{count}-pane toolbar acknowledgement')
            assert tools.favorites.winfo_manager()=='place'
            assert tools.favorites.place_info()['in'] is grid.host
            assert all(bool(slot.header.winfo_ismapped())==(count==1) for slot in grid._slots)
            host=grid._slots[0]._embedded
            wait(lambda:(host._last_workspace_state or {}).get('tool')=='cross','first active state')
            grid.controls.period_buttons['weekly'].invoke()
            wait(lambda:(host._last_workspace_state or {}).get('timeframe')=='weekly','weekly direct button')
            grid.controls.period_buttons['daily'].invoke()
            wait(lambda:(host._last_workspace_state or {}).get('timeframe')=='daily','daily direct button')
            grid.controls.chart_types['line'].invoke()
            wait(lambda:(host._last_workspace_state or {}).get('chartType')=='line','line icon command')
            if count==1:
                identity=ask(host,'technical-studies')['identity']
                pane_key=host.workspace['layout']+':'+host.workspace['pane']
                saved=(store.chart_document(identity)['settings'].get('pane_states',{})
                       .get(pane_key,{}).get('indicators',{}).get('technical_studies') or {})
                assert saved.get('rsi',{}).get('length')==9 and saved.get('atr',{}).get('method')=='wma',saved
                reopened=workspace_boot(store,{**contexts[0],'workspace':host.workspace,'embedded':True})
                loaded=reopened['state']['indicators'].get('technical_studies') or {}
                assert loaded==saved,(loaded,saved)
                assert loaded['rsi']['timeframe']=='weekly' and loaded['rsi']['waitClose'] is True
                ask(host,'study-alert')
                ask(host,'clear-technical-studies')
                ask(host,'relative-price-axis')
                ask(host,'normalize-shared-comparison')
                button=grid.controls.chart_type_more
                menu=button.nametowidget(button.cget('menu'))
                footprint_index=next(i for i in range(menu.index('end')+1)
                                     if menu.entrycget(i,'value')=='footprint')
                menu.invoke(footprint_index)
                wait(lambda:(host._last_workspace_state or {}).get('chartType')=='footprint','footprint chart menu')
                ask(host,'session-studies')
                for index,kind in enumerate(('ohlcBars','hlcBars','stepLine','heikinAshi',
                                             'hollowCandles','highLow','markedLine','hlcArea',
                                             'baseline','columns','volumeCandles','renko',
                                             'lineBreak','kagi','pointFigure','range','tradeTicks','tradeSeconds')):
                    menu.invoke(index)
                    wait(lambda:(host._last_workspace_state or {}).get('chartType')==kind,'chart type menu '+kind)
                    if kind=='baseline':ask(host,'change-baseline')
                    if kind in ('renko','lineBreak','kagi','pointFigure'):ask(host,'price-driven',kind=kind)
                    if kind in ('range','tradeTicks','tradeSeconds'):ask(host,'trade-tape')
            grid.controls.chart_types['candles'].invoke()
            wait(lambda:(host._last_workspace_state or {}).get('chartType')=='candles','candles icon command')
            if count==1:ask(host,'time-chart')
            if count==6:
                for mode in ('ruler','zoom','cross'):
                    if mode=='cross':
                        # The cursor group remembers the chosen mode after drawing;
                        # explicitly select Cross for the next fixture.
                        # Choose Cross explicitly from its real native menu.
                        tools.menu('cross');root.update();tools.popup._entries[0][2].invoke()
                    else:tools.buttons[mode][0].invoke()
                    wait(lambda:(host._last_workspace_state or {}).get('tool')==mode,'rail command '+mode)
                for offset,mode in enumerate(('cursor-dot','cursor-arrow','cursor-highlight','cursor-eraser'),1):
                    tools.menu('cross');root.update();tools.popup._entries[offset][2].invoke()
                    wait(lambda:(host._last_workspace_state or {}).get('tool')==mode,'cursor command '+mode)
                for name,state in [('lock','locked'),('magnet','magnet'),('eye','hidden')]:
                    old=bool(host._last_workspace_state[state])
                    for value in (not old,old):
                        tools.buttons[name][0].invoke()
                        wait(lambda:bool(host._last_workspace_state.get(state))==value,'rail toggle '+name)
            for number,(tool,_title) in enumerate(FAVORITES,1):
                tools.buttons[tool][-1].invoke()
                wait(lambda:(host._last_workspace_state or {}).get('tool')==tool,'tool ack '+tool)
                data=ask(host,'place',tool=tool,color=probe_color)
                assert data['count']==number and data['types'][-1]==tool,data
                assert data['colors'][-1]==probe_color,data
                assert data['top']==data['left']==data['favorites']=='none'
                assert data['bidAsk']=='none'
            grid.controls.command('action','undo')
            wait(lambda:ask(host)['colors'][-1]!=probe_color,'quick edit undo')
            grid.controls.command('action','redo')
            wait(lambda:ask(host)['colors'][-1]==probe_color,'quick edit redo')
            identity=ask(host)['identity']
            wait(lambda:len(store.chart_document(identity)['drawings'])==11,'real Store has 11 tools')
            host.show(contexts[0])
            wait(lambda:host.ready() and (host._last_workspace_state or {}).get('token')==host.token,'saved context reopened')
            data=ask(host)
            assert data['count']==11 and all(c==probe_color for c in data['colors']),data
            if count == 1:
                ask(host, 'data-window')
                ask(host, 'floating-data-window', enabled=True)
            if count == 6:
                for enabled in (False, True):
                    wait(lambda:tools.ready and tools.active_key==(0,host.token)
                         and tools.state.get('floatingDataWindow') is (not enabled), 'active cursor menu state')
                    tools.menu('cross');root.update()
                    label=('开启' if enabled else '关闭')+'浮动数据窗口'
                    item=next(button for name,action,button in tools.popup._entries
                              if action=='floatingDataWindow' and name==label)
                    assert item.cget('state')=='normal'
                    sequence=host._command_number
                    item.invoke()
                    assert host._command_number>sequence,'floating data window menu did not dispatch'
                    wait(lambda:(host._last_workspace_state or {}).get('floatingDataWindow') is enabled,
                         f'floating data window menu acknowledgement ({enabled})')
                    if not enabled:
                        ask(host, 'floating-data-window', enabled=False)
                full_geometry = root.geometry()
                root.geometry('960x740+30+30')
                try:
                    wait(lambda: ask(host)['chartWidth'] <= 360, 'compact six-pane window')
                    ask(host, 'floating-data-window', enabled=True)
                    ask(host, 'data-window')
                finally:
                    root.geometry(full_geometry)
                    root.update()
                wait(lambda: ask(host)['chartWidth'] >= data['chartWidth'] - 2, 'restore six-pane window')
            assert ask(host,'select')['selected']!='none'
            if count>1:
                grid._activate_slot(count-1)
                tools.refresh()
                wait(lambda:tools.ready,'next pane toolbar ready')
                assert ask(grid._slots[-1]._embedded)['count']==0,'drawings crossed identities'
                wait(lambda:ask(host)['selected']=='none','old object toolbar hidden')
                grid._activate_slot(0);tools.refresh()
            if count==6:
                tools.buttons['smile'][0].invoke()
                wait(lambda:ask(host)['iconPicker'],'native icon opens the real WebView picker')
                ask(host,'place-icon')
                wait(lambda:any(d.get('kind')=='text' and d.get('text')=='★'
                                for d in store.chart_document(identity)['drawings']),'picked symbol saved in Store')
                ask(host,'key',key='F11')
                wait(lambda:grid.controls.fullscreen,'F11 forwarded from active WebView')
                ask(host,'key',key='Escape')
                wait(lambda:not grid.controls.fullscreen,'Escape forwarded from active WebView')
                grid.controls.settings_button.invoke()
                wait(lambda:ask(host)['settingsOpen'],'right toolbar opens the activity chart settings')
                ask(host,'toggle-grid')
                pane_key = grid.controls.current['id']+':0'
                wait(lambda:(store.chart_document(identity)['settings'].get('pane_states',{})
                             .get(pane_key,{}).get('indicators',{}).get('horizontal_grid') is False),
                     'active chart grid preference saved')
                assert ask(grid._slots[-1]._embedded)['horizontalGrid'] is True
                handle = tools.favorite_handle
                x,y = handle.winfo_rootx()+3,handle.winfo_rooty()+3
                before = tools.position
                handle.event_generate('<ButtonPress-1>',rootx=x,rooty=y)
                handle.event_generate('<B1-Motion>',rootx=x+70,rooty=y+55,state=256)
                handle.event_generate('<ButtonRelease-1>',rootx=x+70,rooty=y+55)
                assert tools.position!=before and tools.favorites.place_info()['in'] is grid.host
                menu=grid.nametowidget(grid.controls.snapshot_button.cget('menu'))
                for index in (2,3):
                    menu.invoke(index)
                    wait(lambda:len(list((folder/'runtime/chart_snapshots').glob('*.png')))==index-1,
                         'snapshot command writes local PNG')
            ask(host,'select')
            root.update()
            widths=[s.winfo_width() for s in grid._slots]
            assert max(widths)-min(widths)<=1
            tools.menu('fib');root.update()
            captured=False
            if '--screenshots' in sys.argv:
                from PIL import ImageGrab
                ImageGrab.grab(window=tools.popup.winfo_id()).save(folder/f'fib-menu-{count}.png')
            tools.close_menu()
            if '--screenshots' in sys.argv:
                captured=capture_own_client(root,folder/f'live-grid-{count}.png')
            records.append(dict(panes=count,real_child_renderers=len(grid.embedded_hosts()),all_tools=11,
                real_quickbar_edit=True,undo_redo=True,real_store_reopened=True,
                old_selected_bar_hidden=count>1,equal_columns=True,only_shared_controls=True,
                direct_period_buttons=True,graphical_layout_picker=True,active_chart_style=True,
                floating_favorites=True,captured_own_client=captured))
        (folder/'result.json').write_text(json.dumps(dict(ok=True,synthetic=True,rounds=records),indent=2),encoding='utf-8')
        if '--hold' in sys.argv:
            (folder/'ready.json').write_text(json.dumps(dict(ready=True,panes=9,synthetic=True)),encoding='utf-8')
            deadline=time.monotonic()+240
            while time.monotonic()<deadline and not (folder/'finish').exists():
                root.update();time.sleep(.05)
    finally:
        for host in all_hosts:
            if host and not host.closed():host.request_close()
        deadline=time.monotonic()+25
        while any(h and not h.closed() for h in all_hosts) and time.monotonic()<deadline:
            root.update();time.sleep(.05)
        for host in all_hosts:
            if host and not host.closed():host.process.terminate();forced.append(host.process.pid)
        root.destroy()
        assert not forced,f'test children needed forced cleanup: {forced}'


if __name__=='__main__':
    if sys.argv[1]=='--child':child(sys.argv[2])
    else:run(sys.argv[1])
