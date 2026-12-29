"""Research isolation, timing and real Tk navigation for WDP."""

import os
import time
import numpy as np
import pandas as pd
import pytest

from workbench.wdp_scales import current, candidates
from workbench.wdp_review import scan
from workbench.store import Store
from workbench.market import save_dataset


def series():
    dates = pd.bdate_range("2023-01-02", periods=404).strftime("%Y-%m-%d")
    c = np.interp(
        np.arange(404),
        [0, 320, 335, 350, 360, 370, 380, 390, 400, 401, 402, 403],
        [20, 21, 14, 30, 23, 28, 21, 26, 20, 21, 20.7, 21.5],
    )
    return pd.DataFrame(
        dict(date=dates, open=c, high=c + 0.3, low=c - 0.3, close=c, volume=100)
    )


def test_wdp_attempt_and_prefix():
    f = series()
    item = current(f)
    assert item and item["bull"] and item["again"] == f.date.iloc[-1]
    assert item["points"] == f.date.iloc[350:401:10].tolist()
    assert item["visible"] <= item["again"] and item["support"] >= 2
    for n in range(401, 404):
        assert current(f.iloc[:n]) is None
    a = f.iloc[:, 1:].to_numpy(float)
    future = np.tile([11.0, 11.3, 10.7, 11.0, 200.0], (45, 1))
    dates = f.date.tolist() + [f"2099-{j:03d}" for j in range(45)]
    assert dict(candidates(np.vstack([a, future]), dates))[403] == item
    f.loc[403, "volume"] = 0
    assert current(f) is None
    f.loc[402, "high"] = np.nan
    with pytest.raises(ValueError):
        current(f)


def test_wdp_age_expiry_and_no_duplicates():
    f = series()
    assert len(list(candidates(f.iloc[:, 1:].to_numpy(float), f.date.tolist()))) == 1
    f.loc[403, "date"] = f.date.iloc[-2]
    with pytest.raises(ValueError):
        current(f)
    assert current(f.head(124)) is None


def test_wdp_missing_directory(tmp_path):
    store = Store(tmp_path)
    with pytest.raises(ValueError, match="同步"):
        scan(store.root)


def fixtures(tmp_path):
    import json

    store = Store(tmp_path)
    f = series()
    days = f.date.tolist()
    store.write_artifact(
        "sources/tickflow/trading_calendar.json",
        json.dumps(dict(start=days[0], end=days[-1], trading_days=days)).encode(),
    )
    store.write_artifact(
        "sources/tickflow/universe.csv",
        b"code,code_name,tradeStatus\nsh.600000,A,unknown\nsh.600001,B,unknown\n",
    )
    store.execute(
        "insert or replace into meta(key,value) values (?,?)",
        ("universe_date:tickflow", days[-1]),
    )
    save_dataset(store, "600000", f, "tickflow", "前复权")
    return store


def test_wdp_read_only_and_bad_files(tmp_path):
    store = fixtures(tmp_path)
    tables = ["plans", "observations", "registry", "jobs"]
    before = [store.rows("select * from " + t) for t in tables]
    result = scan(store.root)
    assert result["expected"] == 2 and result["computed"] == 1 and not result["errors"]
    assert result["gaps"][0]["category"] == "missing_dataset"
    assert [i["code"] for i in result["items"]] == ["sh.600000"]
    assert before == [store.rows("select * from " + t) for t in tables]
    (store.root / store.rows("select path from datasets")[0]["path"]).write_bytes(
        b"bad"
    )
    with pytest.raises(ValueError, match="准入"):
        scan(store.root)


@pytest.mark.native_process
@pytest.mark.skipif(
    os.name != "nt" and not os.getenv("DISPLAY"), reason="需要 Windows 或隔离 X 显示"
)
def test_wdp_desktop(tmp_path):
    import ttkbootstrap as ttk
    from gui.afterhours import AfterhoursPage
    from gui.wdp_review import Review

    root = ttk.Window(themename="darkly")
    root.withdraw()
    try:
        page = AfterhoursPage(root, store=fixtures(tmp_path))
        page.wdp_button.invoke()
        w = next(c for c in page.winfo_children() if isinstance(c, Review))
        w.withdraw()
        w.start_button.invoke()
        start = time.monotonic()
        while w.running and time.monotonic() - start < 15:
            root.update()
            time.sleep(0.01)
        assert w.report and len(w.report["items"]) == 1, w.status.get()
        assert "L3?" in w.notes.get()
        w.close()
    finally:
        root.destroy()


def test_wdp_manual_registration_is_not_a_formal_strategy(tmp_path):
    from core.strategy_registry import StrategyRegistry
    from workbench.strategies import catalog, set_active
    from workbench.manual_review_registry import manual_review_catalog
    from workbench.service import Service
    from tests.test_workbench import wait_for

    store = fixtures(tmp_path)
    formal = catalog(store)
    assert [s.id for s in formal.values() if s.state == 'active'] == StrategyRegistry.list_strategies()
    assert len(StrategyRegistry.list_strategies()) == 6
    spec = manual_review_catalog()['WDP-R1']
    assert spec.id not in formal and spec.source == 'tickflow' and spec.timeframe == 'daily'
    assert not hasattr(spec, 'instance')
    assert spec.state == 'research'
    # The stable acceleration controllers bind the exact strategy-adapter file
    # bytes; a semantically neutral edit to that module would still force OFF.
    from workbench.store import ROOT, digest
    from workbench import mtr_acceleration, three_k_acceleration, gap_family_acceleration
    adapter_sha = digest((ROOT / 'workbench' / 'strategies.py').read_bytes())
    assert all(adapter_sha == module.EXPECTED_ADAPTER_SHA for module in (
        mtr_acceleration, three_k_acceleration, gap_family_acceleration
    ))
    before = [store.rows('SELECT * FROM ' + t) for t in ('plans', 'observations', 'registry')]
    assert spec.run(store.root, lambda *_: None, lambda: None) == scan(store.root)
    with pytest.raises(KeyError):
        set_active(store, spec.id, True, '不能启用为正式策略')
    service = Service(store)
    try:
        job = service.submit('scan', dict(
            datasets=[r['id'] for r in store.rows('SELECT id FROM datasets')],
            strategies=[spec.id], timeframes=['daily'], asof=series().date.iloc[-1]))
        assert wait_for(store, job)['status'] == 'failed'
        assert before == [store.rows('SELECT * FROM ' + t) for t in ('plans', 'observations', 'registry')]
    finally:
        service.pool.shutdown()


@pytest.mark.native_process
@pytest.mark.skipif(
    os.name != "nt" and not os.getenv("DISPLAY"), reason="需要 Windows 或隔离 X 显示"
)
def test_wdp_is_selectable_in_normal_premarket_scan_route(tmp_path):
    from unittest.mock import Mock
    import ttkbootstrap as ttk
    from core.strategy_registry import StrategyRegistry
    from gui.toolbar import ToolBar
    from gui.wdp_review import Review, open_review
    from workbench.sources import set_market_source

    store = fixtures(tmp_path)
    set_market_source(store, 'tickflow')
    service = Mock()
    service.submit.side_effect = ValueError('验收：禁止提交正式任务')
    before = [store.rows('SELECT * FROM ' + t) for t in ('plans', 'observations', 'registry', 'jobs')]
    root = ttk.Window(themename="darkly")
    root.withdraw()
    try:
        toolbar = ToolBar(root, store=store, service=service)
        toolbar.pack(fill='x')
        menu = root.nametowidget(str(toolbar.strategy_scope_button.cget('menu')))
        labels = {str(menu.entrycget(i, 'label')): i for i in range(menu.index('end') + 1)
                  if menu.type(i) != 'separator'}
        wdp_entry = next(i for label, i in labels.items() if label.startswith('WDP-R1'))
        assert toolbar._selected_strategies() == StrategyRegistry.list_strategies()
        assert toolbar._manual_review_key.get() == ''
        assert toolbar.strategy_scope_button.cget('text') == '策略：全部'

        menu.invoke(wdp_entry)
        assert toolbar._manual_review_key.get() == 'WDP-R1'
        assert '实验' in toolbar.strategy_scope_button.cget('text')
        toolbar.btn_auto.invoke()
        assert '只支持手动' in toolbar._status.get()
        service.submit.assert_not_called()
        toolbar.btn_scan.invoke()
        review = next(c for c in toolbar.winfo_children() if isinstance(c, Review))
        review.withdraw()
        start = time.monotonic()
        while review.running and time.monotonic() - start < 15:
            root.update()
            time.sleep(0.01)
        assert review.report and len(review.report['items']) == 1, review.status.get()
        assert review.report == scan(store.root)
        assert 'L3?' in review.notes.get() and '收敛' in review.notes.get()
        assert open_review(root, store) is review
        assert before == [store.rows('SELECT * FROM ' + t) for t in ('plans', 'observations', 'registry', 'jobs')]
        service.submit.assert_not_called()

        menu.invoke(labels['返回正式策略（保留原勾选）'])
        assert toolbar._manual_review_key.get() == ''
        assert toolbar._selected_strategies() == StrategyRegistry.list_strategies()
        toolbar.btn_scan.invoke()
        assert service.submit.call_args.args[0] == 'scan'
        assert service.submit.call_args.args[1]['strategies'] == StrategyRegistry.list_strategies()
        service.submit.reset_mock()
        toolbar.btn_auto.invoke()
        assert service.submit.call_args.args[0] == 'premarket'
        assert service.submit.call_args.args[1]['strategies'] == StrategyRegistry.list_strategies()
        review.close()
    finally:
        root.destroy()
