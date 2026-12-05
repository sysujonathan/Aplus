"""OKX V5 session for explicitly confirmed BTC-USDT spot limit orders."""
import base64
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import hmac
from http.client import HTTPException
import json
import re
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4


HOSTS = {'全球': 'openapi.okx.com', '美国 / 澳大利亚': 'us.okx.com', '欧洲经济区': 'eea.okx.com'}
INSTRUMENT = 'BTC-USDT'
ORDER_PATH = '/api/v5/trade/order'
UNCERTAIN_CODES = {'50001', '50004', '50013', '50026', '50037'}


class OKXError(Exception):
    pass


class OrderUnconfirmed(OKXError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _error_code(value):
    return value if isinstance(value, str) and re.fullmatch(r'[0-9]{1,8}', value) else None


def _positive_decimal(text, label):
    if not isinstance(text, str) or not re.fullmatch(r'[0-9]{1,20}(?:\.[0-9]{1,16})?', text):
        raise ValueError(f'{label}请输入有效的正数')
    value = Decimal(text)
    if value <= 0:
        raise ValueError(f'{label}必须大于零')
    return value


@dataclass(frozen=True)
class Credentials:
    key: str = field(repr=False)
    secret: str = field(repr=False)
    passphrase: str = field(repr=False)

    def __post_init__(self):
        if any(not re.fullmatch(r'[\x21-\x7e]{1,256}', value)
               for value in (self.key, self.secret, self.passphrase)):
            raise ValueError('请填写 API Key、Secret Key 和 API Passphrase')


@dataclass(frozen=True)
class LimitOrder:
    side: str
    price: Decimal
    quantity: Decimal
    client_id: str

    @property
    def notional(self):
        with localcontext() as context:
            context.prec = 80
            return self.price * self.quantity


@dataclass(frozen=True)
class InstrumentRules:
    tick: Decimal
    lot: Decimal
    minimum: Decimal
    maximum: Decimal | None

    @classmethod
    def from_row(cls, row):
        if row.get('instId') != INSTRUMENT or row.get('instType') != 'SPOT' or row.get('state') != 'live':
            raise OKXError('当前 OKX 账户的 BTC/USDT 现货不可交易')
        try:
            return cls(_positive_decimal(row['tickSz'], '价格步长'),
                       _positive_decimal(row['lotSz'], '数量步长'),
                       _positive_decimal(row['minSz'], '最小数量'),
                       _positive_decimal(row['maxLmtSz'], '最大数量') if row.get('maxLmtSz') else None)
        except (KeyError, ValueError):
            raise OKXError('OKX 未返回有效的现货交易规格') from None

    def prepare(self, side, price, quantity):
        if side not in ('buy', 'sell'):
            raise ValueError('请选择买入或卖出')
        price = _positive_decimal(price.strip(), '限价')
        quantity = _positive_decimal(quantity.strip(), '数量')
        with localcontext() as context:
            context.prec = 80
            if price % self.tick:
                raise ValueError(f'限价须为 {self.tick:f} USDT 的整数倍')
            if quantity < self.minimum or quantity % self.lot:
                raise ValueError(f'数量至少 {self.minimum:f} BTC，步长 {self.lot:f} BTC')
            if self.maximum is not None and quantity > self.maximum:
                raise ValueError(f'数量不能超过 {self.maximum:f} BTC')
        return LimitOrder(side, price, quantity, uuid4().hex)


class OKXClient:
    def __init__(self, credentials, region, *, demo=True, opener=None):
        self._credentials = credentials
        self._host = HOSTS[region]
        self._demo = demo
        self._open = opener or build_opener(_NoRedirect()).open

    def _request(self, method, path, payload=None, *, row_type=None):
        now = datetime.now(timezone.utc)
        timestamp = now.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        body = json.dumps(payload, separators=(',', ':')) if payload else ''
        credentials = self._credentials
        signature = hmac.digest(credentials.secret.encode(), (timestamp + method + path + body).encode(), 'sha256')
        headers = {'OK-ACCESS-KEY': credentials.key, 'OK-ACCESS-PASSPHRASE': credentials.passphrase,
                   'OK-ACCESS-TIMESTAMP': timestamp, 'OK-ACCESS-SIGN': base64.b64encode(signature).decode(),
                   'Content-Type': 'application/json'}
        if self._demo:
            headers['x-simulated-trading'] = '1'
        order = method == 'POST'
        if order:
            headers['expTime'] = str(int(now.timestamp() * 1000) + 8_000)
        request = Request(f'https://{self._host}{path}', data=body.encode() if body else None,
                          headers=headers, method=method)
        try:
            # Use the system's HTTPS route while keeping signed requests on the selected origin.
            try:
                response = self._open(request, timeout=8)
            except HTTPError as error:
                response = error
            with closing(response):
                if not order and response.status == 403:
                    raise OKXError('当前网络访问 OKX 被拒绝（HTTP 403）')
                if 300 <= response.status < 400 or response.status >= 500:
                    raise ValueError('exchange unavailable')
                reply = json.loads(response.read(1_048_577))
            code = _error_code(reply.get('code')) if isinstance(reply, dict) else None
            if not code or (code == '0' and response.status != 200):
                raise ValueError('invalid response')
        except (OSError, HTTPException, ValueError):
            error = OrderUnconfirmed('OKX 下单回执未确认') if order else OKXError('无法读取 OKX 回执，请检查网络和账户地区')
            raise error from None
        data = reply.get('data')
        if order and code in UNCERTAIN_CODES:
            raise OrderUnconfirmed(f'OKX 下单回执未确认（{code}）')
        if code != '0':
            order_reply = data[0] if isinstance(data, list) and data else None
            detail = _error_code(order_reply.get('sCode')) if isinstance(order_reply, dict) else None
            if order and detail in UNCERTAIN_CODES:
                raise OrderUnconfirmed(f'OKX 下单回执未确认（{detail}）')
            raise OKXError(f'OKX 拒绝请求（{detail or code}）')
        if row_type is not None and isinstance(data, list):
            if all(isinstance(row, row_type) for row in data):
                return data
            raise OKXError('OKX 返回的数据格式不正确')
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            if order:
                raise OrderUnconfirmed('OKX 下单回执未确认')
            raise OKXError('OKX 未返回可用数据')
        return data[0]

    def connect(self):
        config = self._request('GET', '/api/v5/account/config')
        permissions = set(str(config.get('perm') or '').split(','))
        if 'trade' not in permissions:
            raise OKXError('API Key 缺少 OKX 交易权限')
        uid = str(config.get('uid') or '')
        if not uid.isascii() or not uid.isdecimal():
            raise OKXError('OKX 未返回有效的账户标识')
        params = urlencode({'instType': 'SPOT', 'instId': INSTRUMENT})
        rules = InstrumentRules.from_row(self._request('GET', f'/api/v5/account/instruments?{params}'))
        return uid[-4:], rules

    def place_limit(self, order):
        reply = self._request('POST', ORDER_PATH, {
            'instId': INSTRUMENT, 'tdMode': 'cash', 'ordType': 'limit', 'side': order.side,
            'px': format(order.price, 'f'), 'sz': format(order.quantity, 'f'), 'clOrdId': order.client_id,
        })
        code = _error_code(reply.get('sCode'))
        if code in UNCERTAIN_CODES:
            raise OrderUnconfirmed(f'OKX 下单回执未确认（{code}）')
        if code and code != '0':
            raise OKXError(f'OKX 拒绝订单（{code}）')
        order_id = str(reply.get('ordId') or '')
        if code != '0' or not order_id.isascii() or not order_id.isdecimal() or reply.get('clOrdId') != order.client_id:
            raise OrderUnconfirmed('OKX 下单回执未确认')
        return order_id

    def order_status(self, client_id):
        params = urlencode({'instId': INSTRUMENT, 'clOrdId': client_id})
        reply = self._request('GET', f'{ORDER_PATH}?{params}')
        state = {'live': '挂单中', 'partially_filled': '部分成交',
                 'filled': '已成交', 'canceled': '已撤销', 'mmp_canceled': '已撤销'}.get(reply.get('state'))
        order_id = str(reply.get('ordId') or '')
        if (reply.get('instId') != INSTRUMENT or reply.get('clOrdId') != client_id or not state
                or not order_id.isascii() or not order_id.isdecimal()):
            raise OKXError('OKX 未返回匹配的订单状态')
        return order_id, state
