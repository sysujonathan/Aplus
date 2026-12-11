"""An ephemeral paper desk for one renderer page. No broker or Store writes."""
from copy import deepcopy
import re
from secrets import token_hex

FIELDS = ('id', 'sha256', 'code', 'source', 'adjustment', 'timeframe')
OHLCV = ('open', 'high', 'low', 'close', 'volume')


def provenance(record, code, timeframe, external):
    """Don't infer identity from a date, an adjustment label or the latest feed."""
    meta = {key: record.get(key) for key in FIELDS}
    if (external or timeframe != 'daily' or meta['timeframe'] != 'daily'
            or meta['code'] != code or not re.fullmatch(r'(sh|sz)\.[0-9]{6}', str(code))
            or not all(isinstance(meta[k], str) and re.fullmatch(r'[0-9a-f]{64}', meta[k])
                       for k in ('id','sha256'))
            or meta['source'] not in ('tickflow', 'baostock')
            or meta['adjustment'] not in ('前复权', '后复权', '不复权')):
        return None
    return meta


class ChartReplayDesk:
    """Use the #264 practice engine with an immutable, already-seen prefix only.

    An earlier bookmark never restores an advanced diary. Page and generation
    changes create fresh accounts, not a look-up by symbol. The standalone lab's
    replay/forward journals aren't opened or overwritten.
    """
    def __init__(self):
        self.generation = 0
        self.practice = self.pending = None

    def handle(self, store, boot, request, action, args=None):
        from .research_lab import Assumptions, Practice, daily_snapshot, iso
        if (not isinstance(request, dict) or request.get('paused') is not True
                or request.get('unit') != 'daily' or request.get('identity') != boot.get('identity')
                or not boot.get('workspace') or not boot.get('paperDataset')
                or request.get('snapshot') != boot['paperDataset']):
            raise ValueError('不是活动图格已暂停并核实的日线回放')
        gen = request.get('generation')
        if type(gen) is not int or not self.generation <= gen <= 2**31-1 or gen < 1:
            raise ValueError('旧回放会话已失效')
        meta = boot['paperDataset']
        if not provenance(meta, boot.get('symbol'), boot.get('timeframe'), boot.get('externalMarket')):
            raise ValueError('原始日线快照不可用')
        anchor, day = iso(request.get('anchor')), iso(request.get('cutoff'))
        if not anchor <= day or action not in ('open','preview','confirm'):
            raise ValueError('回放时点或指令无效')
        old = self.practice if gen == self.generation else None
        if old and (old.meta != meta or old.anchor != anchor or old.account.date > day):
            raise ValueError('回放快照已更换或游标倒退，请重新进入回放')
        if action != 'open' and (not old or old.account.date != day):
            raise ValueError('先重新打开当前时点的模拟练单')
        # Re-read and verify the exact registered bytes (not latest or CSV tail).
        rows, registered = daily_snapshot(store, meta['code'], meta['id'])
        prefix = [b for b in rows if anchor <= b['date'] <= day]
        seen = request.get('bar')
        if (registered != meta or not prefix or prefix[0]['date'] != anchor or prefix[-1]['date'] != day
                or not isinstance(seen, dict) or seen.get('date') != day
                or any(type(seen.get(k)) not in (int,float) or seen[k] != prefix[-1][k] for k in OHLCV)):
            raise ValueError('显示的柱与已确认快照不符，不用其他行情代填')
        if not old:
            candidate = Practice(prefix, meta.copy(), Assumptions(), anchor, 'replay')
        elif old.account.date != day:
            candidate = deepcopy(old, {id(old.bars):prefix})
        else:
            candidate = old
        if candidate is not old or candidate.account.date != day:
            candidate._advance_to(len(prefix)-1)
            self.practice, self.generation, self.pending = candidate, gen, None
        key = (gen, anchor, day, meta['id'], meta['sha256'])
        if action == 'preview':
            self.pending = None
            if not isinstance(args, dict):
                raise ValueError('模拟委托参数无效')
            op, values = args.get('op'), args.get('values')
            sizes = {'submit':4,'amend':3,'cancel':1}
            if op not in sizes or not isinstance(values, list) or len(values) != sizes[op]:
                raise ValueError('模拟委托参数无效')
            quote = candidate.account.preview(op, *values)
            receipt = token_hex(16)
            self.pending = (receipt, key, op, tuple(values))
            return {'receipt':receipt, 'quote':quote}
        if action == 'confirm':
            pending, self.pending = self.pending, None
            if not pending or not isinstance(args, str) or args != pending[0] or pending[1] != key:
                raise ValueError('预览已过期或已用过，请重新预览')
            candidate.command(pending[2], *pending[3])
        elif action == 'open':
            self.pending = None
        a = candidate.account
        return {'account':a.snapshot(), 'anchor':anchor, 'source':meta.copy(),
                'orders':[dict(order) for order in a.orders[-100:]], 'active':list(a.active_orders()),
                'fills':[dict(fill) for fill in a.fills[-100:]], 'events':list(a.history[-100:]),
                'marks':list(candidate.marks[-220:]), 'maxDrawdown':candidate.max_drawdown}
