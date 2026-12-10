"""Explicit read-only inputs for the market research desk; never create fictional prices."""

from __future__ import annotations

import csv
from datetime import date, datetime, time, timedelta, timezone
import io
import json
from pathlib import Path
import re
import hashlib
from zoneinfo import ZoneInfo

from .market_explorer import MAX_BYTES, Snapshot, day, stamp, unique_map


def local_snapshot(view, check=lambda: None):
    from .market import board_of, latest_datasets, load_dataset
    from .sources import directory_date, directory_file, market_source

    source = market_source(view)
    catalog = directory_file(view, source)

    def marker(path):
        try:
            st = path.stat()
            return (path, st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return (path, None, None)

    initial = marker(catalog), directory_date(view, source)
    directory = {}
    notes = []
    if catalog.is_file():
        with catalog.open("r", encoding="utf-8-sig", newline="") as f:
            rows = csv.DictReader(f)
            if "code" not in (rows.fieldnames or ()):
                raise ValueError("当前来源的股票目录缺少代码列")
            for r in rows:
                if board_of(r["code"]):
                    directory[r["code"]] = r.get("code_name") or r["code"]
        notes.append("目录日期：" + (initial[1] or "未登记"))
    else:
        notes.append("缺当前目录：只列已登记的本地日线样本，不代表在市名单")
    records = {
        r["code"]: r
        for r in latest_datasets(view, source)
        if r["timeframe"] == "daily" and board_of(r["code"])
    }
    if (marker(directory_file(view, source)), directory_date(view, source)) != initial:
        raise ValueError("登记期间当前目录发生更新，请重读，未采用混合版本")
    asof = datetime.now(timezone.utc).isoformat()
    active = directory if initial[0][1] is not None else dict.fromkeys(records, "")
    assets, quotes, failed = [], [], []
    for code, name in sorted(active.items()):
        check()
        ex, symbol = code.split(".")
        venue = {"sh": "SSE", "sz": "SZSE", "bj": "BSE"}[ex]
        identity = venue + ":" + symbol
        assets.append(
            dict(
                id=identity,
                name=name or code,
                symbol=symbol,
                market="中国内地",
                exchange=venue,
                currency="CNY",
                asset="stock",
                sector=board_of(code),
                timezone="Asia/Shanghai",
                session="A股常规日线；板块分组不是行业分类",
                known_at=asof,
            )
        )
        r = records.get(code)
        if r is None:
            continue
        try:
            frame, _ = load_dataset(view, r["id"], record=r)
            if frame.empty or frame.date.iloc[-1] != r["end"]:
                raise ValueError("登记日与文件末日不符")
            prices = frame.close
            close = float(prices.iloc[-1])
            price_day = day(r["end"])
            measured = price_day + "T15:00:00+08:00"
            if stamp(measured) > stamp(asof):
                raise ValueError("未到日线收盘时点")
            # available_at = actual import/read time, NOT the 15:00 observation time.
            # qfq and current-directory subjects must not masquerade as historical vintages.
            mean = float(prices.tail(20).mean()) if len(prices) >= 20 else None
            q = dict(
                id=identity,
                source=source,
                reference=r["id"],
                status="收盘",
                basis=r["adjustment"],
                trade_date=price_day,
                observed_at=measured,
                known_at=asof,
                close=close,
                volume=float(frame.volume.iloc[-1]),
                sma20=mean,
                above_sma20_pct=(close / mean - 1) * 100 if mean else None,
            )
            for lag, key in ((1, "change_pct"), (5, "change5_pct"), (20, "change20_pct")):
                q[key] = (close / float(prices.iloc[-lag - 1]) - 1) * 100 if len(prices) > lag else None
            quotes.append(q)
        except (OSError, UnicodeError, ValueError, IndexError) as exc:
            failed.append(f"{code}：{exc}")
    notes.append(f"当前目录/样本 {len(assets)}；有效 {len(quotes)}；文件校验失败 {len(failed)}")
    notes.extend(failed[:3])
    result = Snapshot.from_doc(
        dict(
            schema=1,
            source=source,
            rights="现有 Aplus 本机行情；未联网，不作再分发凭据",
            asof=asof,
            instruments=assets,
            quotes=quotes,
        )
    )
    result.notes = tuple(notes)
    return result


TREASURY_COLUMNS = {
    "1 Mo": 1,
    "1.5 Mo": 1.5,
    "2 Mo": 2,
    "3 Mo": 3,
    "4 Mo": 4,
    "6 Mo": 6,
    "1 Yr": 12,
    "2 Yr": 24,
    "3 Yr": 36,
    "5 Yr": 60,
    "7 Yr": 84,
    "10 Yr": 120,
    "20 Yr": 240,
    "30 Yr": 360,
}


def treasury_csv(path, *, received=None):
    """Treasury's published par-yield CSV. No extrapolation, no inferred publication vintage."""
    received = received or datetime.now(timezone.utc).isoformat()
    with Path(path).open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("收益率文件过大")
    if raw.lstrip().startswith(b"<"):
        return treasury_xml(raw, received=received)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    return _treasury_table(reader, reader.fieldnames, received, hashlib.sha256(raw).hexdigest())


def _treasury_table(reader, fieldnames, received, reference, official=False):
    keys = {str(k).strip().casefold(): k for k in fieldnames or ()}
    if "date" not in keys or not all(k in keys for k in ("2 yr", "10 yr", "30 yr")):
        raise ValueError("需要美国财政部名义平价收益率 CSV（Date、2 Yr、10 Yr、30 Yr 等列）")
    chosen = [
        (label, months, keys[label.casefold()])
        for label, months in TREASURY_COLUMNS.items()
        if label.casefold() in keys
    ]
    records = []
    for raw in reader:
        raw_date = raw[keys["date"]].strip()
        try:
            observed = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        except ValueError:
            observed = day(raw_date)
        for term, months, column in chosen:
            val = (raw.get(column) or "").strip()
            if val in ("", "N/A", "NA", "--"):
                continue
            records.append(
                dict(
                    kind="yield",
                    key=f"UST:{observed}:{months}",
                    date=observed,
                    known_at=received,
                    title="美国国债名义平价收益率",
                    country="US",
                    series="UST-PAR",
                    currency="USD",
                    reference=reference,
                    term=term,
                    tenor_months=months,
                    unit="%",
                    value=float(val),
                )
            )
            if len(records) > 100_000:
                raise ValueError("文件过大，请选择季度/年度 CSV")
    if not records:
        raise ValueError("没有可读的收益率期限点")
    return Snapshot.from_doc(
        dict(
            schema=1,
            source=("美国财政部 · 官方 XML" if official else "美国财政部格式 · 本机文件（未认证发布者）"),
            rights="本机研究；不对外发布",
            asof=received,
            instruments=[],
            records=records,
        )
    )


# Each taxonomy concept is distinct; do not merge tags into fabricated financial identities.
SEC_TAGS = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "营业收入",
    "Revenues": "营业收入（原标签）",
    "NetIncomeLoss": "净利润",
    "OperatingIncomeLoss": "营业利润",
    "Assets": "总资产",
    "Liabilities": "总负债",
    "StockholdersEquity": "股东权益",
    "CashAndCashEquivalentsAtCarryingValue": "现金及等价物",
    "NetCashProvidedByUsedInOperatingActivities": "经营现金净额",
    "NetCashProvidedByUsedInInvestingActivities": "投资现金净额",
    "NetCashProvidedByUsedInFinancingActivities": "融资现金净额",
}


def sec_companyfacts(path, *, received=None):
    """Official companyfacts format (local file), retaining accession, fiscal dimensions and native units."""
    received = stamp(received or datetime.now(timezone.utc).isoformat())
    with Path(path).open("rb") as src:
        data = src.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("财务文件过大")
    doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_map)
    if not isinstance(doc, dict) or not re.fullmatch(r"[0-9]{1,10}", str(doc.get("cik", ""))):
        raise ValueError("需要 SEC EDGAR companyfacts JSON")
    cik = str(doc["cik"]).zfill(10)
    key = "CIK:" + cik
    label = doc.get("entityName")
    by_concept = doc.get("facts", {}).get("us-gaap", {})
    if not isinstance(by_concept, dict) or not isinstance(label, str) or not label.strip():
        raise ValueError("文件缺主体或 us-gaap 科目")
    records, earliest = {}, received
    for concept, title in SEC_TAGS.items():
        for unit, facts in by_concept.get(concept, {}).get("units", {}).items():
            for fact in facts:
                if fact.get("form") not in ("10-Q", "10-K", "10-Q/A", "10-K/A") or "val" not in fact:
                    continue
                start = day(fact["start"]) if fact.get("start") else ""
                end = day(fact["end"])
                filed = date.fromisoformat(day(fact["filed"]))
                # SEC companyfacts provides filing date, not release time. Use the NEXT local midnight.
                known = stamp(
                    datetime.combine(
                        filed + timedelta(days=1), time(), ZoneInfo("America/New_York")
                    ).isoformat()
                )
                if known > received:
                    continue
                accn = fact.get("accn", "")
                if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accn):
                    raise ValueError("财报缺有效 accession 编号")
                earliest = min(earliest, known)
                duration = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1 if start else None
                if duration is not None and duration <= 0:
                    raise ValueError("财务报告起止日期无效")
                period = f"{start} 至 {end}（{duration}天）" if start else end + " 时点"
                # Multiple same-day filings are distinguishable in review. If a value for the same
                # period has ambiguous same-day revisions, do not guess the last accepted filing.
                series_key = f"{cik}:{concept}:{unit}:{start}:{end}"
                record = dict(
                    kind="financial",
                    id=key,
                    key=series_key,
                    date=end,
                    known_at=known,
                    title=title,
                    source="SEC companyfacts 格式 · 本机文件",
                    series=concept,
                    period=period,
                    country="US",
                    category=fact["form"],
                    revision=accn,
                    unit=unit,
                    period_start=start,
                    aggregation="sum_flow" if start else "point",
                    reference=accn,
                    currency=unit if re.fullmatch("[A-Z]{3}", unit) else "",
                    value=fact["val"],
                )
                marker = (series_key, known)
                previous = records.get(marker)
                if previous is not None and previous["value"] != record["value"]:
                    raise ValueError("同日多个披露值冲突，缺精确发布时间，未采用")
                if previous is None or previous["revision"] < accn:
                    records[marker] = record
    if not records:
        raise ValueError("无支持的、已公布的财务科目")
    # CIK identifies the filer, NOT a verified listing, trading currency or ticker. Keep it separate.
    cur = {r["currency"] for r in records.values() if r["currency"]}
    asset = dict(
        id=key,
        symbol=cik,
        name="CIK " + cik,
        asset="issuer",
        market="美国申报主体",
        exchange="CIK非挂牌标识",
        currency=next(iter(cur)) if len(cur) == 1 else "XXX",
        timezone="America/New_York",
        known_at=earliest,
        session="仅财务申报主体，不代表证券上市或实时行情",
    )
    result = Snapshot.from_doc(
        dict(
            schema=1,
            source="SEC EDGAR 格式 · 本机导入",
            rights="仅本机研究；不复核文件来源或再分发许可",
            asof=received,
            instruments=[asset],
            records=list(records.values()),
        )
    )
    result.notes = ("本次导入文件中的申报主体名称：" + label,)
    return result


def treasury_xml(raw, *, received, official=False):
    """Parse Treasury's documented nominal-rate Atom feed only; no DTDs or external resources."""
    from xml.etree import ElementTree as ET

    if len(raw) > MAX_BYTES:
        raise ValueError("收益率文件过大")
    text = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("不接受含外部或自定义实体的 XML")
    ns = {
        "a": "http://www.w3.org/2005/Atom",
        "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
        "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
    }
    root = ET.fromstring(text)
    if (
        root.tag != "{" + ns["a"] + "}feed"
        or root.findtext("a:title", "", ns) != "DailyTreasuryYieldCurveRateData"
    ):
        raise ValueError("不是美国财政部名义平价收益率 Atom 文件")
    fields = {
        (
            "BC_" + str(int(months)) + "MONTH"
            if months < 12 and months == int(months)
            else "BC_6WEEK"
            if months == 1.5
            else "BC_" + str(int(months) // 12) + "YEAR"
        ): label
        for label, months in TREASURY_COLUMNS.items()
    }
    rows = []
    for node in root.findall("a:entry/a:content/m:properties", ns):
        date_text = node.findtext("d:NEW_DATE", "", ns)
        row = {"Date": day(date_text[:10])}
        for key, label in fields.items():
            el = node.find("d:" + key, ns)
            if el is not None and el.text:
                row[label] = el.text
        rows.append(row)
    return _treasury_table(
        rows, ["Date", *TREASURY_COLUMNS], received, hashlib.sha256(raw).hexdigest(), official
    )


def fetch_treasury(year):
    """One user-initiated fixed-host request, no login/trading data sent; never at startup."""
    from urllib.request import Request, urlopen

    current = datetime.now(timezone.utc)
    if type(year) is not int or not 1990 <= year <= current.year:
        raise ValueError("年份超出财政部序列范围")
    url = (
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
        f"?data=daily_treasury_yield_curve&field_tdr_date_value={year}"
    )
    with urlopen(
        Request(url, headers={"Accept": "application/atom+xml,application/xml"}), timeout=12
    ) as resp:
        if resp.url.split("?")[0] != url.split("?")[0]:
            raise ValueError("官方数据地址发生变化，未采用")
        raw = resp.read(MAX_BYTES + 1)
    result = treasury_xml(raw, received=datetime.now(timezone.utc).isoformat(), official=True)
    if any(not r["date"].startswith(str(year) + "-") for r in result.records):
        raise ValueError("期限数据的年份与请求不一致")
    result.notes = (
        "官方公开平价收益率，非逐笔成交或历史首次发布版本。原文件 SHA-256："
        + hashlib.sha256(raw).hexdigest(),
    )
    return result
