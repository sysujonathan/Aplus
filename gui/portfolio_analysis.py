"""Local CNY interval explorer. No credential, trading, refresh or write path."""
from datetime import datetime, timedelta
from queue import Empty, Queue
from threading import Thread
from tkinter import StringVar, Canvas, Toplevel
from zoneinfo import ZoneInfo

import ttkbootstrap as ttk

from workbench.portfolio_analysis import account_interval, defaults


def _amount(n):
    return '—' if n is None else f'{n:,.2f}'


def _pct(n):
    return '—' if n is None else f'{n:.2%}'


class PortfolioAnalysis(Toplevel):
    def __init__(self, parent, store, account_id):
        super().__init__(parent)
        self.store, self.account_id = store, account_id
        self.transient(parent.winfo_toplevel())
        self.title('人民币组合 · 收盘区间分析（只读）')
        self.geometry('1080x665')
        self.minsize(770, 460)
        self._result = None
        self._token = 0
        self._poll_id = None
        self.bind('<Destroy>', self._destroyed, add='+')
        header = ttk.Frame(self,padding=8)
        header.pack(fill='x')
        moment = datetime.now(ZoneInfo('Asia/Shanghai'))
        today = (moment.date() if moment.hour >= 19 else (moment.date()-timedelta(days=1))).isoformat()
        try:
            basis = defaults(store,account_id)
        except (OSError, ValueError, KeyError, TypeError):
            basis = None
        self.fields = {}
        for col,(key,label,value,width) in enumerate((
            ('start','基准收盘日',basis[0] if basis else '',13),
            ('opening','该日收盘净资产（元）',str(basis[1]) if basis else '',18),
            ('end','截止收盘日',today,13),('benchmark','可选本地基准代码','',15))):
            ttk.Label(header,text=label).grid(row=0,column=col,sticky='w',padx=4)
            var = StringVar(self,value)
            self.fields[key] = var
            ttk.Entry(header,textvariable=var,width=width).grid(row=1,column=col,sticky='ew',padx=4)
        self.run_button = ttk.Button(header,text='计算',command=self.calculate)
        self.run_button.grid(row=1,column=4,padx=6)
        self.summary = StringVar(self,'日期为 YYYY-MM-DD；基准日视为已收盘，收益从次日起算。无已保存券商基准时请填实测日末资产；本窗口不保存。')
        ttk.Label(self,textvariable=self.summary,wraplength=960,padding=8).pack(fill='x')
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill='both',expand=True,padx=8,pady=4)
        interval = ttk.Frame(self.tabs)
        self.tabs.add(interval,text='区间净资产与回撤')
        self.canvas = Canvas(interval,height=120,bg='#171e28',highlightthickness=0)
        self.canvas.pack(fill='x')
        self.canvas.bind('<Configure>',lambda _e:self._draw())
        self.days = self._table(interval,('日期','日盈亏（元）','外部入出金','日末净资产','当日收益率','区间回撤','依据 / 缺口'))
        exposure = ttk.Frame(self.tabs)
        self.tabs.add(exposure,text='截止日持仓')
        self.holdings = self._table(exposure,('证券','类别','股数','当日不复权价','市值（元）','净资产占比','摊薄浮盈','估值来源'))
        records=ttk.Frame(self.tabs)
        self.tabs.add(records,text='资金与清仓分解')
        self.flows = self._table(records,('类别','项目','金额（元）','口径'))
        ttk.Label(self,text='仅本账户人民币账本。净资产曲线含入出金，不是收益率；日内资金时点不明时不估算区间收益率和最大回撤。'
                  '不使用实时参考价或前一日价格代替截止日估值。',wraplength=975,padding=6).pack(fill='x')

    def _table(self, page, headers):
        frame = ttk.Frame(page); frame.pack(fill='both', expand=True)
        keys = [str(i) for i in range(len(headers))]
        tree = ttk.Treeview(frame, columns=keys, show='headings')
        for i,label in enumerate(headers):
            tree.heading(keys[i],text=label)
            tree.column(keys[i],width=95 if i<len(headers)-1 else 220,minwidth=55,stretch=True)
        scroll=ttk.Scrollbar(frame,command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');tree.pack(side='left',fill='both',expand=True)
        return tree

    def _clear(self):
        self._result = None
        self.canvas.delete('all')
        for tree in (self.days,self.holdings,self.flows):
            tree.delete(*tree.get_children())

    def calculate(self):
        self._clear()
        self._token += 1
        token, result = self._token, Queue(maxsize=1)
        data={k:v.get().strip() for k,v in self.fields.items()}
        try:
            data['opening']=float(data['opening'])
        except ValueError:
            self.summary.set('请输入真实的基准日收盘净资产。')
            return
        calendar=self.master._quote_calendar()
        self.run_button.configure(state='disabled')
        self.summary.set('正在核对本账户的日期、流水和不可变行情快照…')
        def read():
            try:
                answer=account_interval(self.store,self.account_id,**data,calendar=calendar)
            except Exception as exc:
                result.put((None,str(exc)))
            else:
                result.put((answer,None))
        def poll():
            self._poll_id=None
            if token!=self._token or not self.winfo_exists():return
            try:answer,error=result.get_nowait()
            except Empty:
                self._poll_id=self.after(60,poll)
                return
            self.run_button.configure(state='normal')
            if error:
                self.summary.set('计算未完成：'+error)
                return
            self._display(answer)
        Thread(target=read,name='portfolio-readonly',daemon=True).start()
        poll()

    def _destroyed(self,event):
        if event.widget is self:
            self._token+=1
            if self._poll_id is not None:
                self.after_cancel(self._poll_id)
                self._poll_id=None

    def _display(self,result):
        self._result=result
        notes=[result['basis'], '期末资产 '+_amount(result['equity'])+' 元',
               '区间日盈亏合计 '+_amount(result['pnl'])+' 元','收益 '+_pct(result['rate']),
               '最大回撤 '+_pct(result['drawdown'])]
        if result['estimated']:notes.append('含本地估算，不是全段券商确认')
        if result['benchmark']:
            ev=result['benchmark_evidence']
            notes.append(f"基准 {result['benchmark']} "+(_pct(result['benchmark_rate'])+
                         f"（{ev['source']} {ev['adjustment']}，价格变化非全收益）" if ev else '无同源两端精确收盘价'))
        for category in ('gaps','performance_gaps'):
            if result[category]:
                day,why=result[category][0]
                notes.append(f'{day}：{why}'+(f" 等 {len(result[category])} 处" if len(result[category])>1 else ''))
        self.summary.set('  ｜  '.join(notes))
        for row in result['days']:
            self.days.insert('', 'end', values=(row['day'],_amount(row['pnl']),_amount(row['external']),_amount(row['equity']),
                                                _pct(row['daily']),_pct(row['drawdown']),row['origin']+' '+row['notes']))
        for row in result['holdings']:
            ev=row['evidence']
            self.holdings.insert('','end',values=(row['code'],row['asset'],row['quantity'],
                 '—' if row['price'] is None else f"{row['price']:.4f}",_amount(row['value']),_pct(row['weight']),
                 _amount(row['pnl']),ev.get('source','同日不复权快照缺失')+(' · '+ev['snapshot'][:10] if ev else '')))
        for category,value in result['flows'].items():
            self.flows.insert('','end',values=('资金流水',category,_amount(value),'已含在日盈亏或列作外部资金，不重复计入'))
        self.flows.insert('','end',values=('实际成交', '已记费用',_amount(result['fees']),'区间有明细的成交费用，不再从盈亏扣除'))
        for code,value in result['realised'].items():
            self.flows.insert('','end',values=('已清仓',code,_amount(value),'区间清仓的整笔账本盈亏，不等于期间贡献'))
        self._draw()

    def _draw(self):
        self.canvas.delete('all')
        if self._result is None:return
        vals=[self._result['opening'],*[d['equity'] for d in self._result['days']]]
        numeric=[v for v in vals if v is not None]
        lo,hi=min(numeric),max(numeric)
        width,height=max(100,self.canvas.winfo_width()),max(70,self.canvas.winfo_height())
        self.canvas.create_text(6,5,anchor='nw',fill='#c7d5e2',text=f'收盘净资产（人民币，含转账）   最低 {_amount(lo)}  /  最高 {_amount(hi)}')
        prev=None
        for i,v in enumerate(vals):
            if v is None:
                prev=None
                continue
            x=10+(width-20)*i/max(1,len(vals)-1); y=height-12-(height-38)*((v-lo)/(hi-lo) if hi!=lo else .5)
            if prev is None:
                self.canvas.create_oval(x-2,y-2,x+2,y+2,fill='#71cbbd',outline='')
            else:
                self.canvas.create_line(prev[0],prev[1],x,y,fill='#71cbbd',width=2)
            prev=x,y
