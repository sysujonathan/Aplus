"""Daily formula closes and separately labelled OHLC-derived price bounds; never tradable candles."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from .market import board_of, load_dataset
from .spread_envelope import MODEL as BOUNDS_MODEL, NoEnvelope, daily_envelope


# Deliberately a closed grammar, not Python, JS or any executable language.
_TOKEN = re.compile(r'(?:(?:sh|sz|bj)\.\d{6}|\d+(?:\.\d+)?|[()+*/-])', re.ASCII)
_SYMBOL = re.compile(r'(?:sh|sz|bj)\.\d{6}', re.ASCII)
_CN = ZoneInfo('Asia/Shanghai')


@dataclass(frozen=True)
class Formula:
    label: str
    legs: tuple
    tree: tuple


def parse_formula(text):
    raw = str(text).strip().lower()
    if not 1 <= len(raw) <= 220:
        raise ValueError('公式需要 1–220 个字符')
    tokens = []
    i = 0
    while i < len(raw):
        if raw[i].isspace():
            i += 1
            continue
        m = _TOKEN.match(raw, i)
        if not m or len(tokens) >= 80:
            raise ValueError('只允许 A 股代码、十进制权重、括号及 + - * /')
        tokens.append(m[0])
        i = m.end()
    pos = 0
    legs = []
    def expression(minimum=0, depth=0):
        nonlocal pos
        if depth > 16 or pos >= len(tokens):
            raise ValueError('不完整或嵌套过深的公式')
        word = tokens[pos]
        pos += 1
        if word == '(':
            lhs = expression(0, depth + 1)
            if pos >= len(tokens) or tokens[pos] != ')':
                raise ValueError('括号不匹配')
            pos += 1
        elif word in ('+', '-'):
            lhs = ('sign', word, expression(3, depth + 1))
        elif _SYMBOL.fullmatch(word):
            if not board_of(word):
                raise ValueError(f'{word} 不在此工具支持的人民币 A 股范围')
            if word not in legs:
                legs.append(word)
            lhs = ('leg', word)
        elif re.fullmatch(r'\d+(?:\.\d+)?', word):
            weight = float(word)
            if not math.isfinite(weight) or weight > 1e12:
                raise ValueError('权重数值过大')
            lhs = ('num', weight)
        else:
            raise ValueError('应为代码、数字或括号')
        while pos < len(tokens):
            op = tokens[pos]
            rank = {'+':1, '-':1, '*':2, '/':2}.get(op, -1)
            if rank < minimum:
                break
            pos += 1
            lhs = (op, lhs, expression(rank + 1, depth + 1))
        return lhs
    root = expression()
    if pos != len(tokens) or not legs or len(legs) > 10:
        raise ValueError('公式须含 1–10 个不同标的，且每两项之间必须有运算符')
    return Formula(''.join(tokens), tuple(legs), root)


def _value(node, values):
    kind, *args = node
    if kind == 'leg':
        return values[args[0]]
    if kind == 'num':
        return args[0]
    if kind == 'sign':
        x = _value(args[1], values)
        return -x if args[0] == '-' else x
    a, b = _value(args[0], values), _value(args[1], values)
    if kind == '+': result = a + b
    elif kind == '-': result = a - b
    elif kind == '*': result = a * b
    else: result = a / b
    if not math.isfinite(result):
        raise ArithmeticError('结果超出范围')
    return result


def last_close_day(cutoff):
    """Date-only means the respective local close; timed input is a real clock."""
    if isinstance(cutoff, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', cutoff):
        return date.fromisoformat(cutoff)
    try:
        moment = datetime.fromisoformat(cutoff) if isinstance(cutoff, str) else cutoff
        if not isinstance(moment, datetime):
            raise ValueError()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=_CN)
        local = moment.astimezone(_CN)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('没有可核对的行情时钟') from exc
    return local.date() if local.time() >= time(15) else local.date() - timedelta(days=1)


@dataclass(frozen=True)
class Study:
    id: str
    formula: Formula
    source: str
    adjustment: str
    cutoff: str
    snapshots: tuple
    rows: tuple
    input_clock: str
    bounds: tuple


def read_spread(store, text, source, adjustment, cutoff, check=lambda: None, *, pinned=None, replay=False):
    """Never read a newer vintage for adjusted history. ID list can pin a published run."""
    f = parse_formula(text)
    day = last_close_day(cutoff).isoformat()
    if not source or source == 'unknown' or adjustment not in ('前复权', '后复权', '不复权'):
        raise ValueError('只支持来源明确且复权口径相同的人民币 A 股日收盘')
    if replay:
        if isinstance(cutoff, str) and len(cutoff) == 10:
            captured = datetime.combine(date.fromisoformat(cutoff), time(15), tzinfo=_CN)
        else:
            captured = datetime.fromisoformat(cutoff) if isinstance(cutoff, str) else cutoff
            if captured.tzinfo is None:
                captured = captured.replace(tzinfo=_CN)
        registered_by = captured.astimezone(ZoneInfo('UTC')).isoformat(timespec='seconds')
    if pinned is not None and (not isinstance(pinned, dict) or set(pinned) != set(f.legs)):
        raise ValueError('复现快照与公式成分不一致')
    groups, snapshots = {}, []
    enclose = daily_envelope(f.tree)
    for symbol in f.legs:
        check()
        query = 'SELECT * FROM datasets WHERE code=? AND source=? AND adjustment=? AND timeframe=?'
        params = [symbol, source, adjustment, 'daily']
        if pinned is not None:
            query += ' AND id=?'
            params.append(pinned[symbol])
        if replay:
            # A revision/corporate action imported later was not locally available then.
            query += ' AND created<=?'
            params.append(registered_by)
        if adjustment != '不复权':
            # Future corporate actions can rescale the whole series, even its prefix.
            query += ' AND end<=?'
            params.append(day)
        records = store.rows(query + ' ORDER BY end DESC, created DESC, rowid DESC LIMIT 1', tuple(params))
        if not records:
            raise ValueError(f'{symbol} 缺少截至 {day} 可用的同来源同复权日线快照；未借用其他口径')
        row = records[0]
        frame, _ = load_dataset(store, row['id'], record=row)
        # load_dataset verifies the artifact SHA and checks OHLC envelopes. Reuse
        # this exact vintage for endpoints and bounds; never look up another leg.
        groups[symbol] = {d: ((float(o),float(h),float(l),float(c)) if vol > 0 else None)
                          for d,o,h,l,c,vol in zip(frame.date,frame.open,frame.high,frame.low,frame.close,frame.volume)
                          if d <= day}
        if not groups[symbol]:
            raise ValueError(f'{symbol} 截至 {day} 没有已收盘数据')
        snapshots.append((symbol, row['id'], row['sha256']))
    dates = sorted(set().union(*(series.keys() for series in groups.values())))
    rows, bounds = [], []
    for i, d in enumerate(dates):
        if i % 32 == 0:
            check()
        bars = {s: groups[s].get(d) for s in f.legs}
        values = {s: bar[3] if bar is not None else None for s,bar in bars.items()}
        absent = [s for s, v in values.items() if v is None]
        result = None
        if absent:
            absent_bars = [s for s in absent if d not in groups[s]]
            idle = [s for s in absent if d in groups[s]]
            status = '；'.join((['缺收盘：' + ', '.join(absent_bars)] if absent_bars else []) +
                              (['零成交量，无成交确认：' + ', '.join(idle)] if idle else []))
        else:
            try:
                result = _value(f.tree, values)
                status = '已对齐收盘'
            except ZeroDivisionError:
                status = '除数为零'
            except ArithmeticError:
                status = '结果超出范围'
        opened = low = high = None
        note = status
        if not absent:
            notes = []
            try:
                opened = _value(f.tree, {s:bar[0] for s,bar in bars.items()})
            except ArithmeticError:
                notes.append('开盘代入未定义')
            try:
                low, high = enclose(bars)
                notes.append('区间包络估算，非实际成交高低')
            except NoEnvelope as exc:
                notes.append(str(exc))
            note = '；'.join(notes)
        bounds.append((opened, low, high, note))
        rows.append((d, result, status, *(values[s] for s in f.legs)))
    metadata = [1, f.tree, source, adjustment, 'CN-CNY', 'daily-close-only']
    ident = hashlib.sha256(json.dumps(metadata, ensure_ascii=False).encode()).hexdigest()[:24]
    return Study('spread:' + ident, f, source, adjustment, day, tuple(snapshots), tuple(rows),
                 cutoff.isoformat() if isinstance(cutoff,datetime) else str(cutoff),tuple(bounds))


def export_spread(study, path):
    """One provenance-bearing CSV; blank means missing, never 0 or the previous close."""
    if not path:
        return False
    from gui.chart_export import _spreadsheet_cell
    target = Path(path)
    tmp = None
    try:
        with NamedTemporaryFile('w', newline='', encoding='utf-8-sig', dir=target.parent,
                                prefix='.spread-', delete=False) as stream:
            tmp = Path(stream.name)
            w = csv.writer(stream)
            w.writerow(('交易日','合成收盘','状态',*study.formula.legs,'合成标识','公式','行情来源',
                        '复权','口径','截止交易日上界','成分快照与校验'))
            source_ids = json.dumps(study.snapshots, ensure_ascii=False, separators=(',', ':'))
            for row in study.rows:
                w.writerow([*row,study.id,_spreadsheet_cell(study.formula.label),_spreadsheet_cell(study.source),
                            study.adjustment,'人民币 A 股／已对齐日收盘',study.cutoff,source_ids])
        tmp.replace(target)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    return True

def export_envelope(study, path):
    """Separate provenance-bearing opt-in export; does not change the close-only CSV."""
    if not path:
        return False
    from gui.chart_export import _spreadsheet_cell
    target, tmp = Path(path), None
    try:
        with NamedTemporaryFile('w',newline='',encoding='utf-8-sig',dir=target.parent,
                                prefix='.spread-box-',delete=False) as stream:
            tmp = Path(stream.name)
            w = csv.writer(stream)
            w.writerow(('交易日','各腿开盘代入','各腿收盘代入','估算下界（非实际最低）','估算上界（非实际最高）',
                        '收盘状态','包络状态','估算口径','合成标识','公式','行情来源','复权','截止时钟','成分快照与校验'))
            snaps = json.dumps(study.snapshots,ensure_ascii=False,separators=(',',':'))
            for row,band in zip(study.rows,study.bounds,strict=True):
                opened,low,high,note = band
                w.writerow((row[0],opened,row[1],low,high,row[2],note,BOUNDS_MODEL,study.id,
                            _spreadsheet_cell(study.formula.label),_spreadsheet_cell(study.source),
                            study.adjustment,study.input_clock,snaps))
        tmp.replace(target)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    return True
