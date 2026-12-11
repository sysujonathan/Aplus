"""Active-pane entry to immutable daily-close spread analysis, not order entry."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import tkinter as tk
from tkinter import filedialog, ttk

from .background_status import LatestRefresh, display_store
from workbench.spread_study import export_envelope, export_spread, last_close_day, parse_formula, read_spread


def research_instant(value):
    raw = datetime.fromisoformat(value)
    if len(value) == 10:
        raw = raw.replace(hour=15)
    return raw if raw.tzinfo is not None else raw.replace(tzinfo=ZoneInfo('Asia/Shanghai'))


def active_context(controls):
    idx = controls.grid._active_slot
    if not 0 <= idx < len(controls.grid._slots):
        raise ValueError('没有活动图格')
    host = controls.grid._slots[idx]._embedded
    s = controls.states.get(idx, {})
    if not host or not host.ready() or s.get('token') != host.token or not s.get('identity'):
        raise ValueError('请先等待活动图格就绪')
    if s.get('externalMarket') or s.get('timeframe') != 'daily':
        raise ValueError('公式研究目前只从人民币 A 股日线进入')
    if s.get('replayUnavailable') or s.get('replayPlaying'):
        raise ValueError('请先暂停回放并选定有已收盘数据的图格')
    blind = bool(s.get('replay') or s.get('replayFollower'))
    clock = s.get('researchClock') if blind else s.get('asof')
    if not clock:
        raise ValueError('本图没有可核对的截止时间')
    # A displayed temporary price or a chart day in the future is not an EOD bar.
    if not blind:
        clock = min(last_close_day(clock), last_close_day(datetime.now(ZoneInfo('Asia/Shanghai')))).isoformat()
    return idx, s['token'], s['identity'], s['symbol'], s['dataSource'], s['dataAdjustment'], clock, blind


def pane_clocks(controls):
    rows = []
    for idx, slot in enumerate(controls.grid._slots):
        s = controls.states.get(idx, {})
        host = slot._embedded
        if not host or not host.ready() or s.get('token') != host.token:
            rows.append((idx+1,'','','图格未就绪','',''))
            continue
        role = ('联动跟随' if s.get('replayFollower') else '主图回放' if s.get('replay') else '非回放')
        value = ('此时点无可用柱' if s.get('replayUnavailable') else
                 (s.get('researchVisibleDate') or '无已确认柱') if role != '非回放' else '')
        rows.append((idx+1,s.get('symbol',''),s.get('timeframe',''),role,s.get('researchClock') or '',value))
    return rows


def show_clocks(controls):
    win = tk.Toplevel(controls.grid)
    win.title('各图格回放时点')
    cols = ('图格','标的','周期','模式','请求时钟','可见柱标签')
    table = ttk.Treeview(win,columns=cols,show='headings',height=min(9,len(controls.grid._slots)) or 1)
    for title,width in zip(cols,(45,95,75,100,175,190)):
        table.heading(title,text=title)
        table.column(title,width=width)
    table.pack(fill='both',expand=True)
    timer = None
    def refresh():
        nonlocal timer
        table.delete(*table.get_children())
        for row in pane_clocks(controls):
            table.insert('', 'end', values=row)
        timer = win.after(350,refresh)
    def destroy(event):
        if event.widget is win and timer is not None:
            win.after_cancel(timer)
    win.bind('<Destroy>',destroy,add='+')
    refresh()
    return win


def open_spread(controls):
    try:
        ctx = active_context(controls)
    except (ValueError, KeyError) as exc:
        controls.caption.set(str(exc))
        return None
    return SpreadDialog(controls, ctx)


class SpreadDialog:
    def __init__(self, controls, ctx):
        self.controls, self.ctx = controls, ctx
        self.store = display_store(controls.store)
        self.worker = LatestRefresh(self._load)
        self.study = None
        self.top = tk.Toplevel(controls.grid)
        self.top.title('公式价差研究 · 已确认收盘与日线包络')
        self.top.geometry('980x630')
        bar = ttk.Frame(self.top, padding=8)
        bar.pack(fill='x')
        self.text = tk.StringVar(self.top, value=ctx[3])
        ttk.Label(bar, text='公式').pack(side='left')
        self.entry = ttk.Entry(bar, textvariable=self.text)
        self.entry.pack(side='left', fill='x', expand=True)
        self.entry.bind('<Return>', lambda _e:self.run())
        for label, cmd in [('计算',self.run),('附到图格',self.attach),('保存配方',self.pin),('复现配方',self.reopen),('收盘 CSV',self.export),('估界 CSV',lambda:self.export(True))]:
            ttk.Button(bar, text=label, command=cmd).pack(side='left')
        ttk.Label(self.top, text=f'实际来源：{ctx[4]} · {ctx[5]} · 人民币 · 上界 {ctx[6]} · '
                  + ('盲回放，仅用当时已登记的快照' if ctx[7] else '仅本机正式日线，不含实时参考')).pack(anchor='w', padx=10)
        ttk.Label(self.top, text='例：(sh.600000 - 2 * sz.000001) / sz.000002。下界／上界取自各腿已收盘日线，不是逐笔合成高低或成交价。缺腿／分母跨零不估界。').pack(anchor='w', padx=10)
        self.status = tk.StringVar(self.top, value='输入公式后计算；只有已登记快照的 A 股可用。')
        ttk.Label(self.top, textvariable=self.status, wraplength=780).pack(anchor='w', padx=10)
        self.canvas = tk.Canvas(self.top, bg='#151923', width=760, height=230, highlightthickness=0)
        self.canvas.pack(fill='x', padx=10, pady=5)
        self.canvas.bind('<Configure>', lambda _e:self.plot())
        box = ttk.Frame(self.top)
        box.pack(fill='both', expand=True, padx=10, pady=4)
        self.table = ttk.Treeview(box, columns=('day','opened','value','low','high','status'),show='headings')
        for key,name,width in zip(self.table['columns'],
                ('交易日','各腿开盘代入','合成收盘','估算下界','估算上界','说明（非实际高低）'),(95,94,94,94,94,280)):
            self.table.heading(key,text=name)
            self.table.column(key,width=width,minwidth=55,stretch=(key=='status'))
        scroll = ttk.Scrollbar(box, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.table.pack(side='left', fill='both', expand=True)
        self.top.bind('<Destroy>', self._destroy, add='+')
        self.tick = self.top.after(100, self.poll)
        self.entry.focus_set()

    def _destroy(self, event):
        if event.widget is self.top:
            self.worker.close()
            if self.tick is not None:
                self.top.after_cancel(self.tick)
                self.tick = None

    def valid(self):
        try:
            if active_context(self.controls) == self.ctx:
                return True
        except (ValueError, KeyError):
            pass
        self.controls.caption.set('图格、行情口径或回放时钟已改变；请重新打开公式研究')
        self.top.destroy()
        return False

    def _load(self, args, check):
        formula, cutoff, pinned = args
        return read_spread(self.store, formula, self.ctx[4], self.ctx[5], cutoff, check,
                           pinned=pinned, replay=self.ctx[7])

    def run(self, pinned=None, cutoff=None):
        if not self.valid():
            return
        self.worker.invalidate()
        self.study = None
        self.table.delete(*self.table.get_children())
        self.canvas.delete('all')
        try:
            formula = parse_formula(self.text.get())
            self.worker.submit((formula.label, cutoff or self.ctx[6], pinned))
            self.status.set('读取并核对本地快照…')
        except ValueError as exc:
            self.status.set(str(exc))

    def poll(self):
        self.tick = None
        if not self.valid():
            return
        reply = self.worker.poll()
        if reply:
            _, _args, study, error = reply
            if error:
                self.status.set(str(error))
            else:
                self.study = study
                good = sum(row[1] is not None for row in study.rows)
                self.status.set(f'{study.id} · {good}/{len(study.rows)} 日有共同收盘 · 下表与曲线显示最近 500 条，导出保留全部')
                def display(x):
                    return '' if x is None else format(x,'.10g')
                for row,band in reversed(list(zip(study.rows[-500:],study.bounds[-500:],strict=True))):
                    opened,low,high,note = band
                    why = row[2] + '；' + note if row[2] != '已对齐收盘' and row[2] != note else note
                    self.table.insert('', 'end', values=(row[0],display(opened),display(row[1]),
                                                         display(low),display(high),why))
                self.plot()
        self.tick = self.top.after(120, self.poll)

    def plot(self):
        if not self.study:
            return
        c = self.canvas
        c.delete('all')
        rows = self.study.rows[-500:]
        vals = [r[1] for r in rows if r[1] is not None]
        if not vals:
            c.create_text(20, 20, anchor='w', fill='#d5dadf', text='没有可画的共同收盘，不连接缺口')
            return
        lo, hi = min(vals), max(vals)
        w, h = max(90,c.winfo_width()), max(70,c.winfo_height())
        c.create_text(4, 10, text=f'{hi:.6g}', anchor='w', fill='#b0b4c0')
        c.create_text(4, h-10, text=f'{lo:.6g}', anchor='w', fill='#b0b4c0')
        previous = None
        for i, row in enumerate(rows):
            if row[1] is None:
                previous = None
                continue
            x = 72 + (w - 82) * i / max(1,len(rows)-1)
            # Divide before subtracting to keep opposite, large finite values representable.
            scale = max(abs(hi),abs(lo)) or 1.0
            delta = (hi / scale) - (lo / scale)
            fraction = 0.5 if not delta else (hi / scale - row[1] / scale) / delta
            y = 10 + (h-20)*fraction
            if previous is not None:
                c.create_line(*previous, x, y, fill='#68dec3', width=2)
            else:
                c.create_oval(x-1,y-1,x+1,y+1,outline='#68dec3')
            previous = (x,y)

    def attach(self):
        if not self.valid() or not self.study:
            return False
        s = self.study
        payload = dict(id=s.id,formula=s.formula.label,source=s.source,adjustment=s.adjustment,
                       identity=self.ctx[2],blind=self.ctx[7],clock=self.ctx[6] if self.ctx[7] else None,
                       through=s.cutoff,rows=[list(row[:3]) for row in s.rows[-5000:]])
        ok = self.controls.command('spreadCloseStudy',payload)
        self.status.set('已发送至活动图格，共用横轴、独立纵轴；仅限相同回放时点、来源及普通日线图。'
                        if ok else '图格尚未就绪；请稍后再试')
        return ok

    def export(self, bounds=False):
        if not self.valid() or not self.study:
            return
        name = 'Aplus-公式日线估界.csv' if bounds else 'Aplus-公式日收盘.csv'
        path = filedialog.asksaveasfilename(parent=self.top,defaultextension='.csv',initialfile=name)
        if not self.top.winfo_exists() or not self.valid():
            return
        try:
            writer = export_envelope if bounds else export_spread
            if writer(self.study,path):
                self.status.set(f'已导出 {len(self.study.rows)} 行（含缺口与快照标识）')
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))

    def pin(self):
        if not self.valid() or not self.study:
            return
        path = filedialog.asksaveasfilename(parent=self.top, defaultextension='.json', initialfile='Aplus-公式研究配方.json')
        if not path or not self.top.winfo_exists() or not self.valid():
            return
        s = self.study
        try:
            Path(path).write_text(json.dumps(dict(version=1, formula=s.formula.label, source=s.source,
                adjustment=s.adjustment, cutoff=s.cutoff, clock=s.input_clock, snapshots={sym:k for sym,k,_ in s.snapshots}),
                ensure_ascii=False,indent=2), encoding='utf-8')
            self.status.set('已保存公式和精确快照编号，不含行情或账户数据')
        except OSError as exc:
            self.status.set(str(exc))

    def reopen(self):
        if not self.valid():
            return
        path = filedialog.askopenfilename(parent=self.top,filetypes=[('公式研究配方','*.json')])
        if not path or not self.top.winfo_exists() or not self.valid():
            return
        try:
            with Path(path).open('rb') as stream:
                b = stream.read(16385)
            if len(b) > 16384:
                raise ValueError('配方文件过大')
            p = json.loads(b)
            if not isinstance(p,dict) or p.get('version') != 1 or p.get('source') != self.ctx[4] or p.get('adjustment') != self.ctx[5]:
                raise ValueError('配方版本或行情口径与当前图格不一致')
            if not isinstance(p.get('cutoff'),str) or len(p['cutoff']) != 10 or last_close_day(p['cutoff']) > last_close_day(self.ctx[6]):
                raise ValueError('配方截止日超出当前时钟')
            clock = p.get('clock',p['cutoff'])
            if not isinstance(clock,str) or len(clock)>35 or last_close_day(clock).isoformat()!=p['cutoff']:
                raise ValueError('配方的行情时钟与截止交易日不一致')
            # An earlier intraday replay cannot import a recipe created later on the
            # same day. Comparing dates alone could admit a subsequently obtained vintage.
            if self.ctx[7] and research_instant(clock)>research_instant(self.ctx[6]):
                raise ValueError('配方时钟晚于当前回放点')
            f = parse_formula(p['formula'])
            ids = p['snapshots']
            if not isinstance(ids,dict) or set(ids)!=set(f.legs) or not all(isinstance(k,str) and len(k)==64 for k in ids.values()):
                raise ValueError('快照编号无效')
            self.text.set(f.label)
            self.run(pinned=ids,cutoff=clock)
        except (OSError,TypeError,KeyError,ValueError,RecursionError) as exc:
            self.status.set(f'无法复现：{exc}')
