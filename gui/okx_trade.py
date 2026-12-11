"""Session-only OKX account and manual spot order ticket."""
from concurrent.futures import ThreadPoolExecutor
import re
import tkinter as tk
from tkinter import messagebox

import ttkbootstrap as ttk

from workbench.okx_public_demo import public_demo_check
from workbench.okx_spot import Credentials, HOSTS, OKXClient, OKXError, OrderUnconfirmed


class OKXTradeDialog(tk.Toplevel):
    PUBLIC_KIND = 'SPOT'

    def __init__(self, parent, *, client_factory=OKXClient):
        super().__init__(parent)
        self.title('OKX · BTC/USDT 现货')
        self.transient(parent.winfo_toplevel())
        self.columnconfigure(0, weight=1)
        self._client_factory = client_factory
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='okx-ticket')
        self._client = self._rules = self._future = self._unconfirmed = None
        self._uid = ''
        self._mode = '模拟'
        self.environment = tk.StringVar(self, '模拟')
        self.region = tk.StringVar(self, '全球')
        self.side = tk.StringVar(self)
        self.price, self.quantity, self.client_id = (tk.StringVar(self) for _ in range(3))
        self.status = tk.StringVar(self, '输入 OKX API 凭据连接账户。凭据仅用于本次会话。')
        self.public_note = tk.StringVar(self)
        self._public_source = None
        self._build()
        self._reset_public()
        self.environment.trace_add('write', self._reset_public)
        self.region.trace_add('write', self._reset_public)
        self._paint()
        self.protocol('WM_DELETE_WINDOW', self._close)
        self.bind('<Escape>', lambda _event: self._close())
        self.bind('<Destroy>', self._destroyed, add='+')

    def _build(self):
        account = ttk.Labelframe(self, text='OKX 账户', padding=12)
        account.grid(row=0, column=0, sticky=tk.EW, padx=12, pady=(12, 6))
        account.columnconfigure(1, weight=1)
        self._selectors = []
        for row, caption, variable, options in (
            (0, '环境', self.environment, ('模拟', '实盘')),
            (1, '账户地区', self.region, tuple(HOSTS)),
        ):
            ttk.Label(account, text=caption).grid(row=row, column=0, sticky=tk.W, pady=3)
            selector = ttk.Combobox(account, textvariable=variable, values=options, state='readonly')
            selector.grid(row=row, column=1, sticky=tk.EW, padx=(12, 0))
            self._selectors.append(selector)
        self._credentials = []
        for row, label in enumerate(('API Key', 'Secret Key', 'API Passphrase'), 2):
            ttk.Label(account, text=label).grid(row=row, column=0, sticky=tk.W, pady=3)
            entry = ttk.Entry(account, show='•', width=32)
            entry.grid(row=row, column=1, sticky=tk.EW, padx=(12, 0))
            self._credentials.append(entry)
        self.public_button = ttk.Button(account, text='模拟公开预检（免凭据）', command=self._check_public)
        self.public_button.grid(row=5, column=0, sticky=tk.W, pady=(6, 0))
        ttk.Label(account, textvariable=self.public_note, wraplength=480, justify='left').grid(
            row=6, column=0, columnspan=2, sticky='w', pady=(5, 0))
        self.connect_button = ttk.Button(account, text='连接账户', command=self._connect)
        self.connect_button.grid(row=5, column=1, sticky=tk.E, pady=(6, 0))

        self._build_ticket()

        receipt = ttk.Frame(self, padding=(12, 4, 12, 12))
        receipt.grid(row=2, column=0, sticky=tk.EW)
        receipt.columnconfigure(1, weight=1)
        ttk.Label(receipt, text='客户订单号').grid(row=0, column=0, sticky=tk.W)
        self.receipt_entry = ttk.Entry(receipt, textvariable=self.client_id, width=34)
        self.receipt_entry.grid(row=0, column=1, sticky=tk.EW, padx=7)
        self.lookup_button = ttk.Button(receipt, text='查订单', command=self._lookup)
        self.lookup_button.grid(row=0, column=2)
        ttk.Label(receipt, textvariable=self.status, wraplength=440, justify=tk.LEFT).grid(
            row=1, column=0, columnspan=3, sticky=tk.W, pady=(8, 0))

    def _build_ticket(self):
        ticket = ttk.Labelframe(self, text='BTC/USDT 现货限价单', padding=12)
        ticket.grid(row=1, column=0, sticky=tk.EW, padx=12, pady=6)
        ticket.columnconfigure(1, weight=1)
        sides = ttk.Frame(ticket)
        sides.grid(row=0, column=1, sticky=tk.W)
        self._order_inputs = []
        for label, value in (('买入', 'buy'), ('卖出', 'sell')):
            button = ttk.Radiobutton(sides, text=label, variable=self.side, value=value)
            button.pack(side=tk.LEFT, padx=(0, 12))
            self._order_inputs.append(button)
        for row, label, variable in ((1, '限价（USDT）', self.price), (2, '数量（BTC）', self.quantity)):
            ttk.Label(ticket, text=label).grid(row=row, column=0, sticky=tk.W, pady=3)
            entry = ttk.Entry(ticket, textvariable=variable)
            entry.grid(row=row, column=1, sticky=tk.EW, padx=(12, 0))
            self._order_inputs.append(entry)
        self.review_button = ttk.Button(ticket, text='核对订单…', command=self._confirm_order)
        self.review_button.grid(row=3, column=1, sticky=tk.E, pady=(6, 0))
        self._order_inputs.append(self.review_button)

    def _paint(self):
        idle = self._future is None
        connected = self._rules is not None
        for selector in self._selectors:
            selector.configure(state='readonly' if idle and not connected else 'disabled')
        for entry in self._credentials:
            entry.configure(state='normal' if idle and not connected else 'disabled')
        self.public_button.configure(state='normal' if idle and not connected and not self._unconfirmed
                                     and self.environment.get() == '模拟' else 'disabled')
        self.connect_button.configure(text='断开账户' if connected else '连接账户',
                                      state='normal' if idle and not self._unconfirmed else 'disabled')
        for widget in self._order_inputs:
            widget.configure(state='normal' if idle and connected and not self._unconfirmed else 'disabled')
        self.lookup_button.configure(state='normal' if idle and connected else 'disabled')
        self.receipt_entry.configure(state='normal' if idle and connected and not self._unconfirmed else 'readonly')

    def _reset_public(self, *_unused):
        self._public_source = None
        text = ('只读取当前地区的公开规格与一次报价，不连接账户，不下单。'
                if self.environment.get() == '模拟' else '公开预检仅限模拟；不会改用实盘或另一个地区。')
        self.public_note.set(text)
        self._paint()

    def _check_public(self):
        if (self.environment.get() != '模拟' or self._future is not None or self._client is not None
                or self._rules is not None or self._unconfirmed):
            return
        region, kind = self.region.get(), self.PUBLIC_KIND
        self._public_source = (region, self.environment.get())
        self.public_note.set('正在读取所选地区的模拟公开规格与报价…')
        self._start('public', lambda: public_demo_check(region, kind), '仅查询模拟公开数据，不连接账户。')

    def _connect(self):
        if self._future is not None or self._unconfirmed:
            return
        if self._rules is not None:
            self._client = self._rules = None
            self._uid = ''
            for value in (self.side, self.price, self.quantity, self.client_id):
                value.set('')
            self.status.set('已断开 OKX 账户')
            self._paint()
            return
        try:
            credentials = Credentials(*(entry.get() for entry in self._credentials))
            self._mode = '实盘' if self.environment.get() == '实盘' else '模拟'
            self._client = self._client_factory(credentials, self.region.get(), demo=self._mode == '模拟')
        except (ValueError, KeyError) as error:
            self.status.set(str(error) if isinstance(error, ValueError) else '请选择 OKX 账户地区')
            return
        for entry in self._credentials:
            entry.delete(0, tk.END)
        self._start('connect', self._client.connect, '正在核对 OKX 账户权限和 BTC/USDT 现货规格…')

    def _confirm_order(self):
        if self._future is not None or self._rules is None or self._unconfirmed:
            return
        try:
            order = self._rules.prepare(self.side.get(), self.price.get(), self.quantity.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        environment = self._mode
        side = '买入' if order.side == 'buy' else '卖出'
        accepted = messagebox.askyesno(
            f'确认 OKX {environment}订单',
            f'{environment} · 账户尾号 {self._uid}\n'
            f'BTC/USDT 现货限价{side}\n限价 {order.price:f} USDT\n'
            f'数量 {order.quantity:f} BTC\n委托金额 {order.notional:f} USDT（未计手续费）',
            parent=self, default=messagebox.NO)
        if accepted:
            self.client_id.set(order.client_id)
            self._start('order', lambda: self._client.place_limit(order), f'正在提交 OKX {environment}订单…')

    def _lookup(self):
        if self._future is not None or self._rules is None:
            return
        client_id = self._unconfirmed or self.client_id.get().strip()
        if not re.fullmatch(r'[A-Za-z0-9]{1,32}', client_id):
            self.status.set('请输入有效的客户订单号')
            return
        self.client_id.set(client_id)
        self._start('lookup', lambda: self._client.order_status(client_id), '正在查询 OKX 订单…')

    def _start(self, operation, run, status):
        self.status.set(status)
        self._future = self._executor.submit(run)
        self._paint()
        self.after(75, self._poll, operation)

    def _poll(self, operation):
        if not self._future.done():
            self.after(75, self._poll, operation)
            return
        future, self._future = self._future, None
        if operation == 'public':
            if self._public_source == (self.region.get(), self.environment.get()):
                try:
                    self.public_note.set(future.result())
                except OKXError as error:
                    self.public_note.set(f'模拟公开预检未通过：{error}。账户未连接。')
                except Exception:
                    self.public_note.set('模拟公开预检未通过；未确认公开规格或报价，账户未连接。')
            self.status.set('公开预检结束；未核验账户权限、费率或模拟交易资格。')
            self._paint()
            return
        try:
            result = future.result()
        except OKXError as error:
            if operation == 'connect':
                self._client = None
            if operation == 'order' and isinstance(error, OrderUnconfirmed):
                self._unconfirmed = self.client_id.get()
            suffix = '。请先查询客户订单号，核对前暂停下单。' if self._unconfirmed else ''
            self.status.set(str(error) + suffix)
        except Exception:
            if operation == 'order':
                self._unconfirmed = self.client_id.get()
            elif operation == 'connect':
                self._client = None
            self.status.set('操作未完成。请先查询客户订单号。' if self._unconfirmed else '操作未完成，请稍后重试。')
        else:
            if operation == 'connect':
                self._uid, self._rules = result
                self.status.set(f'已连接 OKX {self._mode} · 账户尾号 {self._uid}')
            elif operation == 'order':
                self.side.set('')
                self.price.set('')
                self.quantity.set('')
                self.status.set(f'OKX 已受理 · 订单号 {result}。点击「查订单」查看成交状态。')
            else:
                self._unconfirmed = None
                order_id, state = result
                self.status.set(f'OKX {state} · 订单号 {order_id}')
        self._paint()

    def _close(self):
        if self._future is not None:
            return
        if self._unconfirmed and not messagebox.askyesno(
            '订单回执未确认', f'请保留客户订单号 {self._unconfirmed}。关闭窗口后可在 OKX 核对。关闭窗口？',
            parent=self, default=messagebox.NO):
            return
        self.destroy()

    def _destroyed(self, event):
        if event.widget is self:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._client = None
