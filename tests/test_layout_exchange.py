from copy import deepcopy
import json

import pandas as pd
import pytest

from gui.chart_items import ChartItem
from workbench import layout_exchange as ex
from workbench.market import save_dataset
from workbench.store import Store
from workbench.workspace_layouts import new_layout


def market(store, offset=0):
    frame = pd.DataFrame(
        dict(
            date=['2026-11-02', '2026-11-03'],
            open=[10, 11],
            high=[12, 14 + offset],
            low=[9, 9],
            close=[11, 12 + offset],
            volume=[10, 0],
        )
    )
    return save_dataset(store, 'sh.600000', frame, 'tickflow', '前复权')


def anchor(store, ds, identity='b' * 64):
    store.execute(
        'INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        (
            identity,
            'test-job',
            'sh.600000',
            'MTR',
            '1',
            'daily',
            '2026-11-03',
            '2026-11-02',
            ds,
            '{"private":"never-copy-notebook"}',
            '2026-11-03',
        ),
    )
    return identity


def persist(store, lay, tools=None):
    old = store.load_ui_preferences(ex.NAMES[0])
    return store.save_ui_preferences(
        ex.NAMES[0],
        dict(
            layouts=[lay],
            active=lay['id'],
            toolbar=tools
            or dict(
                favorites=['trend', 'ray'],
                favoriteLayouts=[lay['id']],
                position=[0.3, 0.7],
                favoritesVisible=True,
            ),
        ),
        old['revision'],
    )


def fixture(root):
    a = Store(root)
    ds = market(a)
    ob = anchor(a, ds)
    layout = new_layout('盘面甲', 2, 2)
    layout.update(
        active=2, drawingScope='layout', replayAll=True, linkGroups={'0': 'A', '2': 'A', '3': 'off'}
    )
    layout['sync']['timeframe'] = True
    general = dict(
        code='sh.600000',
        name='my-private-label',
        source='tickflow',
        observation_id=ob,
        market_dataset_id=ds,
        market_asof='2026-11-03',
        anchor_asof='2026-11-03',
        manual=False,
    )
    layout['panes'] = [
        dict(
            timeframe='weekly',
            range=['2026-11-02', '2026-11-03'],
            item=dict(general, mode='candidate'),
            chartType='line',
        ),
        dict(timeframe='daily', item=dict(general, mode='watch', observation_id=None, manual=True)),
        dict(
            timeframe='m240',
            item=dict(
                code='binance.btcusdt',
                name='profile email',
                source='binance',
                observation_id=None,
                mode='watch',
                manual=True,
            ),
        ),
        dict(timeframe='monthly', range=None, item=None),
    ]
    persist(a, layout)
    a.save_ui_preferences(ex.NAMES[1], {'favorites': ['m15', 'monthly']}, 0)
    a.save_ui_preferences(ex.NAMES[2], {'私有样式': {'ema_length': 31, 'volume': True}}, 0)
    a.execute('INSERT INTO meta VALUES(?,?)', ('never-copy-broker-account', 'secret-token-123'))
    a.execute('INSERT INTO meta VALUES(?,?)', ('watch_name:sh.600000', 'private full name'))
    return a, layout, ds


def test_two_independent_profiles_no_market_fallback_or_private_state(tmp_path):
    a, layout, ds = fixture(tmp_path / 'a')
    raw = ex.export(a, layout['id'])
    for private in [
        b'my-private-label',
        b'profile email',
        b'never-copy',
        b'secret-token',
        b'private full name',
    ]:
        assert private not in raw
    b = Store(tmp_path / 'b')
    wrong = market(b, offset=3)
    anchor(b, wrong)
    v = ex.decode(raw)
    p = ex.plan(b, v)
    assert len(p['pending']) == 3
    assert all(pane.get('item') is None for pane in p['payload'][0]['layouts'][0]['panes'])
    assert ex.read_docs(b) == [dict(revision=0, data={})] * 3
    b.import_layout_exchange(v, p['digest'])
    saved = b.load_ui_preferences(ex.NAMES[0])['data']
    assert saved['layouts'][0]['panes'][2]['timeframe'] == 'm240'
    assert saved['layouts'][0]['panes'][0]['pendingBinding']['base'] == ds
    assert b.rows('SELECT count(*) AS n FROM watchlist')[0]['n'] == 0
    assert not b.rows("SELECT key FROM meta WHERE key='never-copy-broker-account'")
    # Original registered data and original observation restored locally, not imported by the package.
    assert market(b) == ds
    b.execute('UPDATE observations SET dataset_id=? WHERE id=?', (ds, 'b' * 64))
    p = ex.plan(b, v)
    assert len(p['pending']) == 1
    b.import_layout_exchange(v, p['digest'])
    ld, per, tpl = (entry['data'] for entry in ex.read_docs(b))
    assert len(ld['layouts']) == 1 and ld['toolbar']['favoriteLayouts'] == [layout['id']]
    lay = ld['layouts'][0]
    assert (
        lay['rows'] == 2
        and lay['columns'] == 2
        and lay['active'] == 2
        and lay['linkGroups'] == layout['linkGroups']
    )
    assert lay['panes'][0]['item']['observation_id'] == 'b' * 64 and lay['panes'][0]['chartType'] == 'line'
    assert lay['panes'][0]['range'] == layout['panes'][0]['range']
    assert lay['panes'][1]['item']['shape'] == {
        'kind': 'layout-pinned',
        'dataset_id': ds,
        'sha256': b.rows('SELECT sha256 FROM datasets WHERE id=?', (ds,))[0]['sha256'],
        'end': '2026-11-03',
    }
    assert lay['panes'][2]['item'] is None
    assert per['favorites'] == ['m15', 'monthly'] and tpl['私有样式']['ema_length'] == 31
    assert ex.decode(ex.export(b, lay['id']))['layout'] == v['layout']
    q = ex.plan(b, v)
    before = ex.read_docs(b)
    b.import_layout_exchange(v, q['digest'])
    assert ex.read_docs(b) == before
    # Boot of the actual historical renderer, not today's other dataset or a normal manual subscription.
    from gui.observation_chart import load_shape_chart

    loaded = load_shape_chart(b, ChartItem(**lay['panes'][1]['item']), {'interactive': True})
    assert (
        loaded['context']['context_kind'] == 'pinned'
        and '固定' in loaded['title']
        and '相似' not in loaded['title']
    )
    assert loaded['context']['frame'].close.iloc[-1] == 12 and loaded['boot']['live'] is None


def test_same_name_forks_edits_restore_and_preview_revisions_conflict(tmp_path):
    a, layout, _ = fixture(tmp_path / 'a')
    v = ex.decode(ex.export(a, layout['id']))
    b = Store(tmp_path / 'b')
    local = new_layout('盘面甲')
    local['id'] = layout['id']
    persist(b, local)
    b.save_ui_preferences(ex.NAMES[1], {'favorites': ['daily']}, 0)
    b.save_ui_preferences(ex.NAMES[2], {'私有样式': {'ema_length': 5}}, 0)
    q = ex.plan(b, v)
    assert q['name'] == '盘面甲（导入1）' and any('同名指标' in x for x in q['notices'])
    before = deepcopy(ex.read_docs(b))
    b.save_ui_preferences(ex.NAMES[1], {'favorites': ['weekly']}, 1)
    with pytest.raises(ValueError, match='重新预览'):
        b.import_layout_exchange(v, q['digest'])
    assert ex.read_docs(b)[0] == before[0] and ex.read_docs(b)[2] == before[2]
    good = ex.plan(b, v)
    b.import_layout_exchange(v, good['digest'])
    dbs = ex.read_docs(b)
    ld, per, tpl = [x['data'] for x in dbs]
    assert ld['layouts'][0] == local and ld['active'] == local['id'] and len(ld['layouts']) == 2
    assert (
        per['favorites'] == ['m15', 'weekly', 'monthly']
        and tpl['私有样式']['ema_length'] == 5
        and tpl['私有样式（导入1）']['ema_length'] == 31
    )
    # Edit that recovered copy independently; next import does not overwrite it.
    ld['layouts'][1]['name'] = '本机第二版'
    b.save_ui_preferences(ex.NAMES[0], ld, dbs[0]['revision'])
    q = ex.plan(b, v)
    b.import_layout_exchange(v, q['digest'])
    assert {x['name'] for x in ex.read_docs(b)[0]['data']['layouts']} == {
        '盘面甲',
        '本机第二版',
        '盘面甲（导入1）',
    }
    # Simulated removal from the target's layout list (not the source) is recoverable.
    d = b.load_ui_preferences(ex.NAMES[0])
    d['data']['layouts'] = [local]
    d['data']['toolbar']['favoriteLayouts'] = [local['id']]
    b.save_ui_preferences(ex.NAMES[0], d['data'], d['revision'])
    q = ex.plan(b, v)
    b.import_layout_exchange(v, q['digest'])
    assert len(ex.read_docs(b)[0]['data']['layouts']) == 2 and len(ex.read_docs(b)[2]['data']) == 2


def test_rollback_revokes_all_changes_on_last_store_write(tmp_path, monkeypatch):
    a, lay, _ = fixture(tmp_path / 'a')
    b = Store(tmp_path / 'b')
    v = ex.decode(ex.export(a, lay['id']))
    q = ex.plan(b, v)
    orig = b.execute

    def fail(sql, args=()):
        if args and args[0] == 'ui:chart_indicator_templates':
            raise OSError('simulated disk full')
        return orig(sql, args)

    monkeypatch.setattr(b, 'execute', fail)
    with pytest.raises(OSError):
        b.import_layout_exchange(v, q['digest'])
    assert ex.read_docs(b) == [dict(revision=0, data={})] * 3


def test_format_limits_integrity_and_vetted_refs(tmp_path):
    a, lay, _ = fixture(tmp_path / 'a')
    raw = ex.export(a, lay['id'])
    v = ex.decode(raw)
    assert v['layout']['panes'][0]['binding']['source'] == 'tickflow'
    for change in [
        lambda c: c['layout']['panes'][0]['binding'].update(path='../private'),
        lambda c: c.update(accounts={}),
        lambda c: c['templates'].update(X={'risk_budget': 222}),
        lambda c: c['layout']['panes'][0].update(chartType='unknown-script'),
        lambda c: c['layout'].update(columns=True),
        lambda c: c['toolbar'].update(favorites=['x']),
        lambda c: c.update(format='another-app'),
    ]:
        other = deepcopy(v)
        change(other)
        with pytest.raises((ValueError, TypeError)):
            ex.decode(ex._json(dict(value=other, sha256=ex._hash(other))))
    env = json.loads(raw)
    env['value']['layout']['name'] = '另一名字'
    for bad in [ex._json(env), b'[]', b'{"a":0,"a":1}', b'0' * ex.LIMIT + b'1']:
        with pytest.raises(ValueError):
            ex.decode(bad)


@pytest.mark.native_process
def test_native_workspace_menu_copies_separate_profiles_without_loading_another_feed(tmp_path, monkeypatch):
    import os
    import time

    if os.name != 'nt' and not os.environ.get('DISPLAY'):
        pytest.skip('native Tk needs a desktop')
    import tkinter as tk
    import ttkbootstrap as ttk
    from gui.chart_panel import ChartGrid
    from gui import layout_exchange as panel

    src, dst = (Store(tmp_path / n) for n in ('source', 'recipient'))
    lay = new_layout('研究布局', 2, 2)
    lay.update(active=1, linkGroups={'1': 'B'}, drawingScope='layout')
    missing = {'code': 'binance.btcusdt', 'kind': 'manual', 'source': 'binance'}
    lay['panes'] = [
        dict(timeframe='daily', item=None, range=None),
        dict(timeframe='m240', item=None, range=None, chartType='area', pendingBinding=missing),
    ]
    persist(src, lay)
    src.save_ui_preferences(ex.NAMES[1], {'favorites': ['m30', 'weekly']}, 0)
    src.save_ui_preferences(ex.NAMES[2], {'研究 EMA': {'ema_length': 13}}, 0)
    root = ttk.Window(themename='darkly')
    root.withdraw()
    out = tmp_path / 'layout.aplayout'
    asked = []
    responses = []

    def confirm(title, message, **kwargs):
        asked.append((title, message))
        return responses.pop(0)

    monkeypatch.setattr(panel.filedialog, 'askopenfilename', lambda **kw: str(out))
    monkeypatch.setattr(panel.filedialog, 'asksaveasfilename', lambda **kw: str(out))
    monkeypatch.setattr(panel.messagebox, 'askyesno', confirm)

    def popup_error(*args, **kw):
        raise AssertionError(str(args))

    monkeypatch.setattr(panel.messagebox, 'showerror', popup_error)

    def settled(controls):
        end = time.monotonic() + 6
        while controls._save_timer or controls._autosave_pending:
            root.update()
            time.sleep(0.03)
            assert time.monotonic() < end

    try:
        a = ChartGrid(root, src, interactive=True, auto_quotes=lambda: False)
        a.pack()
        a.restore_saved_layout()
        root.update()
        settled(a.controls)
        before = ex.read_docs(src)
        responses[:] = [False]
        a.controls._saved_layout_menu.invoke('导出当前个人布局包…')
        assert not out.exists() and ex.read_docs(src) == before
        responses[:] = [True]
        a.controls._saved_layout_menu.invoke('导出当前个人布局包…')
        assert ex.read(out)['layout']['panes'][1]['timeframe'] == 'm240'
        assert '研究 EMA' in asked[-1][1] and 'binance.btcusdt' in asked[-1][1]
        a.pack_forget()
        b = ChartGrid(root, dst, interactive=True, auto_quotes=lambda: False)
        b.pack()
        b.restore_saved_layout()
        root.update()
        settled(b.controls)
        old = ex.read_docs(dst)
        responses[:] = [False]
        b.controls._saved_layout_menu.invoke('预览并导入个人布局包…')
        assert old == ex.read_docs(dst)
        responses[:] = [True]
        b.controls._saved_layout_menu.invoke('预览并导入个人布局包…')
        assert '原动态源未绑定' in asked[-1][1] and '文件版本' in asked[-1][1]
        assert b.current_item() is None and b.controls.current['id'] != lay['id']
        menu = b.controls._saved_layout_menu
        choices = [
            menu.entrycget(i, 'label') for i in range(menu.index('end') + 1) if menu.type(i) == 'command'
        ]
        menu.invoke(next(label for label in choices if label.strip('★ ') == '研究布局'))
        root.update()
        assert b._shape == (2, 2) and b._active_slot == 1 and b._display_items == [None] * 4
        assert b._slots[1]._title_var.get() == '待绑定 · binance.btcusdt（未载入行情）'
        assert b.controls.current['panes'][1]['chartType'] == 'area'
        assert (
            set(b.controls.favorite_periods) == {'m30', 'weekly'} and lay['id'] in b.controls.favorite_layouts
        )
        assert '研究 EMA' in dst.load_ui_preferences(ex.NAMES[2])['data']
        assert not dst.rows('SELECT code FROM watchlist')
    finally:
        root.destroy()
