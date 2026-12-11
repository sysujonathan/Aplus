from types import SimpleNamespace
from unittest.mock import Mock

from gui import watch_chart


def test_new_manual_selection_resolves_confirmed_source_off_tk(monkeypatch):
    pending = []
    resolve = Mock(return_value='tickflow')
    load = Mock(return_value={'record': {}, 'refresh': False})
    monkeypatch.setattr(watch_chart, 'chart_source', resolve)
    monkeypatch.setattr(watch_chart, 'load_chart', load)

    class Reader:
        def __init__(self, callback):
            self.callback = callback

        def submit(self, phase):
            pending.append((self.callback, phase))

    monkeypatch.setattr(watch_chart, 'LatestRefresh', Reader)
    panel = Mock(_interactive=False, _workspace_descriptor=None)
    panel.winfo_toplevel.return_value.service = None
    cached = SimpleNamespace(code='sh.600000', source='baostock', timeframe='daily', name='')
    controller = watch_chart.WatchChartController(panel, cached)
    resolve.assert_not_called()
    callback, phase = pending.pop()
    callback(phase, lambda: None)
    resolve.assert_called_once_with(panel.store, cached.code)
    assert load.call_args.args[3:6] == ('tickflow', 'daily', 'local')

    resolve.return_value = 'baostock'
    controller.refresh()
    callback, phase = pending.pop()
    callback(phase, lambda: None)
    assert load.call_args.args[3:6] == ('tickflow', 'daily', 'fetch')
    assert resolve.call_count == 1  # an existing tile never silently switches

    watch_chart.WatchChartController(panel, cached)
    callback, phase = pending.pop()
    callback(phase, lambda: None)
    assert load.call_args.args[3:6] == ('baostock', 'daily', 'local')


def test_manual_history_error_stops_showing_preparing(monkeypatch):
    panel = Mock(_image=None)
    item = SimpleNamespace(code='sh.600000', name='Example')
    error = ValueError('provider timeout')
    c = SimpleNamespace(poll_id=1, closed=False, shown=False, panel=panel, item=item,
                         reader=Mock())
    c.reader.poll.return_value = (1, 'fetch', None, error)
    watch_chart.WatchChartController._poll(c)
    assert c.poll_id is None
    assert 'K图暂未取得' in panel._title_var.set.call_args.args[0]
    assert 'provider timeout' in panel.chart_label.configure.call_args.kwargs['text']
    panel.after.assert_not_called()

    # A background refresh failing must not erase an already-usable chart.
    panel.reset_mock()
    c.shown = True
    watch_chart.WatchChartController._poll(c)
    panel._title_var.set.assert_not_called()
    panel.chart_label.configure.assert_not_called()
    assert 'provider timeout' in panel.readout.set.call_args.args[0]
