"""Explicitly isolated formula, report and simulated-order surface for the desktop."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
import json
import sqlite3
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from workbench.research_lab import (Assumptions, Formula, Practice, daily_snapshot, get_document,
                                    rerun_receipt, run_research, save_document, write_report_csv, export_receipt)
from workbench.research_lab_formula import DEFAULT
from workbench.market import completed_date, parse_codes
from .theme import CHART_BG

SECTIONS = {'逐柱指标／权益':'curve','成交明细':'fills','完整交易':'trades','跨标的比较':'compare','委托列表':'orders','订单轨迹':'order_events','汇总指标':'metrics'}


def open_lab(parent, store):
    if store is None:
        messagebox.showinfo('研究实验室', '当前没有可读取的工作台', parent=parent)
        return
    return ResearchLab(parent,store)


class ResearchLab(tk.Toplevel):
    def __init__(self, parent, store):
        super().__init__(parent)
        self.store = store
        self.title('Aplus 研究实验室 · 无真实下单通道')
        self.geometry('1040x740')
        self.minsize(740,570)
        self.results, self.practice, self.revision = {}, None, 0
        self.running, self.after_id = False, None
        self.vars = {}
        self.status = tk.StringVar(self, '只读本机已登记的确认日线；回测各标的独立本金，练单不连接券商。')
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.bind('<Destroy>', self._destroyed, add='+')
        header = ttk.Frame(self,padding=6)
        header.pack(fill='x')
        today=completed_date()
        self._field(header,'代码','codes','',21)
        self._field(header,'起','start',(date.fromisoformat(today)-timedelta(days=365)).isoformat(),11)
        self._field(header,'止','end',today,11)
        self._field(header,'样本外起点（可空）','oos','',11)
        costs = ttk.Frame(self,padding=(6,0))
        costs.pack(fill='x')
        for label,key,default,width in [('本金','cash','100000',8),('每手','lot','100',5),('每单股数','units','100',6),
                                         ('每柱上限','cap','10000',6),('费率 bp','fee','3',5),('滑点 bp','slip','0',5)]:
            self._field(costs,label,key,default,width)
        self.short=tk.BooleanVar(self,False)
        ttk.Checkbutton(costs,text='练单双向',variable=self.short).pack(side='left')
        self._field(costs,'保证金率','margin','1',4)
        book = ttk.Notebook(self)
        book.pack(fill='both',expand=True,padx=6,pady=5)
        research,practice = ttk.Frame(book,padding=5),ttk.Frame(book,padding=5)
        book.add(research,text='表达式与回测')
        book.add(practice,text='独立模拟练单')
        self._research_tab(research)
        self._practice_tab(practice)
        ttk.Label(self,textvariable=self.status,wraplength=1000,anchor='w').pack(fill='x',padx=8,pady=5)

    def _field(self,parent,label,key,default,width):
        ttk.Label(parent,text=label).pack(side='left',padx=(3,1))
        var = self.vars[key] = tk.StringVar(self,default)
        ttk.Entry(parent,textvariable=var,width=width).pack(side='left',padx=(0,3))
        return var

    def _button(self,parent,label,command):
        widget = ttk.Button(parent,text=label,command=lambda:self.guard(command))
        widget.pack(side='left',padx=2)
        return widget

    def _combo(self,parent,var,values,command=None,width=15):
        widget = ttk.Combobox(parent,textvariable=var,values=values,state='readonly',width=width)
        widget.pack(side='left',padx=2)
        if command:
            widget.bind('<<ComboboxSelected>>',lambda e:self.guard(command))
        return widget

    def guard(self,cmd):
        try:
            return cmd()
        except (ValueError,OSError,KeyError,TypeError,sqlite3.Error) as exc:
            self.status.set(f'未完成：{exc}')
            return None

    def _terms(self):
        s = lambda k:self.vars[k].get()
        return Assumptions(float(s('cash')),int(s('lot')),int(s('cap')),float(s('fee')),float(s('slip')),
                           self.short.get(),float(s('margin')))

    def _research_tab(self, tab):
        ttk.Label(tab,text='本地公式，不兼容 Pine。只读 OHLCV；可用 sma、ema、lag、crossup / crossdown、abs、min、max，week(close) / month(volume) 只取完整确认周期。'
                           '空值不补价。条件在收盘判断，委托最早下一根生效。',wraplength=960).pack(fill='x')
        self.editor = tk.Text(tab,height=8,font=('Consolas',10),undo=True,wrap='none')
        self.editor.insert('1.0',DEFAULT)
        self.editor.pack(fill='x',pady=2)
        row = ttk.Frame(tab); row.pack(fill='x')
        self.script_var = tk.StringVar(self)
        self.scripts = self._combo(row,self.script_var,[],self._load_script,18)
        self._button(row,'保存公式版本',self._save_script)
        self._button(row,'检查语法',lambda:self.status.set('语法通过 · '+self._formula().version[:12]))
        self.run_button=self._button(row,'运行研究',self.run)
        self._button(row,'导出 CSV',self.export)
        self._button(row,'导出参数回执',self.export_receipt)
        self.rerun_button=self._button(row,'按原回执复算',self.rerun)
        self.scripts_doc = get_document(self.store,'scripts')
        self._refresh_scripts()
        select = ttk.Frame(tab);select.pack(fill='x',pady=3)
        self.symbol = tk.StringVar(self)
        self.symbol_box=self._combo(select,self.symbol,[],self.select_symbol)
        self.section = tk.StringVar(self,next(iter(SECTIONS)))
        self._combo(select,self.section,list(SECTIONS),self.table)
        self.series = tk.StringVar(self,'equity')
        self.series_box=self._combo(select,self.series,['equity'],self.draw)
        self.chart = tk.Canvas(tab,height=145,bg=CHART_BG,highlightthickness=0)
        self.chart.pack(fill='x',pady=2)
        self.chart.bind('<Configure>',lambda e:self.draw())
        self.chart.bind('<Motion>',self._hover)
        self.readout = tk.StringVar(self,'移动鼠标可查看该柱读数。')
        ttk.Label(tab,textvariable=self.readout,wraplength=970).pack(fill='x')
        self.report = self._output(tab)

    def _output(self,tab):
        host=ttk.Frame(tab)
        host.pack(fill='both',expand=True)
        text=tk.Text(host,wrap='none',state='disabled',height=6,font=('Consolas',10))
        ys=ttk.Scrollbar(host,command=text.yview)
        xs=ttk.Scrollbar(host,command=text.xview,orient='horizontal')
        ys.pack(side='right',fill='y');xs.pack(side='bottom',fill='x')
        text.pack(fill='both',expand=True)
        text.config(yscrollcommand=ys.set,xscrollcommand=xs.set)
        return text

    @staticmethod
    def _show(box,body):
        box.config(state='normal');box.delete('1.0','end');box.insert('1.0',body);box.config(state='disabled')

    def _formula(self):
        return Formula(self.editor.get('1.0','end-1c'))

    def _refresh_scripts(self):
        self.scripts['values'] = list(self.scripts_doc['data'])

    def _save_script(self):
        f=self._formula(); key=f.version[:16]
        versions=dict(self.scripts_doc['data'])
        if key not in versions and len(versions)>=36:
            raise ValueError('已保存 36 个版本，请将需要的表达式另存到本机')
        versions[key]=f.source
        self.scripts_doc=save_document(self.store,'scripts',versions,self.scripts_doc['revision'])
        self._refresh_scripts();self.script_var.set(key)
        self.status.set(f'已保存公式版本 {key}，不影响内置策略。')

    def _load_script(self):
        self.editor.delete('1.0','end'); self.editor.insert('1.0',self.scripts_doc['data'][self.script_var.get()])

    def run(self):
        if self.running:
            return
        text=self._formula().source
        s=lambda k:self.vars[k].get().strip()
        args=(self.store,s('codes'),text,s('start'),s('end'),replace(self._terms(),short=False,margin=1.),int(s('units')),s('oos') or None)
        self._start(lambda: run_research(*args))

    def rerun(self):
        if self.running:return
        path=filedialog.askopenfilename(parent=self,filetypes=[('研究回执 JSON','*.json')])
        if path:self._start(lambda: rerun_receipt(self.store,path))

    def _start(self,operation):
        self.results = {}
        self.symbol_box['values']=(); self.symbol.set('');self.readout.set('')
        self.chart.delete('all');self._show(self.report,'')
        self.running=True; self.run_button.config(state='disabled')
        self.status.set('正在使用已登记快照逐根研究；不改交易账本。')
        queue=Queue()
        def work():
            try:
                queue.put((True,operation()))
            except Exception as exc:
                queue.put((False,str(exc)))
        Thread(target=work,daemon=True).start()
        def poll():
            self.after_id=None
            try:
                ok,val=queue.get_nowait()
            except Empty:
                self.after_id=self.after(50,poll)
                return
            self.running=False; self.run_button.config(state='normal')
            if not ok:
                self.status.set('研究失败：'+val);return
            self.results,errors=val
            self.symbol_box['values']=tuple(self.results)
            self.symbol.set(next(iter(self.results),''))
            self.select_symbol()
            label='部分完成' if self.results and errors else ('完成' if self.results else '未完成')
            self.status.set(f'{label}：{len(self.results)} 个独立账本；'+'；'.join(f'{k}: {v}' for k,v in errors.items()))
        poll()

    def select_symbol(self):
        result=self.results.get(self.symbol.get())
        if not result:return
        self.visuals={v[1]: v for v in Formula(result['spec']['expression']).visuals}
        self.series_box['values']=['equity','close','全部副图',*self.visuals]
        self.series.set('equity')
        self.table();self.draw()

    def table(self):
        r=self.results.get(self.symbol.get())
        if not r:return
        op=SECTIONS[self.section.get()]
        if op=='compare':
            arr=[dict(symbol=k,**v['metrics']) for k,v in self.results.items()]
        else:
            arr=[r['metrics']] if op=='metrics' else r[op]
        m=r['metrics']; sp=r['spec']; meta=sp['snapshot']
        summary=(f"{meta['code']} · {meta['source']} · {meta['adjustment']} · 快照 {meta['sha256'][:12]} · "
                 f"预热 {sp['warmup']} · 收益 {m['return_pct']:.2f}% · 最大回撤 {m['max_drawdown_pct']:.2f}%\n")
        rows=arr[-200:]
        if rows and isinstance(rows[0],dict):
            cols=list(rows[0])
            lines=['\t'.join(cols),*['\t'.join(self._fmt(row.get(c)) for c in cols) for row in rows]]
        else:
            lines=['\t'.join(map(str,row)) for row in rows]
        self._show(self.report,summary+f'显示最近 {len(rows)}/{len(arr)} 行，CSV 为完整区间。\n'+'\n'.join(lines))

    @staticmethod
    def _fmt(value):
        return '—' if value is None else (f'{value:.8g}' if isinstance(value,float) else str(value))

    def draw(self):
        self.chart.delete('all')
        r=self.results.get(self.symbol.get())
        if not r:return
        key=self.series.get()
        rows=r['curve'][-220:]
        visuals=list(self.visuals.values()) if key=='全部副图' else [self.visuals.get(key,('plot',key,key))]
        if not visuals:return
        shown=visuals[:6]
        w,h=max(4,self.chart.winfo_width()-60),max(24,self.chart.winfo_height()-4)
        dx=lambda i:54+w*i/max(1,len(rows)-1)
        for j,(kind,name,*cols) in enumerate(shown):
            top,end=2+h*j/len(shown),2+h*(j+1)/len(shown)
            self.chart.create_line(0,end,self.chart.winfo_width(),end,fill='#394352')
            self.chart.create_text(3,(top+end)/2,text=name[:8],fill='#c4d3e0',anchor='w')
            tab=[tuple(row.get(c) for c in cols) for row in rows]
            vals=[v for seg in tab if all(v is not None for v in seg) for v in seg]
            if not vals:continue
            lo,hi=min(vals),max(vals)
            def y(v):
                return top+2+max(2,end-top-5)*(.5 if hi==lo else (hi-v)/(hi-lo))
            upper=[];lower=[]
            def flush():
                if not upper:return
                if kind=='band' and len(upper)>1:
                    coords=[xy for pair in upper+list(reversed(lower)) for xy in pair]
                    self.chart.create_polygon(*coords,fill='#345579',outline='#789ed4')
                elif kind=='band':
                    self.chart.create_line(*upper[0],*lower[0],fill='#789ed4')
                elif len(upper)>1:
                    self.chart.create_line(*(xy for pair in upper for xy in pair),fill='#8eb7ff')
                else:
                    x0,y0=upper[0];self.chart.create_oval(x0-1,y0-1,x0+1,y0+1,fill='#8eb7ff',outline='')
                upper.clear();lower.clear()
            for i,vs in enumerate(tab):
                if None in vs or (kind=='band' and vs[0]>vs[1]):
                    flush();continue
                x=dx(i)
                if kind=='mark':
                    if vs[0]:
                        yc=(top+end)/2
                        self.chart.create_polygon(x,yc-3,x-3,yc+3,x+3,yc+3,fill='#ffb954',outline='')
                else:
                    upper.append((x,y(vs[-1])))
                    if kind=='band':lower.append((x,y(vs[0])))
            flush()
        self.readout.set(f'图面最近 {len(rows)} 根；同屏最多 6 个独立副图，全部读数可导出。')

    def _hover(self,event):
        r=self.results.get(self.symbol.get())
        if not r:return
        rows=r['curve'][-220:]; w=max(4,self.chart.winfo_width()-60)
        i=max(0,min(len(rows)-1,round((event.x-54)*(len(rows)-1)/w)))
        self.readout.set('   '.join(k+': '+self._fmt(v) for k,v in rows[i].items()))

    def export(self):
        if not self.results:raise ValueError('先运行研究')
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if path:
            write_report_csv(path,self.results,('metrics' if SECTIONS[self.section.get()]=='compare' else SECTIONS[self.section.get()]));self.status.set('已导出本次研究完整区间的数据。')

    def export_receipt(self):
        if not self.results:raise ValueError('先运行研究')
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.json',filetypes=[('JSON','*.json')])
        if path:
            export_receipt(path,self.results)
            self.status.set('已导出公式、成本与快照标识，可用于复核。')

    def _practice_tab(self,tab):
        ttk.Label(tab,text='历史练单：从起始日首根确认柱开始，委托只在之后的柱撮合。跟随本地收盘：从当前最新确认日开始，'
                  '手动刷新，不是盘中实时报价。两种练习分账，均不连接真实交易。',wraplength=920).pack(fill='x')
        row=ttk.Frame(tab);row.pack(fill='x',pady=4)
        self.mode=tk.StringVar(self,'历史练单')
        self._combo(row,self.mode,['历史练单','跟随本地收盘'],self.detach_practice,14)
        self._button(row,'打开／恢复账户',self.open_practice)
        self._button(row,'重置当前练习',self.reset_practice)
        self._field(row,'跳步根数','steps','1',4)
        self.next_button=self._button(row,'推进或刷新',self.step)
        order=ttk.Frame(tab);order.pack(fill='x',pady=4)
        self.side=tk.StringVar(self,'买入');self.kind=tk.StringVar(self,'市价')
        self._combo(order,self.side,['买入','卖出'],width=7)
        self._combo(order,self.kind,['市价','限价','止损'],width=7)
        self._field(order,'指定价','price','',9)
        self.submit_button=self._button(order,'提交模拟单',self.submit)
        self._field(order,'订单号','oid','',6)
        self._button(order,'撤单',self.cancel)
        self._button(order,'改单',self.amend)
        ttk.Label(tab,text='零成交量不成交；日 OHLC 是估算，不还原逐笔先后。单柱成交量上限为模型假设，并非真实流动性。'
                  '可成交量按提交先后分配，剩余挂单或因资金／仓位不足被拒；不模拟实际涨跌停、T+1、借券或强平。',wraplength=920).pack(fill='x')
        self.practice_box=self._output(tab)

    def detach_practice(self):
        self.practice=None
        self._show(self.practice_box,'请选择对应模式的独立练习账户。')

    def _mode_code(self):
        codes=parse_codes(self.vars['codes'].get())
        if len(codes)!=1:
            raise ValueError('练单一次只打开一个标的')
        return ('replay' if self.mode.get()=='历史练单' else 'forward'),codes[0]

    def open_practice(self, *, reset=False):
        mode,code=self._mode_code()
        key=f'{mode}:{code}'
        doc=get_document(self.store,key)
        if doc['data'] and not reset:
            candidate=Practice.restore(self.store,doc['data'],mode,code)
        else:
            bars,meta=daily_snapshot(self.store,code)
            start=self.vars['start'].get()
            from workbench.research_lab import iso
            if mode=='replay':
                iso(start)
            anchor=next((b['date'] for b in bars if b['date']>=start),None) if mode=='replay' else (bars[-1]['date'] if bars else None)
            if anchor is None:
                raise ValueError('起始日之后没有确认行情')
            candidate=Practice(bars,meta,self._terms(),anchor,mode)
            doc=save_document(self.store,key,candidate.document(),doc['revision'])
        self.practice,self.revision=candidate,doc['revision']
        self.render_practice()
        return candidate

    def reset_practice(self):
        mode,code=self._mode_code()
        if messagebox.askyesno('重置独立练习',f'只清空 {code} 当前模式的模拟练习？此操作不能撤销。',parent=self):
            self.open_practice(reset=True)

    def _change(self,fn):
        mode,code=self._mode_code()
        old=self.practice
        if old is None or old.mode!=mode or old.meta['code']!=code:
            raise ValueError('代码或模式已变化，先打开对应练习账户')
        # The Store version guard may reject a stale write. Keep the displayed
        # account unchanged until the new command and its journal both commit.
        candidate=deepcopy(old,{id(old.bars):old.bars})
        fn(candidate)
        doc=save_document(self.store,f'{mode}:{code}',candidate.document(),self.revision)
        self.practice,self.revision=candidate,doc['revision']
        self.render_practice()

    def step(self):
        self._change(lambda p:p.extend(self.store) if p.mode=='forward' else p.advance(int(self.vars['steps'].get())))

    def submit(self):
        kind={'市价':'market','限价':'limit','止损':'stop'}[self.kind.get()]
        side='buy' if self.side.get()=='买入' else 'sell'
        qty=int(self.vars['units'].get())
        price=None if kind=='market' else float(self.vars['price'].get())
        self._change(lambda p:p.command('submit',side,kind,qty,price))

    def cancel(self):
        oid=int(self.vars['oid'].get())
        self._change(lambda p:p.command('cancel',oid))

    def amend(self):
        oid,qty=int(self.vars['oid'].get()),int(self.vars['units'].get())
        raw=self.vars['price'].get().strip()
        self._change(lambda p:p.command('amend',oid,qty,float(raw) if raw else None))

    def render_practice(self):
        p=self.practice; a=p.account; snap=a.snapshot();bar=p.bars[p.index]
        lines=[f"独立模拟 · {a.symbol} · {'历史练单' if p.mode=='replay' else '跟随本地收盘'} · "
               f"已确认至 {a.date} · 快照 {p.meta['sha256'][:12]}",
               f"来源 {p.meta['source']} / {p.meta['adjustment']}；开 {bar['open']} 高 {bar['high']} "
               f"低 {bar['low']} 收 {bar['close']} 量 {bar['volume']}",
               f"权益 {a.equity:.2f}  现金 {a.cash:.2f}  持仓 {a.quantity}  均价 {a.basis:.4f}  "
               f"已实现毛盈亏 {a.realized:.2f}  手续费 {a.fees:.2f}",
               f"固定参数：{json.dumps(snap['terms'],ensure_ascii=False)}（修改上方输入不会改旧账户）",
               '委托：ID　方向　类型　指定价　原数量　剩余　状态']
        for order in a.orders[-80:]:
            lines.append('  '.join(self._fmt(order[k]) for k in ('id','side','kind','price','quantity','remaining','state')))
        lines.append('成交：日期　ID　方向　数量　成交价　手续费')
        for fill in a.fills[-80:]:
            lines.append('  '.join(self._fmt(fill[k]) for k in ('date','id','side','quantity','price','fee')))
        self._show(self.practice_box,'\n'.join(lines))
        self.status.set(f'{a.symbol} 的独立模拟账户已保存，版本 {self.revision}；不影响实盘。')

    def _destroyed(self,event):
        if event.widget is self and self.after_id:
            self.after_cancel(self.after_id);self.after_id=None

    def close(self):
        self.destroy()
