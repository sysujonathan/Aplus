"""Export the data already loaded in an explicitly selected chart."""
from __future__ import annotations

import csv
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


FIELDS = ('时间', '标的', '周期', '开盘', '最高', '最低', '收盘', '成交量',
          '行情来源', '复权', 'K线状态', '成交量口径')


def _spreadsheet_cell(value):
    if value is None or isinstance(value, float) and not math.isfinite(value):
        return ''
    if isinstance(value, str):
        if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n')):
            return "'" + value
        return value
    if type(value) in (int, float):
        return value
    raise ValueError('图表数据格式无效')


def save_chart_csv(data, choose_path):
    symbol, period = data['symbol'], data['period']
    columns, rows = data['indicators'], data['rows']
    if not isinstance(symbol, str) or not isinstance(period, str) or not isinstance(columns, list):
        raise ValueError('图表数据格式无效')
    if not rows:
        raise ValueError('当前图表没有可导出的 K 线')
    stem = re.sub(r'[^a-zA-Z0-9.-]+', '-', f'{symbol}-{period}').strip('.-')[:90]
    path = choose_path(f'Aplus-{stem or "chart"}.csv')
    if isinstance(path, (tuple, list)):
        path = path[0] if path else None
    if not path:
        return {'ok': False}

    target = Path(path)
    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='', delete=False,
                                prefix='.aplus-chart-', suffix='.tmp', dir=target.parent) as stream:
            temp = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow((*FIELDS, *map(_spreadsheet_cell, columns)))
            expected = len(FIELDS) - 2 + len(columns)
            for row in rows:
                if not isinstance(row, (tuple, list)) or len(row) != expected:
                    raise ValueError('图表数据列数不匹配')
                cells = (row[0], symbol, period, *row[1:])
                writer.writerow(map(_spreadsheet_cell, cells))
        os.replace(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {'ok': True, 'rows': len(rows)}


def compatible_chart_csv(frame, symbol, period, source, adjustment, settings, *, replay=False):
    from workbench.chart_indicators import configured_ema

    columns = []
    ema_values = [None] * len(frame)
    if settings.get('ema', True):
        columns.append(f"EMA {settings['ema_length']} {settings['ema_source']}")
        ema_values = configured_ema(frame, settings).tolist()

    rows = []
    for row, ema in zip(frame.itertuples(index=False), ema_values):
        volume = float(row.volume) if row.volume is not None else math.nan
        volume_status = '缺失' if not math.isfinite(volume) or volume < 0 else (
            '部分' if getattr(row, 'volume_partial', False) or getattr(row, 'volumePartial', False) else '完整')
        values = [str(row.date), float(row.open), float(row.high), float(row.low), float(row.close),
                  None if volume_status == '缺失' else volume, source, adjustment,
                  '回放' if replay else '已加载', volume_status]
        if columns:
            values.append(ema)
        rows.append(values)
    return {'symbol': symbol, 'period': period, 'indicators': columns, 'rows': rows}



def export_official_footprint(bridge, data, choose_path, session_token=None):
    snapshot = bridge.read_public_footprint(False, data.get('unit'), data.get('cutoff'),
        data.get('ticks'), data.get('ratio'), data.get('stacks'), session_token)
    if not snapshot.get('count') or (snapshot['firstId'], snapshot['lastId']) != (data.get('firstId'), data.get('lastId')):
        raise ValueError('逐笔窗口已改变，请重新核对后导出')
    return save_footprint_csv(snapshot, choose_path)


def save_footprint_csv(snapshot, choose_path):
    # Only the independently re-projected Python snapshot, never caller supplied rows.
    if not snapshot.get('count') or not snapshot.get('bars'):
        raise ValueError('没有可导出的公开逐笔')
    path = choose_path('Aplus-BTCUSDT-footprint.csv')
    if isinstance(path, (tuple, list)):
        path = path[0] if path else None
    if not path:
        return {'ok': False}
    target = Path(path)
    temp = None
    count = 0
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='', delete=False,
                                prefix='.aplus-footprint-', suffix='.tmp', dir=target.parent) as stream:
            temp = Path(stream.name)
            out = csv.writer(stream)
            out.writerow(('标的','来源','方向口径','窗口首笔ID','窗口末笔ID','窗口首笔UTC','窗口末笔UTC',
                          '读取UTC','回放截止UTC','柱开盘UTC','柱结束UTC','覆盖','档首价USDT','档末价USDT',
                          '主动买BTC','主动卖BTC','合计BTC','Delta BTC','POC','买方对角失衡','卖方对角失衡',
                          '买方连续失衡','卖方连续失衡'))
            for bar in snapshot['bars']:
                for level in bar['levels']:
                    out.writerow((snapshot['symbol'],snapshot['source'],'交易所 isBuyerMaker（非涨跌估算）',
                                  snapshot['firstId'],snapshot['lastId'],snapshot['firstUTC'],snapshot['lastUTC'],
                                  snapshot.get('fetchedUTC') or '',snapshot['cutoffUTC'] or '',bar['openUTC'],bar['endUTC'],
                                  '完整：连续成交ID覆盖两端' if bar['complete'] else '部分：仅已读窗口',
                                  level['price'],level['lastPrice'],level['buy'],level['sell'],level['total'],level['delta'],
                                  *[int(level[key]) for key in ('poc','up','down','stackUp','stackDown')]))
                    count += 1
        os.replace(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {'ok': True, 'rows': count}
