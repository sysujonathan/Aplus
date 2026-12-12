"""Static contract checks for the reviewed TradingView-style prototype."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import json

import pytest


ROOT = Path(__file__).resolve().parents[1]
PROTOTYPE = ROOT / 'docs' / 'prototypes' / 'tv-workspace'


def run_node(script):
    """Run a Node regression script and parse its JSON verdict.

    Node always writes UTF-8, while ``text=True`` alone decodes with the locale
    encoding. That difference is invisible on a ``PYTHONUTF8=1`` machine and
    fatal on a Windows runner using cp1252: the reader thread raises, stdout
    comes back empty and the JSON parse reports a type error instead of the real
    problem. The encoding is therefore stated explicitly.
    """
    node = shutil.which('node')
    if not node:
        pytest.skip('JavaScript 行为回归需要 Node.js（CI Windows 镜像提供）')
    result = subprocess.run([node, str(ROOT / 'tests' / script)],
                            capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, (result.stdout or '') + (result.stderr or '')
    assert result.stdout, f'{script} 没有输出'
    return json.loads(result.stdout)


def test_production_tool_geometry_and_blind_rendering_in_javascript():
    assert run_node('chart_tools_regression.cjs')['ok']


def test_technical_study_formula_replay_and_materialized_panes(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True, 'embedded': True})
    html = page.read_text(encoding='utf-8')
    for script in ('chart-technical-studies.js', 'technical-study-panes.js'):
        assert html.count(f'src="{script}?build=') == 1
        assert (target / script).read_bytes() == (PROTOTYPE / script).read_bytes()
    assert run_node('chart_technical_studies.cjs')['ok']


def test_volume_profile_estimation_and_replay_in_javascript(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True, 'embedded': True})
    assert 'src="chart-volume-profile.js?build=' in page.read_text(encoding='utf-8')
    assert (target / 'chart-volume-profile.js').read_bytes() == (PROTOTYPE / 'chart-volume-profile.js').read_bytes()
    assert run_node('chart_volume_profile.cjs')['ok']


def test_session_volume_tpo_and_footprint_use_verified_minutes(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True, 'embedded': True})
    html = page.read_text(encoding='utf-8')
    for script in ('chart-session-profile.js', 'public-footprint-view.js', 'session-profile-view.js'):
        assert html.count(f'src="{script}?build=') == 1
        assert (target / script).read_bytes() == (PROTOTYPE / script).read_bytes()
    assert run_node('chart_session_profile.cjs')['ok']


def test_advanced_session_periods_are_available_in_production_workspace(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'periods.json', {'production': True, 'embedded': True})
    name = 'chart-profile-periods.js'
    assert page.read_text(encoding='utf-8').count(f'src="{name}?build=') == 1
    assert (target / name).read_bytes() == (PROTOTYPE / name).read_bytes()
    assert run_node('chart_profile_periods.cjs')['ok']


def test_range_measurement_script_is_available_in_materialized_workspace(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True, 'embedded': True})
    assert 'src="chart-range.js?build=' in page.read_text(encoding='utf-8')
    assert (target / 'chart-range.js').read_bytes() == (PROTOTYPE / 'chart-range.js').read_bytes()
    assert run_node('chart_range_regression.cjs')['ok']


def test_data_window_uses_visible_bars_and_loaded_indicator_values(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True, 'embedded': True})
    assert 'src="chart-data-window.js?build=' in page.read_text(encoding='utf-8')
    assert (target / 'chart-data-window.js').read_bytes() == (PROTOTYPE / 'chart-data-window.js').read_bytes()
    assert run_node('chart_data_window.cjs')['ok']


def test_future_pan_keeps_rendering_and_view_state_in_javascript():
    assert run_node('chart_future_pan_regression.cjs')['ok']


def test_price_movement_close_boundaries_and_materialized_scripts(tmp_path):
    from gui.chart_shell import _materialize_page

    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True, 'embedded': True})
    html = page.read_text(encoding='utf-8')
    for name in ('chart-price-movement.js', 'price-movement-view.js'):
        assert html.count(f'src="{name}?build=') == 1
        assert (target / name).read_bytes() == (PROTOTYPE / name).read_bytes()
    assert run_node('chart_price_movement.cjs')['ok']


def test_mtr_selected_evidence_and_layout_in_production_javascript():
    assert run_node('chart_mtr_regression.cjs')['ok']


def test_intraday_live_update_keeps_the_viewport_anchored_in_javascript():
    output = run_node('chart_live_regression.cjs')
    assert output['ok']
    # One canvas frame per tick; a page reload would show no render calls at all.
    assert output['renders'] >= 3


def test_production_cross_timeframe_behavior_in_javascript(tmp_path):
    output = run_node('chart_timeframe_regression.cjs')
    assert output['ok']
    # Feed the actual JS snapshots into the actual Python/Store boundary.
    import pandas as pd
    from gui.chart_bridge import ChartBridge, workspace_boot
    from workbench.store import Store

    frame = pd.DataFrame([dict(date=date, open=10, high=11, low=9, close=10, volume=100)
                          for date in output['dates']])
    store = Store(tmp_path / 'js-store')
    context = dict(frame=frame, record={'source': 's'}, code='sz.000001', timeframe='daily')
    boot = workspace_boot(store, context)
    bridge = ChartBridge(store, boot)
    expected = None
    for state in output['states']:
        bridge.save_state(state)
        stored = store.chart_document(boot['identity'])
        coordinates = json.dumps([(obj['points'], obj['created_at']) for obj in stored['drawings']])
        if expected is None:
            expected = coordinates
        assert coordinates == expected
    reopened = workspace_boot(store, context)
    assert reopened['drawings'][0]['a']['date'] == '2026-01-06'
    assert reopened['drawings'][0]['a']['value'] == 10.123456789


class _PrototypeParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.remote_assets = []
        self.minute_buttons = []
        self.timeframe_buttons = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get('id'):
            self.ids.add(values['id'])
        url = values.get('src') or values.get('href')
        if url and re.match(r'https?://', url):
            self.remote_assets.append(url)
        if tag == 'button' and 'disabled' in values.get('class', '').split():
            self.minute_buttons.append(values.get('data-unavailable'))
        if tag == 'button' and values.get('data-timeframe'):
            self.timeframe_buttons.append(values['data-timeframe'])


def test_prototype_is_offline_and_contains_reviewed_states():
    parser = _PrototypeParser()
    parser.feed((PROTOTYPE / 'index.html').read_text(encoding='utf-8'))

    assert not parser.remote_assets
    assert {
        'chartBaseCanvas', 'chartCanvas', 'chartForegroundCanvas', 'rightPanel', 'alertModal', 'objectModal',
        'replayBar', 'replayStartModal', 'replayExitModal',
        'chartNavControls', 'snapshotModal', 'removeModal',
    } <= parser.ids
    # Every intraday period is a real button; none of them is a dead label.
    assert parser.minute_buttons == []
    assert parser.timeframe_buttons == ['m1', 'm5', 'm15', 'm30', 'm60', 'm240', 'daily', 'weekly', 'monthly']


def test_prototype_embeds_public_daily_bars_and_gap_visual_contract():
    script = (PROTOTYPE / 'prototype.js').read_text(encoding='utf-8')
    interactions = (PROTOTYPE / 'prototype-interactions.js').read_text(encoding='utf-8')
    style = (PROTOTYPE / 'prototype.css').read_text(encoding='utf-8')
    history = (PROTOTYPE / 'historical-bars-v2.js').read_text(encoding='utf-8')

    assert '2026-06-22' in script and '2026-09-30' in script
    assert script.count('"date":"2026-') >= 70
    assert '2025-10-20' in history and '2026-06-18' in history
    assert "ctx.setLineDash([6, 4])" in script
    assert "ctx.strokeStyle = '#cbd5e1'" in script
    assert "callout(ctx, 'Gap'," in script
    assert '--blue: #2962ff' in style
    assert '分钟行情接入后可用' in (PROTOTYPE / 'index.html').read_text(encoding='utf-8')
    assert "ctx.setLineDash([6, 4])" in interactions
    assert "ctx.strokeStyle = '#cbd5e1'" in interactions
    assert "callout(ctx, 'Gap'," in interactions


def test_prototype_contains_tradingview_interaction_contract():
    html = (PROTOTYPE / 'index.html').read_text(encoding='utf-8')
    script = (PROTOTYPE / 'prototype-interactions.js').read_text(encoding='utf-8')
    style = (PROTOTYPE / 'prototype.css').read_text(encoding='utf-8')

    assert 'id="zoomOut"' in html
    assert 'id="favoriteDragHandle"' in html
    assert 'id="selectedDragHandle"' in html
    assert 'href="#i-polyline"' in html
    assert 'data-tab="coordinates"' in html
    assert 'data-tab="visibility"' in html
    assert 'event.deltaY' in script and 'anchorIndex' in script
    assert "mode: 'price-scale'" in script
    assert "priceZoom = clamp" in script
    assert "localStorage.setItem(tvStateKey" in script
    assert "hitObject(point.x, point.y)" in script
    assert "openObjectSettings()" in script
    assert "mode: 'zoom-box'" in script
    assert "mode: region.handle ? 'object-handle' : 'object-move'" in script
    assert 'snapDrawingPoint' in script and 'row.open, row.high, row.low, row.close' in script
    assert 'exitDrawingMode()' in script
    assert '选择完整色板' in script
    assert 'chartPaletteColors' in (PROTOTYPE / 'chart-palette.js').read_text(encoding='utf-8')
    assert 'data-stroke-preview="middle"' in script
    assert 'data-stroke-preview="background"' in script
    assert 'data-setting="backgroundAlpha"' not in script
    assert 'data-setting="middleWidth"' not in script
    assert 'middleAlpha' in script
    assert 'aria-label="通道背景颜色和不透明度"' in (PROTOTYPE / 'drawing-settings.js').read_text(encoding='utf-8')
    assert 'value="enter_channel"' in html and 'value="rise_pct"' in html
    assert 'id="alertChannelFields"' in html and 'id="alertMovementFields"' in html
    assert 'syncAlertConditionFields' in script and 'upper, lower, lookback' in script
    assert "object.type === 'up' || object.type === 'down'" in script
    assert 'ClipboardItem' in script and 'navigator.clipboard.write' in script
    assert 'DEFAULT_VISIBLE_BARS = 204' in script
    assert 'RIGHT_MARGIN_BARS = 12' in script
    assert 'panViewFromGesture(gesture,dx,dy)' in script
    assert 'startPriceCenterOffset: priceCenterOffset' in script
    assert 'zoomPriceAround(Math.exp(event.deltaY*.0016)' in script
    assert 'resetChartView' in script and 'navReset' in html
    assert 'replaySpeeds = [10, 7, 5, 3, 1, .5, .3, .2, .1]' in script
    assert 'replayStartDate' in html and 'replaySpeedMenu' in html
    assert 'drawReplayBoundary' in script and 'createdAtIndex' in script
    assert 'fibLevelDefaults' in script and '[4.764, false' in script
    assert 'data-fib-level-color' in script and 'data-fib-setting="fibExtend"' in script
    assert 'data-coordinate-field="index"' in script
    assert 'fibVisibilityDefaults' in script and 'data-fib-visibility-bound' in script
    assert 'saveFibTemplate' in script and 'loadFibTemplate' in script
    assert '>可见范围</button>' in html
    assert '.fib-level-grid' in style and '.fib-visibility-row' in style
    assert '.favorite-tools .drag-handle' in style
    assert '.chart-nav-controls.visible' in style
    assert 'cursor: ns-resize' in style
    assert "renderWorkspace(mode = 'all')" in script
    assert "scheduleWorkspaceRender('overlay')" in script
    assert 'requestAnimationFrame' in script
    assert 'target.width === pixelWidth' in script
    assert '#chartBaseCanvas, #chartCanvas, #chartForegroundCanvas' in style
    assert '#chartForegroundCanvas { z-index: 2; pointer-events: none; }' in style
    assert 'restoreIndicatorSettings(indicatorUndoStack.pop())' in script
    assert 'if (!view) return;' in script
    assert 'prototype.css?v=20261021-1' in html
    assert 'prototype.js?v=20261021-1' in html
    assert 'prototype-interactions.js?v=20261021-1' in html


def test_prototype_is_also_bound_to_the_production_store_bridge():
    html = (PROTOTYPE / 'index.html').read_text(encoding='utf-8')
    script = (PROTOTYPE / 'prototype-interactions.js').read_text(encoding='utf-8')
    shell = (ROOT / 'gui' / 'chart_shell.py').read_text(encoding='utf-8')
    bridge = (ROOT / 'gui' / 'chart_bridge.py').read_text(encoding='utf-8')

    assert 'window.APLUS_CHART_BOOT' in script
    assert 'window.pywebview.api.save_state' in script
    assert 'create_price_alert' in script
    assert 'id="alertPrice"' in html and 'id="alertName"' in html
    assert 'webview.create_window' in shell and 'gui="edgechromium"' in shell
    assert 'save_chart_document' in bridge

