from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gui import chart_embed, chart_shell


def test_handoff_requires_matching_live_request(tmp_path):
    host = chart_embed.EmbeddedChartHost(None, SimpleNamespace(root=tmp_path))
    host.process = SimpleNamespace(poll=lambda: None)
    host.request_application_exit()
    request = chart_embed.read_notification(host.control)
    receipt_path = host.session.with_suffix('.exit-handoff.json')
    assert request['exitHandoff'] is True
    assert not host.exit_handoff_ready()
    for token, request_id in [(request['token'] - 1, request['id']),
                              (request['token'], 'stale-request'),
                              (True, request['id'])]:
        chart_embed.atomic_json(receipt_path, dict(token=token, id=request_id))
        assert not host.exit_handoff_ready()
    chart_embed.atomic_json(receipt_path, dict(token=request['token'], id=request['id']))
    assert host.exit_handoff_ready()
    host.request_close()
    assert chart_embed.read_notification(host.control) == request
    assert host.exit_handoff_ready()
    host.closing = False  # Previous attempt was cancelled.
    host.request_close()
    assert 'exitHandoff' not in chart_embed.read_notification(host.control)
    assert not host.exit_handoff_ready()


@pytest.mark.parametrize('mode', ['ack', 'still_open', 'discard', 'cancel', 'stale'])
def test_only_current_page_save_and_native_close_register_handoff(tmp_path, monkeypatch, mode):
    registered = Mock()
    monkeypatch.setattr(chart_shell.atexit, 'register', registered)
    bridge = SimpleNamespace(active_token=7)
    window = SimpleNamespace(destroy=Mock(), events=SimpleNamespace(
        closed=SimpleNamespace(is_set=lambda: mode != 'still_open')))
    chart_embed._accept_close_request(bridge, dict(token=8, id='current', exitHandoff=True))
    guard = chart_shell.ChartCloseGuard(window, bridge)
    monkeypatch.setattr(guard, '_flush', lambda: None)
    assert guard.request() is False
    if mode == 'discard':
        guard.finish()
    elif mode == 'cancel':
        guard.cancel()
        guard.finish()
    elif mode == 'stale':
        chart_embed._accept_close_request(bridge, dict(token=8, id='replacement', exitHandoff=True))
        bridge._close_window()
    else:
        bridge._close_window()
    session = tmp_path / 'embedded-test.json'
    chart_shell._register_exit_handoff(session, window, guard, bridge)
    if mode == 'ack':
        registered.assert_called_once_with(chart_shell._publish_exit_handoff, session, (8, 'current'))
    else:
        registered.assert_not_called()


def test_child_cleans_before_publishing_handoff(tmp_path, monkeypatch):
    session = tmp_path / 'embedded-test.json'
    control = session.with_suffix('.control.json')
    control.write_text('{}')
    session.write_text('{}')
    unrelated = tmp_path / 'another-session.control.json'
    unrelated.write_text('{}')
    receipt = session.with_suffix('.exit-handoff.json')
    original = chart_shell._write_json
    def publish(path, data):
        assert not control.exists() and not session.exists()
        assert unrelated.exists()
        original(path, data)
    monkeypatch.setattr(chart_shell, '_write_json', publish)
    chart_shell._publish_exit_handoff(session, (3, 'x'))
    assert chart_embed.read_notification(receipt) == dict(token=3, id='x')
    chart_shell._remove_exit_handoff(session)
    assert not receipt.exists()


def test_ipc_cleanup_error_does_not_authorize_early_parent_exit(tmp_path, monkeypatch):
    session = tmp_path / 'embedded-test.json'
    cleanup = Mock(side_effect=PermissionError('simulated sharing violation'))
    monkeypatch.setattr(chart_embed, 'cleanup_embedded_ipc', cleanup)
    chart_shell._publish_exit_handoff(session, (3, 'x'))
    assert not session.with_suffix('.exit-handoff.json').exists()
