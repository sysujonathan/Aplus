"""Edited quick styles cross the actual JS -> ChartBridge -> Store -> reopen boundary."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pandas as pd
import pytest

from gui.chart_bridge import ChartBridge, workspace_boot
from gui.chart_shell import _materialize_page
from workbench.store import Store


@pytest.fixture(scope='module')
def style_saves():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required for the real drawing style save handlers')
    probe = Path(__file__).with_name('drawing_style_save_probe.cjs')
    result = subprocess.run([node, str(probe)], capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def chart_windows(tmp_path):
    frame = pd.DataFrame(dict(date=['2026-10-12', '2026-10-13', '2026-10-14'],
        open=9, high=12, low=8, close=11, volume=100))
    contexts = [dict(code=code, timeframe='daily', frame=frame,
        record={'source': 'test', 'adjustment': 'qfq'}) for code in ('sz.000001', 'sz.000002')]
    store = Store(tmp_path)
    bridges = [ChartBridge(store, workspace_boot(store, context)) for context in contexts]
    return store, contexts, bridges


@pytest.mark.parametrize('tool, field', [('fib', 'fibLevels'), ('channel', 'channelLevels')])
@pytest.mark.parametrize('order', [(0, 1), (1, 0)])
def test_stale_windows_merge_only_edited_drawing_level_fields(chart_windows, style_saves, tool, field, order):
    store, contexts, bridges = chart_windows
    states = style_saves['windows'][tool]
    for index in order:
        assert bridges[index].save_state(states[index], 0)['revision'] == 1

    for context in contexts:
        reopened = workspace_boot(Store(store.root), context)
        first, second, third = reopened['drawingStyles'][tool][field]
        assert first == dict(value=0, enabled=True, color='#ff0000', width=1, alpha=.5)
        assert second == dict(value=0, enabled=True, color='#336699', width=4)
        assert third == dict(value=1, enabled=True, color='#336699', width=1)


def test_saving_old_chart_template_does_not_overwrite_another_symbols_style(chart_windows, style_saves):
    store, contexts, (fresh, stale) = chart_windows
    fresh.save_state(style_saves['latestStyle'], 0)
    preference = store.load_ui_preferences('chart_drawing_styles')
    assert preference['data']['trend'] == {'color': '#ff0000', 'width': 4}

    stale.save_state(style_saves['oldTemplate'], 0)

    reopened_fresh, reopened_stale = [workspace_boot(Store(store.root), context) for context in contexts]
    assert reopened_fresh['state']['templates'] == {}
    assert reopened_stale['state']['templates']['trend'] == {'color': '#336699', 'width': 1}
    assert reopened_stale['drawingStyles'] == reopened_fresh['drawingStyles'] == preference['data']
    assert store.load_ui_preferences('chart_drawing_styles') == preference


@pytest.mark.parametrize('mode, local_color, local_width, global_width', [
    ('confirm', '#336699', 1, 4),
    ('edit', '#336699', 2, 2),
    ('cancel', '#9900ff', 3, 4),
])
def test_applying_template_in_properties_only_remembers_later_manual_edits(
        chart_windows, style_saves, mode, local_color, local_width, global_width):
    store, contexts, (fresh, stale) = chart_windows
    fresh.save_state(style_saves['latestStyle'], 0)
    preference = store.load_ui_preferences('chart_drawing_styles')

    for revision, state in enumerate(style_saves['templateApplications'][mode]):
        stale.save_state(state, revision)

    reopened_fresh, reopened_stale = [workspace_boot(Store(store.root), context) for context in contexts]
    assert reopened_stale['drawings'][0]['color'] == local_color
    assert reopened_stale['drawings'][0]['width'] == local_width
    assert reopened_fresh['drawingStyles']['trend'] == {'color': '#ff0000', 'width': global_width}
    assert reopened_stale['drawingStyles'] == reopened_fresh['drawingStyles']
    if mode != 'edit':
        assert store.load_ui_preferences('chart_drawing_styles') == preference


def test_first_remembered_channel_row_edit_does_not_seed_other_rows_from_template(chart_windows, style_saves):
    store, contexts, (fresh, stale) = chart_windows
    fresh.save_state(style_saves['latestChannelStyle'], 0)
    assert fresh.read_drawing_styles()['channel'] == {'color': '#ff0000', 'width': 4}

    for revision, state in enumerate(style_saves['channelTemplateApplication']):
        stale.save_state(state, revision)

    reopened_fresh, reopened_stale = [workspace_boot(Store(store.root), context) for context in contexts]
    local_rows = reopened_stale['drawings'][0]['channelLevels']
    assert local_rows[1] == dict(value=.2, enabled=True, color='#336699', width=3)
    global_style = reopened_fresh['drawingStyles']['channel']
    assert global_style['color'] == '#ff0000' and global_style['width'] == 4
    global_rows = global_style['channelLevels']
    assert global_rows[0] == dict(value=-.25, enabled=False)
    assert global_rows[1] == dict(value=0, enabled=True, width=3)
    assert global_rows[2] == dict(value=.25, enabled=False)


def test_legacy_level_count_does_not_replace_the_remembered_layout(chart_windows, style_saves):
    store, contexts, (fresh, stale) = chart_windows
    fresh.save_state(style_saves['windows']['fib'][0], 0)
    remembered_levels = fresh.read_drawing_styles()['fib']['fibLevels']

    stale.save_state(style_saves['legacyStyle'], 0)

    reopened = workspace_boot(store, contexts[1])
    assert reopened['drawings'][0]['fibLevels'][0]['color'] == '#009900'
    assert reopened['drawingStyles']['fib']['fibLevels'] == remembered_levels


def test_quick_styles_reopen_through_the_production_store(tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required for the real quick-style assignments')
    snapshot = tmp_path / 'quick-styles.json'
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([node, str(root / 'tests/chart_tools_regression.cjs')],
        env={**os.environ, 'APLUS_QUICKBAR_SNAPSHOT': str(snapshot)},
        capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    objects = json.loads(snapshot.read_text(encoding='utf-8'))
    frame = pd.DataFrame(dict(date=pd.bdate_range('2026-09-29', periods=55).strftime('%Y-%m-%d'),
        open=30, high=65, low=10, close=40, volume=100))
    store = Store(tmp_path / 'isolated-store')
    context = dict(code='sz.000001', timeframe='daily', frame=frame,
        record={'source': 'test', 'adjustment': 'qfq'})
    boot = workspace_boot(store, context)
    ChartBridge(store, boot).save_state(dict(objects=objects, timeframe='daily', indicators={}, toolbar={}, view={}))
    reopened = workspace_boot(store, context)
    assert len(reopened['drawings']) == len(objects)
    assert len({item['type'] for item in reopened['drawings']}) == 11
    for saved, original in zip(reopened['drawings'], objects):
        for key in ('color', 'width', 'fibLevels', 'fibTrendWidth', 'fibHorizontalWidth',
                    'fibTrendAlpha', 'strokeAlpha', 'channelLevels', 'backgroundAlpha', 'textAlpha', 'alpha',
                    'targetColor', 'stopColor', 'targetAlpha', 'stopAlpha'):
            if key in original:
                assert saved[key] == original[key], (original['id'], key)
        assert saved['a']['date'] == original['a']['date']
        assert saved['a']['value'] == original['a']['value']
        assert saved['b']['date'] == original['b']['date']
        assert saved['b']['value'] == original['b']['value']
    assert store.rows('SELECT * FROM observations') == []
    assert store.rows('SELECT * FROM plans') == []


def test_production_page_materializes_the_same_quickbar_module(tmp_path):
    page, target = _materialize_page(tmp_path / 'chart.json', {'production': True})
    assert (target / 'drawing-quickbar.js').is_file()
    html = page.read_text(encoding='utf-8')
    assert 'drawing-quickbar.js?build=' in html
    assert html.index('drawing-quickbar.js') < html.index('prototype-interactions.js')
