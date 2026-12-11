"""Privacy/atomicity acceptance for the explicit, layout-only geometry option."""

from copy import deepcopy

import pytest

from gui.chart_bridge import drawing_from_frontend, workspace_boot
from tests.test_layout_exchange import fixture, market, anchor, persist
from workbench import layout_exchange as ex
from workbench.chart_workspace import identity
from workbench.market import load_dataset
from workbench.store import Store
from workbench.workspace_layouts import new_layout

CODE = 'sh.600000'
KEY = identity(CODE, 'tickflow', '前复权')
ROWS = [{'date': '2026-11-02'}, {'date': '2026-11-03'}]


def seed(root):
    s, lay, ds = fixture(root)
    lay['panes'][0]['timeframe'] = 'daily'
    persist(s, lay)

    def line(id_, kind='trend', scope=None, **opts):
        obj = dict(
            id=id_,
            type=kind,
            a={'index': 0, 'date': ROWS[0]['date'], 'value': 10.4},
            b={'index': 1, 'date': ROWS[1]['date'], 'value': 11.3},
            priceBasis='前复权',
            priceDataset=ds,
            visible=True,
            createdAtDate=ROWS[1]['date'],
            createdAtIndex=1,
            color='#2962ff',
            width=2,
        )
        if scope is not False:
            obj['shareScope'] = scope or dict(kind='layout', layout=lay['id'], pane='0')
        obj.update(opts)
        return drawing_from_frontend(obj, ROWS)

    good = line('trend-817263562345')
    private = [
        line('leak-private', scope=dict(kind='pane', layout=lay['id'], pane='0')),
        line('leak-global', scope=dict(kind='global', layout=lay['id'], pane='0')),
        line('leak-legacy', scope=False),
        line('leak-text', text='private-text-191'),
        line('leak-different-layout', scope=dict(kind='layout', layout='e' * 32, pane='0')),
        line('leak-wrongpane', scope=dict(kind='layout', layout=lay['id'], pane='3')),
        line('leak-untrusted-dataset', priceDataset='f' * 64),
        line('leak-other-basis', priceBasis='不复权'),
        line('leak-label', name='private-label-345'),
        line('leak-hidden', visible=False),
        line('leak-locked', locked=True),
        line('leak-extra', broker='ZZ-SECRET'),
        line('leak-old-price', priceDataset=None),
        line('leak-plan', 'long', stop=8.2),
        line('leak-future', createdAtDate='2026-11-04'),
        line('leak-linked'),
    ]
    doc = s.chart_document(KEY)
    doc['drawings'] = [good, *private]
    # Ordinary chart alert binding must exclude the related geometry, never export the rule.
    # Emulate an older linked alert without relying on editor-only syntax; only drawing_id is tested.
    doc['alerts'] = []
    s.save_chart_document(KEY, doc, 0)
    s.execute(
        "UPDATE meta SET value=json_insert(value,'$.alerts[#]',json(?)) WHERE key=?",
        ('{"id":"alert-private","drawing_id":"leak-linked"}', 'chart_workspace:' + KEY),
    )
    return s, lay, ds


def test_default_never_reads_geometry_and_explicit_export_only_sanitized_fresh_scope(tmp_path, monkeypatch):
    a, lay, ds = seed(tmp_path / 'source')
    import workbench.layout_geometry as geo

    real = geo._safe_rows

    def forbidden(*args):
        raise AssertionError('default operation read drawing data')

    monkeypatch.setattr(geo, '_safe_rows', forbidden)
    default = ex.decode(ex.export(a, lay['id']))
    assert default['format'] == ex.FORMAT and 'geometry' not in default
    monkeypatch.setattr(geo, '_safe_rows', real)
    raw = ex.export(a, lay['id'], include_geometry=True)
    v = ex.decode(raw)
    assert len(v['geometry']) == 1 and v['geometry'][0]['type'] == 'trend'
    geom = v['geometry'][0]
    assert (
        geom['points'] == [['2026-11-02', 10.4], ['2026-11-03', 11.3]]
        and geom['dataset'] == ds
        and geom['pane'] == 0
    )
    assert set(geom) == {'pane', 'dataset', 'ref', 'created', 'color', 'width', 'type', 'points'}
    for private in ('leak-', 'broker', 'risk_budget', 'private-', 'ZZ-SECRET', 'trend-817263562345'):
        assert private.encode() not in raw


def test_import_requires_separate_optin_and_exact_target_source_never_borrows_latest(tmp_path):
    a, lay, ds = seed(tmp_path / 'source')
    v = ex.decode(ex.export(a, lay['id'], include_geometry=True))
    b = Store(tmp_path / 'dest')
    alt = market(b, offset=2)
    anchor(b, alt)
    p = ex.plan(b, v, include_geometry=True)
    assert p['geometry']['added'] == 0 and p['geometry']['unavailable'] == 1
    b.import_layout_exchange(v, p['digest'], include_geometry=True)
    assert not b.rows('SELECT 1 FROM meta WHERE key=?', ('chart_workspace:' + KEY,))
    assert market(b) == ds
    b.execute('UPDATE observations SET dataset_id=? WHERE id=?', (ds, 'b' * 64))
    default = ex.plan(b, v)
    assert default['geometry'] is None
    b.import_layout_exchange(v, default['digest'])
    assert not b.rows('SELECT 1 FROM meta WHERE key=?', ('chart_workspace:' + KEY,))
    original = ex.read_docs(b)
    q = ex.plan(b, v, include_geometry=True)
    assert q['geometry']['added'] == 1
    # Mutated-on-disk fingerprint after preview must prevent even a preference write.
    path = b.root / b.rows('SELECT path FROM datasets WHERE id=?', (ds,))[0]['path']
    exact = path.read_bytes()
    path.write_bytes(exact + b'\n')
    with pytest.raises(ValueError, match='重新预览'):
        b.import_layout_exchange(v, q['digest'], include_geometry=True)
    assert ex.read_docs(b) == original and not b.chart_document(KEY)['drawings']
    path.write_bytes(exact)
    q = ex.plan(b, v, include_geometry=True)
    b.import_layout_exchange(v, q['digest'], include_geometry=True)
    final = b.chart_document(KEY)
    obj = final['drawings'][0]
    assert (
        obj['web']['shareScope'] == dict(kind='layout', layout=lay['id'], pane='0')
        and obj['points'] == v['geometry'][0]['points']
    )
    assert not final['alerts'] and obj['id'] != 'trend-817263562345'
    frame, record = load_dataset(b, ds)

    def rendered(layout_id):
        return workspace_boot(
            b,
            dict(
                frame=frame,
                record=record,
                code=CODE,
                context_kind='watch',
                timeframe='daily',
                workspace={'layout': layout_id, 'pane': '0', 'defaultScope': 'pane'},
            ),
        )['drawings']

    assert len(rendered(lay['id'])) == 1 and not rendered('1' * 32)
    again = ex.plan(b, v, include_geometry=True)
    assert again['geometry']['existing'] == 1
    b.import_layout_exchange(v, again['digest'], include_geometry=True)
    assert b.chart_document(KEY)['revision'] == final['revision']
    # Preserve independently edited recipient geometry; keep both versions and never overwrite it.
    final['drawings'][0]['points'][0][1] = 9.7
    b.save_chart_document(KEY, final, final['revision'])
    separate = ex.plan(b, v, include_geometry=True)
    assert separate['geometry']['copies'] == 1
    b.import_layout_exchange(v, separate['digest'], include_geometry=True)
    assert sorted(x['points'][0][1] for x in b.chart_document(KEY)['drawings']) == [9.7, 10.4]


def test_concurrent_scope_edit_rollback_and_invalid_file_are_never_partial(tmp_path, monkeypatch):
    a, lay, ds = seed(tmp_path / 'a')
    v = ex.decode(ex.export(a, lay['id'], include_geometry=True))
    b = Store(tmp_path / 'b')
    assert market(b) == ds
    anchor(b, ds)
    collision = new_layout(lay['name'])
    persist(b, collision)
    q = ex.plan(b, v, include_geometry=True)
    assert q['id'] != lay['id']
    before = ex.read_docs(b)
    # An unrelated local chart change invalidates the preview; no UI namespace is committed.
    doc = b.chart_document(KEY)
    doc['settings']['ema_length'] = 19
    b.save_chart_document(KEY, doc, 0)
    with pytest.raises(ValueError, match='重新预览'):
        b.import_layout_exchange(v, q['digest'], include_geometry=True)
    assert ex.read_docs(b) == before and not b.chart_document(KEY)['drawings']
    q = ex.plan(b, v, include_geometry=True)
    original = b.execute

    def full(sql, args=()):
        if "json_insert(value,'$.drawings[#]'" in sql:
            raise OSError('simulated full disk')
        return original(sql, args)

    with monkeypatch.context() as change:
        change.setattr(b, 'execute', full)
        with pytest.raises(OSError):
            b.import_layout_exchange(v, q['digest'], include_geometry=True)
    assert ex.read_docs(b) == before and not b.chart_document(KEY)['drawings']
    b.import_layout_exchange(v, q['digest'], include_geometry=True)
    assert b.chart_document(KEY)['drawings'][0]['web']['shareScope']['layout'] == q['id']
    assert b.chart_document(KEY)['settings']['ema_length'] == 19
    for patch in [
        dict(pane=3),
        dict(type='long'),
        dict(text='a'),
        dict(dataset='e' * 64),
        dict(points=[['1999-01-01', 2], ['2026-11-03', float('inf')]]),
    ]:
        altered = deepcopy(v)
        altered['geometry'][0].update(patch)
        with pytest.raises(ValueError):
            ex.decode(ex._json({'value': altered, 'sha256': ex._hash(altered)}))


def test_geometry_export_rechecks_scope_after_file_confirmation_and_refuses_replay(tmp_path, monkeypatch):
    """Drive the real Tk callback with a synthetic grid owner; Windows also exercises its menu."""
    from types import SimpleNamespace
    from gui import layout_exchange as panel

    src, lay, ds = seed(tmp_path / 'source')
    doc = src.load_ui_preferences(ex.NAMES[0])
    controls = SimpleNamespace(
        grid=object(),
        store=src,
        _enabled=True,
        _load_error=None,
        _saving_layout=lambda: False,
        revision=doc['revision'],
        current=lay,
        states={},
        _layout_payload=lambda **kw: doc['data'],
        caption=SimpleNamespace(set=lambda x: None),
    )
    path = tmp_path / 'unchanged.aplayout'
    path.write_bytes(b'already here')
    errors = []
    messages = []
    monkeypatch.setattr(panel.filedialog, 'asksaveasfilename', lambda **kw: str(path))
    monkeypatch.setattr(panel.messagebox, 'showerror', lambda heading, msg, **kw: errors.append(msg))

    def changed_scope(title, body, **kw):
        messages.append(body)
        # Tighten the only eligible geometry to this one pane during the confirmation.
        src.execute(
            "UPDATE meta SET value=json_set(value,'$.drawings[0].web.shareScope.kind','pane', "
            "'$.revision',2) WHERE key=?",
            ('chart_workspace:' + KEY,),
        )
        return True

    monkeypatch.setattr(panel.messagebox, 'askyesno', changed_scope)
    panel.exchange_dialog(controls, 'export-geometry')
    assert path.read_bytes() == b'already here' and '共享范围' in errors[-1] and '1 个' in messages[-1]
    assert not any('private-text' in x or 'leak-' in x for x in messages + errors)
    controls.states[0] = {'replay': True}
    panel.exchange_dialog(controls, 'export-geometry')
    assert '回放' in errors[-1] and path.read_bytes() == b'already here'


@pytest.mark.native_process
def test_native_geometry_menu_source_and_recipient_each_opt_in(tmp_path, monkeypatch):
    import os
    import time

    if os.name != 'nt' and not os.environ.get('DISPLAY'):
        pytest.skip('native Tk needs a desktop')
    import ttkbootstrap as ttk
    from gui.chart_panel import ChartGrid
    from gui import layout_exchange as panel

    src, lay, ds = seed(tmp_path / 'source')
    # Keep just a fixed history pane. The controller never subscribes or consults current data.
    rec = src.rows('SELECT sha256 FROM datasets WHERE id=?', (ds,))[0]
    lay.update(rows=1, columns=1, active=0, linkGroups={})
    lay['panes'] = [
        dict(
            timeframe='daily',
            range=None,
            item=dict(
                code=CODE,
                name=CODE,
                source='tickflow',
                observation_id=None,
                mode='watch',
                shape=dict(kind='layout-pinned', dataset_id=ds, sha256=rec['sha256'], end='2026-11-03'),
            ),
        )
    ]
    persist(src, lay)
    src.execute(
        "UPDATE meta SET value=json_set(value,'$.alerts',json('[]')) WHERE key=?", ('chart_workspace:' + KEY,)
    )
    # Removing the synthetic legacy alert above would release its own linked line, intentionally remove this test fixture line too.
    src.execute(
        "UPDATE meta SET value=json_remove(value,'$.drawings[16]') WHERE key=?", ('chart_workspace:' + KEY,)
    )
    dst = Store(tmp_path / 'target')
    assert market(dst) == ds
    path = tmp_path / 'geom.aplayout'
    root = ttk.Window(themename='darkly')
    root.withdraw()
    decision = []
    messages = []
    errors = []
    monkeypatch.setattr(panel.filedialog, 'askopenfilename', lambda **kw: str(path))
    monkeypatch.setattr(panel.filedialog, 'asksaveasfilename', lambda **kw: str(path))
    monkeypatch.setattr(
        panel.messagebox, 'askyesno', lambda title, msg, **kw: (messages.append(msg), True)[1]
    )
    monkeypatch.setattr(panel.messagebox, 'askyesnocancel', lambda *args, **kw: decision.pop(0))
    monkeypatch.setattr(panel.messagebox, 'showerror', lambda title, msg, **kw: errors.append(msg))

    def settled(c):
        end = time.monotonic() + 12
        while c._autosave_pending or c._save_timer:
            root.update()
            time.sleep(0.03)
            assert time.monotonic() < end

    from gui.chart_embed import EmbeddedChartHost

    # Exercise real Tk menus, not a live WebView profile; actual production boot is tested separately.
    monkeypatch.setattr(EmbeddedChartHost, 'available', staticmethod(lambda: False))
    try:
        a = ChartGrid(root, src, interactive=True, auto_quotes=lambda: False)
        a.restore_saved_layout()
        a.pack()
        root.update()
        settled(a.controls)
        a.controls._saved_layout_menu.invoke('导出当前个人布局包…')
        assert not errors and 'geometry' not in ex.read(path)
        a.controls._saved_layout_menu.invoke('另存布局包（含布局内简单几何）…')
        assert not errors and len(ex.read(path)['geometry']) == 1 and '不预览这些内容' in messages[-1]
        a.pack_forget()
        b = ChartGrid(root, dst, interactive=True, auto_quotes=lambda: False)
        b.restore_saved_layout()
        b.pack()
        root.update()
        settled(b.controls)
        decision[:] = [False]
        b.controls._saved_layout_menu.invoke('预览并导入个人布局包…')
        assert not errors and not dst.chart_document(KEY)['drawings']
        decision[:] = [True]
        b.controls._saved_layout_menu.invoke('预览并导入个人布局包…')
        assert not errors and len(dst.chart_document(KEY)['drawings']) == 1
        assert '新增 1' in messages[-1] and '不预览这些内容' in messages[-1]
        assert dst.chart_document(KEY)['drawings'][0]['web']['shareScope']['layout'] == lay['id']
    finally:
        root.destroy()
