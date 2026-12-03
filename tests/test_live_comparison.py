from collections import deque
from datetime import datetime
from types import SimpleNamespace

from gui.live_comparison import LiveComparisonRefresh


def test_refresh_routes_only_to_current_intraday_chart():
    commands, requests, replies = [], [], deque()
    host = SimpleNamespace(token='first', ready=lambda: True,
                           command=lambda *args: commands.append(args))
    state = {'token': 'first', 'timeframe': 'm1', 'comparisonSymbols': ['510300', '512800']}
    slot = SimpleNamespace(_embedded=host, _auto_quotes_enabled=lambda: True,
                           _intraday_calendar_state=lambda: True)
    grid = SimpleNamespace(store=None, _active_slot=0, _slots=[slot],
                           controls=SimpleNamespace(states={0: state}),
                           after=lambda *_: 'timer')
    refresh = LiveComparisonRefresh(grid, source=lambda *_: None,
                                    clock=lambda: datetime(2026, 11, 17, 10, 10),
                                    monotonic_clock=lambda: 100)
    refresh.worker = SimpleNamespace(submit=requests.append, invalidate=lambda: None,
                                     poll=lambda: replies.popleft() if replies else None)
    refresh._poll()
    assert requests[-1][2:4] == ('m1', '510300')
    replies.append((1, requests[-1], None, ValueError('行情暂不可用')))
    refresh._poll()
    assert commands == [('compareLive', {'symbol': '510300', 'unit': 'm1', 'unavailable': True})]
    assert requests[-1][3] == '512800'

    old_request = requests[-1]
    state['timeframe'] = 'm5'
    refresh.wake()
    state['timeframe'] = 'm1'
    refresh.wake()
    replies.append((2, old_request, None, ValueError('旧请求失败')))
    refresh._poll()
    assert len(commands) == 1
    assert refresh.due == {}
    assert requests[-1][2:4] == ('m1', '510300')
    assert requests[-1] is not old_request

    state['timeframe'] = 'm5'
    replies.append((2, requests[-1], {'rows': []}, None))
    refresh._poll()
    assert len(commands) == 1
    assert requests[-1][2] == 'm5'

    state['replay'] = True
    replies.append((3, requests[-1], {'rows': []}, None))
    refresh._poll()
    assert len(commands) == 1
    assert refresh.timer is None


def test_starting_during_midday_break_does_not_fetch():
    host = SimpleNamespace(token='first', ready=lambda: True)
    slot = SimpleNamespace(_embedded=host, _auto_quotes_enabled=lambda: True,
                           _intraday_calendar_state=lambda: True)
    grid = SimpleNamespace(store=None, _active_slot=0, _slots=[slot], after=lambda *_: 'timer',
                           controls=SimpleNamespace(states={0: {
                               'token': 'first', 'timeframe': 'm5', 'comparisonSymbols': ['510300'],
                           }}))
    refresh = LiveComparisonRefresh(grid, source=lambda *_: None,
                                    clock=lambda: datetime(2026, 11, 17, 12, 0))
    requests = []
    refresh.worker = SimpleNamespace(submit=requests.append, poll=lambda: None, invalidate=lambda: None)
    refresh._poll()
    assert requests == []
