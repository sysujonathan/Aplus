import base64
import hmac
import json
import tkinter as tk
import time
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import ttkbootstrap as ttk

from gui import okx_swap_trade
from workbench.okx_spot import Credentials, OKXError, OrderUnconfirmed
from workbench.okx_swap import Contract, INSTRUMENT, SwapClient, price_lines

SPEC = dict(instId=INSTRUMENT, instType='SWAP', state='live', ctType='linear', ctValCcy='BTC',
            settleCcy='USDT', ctVal='0.01', tickSz='0.1', lotSz='0.01', minSz='0.01',
            maxLmtSz='100', maxMktSz='50')
CONTRACT = Contract.from_row(SPEC)
EMPTY = dict(positions=[], orders=[], algos=[], history=[])


class Exchange:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def open(self, request, timeout):
        headers = {name.lower(): value for name, value in request.header_items()}
        self.calls.append((urlsplit(request.full_url).netloc, request.method,
                           request.selector, request.data, headers))
        reply = next(self.responses)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(status=200, read=lambda _limit: json.dumps(reply).encode(), close=lambda: None)


def response(*rows):
    return {'code': '0', 'data': list(rows)}


def client(exchange, *, demo=True):
    return SwapClient(Credentials('swap-key', 'swap-secret', 'swap-pass'), '全球',
                      demo=demo, opener=exchange.open)


@pytest.mark.parametrize('kind', ['limit', 'market'])
@pytest.mark.parametrize('action,leg,label,wrong,relation', [
    ('开多', 'tp', '止盈', '62000', '高于'),
    ('开多', 'sl', '止损', '64000', '低于'),
    ('开空', 'tp', '止盈', '64000', '低于'),
    ('开空', 'sl', '止损', '62000', '高于'),
])
@pytest.mark.parametrize('equal', [False, True])
def test_reversed_or_equal_protection(kind, action, leg, label, wrong, relation, equal):
    price = '63000'
    protection = {leg: price if equal else wrong}
    args = ('long_short_mode', action, 'cross', kind, '1', price)
    message = f'{action}{label}触发价必须{relation}'
    if kind == 'limit':
        with pytest.raises(ValueError, match=message + '委托价'):
            CONTRACT.prepare(*args, **protection)
    else:
        order = CONTRACT.prepare(*args, **protection)
        exchange = Exchange(response(dict(instId=INSTRUMENT, last=price)))
        with pytest.raises(OKXError, match=message + '最新成交价.*委托未提交'):
            client(exchange).place(order)
        assert [(call[1], call[2]) for call in exchange.calls] == [
            ('GET', f'/api/v5/market/ticker?instId={INSTRUMENT}'),
        ]


@pytest.mark.parametrize('action,tp,sl', [
    ('开多', '64000', '62000'), ('开空', '62000', '64000'),
])
def test_market_protection_validated_before_post(action, tp, sl):
    order = CONTRACT.prepare('long_short_mode', action, 'cross', 'market', '1', tp=tp, sl=sl)
    exchange = Exchange(response(dict(instId=INSTRUMENT, last='63000')),
                        response(dict(sCode='0', ordId='123', clOrdId=order.client_id)))
    assert client(exchange).place(order) == '123'
    assert [call[1] for call in exchange.calls] == ['GET', 'POST']
    assert json.loads(exchange.calls[-1][3]) == order.payload


@pytest.mark.parametrize('ticker_reply', [
    response(), response(dict(instId=INSTRUMENT, last='0')),
    response(dict(instId='BTC-USDT', last='63000')), OSError('offline'),
])
def test_market_protection_requires_valid_ticker(ticker_reply):
    order = CONTRACT.prepare('long_short_mode', '开多', 'cross', 'market', '1', tp='64000')
    exchange = Exchange(ticker_reply)
    with pytest.raises(OKXError, match='最新成交价，委托未提交'):
        client(exchange).place(order)
    assert [call[1] for call in exchange.calls] == ['GET']


@pytest.mark.parametrize('demo', [True, False])
def test_signing_and_market_order(demo):
    order = CONTRACT.prepare('long_short_mode', '开空', 'isolated', 'market', '2')
    exchange = Exchange(response(dict(uid='123456789', posMode='long_short_mode', perm='read_only,trade')),
                        response(SPEC), response(dict(sCode='0', ordId='123', clOrdId=order.client_id)))
    api = client(exchange, demo=demo)
    assert api.connect() == ('6789', 'long_short_mode', CONTRACT)
    assert api.place(order) == '123'
    for host, method, path, body, headers in exchange.calls:
        assert host == 'openapi.okx.com'
        assert headers.get('x-simulated-trading') == ('1' if demo else None)
        signed = (headers['ok-access-timestamp'] + method + path).encode() + (body or b'')
        assert headers['ok-access-sign'] == base64.b64encode(hmac.digest(b'swap-secret', signed, 'sha256')).decode()
    assert json.loads(exchange.calls[-1][3]) == {
        'instId': INSTRUMENT, 'tdMode': 'isolated', 'ordType': 'market', 'side': 'sell',
        'posSide': 'short', 'sz': '2', 'clOrdId': order.client_id,
    }


@pytest.mark.parametrize('action,side,position,reduce_only', [
    ('开多', 'buy', 'long', False), ('开空', 'sell', 'short', False),
    ('平多', 'sell', 'long', True), ('平空', 'buy', 'short', True),
])
@pytest.mark.parametrize('mode', ['net_mode', 'long_short_mode'])
def test_position_modes(action, side, position, reduce_only, mode):
    payload = CONTRACT.prepare(mode, action, 'cross', 'limit', '1', '63000').payload
    assert payload['side'] == side
    assert payload['posSide'] == ('net' if mode == 'net_mode' else position)
    assert payload.get('reduceOnly') is (True if mode == 'net_mode' and reduce_only else None)


def test_position_guards_and_attached_bracket():
    order = CONTRACT.prepare('net_mode', '开多', 'cross', 'limit', '2.25', '63000', '64500', '62000')
    assert order.btc == Decimal('0.0225')
    leg, = order.payload['attachAlgoOrds']
    assert len(leg['attachAlgoClOrdId']) == 32
    assert {key: value for key, value in leg.items() if key != 'attachAlgoClOrdId'} == {
        'tpTriggerPx': '64500', 'tpTriggerPxType': 'last', 'tpOrdPx': '-1',
        'slTriggerPx': '62000', 'slTriggerPxType': 'last', 'slOrdPx': '-1',
    }
    exchange = Exchange(response(dict(pos='-2', mgnMode='cross')))
    with pytest.raises(OKXError, match='反向净仓'):
        client(exchange).place(order)
    assert [call[1] for call in exchange.calls] == ['GET']
    for size in ('0.001', '0.015', 'NaN', '51'):
        with pytest.raises(ValueError):
            CONTRACT.prepare('net_mode', '开多', 'cross', 'market', size)
    with pytest.raises(ValueError, match='平仓单'):
        CONTRACT.prepare('net_mode', '平多', 'cross', 'market', '1', tp='64500')
    with pytest.raises(ValueError, match='整数倍'):
        CONTRACT.prepare('net_mode', '开多', 'cross', 'limit', '1', '63000.01')


def test_timeout_uses_read_only_recovery_with_same_id():
    order = CONTRACT.prepare('net_mode', '平空', 'cross', 'market', '1')
    exchange = Exchange(TimeoutError('swap-secret'),
                        response(dict(instId=INSTRUMENT, ordId='4321', clOrdId=order.client_id, state='filled')))
    api = client(exchange)
    with pytest.raises(OrderUnconfirmed) as error:
        api.place(order)
    assert 'swap-secret' not in str(error.value)
    assert api.order_status(order.client_id) == ('4321', '已成交')
    assert [call[1] for call in exchange.calls] == ['POST', 'GET']
    assert f'instId={INSTRUMENT}&clOrdId={order.client_id}' in exchange.calls[1][2]


def test_snapshot_keeps_position_limit_and_both_protection_lines():
    position = dict(instId=INSTRUMENT, pos='-2', posSide='net', mgnMode='cross', avgPx='63000',
                    lever='5', upl='2', uplRatio='0.02')
    limit = dict(instId=INSTRUMENT, side='buy', px='62800', attachAlgoOrds=[dict(tpTriggerPx='64000')])
    stop = dict(instId=INSTRUMENT, slTriggerPx='63800', state='live')
    exchange = Exchange(response(position), response(limit), response(), response(stop), response(),
                        response(['1700000000000', '63100', '63300', '63000', '63200']))
    api = client(exchange)
    snapshot = api.account_snapshot()
    assert [(label, price) for label, price, _ in price_lines(snapshot) if price] == [
        ('空仓', '63000'), ('买单', '62800'), ('待生效止盈', '64000'), ('止损', '63800'),
    ]
    assert next(okx_swap_trade.table_rows(snapshot, CONTRACT)) == (
        'positions', ('空', '全仓', '2', '0.02', '63000', '5×', '2', '2.00%'))
    assert okx_swap_trade.parse_candles(api.candles('15m'))[0][1:] == (63100, 63300, 63000, 63200)


def test_manual_confirmation_session_and_lookup(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    try:
        root = ttk.Window()
    except tk.TclError as error:
        if 'display' in str(error):
            pytest.skip('原生窗口验收需要可用的图形显示服务')
        raise
    root.withdraw()
    submitted = []
    answers = iter([False, True])
    credentials_seen = []

    def place(order):
        submitted.append(order)
        raise OrderUnconfirmed('OKX 下单回执未确认')

    def factory(credentials, region, *, demo):
        assert demo and region == '全球'
        credentials_seen.append(repr(credentials))
        return SimpleNamespace(
            connect=lambda: ('6789', 'long_short_mode', CONTRACT), place=place,
            account_snapshot=lambda: EMPTY, candles=lambda period: [],
            order_status=lambda client_id: ('9876', '挂单中') if client_id == submitted[0].client_id else None,
        )

    def drain(dialog):
        deadline = time.monotonic() + 3
        while dialog._future is not None and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        assert dialog._future is None

    def confirm(*args, **kwargs):
        assert not submitted
        assert kwargs['default'] == 'no'
        return next(answers)

    monkeypatch.setattr(okx_swap_trade.messagebox, 'askyesno', confirm)
    try:
        dialog = okx_swap_trade.SwapTradeDialog(root, client_factory=factory)
        dialog.withdraw()
        assert str(dialog.review_button.cget('state')) == 'disabled'
        for entry in dialog._credentials:
            entry.insert(0, 'never-persist-this-credential')
        dialog._connect()
        drain(dialog)
        assert all(not entry.get() for entry in dialog._credentials)
        assert all('never-persist' not in item for item in credentials_seen)
        dialog.quantity.set('1')
        dialog.price.set('63000')
        dialog._confirm_order()
        assert not submitted
        dialog._confirm_order()
        dialog._confirm_order()
        drain(dialog)
        assert len(submitted) == 1
        assert dialog._unconfirmed == submitted[0].client_id
        assert str(dialog.review_button.cget('state')) == 'disabled'
        dialog._lookup()
        drain(dialog)
        assert '挂单中' in dialog.status.get()
        dialog._connect()
        assert dialog._client is None
        assert not list(tmp_path.iterdir())
    finally:
        root.destroy()


def test_confirmation_and_recovery_without_display(monkeypatch, tmp_path):
    from concurrent.futures import Future

    class Field:
        def __init__(self, value=''):
            self.value = value

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    monkeypatch.chdir(tmp_path)
    dialog = object.__new__(okx_swap_trade.SwapTradeDialog)
    dialog._client = None
    dialog._rules = dialog._future = dialog._unconfirmed = None
    dialog._confirming = False
    dialog._mode = dialog._uid = ''
    for name, value in dict(
        environment='模拟', region='全球', side='开多', margin='逐仓', kind='限价',
        quantity='1', price='63000', tp='65000', sl='61000', client_id='', status='',
    ).items():
        setattr(dialog, name, Field(value))
    dialog._credentials = [Field('ephemeral-key'), Field('ephemeral-secret'), Field('ephemeral-pass')]
    for entry in dialog._credentials:
        entry.delete = lambda *_args, entry=entry: entry.set('')

    issued = []

    def place(order):
        issued.append(order)
        raise OrderUnconfirmed('回执未确认')

    def factory(credentials, region, *, demo):
        assert (region, demo, credentials.secret) == ('全球', True, 'ephemeral-secret')
        return SimpleNamespace(
            connect=lambda: ('6789', 'long_short_mode', CONTRACT), place=place,
            order_status=lambda client_id: ('9876', '挂单中') if client_id == issued[0].client_id else None,
        )

    def start(operation, callback, status):
        dialog.status.set(status)
        dialog._future = Future()
        try:
            dialog._future.set_result(callback())
        except OKXError as error:
            dialog._future.set_exception(error)
        dialog._poll(operation)

    dialog._client_factory = factory
    dialog._start = start
    dialog._paint = lambda: None
    dialog._refresh = lambda **_kwargs: None
    dialog._render_snapshot = lambda: None
    dialog.winfo_exists = lambda: True

    answers = iter([False, True])

    def confirm(*args, **kwargs):
        assert not issued and kwargs['default'] == 'no'
        dialog._confirm_order()  # A modal callback must not re-enter submission.
        return next(answers)

    monkeypatch.setattr(okx_swap_trade.messagebox, 'askyesno', confirm)
    dialog._connect()
    assert all(not entry.get() for entry in dialog._credentials)
    dialog._confirm_order()
    assert not issued
    dialog._confirm_order()
    dialog._confirm_order()
    assert len(issued) == 1
    assert dialog._unconfirmed == issued[0].client_id
    dialog._lookup()
    assert dialog._unconfirmed is None
    assert '挂单中' in dialog.status.get()
    dialog._connect()
    assert dialog._client is None
    assert not list(tmp_path.iterdir())
