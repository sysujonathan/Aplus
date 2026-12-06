from copy import deepcopy
import os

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

    text, skipped = format_watchlist([*preview.codes, 'bj.920001'], preview.sections)
    assert text == 'SSE:000001,SZSE:000001,###ETF,SSE:513000,SZSE:159570,###跨市场,BINANCE:BTCUSDT,CME_MINI:ES1!'
    assert skipped == ['bj.920001']
    write_watchlist(path, text)
    reread = read_watchlist(path)
    assert reread.codes == preview.codes and reread.sections == preview.sections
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
