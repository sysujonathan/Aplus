"""Opt-in WDP daily review from the premarket/after-hours desktop. Tk stays on the main thread."""

import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path

import ttkbootstrap as ttk

from workbench.chart_indicators import configured_ema
from workbench.wdp_review import REVISION
from workbench.manual_review_registry import manual_review_catalog
from .theme import (
    ANNOTATION,
    AVERAGE,
    CANDLE_DOWN,
    CANDLE_UP,
    CHART_BG,
    GRID,
    MUTED,
    TEXT,
)


def open_review(parent, store, *, key=REVISION, autostart=False):
    spec = manual_review_catalog()[key]
    owner = parent.winfo_toplevel()
    # Both ordinary desktop entry points share a window for the same runtime
    # and revision, even if the original parent is another workspace page.
    windows = getattr(owner, '_manual_review_windows', None)
    if windows is None:
        windows = owner._manual_review_windows = {}
    identity = (str(store.root), spec.id)
    window = windows.get(identity)
    if window is None or not window.winfo_exists():
        window = windows[identity] = Review(parent, store.root, spec)
    else:
        window.deiconify()
        window.lift()
    if autostart:
        window.start()
    return window


def summary(r):
    state = "部分完成" if r["errors"] or r["gaps"] else "完成"
    count = len(r["items"])
    return (
        f"{r['asof']}  {state}   已算 {r['computed']} / {r['expected']}   未准入 {len(r['gaps'])}   "
        f"停牌 {r['suspended']}   计算失败 {len(r['errors'])}   已算范围内候选 {count}   快照 {r['snapshot'][:12]}"
    )


def draw(canvas, frame, item):
    canvas.delete("all")
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 160 or height < 160:
        return
    dates = frame.date.tolist()
    points = item["points"]
    start = max(0, min(dates.index(points[0]) - 40, len(frame) - 125))
    ema = configured_ema(frame, {}).iloc[start:].tolist()
    bars = frame.iloc[start:]
    dates = dates[start:]
    top, bottom = max(bars.high.max(), max(ema)), min(bars.low.min(), min(ema))
    step = (width - 90) / len(dates)

    def x(i):
        return 14 + step * (i + 0.5)

    def y(price):
        return 32 + (top - price) / (top - bottom) * (height - 92)

    for i in range(5):
        value = bottom + i * (top - bottom) / 4
        canvas.create_line(8, y(value), width - 68, y(value), fill=GRID)
        canvas.create_text(
            width - 62, y(value), anchor="w", text=f"{value:.2f}", fill=MUTED
        )
    for i, r in enumerate(bars.itertuples()):
        color = CANDLE_UP if r.close >= r.open else CANDLE_DOWN
        canvas.create_line(x(i), y(r.low), x(i), y(r.high), fill=color)
        canvas.create_line(
            x(i),
            y(r.open),
            x(i),
            y(r.close) + 0.1,
            fill=color,
            width=max(1, step * 0.7),
        )
    canvas.create_line(*[(x(i), y(v)) for i, v in enumerate(ema)], fill=AVERAGE)
    indexed = bars.set_index("date")
    anchors = [
        (x(dates.index(p)), y(indexed.loc[p, "low" if k % 2 else "high"]))
        for k, p in enumerate(points)
    ]
    for j, (a, b) in enumerate(zip(anchors, anchors[1:])):
        canvas.create_line(
            *a,
            *b,
            fill=ANNOTATION,
            arrow=tk.LAST,
            arrowshape=(5, 6, 2),
            dash=(5, 4) if j == 4 else (),
            tags="leg",
        )
    for k, (u, v) in enumerate(anchors):
        canvas.create_text(
            u,
            v + (14 if k % 2 else -14),
            text=["A", "L1", "R1", "L2", "R2", "L3?"][k],
            fill=TEXT,
        )
    u = x(len(dates) - 1)
    v = y(bars.low.iloc[-1]) + 9
    canvas.create_polygon(
        u, v, u - 5, v + 9, u + 5, v + 9, outline=ANNOTATION, fill="", tags="attempt"
    )
    for j in range(min(6, max(2, width // 120))):
        i = round((len(dates) - 1) * j / (min(6, max(2, width // 120)) - 1))
        canvas.create_text(max(47, x(i)), height - 15, text=dates[i], fill=MUTED)


def worker(root, spec, messages, stop):
    def check():
        if stop.is_set():
            raise InterruptedError

    try:
        report = spec.run(root, lambda *p: messages.put(("progress", p)), check)
        check()
        messages.put(("done", report))
    except InterruptedError:
        messages.put(("error", "匹配已停止，本次不展示候选"))
    except Exception as exc:
        messages.put(("error", f"匹配失败 · {exc}"))


class Review(tk.Toplevel):
    def __init__(self, parent, root, spec):
        super().__init__(parent)
        self.root_path = root
        self.spec = spec
        self.title(spec.name)
        self.geometry(
            f"{min(1260,self.winfo_screenwidth()-40)}x{min(790,self.winfo_screenheight()-90)}"
        )
        self.report = self.frame = self.variant = None
        self.running = False
        self.stop = threading.Event()
        self.messages = queue.Queue()
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        nav = ttk.Frame(body)
        nav.pack(fill="x")
        self.start_button = ttk.Button(nav, text="匹配 WDP", command=self.start)
        self.start_button.pack(side="left")
        self.cancel_button = ttk.Button(
            nav, text="停止", command=self.stop.set, state="disabled"
        )
        self.cancel_button.pack(side="left", padx=6)
        self.save_button = ttk.Button(
            nav, text="导出完整回执", state="disabled", command=self.save
        )
        self.save_button.pack(side="right")
        ttk.Label(
            nav, text=f"{self.spec.id}   实验 · {self.spec.scope} · 本地最新 TickFlow 前复权日线"
        ).pack(side="left", padx=6)
        self.status = tk.StringVar(
            value="先在盘前同步收盘数据。独立匹配整个主板，不受回测范围影响。"
        )
        ttk.Label(body, textvariable=self.status, wraplength=970).pack(
            anchor="w", pady=6
        )
        ttk.Label(
            body,
            text="人工复核候选，可能漏判或误判。第三谷可刷新，上试不代表买入或盈利。请核对趋势、阻力、跳空、涨跌停和 T+1 风险。",
            wraplength=960,
        ).pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=7)
        self.pick = ttk.Combobox(row, state="readonly", width=39)
        self.pick.pack(side="left")
        self.pick.bind("<<ComboboxSelected>>", self.select)
        for label, delta in [("上一只", -1), ("下一只", 1)]:
            ttk.Button(row, text=label, command=lambda d=delta: self.move(d)).pack(
                side="left", padx=3
            )
        ttk.Label(row, text="拐点半径").pack(side="left", padx=(10, 4))
        self.radius = ttk.Combobox(row, state="readonly", width=5)
        self.radius.pack(side="left")
        self.radius.bind("<<ComboboxSelected>>", self.change)
        self.notes = tk.StringVar()
        ttk.Label(body, textvariable=self.notes, wraplength=1040).pack(
            side="bottom", anchor="w", pady=6
        )
        self.canvas = tk.Canvas(body, bg=CHART_BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.draw)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Destroy>", self.cleanup)
        self.timer = None

    def cleanup(self, event):
        if event.widget is self:
            self.stop.set()
            if self.timer is not None:
                self.after_cancel(self.timer)

    def close(self):
        self.stop.set()
        self.destroy()

    def start(self):
        if self.running:
            return
        self.running = True
        self.stop.clear()
        self.report = self.frame = self.variant = None
        self.notes.set("")
        self.canvas.delete("all")
        for w in (self.pick, self.radius):
            w.set("")
            w.configure(values=[])
        self.start_button.configure(state="disabled")
        self.save_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.status.set("正在核验本地快照…")
        threading.Thread(
            target=worker, args=(self.root_path, self.spec, self.messages, self.stop), daemon=True
        ).start()
        self.timer = self.after(80, self.poll)

    def poll(self):
        self.timer = None
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                phase, n, total = value
                self.status.set(f"{phase}  {n} / {total}")
                continue
            self.running = False
            self.start_button.configure(state="normal")
            self.cancel_button.configure(state="disabled")
            if self.stop.is_set() or kind == "error":
                self.status.set("匹配已停止" if self.stop.is_set() else value)
                return
            self.report = value
            self.status.set(summary(value))
            self.save_button.configure(state="normal")
            entries = value["items"]
            if entries:
                self.pick.configure(
                    values=[
                        f"{n}. {r['code']} {r['name']} · {'上涨保持' if r['bull'] else '背景待核'} · {r['support']}档"
                        for n, r in enumerate(entries, 1)
                    ]
                )
                self.pick.current(0)
                self.select()
            else:
                self.notes.set(
                    "已算范围内没有当天二次上试。未准入及计算失败请查看回执。"
                )
            return
        self.timer = self.after(80, self.poll)

    def save(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            initialfile=f"{self.spec.id}-{self.report['asof']}.json",
            defaultextension=".json",
        )
        if path:
            try:
                Path(path).write_text(
                    json.dumps(
                        self.report, ensure_ascii=False, indent=2, allow_nan=False
                    ),
                    encoding="utf-8",
                )
            except OSError as exc:
                messagebox.showerror("导出失败", str(exc), parent=self)

    def move(self, delta):
        if self.report and self.report["items"]:
            self.pick.current((self.pick.current() + delta) % len(self.report["items"]))
            self.select()

    def select(self, event=None):
        if self.pick.current() < 0:
            return
        self.canvas.delete("all")
        self.frame = self.variant = None
        self.radius.set("")
        self.radius.configure(values=[])
        item = self.report["items"][self.pick.current()]
        try:
            self.frame = self.spec.frame_loader(self.root_path, item, self.report["asof"])
        except (OSError, ValueError, KeyError) as exc:
            self.notes.set("无法显示该快照 · " + str(exc))
            return
        self.radius.configure(values=[r["radius"] for r in item["variants"]])
        self.radius.current(0)
        self.change()

    def change(self, event=None):
        if self.frame is None or self.radius.current() < 0:
            return
        r = self.report["items"][self.pick.current()]["variants"][self.radius.current()]
        self.variant = r
        prices = self.frame.set_index("date")
        legs = "   ".join(
            f"{tag} {p} {prices.loc[p,'low' if j%2 else 'high']:.2f}"
            for j, (tag, p) in enumerate(
                zip(["A", "L1", "R1", "L2", "R2", "L3?"], r["points"])
            )
        )
        self.notes.set(
            legs
            + "\n"
            + f"末峰确认 {r['visible']}    首次上试 {r['first']}    回落 {r['pull']}    △ 再上试 {r['again']}    三推耗时 {r['lengths']} 根\n"
            f"{'前置上涨保持' if r['bull'] else '前置上涨待核，不能确认牛旗'} · 相近结构 {r['support']} 档（非胜率）\n"
            f"{'第三谷低于第二谷' if r['lower'] else '第三谷未跌破第二谷'} · {'边界收敛' if r['converging'] else '未见严格收敛'} · 白涨蓝跌 · 橙线 EMA20 · 虚线为暂定第三腿 · 无成交或交易计划"
        )
        self.draw()

    def draw(self, event=None):
        if self.frame is not None and self.variant:
            draw(self.canvas, self.frame, self.variant)
