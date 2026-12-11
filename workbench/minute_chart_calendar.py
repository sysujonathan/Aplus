"""Compact read-only calendar for describing domestic stock chart coverage, not trading eligibility."""
import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from .exchange_calendar import SCHEDULES, _validated_days, is_trading_day
from .live_minutes import AFTERNOON_CLOSE, AFTERNOON_OPEN, MORNING_CLOSE, MORNING_OPEN


@lru_cache(maxsize=1)
def calendar_evidence():
    """One inexpensive boot payload. Unknown dates are absent, not holidays."""
    packaged = Path(__file__).parent / 'evidence' / 'tickflow' / 'trading_calendar.json'
    try:
        doc = json.loads(packaged.read_text(encoding='utf-8'))
        first,last = date.fromisoformat(doc['start']),date.fromisoformat(doc['end'])
        if (last-first).days > 20*366:
            raise ValueError('unexpected calendar size')
        opens = _validated_days(doc['start'],doc['end'],tuple(doc['trading_days']))
    except (ValueError,TypeError,KeyError,OSError):
        first=last=None; opens=()
    known,opened={},{}
    published=sorted(SCHEDULES)
    left=date(published[0],1,1);right=date(published[-1],12,31)
    if first:
        left=min(left,first);right=max(right,last)
    day=left
    while day<=right:
        if first and first<=day<=last:
            trading=day.isoformat() in opens
        elif day.year in SCHEDULES:
            trading=is_trading_day(day)
        else:
            trading=None
        if trading is not None:
            month=day.isoformat()[:7];bit=1<<(day.day-1)
            known[month]=known.get(month,0)|bit
            if trading:opened[month]=opened.get(month,0)|bit
        day+=timedelta(days=1)
    return dict(zone='Asia/Shanghai',known=known,open=opened,
                sessions=[[MORNING_OPEN,MORNING_CLOSE],[AFTERNOON_OPEN,AFTERNOON_CLOSE]])
