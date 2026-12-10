"""Fixed public CPI feed and user-selected RSS/Atom headlines. No account or watchlist is transmitted."""

from __future__ import annotations

import calendar
import hashlib
import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

from .market_explorer import MAX_BYTES, Snapshot, stamp, unique_map


def cpi_snapshot(raw, year, received):
    if len(raw) > MAX_BYTES:
        raise ValueError("宏观文件过大")
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_map)
    if doc.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError("BLS 未返回成功回执")
    values = doc.get("Results", {}).get("series", [])
    if len(values) != 1 or values[0].get("seriesID") != "CUUR0000SA0":
        raise ValueError("BLS 返回了其他序列")
    reference = hashlib.sha256(raw).hexdigest()
    records = []
    for r in values[0].get("data", []):
        if str(year) != r.get("year"):
            raise ValueError("返回观察期与请求年不符")
        if r.get("period") == "M13":
            continue  # never mix an annual average into the monthly series
        period = r.get("period", "")
        if len(period) != 3 or period[0] != "M" or not period[1:].isdigit() or not 1 <= int(period[1:]) <= 12:
            raise ValueError("BLS 月份无效")
        m = int(period[1:])
        observed = f"{year:04d}-{m:02d}-{calendar.monthrange(year, m)[1]:02d}"
        value = r.get("value")
        if value in ("-", None, ""):
            continue
        records.append(
            dict(
                kind="macro",
                key="CUUR0000SA0:" + observed,
                date=observed,
                known_at=received,
                title="美国城市消费者物价指数（所有项目，未季调）",
                series="CUUR0000SA0",
                country="US",
                category="CPI-U，非季调",
                unit="指数（1982–84=100）",
                value=float(value),
                period=period,
                reference=reference,
            )
        )
    if not records:
        raise ValueError("BLS 此年没有月度值")
    snap = Snapshot.from_doc(
        dict(
            schema=1,
            source="美国劳工统计局 BLS · 官方 API",
            rights="公开政府统计，仅供本机研究",
            asof=received,
            records=records,
        )
    )
    snap.notes = ("观察期不等于公布时点；该返回是当前数据版本，不倒推为历史原始公布值。",)
    return snap


def fetch_cpi(year):
    if type(year) is not int or not 1913 <= year <= datetime.now(timezone.utc).year:
        raise ValueError("CPI 年份无效")
    url = f"https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0?startyear={year}&endyear={year}"
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=12) as resp:
        if resp.url.split("?")[0] != url.split("?")[0]:
            raise ValueError("官方地址发生变化，未读取")
        raw = resp.read(MAX_BYTES + 1)
    return cpi_snapshot(raw, year, datetime.now(timezone.utc).isoformat())


def news_file(path, *, received=None):
    from urllib.parse import urlsplit

    received = stamp(received or datetime.now(timezone.utc).isoformat())
    with Path(path).open("rb") as src:
        raw = src.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("资讯文件过大")
    text = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("不接受含实体声明的资讯文件")
    root = ET.fromstring(text)
    atom = "{http://www.w3.org/2005/Atom}"
    if root.tag == "rss" and root.find("channel") is not None:
        channel = root.find("channel")
        source = channel.findtext("title") or ""
        nodes = channel.findall("item")
        prefix = ""
    elif root.tag == atom + "feed":
        source = root.findtext(atom + "title") or ""
        nodes = root.findall(atom + "entry")
        prefix = atom
    else:
        raise ValueError("需要 RSS 2.0 或 Atom 1.0 原文件")
    if not 0 < len(nodes) <= 10_000:
        raise ValueError("资讯数量应为 1–10,000 条")
    byid = {}
    for node in nodes:
        title = (node.findtext(prefix + "title") or "").strip()
        if not title:
            raise ValueError("资讯标题缺失")
        if prefix:
            original = node.findtext(atom + "published") or node.findtext(atom + "updated")
            parsed = stamp(original)
            known = stamp(node.findtext(atom + "updated") or parsed)
            url = next(
                (
                    ln.attrib.get("href", "")
                    for ln in node.findall(atom + "link")
                    if ln.get("rel", "alternate") == "alternate"
                ),
                "",
            )
            key = node.findtext(atom + "id") or url
            topic = ", ".join((c.get("term") or "") for c in node.findall(atom + "category"))
        else:
            parsed = stamp(parsedate_to_datetime(node.findtext("pubDate") or "").isoformat())
            # RSS has no standard "this headline last revised at"; imported content not backdated to publication.
            known = received
            url = node.findtext("link") or ""
            key = node.findtext("guid") or url
            topic = ", ".join(c.text or "" for c in node.findall("category"))
        if known < parsed or known > received or parsed > received or not key:
            raise ValueError("资讯缺稳定 ID 或发布时间无效")
        scheme = urlsplit(url).scheme if url else ""
        ref = url if scheme in ("http", "https") else ""
        record = dict(
            kind="news",
            key=hashlib.sha256(str(key).encode("utf-8")).hexdigest(),
            title=" ".join(title.split()),
            date=parsed[:10],
            known_at=known,
            source=source,
            category=" ".join(topic.split())[:200],
            published_at=parsed,
            reference=ref[:200],
        )
        unique = record["key"], known
        if unique in byid and byid[unique] != record:
            raise ValueError("同一资讯版本内容冲突，未猜测覆盖")
        byid[unique] = record
    return Snapshot.from_doc(
        dict(
            schema=1,
            source=source,
            rights="用户自行选择有权本机使用的订阅文件；不抓正文、不发布",
            asof=received,
            records=list(byid.values()),
        )
    )


ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"


def ecb_fx(raw, received):
    """ECB daily reference, not tradable spot. Do not invent a per-fix time; default vintage is retrieval."""
    import re
    from .market_explorer import day, number

    if len(raw) > MAX_BYTES:
        raise ValueError("ECB 文件过大")
    text = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("不接受带有实体声明的汇率数据")
    root = ET.fromstring(text)
    ges = "{http://www.gesmes.org/xml/2002-08-01}"
    tag = "{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}Cube"
    if root.tag != ges + "Envelope":
        raise ValueError("不是 ECB 参考汇率数据")
    cubes = root.findall(f"./{tag}/{tag}")
    rates = {}
    if not 1 <= len(cubes) <= 100:
        raise ValueError("ECB 数据不在预期区间内")
    for period in cubes:
        observed = day(period.get("time"))
        for point in period.findall(tag):
            symbol = point.get("currency") or ""
            if not re.fullmatch("[A-Z]{3}", symbol) or symbol == "EUR":
                raise ValueError("ECB 币种无效")
            value = number(float(point.get("rate", "")), "参考价", required=True)
            if value <= 0 or (symbol, observed) in rates:
                raise ValueError("重复或无效汇率")
            rates[symbol, observed] = value
    if not rates:
        raise ValueError("无实际 ECB 汇率")
    source = "欧洲中央银行 ECB · 欧元官方参考汇率"
    ref = hashlib.sha256(raw).hexdigest()
    assets = []
    quotes = []
    for sym in sorted({s for s, _ in rates}):
        identity = "ECB:EUR/" + sym
        assets.append(
            dict(
                id=identity,
                symbol="EUR/" + sym,
                name="EUR/" + sym + " 参考汇率",
                asset="fx",
                currency=sym,
                exchange="ECB",
                market="欧元参考汇率",
                timezone="Europe/Berlin",
                sector="以欧元为基准",
                session="ECB 官方历日参考值；非交易所、非连续可成交价",
                known_at=received,
            )
        )
        data = sorted((d, v) for (s, d), v in rates.items() if s == sym)
        for i, (d, val) in enumerate(data):
            q = dict(
                id=identity,
                trade_date=d,
                time_precision="day",
                known_at=received,
                status="官方参考",
                basis="每 1 EUR 对应报价币数量；非成交价",
                close=val,
                reference=ref,
            )
            for lag, k in [(1, "change_pct"), (5, "change5_pct"), (20, "change20_pct")]:
                if i >= lag:
                    q[k] = (val / data[i - lag][1] - 1) * 100
            if i >= 19:
                q["sma20"] = sum(v for _, v in data[i - 19 : i + 1]) / 20
                q["above_sma20_pct"] = (val / q["sma20"] - 1) * 100
            quotes.append(q)
    snap = Snapshot.from_doc(
        dict(
            schema=1,
            source=source,
            rights="© European Central Bank；仅作参考，不作交易报价",
            asof=received,
            instruments=assets,
            quotes=quotes,
        )
    )
    snap.notes = ("ECB 近90个自然日，不补节假日；逐笔时刻缺失保留为空，历史资料最早可见时点取本次读取。",)
    return snap


def fetch_ecb():
    with urlopen(Request(ECB_URL, headers={"Accept": "application/xml"}), timeout=12) as resp:
        if resp.url != ECB_URL:
            raise ValueError("ECB 官方地址发生变化，未读取")
        raw = resp.read(MAX_BYTES + 1)
    return ecb_fx(raw, datetime.now(timezone.utc).isoformat())
