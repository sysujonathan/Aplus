"""Local-only market research window. Every tab reads the exact same vintage."""

from __future__ import annotations

import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
import ttkbootstrap as ttk

from workbench.market_explorer import (
    HEADER,
    NUMBERS,
    Snapshot,
    csv_export,
    day,
    expiry_pl,
    financial_series,
    heatmap,
    known_series,
    native_as_code,
    option_chain,
    screen,
)
from workbench.market_explorer_sources import fetch_treasury, local_snapshot, sec_companyfacts, treasury_csv
from workbench.market_explorer_feeds import fetch_cpi, fetch_ecb, news_file
from workbench.market_explorer_filings import overlay_filings
from .background_status import LatestRefresh, display_store

PAGE = 120
BASIC = (
    "id",
    "name",
    "asset",
    "exchange",
    "trade_date",
    "close",
    "change_pct",
    "volume",
    "status",
    "basis",
    "currency",
)
ASSET = {
    "stock": "股票",
    "issuer": "申报主体",
    "etf": "ETF",
    "bond": "债券",
    "index": "指数",
    "crypto": "加密资产",
    "future": "期货",
    "option": "期权",
    "fx": "外汇",
}
LABEL = {
    "financial": "财务",
    "filing": "SEC 正式申报",
    "earnings": "财报事件",
    "dividend": "股息",
    "split": "拆并股",
    "economic": "经济事件",
    "news": "新闻",
    "macro": "宏观",
    "yield": "收益率",
    "option": "期权",
}
DEFAULT = dict(
    query="",
    asset="",
    market="",
    currency="",
    session_date="",
    sort="id",
    desc=False,
    bounds=[],
    columns=list(BASIC),
)
RECORD_COL = (
    ("kind", "类型"),
    ("date", "观察/事件日期"),
    ("id", "标的"),
    ("title", "资料"),
    ("category", "类别"),
    ("value", "公布值"),
    ("estimate", "预期"),
    ("previous", "前值"),
    ("unit", "单位"),
    ("period", "报告期"),
    ("country", "国家"),
    ("importance", "重要性"),
    ("revision", "修订/披露"),
    ("published_at", "发布时间"),
    ("accepted_at", "监管接受时间"),
    ("known_at", "版本可见时间"),
    ("source", "来源"),
)
CHAIN = (
    ("expiry", "到期"),
    ("strike", "执行价"),
    ("side", "方向"),
    ("contract", "合约"),
    ("bid", "买价"),
    ("ask", "卖价"),
    ("last", "成交"),
    ("volume", "成交量"),
    ("open_interest", "持仓量"),
    ("iv_pct", "IV %"),
    ("delta", "Δ"),
    ("gamma", "Γ"),
    ("theta", "Θ"),
    ("vega", "Vega"),
    ("rho", "Rho"),
    ("exercise", "类型"),
    ("currency", "币种"),
)


def fnum(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return f"{value:.7g}"
    return "—" if value is None or value == "" else str(value)


def show_market(page):
    previous = getattr(page, "_market_explorer", None)
    if previous is not None and previous.winfo_exists():
        previous.deiconify()
        previous.lift()
        return previous
    page._market_explorer = MarketDesk(page)
    return page._market_explorer


class MarketDesk(tk.Toplevel):
    def __init__(self, page):
        super().__init__(page)
        self.title("市场研究 · 本机快照")
        self.geometry("1160x740")
        self.minsize(760, 480)
        self.page, self.store = page, getattr(page, "store", None)
        self.snapshot = None
        self.filters = dict(DEFAULT)
        self.rows, self.all_rows, self.record_rows, self.chain_rows, self.legs = [], [], [], [], []
        self.detail_rows = []
        self.focus_event = None
        self.sample = self.record_page = self.chain_page = 0
        self.selected = self.loaded_source = ""
        self.watch_only = tk.BooleanVar(self, False)
        self.event_timezone = tk.StringVar(self, "UTC")
        self.source_path = None
        self.vars = {
            k: tk.StringVar(self, "")
            for k in (
                "status",
                "cutoff",
                "query",
                "market",
                "asset",
                "currency",
                "session_date",
                "rec_kind",
                "rec_text",
                "rec_id",
                "rec_day",
                "exp",
                "heat_note",
                "basis",
                "size",
                "group",
                "color",
                "chain_note",
            )
        }
        self.vars["size"].set("等面积")
        self.vars["group"].set("行业/分组")
        self.vars["color"].set("单期涨跌 %")
        self.expired = tk.BooleanVar(self, False)
        self._paint_id = self._poll_id = None
        self.loader = LatestRefresh(self._read)
        self._widgets()
        self.bind("<Destroy>", self._closed, add="+")
        self._poll_id = self.after(120, self._poll)
        self.start("local")

    def _closed(self, e):
        if e.widget is self:
            self.loader.close()
            for handle in (self._poll_id, self._paint_id):
                if handle is not None:
                    try:
                        self.after_cancel(handle)
                    except tk.TclError:
                        pass

    def _read(self, arg, check):
        kind, path, view = arg
        if kind == "local":
            if view is None:
                raise ValueError("当前客户端没有本机行情库，可导入授权研究快照")
            return local_snapshot(view, check)
        check()
        if kind == "sec_events":
            base, identity = view
            return overlay_filings(base, identity, path)
        if kind == "ecb_online":
            return fetch_ecb()
        if kind in ("ust_online", "cpi_online"):
            return (fetch_treasury if kind == "ust_online" else fetch_cpi)(path)
        return {"json": Snapshot.read, "sec": sec_companyfacts, "treasury": treasury_csv, "news": news_file}[
            kind
        ](path)

    def start(self, kind, path=None):
        if kind in ("ust_online", "cpi_online") and path is None:
            from datetime import date

            path = simpledialog.askinteger(
                "读取官方政府数据",
                ("只向美国财政部读取平价收益率" if kind == "ust_online" else "只向美国劳工统计局读取 CPI-U")
                + "。不发送个人数据。年份：",
                initialvalue=date.today().year,
                minvalue=1990 if kind == "ust_online" else 1913,
                maxvalue=date.today().year,
                parent=self,
            )
            if path is None:
                return
        if kind == "sec_events" and (not self.snapshot or self.selected not in self.snapshot.assets):
            return messagebox.showinfo("SEC 正式申报", "先选择申报主体或含 CIK 的美股挂牌。", parent=self)
        if kind not in ("local", "ecb_online") and path is None:
            path = filedialog.askopenfilename(
                parent=self,
                title="选择有权在本机使用的数据",
                filetypes=[("美国财政部 CSV / XML", "*.csv *.xml")]
                if kind == "treasury"
                else [("本机订阅文件", "*.xml *.rss *.atom")]
                if kind == "news"
                else [("JSON 文件", "*.json")],
            )
            if not path:
                return
        view = display_store(self.store) if kind == "local" and self.store is not None else None
        if kind == "sec_events":
            view = (self.snapshot, self.selected)
        self.vars["status"].set("读取并校验中… 当前已打开的快照在新文件成功前保持不变。")
        self.loader.submit((kind, path, view))

    def _poll(self):
        result = self.loader.poll()
        if result is not None:
            _, (kind, path, view), data, error = result
            if error:
                self.vars["status"].set("读取失败，未替换原快照：" + str(error)[:250])
            elif kind == "sec_events":
                base, identity = view
                if self.snapshot is not base or self.selected != identity:
                    self.vars["status"].set("标的或快照已经切换，未叠加旧选择的申报。")
                else:
                    self.snapshot = data
                    self.apply()
                    self.detail(identity)
            else:
                self.focus_event = None
                self.loaded_source, self.source_path, self.snapshot = kind, path, data
                self.selected = ""
                # Each input is an independent snapshot; never relabel old rows with new metadata.
                self.filters = dict(DEFAULT)
                for key in ("query", "currency", "market", "asset", "rec_kind", "rec_text", "rec_day"):
                    self.vars[key].set("")
                self.watch_only.set(False)
                self.clear_legs()
                for key in ("rec_id", "exp"):
                    self.vars[key].set("")
                self.vars["cutoff"].set(data.asof)
                self.vars["session_date"].set(max((q["trade_date"] for q in data.quotes), default=""))
                self.apply()
        self._poll_id = self.after(150, self._poll)

    def _widgets(self):
        row = ttk.Frame(self, padding=(7, 4))
        row.pack(fill="x")
        for name, fn in [
            ("本机行情", lambda: self.start("local")),
            ("导入资讯", lambda: self.start("news")),
            ("导入研究快照", lambda: self.start("json")),
            ("导入 SEC 财务", lambda: self.start("sec")),
            ("导入美债收益率", lambda: self.start("treasury")),
            ("取官方美债", lambda: self.start("ust_online")),
            ("取官方 CPI", lambda: self.start("cpi_online")),
            ("取欧元参考汇率", lambda: self.start("ecb_online")),
            ("重读", lambda: self.start(self.loaded_source or "local", self.source_path)),
        ]:
            ttk.Button(row, text=name, command=fn).pack(side="left", padx=2)
        row = ttk.Frame(self, padding=(7, 1))
        row.pack(fill="x")
        ttk.Label(row, text="资料可见截止（含时区）").pack(side="left", padx=(8, 0))
        ttk.Entry(row, textvariable=self.vars["cutoff"], width=32).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="应用", command=self.apply).pack(side="left")
        ttk.Label(self, textvariable=self.vars["status"], wraplength=1060).pack(anchor="w", padx=9, pady=2)
        bar = ttk.Frame(self, padding=(7, 3))
        bar.pack(fill="x")
        self.selectors = {}
        for key, title, width in [
            ("query", "搜索", 15),
            ("asset", "品类", 10),
            ("market", "市场", 14),
            ("currency", "币种", 6),
            ("session_date", "行情日期", 12),
        ]:
            if key == "session_date":
                bar = ttk.Frame(self, padding=(7, 1))
                bar.pack(fill="x")
            ttk.Label(bar, text=title).pack(side="left")
            if key in ("query", "session_date"):
                w = ttk.Entry(bar, textvariable=self.vars[key], width=width)
                w.bind("<Return>", lambda _: self.apply())
            else:
                w = ttk.Combobox(bar, state="readonly", textvariable=self.vars[key], width=width)
                w.bind("<<ComboboxSelected>>", lambda _: self.apply())
                self.selectors[key] = w
            w.pack(side="left", padx=(1, 6))
        ttk.Button(bar, text="条件与列", command=self.criteria).pack(side="left", padx=2)
        ttk.Button(bar, text="筛选", command=self.apply).pack(side="left", padx=2)
        ttk.Button(bar, text="清除筛选", command=self.reset_filters).pack(side="left", padx=2)
        ttk.Label(bar, text="行情日期留空显示不同日期及缺行情标的；不自动补值。").pack(side="left", padx=5)
        self.book = ttk.Notebook(self)
        self.book.pack(fill="both", expand=True, padx=8, pady=5)
        self.tabs = {}
        for k, name in [
            ("list", "筛选与目录"),
            ("map", "热力图"),
            ("details", "标的详情"),
            ("events", "日历・新闻・财务"),
            ("rates", "宏观与收益率"),
            ("options", "期权链"),
        ]:
            self.tabs[k] = p = ttk.Frame(self.book)
            self.book.add(p, text=name)
        self.list_tree = self._table(
            self.tabs["list"], [(k, HEADER[k]) for k in HEADER], selection="extended"
        )
        self.list_tree.bind("<<TreeviewSelect>>", self._select)
        self.list_tree.bind("<Double-Button-1>", lambda _: self.detail())
        foot = ttk.Frame(self.tabs["list"])
        foot.pack(fill="x")
        for name, fn in [
            ("上一页", lambda: self.page_by("sample", -1)),
            ("下一页", lambda: self.page_by("sample", 1)),
            ("标的详情", self.detail),
            ("加入A股关注", self.watch),
            ("导出结果 CSV", self.export),
            ("存方案", self.save_preset),
            ("载入方案", self.load_preset),
        ]:
            ttk.Button(foot, text=name, command=fn).pack(side="left", padx=2)
        m = self.tabs["map"]
        row = ttk.Frame(m)
        row.pack(fill="x")
        for k, title, values in [
            ("size", "面积", ("等面积", "市值", "成交额", "成交量")),
            ("group", "分组", ("行业/分组", "品类", "市场", "交易所")),
            ("color", "色阶", ("单期涨跌 %", "5根涨跌 %", "20根涨跌 %")),
        ]:
            ttk.Label(row, text=title).pack(side="left")
            w = ttk.Combobox(row, textvariable=self.vars[k], values=values, state="readonly", width=12)
            w.pack(side="left", padx=3)
            w.bind("<<ComboboxSelected>>", self.paint_later)
        ttk.Label(row, textvariable=self.vars["heat_note"]).pack(side="left", padx=6)
        self.canvas = tk.Canvas(m, bg="#172232", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.paint_later)
        self.book.bind("<<NotebookTabChanged>>", self._tab)
        d = self.tabs["details"]
        self.detail_label = ttk.Label(d, wraplength=900)
        self.detail_label.pack(anchor="w", padx=10, pady=6)
        tb = ttk.Frame(d)
        tb.pack(fill="x")
        for name, fn in [
            ("打开 Aplus 当前图", self.native_chart),
            ("只看本标的事件/财务", self.selected_records),
            ("叠加 SEC 申报文件", lambda: self.start("sec_events")),
        ]:
            ttk.Button(tb, text=name, command=fn).pack(side="left", padx=4)
        self.trace = tk.Canvas(d, height=170, bg="#172232", highlightthickness=0)
        self.trace.pack(fill="x", padx=8, pady=4)
        self.trace.bind("<Configure>", lambda _: self.draw_detail())
        self.details_tree = self._table(d, RECORD_COL)
        self.details_tree.bind("<<TreeviewSelect>>", lambda _: self.draw_financial("comparable"))
        fb = ttk.Frame(d)
        fb.pack(fill="x")
        for name, fn in [
            ("同口径财务历史", lambda: self.draw_financial("comparable")),
            ("TTM（连续四季）", lambda: self.draw_financial("ttm")),
            ("显示行情", self.draw_detail),
        ]:
            ttk.Button(fb, text=name, command=fn).pack(side="left", padx=3)
        e = self.tabs["events"]
        bar = ttk.Frame(e)
        bar.pack(fill="x")
        for k, title in [
            ("rec_id", "标的ID（空=全部）"),
            ("rec_kind", "类型"),
            ("rec_text", "国家/主题/来源/重要性"),
        ]:
            ttk.Label(bar, text=title).pack(side="left")
            if k == "rec_kind":
                w = ttk.Combobox(
                    bar, textvariable=self.vars[k], state="readonly", values=["", *LABEL.values()], width=10
                )
                w.bind("<<ComboboxSelected>>", lambda _: self.show_records())
            else:
                w = ttk.Entry(bar, textvariable=self.vars[k], width=20)
                w.bind("<Return>", lambda _: self.show_records())
            w.pack(side="left", padx=4)
        ttk.Button(bar, text="应用", command=self.show_records).pack(side="left")
        options = ttk.Frame(e)
        options.pack(fill="x")
        ttk.Checkbutton(
            options, text="仅本机全部关注", variable=self.watch_only, command=self.show_records
        ).pack(side="left")
        ttk.Label(options, text="公布/可见时间显示：").pack(side="left")
        z = ttk.Combobox(
            options,
            textvariable=self.event_timezone,
            values=["UTC", "Asia/Shanghai", "America/New_York", "Europe/London"],
            state="readonly",
            width=20,
        )
        z.pack(side="left")
        z.bind("<<ComboboxSelected>>", lambda _: self.show_records())
        ttk.Label(options, text="事件日").pack(side="left", padx=(5, 0))
        edt = ttk.Entry(options, textvariable=self.vars["rec_day"], width=12)
        edt.pack(side="left")
        edt.bind("<Return>", lambda _: self.show_records())
        self.focus_event_btn = ttk.Button(options, text="在快照图定位", command=self.focus_record)
        self.focus_event_btn.pack(side="left", padx=5)
        self.events_tree = self._table(e, RECORD_COL)
        self.events_tree.bind("<Double-Button-1>", lambda _: self.record_detail())
        self._pager(e, "record_page", self.record_detail)
        r = self.tabs["rates"]
        ttk.Label(
            r,
            text="选中任一发布值：收益率显示同源、同日和同单位的实际期限；其他序列显示已公布历史值。不插值。",
        ).pack(anchor="w")
        self.rates_canvas = tk.Canvas(r, height=170, bg="#172232", highlightthickness=0)
        self.rates_canvas.pack(fill="x")
        self.rates_tree = self._table(
            r,
            [
                ("date", "数据日期"),
                ("series", "序列"),
                ("term", "期限"),
                ("value", "公布值"),
                ("unit", "单位"),
                ("country", "国家"),
                ("source", "来源"),
            ],
        )
        self.rates_tree.bind("<<TreeviewSelect>>", lambda _: self.draw_rate())
        self.rates_canvas.bind("<Configure>", lambda _: self.draw_rate())
        self.rate_page = 0
        self._pager(r, "rate_page", self.draw_rate)
        o = self.tabs["options"]
        bar = ttk.Frame(o)
        bar.pack(fill="x")
        for k, label in [("rec_id", "标的ID"), ("exp", "到期日（空=全部）")]:
            ttk.Label(bar, text=label).pack(side="left")
            ttk.Entry(bar, textvariable=self.vars[k], width=16).pack(side="left", padx=3)
        ttk.Checkbutton(bar, text="含过期", variable=self.expired, command=self.show_chain).pack(side="left")
        ttk.Button(bar, text="查期权链", command=self.show_chain).pack(side="left")
        ttk.Label(bar, textvariable=self.vars["chain_note"]).pack(side="left", padx=6)
        self.chain_tree = self._table(o, CHAIN)
        self._pager(o, "chain_page", self.add_leg, "加入假设腿")
        row = ttk.Frame(o)
        row.pack(fill="x")
        ttk.Button(row, text="查看到期情景", command=self.scenario).pack(side="left")
        ttk.Button(row, text="清空假设腿", command=self.clear_legs).pack(side="left")
        self.chain_count = tk.StringVar(self, "无假设腿")
        ttk.Label(row, textvariable=self.chain_count).pack(side="left")

    def _table(self, p, columns, selection="browse"):
        f = ttk.Frame(p)
        f.pack(fill="both", expand=True)
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        t = ttk.Treeview(f, columns=[k for k, _ in columns], show="headings", selectmode=selection)
        for k, label in columns:
            t.heading(k, text=label)
            t.column(
                k,
                width=146 if k in ("title", "known_at", "source", "name", "period", "reference") else 104,
                minwidth=42,
                stretch=False,
            )
        v = ttk.Scrollbar(f, command=t.yview)
        h = ttk.Scrollbar(f, orient="horizontal", command=t.xview)
        t.configure(yscrollcommand=v.set, xscrollcommand=h.set)
        t.grid(row=0, column=0, sticky="nsew")
        v.grid(row=0, column=1, sticky="ns")
        h.grid(row=1, column=0, sticky="ew")
        return t

    def _pager(self, tab, page, extra, label="查看"):
        f = ttk.Frame(tab)
        f.pack(fill="x")
        for name, fn in [
            ("上一页", lambda: self.page_by(page, -1)),
            ("下一页", lambda: self.page_by(page, 1)),
            (label, extra),
        ]:
            ttk.Button(f, text=name, command=fn).pack(side="left", padx=2)

    def _tab(self, event=None):
        key = self.book.select()
        if key == str(self.tabs["map"]):
            self.paint_later()
        elif key == str(self.tabs["details"]):
            self.draw_detail()
        elif key == str(self.tabs["events"]):
            self.show_records()
        elif key == str(self.tabs["options"]):
            self.show_chain()
        elif key == str(self.tabs["rates"]):
            self.show_rates()

    def apply(self, quiet=False):
        if self.snapshot is None:
            return False
        f = dict(self.filters)
        for k in ("query", "market", "asset", "currency", "session_date"):
            f[k] = self.vars[k].get().strip()
        f["asset"] = next((k for k, v in ASSET.items() if v == f["asset"]), f["asset"])
        try:
            when = self.snapshot.cutoff(self.vars["cutoff"].get())
            rows = self.snapshot.universe(when)
            visible = screen(rows, **{k: v for k, v in f.items() if k != "columns"})
        except (TypeError, ValueError) as exc:
            self.vars["status"].set("未应用：" + str(exc))
            return False
        if getattr(self, "when", None) != when:
            self.clear_legs()
        self.filters, self.when, self.all_rows, self.rows = f, when, rows, visible
        for k, w in self.selectors.items():
            vals = {ASSET.get(r[k], r[k]) if k == "asset" else r[k] for r in rows}
            w.configure(values=["", *sorted(vals)])
        self.sample = self.record_page = self.chain_page = self.rate_page = 0
        self.selected = self.selected if any(r["id"] == self.selected for r in visible) else ""
        self._show_list()
        self.show_records()
        self.show_chain()
        self.show_rates()
        self.draw_detail()
        self.paint_later()
        return True

    def _show_list(self):
        f = self.filters
        self.list_tree.configure(displaycolumns=f["columns"])
        for k in HEADER:
            self.list_tree.heading(
                k,
                text=HEADER[k] + ((" ↓" if f["desc"] else " ↑") if k == f["sort"] else ""),
                command=lambda key=k: self.sort(key),
            )
        self._fill(self.list_tree, self.rows, self.sample, list(HEADER), use_ids=True)
        notes = self.snapshot.notes if self.when == self.snapshot.asof else ()
        self.vars["status"].set(
            f"{self.snapshot.source} ｜ {self.snapshot.rights} ｜ 资料可见 {self.when} ｜ 命中 {len(self.rows)}/{len(self.all_rows)}"
            + (
                f" ｜ 第 {self.sample + 1}/{max(1, (len(self.rows) + PAGE - 1) // PAGE)} 页"
                if self.rows
                else " ｜ 无符合条件的结果"
                if self.all_rows
                else " ｜ 该时点无目录"
            )
            + (" ｜ " + "；".join(notes) if notes else "")
        )

    @staticmethod
    def _fill(t, rows, page, columns, use_ids=False):
        old = t.get_children()
        if old:
            t.delete(*old)
        for i, r in enumerate(rows[page * PAGE : (page + 1) * PAGE], page * PAGE):
            vals = [
                fnum(
                    ASSET.get(r[k], r[k])
                    if k == "asset"
                    else LABEL.get(r[k], r[k])
                    if k == "kind"
                    else r.get(k)
                )
                for k in columns
            ]
            t.insert("", "end", iid=r["id"] if use_ids else str(i), values=vals)

    def page_by(self, key, delta):
        attr, fn = {
            "sample": ("rows", self._show_list),
            "record_page": ("record_rows", self.show_records),
            "rate_page": ("rate_rows", self.show_rates),
            "chain_page": ("chain_rows", self.show_chain),
        }[key]
        n = len(getattr(self, attr, []))
        setattr(self, key, max(0, min((n - 1) // PAGE, getattr(self, key) + delta)))
        if self.snapshot:
            fn()

    def reset_filters(self):
        self.filters = dict(DEFAULT)
        for k in ("asset", "currency", "session_date", "market", "query"):
            self.vars[k].set("")
        self.apply()

    def sort(self, key):
        old = self.filters
        self.filters = dict(old, sort=key, desc=not old["desc"] if old["sort"] == key else key in NUMBERS)
        if not self.apply():
            self.filters = old

    def _select(self, event=None):
        s = self.list_tree.selection()
        if s:
            self.selected = s[0]

    def detail(self, identity=""):
        if identity:
            if self.selected != identity:
                self.focus_event = None
            self.selected = identity
        if not self.selected:
            return
        self.book.select(self.tabs["details"])
        self.draw_detail()

    def _row(self):
        return next((r for r in self.all_rows if r["id"] == self.selected), None)

    def draw_detail(self):
        if self.snapshot is None:
            return
        r = self._row()
        self.trace.delete("all")
        if not r:
            self.detail_label.configure(text="从筛选列表或热力图选择一个标的。")
            self._fill(self.details_tree, [], 0, [k for k, _ in RECORD_COL])
            return
        self.detail_label.configure(
            text=" ｜ ".join(
                f"{HEADER[k]}：{fnum(r.get(k))}"
                for k in (
                    "id",
                    "name",
                    "market",
                    "asset",
                    "exchange",
                    "currency",
                    "sector",
                    "timezone",
                    "session",
                    "source",
                    "trade_date",
                    "status",
                    "close",
                    "basis",
                    "known_at",
                    "reference",
                )
            )
        )
        history = known_series(self.snapshot, r["id"], self.when)
        data = [
            (q["trade_date"], q["close"])
            for q in history
            if q.get("basis") == r.get("basis") and q.get("source") == r.get("source")
        ]
        events = self.snapshot.visible_records(self.when, identity=r["id"])
        marked = {}
        for ev in events:
            if ev["kind"] in {"filing", "earnings", "dividend", "split"}:
                marked.setdefault(ev["date"], []).append(ev)
        focus = next((e for e in events if self.event_id(e) == self.focus_event), None)
        date = focus["date"] if focus else ""
        self._plot(
            self.trace,
            data,
            "行情：" + (r.get("basis") or "无报价"),
            marked,
            on_marker=self.open_marker_day,
            focused=date,
        )
        self.detail_rows = events
        self._fill(self.details_tree, events, 0, [k for k, _ in RECORD_COL])

    def draw_financial(self, mode):
        sel = self.details_tree.selection()
        if not sel:
            return
        selected = self.detail_rows[int(sel[0])]
        if selected["kind"] != "financial":
            return
        points = financial_series(self.detail_rows, selected, mode)
        title = (
            selected["title"]
            + " · "
            + selected["unit"]
            + (" · 连续四季（不补缺）" if mode == "ttm" else " · 同一科目/期间类别")
        )
        self._plot(self.trace, points, title)

    def native_chart(self):
        row = self._row()
        if not row:
            return
        # Imported files (or old cutoffs) are not silently routed to current Aplus quotes.
        code = native_as_code(row)
        if self.loaded_source != "local" or not code or self.when != self.snapshot.asof:
            return messagebox.showinfo(
                "当前图", "此来源/历史截止不能映射到 Aplus 当前图。请查看本页快照曲线。", parent=self
            )
        app = self.page.winfo_toplevel()
        from workbench.sources import market_source
        from workbench.watch_history import chart_source

        if (
            market_source(self.store) != self.snapshot.source
            or chart_source(self.store, code) != self.snapshot.source
        ):
            return messagebox.showinfo(
                "不同数据源", "当前图表数据源与研究快照不同，未替换图表。", parent=self
            )
        if hasattr(app, "_open_chart_symbol"):
            app._switch_section("premarket")
            if app._open_chart_symbol(code):
                self.withdraw()

    def watch(self):
        chosen = set(self.list_tree.selection()) or {self.selected}
        rows = [r for r in self.rows if r["id"] in chosen]
        if not rows or not self.store:
            return
        if not all(native_as_code(r) for r in rows):
            return messagebox.showinfo(
                "关注范围", "本次仅支持已识别的中国内地股票挂牌标识；未加入任何项目。", parent=self
            )
        if not messagebox.askyesno(
            "加入关注",
            f"把所选 {len(rows)} 只股票加入 Aplus 本机关注？不会产生策略信号或交易计划。",
            parent=self,
        ):
            return
        try:
            saved = self.store.load_ui_preferences("watch_views")
            self.store.import_manual_watches(
                [native_as_code(r) for r in rows], saved["data"], saved["revision"], preserve_active=True
            )
            app = self.page.winfo_toplevel()
            if getattr(app, "watch", None):
                app.watch.reload()
            self.vars["status"].set(f"已加入本机关注：{len(rows)} 只")
        except (ValueError, OSError) as exc:
            messagebox.showerror("未能加入", str(exc), parent=self)

    def selected_records(self):
        self.vars["rec_id"].set(self.selected)
        self.vars["rec_day"].set("")
        self.vars["rec_kind"].set("")
        self.vars["rec_text"].set("")
        self.book.select(self.tabs["events"])
        self.show_records()

    def show_records(self):
        if self.snapshot is None or not hasattr(self, "when"):
            return
        kind = next((k for k, v in LABEL.items() if v == self.vars["rec_kind"].get()), "")
        self.record_rows = self.snapshot.visible_records(
            self.when, (kind,) if kind else (), self.vars["rec_id"].get().strip(), self.vars["rec_text"].get()
        )
        date_filter = self.vars["rec_day"].get().strip()
        if date_filter:
            self.record_rows = [r for r in self.record_rows if r["date"] == date_filter]
        if self.watch_only.get():
            view = display_store(self.store) if self.store is not None else None
            codes = (
                {r["code"] for r in view.rows("SELECT code FROM watchlist WHERE active=1")} if view else set()
            )
            ids = {a["id"] for a in self.all_rows if native_as_code(a) in codes}
            self.record_rows = [r for r in self.record_rows if r["id"] in ids]
        self.record_page = min(self.record_page, max(0, (len(self.record_rows) - 1) // PAGE))
        from datetime import datetime
        from zoneinfo import ZoneInfo

        z = ZoneInfo(self.event_timezone.get())
        page = self.record_page
        # Convert only the displayed page; retain UTC provenance and stable row indices.
        table = self.events_tree
        old = table.get_children()
        if old:
            table.delete(*old)
        for i, r in enumerate(self.record_rows[page * PAGE : (page + 1) * PAGE], page * PAGE):
            vals = []
            for k, _ in RECORD_COL:
                v = r.get(k)
                if k in ("known_at", "published_at", "accepted_at") and v:
                    v = datetime.fromisoformat(v).astimezone(z).isoformat(timespec="seconds")
                vals.append(fnum(LABEL.get(v, v) if k == "kind" else v))
            table.insert("", "end", iid=str(i), values=vals)
        self.book.tab(self.tabs["events"], text=f"日历・新闻・财务 ({len(self.record_rows)})")

    @staticmethod
    def event_id(r):
        return (r["kind"], r["id"], r["source"], r["key"])

    def focus_record(self):
        sel = self.events_tree.selection()
        if not sel:
            return
        r = self.record_rows[int(sel[0])]
        if r["kind"] not in ("filing", "earnings", "dividend", "split") or not r["id"]:
            return messagebox.showinfo("图上事件", "本项不是可定位的单标的公司事件。", parent=self)
        self.detail(r["id"])
        self.focus_event = self.event_id(r)
        self.draw_detail()

    def open_marker_day(self, date):
        self.vars["rec_day"].set(date)
        self.vars["rec_id"].set(self.selected)
        self.vars["rec_text"].set("")
        self.vars["rec_kind"].set("")
        self.watch_only.set(False)
        self.record_page = 0
        self.book.select(self.tabs["events"])
        self.show_records()
        if self.focus_event:
            i = next(
                (i for i, r in enumerate(self.record_rows) if self.event_id(r) == self.focus_event), None
            )
            if i is not None:
                self.record_page = i // PAGE
                self.show_records()
                self.events_tree.selection_set(str(i))
                self.events_tree.see(str(i))

    def record_detail(self):
        sel = self.events_tree.selection()
        if not sel:
            return
        r = self.record_rows[int(sel[0])]
        text = "\n".join(
            f"{label}：{fnum(r.get(k))}" for k, label in RECORD_COL if r.get(k) not in ("", None)
        )
        text += "\n资料编号：" + r["key"] + "\n来源参考：" + (r["reference"] or "未提供")
        if r["id"] and r["id"] in {a["id"] for a in self.all_rows}:
            if messagebox.askokcancel("研究资料（确定查看标的）", text, parent=self):
                self.detail(r["id"])
        else:
            messagebox.showinfo("研究资料", text, parent=self)

    def show_rates(self):
        if self.snapshot is None or not hasattr(self, "when"):
            return
        self.rate_rows = self.snapshot.visible_records(self.when, ("yield", "macro"))
        self.rate_page = min(self.rate_page, max(0, (len(self.rate_rows) - 1) // PAGE))
        self._fill(self.rates_tree, self.rate_rows, self.rate_page, list(self.rates_tree["columns"]))
        self.book.tab(self.tabs["rates"], text=f"宏观与收益率 ({len(self.rate_rows)})")
        if self.rates_tree.get_children():
            self.rates_tree.selection_set(self.rates_tree.get_children()[0])
        self.draw_rate()

    @staticmethod
    def _plot(canvas, pairs, title, events=(), on_marker=None, focused=""):
        import datetime as dt

        canvas.delete("all")
        canvas.create_text(12, 8, anchor="nw", fill="#c4d3e3", text=title)
        w, h = max(canvas.winfo_width(), 250), max(canvas.winfo_height(), 115)
        values = []
        for label, v in pairs:
            if v is not None:
                x = (
                    float(label)
                    if isinstance(label, (int, float))
                    else dt.date.fromisoformat(str(label)[:10]).toordinal()
                )
                values.append((x, v, str(label)))
        if not values and not events:
            canvas.create_text(12, 48, anchor="nw", fill="#a4b2c0", text="该时点没有同口径的可用数值")
            return
        values.sort()
        ord_dates = {e: dt.date.fromisoformat(e).toordinal() for e in events}
        if values:
            xa, xb = values[0][0], values[-1][0]
            ya, yb = min(v[1] for v in values), max(v[1] for v in values)
        else:
            xa, xb = min(ord_dates.values()), max(ord_dates.values())
            ya = yb = 0
            canvas.create_text(12, 28, anchor="nw", fill="#a4b2c0", text="仅事件时间线；没有同口径价格")
        if focused in ord_dates:
            xa = min(xa, ord_dates[focused])
            xb = max(xb, ord_dates[focused])

        def xp(x):
            return 68 + (x - xa) / (xb - xa) * (w - 92) if xb > xa else w / 2

        def yp(y):
            return h - 28 - (y - ya) / (yb - ya) * (h - 62) if yb > ya else h / 2

        if values:
            for y in {ya, yb}:
                canvas.create_text(5, yp(y), text=fnum(y), fill="#bbc6d2", anchor="w")
                canvas.create_line(64, yp(y), w - 10, yp(y), fill="#334354")
        for ev, val in ord_dates.items():
            if xa <= val <= xb:
                tag = "eventDate" + ev
                tint = "#fff5bc" if ev == focused else "#f0b35c"
                canvas.create_line(
                    xp(val),
                    45,
                    xp(val),
                    h - 24,
                    fill=tint,
                    dash=(3, 2),
                    width=3 if ev == focused else 1,
                    tags=(tag,),
                )
                canvas.create_polygon(xp(val) - 5, 42, xp(val) + 5, 42, xp(val), 50, fill=tint, tags=(tag,))
                if ev == focused:
                    canvas.create_text(xp(val), 33, text=ev, fill=tint, tags=(tag,))
                if on_marker:
                    canvas.tag_bind(tag, "<Button-1>", lambda _, date=ev: on_marker(date))
        for x, y, _ in values:
            cx, cy = xp(x), yp(y)
            canvas.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill="#70bded", outline="")
        labels = (values[0][2], values[-1][2]) if values else ("", "")
        if events:
            labels = (dt.date.fromordinal(int(xa)).isoformat(), dt.date.fromordinal(int(xb)).isoformat())
        canvas.create_text(65, h - 4, text=labels[0], anchor="sw", fill="#bdcddd")
        if xb != xa:
            canvas.create_text(w - 8, h - 4, text=labels[1], anchor="se", fill="#bdcddd")

    def draw_rate(self):
        if not hasattr(self, "rates_tree"):
            return
        sel = self.rates_tree.selection()
        rows = getattr(self, "rate_rows", [])
        if not sel or int(sel[0]) >= len(rows):
            return self._plot(self.rates_canvas, [], "同口径序列")
        r = rows[int(sel[0])]
        scope = ("kind", "source", "series", "unit", "currency", "country")
        same = [i for i in rows if all(i[k] == r[k] for k in scope)]
        if r["kind"] == "yield":
            points = [(v["tenor_months"], v["value"]) for v in same if v["date"] == r["date"]]
            title = f"{r['date']}  {r['series']}  横轴: 实际期限（月），纵轴: {r['unit']}"
        else:
            points = [(v["date"], v["value"]) for v in same]
            title = f"{r['series']}  {r['unit']}（资料已公布，不前填缺值）"
        self._plot(self.rates_canvas, points, title)

    def show_chain(self):
        if self.snapshot is None or not hasattr(self, "when"):
            return
        records = self.snapshot.visible_records(self.when, ("option",))
        underlying = self.vars["rec_id"].get().strip() or self.selected
        underlyings = sorted({r["id"] for r in records})
        if not underlying and len(underlyings) == 1:
            underlying = underlyings[0]
        expiry = self.vars["exp"].get().strip()
        try:
            if expiry:
                day(expiry)
            self.chain_rows = option_chain(
                records,
                identity=underlying,
                expiry=expiry,
                include_expired=self.expired.get(),
                cutoff=self.when,
                exchange_tz=self.snapshot.assets.get(underlying, {}).get("timezone", "UTC"),
            )
        except ValueError as exc:
            self.chain_rows = []
            self.vars["chain_note"].set(str(exc))
        else:
            self.vars["chain_note"].set(
                (underlying + " ｜ " if underlying else "")
                + str(len(self.chain_rows))
                + " 份合约"
                + ("；输入标的 ID" if len(underlyings) > 1 and not underlying else "")
            )
        self.chain_page = min(self.chain_page, max(0, (len(self.chain_rows) - 1) // PAGE))
        self._fill(self.chain_tree, self.chain_rows, self.chain_page, [k for k, _ in CHAIN])

    def add_leg(self):
        chosen = self.chain_tree.selection()
        if not chosen:
            return
        r = self.chain_rows[int(chosen[0])]
        qty = simpledialog.askinteger("假设腿", "合约张数（负数表示卖出假设；不会下单）", parent=self)
        if qty is None:
            return
        cost = simpledialog.askfloat(
            "情景成本", "手动输入每单位假设权利金，不代表成交价", parent=self, minvalue=0
        )
        if cost is None:
            return
        legs = [*self.legs, (r, qty, cost)]
        try:
            expiry_pl(legs, [])
        except ValueError as exc:
            return messagebox.showerror("不支持此组合", str(exc), parent=self)
        self.legs = legs
        self.chain_count.set(f"假设腿 {len(legs)} 条 · {r['expiry']} · {r['currency']}")

    def clear_legs(self):
        self.legs = []
        self.chain_count.set("无假设腿")

    def scenario(self):
        if not self.legs:
            return messagebox.showinfo("情景", "先选合约、加入假设腿。", parent=self)
        raw = simpledialog.askstring("到期情景", "输入多个假设结算价，以逗号分隔", parent=self)
        if not raw:
            return
        try:
            prices = [float(v.strip()) for v in raw.replace("，", ",").split(",")]
            values = expiry_pl(self.legs, prices)
        except (ValueError, OverflowError) as exc:
            return messagebox.showerror("情景无效", str(exc), parent=self)
        c = self.legs[0][0]["currency"]
        messagebox.showinfo(
            "到期假设损益（非成交）",
            "\n".join(f"{s:g} → {p:,.2f} {c}" for s, p in values) + "\n不含提前行权、费用、滑点和保证金。",
            parent=self,
        )

    def paint_later(self, e=None):
        if self._paint_id:
            self.after_cancel(self._paint_id)
        self._paint_id = self.after_idle(self.paint)

    def paint(self):
        self._paint_id = None
        if self.snapshot is None or self.book.select() != str(self.tabs["map"]):
            return
        can = self.canvas
        can.delete("all")
        size = {"等面积": "equal", "市值": "market_cap", "成交额": "turnover", "成交量": "volume"}[
            self.vars["size"].get()
        ]
        group = {"行业/分组": "sector", "品类": "asset", "市场": "market", "交易所": "exchange"}[
            self.vars["group"].get()
        ]
        color = next(
            k for k in ("change_pct", "change5_pct", "change20_pct") if HEADER[k] == self.vars["color"].get()
        )
        try:
            tiles, missing = heatmap(self.rows, size, group, can.winfo_width(), can.winfo_height())
        except ValueError as exc:
            self.vars["heat_note"].set(str(exc))
            return
        lookup = {r["id"]: r for r in self.rows}
        self.vars["heat_note"].set(
            f"{len(tiles)} 块；无有效面积 {len(missing)}；蓝涨/橙跌，灰无值。点击看详情。"
        )
        for i, (key, cluster, (x, y, w, h)) in enumerate(tiles):
            if w < 0.35 or h < 0.35:
                continue
            r = lookup[key]
            val = r.get(color)
            shade = (
                "#444b53"
                if val is None
                else "#536478"
                if abs(val) < 0.005
                else (
                    ("#255781" if abs(val) < 3 else "#226698" if abs(val) < 7 else "#1b7eb3")
                    if val > 0
                    else ("#755139" if abs(val) < 3 else "#92532d" if abs(val) < 7 else "#a34922")
                )
            )
            tag = "marketTile" + str(i)
            can.create_rectangle(x, y, x + w, y + h, fill=shade, outline="#18283a", tags=(tag,))
            if w >= 48 and h >= 25:
                text = r["name"][: max(2, min(12, int(w // 13)))] + "\n" if h > 42 else ""
                text += "—" if val is None else f"{val:+.1f}%"
                if w > 85 and h > 62:
                    text += "\n" + cluster[:12]
                can.create_text(
                    x + w / 2,
                    y + h / 2,
                    text=text,
                    fill="white",
                    tags=(tag,),
                    justify="center",
                    width=max(35, int(w - 3)),
                )
            can.tag_bind(tag, "<Button-1>", lambda _, ident=key: self.detail(ident))

    def export(self):
        if not self.snapshot or not self.rows:
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出当前筛选（含全部页）",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            Path(path).write_bytes(
                csv_export(self.rows, self.filters["columns"], snapshot=self.snapshot, cutoff=self.when)
            )
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)

    def criteria(self):
        box = tk.Toplevel(self)
        box.title("组合条件（且）和导出列")
        ttk.Label(box, text="所有启用的数值条件同时满足，缺失不作零。表头可切换排序。").pack(
            anchor="w", padx=8, pady=4
        )
        row = ttk.Frame(box)
        row.pack(fill="x", padx=8)
        a = tk.StringVar(box, HEADER["close"])
        op = tk.StringVar(box, ">=")
        val = tk.StringVar(box, "")
        combo = ttk.Combobox(
            row, textvariable=a, values=[HEADER[k] for k in NUMBERS], state="readonly", width=17
        )
        combo.pack(side="left")
        ttk.Combobox(row, textvariable=op, values=[">=", "<="], state="readonly", width=4).pack(side="left")
        ttk.Entry(row, textvariable=val, width=12).pack(side="left")
        pending = list(self.filters["bounds"])
        lst = tk.Listbox(box, height=4)
        lst.pack(fill="x", padx=8)

        def render():
            lst.delete(0, "end")
            for k, o, v in pending:
                lst.insert("end", f"{HEADER[k]} {o} {v}")

        def add():
            import math

            try:
                v = float(val.get())
                if not math.isfinite(v) or len(pending) >= 20:
                    raise ValueError
            except ValueError:
                return messagebox.showerror("无效条件", "请输入有限数；最多 20 个条件。", parent=box)
            k = next(i for i in NUMBERS if HEADER[i] == a.get())
            pending.append((k, op.get(), v))
            render()

        def remove():
            ix = lst.curselection()
            if ix:
                pending.pop(ix[0])
                render()

        ttk.Button(row, text="添加", command=add).pack(side="left")
        ttk.Button(row, text="删除选中", command=remove).pack(side="left")
        render()
        ttk.Label(box, text="显示/导出的列：").pack(anchor="w", padx=8)
        grid = ttk.Frame(box)
        grid.pack(fill="x", padx=6)
        variables = {}
        for i, (k, name) in enumerate(HEADER.items()):
            variables[k] = var = tk.BooleanVar(box, k in self.filters["columns"])
            ttk.Checkbutton(grid, text=name, variable=var).grid(row=i // 4, column=i % 4, sticky="w")

        def commit():
            cols = [k for k, v in variables.items() if v.get()]
            if not cols:
                return messagebox.showerror("缺显示列", "请至少选一列。", parent=box)
            old = self.filters
            self.filters = dict(old, bounds=pending, columns=cols)
            if self.apply() or self.snapshot is None:
                box.destroy()
            else:
                self.filters = old

        ttk.Button(box, text="应用", command=commit).pack(pady=5)

    def save_preset(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="保存筛选方案（不含行情或账户信息）",
            defaultextension=".json",
            filetypes=[("筛选方案", "*.json")],
        )
        if path:
            try:
                Path(path).write_text(
                    json.dumps({"aplus_market_filter": 1, "filter": self.filters}, ensure_ascii=False),
                    encoding="utf-8",
                )
            except OSError as exc:
                messagebox.showerror("存方案失败", str(exc), parent=self)

    def load_preset(self):
        p = filedialog.askopenfilename(parent=self, filetypes=[("筛选方案", "*.json")])
        if not p:
            return
        try:
            with open(p, "rb") as f:
                buf = f.read(16385)
            if len(buf) > 16384:
                raise ValueError("方案过大")
            doc = json.loads(buf.decode("utf-8-sig"))
            f = doc["filter"]
            if (
                doc.get("aplus_market_filter") != 1
                or not isinstance(f, dict)
                or set(f) != set(DEFAULT)
                or not isinstance(f["columns"], list)
                or not f["columns"]
                or len(set(f["columns"])) != len(f["columns"])
                or not set(f["columns"]) <= HEADER.keys()
                or type(f["desc"]) is not bool
                or any(
                    not isinstance(f[k], str) or len(f[k]) > 200
                    for k in ("sort", "query", "asset", "market", "currency", "session_date")
                )
                or not isinstance(f["bounds"], list)
                or len(f["bounds"]) > 20
            ):
                raise ValueError("字段无效")
            screen(self.all_rows, **{k: v for k, v in f.items() if k != "columns"})
        except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
            return messagebox.showerror("无法载入方案", str(exc), parent=self)
        self.filters = f
        for k in ("query", "asset", "market", "currency", "session_date"):
            self.vars[k].set(ASSET.get(f[k], f[k]) if k == "asset" else f[k])
        self.apply()
