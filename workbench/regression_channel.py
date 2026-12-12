"""Read-only two-anchor OLS channel on confirmed, complete Shanghai/Shenzhen sessions."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import math
import re

from .exchange_calendar import is_trading_day

CN = timezone(timedelta(hours=8))
FIELDS = ('open','high','low','close','hl2','hlc3','ohlc4')
RAW = {'不复权','raw','none'}
ADJUSTED = {'前复权','qfq','后复权','hfq'}
LIMIT = 512


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d\d-\d\d',value):
        raise ValueError('回归锚点必须是精确日线日期')
    try: return date.fromisoformat(value)
    except ValueError as exc: raise ValueError('回归锚点日期无效') from exc


def instant(value):
    if isinstance(value,str) and len(value)==10:
        return datetime.combine(day(value),time(15),CN)
    if not isinstance(value,str) or len(value)>40 or not re.fullmatch(
        r'\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?',value):
        raise ValueError('回归确认时钟无效')
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    return dt if dt.tzinfo else dt.replace(tzinfo=CN)


def dataset_tag(record):
    """No paths or raw quotes enter the page's provenance tag."""
    record=record or {}
    keys=('id','sha256','end','created')
    if not all(isinstance(record.get(k),str) and 0<len(record[k])<=160 for k in keys): return None
    if not re.fullmatch('[a-f0-9]{64}',record['sha256']): return None
    try: day(record['end']);instant(record['created'])
    except ValueError: return None
    return {k:record[k] for k in keys}


def _verified_sessions(first,last,calendar):
    a,b=day(first),day(last)
    if not 0<(b-a).days<=1096:raise ValueError('回归锚点须限定在三年内的不同交易日')
    sessions=[]
    for n in range((b-a).days+1):
        d=a+timedelta(days=n);opened=is_trading_day(d,calendar)
        if opened is None:raise ValueError('所选区间缺已核验的交易日历')
        if opened:sessions.append(d.isoformat())
    if not 3<=len(sessions)<=LIMIT or sessions[0]!=first or sessions[-1]!=last:
        raise ValueError('回归至少需要 3 根、最多 512 根确认的沪深交易日柱')
    return sessions


def _clean_sample(raw):
    if not isinstance(raw,(tuple,list)) or len(raw)!=6:raise ValueError('回归行情字段不完整')
    stamp,*v=raw;day(stamp)
    if any(type(x) not in (float,int) or not math.isfinite(x) or x<=0 or x>1e18 for x in v):
        raise ValueError('回归窗口含无交易、非正数或无效行情')
    o,h,l,c,vol=map(float,v)
    if not l<=min(o,c)<=max(o,c)<=h: raise ValueError('回归窗口含不一致的高低价')
    return (stamp,o,h,l,c,vol)


def fit_rows(raw,field,first,last,limit,calendar=None):
    """Input contains only the requested interval, never the full price history."""
    if field not in FIELDS:raise ValueError('回归价格源无效')
    if not isinstance(raw,list) or not 3<=len(raw)<=LIMIT:raise ValueError('回归窗口须为 3～512 根')
    if instant(last)>limit:raise ValueError('末锚日尚未收盘或超出回放截止')
    expected=_verified_sessions(first,last,calendar)
    rows=[_clean_sample(r) for r in raw]
    if [r[0] for r in rows]!=expected:raise ValueError('区间内交易日缺柱、重复或乱序；不跨停牌或漏数拟合')
    n=len(rows)
    cols={'open':(1,),'high':(2,),'low':(3,),'close':(4,),'hl2':(2,3),'hlc3':(2,3,4),'ohlc4':(1,2,3,4)}[field]
    y=[math.fsum(row[c] for c in cols)/len(cols) for row in rows]
    mx=(n-1)/2;my=math.fsum(y)/n;sxx=n*(n*n-1)/12
    sxy=math.fsum((i-mx)*(v-my) for i,v in enumerate(y));syy=math.fsum((v-my)**2 for v in y)
    slope=sxy/sxx;left=my-slope*mx;right=my+slope*mx
    sigma=math.sqrt(math.fsum((v-(my+slope*(i-mx)))**2 for i,v in enumerate(y))/n)
    r=max(-1.,min(1.,sxy/math.sqrt(sxx*syy))) if syy else None
    if min(left,right)<=0:raise ValueError('拟合中线出现非正端点，不能作为本价格轴上的绘图')
    # Canonical exact IEEE values, not rounded chart labels. A change inside
    # the interval is never silently accepted as the previously saved study.
    proof=hashlib.sha256()
    proof.update(('regression-v1:'+field+'\n').encode('ascii'))
    for stamp,*values in rows:
        proof.update((stamp+':'+','.join(x.hex() for x in values)+'\n').encode('ascii'))
    return dict(version=1,first=first,last=last,count=n,field=field,hash=proof.hexdigest(),left=left,right=right,
                slope=slope,sigma=sigma,r=r)


def evaluate(store,boot,request,now=None):
    if (not isinstance(request,dict) or boot.get('externalMarket') or not re.fullmatch(
            r'(?:sh\.(?:60[0-9]|68[89])|sz\.(?:00[0-9]|30[01]))\d{3}',str(boot.get('symbol') or ''))
            or request.get('identity')!=boot.get('identity') or request.get('symbol')!=boot.get('symbol')
            or request.get('source')!=boot.get('source') or request.get('basis')!=boot.get('adjustment')
            or not isinstance(request.get('source'),str) or request['source'].strip() in ('','unknown')
            or request.get('unit')!='daily' or request.get('basis') not in RAW|ADJUSTED):
        raise ValueError('回归仅接受当前图格、已知来源和价格口径的沪深 A 股日线')
    now=now or datetime.now(timezone.utc);limit=now
    if request.get('cutoff') is not None:limit=min(now,instant(request['cutoff']))
    first,last=request.get('first'),request.get('last')
    if instant(last)>limit:raise ValueError('拟合区间超出确认时点')
    try:calendar=json.loads((store.root/'trading_calendar.json').read_text('utf-8'))
    except (OSError,ValueError):calendar=None
    fit=fit_rows(request.get('rows'),request.get('field'),first,last,limit,calendar)
    if request['basis'] in ADJUSTED:
        tag=dataset_tag(request.get('record'))
        if not tag:raise ValueError('复权回归需要带哈希、结束日和生成时刻的已登记快照')
        if max(instant(tag['end']),instant(tag['created']))>limit:
            raise ValueError('该复权快照的生成或结束晚于当前确认时点')
        from .market import dataset_records,load_dataset
        record=dataset_records(store,[tag['id']]).get(tag['id'])
        if (dataset_tag(record)!=tag or record['code']!=request['symbol'] or record['source']!=request['source']
                or record['adjustment']!=request['basis'] or record['timeframe']!='daily'):
            raise ValueError('复权快照身份与活动图格不符')
        frame,_=load_dataset(store,tag['id'],record=record)
        bounded=frame.loc[frame.date.astype(str).str.slice(0,10).between(first,last),['date','open','high','low','close','volume']]
        official=[[str(t[0])[:10],*map(float,t[1:])] for t in bounded.itertuples(index=False,name=None)]
        match=fit_rows(official,request['field'],first,last,limit,calendar)
        if match['hash']!=fit['hash']:raise ValueError('图格内行情与登记复权快照不一致，请先刷新')
        fit['record']=tag
    return fit


def validate_regression(obj):
    w=obj.get('web') or {};g=w.get('regression')
    if (obj.get('kind')!='trend' or obj.get('visible') is not False or type(w.get('regressionShown')) is not bool
            or not isinstance(g,dict) or g.get('version')!=1 or g.get('unit')!='daily' or g.get('field') not in FIELDS
            or not re.fullmatch(r'(?:sh\.(?:60[0-9]|68[89])|sz\.(?:00[0-9]|30[01]))\d{3}',str(g.get('symbol') or '')) or not isinstance(g.get('source'),str) or not g['source'].strip()
            or not isinstance(g.get('basis'),str) or g['basis'] not in RAW|ADJUSTED or not re.fullmatch('[a-f0-9]{64}',str(g.get('hash') or ''))
            or type(g.get('count')) is not int or not 3<=g['count']<=LIMIT or len(obj['points'])!=2):
        raise ValueError('回归通道绘图的取样口径无效')
    if g['basis'] in ADJUSTED and not dataset_tag(g.get('record')):raise ValueError('复权通道缺原快照')
    if not day(obj['points'][0][0])<day(obj['points'][1][0]):raise ValueError('回归通道左端须早于右端')
    born=instant(g.get('born'));edited=instant(g.get('edited',g.get('born')))
    if day(obj.get('created_at'))!=born.astimezone(CN).date() or edited<born or instant(obj['points'][1][0])>edited:raise ValueError('回归绘图时钟先于锚点')
    for k in ('upper','lower'):
        v=g.get(k)
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=10:raise ValueError('标准差倍率无效')
    if any(type(g.get(k)) is not bool for k in ('showUpper','showLower','showR','extend','fill')):
        raise ValueError('回归通道显示设置无效')
