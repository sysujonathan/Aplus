"""Desktop historical charts must honor the selected observation and timeframe."""
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
import pytest

from gui.chart_panel import ChartPanel, render_chart
from gui.theme import CHART_BG
from workbench.strategies import prepare, calculate, catalog
from workbench.store import Store


@pytest.mark.parametrize('timeframe', ['daily', 'weekly'])
def test_chart_uses_observation_cutoff_and_timeframe(tmp_path, timeframe):
    store = Store(tmp_path / 'isolated')
    count = 950
    close = 20 + np.sin(np.arange(count) / 10)
    frame = pd.DataFrame({'date': pd.bdate_range('2022-01-01', periods=count).strftime('%Y-%m-%d'),
                          'open': close - .1, 'high': close + .5, 'low': close - .5,
                          'close': close, 'volume': 1000.})
    cutoff = frame.date.iloc[850]
    strategy = 'STRATEGY_GAP_H2'
    spec = catalog(store)[strategy]
    expected = prepare(frame, timeframe, cutoff)
    _, expected = calculate(spec, expected)
    fake_store = Mock()
    fake_store.rows.return_value = [{'code': 'sh.600000', 'strategy': strategy,
                                    'timeframe': timeframe, 'asof': cutoff}]
    panel = Mock()
    with patch('gui.data.load_observation_candles', return_value=(frame, {}, {})), \
         patch('gui.data.code_names', return_value={}), \
         patch('workbench.strategies.catalog', return_value={strategy: spec}), \
         patch('gui.chart_panel.render_chart', return_value=Mock()) as render:
        ChartPanel.show_observation(panel, fake_store, 'observation')
    render.assert_called_once()
    displayed = render.call_args.args[0]
    pd.testing.assert_frame_equal(displayed, expected)
    assert displayed.date.max() <= cutoff
    if timeframe == 'weekly':
        assert (pd.to_datetime(displayed.date).dt.dayofweek == 4).all()


def test_chart_without_signal_or_price_levels_renders_without_mutation():
    frame = pd.DataFrame({'date': pd.bdate_range('2026-01-01', periods=10).strftime('%Y-%m-%d'),
                          'open': 10., 'high': 11., 'low': 9., 'close': 10.5, 'volume': 1000.})
    before = frame.copy(deep=True)
    image = render_chart(frame, {}, 'Chart', {})
    assert image.width > 500 and image.height > 300
    corner = image.convert("RGB").getpixel((0, 0))
    expected = tuple(int(CHART_BG[i:i + 2], 16) for i in (1, 3, 5))
    assert max(abs(a - b) for a, b in zip(corner, expected)) <= 2
    info = image.info['replay_view']
    from gui.replay_navigation import candle_readout
    for i in (0,4,9):
        text = candle_readout(info, info['candle_x'][i], sum(info['price_y'])/2)
        assert frame.date.iloc[i] in text and '收 10.50' in text
    assert 0 < info['price_x'][0] < info['candle_x'][0] < info['candle_x'][-1] < info['price_x'][1] < image.width
    pd.testing.assert_frame_equal(frame, before)


def test_compat_volume_readout_tracks_candles_and_keeps_unavailable_volume_distinct():
    from gui.replay_navigation import candle_readout

    frame = pd.DataFrame(dict(date=['2026-11-05 09:35','2026-11-05 09:40','2026-11-05 09:45'],
        open=[10.,11.,12.], high=[11.,12.,13.], low=[9.,10.,11.], close=[10.,11.,12.],
        volume=[0.,float('nan'),1234.5], volume_partial=[False,False,True]))
    image = render_chart(frame, {}, '', {}, size=(900,500))
    info = image.info['replay_view']
    for index, volume in enumerate(('成交量 0（完整）','成交量 —（缺失）','成交量 1,234.5（部分）')):
        x = info['candle_x'][index]
        price = candle_readout(info, x, sum(info['price_y'])/2)
        flow = candle_readout(info, x, sum(info['volume_y'])/2)
        assert price == flow and frame.date.iloc[index] in flow and flow.endswith(volume)
        assert candle_readout(info, x, info['plot_y'][1]+5) == ''


@pytest.mark.parametrize(('values', 'last'), [
    ([np.nan, np.inf, -1.], '成交量 —（缺失）'),
    ([0., 0., 0.], '成交量 0（完整）'),
    ([np.nan, 0., 1.e-10], '成交量 1e-10（完整）'),
])
def test_native_volume_axis_can_render_an_entire_missing_or_zero_window(values, last):
    from gui.replay_navigation import candle_readout

    frame = pd.DataFrame(dict(date=pd.date_range('2026-05-11', periods=3),
        open=10., high=11., low=9., close=10., volume=values))
    before = frame.copy(deep=True)
    info = render_chart(frame, {}, '', {}, size=(700, 400)).info['replay_view']
    assert candle_readout(info, info['candle_x'][-1], sum(info['volume_y'])/2).endswith(last)
    pd.testing.assert_frame_equal(frame, before)


def test_windows_native_candidate_watch_and_holding_hover(tmp_path):
    # Use a fresh Tcl interpreter like the existing closed-chart acceptance.
    import os
    import subprocess
    import sys
    from pathlib import Path
    if os.name != 'nt':
        pytest.skip('actual Windows Tk entry points')
    result = subprocess.run([sys.executable, '-c',
        'from pathlib import Path; from tests.test_desktop_chart import check_windows_native_hover; '
        f'check_windows_native_hover(Path({str(tmp_path)!r}))'],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding='utf-8',
        env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr


def check_windows_native_hover(tmp_path):
    import ttkbootstrap as ttk
    from gui.closed_trade_chart import HoldingTradeChartDialog
    from tests.test_holding_quotes import CODE, bars as holding_bars, database, ledger, report
    from workbench.market import save_dataset
    from workbench.store import now

    def hover(widget, info, textvar, expected, *, scale_x=1, scale_y=1, left=0, top=0):
        readings = []
        for area in ('price_y', 'volume_y'):
            widget.event_generate('<Motion>',
                x=round(left + info['candle_x'][-1] * scale_x),
                y=round(top + sum(info[area])/2 * scale_y))
            root.update()
            readings.append(textvar.get())
        assert readings[0] == readings[1] and expected in readings[0], readings
        widget.event_generate('<Leave>')
        root.update()
        assert expected not in textvar.get()

    root = ttk.Window(themename='darkly')
    root.geometry('850x550')
    try:
        store = Store(tmp_path / 'candidate-watch')
        dates = pd.bdate_range('2024-01-02', periods=310).strftime('%Y-%m-%d')
        close = 20 + np.sin(np.arange(len(dates))/10)
        frame = pd.DataFrame(dict(date=dates, open=close-.1, close=close,
            high=close+.5, low=close-.5, volume=1000.+np.arange(len(dates))))
        older = frame.iloc[:-1]
        def snapshot(df):
            return save_dataset(store, CODE, df, 'csv', '前复权')
        anchor, latest = snapshot(older), snapshot(frame)
        spec = catalog(store)['STRATEGY_3K']
        cutoff = older.date.iloc[-1]
        store.execute('INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?)', (
            'test-native', 'synthetic', CODE, spec.id, spec.version, 'daily',
            cutoff, cutoff, anchor, '{}', now()))
        tile = ChartPanel(root, store, interactive=False, auto_quotes=False)
        tile.pack(fill='both', expand=True)
        root.update()
        for mode, expected in [('candidate', '成交量 1,308（完整）'), ('watch', '成交量 1,309（完整）')]:
            tile.show_observation(store, 'test-native', mode=mode,
                market_dataset_id=latest if mode == 'watch' else None,
                market_asof=frame.date.iloc[-1] if mode == 'watch' else None)
            root.update()
            assert tile._workspace_context['context_kind'] == mode
            w, h = tile._photo.width(), tile._photo.height()
            hover(tile.chart_label, tile._image.info['replay_view'], tile.readout, expected,
                  scale_x=w/tile._image.width, scale_y=h/tile._image.height,
                  left=(tile.chart_label.winfo_width()-w)/2, top=(tile.chart_label.winfo_height()-h)/2)
        tile.destroy()

        holdings, aid, _ = ledger(tmp_path / 'holding')
        historical = holding_bars()
        historical['volume'] = 321.
        save_dataset(holdings, CODE, historical, 'csv', '不复权')
        before = database(holdings)
        # The acceptance is offline. Do not start background provider polling.
        with patch.object(HoldingTradeChartDialog, '_start_hourly'), \
             patch.object(HoldingTradeChartDialog, '_start_live'), \
             patch.object(HoldingTradeChartDialog, '_start_reference', side_effect=AssertionError('offline fixture')):
            chart = HoldingTradeChartDialog(root, holdings, report(holdings, aid)['positions'][0],
                                            interactive=False, prime_minutes=False)
            root.update()
            chart.top.grab_release()
            # Wait for the production debounced draw (which clears old hover on
            # accept). A direct draw() would leave its earlier timer queued.
            import time
            deadline = time.monotonic() + 5
            while chart._after is not None or not chart.navigation.info:
                assert time.monotonic() < deadline
                root.update()
                time.sleep(.01)
            root.update()
            hover(chart.chart, chart.navigation.info, chart.readout, '成交量 321（完整）')
            chart.close()
        assert database(holdings) == before
    finally:
        root.destroy()


def test_multichart_hover_maps_scaled_image_and_centered_margins():
    from PIL import Image
    from types import SimpleNamespace
    image = Image.new('RGB',(1000,600))
    image.info['replay_view'] = dict(price_x=(100,900),plot_y=(50,550),candle_x=[200,400,600],
        candles=[dict(date=f'2026-01-0{i}',open=1.23,high=1.25,low=1.21,close=1.24) for i in (1,2,3)])
    panel = Mock(_image=image)
    panel._photo.width.return_value=500
    panel._photo.height.return_value=300
    panel.chart_label.winfo_width.return_value=700
    panel.chart_label.winfo_height.return_value=500
    ChartPanel._hover_candle(panel,SimpleNamespace(x=300,y=200))
    assert '2026-01-02' in panel.readout.set.call_args.args[0]
    ChartPanel._hover_candle(panel,SimpleNamespace(x=300,y=360))
    assert '2026-01-02' in panel.readout.set.call_args.args[0]
    ChartPanel._hover_candle(panel,SimpleNamespace(x=50,y=200))
    assert '移到 K 线' in panel.readout.set.call_args.args[0]
    panel._image=None
    ChartPanel._hover_candle(panel,SimpleNamespace(x=300,y=200))
    assert '移到 K 线' in panel.readout.set.call_args.args[0]


def test_watch_chart_uses_latest_market_but_keeps_anchor_payload(tmp_path):
    store = Store(tmp_path / "isolated-watch")
    count = 950
    close = 20 + np.sin(np.arange(count) / 10)
    latest = pd.DataFrame({
        "date": pd.bdate_range("2022-01-01", periods=count).strftime("%Y-%m-%d"),
        "open": close - .1, "high": close + .5, "low": close - .5,
        "close": close, "volume": 1000.,
    })
    anchor_cutoff = latest.date.iloc[850]
    market_cutoff = latest.date.iloc[-1]
    anchor = latest.iloc[:851].copy()
    strategy = "STRATEGY_3K"
    spec = catalog(store)[strategy]
    payload = {"entry": 18.5, "stop": 17.2, "target": 21.0}
    fake_store = Mock()
    fake_store.rows.return_value = [{
        "code": "sh.600000", "strategy": strategy, "timeframe": "daily",
        "asof": anchor_cutoff, "setup_date": anchor_cutoff,
    }]
    panel = Mock()
    with patch("gui.data.load_observation_candles", return_value=(anchor, {}, payload)), \
         patch("workbench.market.load_dataset", return_value=(latest, {"end": market_cutoff})), \
         patch("gui.data.code_names", return_value={"sh.600000": "浦发银行"}), \
         patch("workbench.strategies.catalog", return_value={strategy: spec}), \
         patch("gui.chart_panel.render_chart", return_value=Mock()) as render:
        ChartPanel.show_observation(
            panel,
            fake_store,
            "anchor-observation",
            market_dataset_id="latest-market",
            mode="watch",
            market_asof=market_cutoff,
            anchor_asof=anchor_cutoff,
        )

    displayed, rendered_payload = render.call_args.args[:2]
    assert displayed.date.max() == market_cutoff
    assert rendered_payload == {
        **payload,
        "asof": anchor_cutoff,
        "setup_date": anchor_cutoff,
    }
    title = panel._title_var.set.call_args_list[-1].args[0]
    assert f"行情 {market_cutoff}" in title
    assert f"信号 {anchor_cutoff}" in title
    assert "计划线来自信号日" in title


def test_each_chart_slot_opens_its_own_tradingview_symbol():
    panel = Mock(_code="sz.002011", _tf="daily")
    with patch("gui.tv.tv_link", return_value="https://example.test/chart") as link, \
         patch("webbrowser.open") as open_browser:
        ChartPanel._open_tv(panel)
    link.assert_called_once_with("sz.002011", "daily")
    open_browser.assert_called_once_with("https://example.test/chart")
