"""Real Store boundaries for embedded switches and forward-only alert edits."""
from copy import deepcopy
import os
import re
import shutil

import pandas as pd
import pytest

import gui.chart_shell as shell
from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_embed import ChartSessionBridge
from workbench.market import save_dataset
from workbench.store import Store


def setup(tmp_path):
    store = Store(tmp_path)
    frame = pd.DataFrame(dict(date=['2026-10-09', '2026-10-14', '2026-10-15'],
        open=[9., 9., 11.], high=[9.1, 9.1, 11.1], low=[8.9, 8.9, 10.9],
        close=[9., 9., 11.], volume=100))
    save_dataset(store, 'sz.000001', frame, 'test', 'qfq')
    context = dict(frame=frame, record=dict(source='test', adjustment='qfq'),
        code='sz.000001', timeframe='daily', context_kind='candidate')
    return store, frame, workspace_boot(store, context)


def test_switch_reads_document_after_outgoing_flush_not_selection_time(tmp_path):
    store, _, boot = setup(tmp_path)
    pages = []
    session = ChartSessionBridge(store, boot, pages.append)
    stale = deepcopy(boot)
    session.pending = dict(token=2, boot=stale)
    state = dict(timeframe='daily', objects=[dict(id='drawn', type='trend',
        a=dict(index=0, value=9), b=dict(index=2, value=11), width=2)],
        indicators=dict(ema_length=30), view=dict(count=204), toolbar={})
    session.save_state(state, 0)
    assert session.activate_context() == {'token': 2}
    assert len(pages[-1]['drawings']) == 1
    assert pages[-1]['drawings'][0]['id'] == 'drawn'
    assert pages[-1]['revision'] == 1
    assert pages[-1]['settings']['ema_length'] == 30
    assert session.bootstrap()['state']['view']['count'] == 204
    assert stale['drawings'] == []


def test_drawing_style_memory_follows_store_not_symbol_or_stale_pane(tmp_path):
    store, frame, first = setup(tmp_path)
    other = dict(frame=frame, record=dict(source='another-source', adjustment='不复权'),
                 code='sz.000002', timeframe='daily', workspace={'layout': 'test', 'pane': 'two'})
    stale_boot = workspace_boot(store, other)
    old_window = ChartBridge(store, stale_boot)
    pages = []
    session = ChartSessionBridge(store, first, pages.append)
    session.pending = {'token': 7, 'boot': stale_boot}
    state = dict(timeframe='daily', objects=[dict(id='drawn', type='trend',
        a=dict(index=0, value=9), b=dict(index=2, value=11), width=4, color='#ff9800', text='本股笔记')],
        drawingStyleChanges={'trend': {'width': 4, 'color': '#ff9800'}})
    session.save_state(state, 0)
    # A window with an older boot updates only the specific fields the user changed.
    old_window.save_state(dict(objects=[], drawingStyleChanges={'trend': {'dash': 'dashed'},
        'rectangle': {'backgroundAlpha': .3}}), 0)
    assert session.activate_context() == {'token': 7}
    expected = {'trend': {'width': 4, 'color': '#ff9800', 'dash': 'dashed'},
                'rectangle': {'backgroundAlpha': .3}}
    assert pages[-1]['drawingStyles'] == expected
    assert pages[-1]['drawings'] == []
    assert session.read_drawing_styles(7) == expected
    assert workspace_boot(Store(tmp_path), other)['drawingStyles'] == expected
    assert 'drawingStyleChanges' not in store.chart_document(stale_boot['identity'])['settings']['pane_states']['test:two']
    assert store.chart_document(first['identity'])['drawings'][0]['text'] == '本股笔记'

    with pytest.raises(ValueError, match='无效属性'):
        session.save_state(dict(objects=[], drawingStyleChanges={'trend': {'text': '不能复制到其他股票'}}), 1, 7)
    with pytest.raises(ValueError, match='版本已变化'):
        session.save_state(dict(objects=[], drawingStyleChanges={'trend': {'color': '#9800ff'}}), 0, 7)
    assert old_window.read_drawing_styles() == expected
    assert store.chart_document(stale_boot['identity'])['revision'] == 1


def test_manual_watch_display_period_keeps_daily_coordinates_and_saved_analysis(tmp_path):
    from gui.chart_bridge import refresh_workspace_boot
    store, frame, _ = setup(tmp_path)
    context = dict(frame=frame, code='sz.000001', timeframe='daily', display_timeframe='weekly',
                   record={'source':'test','adjustment':'qfq'}, context_kind='watch')
    boot = workspace_boot(store, context)
    assert boot['timeframe'] == 'daily' and boot['state']['timeframe'] == 'weekly'
    assert len(boot['series']['daily']) == len(frame)
    assert refresh_workspace_boot(store, boot)['state']['timeframe'] == 'weekly'
    ChartBridge(store, boot).save_state(dict(timeframe='monthly',objects=[]))
    assert workspace_boot(store, context)['state']['timeframe'] == 'monthly'
    assert refresh_workspace_boot(store, boot)['state']['timeframe'] == 'monthly'


def test_indicator_and_visibility_options_survive_detached_and_embedded_reopen(tmp_path):
    store, frame, boot = setup(tmp_path)
    bridge = ChartBridge(store, boot)
    options = dict(ema_source='hlc3', ema_length=17, ema_smoothing='vwma',
        ema_smooth_length=5, indicators_visible=False, strategy_visible=False,
        lock_drawings=True, hide_scope='all', sidebar_open=True)
    bridge.save_state(dict(objects=[],timeframe='daily',indicators=options))
    context = dict(frame=frame, record=dict(source='test',adjustment='qfq'),code='sz.000001',timeframe='daily')
    reopened = workspace_boot(store, context)
    assert reopened['state']['indicators'] == options
    assert reopened['settings']['ema_source'] == 'hlc3'
    session = ChartSessionBridge(store, reopened, lambda _: None)
    assert session.bootstrap()['state']['indicators'] == options


def test_layout_requests_accept_only_supported_native_counts(tmp_path):
    store, _, boot = setup(tmp_path)
    session = ChartSessionBridge(store, boot, lambda _: None)
    requested = []
    with pytest.raises(ValueError):
        session.request_layout(4)
    session._request_layout = requested.append
    for count in (1,4,6,9):
        assert session.request_layout(count) == {'ok': True}
    for count in (True,'4',2,16,None):
        with pytest.raises(ValueError):
            session.request_layout(count)
    assert requested == [1,4,6,9]


def test_replay_period_close_dates_use_exchange_last_session_not_weekend(tmp_path):
    store = Store(tmp_path)
    frame = pd.DataFrame(dict(date=pd.bdate_range('2026-01-05','2026-02-06').strftime('%Y-%m-%d'),
        open=10,high=11,low=9,close=10,volume=100))
    boot = workspace_boot(store, dict(frame=frame,record=dict(source='test',adjustment='qfq'),
        code='sz.000001',timeframe='daily'))
    assert boot['seriesCloseDates']['monthly']['2026-01-31'] == '2026-01-30'
    assert boot['seriesCloseDates']['weekly']['2026-01-16'] == '2026-01-16'


def test_blank_time_axis_contains_verified_sessions_without_synthetic_prices(tmp_path):
    _, _, boot = setup(tmp_path)
    rows = boot['series']['daily']
    assert '2026-10-19' in boot['axisDates']['daily']
    assert '2026-10-17' not in boot['axisDates']['daily']
    assert '2026-10-01' not in boot['axisDates']['daily']
    assert not any(day.startswith('2027') for day in boot['axisDates']['daily'])
    assert rows == boot['bars']
    assert rows[-1]['date'] < '2026-10-19'


def test_future_drawing_templates_and_replay_bookmark_survive_store_reopen(tmp_path):
    store, frame, boot = setup(tmp_path)
    bridge = ChartBridge(store, boot)
    templates = {'channel': {'channelLevels': [{'value': 0, 'enabled': True},
                                              {'value': 1.25, 'enabled': True}]}}
    bridge.save_state(dict(timeframe='daily', objects=[dict(id='future',type='trend',
        a=dict(index=0,date=frame.iloc[0].date,value=10.123456789),
        b=dict(index=len(frame)+3,date='2026-10-22',value=11.234567891),width=2)],
        templates=templates,replayDate='2026-10-13'))
    reopened = workspace_boot(store, dict(frame=frame,record=dict(source='test',adjustment='qfq'),
        code='sz.000001',timeframe='daily'))
    assert reopened['drawings'][0]['b']['date'] == '2026-10-22'
    assert reopened['drawings'][0]['b']['value'] == 11.234567891
    assert reopened['state']['templates'] == templates
    assert reopened['state']['replayDate'] == '2026-10-13'


def test_monitor_status_reads_never_advance_an_editors_revision_or_write(tmp_path):
    store, _, boot = setup(tmp_path)
    bridge = ChartBridge(store, boot, clock=lambda:'2026-10-16T20:00:00+08:00')
    bridge.create_price_alert(10)
    current = store.chart_document(boot['identity'])
    current['alerts'][0]['events'] = [{'bar':'2026-10-16','price':11}]
    current['alerts'][0]['status'] = '已触发'
    store.save_chart_document(boot['identity'],current,current['revision'])
    before = store.chart_document(boot['identity'])
    assert bridge.read_alerts()['alerts'] == before['alerts']
    assert bridge.revision == 1
    assert store.chart_document(boot['identity']) == before
    saved = bridge.save_state(dict(timeframe='daily',objects=[]),1)
    assert saved['alerts'][0]['events'] == before['alerts'][0]['events']


def test_native_chart_navigation_commands_are_scoped_to_the_display_request(tmp_path):
    import json
    from unittest.mock import Mock
    from gui.chart_embed import EmbeddedChartHost
    host = EmbeddedChartHost.__new__(EmbeddedChartHost)
    host.process = Mock()
    host.process.poll.return_value = None
    host.closing = False
    host.token = 7
    host.navigation = tmp_path/'own-chart.navigation.json'
    assert host.navigate('2026-10-15')
    command = json.loads(host.navigation.read_text(encoding='utf-8'))
    assert command['date'] == '2026-10-15' and command['token'] == 7
    assert host.navigate()
    reset = json.loads(host.navigation.read_text(encoding='utf-8'))
    assert reset['date'] is None and reset['id'] != command['id']
    with pytest.raises(ValueError):
        host.navigate('invalid')
    host.closing = True
    assert not host.navigate('2026-10-15')


def test_switch_materialization_failure_preserves_active_bridge(tmp_path):
    store, _, boot = setup(tmp_path)
    attempts = []
    def fail_once(value):
        attempts.append(value)
        if len(attempts) == 1:
            raise OSError('page unavailable')
    session = ChartSessionBridge(store, boot, fail_once)
    original = session.current
    session.pending = dict(token=3, boot=boot)
    with pytest.raises(OSError):
        session.activate_context()
    assert session.current is original and session.active_token == 0
    session.cancel_context_switch()
    assert session.failed_token == 3 and session.pending['token'] == 3
    session.retry_context_switch()
    assert session.activate_context() == {'token': 3}
    assert session.active_token == 3 and session.failed_token is None


def test_stale_embedded_page_cannot_write_or_manage_current_symbol(tmp_path):
    store, _, boot = setup(tmp_path)
    session = ChartSessionBridge(store, boot, lambda _: None)
    session.active_token = 7
    assert session.bootstrap()['sessionToken'] == 7
    before = store.chart_document(boot['identity'])
    with pytest.raises(ValueError, match='旧页面'):
        session.save_state(dict(timeframe='daily', objects=[]), 0, 6)
    with pytest.raises(ValueError, match='旧页面'):
        session.read_alerts(6)
    with pytest.raises(ValueError, match='旧页面'):
        session.delete_alert('missing', 6)
    assert store.chart_document(boot['identity']) == before


def test_embedded_bridge_forwards_advanced_alert_fields(tmp_path):
    store, _, boot = setup(tmp_path)
    session = ChartSessionBridge(store, boot, lambda _: None)
    session.active_token = 4
    result = session.create_price_alert(10, 'enter_channel', '价格通道', 'price',
        'daily', 20, 'bar_close', None, 12, 10, 3, 4)
    alert = result['alert']
    assert alert['upper'] == 12 and alert['lower'] == 10
    movement = session.create_price_alert(3.5, 'rise_pct', '三根上涨', 'price',
        'daily', 20, 'bar_close', None, None, None, 3, 4)['alert']
    assert movement['bars'] == 3


def test_hidden_layout_tiles_are_suspended_instead_of_kept_polling():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from gui.chart_panel import ChartGrid
    visible, hidden = Mock(), Mock()
    grid = SimpleNamespace(_slot_pool=[visible, hidden], _layout_count=1, _slots=[],
                           host=Mock(), _shape=(1, 1), controls=None,_interactive=True)
    ChartGrid._build_slots(grid)
    visible.suspend_interactive.assert_not_called()
    hidden.suspend_interactive.assert_called_once_with()
    visible.grid.assert_called_once()


def test_embedded_pointer_activity_does_not_reselect_the_active_sidebar_row():
    from unittest.mock import Mock
    from gui.chart_items import ChartItem
    from gui.chart_panel import ChartGrid
    callback = Mock()
    grid = ChartGrid.__new__(ChartGrid)
    grid.controls = None
    grid._comparison_live = Mock()
    grid._active_slot = 0
    grid._display_items = [
        ChartItem('sz.000001', '一号', 11, 'baostock', 'candidate'),
        ChartItem('sz.000002', '二号', 22, 'baostock', 'candidate'),
    ]
    grid._slots = [Mock(), Mock()]
    grid._on_active_item = callback

    grid._activate_slot(0)
    callback.assert_not_called()
    grid._comparison_live.wake.assert_not_called()
    grid._slots[0].set_active.assert_not_called()
    grid._slots[1].set_active.assert_not_called()
    grid._activate_slot(1)
    callback.assert_called_once_with(22)
    grid._comparison_live.wake.assert_called_once_with()
    grid._slots[0].set_active.assert_called_once_with(False)
    grid._slots[1].set_active.assert_called_once_with(True)


def test_chart_activation_syncs_sidebar_without_stealing_chart_focus():
    from unittest.mock import Mock
    from gui.main_window import AplusMainWindow
    window = AplusMainWindow.__new__(AplusMainWindow)
    window.watch, window.candidates = Mock(), Mock()

    window._chart_mode = 'candidates'
    window._on_chart_item_activated(11)
    window.candidates.select_observation.assert_called_once_with(11, take_focus=False)

    window._chart_mode = 'watch'
    window._on_chart_item_activated(22)
    window.watch.select_observation.assert_called_once_with(22, take_focus=False)
    window._on_chart_item_activated('watch:sz.000001')
    window.watch.select_code.assert_called_once_with('sz.000001')


def test_drop_replacement_syncs_sidebar_before_same_tile_click_is_ignored():
    from unittest.mock import Mock
    from gui.chart_items import ChartItem
    from gui.chart_panel import ChartGrid
    callback = Mock()
    grid = ChartGrid.__new__(ChartGrid)
    grid.controls = None
    grid._comparison_live = Mock()
    grid._active_slot = 1
    grid._display_items = [
        ChartItem('sz.000001', '一号', 11, 'baostock', 'candidate'),
        ChartItem('sz.000002', '二号', 22, 'baostock', 'candidate'),
    ]
    grid._slots = [Mock(), Mock()]
    grid._show_item = Mock()
    grid._on_active_item = callback
    dropped = ChartItem('sz.000003', '三号', 33, 'baostock', 'watch')

    assert grid.replace_slot(0, dropped, notify_active=True)
    callback.assert_called_once_with(33)
    grid._comparison_live.wake.assert_called_once_with()
    grid._activate_slot(0)
    callback.assert_called_once_with(33)
    grid._comparison_live.wake.assert_called_once_with()

    callback.reset_mock()
    grid.replace_active(ChartItem('sz.000004', '四号', 44, 'baostock', 'candidate'))
    callback.assert_not_called()


def test_alert_edit_disable_reenable_delete_keep_forward_watermark_and_events(tmp_path):
    store, _, boot = setup(tmp_path)
    clock = ['2026-10-15T20:00:00+08:00']
    bridge = ChartBridge(store, boot, clock=lambda: clock[0])
    created = bridge.create_price_alert(10, expires='2026-11-01T09:00')['alert']
    assert created['expires'] == '2026-11-01T09:00:00+08:00'
    document = store.chart_document(boot['identity'])
    document['alerts'][0]['events'] = [{'bar': '2026-10-15', 'price': 11}]
    store.save_chart_document(boot['identity'], document, document['revision'])
    renamed = bridge.update_alert(created['id'], {'name': 'renamed'})['alerts'][0]
    assert renamed['events'] == document['alerts'][0]['events']
    assert renamed['active_after'] == clock[0]
    bridge.update_alert(created['id'], {'enabled': False})
    clock[0] = '2026-10-16T20:00:00+08:00'
    resumed = bridge.update_alert(created['id'], {'enabled': True})['alerts'][0]
    assert resumed['active_after'] == clock[0]
    assert resumed['events'] == renamed['events']
    clock[0] = '2026-10-19T20:00:00+08:00'
    edited = bridge.update_alert(created['id'], {'value': 12, 'timeframe': 'weekly'})['alerts'][0]
    assert edited['active_after'] == clock[0]
    assert edited['cursor'] == '2026-10-09'  # Friday Oct 16 is absent, cannot seed it.
    assert edited['timeframe'] == 'weekly' and edited['value'] == 12
    bridge.delete_alert(created['id'])
    assert store.chart_document(boot['identity'])['alerts'] == []


def test_advanced_alert_fields_survive_bridge_create_edit_and_reseed(tmp_path):
    store, _, boot = setup(tmp_path)
    clock = ['2026-10-15T20:00:00+08:00']
    bridge = ChartBridge(store, boot, clock=lambda: clock[0])
    channel = bridge.create_price_alert(10, condition='enter_channel', upper=12,
                                        lower=10, timeframe='daily')['alert']
    assert channel['upper'] == 12 and channel['lower'] == 10
    clock[0] = '2026-10-16T20:00:00+08:00'
    movement = bridge.update_alert(channel['id'], {
        'condition': 'rise_pct', 'value': 3.5, 'bars': 4})['alerts'][0]
    assert movement['condition'] == 'rise_pct' and movement['bars'] == 4
    assert 'upper' not in movement and 'lower' not in movement
    assert movement['active_after'] == clock[0]
    reopened = store.chart_document(boot['identity'])['alerts'][0]
    assert reopened['condition'] == 'rise_pct' and reopened['bars'] == 4
    assert 'upper' not in reopened and 'lower' not in reopened


@pytest.mark.parametrize('changes', [{'cursor': '2026-10-19'}, {'enabled': 'false'},
    {'value': float('nan')}, {'target': 'order'}, {'timeframe': '5s'},
    {'condition': 'enter_channel', 'upper': 9, 'lower': 10},
    {'condition': 'rise', 'bars': 0}])
def test_invalid_alert_mutations_do_not_write(tmp_path, changes):
    store, _, boot = setup(tmp_path)
    bridge = ChartBridge(store, boot, clock=lambda: '2026-10-15T20:00:00+08:00')
    alert = bridge.create_price_alert(10)['alert']
    before = store.chart_document(boot['identity'])
    with pytest.raises((ValueError, TypeError)):
        bridge.update_alert(alert['id'], changes)
    assert store.chart_document(boot['identity']) == before


_ASSET_REF = re.compile(r'(?:src|href)="([^"?]+\.(?:js|css)(?:\?[^"\s]*)?)"')
_CHART_ASSETS = {url.partition('?')[0] for url in _ASSET_REF.findall(
    (shell.ASSETS / 'index.html').read_text(encoding='utf-8'))} | {'workspace-controls.js'}


@pytest.mark.parametrize('changed_asset', sorted(_CHART_ASSETS))
def test_slot_asset_urls_change_with_content_but_not_symbol(tmp_path, monkeypatch, changed_asset):
    """A reused WebView must not load a mixture of old and current scripts."""
    assets = tmp_path / 'assets'
    shutil.copytree(shell.ASSETS, assets)
    monkeypatch.setattr(shell, 'ASSETS', assets)
    _, _, boot = setup(tmp_path / 'runtime')
    session = tmp_path / 'slot.json'
    def asset_urls(page):
        # Include unversioned references too, so a duplicate or missing build
        # cannot disappear from the inventory merely by failing the build regex.
        urls = _ASSET_REF.findall(page.read_text(encoding='utf-8'))
        names = [url.partition('?')[0] for url in urls]
        assert len(names) == len(set(names)), 'Duplicate chart resource references'
        assert set(names) == _CHART_ASSETS
        assert all((page.parent / name).is_file() for name in names)
        assert all(re.fullmatch(r'[^?]+\?build=[a-f0-9]{16}', url) for url in urls)
        assert len({url.partition('?')[2] for url in urls}) == 1
        return dict(zip(names, urls))

    page, _ = shell._materialize_page(session, boot)
    first = asset_urls(page)
    page, _ = shell._materialize_page(session, {**boot, 'code': 'sz.000002', 'name': 'another symbol'})
    assert asset_urls(page) == first
    script = assets / changed_asset
    script.write_text(script.read_text(encoding='utf-8') + '\n/* new build */\n', encoding='utf-8')
    page, _ = shell._materialize_page(session, boot)
    changed = asset_urls(page)
    assert all(changed[name] != url for name, url in first.items())


@pytest.mark.skipif(os.name != 'nt', reason='Windows share modes block os.replace')
def test_atomic_json_outlasts_a_reader_holding_the_previous_notification(tmp_path):
    # A reader without FILE_SHARE_DELETE makes os.replace fail with WinError 5.
    # The retry budget must cover real contention, not just two quick attempts.
    import json
    import threading
    from gui.chart_embed import atomic_json
    target = tmp_path / 'own-session.json'
    atomic_json(target, {'token': 0})
    holding, release = threading.Event(), threading.Event()

    def reader():
        with target.open(encoding='utf-8') as handle:
            handle.read()
            holding.set()
            release.wait(10)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert holding.wait(10)
    threading.Timer(.3, release.set).start()
    atomic_json(target, {'token': 1})
    thread.join(10)
    assert json.loads(target.read_text(encoding='utf-8')) == {'token': 1}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize('writer', ['embedded', 'shell'])
def test_concurrent_session_notifications_never_share_a_staging_file(tmp_path, writer):
    from concurrent.futures import ThreadPoolExecutor
    import json
    from gui.chart_embed import atomic_json
    from gui.chart_shell import _write_json
    write = atomic_json if writer == 'embedded' else _write_json
    target = tmp_path / 'own-session.json'
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: write(target, dict(token=n, body='x'*1000)), range(40)))
    result = json.loads(target.read_text(encoding='utf-8'))
    assert result['token'] in range(40) and result['body'] == 'x'*1000
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize('workspace', [None, {'layout': 'layout', 'pane': 'p1'}])
@pytest.mark.parametrize('first_switch_has_legacy_value', [False, True])
def test_strategy_visibility_keeps_current_pane_preference_across_symbols(
        tmp_path, workspace, first_switch_has_legacy_value):
    from gui.background_status import display_store

    store, frame, _ = setup(tmp_path)

    def boot(code, pane=workspace):
        return workspace_boot(store, dict(
            frame=frame, record={'source': 'test', 'adjustment': 'qfq'},
            code=code, timeframe='daily', workspace=pane,
        ))

    first, fresh, opposite, legacy_off = [boot(f'sz.00000{i}') for i in range(1, 5)]
    for target, visible, length in ((opposite, True, 33), (legacy_off, False, 44)):
        document = store.chart_document(target['identity'])
        state = {'indicators': {'strategy_visible': visible, 'ema_length': length}}
        if workspace:
            document['settings']['pane_states'] = {'layout:p1': state}
        else:
            document['settings']['web_state'] = state
        store.save_chart_document(target['identity'], document, document['revision'])

    session = ChartSessionBridge(store, first, lambda _: None)
    session.save_state({'indicators': {'strategy_visible': False, 'ema_length': 13}}, 0)
    reopened = Store(tmp_path)
    assert boot(first['symbol'])['state']['indicators']['strategy_visible'] is False
    assert ChartSessionBridge(reopened, first, lambda _: None).bootstrap()['state']['indicators'] == {
        'strategy_visible': False, 'ema_length': 13,
    }

    def activate(target, token):
        session.pending = {'token': token, 'boot': target}
        assert session.activate_context() == {'token': token}
        return session.bootstrap()['state']['indicators']

    switches = [(fresh, {'strategy_visible': False}),
                (opposite, {'strategy_visible': False, 'ema_length': 33})]
    if first_switch_has_legacy_value:
        switches.reverse()
    for token, (target, expected) in enumerate(switches, 1):
        assert activate(target, token) == expected
    if workspace:
        other = boot(opposite['symbol'], {'layout': 'layout', 'pane': 'p2'})
        assert other['state']['indicators'].get('strategy_visible', True) is True

    revision = session.bootstrap()['revision']
    indicators = session.bootstrap()['state']['indicators']
    session.save_state({'indicators': {**indicators, 'strategy_visible': True}}, revision, 2)
    assert activate(legacy_off, 3) == {'strategy_visible': True, 'ema_length': 44}
    assert activate(first, 4) == {'strategy_visible': True, 'ema_length': 13}
    assert ChartSessionBridge(Store(tmp_path), fresh, lambda _: None).bootstrap()['state']['indicators'] == {
        'strategy_visible': True,
    }
    assert ChartSessionBridge(display_store(store), legacy_off, lambda _: None).bootstrap()['state']['indicators'] == {
        'strategy_visible': True, 'ema_length': 44,
    }


def test_copy_layout_reopens_with_each_panes_saved_indicators(tmp_path, monkeypatch):
    from workbench.workspace_layouts import new_layout

    store, frame, _ = setup(tmp_path)
    source, target = new_layout('原布局', 2, 2), new_layout('复制布局', 2, 2)

    def boot(store, layout, pane):
        return workspace_boot(store, dict(
            frame=frame, record={'source': 'test', 'adjustment': 'qfq'},
            code='sz.000001', timeframe='daily', workspace={'layout': layout['id'], 'pane': pane},
        ))

    expected = [
        {'strategy_visible': False, 'ema_length': 33},
        {'strategy_visible': True, 'ema_length': 44},
    ]
    for pane, indicators in enumerate(expected):
        original = boot(store, source, str(pane))
        ChartBridge(store, original).save_state({'indicators': indicators}, original['revision'])
        assert boot(store, source, str(pane))['state']['indicators'] == indicators

    store.save_ui_preferences('chart_layouts', {'layouts': [source], 'active': source['id']}, 0)
    data = {'layouts': [source, target], 'active': target['id']}
    copy = (source['id'], target['id'], [original['identity']])
    write = store.execute

    def interrupt(sql, args=()):
        if args and args[0] == 'ui:chart_layouts':
            raise OSError('模拟设置保存失败')
        return write(sql, args)

    with monkeypatch.context() as patch:
        patch.setattr(store, 'execute', interrupt)
        with pytest.raises(OSError, match='模拟设置保存失败'):
            store.save_ui_preferences('chart_layouts', data, 1, layout_copy=copy)
    assert store.load_ui_preferences('chart_layouts')['data']['active'] == source['id']
    assert boot(store, target, '0')['state']['indicators'] == {}

    store.save_ui_preferences('chart_layouts', data, 1, layout_copy=copy)
    reopened = Store(tmp_path)
    assert reopened.load_ui_preferences('chart_layouts')['data']['active'] == target['id']
    for pane, indicators in enumerate(expected):
        actual = boot(reopened, target, str(pane))['state']['indicators']
        assert actual['ema_length'] == indicators['ema_length']
        assert actual.get('strategy_visible', True) is indicators['strategy_visible']
        assert actual == indicators
    assert boot(reopened, target, '2')['state']['indicators'] == {}
