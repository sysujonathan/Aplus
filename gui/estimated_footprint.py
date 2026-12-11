"""Tencent minute-direction estimates only. Shares at individual prices are not exchange prints."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


CN = timezone(timedelta(hours=8))
METHOD = '按低周期涨跌及价格区间估算，不是真实主动成交'
COLS = ('open', 'high', 'low', 'close', 'volume')
UNITS = {'m5': 5, 'm15': 15, 'm30': 30, 'm60': 60}


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('估算足迹参数越界')
    return value


def minute(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::00)?', value):
        raise ValueError('分钟时刻无效')
    return datetime.fromisoformat(value).replace(tzinfo=CN)


def read_row(value):
    if not isinstance(value, dict) or value.get('volumePartial'):
        raise ValueError('有缺量分钟')
    cells = [value.get(key) for key in COLS]
    if not all(type(v) in (int, float) and math.isfinite(v) for v in cells):
        raise ValueError('分钟价量不完整')
    o, h, l, c, v = cells
    if l <= 0 or h < max(o, c, l) or l > min(o, c) or v < 0:
        raise ValueError('分钟价量无效')
    return [minute(value.get('date')).strftime('%Y-%m-%d %H:%M'), *cells]


def _equal(left, right):
    return abs(left - right) <= 1e-7 * max(1, abs(left), abs(right))


def resolve_inputs(boot, request, now, cached=None):
    if not isinstance(request, dict):
        raise ValueError('足迹请求无效')
    code = boot.get('symbol')
    if (boot.get('externalMarket') or not isinstance(code, str) or not re.fullmatch(r'(?:sh|sz|bj)\.\d{6}', code)
            or not str((boot.get('live') or {}).get('source', '')).startswith('腾讯')
            or request.get('symbol') != code or request.get('identity') != boot.get('identity')):
        raise ValueError('只核对当前 A 股图格的腾讯分钟输入')
    unit = request.get('unit')
    if unit not in UNITS:
        raise ValueError('需要 5、15、30 或 60 分钟收盘柱和已覆盖的更低周期')
    size = UNITS[unit]
    finer = request.get('finer')
    if type(finer) is not int or finer not in (1, 5) or finer >= size:
        raise ValueError('更低周期无效')
    bins = integer(request.get('bins'), 8, 96)
    area = integer(request.get('area'), 1, 100)
    ratio = integer(request.get('ratio'), 100, 1000)
    stacks = integer(request.get('stacks'), 0, 96)
    if stacks == 1:
        raise ValueError('连续档数无效')
    end = minute(request.get('end'))
    if not isinstance(now, datetime):
        now = datetime.fromisoformat(str(now))
    if now.tzinfo is None:
        raise ValueError('无法确认当前时区')
    cutoff = request.get('cutoff')
    if end > now or cutoff is not None and end > minute(cutoff):
        raise ValueError('尚未收盘或超过回放截止')
    clock = boot.get('barClock') or {}
    sessions = clock.get('sessions')
    t = end.hour * 60 + end.minute
    if (not sessions or not any(t-size >= a and t <= b and (t-a) % size == 0 for a, b in sessions)
            or (clock.get('days') or {}).get(end.date().isoformat()) is False):
        raise ValueError('交易时段或日历不吻合')
    from_ui, child_ui = request.get('parent'), request.get('children')
    steps = size // finer
    if (not isinstance(from_ui, list) or len(from_ui) != 6 or not isinstance(child_ui, list)
            or len(child_ui) not in (steps, steps+1) or any(not isinstance(i, list) or len(i) != 6 for i in child_ui)):
        raise ValueError('缺少图上实际使用的父柱或子分钟')
    for shown in [from_ui, *child_ui]:
        if not isinstance(shown[0],str) or any(type(v) not in (int,float) or not math.isfinite(v) for v in shown[1:]):
            raise ValueError('屏幕上的分钟数据格式无效')
    # Never trust prices from the WebView. They identify its exact inputs; only native records are used.
    def table(name):
        return (boot.get('minuteHistory') or {}).get(name) or (boot.get('series') or {}).get(name) or []
    class NotInSnapshot(ValueError):
        pass
    def match(parents, children):
        ts = end.strftime('%Y-%m-%d %H:%M')
        parent_rows = [r for r in parents if isinstance(r, dict) and str(r.get('date', ''))[:16].replace('T',' ') == ts]
        if not parent_rows:
            raise NotInSnapshot('所选父柱未载入')
        if len(parent_rows) != 1:
            raise ValueError('该收盘时刻的父柱重复')
        parent = read_row(parent_rows[0])
        if parent != from_ui:
            raise ValueError('图格行情已经改变，需重新核对')
        seq = [(end-timedelta(minutes=(steps-1-i)*finer)).strftime('%Y-%m-%d %H:%M') for i in range(steps)]
        if len(child_ui) == steps+1:
            if finer != 1 or t != sessions[0][0]+size:
                raise ValueError('不是含集合竞价的首柱')
            seq.insert(0,(end-timedelta(minutes=size)).strftime('%Y-%m-%d %H:%M'))
        wanted = set(seq)
        index = {}
        for item in children:
            if not isinstance(item, dict):
                continue
            key = str(item.get('date', ''))[:16].replace('T',' ')
            if key not in wanted:
                continue
            if key in index:
                raise ValueError('低周期分钟有歧义')
            index[key] = read_row(item)
        shown = {row[0]: row for row in child_ui}
        if any(shown.get(k) != v for k,v in index.items()):
            raise ValueError('低周期与屏幕依据不同，需重新核对')
        if len(index) != len(seq):
            raise NotInSnapshot('更低周期不完整')
        detail = [index[x] for x in seq]
        if detail != child_ui:
            raise ValueError('低周期与屏幕依据不同，需重新核对')
        actual = [detail[0][1], max(r[2] for r in detail), min(r[3] for r in detail),
                  detail[-1][4], sum(r[5] for r in detail)]
        if not all(_equal(a,b) for a,b in zip(parent[1:], actual)):
            raise ValueError('父柱与已载入子分钟 OHLCV 不吻合')
        return parent, detail
    try:
        parent, children = match(table(unit), table(f'm{finer}'))
    except NotInSnapshot:
        if cached is None:
            raise
        # Live/paged rows need not be in the startup snapshot. Try the explicitly
        # selected symbol's existing local Tencent cache; never fetch to fill a replay.
        parent, children = match(cached(unit), cached(f'm{finer}'))
    proof = [code,boot['identity'],unit,finer,parent,children,cutoff,bins,area,ratio,stacks]
    token = hashlib.sha256(json.dumps(proof,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    return dict(symbol=code,source=(boot.get('live') or {})['source'],identity=boot['identity'],end=parent[0],unit=unit,
                cutoff=cutoff,finer=finer,count=len(children),zero=sum(r[5]==0 for r in children),token=token,
                bins=bins,area=area,ratio=ratio,stacks=stacks), children


def price_rows(rows, bins, area, ratio, stacks):
    positive = [r for r in rows if r[5] > 0]
    if not positive:
        raise ValueError('子分钟全部为零量，不构造足迹')
    low, high = min(r[3] for r in positive), max(r[2] for r in positive)
    total = sum(r[5] for r in positive)
    bins = bins if high > low else 1
    step = (high-low)/bins
    levels = [dict(low=low+i*step, high=high if i+1==bins else low+(i+1)*step, up=0., down=0.)
              for i in range(bins)]
    at = lambda p: max(0,min(bins-1,math.floor((p-low)/step))) if step else 0
    previous, direction = None, 'up'
    for _, o, h, l, c, volume in rows:
        if not volume:
            continue  # A zero-volume placeholder must not change later doji direction.
        movement = c-o or c-(c if previous is None else previous)
        if movement:
            direction = 'up' if movement>0 else 'down'
        previous = c
        if h == l:
            levels[at(c)][direction] += volume
            continue
        for i in range(at(l), at(h)+1):
            v = levels[i]
            overlap = max(0.,min(h,v['high'])-max(l,v['low']))
            v[direction] += volume*(overlap/(h-l))
    tolerance = total*1e-12
    peak = 0
    for i, v in enumerate(levels):
        v['total'] = v['up']+v['down']
        v['delta'] = v['up']-v['down']
        if v['total'] > levels[peak]['total']+tolerance:
            peak = i
    a = b = peak
    covered, target = levels[peak]['total'],total*area/100
    while covered+tolerance < target and (a>0 or b<bins-1):
        below = levels[a-1]['total'] if a else -1
        above = levels[b+1]['total'] if b+1<bins else -1
        upper = above>below or above==below and b-peak<=peak-a
        added = above if upper else below
        if covered+added>target+tolerance:
            break
        if upper: b+=1
        else: a-=1
        covered+=added
    for i,v in enumerate(levels):
        below=levels[i-1]['down'] if i else 0
        above=levels[i+1]['up'] if i+1<bins else 0
        v.update(poc=i==peak,va=a<=i<=b,upImbalance=below>0 and v['up']>below*(ratio/100),
                 downImbalance=above>0 and v['down']>above*(ratio/100),stackUp=False,stackDown=False)
    if stacks:
        for side,field in [('upImbalance','stackUp'),('downImbalance','stackDown')]:
            first=None
            for i in range(bins+1):
                hit=i<bins and levels[i][side] and levels[i]['total']>0 and levels[i]['high']>levels[i]['low']
                if hit and first is None:first=i
                if not hit and first is not None:
                    if i-first>=stacks:
                        for v in levels[first:i]:v[field]=True
                    first=None
    return dict(levels=levels,total=total,delta=sum(x['delta'] for x in levels),
                poc=(levels[peak]['low']+levels[peak]['high'])/2,val=levels[a]['low'],vah=levels[b]['high'])


def project(boot,request,now,cached=None):
    meta,children=resolve_inputs(boot,request,now,cached)
    return {**meta,**price_rows(children,meta['bins'],meta['area'],meta['ratio'],meta['stacks']), 'method':METHOD}


def export(bridge,request,choose,session_token,still_selected):
    def frozen():
        snapshot=bridge.read_estimated_footprint(request,session_token)
        if not snapshot['token'] or snapshot['token']!=request.get('token') or not still_selected(snapshot['token']):
            raise ValueError('足迹样本、设置或回放已改变，请重新核对')
        return snapshot
    before=frozen()
    path=choose(f"Aplus-{before['symbol']}-{before['end'][:10]}-estimated-footprint.csv")
    if isinstance(path,(list,tuple)):path=path[0] if path else None
    if not path:return {'ok':False}
    snap=frozen()  # The chart can switch while the native Save dialog is open.
    target=Path(path);temp=None
    try:
        with NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',delete=False,
                                prefix='.aplus-estimated-footprint-',suffix='.tmp',dir=target.parent) as stream:
            temp=Path(stream.name);w=csv.writer(stream)
            w.writerow(('标的','行情来源','方向和分档口径','周期','父柱收盘（北京时间）','回放截止（北京时间）','输入周期（分钟）',
                        '已核对子柱数','其中零量行数','价档下沿','价档上沿','估算涨量（股）','估算跌量（股）','估算合计（股）','估算 Delta（股）',
                        'POC','价值区','涨向对角失衡','跌向对角失衡','涨向连续失衡','跌向连续失衡'))
            for v in snap['levels']:
                w.writerow((snap['symbol'],snap['source'],METHOD,snap['unit'],snap['end'],snap['cutoff'] or '',
                            snap['finer'],snap['count'],snap['zero'],*[v[k] for k in ('low','high','up','down','total','delta')],
                            *[int(v[k]) for k in ('poc','va','upImbalance','downImbalance','stackUp','stackDown')]))
        os.replace(temp,target)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)
    return {'ok':True,'rows':len(snap['levels'])}
