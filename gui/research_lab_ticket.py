"""Two-step paper order ticket. It never reads price bars or writes a Store directly."""
import csv
import tkinter as tk
from tkinter import ttk, filedialog

from .theme import CHART_BG

SIDES={'买入':'buy','卖出':'sell'}
KINDS={'市价':'market','限价':'limit','止损':'stop'}
STATE={'pending':'待成交','partial':'部分成交','cancelled':'已撤余量','filled':'已成交',
       'rejected_remainder':'余量因资金或仓位被拒','submitted':'已提交',
       'intrabar_sequence_unknown:deferred':'同柱上下触价次序不明，顺延'}


def name(values, key):
    return next((label for label,val in values.items() if val==key),str(key))


def event_text(value):
    return ('替换原单 #'+value.split(':',1)[1]) if value.startswith('replaces:') else STATE.get(value,value)


class PracticeTicket:
    def __init__(self, lab, tab):
        self.lab=lab
        self.pending=None
        self.active={}
        self.side=tk.StringVar(tab,'买入')
        self.kind=tk.StringVar(tab,'市价')
        self.qty=tk.StringVar(tab,'100')
        self.price=tk.StringVar(tab,'')
        self.selection=tk.StringVar(tab,'')
        self.note=tk.StringVar(tab,'预览不记账；确认后才保存到模拟账户。')
        row=ttk.Frame(tab);row.pack(fill='x',pady=2)
        ttk.Label(row,text='活动委托').pack(side='left')
        self.box=lab._combo(row,self.selection,[],self.pick,36)
        self.amend_button=lab._button(row,'预览改单',lambda:self.preview('amend'))
        self.cancel_button=lab._button(row,'预览撤单',lambda:self.preview('cancel'))
        order=ttk.Frame(tab);order.pack(fill='x',pady=2)
        lab._combo(order,self.side,list(SIDES),width=5)
        lab._combo(order,self.kind,list(KINDS),width=5)
        for label,var,width in [('数量／改后待成交量',self.qty,7),('指定价',self.price,8)]:
            ttk.Label(order,text=label).pack(side='left',padx=(3,0))
            ttk.Entry(order,textvariable=var,width=width).pack(side='left')
        self.new_button=lab._button(order,'预览新单',lambda:self.preview('submit'))
        self.confirm_button=lab._button(order,'确认本次模拟操作',self.confirm)
        ttk.Label(tab,textvariable=self.note,wraplength=920,justify='left').pack(fill='x',pady=2)
        for var in (self.side,self.kind,self.qty,self.price,self.selection):
            var.trace_add('write',lambda *_:self.invalidate())
        self.refresh()

    def invalidate(self):
        self.pending=None
        self.confirm_button.configure(state='disabled')
        self.note.set('预览不记账；参数改变、切换账户或推进后须重新预览。')

    def refresh(self):
        self.invalidate()
        p=self.lab.practice
        self.active={} if not p else {
            f"#{o['id']} {name(SIDES,o['side'])} {name(KINDS,o['kind'])} · 余 {o['remaining']} · {event_text(o['state'])}":o
            for o in p.account.active_orders()}
        self.box['values']=tuple(self.active)
        self.selection.set('')
        for button in (self.cancel_button,self.amend_button):button.configure(state='disabled')
        self.new_button.configure(state='normal' if p else 'disabled')

    def pick(self):
        o=self.active.get(self.selection.get())
        if o is None:return
        self.side.set(name(SIDES,o['side']));self.kind.set(name(KINDS,o['kind']))
        self.qty.set(str(o['remaining']));self.price.set('' if o['price'] is None else str(o['price']))
        for button in (self.cancel_button,self.amend_button):button.configure(state='normal')

    def _args(self,op):
        old=self.active.get(self.selection.get())
        if op in ('amend','cancel') and old is None:
            raise ValueError('先从活动委托列表中选一笔模拟单')
        if op=='cancel':return (old['id'],)
        side,kind=SIDES[self.side.get()],KINDS[self.kind.get()]
        raw=self.price.get().strip()
        if kind=='market' and raw:
            raise ValueError('市价不填指定价')
        try:
            price=None if kind=='market' else float(raw)
            qty=int(self.qty.get())
        except ValueError:
            raise ValueError('数量须为整数；限价和止损单须填写数字价格') from None
        if op=='submit':
            return (side,kind,qty,price)
        if (kind,side)!=(old['kind'],old['side']):
            raise ValueError('改单仅替换剩余数量／指定价；换方向或类型请先确认撤单，再提交新单')
        return (old['id'],qty,price)

    def _identity(self):
        lab=self.lab
        mode,code=lab._mode_code()
        p=lab.practice
        if p is None or (mode,code)!=(p.mode,p.meta['code']):
            raise ValueError('先打开对应模式和标的的独立练习账户')
        return (mode,code,p.meta['id'],p.account.date,lab.revision)

    def preview(self,op):
        self.invalidate()
        identity=self._identity()
        p=self.lab.practice
        if len(p.actions)>=1000:raise ValueError('此练习最多 1000 笔操作')
        args=self._args(op)
        x=p.account.preview(op,*args)
        before=x['old']; side=name(SIDES,x['side']);kind=name(KINDS,x['kind'])
        old='' if before is None else f"原单 #{before['id']}，已成 {before['quantity']-before['remaining']}、待成 {before['remaining']}。"
        if op=='cancel':
            details=f"撤销剩余 {x['quantity']} 股；已成交部分与手续费不变。"
        else:
            action='新单' if op=='submit' else '撤旧余量、重新排队'
            details=(f"{action}：{side}{kind} {x['quantity']} 股；参考价 {x['reference']:.4f}，"
                     f"参考金额 {x['notional']:.2f}，按该价预计手续费 {x['fee']:.2f}。"
                     f"仅按现有资金/仓位可承担 {x['eligible_at_reference']} 股，未扣其他挂单。"
                     "不预知下根价格；含滑点的实际成交取决于后续已确认日线与单柱上限。")
            if op=='amend' and before['kind']=='stop' and before['triggered']:
                details+=' 已触发旧止损的余量被撤；新止损重新等待触价。'
        self.note.set(f"{x['symbol']} · 截至 {x['date']} 收盘 · 仅模拟。{old}{details}")
        self.pending=(identity,op,args)
        self.confirm_button.configure(state='normal')

    def confirm(self):
        saved=self.pending
        self.invalidate()  # consume once, including a failed or stale attempt
        if saved is None:raise ValueError('请先重新预览')
        identity,op,args=saved
        if self._identity()!=identity or self._args(op)!=args:
            raise ValueError('练习时点、账户或输入已改变，请重新预览')
        self.lab._change(lambda p:p.command(op,*args))  # CAS rejects concurrent writers
        action={'submit':'提交','amend':'替换','cancel':'撤销'}[op]
        self.note.set(f'已{action}独立模拟委托；可在订单轨迹中核对，未向券商发单。')


class PracticeRisk:
    def __init__(self, lab, tab):
        self.lab=lab
        self.summary=tk.StringVar(tab,'')
        ttk.Label(tab,textvariable=self.summary,wraplength=900).pack(fill='x')
        self.chart=tk.Canvas(tab,height=125,bg=CHART_BG,highlightthickness=0)
        self.chart.pack(fill='both',expand=True,pady=3)
        self.chart.bind('<Configure>',lambda _:self.draw())
        row=ttk.Frame(tab);row.pack(fill='x')
        lab._button(row,'导出已见权益 CSV',self.export)

    def draw(self):
        self.chart.delete('all')
        p=self.lab.practice
        if not p:
            self.summary.set('先打开独立练习账户。')
            return
        marks=p.marks;last=marks[-1]
        self.summary.set(f"截至 {last['date']} 收盘：净盈亏 {last['net_pnl']:+.2f}，"
                         f"浮动毛盈亏 {last['unrealized_gross']:+.2f}，已实现毛盈亏 {p.account.realized:+.2f}，"
                         f"累计费用 {p.account.fees:.2f}；当前回撤 {last['drawdown_pct']:.2f}%，"
                         f"自建账最大收盘回撤 {p.max_drawdown:.2f}%。图面最近 {min(220,len(marks))} 根。")
        visible=marks[-220:]
        w=max(60,self.chart.winfo_width());h=max(50,self.chart.winfo_height())
        values=[m['equity'] for m in visible]
        lo,hi=min(values),max(values)
        self.chart.create_text(3,3,text=f'{hi:.2f}',anchor='nw',fill='#cfdbed')
        self.chart.create_text(3,h-3,text=f'{lo:.2f}',anchor='sw',fill='#cfdbed')
        pts=[(60+max(1,w-65)*i/max(1,len(values)-1),
              6+max(1,h-12)*(.5 if hi==lo else (hi-v)/(hi-lo))) for i,v in enumerate(values)]
        if len(pts)>1:
            self.chart.create_line(*(c for point in pts for c in point),fill='#8eb7ff',width=2)
        else:
            x,y=pts[0];self.chart.create_oval(x-2,y-2,x+2,y+2,fill='#8eb7ff',outline='')

    def export(self):
        p=self.lab.practice
        if p is None:raise ValueError('先打开独立练习账户')
        path=filedialog.asksaveasfilename(parent=self.lab,defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if not path:return
        with open(path,'w',encoding='utf-8-sig',newline='') as out:
            w=csv.writer(out)
            prefix=(p.meta['code'],p.mode,p.meta['id'],p.meta['source'],p.meta['adjustment'],p.meta['sha256'])
            w.writerow(('code','mode','snapshot_id','source','adjustment','snapshot_sha256',*p.marks[0]))
            for row in p.marks:w.writerow((*prefix,*row.values()))
