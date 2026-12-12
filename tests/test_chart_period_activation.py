from copy import deepcopy
from pathlib import Path
import os
import subprocess
import sys
import time

import pytest

from gui.chart_bridge import refresh_workspace_boot, workspace_boot
from gui.chart_embed import ChartSessionBridge
from tests.test_chart_embedded_workflow import setup


def selections(root):
    store, frame, current = setup(root)
    incoming = workspace_boot(store, dict(frame=frame, code='sh.600000', timeframe='daily',
                                          record=dict(source='test', adjustment='qfq'), context_kind='watch'))
    return store, current, incoming


def test_switch_reads_global_period_favorites_at_activation(tmp_path, monkeypatch):
    store, first, incoming = selections(tmp_path)
    pages = []
    session = ChartSessionBridge(store, first, pages.append)
    cached = deepcopy(incoming['favoritePeriods'])
    session.pending = dict(token=2, boot=incoming)
    outgoing = session.current
    outgoing.set_chart_period_favorite('m30', True)
    expected = outgoing.set_chart_period_favorite('m5', False)
    assert session.activate_context() == {'token': 2}
    assert pages[-1]['favoritePeriods'] == session.bootstrap()['favoritePeriods'] == expected
    assert incoming['favoritePeriods'] == cached  # do not mutate the payload owned by another worker
    for unit in expected:
        outgoing.set_chart_period_favorite(unit, False)
    assert refresh_workspace_boot(store, incoming)['favoritePeriods'] == []  # intentionally no shortcuts
    def unavailable(_store):
        raise OSError('unavailable')
    monkeypatch.setattr('gui.chart_bridge.load_period_favorites', unavailable)
    assert refresh_workspace_boot(store, incoming)['favoritePeriods'] == cached


@pytest.mark.skipif(os.name != 'nt', reason='Windows WebView2')
def test_favorites_visible_after_switch_without_opening_picker(tmp_path):
    probe = subprocess.run([sys.executable, '-m', 'tests.test_chart_period_activation', str(tmp_path)],
                           capture_output=True, encoding='utf-8', errors='replace', timeout=90)
    assert probe.returncode == 0, probe.stdout + probe.stderr


def native(folder):
    import webview
    from gui.chart_shell import _materialize_page
    store, first, incoming = selections(folder / 'runtime')
    path = folder / 'pane.json'
    session = ChartSessionBridge(store, first, lambda boot: _materialize_page(path, boot))
    page, _ = _materialize_page(path, session.bootstrap())
    window = webview.create_window('Aplus interval acceptance', page.as_uri(), js_api=session,
                                   width=1050, height=760, hidden=True)
    failures = []
    def wait(js):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            if window.evaluate_js(js):
                return
            time.sleep(.04)
        raise AssertionError(js)

    def probe():
        try:
            assert window.events.loaded.wait(45)
            wait("!!window.pywebview?.api?.set_chart_period_favorite && !!window.aplusSwitchContext")
            session.pending = dict(token=2, boot=incoming)  # selection already prepared; outgoing toolbar still live
            window.evaluate_js("document.querySelector('#periodPickerButton').click()")
            window.evaluate_js("document.querySelector('.period-choice[data-period=m30]').nextElementSibling.click()")
            wait("!document.querySelector('[data-timeframe=m30]').hidden")
            window.evaluate_js("document.querySelector('.period-choice[data-period=m5]').nextElementSibling.click()")
            wait("document.querySelector('[data-timeframe=m5]').hidden")
            window.evaluate_js("document.querySelector('#periodPickerButton').click(); window.aplusSwitchContext(); true")
            wait("window.APLUS_CHART_BOOT?.symbol === 'sh.600000' && typeof activeTimeframeUnit !== 'undefined' && !!canvas._view")
            assert window.evaluate_js("document.querySelector('#periodPicker').hidden")
            visible = window.evaluate_js("[...document.querySelectorAll('.timeframes [data-timeframe]:not([hidden])')].map(b=>b.dataset.timeframe).join(',')")
            expected = session.read_chart_period_favorites()
            assert visible.split(',') == expected == ['m30', 'm60', 'daily', 'weekly', 'monthly'], (visible, expected)
        except Exception:
            import traceback
            failures.append(traceback.format_exc())
        finally:
            window.destroy()
    webview.start(probe, gui='edgechromium', private_mode=True, storage_path=str(folder/'webview'))
    assert not failures, '\n'.join(failures)


if __name__ == '__main__':
    native(Path(sys.argv[1]))
