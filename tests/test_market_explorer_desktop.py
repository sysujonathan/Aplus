"""Actual 盘后回测 button and native Tk workflow; never touches a user's installation."""

import csv
import io
import json
import os
import sys
import time

import pandas as pd
import pytest
import ttkbootstrap as ttk

from gui.afterhours import AfterhoursPage
from workbench.market import save_dataset
from workbench.store import Store
from tests.test_market_explorer import FILING, base, option


def wait_ui(root, condition):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        root.update()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("native research UI did not reach requested state")


@pytest.mark.native_process
@pytest.mark.skipif(
    sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="needs native Tk display"
)
def test_market_desktop_real_entry_selection_import_filters_export_watch_and_rollback(tmp_path, monkeypatch):
    import gui.market_explorer as app

    st = Store(tmp_path / "runtime")
    save_dataset(
        st,
        "sh.600001",
        pd.DataFrame([dict(date="2024-07-01", open=10, high=11, low=9, close=10, volume=0)]),
        "baostock",
        "qfq",
    )
    root = ttk.Window(themename="darkly")
    root.geometry("1024x730")
    errors = []
    root.report_callback_exception = lambda a, b, c: errors.append(str(b))
    try:
        page = AfterhoursPage(root, store=st)
        page.pack(fill="both", expand=True)
        root.update()
        assert page.market_research_button.cget("text") == "市场研究"
        page.market_research_button.invoke()
        win = page._market_explorer
        wait_ui(root, lambda: win.snapshot is not None)
        assert win.loaded_source == "local" and win.list_tree.get_children() == ("SSE:600001",)
        win.list_tree.selection_set("SSE:600001")
        root.update()
        monkeypatch.setattr(app.messagebox, "askyesno", lambda *a, **k: True)
        win.watch()
        assert [r["code"] for r in st.rows("SELECT code FROM watchlist")] == ["sh.600001"]
        assert not st.rows("SELECT 1 FROM plans")
        doc = base()
        div = dict(
            kind="dividend",
            id="SSE:600001",
            key="D",
            title="仅合成",
            date="2026-07-01",
            known_at=FILING,
            value=1.25,
            unit="CNY",
        )
        doc["records"] = [div, option()]
        file = tmp_path / "research.json"
        file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        win.start("json", str(file))
        wait_ui(root, lambda: win.loaded_source == "json")
        assert set(win.list_tree.get_children()) == {"SSE:600001", "BOND:600001"}
        win.book.select(win.tabs["map"])
        root.update()
        win.paint()
        assert len(win.canvas.find_all()) >= 2 and "2 块" in win.vars["heat_note"].get()
        tile = win.canvas.find_withtag("marketTile0")[0]
        x, y, w, h = win.canvas.bbox(tile)
        win.canvas.event_generate("<Motion>", x=(x + w) // 2, y=(y + h) // 2)
        win.canvas.event_generate("<Button-1>", x=(x + w) // 2, y=(y + h) // 2)
        root.update()
        assert win.book.select() == str(win.tabs["details"]) and win.selected
        win.detail("SSE:600001")
        win.selected_records()
        root.update()
        assert {r["kind"] for r in win.record_rows} == {"option", "dividend"}
        win.watch_only.set(True)
        win.vars["rec_id"].set("")
        win.event_timezone.set("Asia/Shanghai")
        win.show_records()
        assert all(r["id"] == "SSE:600001" for r in win.record_rows)
        assert any("+08:00" in str(win.events_tree.item(i)["values"]) for i in win.events_tree.get_children())
        win.book.select(win.tabs["options"])
        root.update()
        assert len(win.chain_rows) == 1 and win.chain_rows[0]["contract"] == "C1"
        win.book.select(win.tabs["list"])
        win.vars["currency"].set("CNY")
        win.filters.update(bounds=[("change_pct", "<=", 0)], columns=["id", "close", "volume"])
        assert win.apply() and win.list_tree.get_children() == ("SSE:600001",)
        export = tmp_path / "screen.csv"
        monkeypatch.setattr(app.filedialog, "asksaveasfilename", lambda **kw: str(export))
        win.export()
        lines = list(csv.reader(io.StringIO(export.read_bytes().decode("utf-8-sig"))))
        assert lines[1][-3:] == ["SSE:600001", "8", "0"]
        pref = tmp_path / "filter.json"
        monkeypatch.setattr(app.filedialog, "asksaveasfilename", lambda **kw: str(pref))
        win.save_preset()
        win.reset_filters()
        assert len(win.list_tree.get_children()) == 3
        monkeypatch.setattr(app.filedialog, "askopenfilename", lambda **kw: str(pref))
        win.load_preset()
        assert win.list_tree.get_children() == ("SSE:600001",)
        file.write_bytes(b"{invalid")
        old = win.snapshot
        win.start("json", str(file))
        wait_ui(root, lambda: "读取失败" in win.vars["status"].get())
        assert win.snapshot is old
        win.vars["cutoff"].set("2026-04-01T12:00:00+08:00")
        win.apply()
        assert not win.record_rows and not win.chain_rows
        # Switching inputs cannot publish the previous result under a new source/filter label.
        yaml = tmp_path / "other.json"
        yaml.write_text(json.dumps(doc), encoding="utf-8")
        win.vars["currency"].set("")
        win.filters["bounds"] = [("market_cap", ">=", 0)]
        win.start("json", str(yaml))
        wait_ui(root, lambda: win.source_path == str(yaml))
        assert win.filters["bounds"] == [] and not win.watch_only.get()
        assert set(win.list_tree.get_children()) == {"BOND:600001", "SSE:600001"}
        from tests.test_market_explorer_filings import example_snapshot, filings_doc, IDENTITY, ACC

        stock = example_snapshot()
        standalone = tmp_path / "US.json"
        standalone.write_text(
            json.dumps(
                dict(
                    schema=1,
                    source=stock.source,
                    rights=stock.rights,
                    asof=stock.asof,
                    instruments=list(stock.assets.values()),
                    quotes=stock.quotes,
                )
            ),
            encoding="utf-8",
        )
        win.start("json", str(standalone))
        wait_ui(root, lambda: win.source_path == str(standalone))
        win.detail(IDENTITY)
        filings = tmp_path / "SEC.json"
        filings.write_text(json.dumps(filings_doc()), encoding="utf-8")
        monkeypatch.setattr(app.filedialog, "askopenfilename", lambda **kw: str(filings))
        win.start("sec_events")
        wait_ui(root, lambda: any(r["kind"] == "filing" for r in win.snapshot.records))
        win.selected_records()
        root.update()
        row = next(i for i, r in enumerate(win.record_rows) if r["key"] == ACC)
        win.events_tree.selection_set(str(row))
        win.focus_event_btn.invoke()
        root.update()
        tag = "eventDate2024-11-01"
        assert (
            win.focus_event[-1] == ACC
            and win.trace.find_withtag(tag)
            and win.book.select() == str(win.tabs["details"])
        )
        marker = win.trace.find_withtag(tag)[0]
        x, y, _, h = win.trace.coords(marker)
        win.trace.event_generate("<Motion>", x=round(x), y=round((y + h) / 2))
        win.trace.event_generate("<Button-1>", x=round(x), y=round((y + h) / 2))
        root.update()
        assert win.book.select() == str(win.tabs["events"]) and [r["key"] for r in win.record_rows] == [ACC]
        win.vars["cutoff"].set("2024-11-01T10:01:35Z")
        assert win.apply() and not win.record_rows
        win.detail(IDENTITY)
        root.update()
        assert not win.trace.find_withtag(tag)
        assert not errors
    finally:
        root.destroy()
