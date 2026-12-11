"""Explicitly overlay EDGAR filings on one verified issuer/listing in a research snapshot."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .market_explorer import MAX_BYTES, MAX_ROWS, Snapshot, day, stamp, unique_map

FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A"}
EXCHANGES = {
    "NASDAQ": "NASDAQ",
    "XNAS": "NASDAQ",
    "NYSE": "NYSE",
    "XNYS": "NYSE",
    "NYSEARCA": "NYSEARCA",
    "ARCX": "NYSEARCA",
    "NYSEAMERICAN": "NYSEAMERICAN",
    "XASE": "NYSEAMERICAN",
}
SOURCE = "SEC EDGAR submissions 格式 · 本机文件"


def _venue(v):
    return EXCHANGES.get(str(v).upper().replace(" ", ""), "")


def overlay_filings(snapshot, identity, path, *, received=None):
    """Never move the original asof, replace prices, or infer past listings from a current ticker list."""
    received = stamp(received or datetime.now(timezone.utc).isoformat())
    cutoff = min(received, snapshot.asof)
    asset = snapshot.assets.get(identity)
    if not asset:
        raise ValueError("须选择本快照中的申报主体或明确标注 CIK 的美股挂牌")
    with Path(path).open("rb") as src:
        raw = src.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("SEC submissions 文件过大")
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_map)
    if not isinstance(doc, dict) or not re.fullmatch(r"[0-9]{1,10}", str(doc.get("cik", ""))):
        raise ValueError("需要带有 CIK 的 SEC submissions 主索引")
    cik = str(doc["cik"]).zfill(10)
    if asset["asset"] == "issuer":
        if identity != "CIK:" + cik:
            raise ValueError("索引 CIK 与选中申报主体不符")
    else:
        tickers, venues = doc.get("tickers"), doc.get("exchanges")
        if (
            asset["asset"] != "stock"
            or asset.get("sec_cik") != cik
            or not _venue(asset["exchange"])
            or identity != f"{asset['exchange']}:{asset['symbol']}"
            or not isinstance(tickers, list)
            or not isinstance(venues, list)
            or len(tickers) != len(venues)
            or not any(
                str(t).upper() == asset["symbol"].upper() and _venue(v) == _venue(asset["exchange"])
                for t, v in zip(tickers, venues)
            )
        ):
            raise ValueError("CIK、挂牌 ID、代码和交易所须与本机档案及官方索引一致，不按简称猜测")
    columns = doc.get("filings", {}).get("recent", {})
    names = ("accessionNumber", "form", "reportDate", "filingDate", "acceptanceDateTime")
    if not isinstance(columns, dict) or not all(isinstance(columns.get(k), list) for k in names):
        raise ValueError("申报索引缺必要列")
    n = len(columns["form"])
    if n > MAX_ROWS or any(len(columns[k]) != n for k in names):
        raise ValueError("申报索引列长度不一致或超限")
    out = {}
    ignored = 0
    ny = ZoneInfo("America/New_York")
    for acc, form, end, filing, accepted in zip(*(columns[k] for k in names)):
        if form not in FORMS:
            continue
        if not isinstance(acc, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", acc):
            raise ValueError("申报事件缺有效 accession")
        report = day(end)
        filed = day(filing)
        accepted = stamp(accepted)
        if report > filed or datetime.fromisoformat(accepted).astimezone(ny).date() > date.fromisoformat(
            filed
        ):
            raise ValueError("申报报告期、接受日、正式申报日顺序矛盾")
        # Acceptance can precede public dissemination. A downloaded, already public same-day
        # entry is knowable at retrieval; historical filings use AFTER the official filing day in NY.
        if accepted > received:
            ignored += 1
            continue
        after_filing = stamp(
            datetime.combine(date.fromisoformat(filed) + timedelta(days=1), time(), ny).isoformat()
        )
        known = max(accepted, min(received, after_filing))
        if known > cutoff:
            ignored += 1
            continue
        event = dict(
            kind="filing",
            id=identity,
            key=acc,
            title=f"SEC 正式申报 · {form}",
            date=filed,
            known_at=known,
            accepted_at=accepted,
            source=SOURCE,
            country="US",
            category=form,
            period=report,
            revision=acc,
            reference=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.htm",
        )
        if acc in out and out[acc] != event:
            raise ValueError("同一 SEC accession 对应冲突事件")
        out[acc] = event
    if not out:
        raise ValueError("原快照截止时没有可用的 10-Q/K（含修订）申报；未替换原快照")
    validated = Snapshot.from_doc(
        dict(
            schema=1,
            source=SOURCE,
            rights=snapshot.rights,
            asof=snapshot.asof,
            instruments=[dict(asset)],
            records=list(out.values()),
        )
    ).records
    key = lambda r: (r["kind"], r["id"], r["source"], r["key"])
    existing = {key(r): r for r in snapshot.records if r["kind"] == "filing" and r["source"] == SOURCE}
    extra = []
    for r in validated:
        k = key(r)
        if k not in existing:
            extra.append(r)
        elif existing[k] != r:
            # An accession is immutable. If timing on repeat import would be *later* solely due to
            # the conservative date-only vintage convention, retain the earlier evidence actually held.
            if {a: b for a, b in existing[k].items() if a != "known_at"} != {
                a: b for a, b in r.items() if a != "known_at"
            }:
                raise ValueError("申报 accession 与原快照冲突，未覆盖")
    if len(snapshot.records) + len(extra) > MAX_ROWS:
        raise ValueError("叠加后资料超过上限")
    note = (
        f"SEC 正式申报：{identity} 共 {len(validated)} 条；未到可见时点 {ignored}；不等于业绩预告或除息日期。"
    )
    return replace(
        snapshot,
        records=snapshot.records + extra,
        notes=tuple(n for n in snapshot.notes if not n.startswith("SEC 正式申报：" + identity + " "))
        + (note,),
    )
