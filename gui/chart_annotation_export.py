"""Save an explicit pane's read-only strategy / drawing snapshot, never its Store or OHLC rows."""
from __future__ import annotations

import csv
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .chart_export import _spreadsheet_cell


FIELDS = ('标的', '周期', '活动布局', '活动图格', '行情来源', '图表复权', '回放截止',
          '类别', '策略', '对象ID', '类型', '名称', '对象价格口径', '共享范围', '归属布局',
          '归属图格', '可见起点', '锚点', '时间', '价格', '横向偏移(柱)')


def save_chart_annotations(data, choose_path):
    objects = data['objects']
    if not isinstance(objects, list) or not objects:
        raise ValueError('当前图格没有可导出的标注')
    prefix = [data[k] for k in ('symbol', 'period', 'layout', 'pane', 'source', 'adjustment', 'cutoff')]
    stem = re.sub(r'[^a-zA-Z0-9.-]+', '-', f'{prefix[0]}-{prefix[1]}').strip('.-')[:90]
    path = choose_path(f'Aplus-{stem or "chart"}-annotations.csv')
    if isinstance(path, (tuple, list)):
        path = path[0] if path else None
    if not path:
        return {'ok': False}

    target, temp = Path(path), None
    occurrences = {}
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='', delete=False,
                                prefix='.aplus-annotations-', suffix='.tmp', dir=target.parent) as stream:
            temp = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(FIELDS)
            for obj in objects:
                anchors = obj['anchors']
                if not isinstance(anchors, list) or not anchors:
                    raise ValueError('标注缺少锚点')
                if obj['category'] == '策略标注':
                    # Frozen strategies have no stored drawing UUID. Use the signal and
                    # the source primitive, never pane, list position, or export time.
                    key = [data['symbol'], data['source'], obj['basis'], obj['strategy'],
                           obj['available'], obj['key'], obj['type'], obj['name'], obj.get('identity') or anchors]
                    raw = json.dumps(key, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
                    digest = sha256(raw.encode()).hexdigest()[:32]
                    count = occurrences.get(digest, 0) + 1
                    occurrences[digest] = count
                    identity = f'strategy:{digest}' + (f':{count}' if count > 1 else '')
                elif obj['category'] == '用户绘图' and isinstance(obj.get('id'), str) and obj['id']:
                    identity = obj['id']
                else:
                    raise ValueError('标注缺少有效身份')
                fields = [*prefix, obj['category'], obj.get('strategy', ''), identity, obj['type'], obj['name'],
                          obj['basis'], obj['scope'], obj['ownerLayout'], obj['ownerPane'], obj['available']]
                for point in anchors:
                    if any(type(point.get(k)) not in (int, float) or not math.isfinite(point[k])
                           for k in ('price', 'offset')):
                        raise ValueError('标注价格或横向偏移无效')
                    writer.writerow(map(_spreadsheet_cell, (*fields, point['role'], point['time'],
                                                            point['price'], point['offset'])))
        os.replace(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {'ok': True, 'count': len(objects)}
