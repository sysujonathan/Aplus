"""Versioned, independently evaluated closed-bar alerts for a named watchlist."""

from functools import lru_cache
from datetime import timedelta
import math
import re
import uuid

import pandas as pd

from .chart_workspace import evaluate_alert, identity
from .sources import UPDATE_SOURCES


CONDITIONS = {'cross_up': '向上穿越', 'cross_down': '向下穿越', 'cross': '双向穿越',
              'above': '高于', 'below': '低于', 'rise_pct': '上涨至少 %', 'fall_pct': '下跌至少 %'}
MINUTE_SOURCE = '腾讯分钟行情'
MINUTE_FRAMES = {'1m': '1分钟', '5m': '5分钟', '15m': '15分钟', '30m': '30分钟', '1h': '1小时'}
TIMEFRAMES = {'daily': '日线', 'weekly': '周线', 'monthly': '月线'}
ADJUSTMENTS = ('前复权', '不复权')


def _member(now):
    return {'active_after': str(now), 'cursor': '', 'triggered': False}


def _options(list_id, name, source, adjustment, timeframe, condition, value, bars, frequency, until, now):
    name = str(name or '').strip()
    if len(name) > 80 or any(ord(char) < 32 for char in name):
        raise ValueError('请输入不超过 80 个可见字符的提醒名称')
    if not ((source in UPDATE_SOURCES and adjustment in ADJUSTMENTS and timeframe in TIMEFRAMES)
            or (source == MINUTE_SOURCE and adjustment == '不复权' and timeframe in MINUTE_FRAMES)):
        raise ValueError('行情来源、复权或周期无效')
    if condition not in CONDITIONS or frequency not in ('once', 'bar_close'):
        raise ValueError('提醒条件或频率无效')
    try:
        value = float(value)
        bars = int(bars) if condition in ('rise_pct', 'fall_pct') else 1
    except (TypeError, ValueError, OverflowError):
        raise ValueError('请输入有效阈值及回看 K 线数') from None
    if not math.isfinite(value) or value <= 0 or not 1 <= bars <= 500:
        raise ValueError('阈值需为正数，回看范围为 1 至 500 根 K 线')
    if until and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', until):
        raise ValueError('到期日期格式为 YYYY-MM-DD')
    expires = str(pd.Timestamp(until, tz='Asia/Shanghai') + timedelta(days=1)) if until else ''
    if expires and _expired({'expires': expires}, now):
        raise ValueError('到期日期已过')
    return dict(list_id=list_id, name=name or f'自选表 · {CONDITIONS[condition]} {value:g}',
                source=source, adjustment=adjustment, timeframe=timeframe, condition=condition,
                value=value, bars=bars, frequency=frequency, expires=expires)


def create_watchlist_alert(store, list_id, name, source, adjustment, timeframe,
                           condition, value, bars, frequency, until, now):
    options = _options(list_id, name, source, adjustment, timeframe, condition, value, bars, frequency, until, now)
    codes = store.watchlist_alert_members(list_id)
    if codes is None:
        raise ValueError('自选表不存在，请刷新后重试')
    rule = dict(id=uuid.uuid4().hex, **options, enabled=True,
                members={code: _member(now) for code in sorted(codes)}, events=[], waiting=None)
    store.save_watchlist_alert(rule['id'], rule, 0, list_snapshot=(list_id, codes))
    return rule['id']


def update_watchlist_alert(store, previous, *, now, **fields):
    """Edit only the selected rule; retain historical deliveries and the user's pause state."""
    options = _options(**fields, now=now)
    current = store.watchlist_alert(previous['id'])
    if current is None:
        raise ValueError('原提醒已删除，请刷新列表')
    if options['list_id'] != current['list_id']:
        raise ValueError('编辑时不能改变原名单，请使用复制')
    if any(current[key] != previous[key] for key in options):
        raise ValueError('规则已在另一窗口编辑，请刷新后重试')
    codes = store.watchlist_alert_members(current['list_id'])
    if codes is None:
        raise ValueError('原自选表已删除')
    if all(current[key] == value for key, value in options.items()):
        return current['id']
    calculation = ('source', 'adjustment', 'timeframe', 'condition', 'value', 'bars', 'frequency')
    reset = any(current[key] != options[key] for key in calculation) or _expired(current, now)
    # Editing the trigger starts a NEW monitoring interval, not a historical backfill.
    # A cosmetic edit preserves the per-symbol once/cursor state, even if the worker advanced during edit.
    members = {code: (_member(now) if reset else current['members'].get(code, _member(now))) for code in sorted(codes)}
    events = [{**event, 'timeframe': event.get('timeframe') or current['timeframe']} for event in current['events']]
    edited = {**current, **options, 'members': members, 'events': events,
              'waiting': None if reset else current.get('waiting')}
    store.save_watchlist_alert(current['id'], edited, current['revision'], list_snapshot=(current['list_id'], codes))
    return current['id']


def watchlist_minute_symbols(store, now):
    """Use the same live membership as evaluation; never ask Tencent for external symbols."""
    codes = set()
    for rule in store.watchlist_alerts():
        if rule['source'] != MINUTE_SOURCE or not rule['enabled'] or _expired(rule, now):
            continue
        for code in store.watchlist_alert_members(rule['list_id']) or ():
            if (re.fullmatch(r'(?:sh|sz|bj)\.\d{6}', code) and
                    not rule['members'].get(code, {}).get('triggered')):
                codes.add(code)
    return codes


def _expired(rule, now):
    if not rule['expires']:
        return False
    moment = pd.Timestamp(now)
    if moment.tzinfo is None:
        moment = moment.tz_localize('Asia/Shanghai')
    return moment >= pd.Timestamp(rule['expires'])


def manage_watchlist_alert(store, alert_id, action, now):
    if action not in ('pause', 'resume', 'delete'):
        raise ValueError('批量提醒操作无效')
    rule = store.watchlist_alert(alert_id)
    if rule is None:
        raise ValueError('批量提醒已删除，请刷新列表')
    if action == 'resume':
        if _expired(rule, now):
            raise ValueError('批量提醒已到期，可以新建规则')
        codes = store.watchlist_alert_members(rule['list_id'])
        if codes is None:
            raise ValueError('原自选表已删除')
        complete = bool(codes) and all(rule['members'].get(code, {}).get('triggered') for code in codes)
        rule['members'] = {
            code: {**rule['members'].get(code, _member(now)), 'active_after': str(now),
                   'triggered': False if complete else rule['members'].get(code, {}).get('triggered', False)}
            for code in sorted(codes)
        }
        rule.update(enabled=True, waiting=None)
        store.save_watchlist_alert(alert_id, rule, rule['revision'], list_snapshot=(rule['list_id'], codes))
    else:
        rule['enabled'] = False
        store.save_watchlist_alert(alert_id, None if action == 'delete' else rule, rule['revision'])


def evaluate_watchlist_alerts(store, load_frame, now):
    """Deliver only the events whose rule, membership and cursors committed."""
    @lru_cache(maxsize=32)
    def frame_for(code, source, adjustment, timeframe):
        signature = dict(code=code, source=source, adjustment=adjustment, timeframe=timeframe)
        return load_frame(store, identity(code, source, adjustment), signature, now)

    for rule in store.watchlist_alerts():
        if not rule['enabled'] or _expired(rule, now):
            continue
        codes = store.watchlist_alert_members(rule['list_id'])
        if codes is None:
            continue
        inputs = {key: rule[key] for key in ('id', 'name', 'source', 'adjustment', 'timeframe',
                                             'condition', 'value', 'bars', 'frequency', 'expires')}
        members, events, waiting = {}, [], 0
        for code in sorted(codes):
            previous = rule['members'].get(code)
            members[code] = previous if previous is not None else _member(now)
            if members[code]['triggered']:
                continue
            if rule['source'] == MINUTE_SOURCE and not re.fullmatch(r'(?:sh|sz|bj)\.\d{6}', code):
                waiting += 1
                continue
            try:
                frame = frame_for(code, rule['source'], rule['adjustment'], rule['timeframe'])
            except (OSError, TypeError, KeyError, ValueError):
                frame = None
            if frame is None or len(frame) < max(2, rule['bars'] + 1):
                waiting += 1
                continue
            alert = {**inputs, **members[code], 'code': code, 'target': 'price', 'ema_length': 20,
                     'enabled': True, 'events': []}
            updated, event = evaluate_alert(alert, frame, now=now)
            members[code] = {**members[code], 'cursor': updated['cursor'], 'triggered': not updated['enabled']}
            if event:
                events.append({**event, 'code': code, 'timeframe': rule['timeframe'], 'text': f"{rule['name']} · {code}"})

        if members != rule['members'] or events or waiting != rule.get('waiting'):
            updated = {**rule, 'members': members, 'waiting': waiting, 'events': [*rule['events'], *events][-100:]}
            try:
                store.save_watchlist_alert(rule['id'], updated, rule['revision'], list_snapshot=(rule['list_id'], codes))
            except ValueError:
                continue
            yield from events


def list_names(store):
    preferences = store.load_ui_preferences('watch_views')['data']
    return {'all': '全部关注', **{item['id']: item['name'] for item in preferences.get('lists', [])}}


def watchlist_alert_rows(store):
    names = list_names(store)
    for rule in store.watchlist_alerts():
        exists = rule['list_id'] in names
        fired = sum(member['triggered'] for member in rule['members'].values())
        count = len(rule['members'])
        complete = count and fired == count and rule['enabled']
        status = ('自选表已删除' if not exists else '手动暂停' if not rule['enabled'] else
                  f'已触发 {fired}/{count}' if complete else f'监测 {count} 只 · 已触发 {fired} 只')
        if exists and rule['enabled'] and rule.get('waiting'):
            status += f" · {rule['waiting']} 只等待同源行情"
        if rule['source'] == MINUTE_SOURCE:
            status += ' · 本机已收盘分钟缓存；独立监控运行时按队列刷新'
        yield None, {**rule, 'code': names.get(rule['list_id'], '已删除自选表'), 'status': status,
                     'enabled': bool(rule['enabled'] and exists and not complete), 'list_exists': exists}
