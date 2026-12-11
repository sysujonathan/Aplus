"""Read-only account interval in CNY; date-only transfers aren't profit or timed capital."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import json
import math

from .account_reconciliation import PREFIX, books_at, validate_reference
from .closed_chart import _ReadOnlySnapshots
from .exchange_calendar import is_trading_day
from .market import code_of, load_dataset
from .prices import instrument_type_of
from .sources import market_source

TRANSFERS = {'转入', '转出', '入金', '出金'}
INCOME = {'利息归本', '现金分红', '红利税调整', '其他收入', '其他支出'}
ASSETS = {'a_share_stock':'A股', 'exchange_fund':'场内基金'}


def _money(value):
    if isinstance(value, bool) or value is None:
        raise ValueError('金额缺失或不是数字')
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('金额不是有限数字')
    return round(number, 2)


def _date(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('日期格式应为 YYYY-MM-DD')
    return parsed


class _Metadata:
    def __init__(self, db, root):
        self.db, self.root = db, root

    def rows(self, query, params=()):
        return [dict(row) for row in self.db.execute(query, params)]


def _reference(reader, account):
    if account['accounting_mode'] != 'history':
        return None
    lines = reader.rows('SELECT value FROM meta WHERE key=?', (PREFIX+account['id'],))
    if not lines:
        return None
    ref = validate_reference(json.loads(lines[0]['value']))
    if ref['broker_total_assets'] != account['current_total_assets']:
        return None
    return ref['asof'], ref['broker_total_assets']


def defaults(store, account_id):
    with store.connect() as db:
        read = _Metadata(db, store.root)
        accounts = read.rows('SELECT id,accounting_mode,current_total_assets FROM accounts WHERE id=?', (account_id,))
        return _reference(read, accounts[0]) if accounts else None


def performance(start, end, opening, returns, flows, calendar=None, fill_days=()):
    """A close-to-close amount bridge. Never assume start/end-of-day timing for transfers."""
    first, last = _date(start), _date(end)
    if first >= last or (last-first).days > 3660:
        raise ValueError('请选一个基准收盘日和其后十年以内的截止日')
    opening = _money(opening)
    if opening <= 0:
        raise ValueError('基准日收盘净资产须大于零')
    adjustments = defaultdict(list)
    for flow in flows:
        adjustments[flow['flow_date'][:10]].append((flow['category'], _money(flow['amount'])))
    equity, index, peak, drawdown = opening, 1., 1., 0.
    cash_total, pnl_total, estimated = 0., 0., False
    gaps, gaps_performance, days = [], [], []
    for offset in range(1,(last-first).days+1):
        current = first+timedelta(days=offset)
        day = current.isoformat()
        saved = returns.get(day)
        changes = adjustments[day]
        known_session = is_trading_day(current, calendar)
        external = [(category, amount) for category, amount in changes if category in TRANSFERS]
        other = [category for category, _ in changes if category not in TRANSFERS|INCOME]
        transfer = round(sum(amount for _, amount in external), 2)
        cash_total += transfer
        note, status, pnl = '', '', None
        if saved and saved.get('date') == day and saved.get('source') in ('broker','local') and saved.get('status') == 'recorded':
            pnl = _money(saved['pnl'])
            status = '券商日盈亏' if saved['source']=='broker' else '本地估算'
            estimated = estimated or status=='本地估算'
        elif (known_session is False or (known_session is None and saved and saved.get('status')=='closed'
                                          and saved.get('source')=='broker')) and day not in fill_days and not any(
                    category not in TRANSFERS for category, _ in changes):
            status, pnl = '已核对休市', 0.
        else:
            status = ('交易日与休市记录不符' if saved and saved.get('status')=='closed' else
                      '日历未覆盖且无日盈亏' if known_session is None else '缺少该日日盈亏')
            note = status
        if other:
            note = '资金类别未确认：'+'、'.join(dict.fromkeys(other))
        previous = equity
        if pnl is not None:
            pnl_total += pnl
        if note:
            gaps.append((day,note))
        equity = None if previous is None or pnl is None or other else round(previous+pnl+transfer,2)
        if external and not gaps_performance:
            gaps_performance.append((day, '转入转出缺少日内时刻及对应估值'))
        if (previous is not None and previous<=0 or equity is not None and equity<=0) and not gaps_performance:
            gaps_performance.append((day, '净资产不是正数，不能连续计算收益率'))
        daily_return = (pnl/previous if pnl is not None and previous is not None and previous>0
                        and equity is not None and equity>0 and not external else None)
        if daily_return is None:
            index = None
        if index is not None:
            index *= 1.+daily_return
            peak = max(peak,index)
            dd = index/peak-1.
            drawdown = min(drawdown,dd)
        else:
            dd = None
        days.append(dict(day=day,pnl=pnl,external=transfer,equity=equity,daily=daily_return,index=index,
                         drawdown=dd,origin=status,notes=note or ('有外部资金，收益率不估算' if external else '')))
    return dict(start=start,end=end,opening=opening,equity=equity,days=days,
                pnl=round(pnl_total,2) if not gaps else None,external=round(cash_total,2),estimated=estimated,
                rate=index-1 if index is not None else None,drawdown=drawdown if index is not None else None,
                gaps=gaps,performance_gaps=gaps_performance)


def _series(store, records, days):
    """Use actual rows from ONE hash-verified snapshot, never fill a missing endpoint."""
    for record in records:
        try:
            frame, meta = load_dataset(_ReadOnlySnapshots(store), record['id'], record=record)
            values = {str(day)[:10]:float(value) for day,value in zip(frame.date,frame.close) if str(day)[:10] in days}
            if set(values)==days and all(math.isfinite(v) and v>0 for v in values.values()):
                return values, dict(source=meta['source'],adjustment=meta['adjustment'],
                                    snapshot=meta['id'],sha256=meta['sha256'])
        except (OSError, TypeError, ValueError, KeyError):
            continue
    return {}, {}


def _records(db, code, start, end, source, *, raw=False):
    condition = "source IN ('baostock','tickflow','tencent') AND adjustment IN ('不复权','3','none')" if raw else "source=? AND adjustment IN ('前复权','不复权','3','none')"
    args = (code,start,end,source) if raw else (code,start,end,source,'前复权')
    priority = 'source=?' if raw else 'adjustment=?'
    return db.rows("SELECT * FROM datasets WHERE code=? AND timeframe='daily' AND start<=? AND end>=? AND "
                   +condition+" ORDER BY ("+priority+") DESC,created DESC,rowid DESC", args)


def account_interval(store, account_id, start, end, opening, benchmark='', *, calendar=None, now=None):
    """No real client/credential access, GUI refresh, network or Store writes."""
    first, last = _date(start), _date(end)
    if first>=last or (last-first).days>3660:
        raise ValueError('区间应为基准日之后的 1 至 3660 天')
    moment = now or datetime.now(ZoneInfo('Asia/Shanghai'))
    if moment.tzinfo is None:
        raise ValueError('当前时钟须有明确时区')
    moment = moment.astimezone(ZoneInfo('Asia/Shanghai'))
    if last > moment.date() or (last == moment.date() and moment.hour < 19
                                and is_trading_day(last, calendar) is not False):
        raise ValueError('截止日尚未达到上海交易日日线确认时点（19:00），请选更早日期')
    if benchmark.strip():
        benchmark = code_of(benchmark)
    with store.connect() as conn:
        if not conn.in_transaction:
            conn.execute('BEGIN')  # consistent read of ledger metadata; release before reading immutable files
        db = _Metadata(conn, store.root)
        accounts = db.rows('SELECT id,accounting_mode,current_total_assets FROM accounts WHERE id=?',(account_id,))
        if not accounts:
            raise ValueError('请先选择有效账户')
        saved_ref = _reference(db, accounts[0])
        daily = db.rows('SELECT value FROM meta WHERE key=?', ('daily_returns:'+account_id,))
        returns = json.loads(daily[0]['value']) if daily else {}
        flows = db.rows('SELECT substr(flow_date,1,10) flow_date,category,amount FROM cash_flows '
                        'WHERE account_id=? AND substr(flow_date,1,10)>? AND substr(flow_date,1,10)<=?',(account_id,start,end))
        fill_stats = db.rows('SELECT substr(f.trade_date,1,10) day, SUM(f.fees) fees FROM position_fills f '
                             'JOIN positions p ON p.id=f.position_id WHERE p.account_id=? AND '
                             'substr(f.trade_date,1,10)>? AND substr(f.trade_date,1,10)<=? GROUP BY day',(account_id,start,end))
        realised = db.rows('SELECT code, SUM(pnl) pnl FROM closed_trades WHERE account_id=? AND '
                           'substr(close_date,1,10)>? AND substr(close_date,1,10)<=? GROUP BY code',(account_id,start,end))
        books = books_at(db,account_id,end)
        source = market_source(db)
        quote_records = {b['code']:None for b in books}
        for code in quote_records:
            quote_records[code] = _records(db,code,end,end,source,raw=True)
        benchmark_records = _records(db,benchmark,start,end,source) if benchmark else []
    result = performance(start,end,opening,returns,flows,calendar,{row['day'] for row in fill_stats})
    result['basis'] = '已保存的独立券商收盘基准' if saved_ref and saved_ref==(start,opening) else '本次输入的收盘基准（未写账）'
    result['fees'] = round(sum(_money(r['fees'] or 0) for r in fill_stats),2)
    result['flows'] = {kind:round(sum(f['amount'] for f in flows if f['category']==kind),2)
                       for kind in sorted({f['category'] for f in flows})}
    result['realised'] = {r['code']:_money(r['pnl']) for r in realised}
    exposure = {}
    for book in books:
        item = exposure.setdefault(book['code'],dict(code=book['code'],quantity=0,invested=0.))
        item['quantity']+=book['quantity']
        item['invested']+=book['invested']
    for code,item in exposure.items():
        prices, evidence = _series(store,quote_records[code],{end})
        price = prices.get(end)
        value = round(price*item['quantity'],2) if price is not None else None
        equity = result['equity']
        item.update(price=price,value=value,weight=value/equity if value is not None and equity and equity>0 else None,
                    pnl=round(value-item['invested'],2) if value is not None else None,evidence=evidence,
                    asset=ASSETS.get(instrument_type_of(code),'未分类品种'))
    result['holdings'] = list(exposure.values())
    result['benchmark'],result['benchmark_evidence'],result['benchmark_rate'] = benchmark,{},None
    if benchmark:
        closes,evidence = _series(store,benchmark_records,{start,end})
        if closes:
            result['benchmark_evidence'] = evidence
            result['benchmark_rate'] = closes[end]/closes[start]-1.
    return result
