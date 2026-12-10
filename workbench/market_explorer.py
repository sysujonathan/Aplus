"""Point-in-time, local research snapshots. No quote downloads, orders or scan writes."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_BYTES = 24 * 1024 * 1024
MAX_ROWS = 100_000
ASSETS = {"stock", "etf", "index", "bond", "crypto", "fx", "future", "option", "issuer"}
NUMBERS = (
    "close",
    "change_pct",
    "change5_pct",
    "change20_pct",
    "volume",
    "turnover",
    "market_cap",
    "pe",
    "pb",
    "sma20",
    "above_sma20_pct",
)
NONNEGATIVE = {"volume", "turnover", "market_cap"}
KINDS = {
    "financial",
    "earnings",
    "dividend",
    "split",
    "economic",
    "news",
    "macro",
    "yield",
    "option",
    "filing",
}
OPTION_NUM = (
    "strike",
    "bid",
    "ask",
    "last",
    "volume",
    "open_interest",
    "iv_pct",
    "delta",
    "gamma",
    "vega",
    "theta",
    "rho",
    "multiplier",
)
HEADER = {
    "id": "标的 ID",
    "symbol": "代码",
    "name": "名称",
    "market": "市场",
    "exchange": "交易所",
    "asset": "品类",
    "sector": "行业/分组",
    "currency": "币种",
    "session": "交易时段说明",
    "timezone": "交易时区",
    "trade_date": "行情日期",
    "status": "行情状态",
    "observed_at": "报价时间 UTC",
    "known_at": "资料可见时间 UTC",
    "source": "来源",
    "basis": "价格口径",
    "close": "收盘/参考价",
    "change_pct": "单期涨跌 %",
    "change5_pct": "5根涨跌 %",
    "change20_pct": "20根涨跌 %",
    "volume": "成交量",
    "turnover": "成交额(原币)",
    "market_cap": "市值(原币)",
    "pe": "市盈率",
    "pb": "市净率",
    "sma20": "20根均价",
    "above_sma20_pct": "距20根均价 %",
    "reference": "资料标识",
}


def string(value, title, required=True, limit=200):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"{title} 不是有效文本")
    value = value.strip()
    if required and not value:
        raise ValueError(f"缺少 {title}")
    return value


def number(value, title, *, required=False):
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{title} 必须是有限数或 null")
    return value


def stamp(value):
    """Normalize explicitly zoned release times before any chronological comparison."""
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError
        return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"时间须含时区，例如 2026-12-10T15:00:00+08:00：{value}") from exc


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"日期须为 YYYY-MM-DD：{value}")
    return date.fromisoformat(value).isoformat()


def unique_map(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复 JSON 字段：{key}")
        result[key] = value
    return result


def _symbol(raw):
    key = string(raw, "标的 ID", limit=120)
    if not re.fullmatch(r"[A-Za-z0-9._-]+:[A-Za-z0-9._/+^-]+", key):
        raise ValueError(f"标的 ID 应由命名空间和代码组成：{key}")
    return key


def _collection(doc, key):
    rows = doc.get(key, [])
    if not isinstance(rows, list) or len(rows) > MAX_ROWS or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{key} 须为最多 {MAX_ROWS} 条对象的列表")
    return rows


def _asset(raw, asof):
    out = {
        k: string(raw.get(k), k)
        for k in ("symbol", "name", "market", "exchange", "asset", "currency", "timezone")
    }
    out.update(id=_symbol(raw.get("id")), known_at=stamp(raw.get("known_at", asof)))
    if out["asset"] not in ASSETS or not re.fullmatch("[A-Z0-9]{2,12}", out["currency"]):
        raise ValueError("资产类别或币种无效")
    try:
        ZoneInfo(out["timezone"])
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("无法识别交易时区：" + out["timezone"]) from exc
    for key in ("sector", "session"):
        out[key] = string(raw.get(key), key, False)
    if raw.get("sec_cik") not in (None, ""):
        cik = str(raw["sec_cik"])
        if not re.fullmatch(r"[0-9]{1,10}", cik):
            raise ValueError("挂牌档案中的 SEC CIK 无效")
        out["sec_cik"] = cik.zfill(10)
    return out


def _quote(raw, source):
    out = dict(
        id=_symbol(raw.get("id")),
        source=string(raw.get("source", source), "来源"),
        observed_at=""
        if raw.get("time_precision") == "day" and raw.get("observed_at") is None
        else stamp(raw.get("observed_at")),
        known_at=stamp(raw.get("known_at")),
        trade_date=day(raw.get("trade_date")),
        basis=string(raw.get("basis"), "价格口径"),
        status=raw.get("status", "收盘"),
        reference=string(raw.get("reference"), "资料标识", False),
    )
    if out["known_at"] < out["observed_at"] or out["status"] not in {
        "收盘",
        "延迟",
        "盘中参考",
        "官方参考",
        "停牌",
        "缺失",
    }:
        raise ValueError("行情状态或时间顺序无效")
    for key in NUMBERS:
        out[key] = number(raw.get(key), key)
        if key in NONNEGATIVE and out[key] is not None and out[key] < 0:
            raise ValueError(f"{key} 不能为负")
    if out["status"] == "缺失" and any(out[k] is not None for k in NUMBERS):
        raise ValueError("缺失行情不能附带有效价格或量")
    return out


def _record(raw, source):
    kind = raw.get("kind")
    if kind not in KINDS:
        raise ValueError("未知资料类型")
    out = dict(
        kind=kind,
        key=string(raw.get("key"), "稳定资料编号"),
        known_at=stamp(raw.get("known_at")),
        date=day(raw.get("date")),
        title=string(raw.get("title"), "标题", limit=500),
        source=string(raw.get("source", source), "资料来源"),
    )
    out["id"] = _symbol(raw["id"]) if raw.get("id") else ""
    if kind in {"financial", "earnings", "dividend", "split", "option", "filing"} and not out["id"]:
        raise ValueError(f"{kind} 缺标的")
    for k in (
        "unit",
        "country",
        "category",
        "period",
        "currency",
        "importance",
        "series",
        "term",
        "exercise",
        "revision",
        "contract",
        "reference",
        "period_start",
    ):
        out[k] = string(raw.get(k), k, False)
    for k in ("value", "previous", "estimate", "tenor_months"):
        out[k] = number(raw.get(k), k)
    out["published_at"] = stamp(raw["published_at"]) if raw.get("published_at") else ""
    out["accepted_at"] = stamp(raw["accepted_at"]) if raw.get("accepted_at") else ""
    if kind == "filing" and (not out["accepted_at"] or out["accepted_at"] > out["known_at"]):
        raise ValueError("正式申报须有不晚于可见时间的接受时间")
    out["aggregation"] = raw.get("aggregation", "")
    if out["published_at"] and out["published_at"] > out["known_at"]:
        raise ValueError("资料版本不能早于发布")
    if out["aggregation"] not in ("", "point", "sum_flow", "nonadditive"):
        raise ValueError("财务聚合口径无效")
    if out["period_start"] and day(out["period_start"]) > out["date"]:
        raise ValueError("报告期起止日期无效")
    if kind in {"macro", "financial", "yield"} and (not out["unit"] or not out["series"]):
        raise ValueError("财务、宏观和收益率数据须标明单位和序列")
    actual = kind in {"financial", "macro", "yield", "option"} or (
        kind in {"economic", "earnings"} and out["value"] is not None
    )
    if actual and out["date"] > out["known_at"][:10]:
        # A later local date is legitimate only if the timestamp itself identifies that date.
        observed = raw.get("observed_at")
        if (
            not observed
            or stamp(observed) > out["known_at"]
            or datetime.fromisoformat(observed).date().isoformat() != out["date"]
        ):
            raise ValueError("未来日历或观察期不能提前提供实际值")
    if kind == "yield" and (out["tenor_months"] is None or out["tenor_months"] <= 0):
        raise ValueError("收益率须提供实际期限（月）")
    if kind == "option":
        out["expiry"] = day(raw.get("expiry"))
        out["side"] = raw.get("side")
        if out["side"] not in ("call", "put") or not out["contract"] or not out["currency"]:
            raise ValueError("期权缺合约标识、方向或币种")
        for k in OPTION_NUM:
            out[k] = number(raw.get(k), k, required=k == "strike")
        if out["strike"] <= 0 or any(
            out[k] is not None and out[k] < 0
            for k in ("bid", "ask", "last", "volume", "open_interest", "iv_pct")
        ):
            raise ValueError("期权报价/合约字段无效")
        if out["multiplier"] is not None and out["multiplier"] <= 0:
            raise ValueError("期权合约乘数无效")
        if out["bid"] is not None and out["ask"] is not None and out["bid"] > out["ask"]:
            raise ValueError("买价高于卖价")
    return out


@dataclass
class Snapshot:
    source: str
    rights: str
    asof: str
    assets: dict
    quotes: list
    records: list
    notes: tuple = ()

    @classmethod
    def from_doc(cls, doc):
        if not isinstance(doc, dict) or type(doc.get("schema")) is not int or doc["schema"] != 1:
            raise ValueError("需要 Aplus 市场研究快照 schema=1")
        source = string(doc.get("source"), "来源")
        rights = string(doc.get("rights"), "本机使用依据")
        asof = stamp(doc.get("asof"))
        assets = {}
        for raw in _collection(doc, "instruments"):
            row = _asset(raw, asof)
            if row["id"] in assets or row["known_at"] > asof:
                raise ValueError("重复标的或目录发布时间晚于快照")
            assets[row["id"]] = row
        quotes = [_quote(r, source) for r in _collection(doc, "quotes")]
        records = [_record(r, source) for r in _collection(doc, "records")]
        for rows, keys in (
            (quotes, ("id", "trade_date", "observed_at", "known_at")),
            (records, ("kind", "id", "source", "key", "known_at")),
        ):
            seen = set()
            for r in rows:
                identity = tuple(r[k] for k in keys)
                if identity in seen or (r["id"] and r["id"] not in assets) or r["known_at"] > asof:
                    raise ValueError("快照含重复版本、未知标的或越过截止时点的资料")
                if rows is quotes and not r["observed_at"]:
                    local_day = (
                        datetime.fromisoformat(r["known_at"])
                        .astimezone(ZoneInfo(assets[r["id"]]["timezone"]))
                        .date()
                        .isoformat()
                    )
                    if r["trade_date"] > local_day:
                        raise ValueError("日期粒度报价不能早于实际观察日期可见")
                seen.add(identity)
        return cls(source, rights, asof, assets, quotes, records)

    @classmethod
    def read(cls, path):
        with Path(path).open("rb") as src:
            data = src.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("快照超过 24 MiB")
        try:
            return cls.from_doc(json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_map))
        except (UnicodeError, RecursionError, OverflowError) as exc:
            raise ValueError("快照编码或字段嵌套无效") from exc

    def cutoff(self, when=""):
        value = stamp(when) if when else self.asof
        if value > self.asof:
            raise ValueError("研究截止不能晚于快照时间")
        return value

    def universe(self, when=""):
        when = self.cutoff(when)
        latest = {}
        for quote in self.quotes:
            key = quote["id"]
            if quote["known_at"] <= when and (
                key not in latest
                or (quote["trade_date"], quote["observed_at"], quote["known_at"])
                > (latest[key]["trade_date"], latest[key]["observed_at"], latest[key]["known_at"])
            ):
                latest[key] = quote
        return [
            dict(a, **{k: v for k, v in latest.get(a["id"], {}).items() if k != "id"})
            if a["id"] in latest
            else dict(a, status="缺失", source=self.source)
            for a in self.assets.values()
            if a["known_at"] <= when
        ]

    def visible_records(self, when="", kinds=(), identity="", text=""):
        when = self.cutoff(when)
        latest = {}
        for row in self.records:
            key = row["kind"], row["id"], row["source"], row["key"]
            if row["known_at"] <= when and (not row["id"] or self.assets[row["id"]]["known_at"] <= when):
                if key not in latest or row["known_at"] > latest[key]["known_at"]:
                    latest[key] = row
        needle = text.casefold().strip()
        return sorted(
            (
                r
                for r in latest.values()
                if (not kinds or r["kind"] in kinds)
                and (not identity or r["id"] == identity)
                and (
                    not needle
                    or needle
                    in " ".join(
                        str(r[k])
                        for k in (
                            "key",
                            "id",
                            "source",
                            "country",
                            "category",
                            "importance",
                            "title",
                            "series",
                            "period",
                            "currency",
                        )
                    ).casefold()
                )
            ),
            key=lambda r: (r["date"], r["known_at"], r["key"]),
            reverse=True,
        )


def screen(
    rows, *, query="", asset="", market="", currency="", session_date="", bounds=(), sort="id", desc=False
):
    if sort not in HEADER:
        raise ValueError("不支持的排序列")
    if session_date:
        day(session_date)
    if any(
        k not in NUMBERS or op not in (">=", "<=") or number(v, k, required=True) is None
        for k, op, v in bounds
    ):
        raise ValueError("筛选条件无效")
    monetary = {"close", "turnover", "market_cap", "sma20"}
    if (sort in monetary or any(k in monetary for k, _, _ in bounds)) and not currency:
        if (
            len(
                {
                    r["currency"]
                    for r in rows
                    if (not market or r["market"] == market) and (not asset or r["asset"] == asset)
                }
            )
            > 1
        ):
            raise ValueError("跨币种价格/金额门槛和排序须先选择币种")
    query = query.casefold().strip()
    out = [
        r
        for r in rows
        if (
            not query
            or query
            in " ".join(
                r.get(k, "") for k in ("id", "symbol", "name", "market", "exchange", "sector")
            ).casefold()
        )
        and (not asset or r["asset"] == asset)
        and (not market or r["market"] == market)
        and (not currency or r["currency"] == currency)
        and (not session_date or r.get("trade_date") == session_date)
        and all(
            r.get(k) is not None and (r[k] >= val if op == ">=" else r[k] <= val) for k, op, val in bounds
        )
    ]
    out.sort(key=lambda r: r["id"])
    populated = [r for r in out if r.get(sort) is not None and r.get(sort) != ""]
    return sorted(populated, key=lambda r: r[sort], reverse=desc) + [
        r for r in out if r.get(sort) is None or r.get(sort) == ""
    ]


def csv_export(rows, columns, *, snapshot, cutoff):
    if not columns or not set(columns) <= HEADER.keys():
        raise ValueError("导出列无效")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)

    def safe(v):
        return (
            "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else v
        )

    writer.writerow(["快照来源", "快照截止 UTC", "研究截止 UTC", *[HEADER[k] for k in columns]])
    for r in rows:
        writer.writerow([safe(snapshot.source), snapshot.asof, cutoff, *[safe(r.get(k)) for k in columns]])
    return stream.getvalue().encode("utf-8-sig")


def _rectangles(weighted, x, y, w, h):
    """Balanced binary area partition, O(n log n); no recursion chain on outliers."""
    if not weighted:
        return []
    rows = sorted(weighted, key=lambda t: (-t[1], t[0]))
    scale = rows[0][1]  # finite positive; avoid sum overflow
    from bisect import bisect_left
    from itertools import accumulate

    sums = [0.0, *accumulate(t[1] / scale for t in rows)]
    stack, out = [(0, len(rows), x, y, w, h)], []
    while stack:
        lo, hi, x, y, w, h = stack.pop()
        if lo + 1 == hi:
            out.append((rows[lo][0], (x, y, w, h)))
            continue
        total = sums[hi] - sums[lo]
        if total <= 0:  # sub-pixel weights at machine precision
            out.extend((rows[i][0], (x, y, 0.0, 0.0)) for i in range(lo, hi))
            continue
        mid = min(hi - 1, max(lo + 1, bisect_left(sums, sums[lo] + total / 2, lo + 1, hi)))
        ratio = max(0.0, min(1.0, (sums[mid] - sums[lo]) / total))
        if w >= h:
            cut = w * ratio
            stack.extend(((mid, hi, x + cut, y, w - cut, h), (lo, mid, x, y, cut, h)))
        else:
            cut = h * ratio
            stack.extend(((mid, hi, x, y + cut, w, h - cut), (lo, mid, x, y, w, cut)))
    return out


def heatmap(rows, weight="equal", group="sector", width=1.0, height=1.0):
    if weight not in ("equal", "turnover", "market_cap", "volume") or group not in (
        "sector",
        "asset",
        "market",
        "exchange",
    ):
        raise ValueError("热力图参数无效")
    units = {r["currency"] for r in rows if r.get(weight) is not None and r[weight] > 0}
    if weight in ("turnover", "market_cap") and len(units) > 1:
        raise ValueError("不同币种金额不能直接比较面积，请先选币种")
    if weight == "volume" and len({(r["asset"], r["market"]) for r in rows if r.get(weight, 0)}) > 1:
        raise ValueError("不同市场／品类的成交量单位不能直接比较，请先筛选")
    from collections import defaultdict

    clusters = defaultdict(list)
    omitted = []
    for r in rows:
        v = 1.0 if weight == "equal" else r.get(weight)
        if v is None or v <= 0:
            omitted.append(r["id"])
        else:
            clusters[r.get(group) or "未分类"].append((r["id"], v))
    scale = max((v for items in clusters.values() for _, v in items), default=1.0)
    regions = _rectangles(
        [(k, sum(v / scale for _, v in group_rows)) for k, group_rows in clusters.items()],
        0.0,
        0.0,
        max(0.0, width),
        max(0.0, height),
    )
    return [
        (key, label, box) for label, area in regions for key, box in _rectangles(clusters[label], *area)
    ], omitted


def option_chain(records, *, identity, expiry="", include_expired=False, cutoff, exchange_tz="UTC"):
    """Latest quote for each actual contract, preserving adjusted deliverables as separate contracts."""
    if not identity:
        return []
    cutoff = stamp(cutoff)
    local_day = datetime.fromisoformat(cutoff).astimezone(ZoneInfo(exchange_tz)).date().isoformat()
    by_contract = {}
    for r in records:
        if r["kind"] != "option" or r["id"] != identity or r["known_at"] > cutoff:
            continue
        if (expiry and r["expiry"] != expiry) or (not include_expired and r["expiry"] < local_day):
            continue
        key = r["source"], r["contract"]
        old = by_contract.get(key)
        if old is None or (r["date"], r["known_at"]) > (old["date"], old["known_at"]):
            by_contract[key] = r
    return sorted(by_contract.values(), key=lambda r: (r["expiry"], r["strike"], r["side"], r["contract"]))


def expiry_pl(legs, settlements):
    """Hypothetical expiry only for standard vanilla contracts; do not use market-order fills."""
    if not legs:
        raise ValueError("需选择至少一条期权腿")
    scope = {(r["id"], r["expiry"], r["currency"]) for r, _, _ in legs}
    if len(scope) != 1:
        raise ValueError("仅可合计同一标的、同一到期日、同一币种的标准合约")
    for r, qty, premium in legs:
        if (
            not r["multiplier"]
            or r["exercise"] not in {"european-standard", "american-standard"}
            or type(qty) is not int
            or not qty
            or abs(qty) > 100000
            or number(premium, "假设权利金", required=True) < 0
        ):
            raise ValueError("需标准交割单位、整数合约数和明确的非负假设权利金；调整合约不估算")
    out = []
    for s in settlements:
        if number(s, "到期假设价", required=True) < 0:
            raise ValueError("到期假设价不可为负")
        result = sum(
            qty
            * r["multiplier"]
            * (max(0.0, (s - r["strike"]) if r["side"] == "call" else (r["strike"] - s)) - premium)
            for r, qty, premium in legs
        )
        if not math.isfinite(result):
            raise ValueError("假设数值超出范围")
        out.append((s, result))
    return out


def known_series(snapshot, identity, cutoff):
    latest = {}
    when = snapshot.cutoff(cutoff)
    if identity not in snapshot.assets or snapshot.assets[identity]["known_at"] > when:
        return []
    for r in snapshot.quotes:
        if r["id"] == identity and r["known_at"] <= when:
            key = (r["trade_date"], r["observed_at"])
            old = latest.get(key)
            if old is None or old["known_at"] < r["known_at"]:
                latest[key] = r
    return [latest[t] for t in sorted(latest)]


def native_as_code(row):
    """Only a verified mainland listing identity can use the existing watch/chart route."""
    exchange = {"SSE": "sh", "SZSE": "sz", "BSE": "bj"}.get(row.get("exchange"))
    symbol = row.get("symbol", "")
    if (
        exchange
        and row["id"] == f"{row['exchange']}:{symbol}"
        and row["asset"] == "stock"
        and re.fullmatch(r"\d{6}", symbol)
    ):
        from .market import board_of

        code = exchange + "." + symbol
        if board_of(code):
            return code
    return None


def financial_series(rows, selected, mode="comparable"):
    """Observed like periods or TTM from exactly four contiguous quarter flows, never a balance sum."""
    from datetime import timedelta

    label = lambda r: (r["id"], r["source"], r["series"], r["unit"], r["currency"])
    peers = [
        r
        for r in rows
        if r["kind"] == "financial"
        and label(r) == label(selected)
        and r["value"] is not None
        and r.get("aggregation", "") == selected.get("aggregation", "")
    ]

    def days(r):
        return (
            (date.fromisoformat(r["date"]) - date.fromisoformat(r["period_start"])).days + 1
            if r.get("period_start")
            else None
        )

    def bucket(n):
        if n is None:
            return "point"
        if 75 <= n <= 105:
            return "quarter"
        if 350 <= n <= 380:
            return "year"
        return n

    if mode == "comparable":
        want = bucket(days(selected))
        return sorted((r["date"], r["value"]) for r in peers if bucket(days(r)) == want)
    if mode != "ttm":
        raise ValueError("财务口径无效")
    if selected.get("aggregation") != "sum_flow":
        return []
    q = sorted(
        (r for r in peers if bucket(days(r)) == "quarter"), key=lambda v: (v["date"], v["period_start"])
    )
    starts = {}
    ambiguous = set()
    for r in q:
        key = r["date"]
        if key in starts:
            ambiguous.add(key)
        starts[key] = r
    out = []
    for end in sorted(starts):
        parts = []
        curr = end
        while curr in starts and curr not in ambiguous and len(parts) < 4:
            r = starts[curr]
            parts.append(r)
            curr = (date.fromisoformat(r["period_start"]) - timedelta(days=1)).isoformat()
        if (
            len(parts) == 4
            and bucket((date.fromisoformat(end) - date.fromisoformat(parts[-1]["period_start"])).days + 1)
            == "year"
        ):
            total = sum(v["value"] for v in parts)
            if math.isfinite(total):
                out.append((end, total))
    return out
