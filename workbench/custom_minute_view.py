"""Read one genuine A-share minute cache; missing windows never acquire prices."""
from datetime import date, datetime, timedelta
import math
import re

import pandas as pd

from .live_minutes import CHINA, CUSTOM_MINUTE_WINDOWS, confirmed_custom_minutes
from .market import board_of
from .minute_chart_calendar import calendar_evidence


def available(symbol, external, kind):
    return (not external and kind in ('candidate', 'watch', 'holding', 'closed')
            and isinstance(symbol, str) and symbol.startswith(('sh.', 'sz.'))
            and board_of(symbol) is not None)


def _known_open(day, calendar):
    month = day.strftime('%Y-%m')
    bit = 1 << (day.day - 1)
    if not calendar['known'].get(month, 0) & bit:
        return None
    return bool(calendar['open'].get(month, 0) & bit)


def _valid_ohlcv(row):
    try:
        op, hi, lo, cl, vol = (row[k] for k in ('open', 'high', 'low', 'close', 'volume'))
        return (all(type(v) in (int, float) and math.isfinite(v) for v in (op, hi, lo, cl, vol))
                and 0 < lo <= min(op, cl) <= max(op, cl) <= hi and vol >= 0)
    except (TypeError, KeyError, OverflowError):
        return False


def read_custom_minutes(store, symbol, minutes, selected, moment):
    if type(minutes) is not int or minutes not in CUSTOM_MINUTE_WINDOWS:
        raise ValueError('请选择受支持的整数分钟周期')
    if not available(symbol, False, 'watch'):
        raise ValueError('只支持沪深 A 股')
    if moment.tzinfo is None:
        raise ValueError('缺少可核的读取时区')
    edge = moment.astimezone(CHINA).strftime('%Y-%m-%d %H:%M')
    calendar = calendar_evidence()
    raw = store.cached_tencent_minutes(symbol, 'm1')
    if not isinstance(raw, list) or len(raw) > 8000:
        raise ValueError('已存分钟数据超过可核范围')
    rows = []
    for row in raw:
        stamp = row.get('date') if isinstance(row, dict) else None
        if not isinstance(stamp, str) or not re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d', stamp) or stamp >= edge:
            continue
        try:
            dt = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        rows.append((dt, row))
    result = dict(symbol=symbol, minutes=minutes, sessionDays=[], slots=[], day=None,
                  selectedRaw=0, rawFirst=None, rawLast=None, unknownSourceDays=0, complete=0)
    if not rows:
        return result
    days = {dt.date() for dt, _ in rows}
    result.update(rawFirst=min(row['date'] for _,row in rows),
                  rawLast=max(row['date'] for _,row in rows),
                  unknownSourceDays=sum(_known_open(day,calendar) is None for day in days))
    # Unknown/closed-day rows cannot push older, verified history outside the picker.
    dated = [day for day in days if _known_open(day,calendar)]
    if not dated:
        return result
    newest = max(dated)
    # A single selection is one exchange day, session picker bounded to 90 calendar days.
    start = max(min(dated), newest - timedelta(days=89))
    days_in_view = [start + timedelta(days=i) for i in range((newest-start).days + 1)]
    verified = [day.isoformat() for day in days_in_view if _known_open(day, calendar)]
    result['sessionDays'] = verified
    if not verified:
        return result
    if selected is not None and (not isinstance(selected, str) or selected not in verified):
        raise ValueError('该日期不在有证据的本地交易日范围内')
    day = result['day'] = selected or verified[-1]
    received, counts = {}, {}
    for dt, row in rows:
        if dt.date().isoformat() == day:
            key = dt.hour*60+dt.minute
            counts[key] = counts.get(key, 0) + 1
            if _valid_ohlcv(row):
                received[key] = row
    sessions=calendar['sessions']
    allowed={sessions[0][0]}
    for a,b in sessions:
        allowed.update(range(a+1,b+1))
    clean = [received[k] for k in sorted(received) if k in allowed and counts[k]==1]
    result['selectedRaw'] = sum(counts.values())
    result['invalidRaw'] = result['selectedRaw'] - len(clean)
    aggregates = {r['date']:r for r in confirmed_custom_minutes(pd.DataFrame(clean), minutes).to_dict('records')} if clean else {}
    for ix,(start,end) in enumerate(sessions):
        for close in range(start+minutes,end+1,minutes):
            label=f'{day} {close//60:02d}:{close%60:02d}'
            if label >= edge:  # No present or future minute masquerading as confirmed.
                continue
            first=close-minutes+(0 if ix==0 and close==start+minutes else 1)
            expected=range(first,close+1)
            good=sum(k in received and counts.get(k)==1 for k in expected)
            bar=aggregates.get(label)
            if bar: status='已核实'; result['complete'] += 1
            elif ix==1 and close==start+minutes: status='午后首窗量待证'
            elif ix==0 and close==start+minutes and not counts.get(start): status='缺开盘来源行'
            elif good==0: status='本地无可核行'
            else: status='来源行不完整'
            result['slots'].append(dict(date=label,status=status,observed=good,
                                        required=len(expected),bar=bar))
    return result
