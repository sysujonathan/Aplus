"""Copy a drawing at exact, verified session-specific adjustment factors."""
from copy import deepcopy
import math
import uuid

import pandas as pd

from .market import code_of, load_dataset
from .watch_history import cached_history


_PRICE_FIELDS = ('open', 'high', 'low', 'close')
_COPYABLE = frozenset(('trend', 'horizontal', 'ray', 'rectangle', 'channel', 'fib', 'path',
                      'text', 'up', 'down', 'arrow', 'ruler'))


def copy_to_price_basis(store, drawing, *, code, source, target, adjusted_snapshot, created_at):
    """Apply each anchor session's own factor and retain the original drawing."""
    code = code_of(code)
    web = drawing.get('web') or {}
    original = web.get('priceBasis')
    if ({original, target} != {'不复权', '前复权'} or source not in ('baostock', 'tickflow')
            or drawing['kind'] not in _COPYABLE):
        raise ValueError('当前图形、行情来源或价格口径暂不支持换算')
    if original == '前复权' and web.get('priceDataset') != adjusted_snapshot:
        raise ValueError('缺少绘图创建时的前复权快照，无法核验原始价格口径')
    if not adjusted_snapshot:
        raise ValueError('当前图没有可校验的前复权快照')
    adjusted, record = load_dataset(store, adjusted_snapshot)
    if (record['code'], record['source'], record['timeframe'], record['adjustment']) != (
            code, source, 'daily', '前复权'):
        raise ValueError('前复权快照的标的、来源或周期不匹配')
    days = [pd.Timestamp(stamp).date().isoformat() for stamp, _ in drawing['points']]
    raw_records = store.rows(
        "SELECT id FROM datasets WHERE code=? AND source=? AND timeframe='daily' "
        "AND adjustment='不复权' AND start<=? AND end>=? ORDER BY created DESC, rowid DESC LIMIT 1",
        (code, source, min(days), max(days)),
    )
    raw = (load_dataset(store, raw_records[0]['id']) if raw_records
           else cached_history(store, code, source, '不复权'))
    if raw is None:
        raise ValueError('缺少同标的、同来源的不复权日线')
    unadjusted, raw_record = raw
    if (raw_record['code'], raw_record['source'], raw_record['timeframe'], raw_record['adjustment']) != (
            code, source, 'daily', '不复权'):
        raise ValueError('不复权快照的标的、来源或周期不匹配')
    paired = adjusted.set_index('date').join(unadjusted.set_index('date'), how='inner', rsuffix='_raw')
    factors = {}
    for day in set(days):
        if day not in paired.index:
            raise ValueError(f'{day} 缺少同日两种价格口径，未生成副本')
        row = paired.loc[day]
        factor = float(row['close'] / row['close_raw'])
        if not math.isfinite(factor) or factor <= 0 or not all(
                math.isclose(row[field], row[field + '_raw'] * factor, rel_tol=.0005, abs_tol=.00001)
                for field in _PRICE_FIELDS):
            raise ValueError(f'{day} 的开高低收无法验证同一复权比例，未生成副本')
        factors[day] = factor if target == '前复权' else 1 / factor
    copied = deepcopy(drawing)
    copied.update(id=uuid.uuid4().hex, created_at=str(created_at), points=[
        [stamp, float(price) * factors[day]] for (stamp, price), day in zip(drawing['points'], days)
    ])
    if any(not math.isfinite(price) or price <= 0 for _, price in copied['points']):
        raise ValueError('换算后的价格无效')
    copied['web'] = {**web, 'priceBasis':target, 'priceDataset':(
        adjusted_snapshot if target == '前复权' else None)}
    for key in ('a', 'b', 'c', 'points'):
        copied['web'].pop(key, None)  # Frontend projection uses canonical anchors.
    return copied
