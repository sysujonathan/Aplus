import base64
from decimal import Decimal
import hmac
import json
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import ttkbootstrap as ttk

from gui import okx_trade
from workbench.okx_spot import Credentials, InstrumentRules, OKXClient, OKXError, OrderUnconfirmed


RULES = InstrumentRules(Decimal('0.1'), Decimal('0.00001'), Decimal('0.0001'), Decimal('10'))
INSTRUMENT = dict(instId='BTC-USDT', instType='SPOT', state='live',
                  tickSz='0.1', lotSz='0.00001', minSz='0.0001', maxLmtSz='10')


class Exchange:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def open(self, request, timeout):
        url = urlsplit(request.full_url)
        headers = {key.lower(): value for key, value in request.header_items()}
        self.calls.append((url.netloc, request.method, request.selector, request.data, headers))
        reply = next(self.responses)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(status=200, read=lambda limit: json.dumps(reply).encode(), close=lambda: None)

    def client(self, **kwargs):
        return OKXClient(Credentials('example-key', 'example-secret', 'example-pass'), '全球',
                         opener=self.open, **kwargs)


def test_account_trade_and_status_sign_exact_path_and_body():
    order = RULES.prepare('buy', '60500.1', '0.00100')
    exchange = Exchange(
        dict(code='0', data=[dict(uid='1234567890', perm='read_only,trade')]),
        dict(code='0', data=[INSTRUMENT]),
        dict(code='0', data=[dict(sCode='0', ordId='9876', clOrdId=order.client_id)]),
        dict(code='0', data=[dict(instId='BTC-USDT', clOrdId=order.client_id, ordId='9876', state='filled')]),
    )
    client = exchange.client()
    assert client.connect() == ('7890', RULES)
    assert client.place_limit(order) == '9876'
    assert client.order_status(order.client_id) == ('9876', '已成交')
    for host, method, path, body, headers in exchange.calls:
        assert host == 'openapi.okx.com'
        assert headers['x-simulated-trading'] == '1'
        prefix = (headers['ok-access-timestamp'] + method + path).encode()
        assert headers['ok-access-sign'] == base64.b64encode(
            hmac.digest(b'example-secret', prefix + (body or b''), 'sha256')).decode()
    request = exchange.calls[2]
    assert request[1:3] == ('POST', '/api/v5/trade/order')
    assert request[-1]['exptime'].isdigit()
    assert json.loads(request[3]) == dict(instId='BTC-USDT', tdMode='cash', ordType='limit', side='buy',
        px='60500.1', sz='0.00100', clOrdId=order.client_id)


@pytest.mark.parametrize('reply,error', [
    (TimeoutError('example-secret'), OrderUnconfirmed),
    (dict(code='50004', data=[]), OrderUnconfirmed),
    (dict(code='1', data=[dict(sCode='50004')]), OrderUnconfirmed),
    (dict(code='0', data=[]), OrderUnconfirmed),
    (dict(code='0', data=[dict(sCode='0', ordId='9876')]), OrderUnconfirmed),
    (dict(code='1', data=[dict(sCode='51008', sMsg='example-secret')]), OKXError),
    (dict(code='0', data=[dict(sCode='51008', sMsg='example-secret')]), OKXError),
])
def test_live_order_does_not_retry_or_expose_credentials(reply, error):
    exchange = Exchange(reply)
    with pytest.raises(error) as raised:
        exchange.client(demo=False).place_limit(RULES.prepare('sell', '60500.1', '0.001'))
    assert type(raised.value) is error
    assert 'example-secret' not in str(raised.value)
    assert len(exchange.calls) == 1
    assert 'x-simulated-trading' not in exchange.calls[0][4]


def test_account_permission_and_order_steps_are_checked():
    exchange = Exchange(dict(code='0', data=[dict(uid='1234567890', perm='read_only')]))
    with pytest.raises(OKXError, match='交易权限'):
        exchange.client().connect()
    assert len(exchange.calls) == 1
    for price, size in [('60000.01', '0.001'), ('60000.1', '0.00001'), ('60000.1', '0.001001'),
                        ('1e5', '0.001'), ('NaN', '0.001'), ('60000', '11')]:
        with pytest.raises(ValueError):
            RULES.prepare('buy', price, size)
    assert 'example-secret' not in repr(Credentials('example-key', 'example-secret', 'example-pass'))


def test_ticket_confirmation_and_uncertain_order_reconciliation(monkeypatch):
    root = ttk.Window()
    root.withdraw()
    submitted = []
    answers = iter([False, True])
    monkeypatch.setattr(okx_trade.messagebox, 'askyesno', lambda *args, **kwargs: next(answers))

    def place(order):
        submitted.append(order)
        raise OrderUnconfirmed('OKX 下单回执未确认')

    def factory(credentials, region, *, demo):
        assert demo and region == '全球'
        return SimpleNamespace(connect=lambda: ('7890', RULES), place_limit=place,
                               order_status=lambda client_id: ('9876', '挂单中'))

    def drain(dialog):
        deadline = time.monotonic() + 2
        while dialog._future is not None and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        assert dialog._future is None

    try:
        dialog = okx_trade.OKXTradeDialog(root, client_factory=factory)
        dialog.withdraw()
        assert str(dialog.review_button.cget('state')) == 'disabled'
        for entry in dialog._credentials:
            entry.insert(0, 'example')
        dialog._connect()
        drain(dialog)
        assert all(not entry.get() for entry in dialog._credentials)
        dialog.side.set('buy')
        dialog.price.set('63000')
        dialog.quantity.set('0.001')
        dialog._confirm_order()
        assert not submitted
        dialog._confirm_order()
        dialog._confirm_order()
        drain(dialog)
        assert len(submitted) == 1
        assert dialog.client_id.get() == submitted[0].client_id
        assert str(dialog.review_button.cget('state')) == 'disabled'
        dialog._lookup()
        drain(dialog)
        assert '挂单中' in dialog.status.get()
        assert str(dialog.review_button.cget('state')) == 'normal'
    finally:
        root.destroy()
