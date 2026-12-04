"""Session-only OKX V5 BTC-USDT-SWAP trading."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
from urllib.parse import urlencode
from uuid import uuid4

from .okx_spot import (
    OKXClient, OKXError, ORDER_PATH, OrderUnconfirmed, UNCERTAIN_CODES,
    _error_code, _positive_decimal,
)

INSTRUMENT = 'BTC-USDT-SWAP'
ACTIONS = {
    '开多': ('buy', 'long', False),
    '开空': ('sell', 'short', False),
    '平多': ('sell', 'long', True),
    '平空': ('buy', 'short', True),
}


def _validate_protection(action, attached, reference, reference_label):
    for key, label, must_be_above in (
        ('tpTriggerPx', '止盈', action == '开多'),
        ('slTriggerPx', '止损', action == '开空'),
    ):
        if key not in attached:
            continue
        trigger = Decimal(attached[key])
        if trigger == reference or (trigger > reference) != must_be_above:
            relation = '高于' if must_be_above else '低于'
            raise ValueError(f'{action}{label}触发价必须{relation}{reference_label}（{reference:f} USDT）')


@dataclass(frozen=True)
class Contract:
    face: Decimal
    tick: Decimal
    lot: Decimal
    minimum: Decimal
    limit_max: Decimal
    market_max: Decimal

    @classmethod
    def from_row(cls, row):
        if any(row.get(key) != value for key, value in {
            'instId': INSTRUMENT, 'instType': 'SWAP', 'state': 'live',
            'ctType': 'linear', 'ctValCcy': 'BTC', 'settleCcy': 'USDT',
        }.items()):
            raise OKXError('当前账户没有可交易的 BTC-USDT-SWAP 线性合约')
        try:
            return cls(*(_positive_decimal(row[key], key) for key in
                         ('ctVal', 'tickSz', 'lotSz', 'minSz', 'maxLmtSz', 'maxMktSz')))
        except (KeyError, ValueError):
            raise OKXError('OKX 未返回有效的永续合约规格') from None

    def btc(self, contracts):
        with localcontext() as context:
            context.prec = 80
            return Decimal(contracts) * self.face

    def price(self, value, label):
        price = _positive_decimal(value.strip(), label)
        with localcontext() as context:
            context.prec = 80
            if price % self.tick:
                raise ValueError(f'{label}须为 {self.tick:f} USDT 的整数倍')
        return format(price, 'f')

    def prepare(self, position_mode, action, margin, kind, quantity, price='', tp='', sl=''):
        if action not in ACTIONS or margin not in ('isolated', 'cross'):
            raise ValueError('请选择交易方向和保证金模式')
        if kind not in ('limit', 'market') or position_mode not in ('net_mode', 'long_short_mode'):
            raise ValueError('订单类型或账户持仓模式无效')
        side, direction, closing = ACTIONS[action]
        size = _positive_decimal(quantity.strip(), '张数')
        maximum = self.limit_max if kind == 'limit' else self.market_max
        with localcontext() as context:
            context.prec = 80
            if size < self.minimum or size > maximum or size % self.lot:
                raise ValueError(f'张数范围 {self.minimum:f}–{maximum:f}，步长 {self.lot:f} 张')
        if closing and (tp.strip() or sl.strip()):
            raise ValueError('平仓单不能附加止盈止损')
        client_id = uuid4().hex
        payload = {
            'instId': INSTRUMENT, 'tdMode': margin, 'ordType': kind, 'side': side,
            'posSide': 'net' if position_mode == 'net_mode' else direction,
            'sz': format(size, 'f'), 'clOrdId': client_id,
        }
        if position_mode == 'net_mode' and closing:
            payload['reduceOnly'] = True
        if kind == 'limit':
            payload['px'] = self.price(price, '限价')
        attached = {}
        for prefix, value, label in (('tp', tp, '止盈'), ('sl', sl, '止损')):
            if value.strip():
                attached.update({
                    f'{prefix}TriggerPx': self.price(value, label),
                    f'{prefix}TriggerPxType': 'last',
                    f'{prefix}OrdPx': '-1',
                })
        if attached:
            if kind == 'limit':
                _validate_protection(action, attached, Decimal(payload['px']), '委托价')
            attach_id = uuid4().hex
            payload['attachAlgoOrds'] = [{'attachAlgoClOrdId': attach_id, **attached}]
        return SwapOrder(client_id, action, self.btc(size), payload)


@dataclass(frozen=True)
class SwapOrder:
    client_id: str
    action: str
    btc: Decimal
    payload: dict


class SwapClient(OKXClient):
    def _get(self, path, *, row_type=None, **params):
        query = f'?{urlencode(params)}' if params else ''
        return self._request('GET', f'/api/v5/{path}{query}', row_type=row_type)

    def connect(self):
        config = self._get('account/config')
        uid = str(config.get('uid') or '')
        mode = config.get('posMode')
        if ('trade' not in str(config.get('perm') or '').split(',') or
                not uid.isascii() or not uid.isdecimal() or
                mode not in ('net_mode', 'long_short_mode')):
            raise OKXError('请检查交易权限及账户持仓模式')
        contract = Contract.from_row(self._get('account/instruments', instType='SWAP', instId=INSTRUMENT))
        return uid[-4:], mode, contract

    def positions(self):
        return self._get('account/positions', row_type=dict, instType='SWAP', instId=INSTRUMENT)

    def account_snapshot(self):
        return {
            'positions': self.positions(),
            'orders': self._get('trade/orders-pending', row_type=dict, instType='SWAP', instId=INSTRUMENT),
            'history': self._get('trade/orders-history', row_type=dict, instType='SWAP', instId=INSTRUMENT),
            'algos': [row for kind in ('conditional,oco', 'trigger')
                      for row in self._get('trade/orders-algo-pending', row_type=dict,
                                           instType='SWAP', instId=INSTRUMENT, ordType=kind)],
        }

    def candles(self, bar):
        if bar not in ('1m', '15m', '1H', '4H', '1D'):
            raise ValueError('不支持的 K 线周期')
        # The transport validates and signs the same-origin GET. Candle rows are arrays.
        return self._get('market/candles', row_type=list, instId=INSTRUMENT, bar=bar, limit=100)

    def place(self, order):
        # On net accounts an opening order must not silently close an opposite position.
        if order.payload['posSide'] == 'net' and not order.payload.get('reduceOnly'):
            for position in self.positions():
                if position.get('mgnMode') == order.payload['tdMode']:
                    size = Decimal(position['pos'])
                    if (size > 0 and order.payload['side'] == 'sell' or
                            size < 0 and order.payload['side'] == 'buy'):
                        raise OKXError('同一保证金模式已有反向净仓，请先单独平仓')
        attached = order.payload.get('attachAlgoOrds')
        if order.payload['ordType'] == 'market' and attached:
            try:
                ticker = self._get('market/ticker', instId=INSTRUMENT)
                if ticker.get('instId') != INSTRUMENT:
                    raise ValueError('合约不匹配')
                reference = _positive_decimal(ticker.get('last'), '最新成交价')
            except (OKXError, ValueError):
                raise OKXError('未能读取有效的永续最新成交价，委托未提交') from None
            try:
                _validate_protection(order.action, attached[0], reference, '最新成交价')
            except ValueError as error:
                raise OKXError(f'{error}，委托未提交') from None
        reply = self._request('POST', ORDER_PATH, order.payload)
        code = _error_code(reply.get('sCode'))
        if code and code != '0' and code not in UNCERTAIN_CODES:
            raise OKXError(f'OKX 拒绝订单（{code}）')
        order_id = str(reply.get('ordId') or '')
        if code != '0' or not order_id.isascii() or not order_id.isdecimal() or reply.get('clOrdId') != order.client_id:
            raise OrderUnconfirmed('OKX 下单回执未确认')
        return order_id

    def order_status(self, client_id):
        reply = self._get('trade/order', instId=INSTRUMENT, clOrdId=client_id)
        state = {'live': '挂单中', 'partially_filled': '部分成交',
                 'filled': '已成交', 'canceled': '已撤销', 'mmp_canceled': '已撤销'}.get(reply.get('state'))
        order_id = str(reply.get('ordId') or '')
        if (reply.get('instId') != INSTRUMENT or reply.get('clOrdId') != client_id or not state
                or not order_id.isascii() or not order_id.isdecimal()):
            raise OKXError('OKX 未返回匹配的永续订单状态')
        return order_id, state


def price_lines(snapshot):
    for row in snapshot['positions']:
        if Decimal(row.get('pos') or '0'):
            direction = row.get('posSide')
            if direction == 'net':
                direction = 'long' if Decimal(row['pos']) > 0 else 'short'
            yield '多仓' if direction == 'long' else '空仓', row.get('avgPx'), '#7aa2ff'
    for row in snapshot['orders']:
        yield '买单' if row.get('side') == 'buy' else '卖单', row.get('px'), '#ecc167'
        for leg in (row.get('attachAlgoOrds') or [row]):
            yield '待生效止盈', leg.get('tpTriggerPx'), '#51c8a3'
            yield '待生效止损', leg.get('slTriggerPx'), '#f27e8c'
    for row in snapshot['algos']:
        yield '止盈', row.get('tpTriggerPx'), '#51c8a3'
        yield '止损', row.get('slTriggerPx'), '#f27e8c'
        yield '触发', row.get('triggerPx'), '#ecc167'
