"""回归：流水线缓存 key 必须包含快照输入（Issue #134）。

PR #128（界面缓存）与 PR #129（客户端读快照）合并后，快照输入没有进
`MatchList.load_from_store` 的 `_pipeline_cache` key：走快照轨时，服务
端换了新快照文件、而本地库/回执/引擎指纹都不变，界面会命中旧缓存、
继续显示上一份候选（静默旧数据）。`gui/data.py::snapshot_inputs()` 的
行为本体已由 test_premarket_snapshot 的专门用例覆盖；本用例只钉住
“key 组成确实调用了它”这条联动，防止重构时再次静默丢失。
"""
import inspect

import pytest

from gui import match_list


def test_pipeline_cache_key_includes_snapshot_inputs():
    source = inspect.getsource(match_list.MatchList.load_from_store)
    # key 元组从 "key = (" 起、到缓存查表 "cached = getattr" 止，
    # snapshot_inputs() 必须出现在这段之内（即确实进了 key 组成）。
    key_block = source.split("key = (", 1)[1].split("cached = getattr", 1)[0]
    assert "snapshot_inputs()" in key_block


@pytest.mark.parametrize('worker', [False, True], ids=['refresh', 'startup'])
def test_scan_receipt_window_invalidates_candidate_cache(tmp_path, monkeypatch, worker):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from gui import data
    from gui.startup_reads import match_rows
    from workbench.store import Store

    store = Store(tmp_path / 'runtime')
    panel = SimpleNamespace(
        _background_reads=False, _labels={}, _filter_key=None,
        _refresh_filters=Mock(), _choose=Mock(), _show_shape_error=Mock(),
    )
    load = Mock(return_value={})
    monkeypatch.setattr(data, 'load_candidates', load)
    # Keep the other key inputs constant so they cannot mask a stale receipt token.
    monkeypatch.setattr(data, 'data_inputs', lambda store: ())
    monkeypatch.setattr(data, 'snapshot_inputs', lambda: ())

    cached = None

    def refresh():
        nonlocal cached
        if worker:
            result = match_rows(store.root, ('weekly', (), 'baostock', (), cached))
            cached = result['cache']
        else:
            match_list.MatchList.load_from_store(panel, store, timeframe='weekly')
            cached = panel._pipeline_cache
        return cached[0]

    insert = 'INSERT INTO jobs(id,kind,status,created,spec,result) VALUES(?,?,?,?,?,?)'
    with store.connect() as db:
        db.executemany(insert, ((str(i), 'scan', 'completed', 'same', '{}', '{"n":1}')
                                for i in range(33)))

    initial = refresh()
    assert refresh() == initial
    assert load.call_count == 1
    store.execute("UPDATE jobs SET result=? WHERE id='0'", ('{"n":2}',))
    assert refresh() == initial
    assert load.call_count == 1

    store.execute("UPDATE jobs SET result=? WHERE id='1'", ('{"n":2}',))
    rewritten = refresh()
    assert rewritten != initial
    assert load.call_count == 2
    assert refresh() == rewritten
    assert load.call_count == 2

    store.execute(insert, ('33', 'scan', 'completed', 'same', '{}', '{"n":1}'))
    assert refresh() != rewritten
    assert load.call_count == 3
    store.execute("DELETE FROM jobs WHERE id='33'")
    assert refresh() == rewritten
    assert load.call_count == 4
