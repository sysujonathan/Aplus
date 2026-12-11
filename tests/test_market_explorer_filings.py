"""Point-in-time formal filing overlay: issuer/listing identity is explicit, never inferred from its name."""

import json
import pytest
from workbench.market_explorer import Snapshot
from workbench.market_explorer_filings import overlay_filings
from tests.test_market_explorer import asset, quote

IDENTITY = "NASDAQ:SAMP"
ACC = "0000000123-24-000123"
AFTER = "2024-11-02T04:01:00Z"


def example_snapshot(asof="2024-11-10T12:00:00Z"):
    a = dict(
        asset(IDENTITY, "USD"),
        symbol="SAMP",
        known_at="2024-09-01T09:00:00Z",
        sec_cik="0000000123",
        timezone="America/New_York",
        exchange="NASDAQ",
    )
    q = quote(
        IDENTITY,
        7,
        trade_date="2024-10-30",
        observed_at="2024-10-30T20:00:00Z",
        known_at="2024-10-30T20:01:00Z",
    )
    return Snapshot.from_doc(
        dict(schema=1, source="合成授权挂牌例", rights="仅测试", asof=asof, instruments=[a], quotes=[q])
    )


def filings_doc():
    return dict(
        cik="0000000123",
        tickers=["SAMP"],
        exchanges=["Nasdaq"],
        filings={
            "recent": dict(
                accessionNumber=[ACC, "0000000123-24-000124", "0000000123-24-000125"],
                form=["10-K", "10-K/A", "4"],
                reportDate=["2024-09-28", "2024-09-28", ""],
                filingDate=["2024-11-01", "2024-11-05", "2024-11-06"],
                acceptanceDateTime=[
                    "2024-11-01T10:01:36.000Z",
                    "2024-11-05T21:00:00Z",
                    "2024-11-06T10:00:00Z",
                ],
            )
        },
    )


def test_accepted_is_not_publication_and_amendment_keeps_its_own_accession(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps(filings_doc()))
    s = example_snapshot()
    v = overlay_filings(s, IDENTITY, p, received=s.asof)
    assert s.records == [] and v.quotes is s.quotes and v.asof == s.asof
    assert not v.visible_records("2024-11-01T10:01:35Z")
    assert not v.visible_records("2024-11-01T10:01:37Z")
    first = v.visible_records(AFTER)
    assert len(first) == 1
    r = first[0]
    assert r["accepted_at"].startswith("2024-11-01T10:01:36") and r["published_at"] == ""
    assert (
        r["id"] == IDENTITY and r["key"] == ACC and r["date"] == "2024-11-01" and r["period"] == "2024-09-28"
    )
    assert r["reference"].startswith("https://www.sec.gov/Archives/edgar/data/123/")
    assert {r["category"] for r in v.visible_records()} == {"10-K", "10-K/A"}
    assert len(overlay_filings(v, IDENTITY, p, received=s.asof).records) == 2
    earlier = example_snapshot("2024-11-01T09:00:00Z")
    with pytest.raises(ValueError, match="未替换"):
        overlay_filings(earlier, IDENTITY, p, received=s.asof)


@pytest.mark.parametrize(
    "problem",
    [
        "wrong CIK",
        "wrong ticker",
        "wrong exchange",
        "wrong lengths",
        "no timezone",
        "bad timezone",
        "invalid accession",
        "duplicate conflict",
        "future date",
    ],
)
def test_bad_filing_file_never_overwrites_snapshot(problem, tmp_path):
    p = tmp_path / "s.json"
    d = filings_doc()
    r = d["filings"]["recent"]
    if problem == "wrong CIK":
        d["cik"] = "002"
    if problem == "wrong ticker":
        d["tickers"] = ["OTHER"]
    if problem == "wrong exchange":
        d["exchanges"] = ["NYSE"]
    if problem == "wrong lengths":
        r["reportDate"].pop()
    if problem == "no timezone":
        r["acceptanceDateTime"][0] = "2024-11-01T12:00:00"
    if problem == "bad timezone":
        r["acceptanceDateTime"][0] = "2024-11-01T12:00:00+32:00"
    if problem == "invalid accession":
        r["accessionNumber"][0] = "bogus"
    if problem == "duplicate conflict":
        r["accessionNumber"][1] = r["accessionNumber"][0]
    if problem == "future date":
        r["reportDate"][0] = "2025-01-01"
    p.write_text(json.dumps(d))
    s = example_snapshot()
    with pytest.raises(ValueError):
        overlay_filings(s, IDENTITY, p, received=s.asof)
    assert not s.records


def test_cik_only_never_requires_or_assumes_ticker_and_missing_cik_does_not_join(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps(filings_doc()))
    s = example_snapshot()
    idc = "CIK:0000000123"
    issuer = dict(asset(idc, "USD", "issuer"), known_at="2024-01-01T00:00:00Z")
    scoped = Snapshot.from_doc(
        dict(schema=1, source=s.source, rights=s.rights, asof=s.asof, instruments=[issuer])
    )
    assert len(overlay_filings(scoped, idc, p, received=s.asof).records) == 2
    s.assets[IDENTITY].pop("sec_cik")
    with pytest.raises(ValueError):
        overlay_filings(s, IDENTITY, p, received=s.asof)
