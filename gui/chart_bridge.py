"""JSON boundary between the local TradingView-style page and Aplus' Store."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import math
import re
import threading

import pandas as pd

from workbench.chart_workspace import (create_alert, drawing_alert_target, identity,
                                       refresh_document_drawing_alerts, validate_document)
from workbench.exchange_calendar import SCHEDULES
from workbench.chart_technical_studies import mainland_symbol
from workbench.workspace_layouts import DEFAULT_PERIOD_FAVORITES, load_period_favorites, save_period_favorite


PRELOAD_BARS = 500

_DRAWING_STYLE_TOOLS = frozenset('''fib fibExtension fibTimeZone fibTrendTime long short ray horizontal
    vertical trend rectangle up down arrow path xabcd abcd headShoulders channel text anchoredVwap
    fixedVolumeProfile anchoredVolumeProfile dateRange datePriceRange pitchfork schiffPitchfork
    modifiedSchiffPitchfork regressionTrend fibChannel fibFan gannFan gannBox'''.split())
_STYLE_FIELDS = {
    'color': 'color textColor backgroundColor middleColor targetColor stopColor fibSingleColor',
    'alpha': '''alpha strokeAlpha textAlpha middleAlpha backgroundAlpha targetAlpha stopAlpha regionAlpha
        fibTrendAlpha fibSingleAlpha fibBackgroundAlpha''',
    'width': 'width middleWidth fibTrendWidth fibHorizontalWidth',
    'font': 'fontSize fibFontSize',
    'dash': 'dash middleDash fibTrendDash fibHorizontalDash',
    'flag': '''fill textBold textItalic showMiddle fibTrendLine fibUseOneColor fibBackground fibShowPrices
        fibShowLevels fibText fibTimeLabels fibTimeBase fibTimeFill''',
    'horizontal': 'textAlign fibLabelHorizontal fibTextHorizontal',
    'vertical': 'textVertical fibLabelVertical fibTextVertical',
    'tip': 'startStyle endStyle',
    'format': 'fibLevelFormat',
    'levels': 'fibLevels channelLevels',
}
_STYLE_KINDS = {key: kind for kind, keys in _STYLE_FIELDS.items() for key in keys.split()}
_LEVEL_KINDS = dict(value='ratio', enabled='flag', color='color', width='width', dash='dash', alpha='alpha')
_STYLE_CHOICES = dict(dash=('solid', 'dashed', 'dotted'), horizontal=('left', 'center', 'right'),
                      vertical=('top', 'middle', 'bottom'), tip=('none', 'arrow'), format=('value', 'percent'))


def _valid_level_fields(fields):
    return isinstance(fields, dict) and bool(fields) and all(
        _valid_style_value(_LEVEL_KINDS.get(field), item) for field, item in fields.items())


def _valid_level_patch(patch):
    if not isinstance(patch, dict) or set(patch) != {'seed', 'rows'}:
        return False
    seed, rows = patch['seed'], patch['rows']
    return (isinstance(seed, list) and 1 <= len(seed) <= 24
            and all(_valid_level_fields(level) and 'value' in level for level in seed)
            and isinstance(rows, dict) and bool(rows)
            and rows.keys() <= {str(index) for index in range(len(seed))}
            and all(_valid_level_fields(fields) for fields in rows.values()))


def _valid_style_value(kind, value):
    if kind == 'color':
        return isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) is not None
    if kind == 'flag':
        return type(value) is bool
    if kind in _STYLE_CHOICES:
        return isinstance(value, str) and value in _STYLE_CHOICES[kind]
    if kind == 'levels':
        return isinstance(value, list) and bool(value) and all(_valid_level_patch(patch) for patch in value)
    if kind == 'width':
        return type(value) is int and 1 <= value <= 8
    if kind == 'font':
        return type(value) is int and 6 <= value <= 40
    if kind in ('alpha', 'ratio') and type(value) in (float, int):
        return 0 <= value <= 1 if kind == 'alpha' else abs(value) <= 1e100
    return False


def _checked_drawing_style_changes(changes):
    if not isinstance(changes, dict) or not changes.keys() <= _DRAWING_STYLE_TOOLS:
        raise ValueError('绘图样式的工具无效')
    for fields in changes.values():
        if not isinstance(fields, dict) or not all(
            _valid_style_value(_STYLE_KINDS.get(key), value) for key, value in fields.items()
        ):
            raise ValueError('绘图样式包含无效属性')
    return changes


def _edit_fields(document):
    """Only alert progression may be merged over an open editor's revision."""
    return deepcopy({key: value for key, value in document.items()
                     if key not in ("revision", "alerts")})


def _native(value):
    """Return JSON-safe values without leaking pandas/numpy implementation types."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item"):
        return _native(value.item())
    if isinstance(value, dict):
        return {str(key): _native(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native(item) for item in value]
    return str(value)


def _holding_levels(items):
    """Account levels in both price bases, so each axis can pick its own.

    The ledger stores the raw fill/stop prices. A forward-adjusted daily axis
    needs the same-day converted ``price``, while live minute bars are
    unadjusted and must keep the raw value: drawing a converted level on raw
    bars would place the cost line at the wrong height. Sending both keeps the
    daily behaviour untouched without ever rewriting the ledger.
    """
    result = []
    for item in items:
        row = _native(item)
        if not isinstance(row, dict):
            continue
        result.append({**row, "unadjusted": row.get("value")})
    return result


def _bars(frame):
    required = ("date", "open", "high", "low", "close", "volume")
    missing = [key for key in required if key not in frame]
    if missing:
        raise ValueError("图表行情缺少字段：" + "、".join(missing))
    columns = (*required, "volume_partial") if "volume_partial" in frame else required
    rows = []
    for row in frame.loc[:, columns].itertuples(index=False):
        candle = {
            "date": str(row.date), "open": float(row.open), "high": float(row.high),
            "low": float(row.low), "close": float(row.close), "volume": float(row.volume),
        }
        if getattr(row, "volume_partial", False):
            candle["volumePartial"] = True
        rows.append(candle)
    if not rows:
        raise ValueError("图表没有可显示的真实行情")
    return rows


def _alert_expiry(value):
    """datetime-local controls use the market timezone, never the host timezone."""
    if not value:
        return None
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise ValueError('提醒有效期无效')
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize('Asia/Shanghai')
    return stamp.isoformat()


def _resample(frame, rule):
    value = frame.loc[:, ("date", "open", "high", "low", "close", "volume")].copy()
    value.index = pd.to_datetime(value.pop("date"))
    value["volume"] = value["volume"].where(value["volume"].ge(0) & value["volume"].lt(float("inf")))
    grouped = value.resample(rule)
    output = grouped.agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"),
        close=("close", "last"),
    )
    output["volume"] = grouped.volume.sum(min_count=1)
    known = grouped.volume.count()
    output["volume_partial"] = known.gt(0) & known.lt(grouped.size())
    output = output.dropna(subset=["open", "high", "low", "close"]).reset_index()
    output["date"] = output["date"].dt.strftime("%Y-%m-%d")
    return output


HISTORY_PERIOD_RULES = {"weekly": "W-FRI", "monthly": "ME"}


def calendar_close_dates(rows, unit):
    if unit == 'daily':
        return {row['date']: row['date'] for row in rows}
    from workbench.chart_workspace import bar_close_time
    return {row['date']: str(bar_close_time(row['date'], unit).date()) for row in rows}


def _coordinate_dates(rows, timeframe):
    """Extend the time axis, never the price series, into verified sessions.

    Week/month labels are calendar periods. Daily labels require the published
    exchange calendar; unpublished years deliberately remain unavailable.
    """
    from workbench.exchange_calendar import is_trading_day
    if timeframe not in ('daily', 'weekly', 'monthly'):
        # Intraday bars occupy verified minutes only. The axis ends at the last
        # received bar instead of reserving future slots that never arrived.
        return []
    first, last = pd.Timestamp(rows[0]['date']), pd.Timestamp(rows[-1]['date'])
    if timeframe in ('weekly', 'monthly'):
        rule = 'W-FRI' if timeframe == 'weekly' else 'ME'
        return pd.date_range(first - pd.DateOffset(years=5), last + pd.DateOffset(years=5),
                             freq=rule).strftime('%Y-%m-%d').tolist()
    before, after = [], []
    for direction, output, edge in ((-1, before, first.date()), (1, after, last.date())):
        for offset in range(1, 367):
            day = edge + timedelta(days=offset * direction)
            opened = is_trading_day(day)
            if opened is None:
                break
            if opened:
                output.append(day.isoformat())
    return list(reversed(before)) + [row['date'] for row in rows] + after


def _bar_close_calendar(root, today):
    from workbench.exchange_calendar import is_trading_day
    from workbench.live_minutes import AFTERNOON_CLOSE, AFTERNOON_OPEN, MORNING_CLOSE, MORNING_OPEN

    try:
        calendar = json.loads((root / 'trading_calendar.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        calendar = None
    first = today.replace(day=1)
    last = today + timedelta(days=62)
    days = {}
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        status = is_trading_day(day, calendar)
        if status is not None:
            days[day.isoformat()] = status
    return {'days': days, 'sessions': [[MORNING_OPEN, MORNING_CLOSE],
                                       [AFTERNOON_OPEN, AFTERNOON_CLOSE]]}


def _nearest_index(dates, day):
    target = pd.Timestamp(day)
    return min(range(len(dates)), key=lambda index: abs(dates[index] - target))


def _front_point(point, dates, timeframe="daily"):
    index = _nearest_index(dates, point[0])
    rule = {"weekly": "W-FRI", "monthly": "M"}.get(timeframe)
    if rule:
        period = pd.Timestamp(point[0]).to_period(rule)
        index = next((i for i, date in enumerate(dates) if date.to_period(rule) == period), index)
    return {"index": index, "value": float(point[1]),
            "date": str(point[0])}


def drawing_to_frontend(obj, dates, timeframe="daily"):
    points = obj["points"]
    value = deepcopy(obj.get("web") or {})
    value.update(id=obj["id"], type=obj["kind"], color=obj.get("color", "#2962ff"),
                 width=int(obj.get("width", 2)), visible=bool(obj.get("visible", True)),
                 locked=bool(obj.get("locked", False)), text=obj.get("text", ""))
    kind = obj["kind"]
    if kind == "trend" and isinstance(value.get("regression"), dict):
        # Old readers know the canonical kind but must not draw a false static
        # trend line. This reader restores only the verified interactive tool.
        value["type"] = "regressionTrend"
        value["visible"] = value.get("regressionShown") is True
    if kind == "vertical" and value.get("crossLineVersion") == 1:
        value["type"] = "crossLine"
        value["visible"] = value.get("crossLineShown") is True
    if kind == "path":
        value["points"] = [_front_point(point, dates, timeframe) for point in points]
        value["a"], value["b"] = value["points"][0], value["points"][-1]
    elif kind in ("long", "short"):
        value["a"] = _front_point(points[0], dates, timeframe)
        value["b"] = _front_point([points[3][0], points[2][1]], dates, timeframe)
        value["stop"] = float(points[1][1])
    else:
        value["a"] = _front_point(points[0], dates, timeframe)
        if value["type"] == "crossLine":
            value["b"] = dict(value["a"])
        elif len(points) > 1:
            value["b"] = _front_point(points[1], dates, timeframe)
        if kind in ("channel", "pitchfork", "fibChannel") or (kind == "fib" and len(points) == 3):
            value["c"] = _front_point(points[2], dates, timeframe)
            if kind == "fib":
                value["fibExtension"] = True
    if kind == "fib" and "fibLevels" not in value:
        colors = value.get("color", "#4caf50")
        value["fibLevels"] = [
            {"value": float(level), "enabled": True, "color": colors}
            for level in obj.get("levels", [0, .5, 1])
        ]
    if kind == "trend" and type(value.get("priceNoteVersion")) is int and value["priceNoteVersion"] == 1:
        value["type"] = "priceNote"
        value["visible"] = value.get("priceNoteShown") is True
    created = obj.get("created_at")
    if created:
        value["createdAtDate"] = str(created)
        try:
            value["createdAtIndex"] = _front_point([created, 1], dates, timeframe)["index"]
        except (ValueError, TypeError):
            value["createdAtIndex"] = len(dates) - 1
    return value


def _store_point(point, rows):
    index = max(0, min(len(rows) - 1, int(round(float(point.get("index", 0))))))
    price = float(point.get("value"))
    if not math.isfinite(price) or price <= 0:
        raise ValueError("图形价格必须为有限正数")
    day = point.get("date") or rows[index]["date"]
    if pd.isna(pd.Timestamp(day)):
        raise ValueError("图形日期无效")
    return [str(day), price]


def drawing_from_frontend(value, rows):
    kind = str(value.get("type") or "")
    if kind == "priceNote":
        if not isinstance(value.get("text", ""), str) or len(value.get("text", "")) > 120 or not value.get("b"):
            raise ValueError("价格注释需要两个锚点及不超过 120 字的备注")
        stored = drawing_from_frontend({**value, "type": "trend", "visible": False}, rows)
        stored["web"] = _native({**value, "priceNoteVersion": 1, "priceNoteShown": bool(value.get("visible", True))})
        return stored
    a = _store_point(value.get("a") or {}, rows)
    b = _store_point(value.get("b") or value.get("a") or {}, rows)
    if kind == "path":
        points = [_store_point(point, rows) for point in value.get("points") or []]
    elif kind in ("long", "short"):
        stop = float(value.get("stop"))
        edge_date = b[0]
        points = [a, [a[0], stop], [edge_date, b[1]], [edge_date, a[1]]]
    elif kind == "pitchfork":
        if not value.get("c"):
            raise ValueError("分叉线需要三个锚点")
        points = [a, b, _store_point(value["c"], rows)]
    elif kind == "fibChannel":
        if not value.get("c"):
            raise ValueError("Fib 通道需要三个锚点")
        points = [a, b, _store_point(value["c"], rows)]
    elif kind == "channel":
        offset = max(.000001, abs(b[1] - a[1]) * .34)
        third = _store_point(value["c"], rows) if value.get("c") else [a[0], a[1] + offset]
        points = [a, b, third]
    elif kind == "fib" and value.get("fibExtension") is True:
        if not value.get("c"):
            raise ValueError("趋势型斐波那契扩展需要第三个锚点")
        points = [a, b, _store_point(value["c"], rows)]
    elif kind in ("ray", "horizontal", "vertical", "crossLine", "up", "down", "text", "anchoredVwap", "anchoredVolumeProfile"):
        points = [a]
    else:
        points = [a, b]
    created_index = max(0, min(len(rows) - 1, int(value.get("createdAtIndex", len(rows) - 1))))
    levels = [float(item["value"]) for item in value.get("fibLevels", []) if item.get("enabled")]
    stored_kind = {"regressionTrend": "trend", "crossLine": "vertical"}.get(kind, kind)
    stored_web = {**value, "crossLineVersion": 1, "crossLineShown": bool(value.get("visible", True))} if kind == "crossLine" else value
    if kind == "regressionTrend":
        stored_web = {**value, "regressionShown": bool(value.get("visible", True))}
    return {
        "id": str(value.get("id") or ""), "kind": stored_kind, "points": points,
        "created_at": str(value.get("createdAtDate") or rows[created_index]["date"]),
        "color": str(value.get("color") or "#2962ff"),
        "text": str(value.get("text") or ""), "visible": False if kind in ("regressionTrend", "crossLine") else bool(value.get("visible", True)),
        "locked": bool(value.get("locked", False)), "width": int(value.get("width", 2)),
        "levels": levels or [0, .5, 1], "risk_budget": float(value.get("risk_budget", 1000)),
        "web": _native(stored_web),
    }


def chart_visibility_scope(workspace):
    return ('pane:' + workspace['layout'] + ':' + workspace['pane']) if workspace else 'detached'


def _restore_strategy_visibility(store, boot):
    visible = store.chart_strategy_visibility(chart_visibility_scope(boot.get('workspace')))
    boot['hasStrategyVisibilityPreference'] = type(visible) is bool
    if boot['hasStrategyVisibilityPreference']:
        boot['state']['indicators']['strategy_visible'] = visible


def workspace_boot(store, context):
    # Evidence keeps the detector's original frame. Only the price series
    # uses the longer, already cutoff-filtered snapshot.
    frame = context["frame"]
    if context.get("display_frame") is not None:
        frame = context["display_frame"]
        if context.get("embedded") and context.get("context_kind") == "candidate":
            frame = frame.tail(PRELOAD_BARS)
    frame = frame.reset_index(drop=True)
    record = context.get("record") or {}
    timeframe = str(context.get("timeframe") or "daily")
    deep_frame = None
    # Price-only chart series. Do not enlarge the detector frame, daily
    # display or daily history paging. For an observation, stop at its
    # exact existing final bar even if a newer prefix/cache is available.
    cutoff = str(frame.date.iloc[-1])[:10] if len(frame) else None
    if (timeframe in HISTORY_PERIOD_RULES or timeframe == "daily") and not context.get("external_series") and cutoff:
        from workbench.weekly_chart_history import extended_daily
        deep_frame = extended_daily(store, record, cutoff)
        if deep_frame is not None and deep_frame.empty:
            deep_frame = None
    if deep_frame is not None and timeframe in HISTORY_PERIOD_RULES:
        frame = _resample(deep_frame, HISTORY_PERIOD_RULES[timeframe])
        frame = frame.loc[frame.date <= cutoff]
    rows = _bars(frame)
    source = str(record.get("source") or "unknown")
    adjustment = str(record.get("adjustment") or "unknown")
    key = identity(str(context["code"]), source, adjustment)
    document = store.chart_document(key)
    workspace = context.get('workspace')
    from workbench.workspace_layouts import drawing_visible
    visible = [obj for obj in document['drawings'] if drawing_visible(obj, workspace)]
    dates = [pd.Timestamp(row["date"]) for row in rows]
    settings = document["settings"]
    pane_key = workspace['layout'] + ':' + workspace['pane'] if workspace else None
    saved = (settings.get('pane_states') or {}).get(pane_key, {}) if workspace else settings.get("web_state") or {}
    timeframe = str(context.get("timeframe") or "daily")
    state = {
        "objects": [drawing_to_frontend(obj, dates, timeframe) for obj in visible],
        "toolbar": deepcopy(saved.get("toolbar") or {}),
        "view": deepcopy(saved.get("view") or {}),
        "indicators": deepcopy(saved.get("indicators") or {}),
        "templates": deepcopy(saved.get("templates") or {}),
        "replayMarks": deepcopy(saved.get("replayMarks") or []),
        "replayDate": saved.get("replayDate"),
        "timeframe": saved.get("timeframe") or context.get("display_timeframe") or context.get("timeframe") or "daily",
    }
    payload = _native(context.get("payload") or {})
    context_kind = str(context.get("context_kind") or "candidate")
    title = {"candidate": "策略匹配", "watch": "自选标的",
             "holding": "当前持仓", "closed": "已清仓"}.get(context_kind, "图表分析")
    if context_kind == 'pinned':
        title = '布局绑定行情快照（固定）'
    if context.get('strategy_type') == 'WDP-R1':
        title = 'WDP 实验 · 谷后再上试 · 仅人工复核'
    elif context_kind == 'shape':
        match = context.get('shape') or {}
        title = f"形态研究 · {match.get('label','')} · 相似 {match.get('score',100):.1f} · {match.get('start','')}—{match.get('end','')}"
    latest = rows[-1]
    history_start = record.get("start")
    snapshot_history = (
        {"dataset": record["id"], "start": history_start}
        if context.get("embedded") and context.get("context_kind") == "candidate"
        and timeframe in ("daily", "weekly", "monthly")
        and record.get("id")
        and history_start and history_start < rows[0]["date"] else None
    )
    from workbench.prices import tick_size
    from workbench.regression_channel import dataset_tag
    external_series = context.get("external_series")
    try:
        price_step = (context.get("price_step") if external_series else
                      tick_size(str(context['code']), latest['close'], instrument_type=context.get('instrument_type')))
    except ValueError:
        price_step = None  # Unknown instruments cannot borrow a stock tick.
    series = dict(external_series) if external_series else {timeframe: rows}
    if deep_frame is not None:
        for unit, rule in HISTORY_PERIOD_RULES.items():
            if unit != timeframe:
                series[unit] = _bars(_resample(deep_frame, rule))
    elif timeframe == "daily" and not external_series:
        for unit, rule in HISTORY_PERIOD_RULES.items():
            aggregated = _bars(_resample(frame, rule))
            # With an earlier snapshot prefix, the first bucket could be
            # incomplete. Let the page reader return that bucket in full.
            series[unit] = aggregated[1:] if snapshot_history and len(aggregated) > 1 else aggregated
    if snapshot_history:
        snapshot_history["initial"] = {unit: data[0]["date"] for unit, data in series.items()}
    # Live intraday bars are transport, not Store history. They are offered as
    # separate units so a failed refresh can never be mistaken for daily prices.
    # Unit names stay in the ``m<n>`` shape the page already treats as intraday.
    minute_frame = context.get("minute_series")
    if minute_frame is not None and len(minute_frame):
        from workbench.live_minutes import chart_minute_series
        series.update(chart_minute_series(minute_frame, context.get("hour_series")))
    minute_history = {}
    for unit, data in series.items():
        if context.get("embedded") and unit.startswith("m") and unit != "monthly" and len(data) > PRELOAD_BARS:
            minute_history[unit] = data
            series[unit] = data[-PRELOAD_BARS:]
    from .chart_evidence import strategy_evidence
    vectors = strategy_evidence(context)
    intraday = ("m1", "m5", "m15", "m30", "m60")
    close_dates = {}
    for unit, data in series.items():
        if external_series:
            close_dates[unit] = {row['date']: row.get('closeDate', row['date']) for row in data}
        elif unit in intraday:
            # Tencent labels each bar with its own closing minute, so the
            # watermark is the bar's timestamp; adding the legacy five minutes
            # would misdate it. This holds for the 60-minute and half-day units
            # too, which the page builds from the same closing-labelled transport.
            close_dates[unit] = {row['date']: row['date'] for row in data}
        else:
            close_dates[unit] = calendar_close_dates(data, unit)
    # Each candidate/watch/position selection starts in its base daily/weekly
    # view, even if an older saved view for that symbol was a minute chart.
    base_start = timeframe if context.get('context_kind') in ('candidate', 'watch', 'holding', 'closed', 'shape', 'pinned') else ''
    start_timeframe = str(context.get('display_timeframe') or base_start)
    if start_timeframe not in series:
        start_timeframe = ''
    live = None
    if "m5" in series:
        live = {"interval": int(context.get("minute_interval") or 8),
                "source": str(context.get("minute_source") or "腾讯分钟行情"),
                "note": "盘中实时读取；不写入正式行情、不参与策略和账本。"}
        if external_series:
            live.update(adjustment=adjustment, stale=True)
    from workbench.holding_quotes import china_now
    from workbench.minute_chart_calendar import calendar_evidence
    from workbench.custom_minute_view import available as custom_view_available
    from workbench.live_minutes import CUSTOM_MINUTE_WINDOWS
    code = str(context['code'])
    minute_calendar = (deepcopy(calendar_evidence()) if not external_series and code.startswith(('sh.', 'sz.'))
                       and context_kind in ('candidate','watch','holding','closed') else None)
    bar_clock = (_bar_close_calendar(store.root, china_now().date())
                 if not external_series and context_kind in ('candidate', 'watch', 'holding') else None)
    boot = {
        "regressionRecord": dataset_tag(record),
        "production": True, "identity": key, "revision": int(document["revision"]),
        "favoritePeriods": _current_period_favorites(store),
        "bars": rows, "drawings": state["objects"], "state": state,
        "settings": _native(settings), "alerts": _native(document["alerts"]),
        "editBaseline": _native(_edit_fields(document)),
        "symbol": str(context["code"]), "displaySymbol": str(context["code"]).split(".")[-1],
        "studyCalendar": SCHEDULES if not external_series and mainland_symbol(context["code"]) else None,
        "name": str(context.get("name") or context["code"]), "source": source,
        "adjustment": adjustment, "timeframe": timeframe, "series": series,
        "basisDataset": record.get('id') if timeframe == 'daily' and adjustment == '前复权' else None,
        "displayTimeframe": str(context.get('display_timeframe') or timeframe),
        "startTimeframe": start_timeframe, "live": live,
        "snapshotHistory": snapshot_history,
        "minuteHistory": minute_history,
        "seriesCloseDates": close_dates,
        "barClock": bar_clock,
        "minuteCalendar": minute_calendar,
        "customMinuteView": (list(CUSTOM_MINUTE_WINDOWS) if
                             custom_view_available(code, bool(external_series), context_kind) else []),
        "axisDates": {} if external_series else {unit: _coordinate_dates(data, unit) for unit, data in series.items()},
        "externalMarket": bool(external_series),
        "contextKind": context_kind, "contextTitle": title,
        "strategyType": str(context.get("strategy_type") or ""), "evidence": payload,
        "strategyEvidence": _native(vectors),
        "workspace": deepcopy(workspace),
        "holdingLevels": _holding_levels(context.get("holding_levels") or ()),
        "tradeEvents": _native(context.get("replay_events") or ()),
        "latest": latest,
        "priceStep": price_step,
        "quoteCurrency": context.get("quote_currency"),
        "marketLabel": context.get("market_label"),
    }
    from workbench.chart_replay_practice import provenance
    boot["paperDataset"] = provenance(record, boot["symbol"], timeframe, boot["externalMarket"])
    boot['drawingStyles'] = store.load_ui_preferences('chart_drawing_styles')['data']
    _restore_strategy_visibility(store, boot)
    return boot


def _current_period_favorites(store, fallback=DEFAULT_PERIOD_FAVORITES):
    try:
        return load_period_favorites(store)
    except (AttributeError, ValueError, OSError):
        return list(fallback)


def refresh_workspace_boot(store, boot):
    """Read the document after the previous chart's flush, not at selection time."""
    value = deepcopy(boot)
    # The global toolbar can change after this symbol's view was prepared.
    value['favoritePeriods'] = _current_period_favorites(
        store, value.get('favoritePeriods', DEFAULT_PERIOD_FAVORITES))
    document = store.chart_document(value['identity'])
    dates = [pd.Timestamp(row['date']) for row in value['bars']]
    from workbench.workspace_layouts import drawing_visible
    value['drawings'] = [drawing_to_frontend(obj, dates, value['timeframe']) for obj in document['drawings']
                         if drawing_visible(obj, value.get('workspace'))]
    workspace = value.get('workspace')
    pane_key = workspace['layout'] + ':' + workspace['pane'] if workspace else None
    saved = (document['settings'].get('pane_states') or {}).get(pane_key, {}) if workspace else document['settings'].get('web_state') or {}
    value.update(revision=document['revision'], settings=_native(document['settings']),
                 alerts=_native(document['alerts']), editBaseline=_native(_edit_fields(document)))
    value['state'] = dict(objects=value['drawings'], toolbar=deepcopy(saved.get('toolbar') or {}),
        view=deepcopy(saved.get('view') or {}), timeframe=saved.get('timeframe') or value.get('displayTimeframe') or value['timeframe'],
        indicators=deepcopy(saved.get('indicators') or {}))
    value['state']['templates'] = deepcopy(saved.get('templates') or {})
    value['state']['replayDate'] = saved.get('replayDate')
    value['state']['replayMarks'] = deepcopy(saved.get('replayMarks') or [])
    value['drawingStyles'] = store.load_ui_preferences('chart_drawing_styles')['data']
    _restore_strategy_visibility(store, value)
    return value


class ChartBridge:
    """The exposed surface is intentionally small and never writes trade books."""

    def __init__(self, store, boot, *, clock=None):
        self.store = store
        self.boot = boot
        self.identity = boot["identity"]
        self.rows = boot["bars"]
        self.revision = int(boot["revision"])
        self._close_window = None
        self._cancel_close = None
        self._clock = clock or (lambda: datetime.now(timezone.utc).isoformat())
        self._baseline = deepcopy(boot.get("editBaseline"))
        self._write_lock = threading.RLock()

    def bootstrap(self):
        return deepcopy(self.boot)

    def fit_regression_channel(self, request, session_token=None):
        from workbench.regression_channel import evaluate
        try:
            return {'ok': True, 'fit': evaluate(self.store, self.boot, request)}
        except (ValueError, TypeError, OSError, KeyError) as exc:
            return {'ok': False, 'message': str(exc)}

    def read_chart_period_favorites(self):
        return load_period_favorites(self.store)

    def read_drawing_styles(self, session_token=None):
        return self.store.load_ui_preferences('chart_drawing_styles')['data']

    def read_indicator_templates(self):
        from workbench.indicator_templates import read_indicator_templates
        return read_indicator_templates(self.store)

    def change_indicator_template(self, name, settings, revision):
        from workbench.indicator_templates import change_indicator_template
        return change_indicator_template(self.store, name, settings, revision)

    def set_chart_period_favorite(self, period, favorite):
        return save_period_favorite(self.store, period, favorite)

    def read_custom_minute_view(self, minutes, day=None):
        from workbench.custom_minute_view import available, read_custom_minutes
        code = self.boot['symbol']
        if not available(code, self.boot.get('externalMarket'), self.boot.get('contextKind')):
            raise ValueError('当前图表没有沪深股票一分钟查看权限')
        moment = self._clock()
        moment = datetime.fromisoformat(moment) if isinstance(moment, str) else moment
        return read_custom_minutes(self.store, code, minutes, day, moment)

    def read_alerts(self):
        """Observe monitor progress without advancing this editor's CAS baseline."""
        with self._write_lock:
            document = self.store.chart_document(self.identity)
            return {'alerts': _native(document['alerts'])}

    def save_state(self, state, expected_revision=None):
        # Legacy documents can seed the display until the scope has a preference.
        # After that, symbol documents carry only their own indicator settings.
        drawing_styles = _checked_drawing_style_changes(state.get('drawingStyleChanges', {}))
        state = {key: value for key, value in state.items() if key != 'drawingStyleChanges'}
        indicators = dict(state.get('indicators') or {})
        visible = indicators.pop('strategy_visible', None)
        if type(visible) is not bool:
            return self._save_chart_state(state, expected_revision, drawing_styles=drawing_styles)
        with self._write_lock:
            current = self.boot['state']['indicators'].get('strategy_visible') is not False
            changed = visible != current
            preference = None
            if changed or not self.boot.get('hasStrategyVisibilityPreference'):
                preference = (chart_visibility_scope(self.boot.get('workspace')), visible, changed)
            result = self._save_chart_state({**state, 'indicators': indicators}, expected_revision, preference,
                                            drawing_styles=drawing_styles)
            self.boot['state']['indicators']['strategy_visible'] = visible
            self.boot['hasStrategyVisibilityPreference'] = True
            return result

    def _save_chart_state(self, state, expected_revision, strategy_visibility=None, *, drawing_styles=None):
        rows = (self.boot.get("series") or {}).get(str(state.get("timeframe"))) or self.rows
        drawings = [drawing_from_frontend(item, rows) for item in (state.get("objects") or [])]

        if self.boot.get('workspace'):
            return self._save_workspace_state(state, drawings, expected_revision, strategy_visibility, drawing_styles)

        from workbench.workspace_layouts import drawing_visible
        if any(not drawing_visible(drawing, None) for drawing in drawings):
            raise ValueError('独立图表不能写入布局私有图形')

        def edit(document):
            # Detached holding/closed charts edit global analysis only. Hidden
            # pane/layout drawings must survive ordinary saves in those views.
            document["drawings"] = drawings + [drawing for drawing in document['drawings']
                                               if not drawing_visible(drawing, None)]
            document["settings"]["web_state"] = {
                "toolbar": _native(state.get("toolbar") or {}),
                "view": _native(state.get("view") or {}),
                "timeframe": str(state.get("timeframe") or self.boot["timeframe"]),
                "indicators": _native(state.get('indicators') or {}),
                "templates": _native(state.get('templates') or {}),
                "replayDate": _native(state.get('replayDate')),
            }
            for key in ('ema', 'ema_length', 'ema_source', 'ema_offset', 'ema_color',
                        'bar_count', 'count_interval', 'count_color', 'count_size', 'magnet'):
                if key in (state.get('indicators') or {}):
                    document['settings'][key] = state['indicators'][key]
        return self._commit(edit, expected_revision, strategy_visibility=strategy_visibility, drawing_styles=drawing_styles)

    def _save_workspace_state(self, state, drawings, expected_revision, strategy_visibility, drawing_styles):
        from workbench.workspace_layouts import merge_drawings
        with self._write_lock:
            if expected_revision is not None and int(expected_revision) != self.revision:
                raise ValueError('本图保存版本已变化；修改仍保留')
            baseline = deepcopy(self._baseline or {})
            for _ in range(3):
                current = self.store.chart_document(self.identity)
                updated = deepcopy(current)
                updated['drawings'] = merge_drawings(baseline.get('drawings', []), current['drawings'],
                    drawings, self.boot['workspace'])
                refresh_document_drawing_alerts(updated, self._clock())
                # Each pane owns its viewport/settings; alerts remain the shared
                # identity's real monitor state and are never copied by sync.
                pane_key = self.boot['workspace']['layout'] + ':' + self.boot['workspace']['pane']
                pane = _native({key:value for key,value in state.items() if key != 'objects'})
                current_pane = current['settings'].get('pane_states', {}).get(pane_key, {})
                remote_marks = current_pane.get('replayMarks', [])
                if 'replayMarks' not in pane:
                    # Older clients / unrelated partial saves must not erase named positions.
                    if remote_marks:
                        pane['replayMarks'] = deepcopy(remote_marks)
                else:
                    incoming = pane['replayMarks']
                    if not isinstance(incoming, list) or len(incoming) > 30 or any(
                        not isinstance(m, dict) or set(m) != {'name','unit','clock'} or
                        not all(isinstance(m[k], str) for k in ('name','unit','clock')) or
                        not 1 <= len(m['name'].strip()) <= 40 or not 1 <= len(m['unit']) <= 12 or
                        not 10 <= len(m['clock']) <= 35 for m in incoming
                    ):
                        raise ValueError('回放书签格式无效；原记录未改')
                    base_marks = baseline.get('settings', {}).get('pane_states', {}).get(pane_key, {}).get('replayMarks', [])
                    if remote_marks != base_marks and remote_marks != incoming:
                        raise ValueError('回放书签已在另一窗口更改，请重开图格后继续')
                updated['settings'].setdefault('pane_states', {})[pane_key] = pane
                updated = validate_document(updated)
                try:
                    revision = self._save_document(updated, current['revision'], strategy_visibility, drawing_styles)
                except ValueError:
                    continue
                self.revision = revision
                self.boot['revision'] = revision
                self._baseline = _edit_fields(updated)
                return {'ok': True, 'revision': revision, 'alerts': _native(updated['alerts'])}
            raise ValueError('图表正在其他窗口保存，请重试；本图修改仍保留')

    def _save_document(self, document, revision, strategy_visibility, drawing_styles):
        options = {'strategy_visibility': strategy_visibility} if strategy_visibility is not None else {}
        if drawing_styles:
            options['drawing_styles'] = drawing_styles
        return self.store.save_chart_document(self.identity, document, revision, **options)

    def _commit(self, edit, expected_revision=None, *, strategy_visibility=None, drawing_styles=None):
        """Rebase alert-only writes, retaining Store's atomic revision check."""
        conflict = "另一图表窗口已保存修改，请重新打开后继续；本窗口修改仍保留"
        with self._write_lock:
            expected = self.revision if expected_revision is None else int(expected_revision)
            if expected != self.revision:
                raise ValueError(conflict)
            for _ in range(3):
                current = self.store.chart_document(self.identity)
                revision = int(current["revision"])
                if revision != expected and (
                    self._baseline is None or _edit_fields(current) != self._baseline
                ):
                    raise ValueError(conflict)
                document = deepcopy(current)
                edit(document)
                refresh_document_drawing_alerts(document, self._clock())
                document = validate_document(document)
                try:
                    saved = self._save_document(document, revision, strategy_visibility, drawing_styles)
                except ValueError:
                    # A monitor can advance again between read and CAS. A different
                    # editor is rejected on the next comparison, never overwritten.
                    if self.store.chart_document(self.identity)["revision"] == revision:
                        raise
                    continue
                self.revision = int(saved)
                self._baseline = _edit_fields(document)
                self.boot["revision"] = self.revision
                return {"ok": True, "revision": self.revision,
                        "alerts": _native(document["alerts"])}
            raise ValueError("提醒状态持续更新，请稍后重试保存；本窗口修改仍保留")

    def read_estimated_footprint(self, request, session_token=None):
        from .estimated_footprint import project
        from workbench.live_minutes import cached_tencent_period
        with self._write_lock:
            return project(self.boot, request, self._clock(),
                           lambda unit: cached_tencent_period(self.store, self.boot['symbol'], unit))

    def read_public_footprint(self, reload, unit, cutoff=None, ticks=1, ratio=300, stacks=0, session_token=None):
        from time import monotonic
        from workbench.public_trade_footprint import CODE, SOURCE, load_window, project
        if not self.boot.get('externalMarket') or self.boot.get('symbol') != CODE or self.boot.get('source') != 'Binance':
            raise ValueError('仅 Binance BTC/USDT 现货图支持此公共逐笔来源')
        if type(reload) is not bool or (reload and cutoff is not None):
            raise ValueError('盲回放不能读取新的实时逐笔；只能裁切已读窗口')
        if reload:
            with self._write_lock:
                if getattr(self, '_public_busy', False) or monotonic() < getattr(self, '_public_next', 0):
                    raise ValueError('正在读取或请求间隔不足；请在 15 秒后重试')
                self._public_next = monotonic() + 15
                self._public_busy = True
            try:
                window = load_window()
                with self._write_lock:
                    self._public_window = window
            finally:
                with self._write_lock:
                    self._public_busy = False
        with self._write_lock:
            window = getattr(self, '_public_window', None)
        if window is None:
            return {'state': 'unread', 'source': SOURCE, 'symbol': CODE, 'count': 0, 'bars': [], 'levels': []}
        return project(window, unit, cutoff, ticks, ratio, stacks)

    def read_older_minutes(self, unit, before, session_token=None):
        from workbench.live_minutes import cached_tencent_period
        from .chart_embed import HISTORY_PAGE
        if self.boot.get('externalMarket') or self.boot.get('contextKind') not in ('candidate', 'watch', 'holding'):
            return {'rows': []}
        if not isinstance(before, str) or len(before) != 16:
            raise ValueError('分钟分页时间无效')
        rows = cached_tencent_period(self.store, self.boot['symbol'], unit, before=before)
        return {'rows': rows[-HISTORY_PAGE:]}

    def create_price_alert(self, value, condition="cross_up", name="", target="price",
                           timeframe=None, ema_length=20, frequency='bar_close', expires=None,
                           upper=None, lower=None, bars=1, *, drawing_id=None, drawing_levels=None,
                           study=None):
        timeframe = str(timeframe or self.boot["timeframe"])
        minute = (timeframe in ('1m', '5m', '15m', '30m', '1h')
                  and not self.boot.get('externalMarket')
                  and self.boot.get('contextKind') in ('candidate', 'watch', 'holding'))
        rows = (self.boot.get("series") or {}).get(timeframe)
        if not rows and not minute:
            raise ValueError("当前入口没有该周期的真实行情，无法创建提醒")
        moment = self._clock()
        from .chart_alerts import load_alert_frame
        source = '腾讯分钟行情' if minute else self.boot['source']
        adjustment = '不复权' if minute else self.boot['adjustment']
        frame = load_alert_frame(self.store, self.identity, dict(
            code=self.boot['symbol'], source=source,
            adjustment=adjustment, timeframe=timeframe), moment)
        if frame is None:
            if minute:
                raise ValueError('当前未缓存该周期的真实行情，请打开分钟图并更新行情')
            raise ValueError('没有同来源、同复权的正式行情，请更新行情后创建提醒')
        if frame.empty:
            raise ValueError("该周期尚无已完成 K 线，暂不能创建收盘提醒")
        from workbench.workspace_layouts import drawing_visible
        alert = None
        def append(document):
            nonlocal alert
            threshold, geometry = value, None
            if drawing_id:
                drawings = [drawing for drawing in document['drawings']
                            if drawing_visible(drawing, self.boot.get('workspace'))]
                threshold, geometry = drawing_alert_target(
                    drawings, drawing_id, adjustment, default_adjustment=self.boot['adjustment'],
                    condition=condition, slots=drawing_levels)
                settings = document['settings']
                workspace = self.boot.get('workspace')
                if workspace:
                    pane_key = workspace['layout'] + ':' + workspace['pane']
                    view = settings.get('pane_states', {}).get(pane_key, {})
                else:
                    view = settings.get('web_state', {})
                if (geometry and geometry['kind'] in ('trend', 'channel')
                        and view.get('indicators', {}).get('price_scale') == 'log'):
                    raise ValueError('趋势线和通道提醒按线性价格计算，请切换至线性价格轴后创建')
            alert = create_alert(
                name=name, code=self.boot["symbol"], source=source, adjustment=adjustment,
                timeframe=timeframe, target=target, condition=condition, value=float(threshold), frame=frame,
                active_after=moment, ema_length=int(ema_length), frequency=frequency,
                expires=_alert_expiry(expires), upper=upper, lower=lower, bars=bars,
                drawing_id=drawing_id, drawing_geometry=geometry, drawing_levels=drawing_levels, study=study,
            )
            document['alerts'].append(alert)
        result = self._commit(append)
        return {**result, "alert": _native(alert)}

    def create_study_alert(self, study, timeframe, condition, value, name, frequency, expires):
        from workbench.chart_technical_studies import technical_alert_study
        snapshot = technical_alert_study(study)
        periods = {'m1':'1m', 'm5':'5m', 'm15':'15m', 'm30':'30m', 'm60':'1h',
                   'daily':'daily', 'weekly':'weekly', 'monthly':'monthly'}
        unit = study['settings'].get('timeframe', 'chart')
        if (self.boot.get('externalMarket') or timeframe not in periods.values()
                or (unit != 'chart' and periods.get(unit) != timeframe)):
            raise ValueError('当前行情无法创建该计算周期的指标提醒')
        return self.create_price_alert(value, condition, str(name or '').strip() or f"{self.boot['symbol']} 指标提醒",
                                       target='technical', timeframe=timeframe,
                                       frequency=frequency, expires=expires, study=snapshot)

    def create_drawing_alert(self, drawing_id, timeframe, condition, name, frequency, expires,
                             session_token=None, drawing_levels=None):
        if not isinstance(drawing_id, str) or not drawing_id:
            raise ValueError('请选择需要跟随的绘图')
        return self.create_price_alert(None, condition, name, timeframe=timeframe,
                                       frequency=frequency, expires=expires, drawing_id=drawing_id,
                                       drawing_levels=drawing_levels)

    def preview_drawing_price_basis(self, drawing_id, unit, session_token=None):
        from workbench.drawing_price_basis import copy_to_price_basis
        from workbench.workspace_layouts import drawing_visible

        if self.boot.get('externalMarket') or unit not in (
                'm1', 'm5', 'm15', 'm30', 'm60', 'daily', 'weekly', 'monthly'):
            raise ValueError('该图表暂不支持复权换算')
        values = self.store.chart_document(self.identity)['drawings']
        drawing = next((obj for obj in values if obj['id'] == drawing_id
                        and drawing_visible(obj, self.boot.get('workspace'))), None)
        if drawing is None:
            raise ValueError('未找到已保存的绘图')
        intraday = unit.startswith('m') and unit != 'monthly'
        if intraday and (self.boot.get('live') or {}).get('adjustment') != '不复权':
            raise ValueError('当前分钟图没有已确认的不复权行情')
        target = '不复权' if intraday else self.boot['adjustment']
        rows = self.boot['series'].get(unit) or self.boot['bars']
        copied = copy_to_price_basis(self.store, drawing, code=self.boot['symbol'],
            source=self.boot['source'], target=target, adjusted_snapshot=self.boot.get('basisDataset'),
            created_at=rows[-1]['date'])
        return drawing_to_frontend(copied, [pd.Timestamp(row['date']) for row in rows], unit)

    def update_alert(self, alert_id, changes):
        """Edit without replaying historical closes or losing monitor writes."""
        allowed = {'name', 'condition', 'target', 'value', 'ema_length',
                   'frequency', 'expires', 'enabled', 'timeframe', 'upper', 'lower', 'bars',
                   'drawing_levels'}
        if not isinstance(changes, dict) or set(changes) - allowed:
            raise ValueError('提醒设置包含未知字段')
        patch = deepcopy(changes)
        if 'enabled' in patch and not isinstance(patch['enabled'], bool):
            raise ValueError('提醒启用状态无效')
        if 'expires' in patch:
            patch['expires'] = _alert_expiry(patch['expires'])

        def edit(document):
            current = next((item for item in document['alerts'] if item['id'] == alert_id), None)
            if current is None:
                raise ValueError('提醒已不存在，请重新打开对象树')
            semantic = {'condition', 'target', 'value', 'ema_length', 'timeframe',
                        'upper', 'lower', 'bars', 'drawing_levels'}
            reseed = any(key in patch and patch[key] != current.get(key) for key in semantic)
            reseed |= patch.get('enabled') is True and not current.get('enabled', True)
            candidate = {**current, **patch}
            if 'technical' in (current['target'], candidate['target']) and any(
                    candidate[key] != current[key] for key in ('target', 'timeframe')):
                raise ValueError('变更指标或计算周期需要创建新提醒')
            if current.get('drawing_id'):
                if any(candidate[key] != current[key] for key in ('timeframe','target','value')):
                    raise ValueError('请移动绘图调整触发价，或在其他周期创建新提醒')
                if reseed:
                    threshold, geometry = drawing_alert_target(
                        document['drawings'], current['drawing_id'], current['adjustment'],
                        default_adjustment=self.boot['adjustment'], condition=candidate['condition'],
                        slots=candidate.get('drawing_levels'))
                    if (geometry or {}).get('kind') != (current.get('drawing_geometry') or {}).get('kind'):
                        raise ValueError('关联绘图类型已变更，请重新创建提醒')
                    candidate['value'] = threshold
                    if geometry is not None:
                        candidate['drawing_geometry'] = geometry
            if 'timeframe' in patch and patch['timeframe'] != current['timeframe']:
                if patch['timeframe'] in ('1m', '5m', '15m', '30m', '1h'):
                    candidate.update(source='腾讯分钟行情', adjustment='不复权')
                elif patch['timeframe'] in ('daily', 'weekly', 'monthly'):
                    candidate.update(source=self.boot['source'], adjustment=self.boot['adjustment'])
            channel = candidate['condition'] in (
                'enter_channel', 'exit_channel', 'inside_channel', 'outside_channel')
            movement = candidate['condition'] in ('rise', 'fall', 'rise_pct', 'fall_pct')
            if not channel or candidate.get('drawing_geometry'):
                candidate.pop('upper', None)
                candidate.pop('lower', None)
            if not movement:
                candidate.pop('bars', None)
            validate_document({**document, 'alerts': [candidate]})
            if reseed:
                from .chart_alerts import load_alert_frame
                moment = self._clock()
                frame = load_alert_frame(self.store, self.identity, candidate, moment)
                if frame is None or frame.empty:
                    raise ValueError('没有同来源、同复权的已收盘行情，无法更新提醒条件')
                seeded = create_alert(name=candidate['name'], code=candidate['code'],
                    source=candidate['source'], adjustment=candidate['adjustment'],
                    timeframe=candidate['timeframe'], target=candidate['target'],
                    condition=candidate['condition'], value=candidate['value'], frame=frame,
                    ema_length=int(candidate['ema_length']), frequency=candidate['frequency'],
                    expires=candidate.get('expires'), active_after=moment,
                    upper=candidate.get('upper'), lower=candidate.get('lower'),
                    bars=candidate.get('bars', 1), drawing_id=candidate.get('drawing_id'),
                    drawing_geometry=candidate.get('drawing_geometry'),
                    drawing_levels=candidate.get('drawing_levels'), study=candidate.get('study'))
                for key in ('cursor', 'active_after'):
                    candidate[key] = seeded[key]
            current.clear()
            current.update(candidate)
        return self._commit(edit)

    def delete_alert(self, alert_id):
        def edit(document):
            if not any(item['id'] == alert_id for item in document['alerts']):
                raise ValueError('提醒已不存在，请重新打开对象树')
            document['alerts'] = [item for item in document['alerts'] if item['id'] != alert_id]
        return self._commit(edit)

    def ping(self):
        return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}

    def copy_snapshot(self, data_url):
        if not getattr(self, '_copy_snapshot', None):
            raise RuntimeError('快照剪贴板尚未就绪')
        return self._copy_snapshot(data_url)

    def finish_close(self):
        if self._close_window:
            self._close_window()

    def cancel_close(self):
        if self._cancel_close:
            self._cancel_close()
