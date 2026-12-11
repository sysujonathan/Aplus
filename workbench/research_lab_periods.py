"""Confirmed A-share calendar bars, aggregated exclusively from a processed prefix."""
from __future__ import annotations
from calendar import monthrange
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from .exchange_calendar import SCHEDULES, _validated_days, is_trading_day

_ONE = timedelta(days=1)


@lru_cache(maxsize=1)
def calendar_proof():
    raw = (Path(__file__).parent/'evidence'/'tickflow'/'trading_calendar.json').read_bytes()
    doc = json.loads(raw)
    days = _validated_days(doc['start'], doc['end'], tuple(doc['trading_days']))
    schema = json.dumps(SCHEDULES, sort_keys=True).encode()
    return doc['start'], doc['end'], days, sha256(raw+schema).hexdigest()


def _is_open(day):
    start, end, days, _ = calendar_proof()
    key=day.isoformat()
    return key in days if start <= key <= end else is_trading_day(day)


@lru_cache(maxsize=640)
def _session_list(start, end):
    result=[]
    cur=start
    while cur <= end:
        state=_is_open(cur)
        if state is None:
            return None
        if state:
            result.append(cur.isoformat())
        cur+=_ONE
    return tuple(result)


class ConfirmedPeriod:
    def __init__(self,kind):
        self.kind=kind
        self.start=self.end=self.last_day=None
        self.previous=None

    def advance(self,bar):
        today=date.fromisoformat(bar['date'])
        if self.kind=='week':
            first=today-timedelta(days=today.weekday());last=first+timedelta(days=6)
        else:
            first=today.replace(day=1);last=today.replace(day=monthrange(today.year,today.month)[1])
        if first!=self.start:
            if self.end and (not self.finished or first>self.end+_ONE):
                # Do not forward-fill across an unobserved tradable period.
                if not self.finished or first-self.end>timedelta(days=31) or _session_list(self.end+_ONE,first-_ONE)!=():
                    self.previous=None
            self.start,self.end,self.last_day=first,last,None
            self.expected=_session_list(first,last)
            self.seen,self.finished=[],False
            self.bar=None
        if not self.expected or today.isoformat() not in self.expected or self.last_day and today<=self.last_day:
            self.previous=self.bar=None
            self.seen.append('invalid')
            return None
        self.last_day=today
        self.seen.append(bar['date'])
        if self.bar is None:
            self.bar={k:bar[k] for k in ('open','high','low','close','volume')}
        else:
            self.bar.update(high=max(self.bar['high'],bar['high']),low=min(self.bar['low'],bar['low']),
                            close=bar['close'],volume=self.bar['volume']+bar['volume'])
        if bar['date']==self.expected[-1]:
            self.finished=tuple(self.seen)==self.expected
            self.previous=dict(self.bar) if self.finished else None
        return self.previous
