"""Independent OKX perpetual chart, account tables and confirmed order ticket."""
from datetime import datetime
from decimal import Decimal
import math
import tkinter as tk
from tkinter import messagebox

import ttkbootstrap as ttk

from .okx_trade import OKXTradeDialog
from workbench.okx_spot import Credentials, OKXError, OrderUnconfirmed
from workbench.okx_swap import ACTIONS, INSTRUMENT, SwapClient, price_lines

MARGINS = {'逐仓': 'isolated', '全仓': 'cross'}
KINDS = {'市价': 'market', '限价': 'limit'}


class SwapTradeDialog(OKXTradeDialog):
    PUBLIC_KIND = 'SWAP'

    def __init__(self, parent, *, client_factory=SwapClient):
        self._snapshot = None
        self._candles = []
        self._confirming = False
        super().__init__(parent, client_factory=client_factory)
        self.title(f'OKX · {INSTRUMENT} 永续')
        self.geometry('1140x760')
        self.minsize(900, 640)
        self.status.set('选择账户环境并连接。API 凭据仅留在本次会话。')

    def _build(self):
        # Share the existing masked credentials and receipt controls.
        super()._build()
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=3)
        self.rowconfigure(3, weight=1)
        self.grid_slaves(row=0, column=0)[0].grid_configure(columnspan=2)
        self.grid_slaves(row=2, column=0)[0].grid_configure(columnspan=2)

        chart = ttk.Labelframe(self, text=f'{INSTRUMENT} · OKX · USDT', padding=8)
        chart.grid(row=1, column=0, sticky='nsew', padx=12, pady=6)
        controls = ttk.Frame(chart)
        controls.pack(fill='x')
        self.period = tk.StringVar(self, '15m')
        period = ttk.Combobox(controls, values=('1m', '15m', '1H', '4H', '1D'),
                              textvariable=self.period, state='readonly', width=6)
        period.pack(side='left')
        period.bind('<<ComboboxSelected>>', lambda _event: self._refresh())
        ttk.Button(controls, text='刷新行情与账户', command=self._refresh).pack(side='left', padx=8)
        self.chart = tk.Canvas(chart, background='#101826', highlightthickness=0, height=210)
        self.chart.pack(fill='both', expand=True, pady=(6, 0))
        self.chart.bind('<Configure>', lambda _event: self._draw_chart())
        self._build_tables()

    def _build_ticket(self):
        ticket = ttk.Labelframe(self, text='永续委托', padding=10)
        ticket.grid(row=1, column=1, sticky='nsew', padx=(0, 12), pady=6)
        ticket.columnconfigure(1, weight=1)
        self.side.set('开多')
        self.margin = tk.StringVar(self, '逐仓')
        self.kind = tk.StringVar(self, '限价')
        self.tp = tk.StringVar(self)
        self.sl = tk.StringVar(self)
        self._order_inputs = []
        self._choices = []
        fields = (
            ('方向', self.side, tuple(ACTIONS)), ('保证金', self.margin, tuple(MARGINS)),
            ('类型', self.kind, tuple(KINDS)), ('数量（张）', self.quantity, ()),
            ('限价（USDT）', self.price, ()), ('止盈触发价', self.tp, ()), ('止损触发价', self.sl, ()),
        )
        for row, (label, variable, options) in enumerate(fields):
            ttk.Label(ticket, text=label).grid(row=row, column=0, sticky='w', pady=3)
            if options:
                entry = ttk.Combobox(ticket, textvariable=variable, values=options, width=12)
                self._choices.append(entry)
            else:
                entry = ttk.Entry(ticket, textvariable=variable, width=12)
            entry.grid(row=row, column=1, sticky='ew', padx=(8, 0))
            self._order_inputs.append(entry)
        ttk.Label(ticket, text='触发价留空即关闭，按最新价触发市价单。', wraplength=220).grid(
            row=7, column=0, columnspan=2, sticky='w', pady=4)
        self.review_button = ttk.Button(ticket, text='核对订单…', command=self._confirm_order)
        self.review_button.grid(row=8, column=1, sticky='e')
        self._order_inputs.append(self.review_button)

    def _build_tables(self):
        tabs = ttk.Notebook(self)
        tabs.grid(row=3, column=0, columnspan=2, sticky='nsew', padx=12, pady=(0, 12))
        self.tables = {}
        for key, label, headings in (
            ('positions', '持仓', ('方向', '保证金', '张数', 'BTC', '开仓均价', '杠杆', '未实现盈亏 (USDT)', '盈亏率')),
            ('orders', '当前订单', ('订单号', '类型', '方向', '张数', '限价 / 触发价', '止盈', '止损', '状态')),
            ('history', '订单历史（最近一页）', ('订单号', '类型', '方向', '张数', '委托价', '成交均价', '成交张数', '状态')),
        ):
            pane = ttk.Frame(tabs)
            tabs.add(pane, text=label)
            table = ttk.Treeview(pane, columns=tuple(range(len(headings))), show='headings', height=5)
            for index, heading in enumerate(headings):
                table.heading(index, text=heading)
                table.column(index, width=104, anchor='center')
            scrollbar = ttk.Scrollbar(pane, orient='vertical', command=table.yview)
            table.configure(yscrollcommand=scrollbar.set)
            scrollbar.pack(side='right', fill='y')
            table.pack(fill='both', expand=True)
            self.tables[key] = table

    def _paint(self):
        super()._paint()
        if self._future is None and self._rules is not None and not self._unconfirmed:
            for input_widget in self._choices:
                input_widget.configure(state='readonly')

    def _connect(self):
        if self._future is not None or self._unconfirmed or self._confirming:
            return
        if self._rules is not None:
            self._client = self._rules = self._snapshot = None
            self._uid = ''
            self._candles = []
            for variable in (self.price, self.quantity, self.tp, self.sl, self.client_id):
                variable.set('')
            self._render_snapshot()
            self._paint()
            self.status.set('已断开 OKX 永续账户')
            return
        try:
            credentials = Credentials(*(entry.get() for entry in self._credentials))
            self._mode = '实盘' if self.environment.get() == '实盘' else '模拟'
            self._client = self._client_factory(credentials, self.region.get(), demo=self._mode == '模拟')
        except (ValueError, KeyError):
            self.status.set('请检查账户地区及 API 凭据')
            return
        for entry in self._credentials:
            entry.delete(0, tk.END)
        self._start('connect', self._client.connect, '正在核对 OKX 永续账户和合约规格…')

    def _confirm_order(self):
        if self._future is not None or self._rules is None or self._unconfirmed or self._confirming:
            return
        try:
            order = self._rules.prepare(self._position_mode, self.side.get(), MARGINS[self.margin.get()],
                                        KINDS[self.kind.get()], self.quantity.get(), self.price.get(),
                                        self.tp.get(), self.sl.get())
        except (ValueError, KeyError) as error:
            self.status.set(str(error) if isinstance(error, ValueError) else '请选择委托类型及保证金模式')
            return
        client = self._client
        self._confirming = True
        try:
            accepted = messagebox.askyesno(
                f'确认 OKX {self._mode}订单',
                f'{self._mode} · 账户尾号 {self._uid}\n{INSTRUMENT} · {order.action} · '
                f'{self.margin.get()} · {self.kind.get()}\n'
                f"数量 {order.payload['sz']} 张（{order.btc:f} BTC）\n"
                f"价格 {order.payload.get('px', '市价')}\n"
                f"止盈 {self.tp.get().strip() or '关闭'} · 止损 {self.sl.get().strip() or '关闭'}\n"
                '使用 OKX 账户当前杠杆。确认仅提交此笔委托。',
                parent=self, default=messagebox.NO,
            )
        finally:
            self._confirming = False
        if (accepted and self.winfo_exists() and self._client is client
                and self._future is None and not self._unconfirmed):
            self.client_id.set(order.client_id)
            self._start('order', lambda: client.place(order), f'正在提交 OKX {self._mode}永续委托…')

    def _refresh(self, *, receipt=None):
        if self._rules is None or self._future is not None or self._confirming:
            return
        client = self._client
        period = self.period.get()

        def load():
            snapshot = client.account_snapshot()
            try:
                candles = parse_candles(client.candles(period))
            except (OKXError, ValueError, IndexError, OverflowError, OSError):
                candles = []
            return snapshot, candles, period, receipt

        status = receipt or '正在读取合约行情、持仓和订单…'
        self._start('refresh', load, status)

    def _poll(self, operation):
        if operation == 'public':
            return super()._poll(operation)
        if not self._future.done():
            self.after(75, self._poll, operation)
            return
        future, self._future = self._future, None
        try:
            result = future.result()
        except Exception as error:
            if operation == 'connect':
                self._client = None
            if operation == 'order' and (isinstance(error, OrderUnconfirmed) or not isinstance(error, OKXError)):
                self._unconfirmed = self.client_id.get()
            if operation == 'refresh':
                self._snapshot, self._candles = None, []
                self._render_snapshot()
            message = str(error) if isinstance(error, OKXError) else 'OKX 操作未完成'
            self.status.set(message + self._pending_message())
        else:
            if operation == 'connect':
                self._uid, self._position_mode, self._rules = result
                self.status.set(f'已连接 OKX {self._mode} · 账户尾号 {self._uid}')
                self._refresh(receipt=self.status.get())
            elif operation == 'refresh':
                self._snapshot, self._candles, period, receipt = result
                self._render_snapshot()
                if period != self.period.get():
                    self._refresh(receipt=self.status.get())
                else:
                    prefix = receipt or f'OKX {self._mode} · 账户尾号 {self._uid}'
                    self.status.set(f'{prefix} · '
                                    + ('行情和账户已更新' if self._candles else '账户已更新，行情暂不可用')
                                    + self._pending_message())
            elif operation == 'order':
                for variable in (self.price, self.quantity, self.tp, self.sl):
                    variable.set('')
                self._refresh(receipt=f'OKX 已受理 · 订单号 {result}，可查订单核对成交')
            else:
                self._unconfirmed = None
                order_id, state = result
                self.status.set(f'OKX {state} · 订单号 {order_id}')
        self._paint()

    def _pending_message(self):
        return '。请查客户订单号，核对前暂停下单。' if self._unconfirmed else ''

    def _close(self):
        if not self._confirming:
            super()._close()

    def _render_snapshot(self):
        for table in self.tables.values():
            table.delete(*table.get_children())
        if self._snapshot:
            for key, values in table_rows(self._snapshot, self._rules):
                self.tables[key].insert('', 'end', values=values)
        self._draw_chart()

    def _draw_chart(self):
        canvas = self.chart
        canvas.delete('all')
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 200 or height < 80:
            return
        lines = []
        for label, value, color in price_lines(self._snapshot or {'positions': [], 'orders': [], 'algos': []}):
            try:
                price = float(value or 0)
            except (ValueError, TypeError):
                continue
            if math.isfinite(price) and price > 0:
                lines.append((price, label, color))
        prices = [price for price, _, _ in lines]
        for _, _, high, low, _ in self._candles:
            prices.extend((high, low))
        if not prices:
            canvas.create_text(width / 2, height / 2, text='暂无合约行情', fill='#c6d2e4')
            return
        low, high = min(prices), max(prices)
        span = high - low or 1
        right = width - 150
        decimals = max(0, -self._rules.tick.normalize().as_tuple().exponent) if self._rules else 1

        def y(price):
            return 12 + (high - price) / span * (height - 42)

        step = (right - 16) / max(len(self._candles), 1)
        for index, (stamp, opening, maximum, minimum, close) in enumerate(self._candles):
            x = 12 + (index + .5) * step
            color = '#51c8a3' if close >= opening else '#f27e8c'
            canvas.create_line(x, y(maximum), x, y(minimum), fill=color)
            top, bottom = sorted((y(opening), y(close)))
            canvas.create_rectangle(x - step / 3, top, x + step / 3, max(top + 1, bottom),
                                    fill=color, outline='')
            if index in (0, len(self._candles) - 1):
                canvas.create_text(x, height - 12, anchor='w' if index == 0 else 'e',
                                   text=stamp, fill='#a9b9cc')
        label_y = 0
        for price, label, color in sorted(lines, reverse=True):
            line_y = y(price)
            label_y = max(line_y, label_y + 14)
            canvas.create_line(8, line_y, right, line_y, fill=color, dash=(4, 3))
            canvas.create_text(right + 3, label_y, anchor='w', text=f'{label} {price:.{decimals}f}', fill=color)


def parse_candles(rows):
    candles = []
    for row in reversed(rows):
        stamp = datetime.fromtimestamp(int(row[0]) / 1000).strftime('%m-%d %H:%M')
        prices = tuple(float(value) for value in row[1:5])
        if len(prices) != 4 or not all(math.isfinite(price) and price > 0 for price in prices):
            raise ValueError('K 线数据无效')
        candles.append((stamp, *prices))
    return candles


def table_rows(snapshot, contract):
    for row in snapshot['positions']:
        size = Decimal(row.get('pos') or '0')
        if size:
            direction = row.get('posSide')
            if direction == 'net':
                direction = 'long' if size > 0 else 'short'
            ratio = row.get('uplRatio')
            yield 'positions', (
                {'long': '多', 'short': '空'}.get(direction, direction),
                {'isolated': '逐仓', 'cross': '全仓'}.get(row.get('mgnMode'), '—'),
                f'{abs(size):f}', f'{contract.btc(abs(size)):f}', row.get('avgPx'),
                f"{row['lever']}×" if row.get('lever') else '—', row.get('upl'),
                f'{Decimal(ratio):.2%}' if ratio else '—',
            )
    for row in snapshot['orders'] + snapshot['algos']:
        legs = row.get('attachAlgoOrds') or [row]
        tp = ', '.join(leg['tpTriggerPx'] for leg in legs if leg.get('tpTriggerPx'))
        sl = ', '.join(leg['slTriggerPx'] for leg in legs if leg.get('slTriggerPx'))
        yield 'orders', (row.get('ordId') or row.get('algoId'), row.get('ordType'), row.get('side'),
                         row.get('sz'), row.get('px') or row.get('triggerPx'), tp, sl, row.get('state'))
    for row in snapshot['history']:
        yield 'history', tuple(row.get(key) for key in
                               ('ordId', 'ordType', 'side', 'sz', 'px', 'avgPx', 'accFillSz', 'state'))
