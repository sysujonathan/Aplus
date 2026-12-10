"""Isolated desktop research workflows. Only read registered OHLCV snapshots.

The optional journal lives under a distinct key in Store.meta, not trading tables.
Opening OOS performance never trains parameters on the evaluation interval.
"""
from __future__ import annotations

import csv
from dataclasses import asdict
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re

from .research_lab_formula import ENGINE, Formula, MAX_BARS
from .research_lab_paper import Assumptions, PaperAccount, integer

WARMUP = 500
MAX_SYMBOLS = 12
PAPER_VERSION = 'confirmed-daily-paper-1'


def iso(value):
    if not isinstance(value, str) or len(value) != 10 or date.fromisoformat(value).isoformat() != value:
        raise ValueError('日期必须为 YYYY-MM-DD')
    return value


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def daily_snapshot(store, code, dataset=None):
    from .market import code_of, completed_date, load_dataset
    from .sources import market_source
    code = code_of(code)
    if dataset:
        rows = store.rows('SELECT * FROM datasets WHERE id=? AND code=? AND timeframe=?', (dataset, code, 'daily'))
    else:
        rows = store.rows('SELECT * FROM datasets WHERE code=? AND timeframe=? AND source=? '
                          'ORDER BY end DESC,created DESC,rowid DESC LIMIT 1', (code, 'daily', market_source(store)))
    if not rows:
        raise ValueError(f'{code} 没有当前来源的已登记日线，不使用别的来源代填')
    if rows[0]['rows'] > 30000:
        raise ValueError(f'{code} 源快照超过读取上限')
    frame, meta = load_dataset(store, rows[0]['id'], record=rows[0])
    if frame.date.isna().any():
        raise ValueError(f'{code} 含缺失日期')
    frame = frame[frame.date <= completed_date()]
    return frame.to_dict('records'), {k: meta[k] for k in ('id','code','source','timeframe','adjustment','sha256')}


def backtest(bars, meta, formula, start, end, terms, units, *, out_of_sample=None):
    """Independent cash per symbol. Indicators warm up before, but no orders precede start."""
    start, end = iso(start), iso(end)
    integer(units, '每次委托数量')
    if units % terms.lot or end < start:
        raise ValueError('委托不是整手或结束日期早于开始日期')
    if out_of_sample and not start <= iso(out_of_sample) <= end:
        raise ValueError('样本外起点不在研究区间')
    left = out_of_sample or start
    prefix = [b for b in bars if b['date'] < left][-WARMUP:]
    sample = [b for b in bars if left <= b['date'] <= end]
    if not sample:
        raise ValueError('此标的在选定区间没有已确认日线')
    runner = formula.stream()
    for b in prefix:
        runner.step(b)
    account = PaperAccount(meta['code'], terms)
    curve, peak, max_dd, skipped = [], terms.cash, 0., 0
    for b in sample:
        account.advance(b)
        values = runner.step(b)
        active = account._active
        entry, exit_ = bool(values.get('enter')), bool(values.get('exit'))
        signal = ''
        if entry and exit_:
            skipped += 1
            signal = 'conflict:no_order'
        elif exit_ and account.quantity > 0:
            # Cancel the unfilled part of a prior entry before placing an exit.
            for ident, order in tuple(active.items()):
                if order['side'] == 'buy':
                    account.cancel(ident)
            if not active:
                account.submit('sell', 'market', account.quantity)
                signal = 'sell:next_bar'
        elif exit_ and not account.quantity:
            for ident, order in tuple(active.items()):
                if order['side'] == 'buy':
                    account.cancel(ident)
        elif entry and account.quantity == 0 and not active:
            account.submit('buy','market', units)
            signal = 'buy:next_bar'
        equity = account.equity
        peak = max(peak, equity)
        drawdown = 1-equity/peak
        max_dd = max(drawdown,max_dd)
        curve.append(dict(date=b['date'], close=b['close'], equity=equity, drawdown=drawdown,
                          position=account.quantity, signal=signal, **values))
    changes = [(b['equity']/a['equity']-1) for a,b in zip(curve,curve[1:]) if a['equity']>0]
    mean = sum(changes)/len(changes) if changes else 0.
    stdev = math.sqrt(sum((v-mean)**2 for v in changes)/(len(changes)-1)) if len(changes)>1 else 0.
    specification = dict(engine=ENGINE, simulation=PAPER_VERSION, expression=formula.source, version=formula.version,
                         parameters=formula.params, terms=asdict(terms), units=units, start=start, end=end,
                         out_of_sample=out_of_sample, warmup=len(prefix), warmup_start=prefix[0]['date'] if prefix else None,
                         snapshot=meta)
    if formula.periods:
        from .research_lab_periods import calendar_proof
        specification['calendar_sha256'] = calendar_proof()[3]
    trades = completed_trades(account.fills)
    return dict(id=_hash(specification), spec=specification, metrics=dict(
        first=curve[0]['date'], last=curve[-1]['date'], bars=len(curve), return_pct=100*(account.equity/terms.cash-1),
        max_drawdown_pct=100*max_dd, sharpe252=mean/stdev*math.sqrt(252) if stdev else None,
        pnl_gross=account.realized, fees=account.fees, close_equity=account.equity, open_position=account.quantity,
        pending=len(account._active), conflicts=skipped, fills=len(account.fills), closed_trades=len(trades),
        win_rate_pct=100*sum(t['pnl_net']>0 for t in trades)/len(trades) if trades else None),
        curve=curve, fills=account.fills, trades=trades, orders=account.orders, order_events=account.history)


def run_research(store, codes, source, start, end, terms, units, out_of_sample=None):
    from .market import parse_codes
    codes = parse_codes(codes)
    if not 1 <= len(codes) <= MAX_SYMBOLS:
        raise ValueError(f'每次输入 1–{MAX_SYMBOLS} 个标的')
    # Reject invalid shared settings before reading any price series.
    formula = Formula(source)
    results, errors = {}, {}
    for code in codes:
        try:
            bars, meta = daily_snapshot(store, code)
            results[code] = backtest(bars, meta, formula, start, end, terms, units, out_of_sample=out_of_sample)
        except (OSError, ValueError) as exc:
            errors[code] = str(exc)
    return results, errors


def write_report_csv(path, results, section):
    """One consistent table per file, one independent ledger per symbol."""
    if section not in ('curve','fills','orders','trades','metrics','order_events') or not results:
        raise ValueError('先完成研究并选择报告')
    fixed = {'curve':['date','close','equity','drawdown','position','signal'],
             'trades':['entry','exit','side','peak_units','closed_units','realized_gross','fees','pnl_net'],
             'fills':['date','id','side','quantity','price','fee','closed','realized','position'],
             'orders':['id','date','side','kind','quantity','remaining','price','state','triggered'],
             'order_events':['date','id','event'], 'metrics':list(next(iter(results.values()))['metrics'])}
    rows, columns = [], list(fixed[section])
    for code, r in results.items():
        items = [r['metrics']] if section=='metrics' else r[section]
        for row in items:
            row = dict(zip(columns,row)) if section=='order_events' else row
            columns.extend(k for k in row if k not in columns)
            rows.append((code,r,row))
    # Provenance without executable spreadsheet formulas from arbitrary source text.
    with Path(path).open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['symbol','report_sha256','formula_sha256','snapshot_sha256',*columns])
        for code, r, row in rows:
            writer.writerow([code,r['id'],r['spec']['version'],r['spec']['snapshot']['sha256'],*[row.get(k) for k in columns]])


def _store_key(key):
    if not re.fullmatch(r'(scripts|(?:replay|forward):[a-z]{2}\.[0-9]{6})', key):
        raise ValueError('未知研究区文档')
    return 'research_lab_v1:'+key


def get_document(store, key):
    rows = store.rows('SELECT value FROM meta WHERE key=?', (_store_key(key),))
    return json.loads(rows[0]['value']) if rows else {'revision':0,'data':{}}


def save_document(store, key, data, revision):
    key = _store_key(key)
    if type(revision) is not int or revision < 0 or not isinstance(data,dict):
        raise ValueError('研究文档无效')
    document = dict(revision=revision+1, data=data)
    encoded = json.dumps(document,ensure_ascii=False,allow_nan=False)
    if len(encoded.encode()) > 512_000:
        raise ValueError('此研究记录已达大小上限')
    with store.atomic_write():
        store.execute('BEGIN IMMEDIATE')
        rows = store.rows('SELECT value FROM meta WHERE key=?', (key,))
        current = json.loads(rows[0]['value'])['revision'] if rows else 0
        if revision != current:
            raise ValueError('研究记录已在其他窗口更新；请重新载入，未覆盖')
        store.execute('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)', (key,encoded))
    return document


class Practice:
    """A replay/forward journal; deterministic replay from the exact snapshot + actions."""
    def __init__(self, bars, meta, terms, anchor, mode):
        if mode not in ('replay','forward') or not bars:
            raise ValueError('未找到练习模式或已确认行情')
        self.bars, self.meta, self.terms, self.mode = bars, meta, terms, mode
        self.anchor, self.actions, self.index = iso(anchor), [], -1
        try:
            self.first = next(i for i,b in enumerate(bars) if b['date'] == anchor)
        except StopIteration:
            raise ValueError('选定起始日没有已确认行情') from None
        self.account = PaperAccount(meta['code'],terms)
        # Derived marks, rebuilt from immutable bars and the journal on reopen.
        self.marks = []
        self.high_water, self.max_drawdown = terms.cash, 0.
        self._advance_to(self.first)

    def _advance_to(self, index):
        if not self.index <= index < len(self.bars) or index-self.first >= MAX_BARS:
            raise ValueError('超出可用历史；不可倒退或重复撮合')
        for i in range(max(self.first,self.index+1),index+1):
            self.account.advance(self.bars[i])
            a = self.account
            self.high_water = max(self.high_water, a.equity)
            drawdown = 100*(1-a.equity/self.high_water)
            self.max_drawdown = max(self.max_drawdown, drawdown)
            self.marks.append(dict(date=a.date, equity=a.equity, drawdown_pct=drawdown,
                                   unrealized_gross=a.quantity*(a.last-a.basis),
                                   net_pnl=a.equity-self.terms.cash))
            self.index = i

    def advance(self, count=1):
        integer(count, '前进根数', MAX_BARS)
        if self.index == len(self.bars)-1:
            raise ValueError('已到当前数据末端；没有新行情，不成交')
        self._advance_to(min(self.index+count,len(self.bars)-1))

    def command(self, op, *args):
        if len(self.actions) >= 1000:
            raise ValueError('此练习最多 1000 笔操作')
        fn = {'submit':self.account.submit,'amend':self.account.amend,'cancel':self.account.cancel}.get(op)
        if fn is None:
            raise ValueError('不支持的练习操作')
        result = fn(*args)
        self.actions.append([self.account.date,op,list(args)])
        return result

    def document(self):
        return dict(version=PAPER_VERSION, meta=self.meta, terms=asdict(self.terms), mode=self.mode, anchor=self.anchor,
                    date=self.account.date, actions=self.actions)

    @classmethod
    def restore(cls, store, data, mode, code):
        if data.get('version') != PAPER_VERSION or data.get('mode') != mode or data.get('meta',{}).get('code') != code:
            raise ValueError('练习版本、账户或标的不符')
        bars, meta = daily_snapshot(store, code, data['meta']['id'])
        if meta != data['meta']:
            raise ValueError('原始行情快照已改变；不恢复')
        out = cls(bars, meta, Assumptions(**data['terms']), data['anchor'],mode)
        dates = {b['date']:i for i,b in enumerate(bars)}
        if len(data['actions'])>1000:
            raise ValueError('练习记录过大')
        for day,op,args in data['actions']:
            if day not in dates:
                raise ValueError('找不到原始练习时点')
            out._advance_to(dates[day])
            out.command(op,*args)
        if data['date'] not in dates:
            raise ValueError('原始游标不可用')
        out._advance_to(dates[data['date']])
        return out

    def extend(self, store):
        """Forward mode reuses same identity only when *every* observed bar is unchanged."""
        if self.mode != 'forward':
            raise ValueError('历史回放固定于原始快照')
        bars, meta = daily_snapshot(store, self.meta['code'])
        if not all(meta[k] == self.meta[k] for k in ('code','source','timeframe','adjustment')):
            raise ValueError('新行情来源、周期或复权不符，不切换')
        lookup = {b['date']:i for i,b in enumerate(bars)}
        i = lookup.get(self.anchor)
        if i is None or bars[i:i+(self.index-self.first+1)] != self.bars[self.first:self.index+1]:
            raise ValueError('新行情已修订练习中历史，不混用；原账户保留')
        seen = self.index-self.first
        if len(bars)-1 <= i+seen:
            raise ValueError('没有新确认的日线，不成交')
        self.bars,self.meta,self.first,self.index = bars,meta,i,i+seen
        self._advance_to(len(bars)-1)


def completed_trades(fills):
    """A trade is flat→position→flat/flip. Allocate reversal fees to each leg."""
    out = []
    active = None
    prev = 0
    for fill in fills:
        pos, qty = fill['position'], fill['quantity']
        closed, fee = fill['closed'], fill['fee']
        if closed:
            active['closed_units'] += closed
            active['realized_gross'] += fill['realized']
            active['fees'] += fee*closed/qty
            if pos*prev <= 0:
                active['exit'] = fill['date']
                active['pnl_net'] = active['realized_gross']-active['fees']
                out.append(active)
                active = None
        if qty > closed:
            if active is None:
                active = dict(entry=fill['date'], side='long' if pos>0 else 'short', peak_units=0,
                              closed_units=0, realized_gross=0., fees=0.)
            active['fees'] += fee*(qty-closed)/qty
        if active is not None:
            active['peak_units'] = max(active['peak_units'], abs(pos))
        prev = pos
    return out


def export_receipt(path, results):
    if not results:
        raise ValueError('没有可导出的已完成研究')
    payload = {k:{'id':v['id'], 'spec':v['spec'], 'metrics':v['metrics']} for k,v in results.items()}
    with Path(path).open('w', encoding='utf-8') as f:
        json.dump({'format':'aplus-local-research-1', 'symbols':payload}, f,
                  ensure_ascii=False, indent=2, allow_nan=False)


def rerun_receipt(store, path):
    """Resolve only existing local catalog identifiers. Ignore no missing/latest substitute."""
    with Path(path).open('rb') as f:
        payload = f.read(512_001)
    if len(payload) > 512_000:
        raise ValueError('研究回执过大')
    try:
        doc = json.loads(payload)
        symbols = doc['symbols']
        if (doc.get('format')!='aplus-local-research-1' or not isinstance(symbols,dict)
                or not 0 < len(symbols) <= MAX_SYMBOLS):
            raise ValueError
    except (KeyError, ValueError, TypeError, RecursionError):
        raise ValueError('不是支持的本地研究回执') from None
    results, errors = {}, {}
    for code, expected in symbols.items():
        try:
            spec = expected['spec']
            if (not re.fullmatch(r'(?:sh|sz|bj)\.[0-9]{6}',code)
                    or not isinstance(spec,dict) or _hash(spec) != expected['id']
                    or spec['engine'] != ENGINE or spec['simulation'] != PAPER_VERSION
                    or (spec['snapshot'].get('code') != code)
                    or not re.fullmatch(r'[a-f0-9]{64}',spec['snapshot']['id'])):
                raise ValueError('版本、摘要或标的与回执不符')
            bars, meta = daily_snapshot(store, code, spec['snapshot']['id'])
            if meta != spec['snapshot']:
                raise ValueError('本机没有匹配原回执的快照，不使用最新快照替代')
            r = backtest(bars, meta, Formula(spec['expression']), spec['start'], spec['end'],
                         Assumptions(**spec['terms']), spec['units'], out_of_sample=spec.get('out_of_sample'))
            if r['id'] != expected['id'] or not _same_metrics(r['metrics'],expected['metrics']):
                raise ValueError('复算的口径或指标与回执不一致，不标记为复现')
            results[code] = r
        except (KeyError, TypeError, ValueError, OSError, AttributeError, RecursionError, OverflowError) as exc:
            errors[code] = str(exc) or '回执内容无效'
    return results, errors


def _same_metrics(values, expected):
    if not isinstance(expected,dict) or expected.keys() != values.keys():
        return False
    for k,v in values.items():
        w = expected[k]
        if type(v) is float and type(w) in (int,float):
            if not math.isfinite(w) or not math.isclose(v,w,rel_tol=1e-12,abs_tol=1e-12):
                return False
        elif type(v) is not type(w) or v!=w:
            return False
    return True
