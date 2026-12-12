"""Immutable comparison snapshots and verified Tencent closing-minute pages (display only)."""
from __future__ import annotations

import re
from datetime import date, datetime

import pandas as pd

from workbench.holding_quotes import china_now
from workbench.live_minutes import PERIODS, cached_tencent_period
from workbench.market import load_dataset
from .chart_bridge import HISTORY_PERIOD_RULES, _resample, calendar_close_dates

PAGE = 400


def _prices(frame, unit):
    last = {}
    if unit in HISTORY_PERIOD_RULES:
        rule = HISTORY_PERIOD_RULES[unit]
        dates = pd.Series(frame['date'].to_numpy(), index=pd.to_datetime(frame['date']))
        final = dates.resample(rule).last().dropna()
        last = dict(zip(final.index.strftime('%Y-%m-%d'), final))
        frame = _resample(frame, rule)
    return [{'date': str(row.date), 'close': float(row.close), 'lastInput': last.get(row.date, row.date)}
            for row in frame[['date', 'close']].itertuples(index=False)]


def _compact(rows, unit, end=None):
    """Date-only prices settle at Shanghai close, not midnight or the period's printed label."""
    dates = calendar_close_dates(rows, unit) if unit in HISTORY_PERIOD_RULES else {}
    observed = china_now().strftime('%Y-%m-%d %H:%M')
    result = []
    for row in rows:
        stamp = row['date']
        price = {'date': stamp, 'close': row['close']}
        if unit in PERIODS:
            # This reader only receives persistent, closing-labelled Tencent bars.
            if stamp <= observed:
                price['confirmedAt'] = stamp
        else:
            day = dates.get(stamp, stamp)
            # A terminal aggregate from a snapshot ending mid-period is not its eventual close.
            # A provider/calendar disagreement must never expose a later constituent early.
            at = max(day, row.get('lastInput', stamp)) + ' 15:00'
            if day <= end and at <= observed:
                price['confirmedAt'] = at
        result.append(price)
    return result


def comparison_payload(store, source, symbol, check, adjustment=None):
    from .data import latest_market_dataset
    from workbench.market import code_of
    symbol = code_of(symbol)
    series, older = {}, {}

    def add(unit, rows, end=None):
        if not rows:
            return
        series[unit] = _compact(rows[-PAGE:], unit, end)
        if len(rows) > PAGE:
            older[unit] = {'first': rows[0]['date'], 'before': rows[-PAGE]['date']}

    for unit in PERIODS:
        check()
        add(unit, cached_tencent_period(store, symbol, unit))
    if adjustment and source:
        records = store.rows('SELECT * FROM datasets WHERE code=? AND timeframe=? AND source=? AND adjustment=? '
                             'ORDER BY end DESC, created DESC, rowid DESC LIMIT 1',
                             (symbol, 'daily', source, adjustment))
        record = records[0] if records else None
    else:
        record = latest_market_dataset(store, symbol, timeframe='daily', source=source)
    if record:
        frame, record = load_dataset(store, record['id'])
        for unit in ('daily', *HISTORY_PERIOD_RULES):
            check()
            add(unit, _prices(frame, unit), record['end'])
    if not series:
        raise ValueError('本地缺少同源日线或腾讯分钟历史，请先打开并更新该标的')
    return dict(symbol=symbol, source=record['source'] if record else None,
                adjustment=record['adjustment'] if record else None, series=series,
                minuteSource='腾讯分钟行情', minuteAdjustment='不复权',
                history={'version': 1, 'dataset': record['id'] if record else None, 'older': older})


def comparison_page(store, boot, symbol, dataset, unit, start, before):
    from workbench.market import code_of
    if unit not in ('daily', *HISTORY_PERIOD_RULES, *PERIODS):
        raise ValueError('无效的比较周期')
    if not isinstance(symbol, str) or not symbol or not all(isinstance(v, str) for v in (start, before)):
        raise ValueError('无效的比较请求')
    for stamp in (start, before):
        if unit in PERIODS:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2} [0-2]\d:[0-5]\d', stamp):
                raise ValueError('无效的分钟时间')
            datetime.strptime(stamp, '%Y-%m-%d %H:%M')
        else:
            date.fromisoformat(stamp)
    if start >= before or boot.get('externalMarket'):
        raise ValueError('当前图表没有可读取的该段比较历史')
    symbol = code_of(symbol)
    if unit in PERIODS:
        live = boot.get('live') or {}
        if live.get('source', '腾讯分钟行情') != '腾讯分钟行情' or live.get('adjustment', '不复权') != '不复权':
            raise ValueError('分钟比较行情口径不一致')
        rows = cached_tencent_period(store, symbol, unit, before=before)
        end = None
    else:
        records = store.rows('SELECT * FROM datasets WHERE id=?', (dataset,))
        record = records[0] if records else {}
        if (record.get('code') != symbol or record.get('timeframe') != 'daily'
                or record.get('source') != boot.get('source')
                or record.get('adjustment') != boot.get('adjustment')):
            raise ValueError('比较快照与标的或图表行情口径不一致')
        frame, record = load_dataset(store, dataset, record=record)
        rows, end = _prices(frame, unit), record['end']
    selected = [row for row in rows if start <= row['date'] < before]
    page = selected[-PAGE:]
    return {'rows': _compact(page, unit, end), 'before': page[0]['date'] if len(selected) > PAGE else start}
