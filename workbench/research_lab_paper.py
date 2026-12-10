"""A deterministic paper account; no Store, credentials, network or broker imports.

Orders submitted after a confirmed daily bar first become eligible on the next
bar. A daily OHLC fill is a model, not a reconstruction of the intraday tape.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
import math


def integer(value, field, upper=10_000_000):
    if type(value) is not int or not 1 <= value <= upper:
        raise ValueError(f'{field}必须为 1 至 {upper} 的整数')
    return value


def number(value, low, high, field):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{field}需在 {low} 至 {high} 之间')
    return float(value)


@dataclass(frozen=True)
class Assumptions:
    cash: float = 100000.
    lot: int = 100
    cap: int = 10000      # share/unit capacity per bar, explicitly hypothetical
    fee_bps: float = 3.
    slip_bps: float = 0.
    short: bool = False
    margin: float = 1.

    def __post_init__(self):
        number(self.cash, 0.01, 1e12, '初始资金')
        integer(self.lot, '每手数量')
        integer(self.cap, '单柱成交上限')
        if self.cap < self.lot:
            raise ValueError('单柱成交上限不能小于一手')
        number(self.fee_bps, 0., 100., '手续费(bp)')
        number(self.slip_bps, 0., 100., '滑点(bp)')
        if type(self.short) is not bool:
            raise ValueError('模拟卖空须显式开启')
        number(self.margin, 0.1, 1., '模拟初始保证金率')


def valid_bar(bar):
    try:
        day = bar['date']
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
        op, hi, lo, close = (number(bar[k], 1e-12, 1e12, 'OHLC') for k in ('open','high','low','close'))
        number(bar['volume'], 0, 1e22, '成交量')
        if not lo <= min(op, close) <= max(op, close) <= hi:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise ValueError('日线缺少日期、价量或 OHLC 不合法；不合成数据') from None


class PaperAccount:
    def __init__(self, symbol, terms=Assumptions()):
        self.symbol, self.terms = symbol, terms
        self.cash = terms.cash
        self.quantity = 0
        self.basis = self.realized = self.fees = 0.
        self.date, self.last = '', None
        self.orders, self.history, self.fills = [], [], []
        self._active = {}

    @property
    def equity(self):
        return self.cash + self.quantity * (self.last or 0.)

    def _checked_price(self, side, kind, quantity, price, *, replace=False):
        if not self.date:
            raise ValueError('先推进至一根已收盘的日线再提交模拟委托')
        if side not in ('buy','sell') or kind not in ('market','limit','stop'):
            raise ValueError('模拟方向或委托类型无效')
        integer(quantity, '委托数量')
        if quantity % self.terms.lot:
            raise ValueError('数量必须为整手倍数')
        if kind != 'market':
            price = number(price, 1e-12, 1e12, '委托价')
        elif price is not None:
            raise ValueError('市价模拟委托不指定价格')
        if len(self.orders) >= 5000 or (len(self._active) >= 100 and not replace):
            raise ValueError('此研究账户的委托记录已达上限')
        return price

    def active_orders(self):
        return tuple(dict(order) for order in self._active.values())

    def preview(self, op, *args):
        # Today's known close or specified price only; the account sees no future bars.
        if op not in ('submit','amend','cancel'):
            raise ValueError('未知的练单指令')
        old = None
        if op == 'submit':
            side, kind, quantity, price = args
        else:
            ident = integer(args[0], '订单号')
            old = self._active.get(ident)
            if old is None:
                raise ValueError('请选择仍可撤改的模拟单')
            side, kind = old['side'], old['kind']
            if op == 'cancel':
                quantity, price = old['remaining'], old['price']
            else:
                _, quantity, price = args
        if op != 'cancel':
            price = self._checked_price(side, kind, quantity, price, replace=old is not None)
        reference = self.last if kind == 'market' else price
        fee = reference * quantity * self.terms.fee_bps / 10000
        estimate = self._affordable(1 if side=='buy' else -1, quantity, reference)
        return dict(op=op, symbol=self.symbol, date=self.date, side=side, kind=kind,
                    quantity=quantity, price=price, reference=reference, notional=reference*quantity,
                    fee=fee, eligible_at_reference=estimate, old=dict(old) if old is not None else None)

    def submit(self, side, kind, quantity, price=None):
        price = self._checked_price(side, kind, quantity, price)
        return self._add(side,kind,quantity,price)

    def _add(self, side, kind, quantity, price):
        ident = len(self.orders)+1
        order = dict(id=ident, side=side, kind=kind, quantity=quantity, remaining=quantity,
                     price=price, date=self.date, state='pending', triggered=False)
        self.orders.append(order)
        self._active[ident] = order
        self.history.append((self.date, ident, 'submitted'))
        return ident

    def cancel(self, ident):
        order = self._active.get(ident)
        if order is None:
            raise ValueError('找不到可撤改的模拟委托')
        order['state'] = 'cancelled'
        self._active.pop(ident)
        self.history.append((self.date, ident, 'cancelled'))

    def amend(self, ident, quantity, price=None):
        old = self._active.get(ident)
        if old is None:
            raise ValueError('找不到可撤改的模拟委托')
        # Validate before touching the prior order; filled portions stay recorded.
        price = self._checked_price(old['side'], old['kind'], quantity, price, replace=True)
        new = self._add(old['side'], old['kind'], quantity, price)
        self.cancel(ident)
        self.history.append((self.date, new, f'replaces:{ident}'))
        return new

    def _quote(self, order, bar):
        sign = 1 if order['side'] == 'buy' else -1
        kind, target = order['kind'], order['price']
        op, high, low = bar['open'], bar['high'], bar['low']
        phase = 0  # guaranteed open, upward intrabar reach, or downward intrabar reach
        if kind == 'limit':
            if (low > target if sign == 1 else high < target):
                return None
            raw = min(op,target) if sign == 1 else max(op,target)
            if raw != op:
                phase = -sign
        elif kind == 'stop' and not order['triggered']:
            if (high < target if sign == 1 else low > target):
                return None
            raw = max(op,target) if sign == 1 else min(op,target)
            if raw != op:
                phase = sign
            order['triggered'] = True
        else:
            raw = op
        slipped = raw * (1+sign*self.terms.slip_bps/10000)
        if kind == 'limit':
            return phase, (min(target,slipped) if sign == 1 else max(target,slipped))
        return phase, slipped

    def _affordable(self, direction, units, price):
        """Magnitude of feasible delta including reductions in underwater positions."""
        initial = self.quantity
        reduce = min(units, abs(initial)) if initial*direction < 0 else 0
        # If already over margin, still allow closing/reducing exposure.
        if reduce == units or (not self.terms.short and direction == -1):
            return reduce
        # Buy/no-long-leverage by default, short with an explicit margin model.
        rate = self.terms.fee_bps/10000
        limit = self.terms.margin if self.terms.short else 1.
        equity = self.cash + initial*price
        capacity = (equity - rate*reduce*price - abs(initial+direction*reduce)*price*limit) / (price*(limit+rate))
        extra = max(0, int(math.floor(capacity/self.terms.lot + 1e-10)))*self.terms.lot
        return min(units, reduce+extra)

    def advance(self, bar):
        valid_bar(bar)
        if bar['date'] <= self.date:
            raise ValueError('回放日线必须逐根严格向前，不能重复撮合')
        self.date, self.last = bar['date'], bar['close']
        available = self.terms.cap // self.terms.lot * self.terms.lot
        if not bar['volume']:
            return
        quotes = []
        for ident, order in self._active.items():
            q = self._quote(order, bar)
            if q is not None:
                quotes.append((*q, ident, order))
        conflicting = {phase for phase, *_ in quotes} >= {-1, 1}
        # Marketable-at-open orders always precede a later range touch. Daily
        # OHLC cannot establish the order of touches on opposite sides of open.
        for phase, fill, ident, order in sorted(quotes, key=lambda item: bool(item[0])):
            if phase and conflicting:
                self.history.append((self.date, ident, 'intrabar_sequence_unknown:deferred'))
                continue
            if available == 0:
                continue
            sign = 1 if order['side'] == 'buy' else -1
            requested = min(available, order['remaining'])
            actual = self._affordable(sign, requested, fill)
            if actual:
                delta = sign*actual
                before, after = self.quantity, self.quantity+delta
                closed = min(abs(before), abs(delta)) if before*delta < 0 else 0
                pnl = closed*(fill-self.basis)*(1 if before>0 else -1)
                if after == 0:
                    self.basis = 0.
                elif before == 0 or before*after < 0:
                    self.basis = fill
                elif before*delta > 0:
                    self.basis = (abs(before)*self.basis+actual*fill)/abs(after)
                fee = actual*fill*self.terms.fee_bps/10000
                self.quantity, self.cash = after, self.cash-delta*fill-fee
                self.realized += pnl
                self.fees += fee
                self.fills.append(dict(date=self.date, id=ident, side=order['side'], quantity=actual,
                                       price=fill, fee=fee, closed=closed, realized=pnl, position=after))
                order['remaining'] -= actual
                available -= actual
            if actual < requested:
                order['state'] = 'rejected_remainder'  # funds/margin/short prohibition
            elif order['remaining'] == 0:
                order['state'] = 'filled'
            else:
                order['state'] = 'partial'
            self.history.append((self.date, ident, order['state']))
            if order['state'] != 'partial':
                del self._active[ident]

    def snapshot(self):
        return dict(symbol=self.symbol, date=self.date, equity=self.equity, cash=self.cash,
                    position=self.quantity, basis=self.basis, realized=self.realized,
                    fees=self.fees, terms=asdict(self.terms))
