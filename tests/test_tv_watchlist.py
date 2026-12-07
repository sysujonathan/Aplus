from copy import deepcopy
import os
from types import SimpleNamespace

import pytest

from workbench.store import Store
from workbench.tv_watchlist import MAX_BYTES, format_watchlist, parse_watchlist, read_watchlist, write_watchlist
from workbench.watch_views import WatchViews


def test_tradingview_text_round_trip_preserves_exchange_order_and_sections(tmp_path):
    path = tmp_path / '盘前.txt'
    path.write_text('INDEX:000001,SZSE:000001\n###ETF,sse:513000, SZSE:159570\n'
                    '###跨市场,BINANCE:BTCUSDT,CME_MINI:ES1!,SSE:513000\r\n'
                    'BSE:500570,HKEX:700, BINANCE:BTCUSDT.P', encoding='utf-8-sig')

    preview = read_watchlist(path)
    assert preview.codes == ['sh.000001', 'sz.000001', 'sh.513000', 'sz.159570', 'binance.btcusdt', 'cme.es']
    assert preview.sections == {'sh.513000': 'ETF', 'sz.159570': 'ETF',
                                'binance.btcusdt': '跨市场', 'cme.es': '跨市场'}
    assert preview.unsupported == ['BSE:500570', 'HKEX:700', 'BINANCE:BTCUSDT.P']
    assert preview.duplicates == 1
    assert preview.section_names == ['ETF', '跨市场']

    text, skipped = format_watchlist([*preview.codes, 'bj.920001'], preview.sections)
    assert text == 'SSE:000001,SZSE:000001,###ETF,SSE:513000,SZSE:159570,###跨市场,BINANCE:BTCUSDT,CME_MINI:ES1!'
    assert skipped == ['bj.920001']
    write_watchlist(path, text)
    reread = read_watchlist(path)
    assert reread.codes == preview.codes and reread.sections == preview.sections
    assert reread.section_names == preview.section_names
    assert not reread.unsupported and reread.duplicates == 0


def test_unsectioned_tickers_precede_named_sections_and_invalid_section_is_reported():
    codes = ['sh.600000', 'sh.600010', 'sz.000001', 'sh.600001']
    text, skipped = format_watchlist(codes, {'sh.600000': '盘前', 'sh.600010': '长线', 'sh.600001': '盘前'})
    assert text == 'SZSE:000001,###盘前,SSE:600000,SSE:600001,###长线,SSE:600010'
    assert not skipped
    with pytest.raises(ValueError, match='分组名'):
        format_watchlist(codes, {'sh.600000': '盘前,波段'})
    with pytest.raises(ValueError, match='分组名'):
        parse_watchlist('###,SSE:600000')


def test_watchlist_text_rejects_oversize_and_invalid_utf8(tmp_path):
    path = tmp_path / 'watch.txt'
    path.write_bytes(b'\xff\xfe\xff')
    with pytest.raises(UnicodeDecodeError):
        read_watchlist(path)
    with path.open('wb') as stream:
        stream.seek(MAX_BYTES)
        stream.write(b',')
    with pytest.raises(ValueError, match='2 MB'):
        read_watchlist(path)


def test_imported_watchlist_keeps_existing_notes_and_orders_new_members(tmp_path):
    store = Store(tmp_path)
    code = store.add_manual_watch('sh.513000', '原标的名称', '原备注')
    original = WatchViews(store)
    old_id = original.create('旧列表')
    original.add(code)
    original.flag(code, 'green')
    store.add_manual_watch('sh.600000', notes='已结束的备注')
    store.update_watch('sh.600000', '已结束的备注', active=False)
    store.execute('UPDATE watchlist SET updated=? WHERE code=?', ('2025-01-01T01:00:00', code))
    original_row = dict(store.rows('SELECT * FROM watchlist WHERE code=?', (code,))[0])

    preview = parse_watchlist('###券商,SZSE:000001,SSE:513000,SSE:600000')
    imported = original.import_list('新列表', preview.codes, preview.sections)

    reopened = WatchViews(Store(tmp_path))
    assert reopened.data['active'] == imported
    assert reopened.collection(old_id)['codes'] == [code]
    assert reopened.collection()['codes'] == preview.codes
    assert reopened.data['sections'][imported] == preview.sections
    assert reopened.data['flags'] == {code: 'green'}
    pool = store.rows('SELECT code,observation_id,notes FROM watchlist ORDER BY code')
    assert [(row['code'], row['observation_id'], row['notes']) for row in pool] == [
        ('sh.513000', '', '原备注'), ('sh.600000', '', '已结束的备注'), ('sz.000001', '', '')]
    assert dict(store.rows('SELECT * FROM watchlist WHERE code=?', (code,))[0]) == original_row
    assert store.rows('SELECT active FROM watchlist WHERE code=?', ('sh.600000',))[0]['active'] == 1
    assert not store.rows('SELECT * FROM observations') and not store.rows('SELECT * FROM plans')


def test_stale_or_duplicate_list_import_writes_no_symbols_or_membership(tmp_path):
    store = Store(tmp_path)
    stale = WatchViews(store)
    current = WatchViews(store)
    current.create('已有列表')
    before = deepcopy(stale.data)
    with pytest.raises(ValueError, match='另一窗口'):
        stale.import_list('新名称', ['sh.600000'], {})
    with pytest.raises(ValueError, match='名称已存在'):
        current.import_list('已有列表', ['sh.600000'], {})
    assert stale.data == before
    assert store.rows('SELECT code FROM watchlist') == []
    assert [item['name'] for item in WatchViews(store).data['lists']] == ['已有列表']


def test_section_order_and_empty_sections_round_trip(tmp_path):
    preview = parse_watchlist('###候补,###观察,SSE:600000,###空组')
    assert preview.section_names == ['候补', '观察', '空组']
    store = Store(tmp_path)
    views = WatchViews(store)
    views.import_list('分组', preview.codes, preview.sections, preview.section_names)
    views.reorder_section('空组', -1, preview.codes)
    reopened = WatchViews(store)
    text, skipped = format_watchlist(preview.codes, reopened.sections(), reopened.section_names(preview.codes))
    assert text == '###候补,###空组,###观察,SSE:600000'
    assert not skipped
    assert parse_watchlist(text).section_names == ['候补', '空组', '观察']
    empty = parse_watchlist('###计划,###候补')
    views = WatchViews(store)
    views.import_list('空模板', empty.codes, empty.sections, empty.section_names)
    assert views.collection()['codes'] == [] and views.section_names() == ['计划', '候补']


def test_legacy_sections_can_be_renamed_moved_and_removed_without_touching_watches(tmp_path):
    store = Store(tmp_path)
    one = store.add_manual_watch('sh.600000', notes='保留备注')
    two = store.add_manual_watch('sz.000001')
    other = store.add_manual_watch('sh.513000')
    before = [dict(row) for row in store.rows('SELECT * FROM watchlist ORDER BY code')]
    saved = {'order': {'all': [two, one, other]}, 'sections': {'all': {one:'长线', two:'ETF'}}}
    store.save_ui_preferences('watch_views', saved, 0)

    views = WatchViews(store)
    assert views.section_names([two, one, other]) == ['ETF', '长线']
    views.create_section('待看', [two, one, other])
    views.rename_section('ETF', '波段', [two, one, other])
    views.move_symbol(other, '长线', [two, one, other], before=one)
    views.remove_section('波段', [two, other, one])
    reopened = WatchViews(store)
    assert reopened.section_names() == ['长线', '待看']
    assert reopened.sections() == {one:'长线', other:'长线'}
    assert reopened.data['order']['all'] == [two, other, one]
    assert [dict(row) for row in store.rows('SELECT * FROM watchlist ORDER BY code')] == before


def test_conflicting_section_edit_preserves_saved_and_local_preferences(tmp_path):
    store = Store(tmp_path)
    stale, current = WatchViews(store), WatchViews(store)
    current.create_section('先保存')
    local = deepcopy(stale.data)
    with pytest.raises(ValueError, match='另一窗口'):
        stale.create_section('后保存')
    assert stale.data == local
    assert WatchViews(store).section_names() == ['先保存']


def test_copy_preserves_order_and_empty_sections_and_favorites_are_per_list(tmp_path):
    store = Store(tmp_path)
    original = parse_watchlist('###预备,###波段,SSE:600000,SZSE:000001')
    views = WatchViews(store)
    source = views.import_list('原自选表', original.codes, original.sections, original.section_names)
    views.toggle_favorite()
    inactive = 'sz.000001'
    store.update_watch(inactive, '保留备注', active=False)
    before = store.rows('SELECT * FROM watchlist ORDER BY code')
    copied = views.copy_current('自选表副本', ['sh.600000'])

    reopened = WatchViews(store)
    assert reopened.data['active'] == copied
    assert reopened.collection()['codes'] == original.codes
    assert reopened.data['order'][copied] == original.codes
    assert reopened.section_names() == ['预备', '波段']
    assert reopened.data['favorite_lists'] == [source]
    reopened.rename_section('波段', '副本分组')
    reopened.toggle_favorite()
    assert reopened.data['sections'][source][inactive] == '波段'
    assert reopened.sections()[inactive] == '副本分组'
    assert WatchViews(store).data['favorite_lists'] == [source, copied]

    reopened.delete()
    assert reopened.data['favorite_lists'] == [source]
    assert store.rows('SELECT * FROM watchlist ORDER BY code') == before


def test_copy_all_uses_active_members_and_does_not_create_watches(tmp_path):
    store = Store(tmp_path)
    active = store.add_manual_watch('sh.600000')
    store.add_manual_watch('sz.000001')
    views = WatchViews(store)
    views.create_section('空分组')
    before = store.rows('SELECT * FROM watchlist ORDER BY code')
    identity = views.copy_current('全部关注副本', [active])
    assert views.collection(identity)['codes'] == [active]
    assert views.section_names() == ['空分组']
    assert store.rows('SELECT * FROM watchlist ORDER BY code') == before


@pytest.mark.native_process
@pytest.mark.skipif(os.name != 'nt', reason='Windows Tk display required')
def test_desktop_menu_import_preview_and_full_list_export(tmp_path, monkeypatch):
    import ttkbootstrap as ttk
    from gui.watch_panel import WatchPanel

    store = Store(tmp_path / 'runtime')
    store.add_manual_watch('bj.920001')
    source, target = tmp_path / '盘前.txt', tmp_path / '导出.txt'
    source.write_text('###ETF,SSE:513000,SZSE:159570,HKEX:700,SSE:513000', encoding='utf-8')
    monkeypatch.setattr(WatchPanel, '_request_quotes', lambda self: None)
    monkeypatch.setattr('gui.watch_panel.filedialog.askopenfilename', lambda **kw: str(source))
    monkeypatch.setattr('gui.watch_panel.filedialog.asksaveasfilename', lambda **kw: str(target))

    choices, errors = [None, '盘前导入'], []
    previews, skipped = [], []
    confirmations = [False, True]

    def enter_name(_title, prompt, **_kwargs):
        previews.append(prompt)
        return choices.pop(0)

    monkeypatch.setattr('gui.watch_panel.simpledialog.askstring', enter_name)
    monkeypatch.setattr('gui.watch_panel.messagebox.showerror', lambda _title, text, **kw: errors.append(text))

    def confirm(_title, prompt, **_kwargs):
        skipped.append(prompt)
        return confirmations.pop(0)

    monkeypatch.setattr('gui.watch_panel.messagebox.askyesno', confirm)
    root = ttk.Window(themename='darkly')
    root.withdraw()
    try:
        panel = WatchPanel(root, store)

        def invoke(label):
            menu = panel.list_button.nametowidget(panel.list_button.cget('menu'))
            index = next(i for i in range(menu.index('end') + 1)
                         if menu.type(i) == 'command' and menu.entrycget(i, 'label') == label)
            menu.invoke(index)

        invoke('导入 TradingView 自选表…')
        assert WatchViews(store).data['lists'] == []
        assert [row['code'] for row in store.rows('SELECT code FROM watchlist')] == ['bj.920001']
        invoke('导入 TradingView 自选表…')
        assert all('2 个标的' in prompt and 'HKEX:700' in prompt and '重复' in prompt
                   for prompt in previews)
        assert panel.list_name.get() == '盘前导入'
        assert [row['code'] for row in panel.rows()] == ['sh.513000', 'sz.159570']

        panel.query.set('513000')
        assert len(panel.rows()) == 1
        invoke('导出 TradingView TXT…')
        assert target.read_text(encoding='utf-8').strip() == '###ETF,SSE:513000,SZSE:159570'

        panel._choose_list('all')
        target.unlink()
        invoke('导出 TradingView TXT…')
        assert not target.exists()
        invoke('导出 TradingView TXT…')
        assert sorted(read_watchlist(target).codes) == ['sh.513000', 'sz.159570']
        assert all('bj.920001' in prompt for prompt in skipped)
        assert not errors
    finally:
        root.destroy()


@pytest.mark.native_process
@pytest.mark.skipif(os.name != 'nt', reason='Windows Tk display required')
def test_desktop_creates_and_reorders_sections_and_drags_between_them(tmp_path, monkeypatch):
    import ttkbootstrap as ttk
    from gui.watch_panel import WatchPanel

    store = Store(tmp_path)
    loaded = parse_watchlist('###观察,SSE:600000,SSE:600010,###候补,SZSE:000001')
    views = WatchViews(store)
    views.import_list('分组', loaded.codes, loaded.sections, loaded.section_names)
    monkeypatch.setattr(WatchPanel, '_request_quotes', lambda self: None)
    names = iter(['盘中空组', '研究', '分组副本'])
    monkeypatch.setattr('gui.watch_panel.simpledialog.askstring', lambda *a, **kw: next(names))
    monkeypatch.setattr('gui.watch_panel.messagebox.askyesno', lambda *a, **kw: True)

    root = ttk.Window(themename='darkly')
    root.withdraw()
    errors = []
    monkeypatch.setattr('gui.watch_panel.messagebox.showerror', lambda _title, text, **kw: errors.append(text))
    try:
        panel = WatchPanel(root, store)

        def invoke(menu, label):
            index = next(i for i in range(menu.index('end') + 1)
                         if menu.type(i) == 'command' and menu.entrycget(i, 'label') == label)
            menu.invoke(index)

        menu = panel.list_button.nametowidget(panel.list_button.cget('menu'))
        invoke(menu, '新建分组…')
        assert list(panel.tree._sections.values()) == ['观察', '候补', '盘中空组']
        invoke(panel._section_menu('盘中空组'), '重命名分组…')
        invoke(panel._section_menu('研究'), '上移分组')
        assert list(panel.tree._sections.values()) == ['观察', '研究', '候补']

        tree = panel.tree
        source = next(iid for iid, code in tree._codes.items() if code == 'sh.600000')
        target = next(iid for iid, name in tree._sections.items() if name == '研究')
        monkeypatch.setattr(tree, 'identify_row', lambda y: source if y == 0 else target)
        x, y = tree.winfo_rootx(), tree.winfo_rooty()
        panel._drag_start(SimpleNamespace(y=0, x_root=x, y_root=y))
        panel._drag_motion(SimpleNamespace(x_root=x, y_root=y + 6))
        panel._drag_release(SimpleNamespace(y=1, x_root=x, y_root=y))
        assert panel.views.sections()['sh.600000'] == '研究'
        assert [row['code'] for row in panel.rows()] == ['sh.600010', 'sh.600000', 'sz.000001']

        panel._sort_column('code')
        assert list(tree._sections.values()) == ['观察', '研究', '候补']
        invoke(panel._section_menu('观察'), '移除分组…')
        assert list(tree._sections.values()) == ['研究', '候补']
        assert 'sh.600010' not in panel.views.sections()
        assert len(store.rows('SELECT code FROM watchlist WHERE active=1')) == 3
        assert [row['code'] for row in panel.rows()][0] == 'sh.600010'

        def list_menu():
            return panel.list_button.nametowidget(panel.list_button.cget('menu'))

        source_id = panel.views.data['active']
        panel.query.set('600000')
        invoke(list_menu(), '复制当前自选表…')
        assert panel.list_name.get() == '分组副本' and not panel.query.get()
        assert len(panel.rows()) == 3
        assert list(tree._sections.values()) == ['研究', '候补']
        invoke(list_menu(), '星标当前自选表')
        assert list_menu().entrycget(1, 'label') == '★  分组副本'
        assert WatchViews(store).data['favorite_lists'] == [panel.views.data['active']]
        invoke(list_menu(), '取消自选表星标')
        assert list_menu().entrycget(1, 'label') == '分组'
        assert panel.views.collection(source_id)['name'] == '分组'
        assert not errors
    finally:
        root.destroy()
