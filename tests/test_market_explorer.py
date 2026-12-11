import csv
import io
import json
from datetime import date, timedelta

import pandas as pd
import pytest

from gui.background_status import display_store
from workbench.market import save_dataset
from workbench.market_explorer import (
    Snapshot,
    csv_export,
    expiry_pl,
    financial_series,
    heatmap,
    known_series,
    native_as_code,
    option_chain,
    screen,
)
from workbench.market_explorer_sources import local_snapshot, sec_companyfacts, treasury_csv, treasury_xml
from workbench.store import Store

ASOF = "2026-07-01T18:00:00+08:00"
FILING = "2026-05-01T18:00:00+08:00"
FIRST = "2026-01-01T00:00:00Z"


def asset(id="SSE:600001", cur="CNY", kind="stock", group="甲"):
    venue, symbol = id.split(":")
    return dict(
        id=id,
        symbol=symbol,
        market="中国内地" if venue == "SSE" else "XYZ",
        exchange=venue,
        name=symbol,
        asset=kind,
        currency=cur,
        sector=group,
        timezone="Asia/Shanghai",
        known_at=FIRST,
    )


def quote(id="SSE:600001", price=8, **kwargs):
    return dict(
        dict(
            id=id,
            status="收盘",
            trade_date="2026-07-01",
            basis="raw",
            observed_at="2026-07-01T07:00:00Z",
            known_at="2026-07-01T07:01:00Z",
            close=price,
            market_cap=100.0,
            volume=0,
            change_pct=-2,
        ),
        **kwargs,
    )


def base():
    return dict(
        schema=1,
        asof=ASOF,
        source="隔离合成样本",
        rights="仅测试不冒充市场行情",
        instruments=[asset(), asset("BOND:600001", "USD", "bond", "乙"), asset("SSE:600002")],
        quotes=[quote(), quote("BOND:600001", 0, market_cap=1000, change_pct=0)],
        records=[],
    )


def option(side="call", key="C1", **kwargs):
    return dict(
        dict(
            id="SSE:600001",
            kind="option",
            source="测试",
            key=key,
            title=key,
            date="2026-07-01",
            known_at=ASOF,
            expiry="2026-08-15",
            side=side,
            contract=key,
            strike=10,
            volume=0,
            bid=1,
            ask=2,
            exercise="european-standard",
            multiplier=100,
            currency="CNY",
        ),
        **kwargs,
    )


def test_same_symbol_do_not_merge_missing_is_not_zero():
    d = Snapshot.from_doc(base())
    rows = d.universe()
    assert [r["id"] for r in screen(rows, query="600001", sort="change_pct", desc=True)] == [
        "BOND:600001",
        "SSE:600001",
    ]
    assert [
        r["id"] for r in screen(rows, asset="stock", bounds=[("volume", "<=", 0), ("change_pct", "<=", 0)])
    ] == ["SSE:600001"]
    assert not screen(rows, currency="CNY", bounds=[("sma20", ">=", 0)])
    assert native_as_code(rows[0]) == "sh.600001" and native_as_code(rows[1]) is None
    assert screen(rows, query="missing") == []
    with pytest.raises(ValueError, match="币种"):
        screen(rows, bounds=[("close", ">=", 0)])
    assert [r["id"] for r in screen(rows, currency="USD", bounds=[("close", ">=", 0)])] == ["BOND:600001"]


def test_quote_vintage_and_timezones():
    doc = base()
    q = doc["quotes"][0]
    doc["quotes"].extend(
        [
            dict(q, close=11, known_at="2026-07-01T15:30:00+08:00"),
            dict(
                q,
                trade_date="2026-06-30",
                observed_at="2026-06-30T07:00:00Z",
                known_at="2026-07-01T16:00:00+08:00",
                close=99,
            ),
        ]
    )
    d = Snapshot.from_doc(doc)
    assert d.universe("2026-07-01T15:32:00+08:00")[0]["close"] == 11
    assert d.universe("2026-07-01T15:03:00+08:00")[0]["close"] == 8
    assert d.universe()[0]["close"] == 11
    assert [r["close"] for r in known_series(d, "SSE:600001", ASOF)] == [99, 11]
    with pytest.raises(ValueError):
        d.cutoff("2030-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="时区"):
        d.cutoff("2026-01-01")
    assert d.universe("2025-05-01T00:00:00Z") == []


def test_events_are_known_by_release_not_reporting_date():
    doc = base()
    event = dict(
        id="SSE:600001",
        key="d1",
        kind="dividend",
        title="分红预告",
        date="2026-08-09",
        known_at=FILING,
        value=None,
        estimate=1,
    )
    doc["records"] = [
        event,
        dict(event, known_at=ASOF, value=1.1, revision="2"),
        dict(event, id="BOND:600001", kind="news"),
    ]
    d = Snapshot.from_doc(doc)
    a = d.visible_records("2026-05-01T10:01:00Z", ("dividend",))
    assert len(a) == 1 and a[0]["value"] is None and a[0]["estimate"] == 1
    assert not d.visible_records("2026-05-01T09:59:59Z")
    assert d.visible_records(ASOF, identity="SSE:600001", text="分红")[0]["value"] == 1.1
    assert not d.visible_records(ASOF, text="无命中")


@pytest.mark.parametrize(
    "change,reason",
    [
        (lambda doc: doc["quotes"][0].update(close=float("nan")), "有限数"),
        (lambda doc: doc["quotes"][0].update(known_at=FILING), "时间顺序"),
        (lambda doc: doc["quotes"][0].update(status="缺失"), "缺失行情"),
        (lambda doc: doc["quotes"][0].update(id="bad:id"), "未知标的"),
        (lambda doc: doc["instruments"].append(doc["instruments"][0]), "重复标的"),
        (lambda doc: doc["instruments"][0].update(timezone="Not/There"), "时区"),
        (lambda doc: doc.update(rights=""), "缺少"),
        (lambda doc: doc["records"].append(option(ask=-1)), "无效"),
        (lambda doc: doc["records"].append(option(ask=0.1)), "买价"),
    ],
)
def test_reject_whole_invalid_import(change, reason):
    doc = base()
    change(doc)
    with pytest.raises(ValueError, match=reason):
        Snapshot.from_doc(doc)


def test_csv_and_grouped_treemap_exact_geometries():
    doc = base()
    doc["instruments"][0]["name"] = "=sample()"
    d = Snapshot.from_doc(doc)
    rows = screen(d.universe(), currency="CNY", sort="close")
    tiles, missing = heatmap(rows, "market_cap", width=100, height=40)
    assert len(tiles) == 1 and tiles[0][2] == (0, 0, 100, 40) and missing == ["SSE:600002"]
    alltiles, _ = heatmap(d.universe())
    assert len(alltiles) == 3
    assert sum(w * h for _, _, (_, _, w, h) in alltiles) == pytest.approx(1.0)
    with pytest.raises(ValueError, match="币种"):
        heatmap(d.universe(), "market_cap")
    data = csv_export(rows, ["name", "close", "change_pct", "volume"], snapshot=d, cutoff=d.asof)
    lines = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert lines[1][-4:] == ["'=sample()", "8", "-2", "0"] and lines[2][-3:] == ["", "", ""]
    assert lines[0][:3] == ["快照来源", "快照截止 UTC", "研究截止 UTC"]


def test_large_map_and_outlier_preserves_shared_membership():
    rows = [
        dict(
            id=f"x:{i:06}",
            market="A",
            asset="stock",
            currency="CNY",
            sector=str(i % 17),
            market_cap=100_000 if i == 66 else i,
        )
        for i in range(5200)
    ]
    tiles, missing = heatmap(rows, "market_cap")
    assert len(tiles) == 5199 and missing == ["x:000000"]
    area = {k: w * h for k, _, (_, _, w, h) in tiles}
    assert sum(area.values()) == pytest.approx(1)
    assert area["x:000066"] / area["x:001000"] == pytest.approx(100)


def test_option_chain_and_scenario_adjusted_expired_isolation():
    doc = base()
    doc["records"] = [
        option(),
        option("put", "P1"),
        option("call", "old", expiry="2026-06-29"),
        option("call", "adj", exercise="adjusted"),
    ]
    d = Snapshot.from_doc(doc)
    records = d.visible_records()
    chain = option_chain(records, identity="SSE:600001", cutoff=d.asof)
    assert {r["contract"] for r in chain} == {"C1", "P1", "adj"}
    assert [
        r["contract"]
        for r in option_chain(
            records, identity="SSE:600001", expiry="2026-06-29", include_expired=True, cutoff=d.asof
        )
    ] == ["old"]
    call, put = (next(r for r in chain if r["contract"] == k) for k in ("C1", "P1"))
    assert expiry_pl([(call, 1, 1), (put, -1, 0.5)], [9, 12]) == [(9, -150), (12, 150)]
    with pytest.raises(ValueError):
        expiry_pl([(dict(call, exercise="adjusted"), 1, 0)], [])
    with pytest.raises(ValueError):
        expiry_pl([(call, 1, 0), (dict(put, currency="USD"), 1, 0)], [])
    assert option_chain(records, identity="SSE:600001", cutoff=FILING) == []


def test_local_production_source_scoped_hash_and_no_writes(tmp_path):
    st = Store(tmp_path)

    def put(code, p, src="baostock", days=23):
        dates = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(days)]
        return save_dataset(
            st,
            code,
            pd.DataFrame(
                [dict(date=d, open=p, close=p, low=p, high=p, volume=i) for i, d in enumerate(dates)]
            ),
            src,
            "qfq",
        )

    did = put("sh.600001", 12)
    bad = put("sh.600002", 7)
    put("sz.000001", 21)
    put("sh.600001", 99, "tickflow")
    (tmp_path / "universe.csv").write_text(
        "code,code_name\nsh.600001,甲\nsh.600002,乙\nsz.000003,缺行情\n", encoding="utf-8"
    )
    ix = st.rows("select path from datasets where id=?", (bad,))[0]["path"]
    (tmp_path / ix).write_bytes(b"changed")
    before = st.rows("select count(*) n from events")
    d = local_snapshot(display_store(st))
    rows = d.universe()
    assert {r["id"] for r in rows} == {"SSE:600001", "SSE:600002", "SZSE:000003"}
    a = next(r for r in rows if r["id"] == "SSE:600001")
    assert (
        a["source"] == "baostock"
        and a["close"] == 12
        and a["sma20"] == 12
        and a["change20_pct"] == 0
        and a["reference"] == did
    )
    assert all(r["status"] == "缺失" for r in rows if r != a)
    assert any("校验失败 1" in n for n in d.notes) and st.rows("select count(*) n from events") == before
    assert not d.universe("2024-01-23T20:00:00+08:00")  # today's qfq and membership not a historical vintage
    assert not st.rows("select * from observations") and not st.rows("select * from plans")


def test_treasury_missing_zero_negative_and_no_retroactive_vintage(tmp_path):
    p = tmp_path / "par.csv"
    p.write_text("Date,2 Yr,10 Yr,30 Yr\n01/02/2024,-0.1,0,\n01/03/2024,1,,2\n")
    d = treasury_csv(p, received=ASOF)
    assert len(d.records) == 4
    assert {r["value"] for r in d.records} == {-0.1, 0, 1, 2}
    assert not d.visible_records("2024-01-03T23:00:00Z")
    with pytest.raises(ValueError):
        treasury_xml(b"<!DOCTYPE feed><feed/>", received=ASOF)


def test_companyfacts_revisions_and_financial_ttm_require_four_contiguous_quarters(tmp_path):
    p = tmp_path / "company.json"
    periods = [
        ("2024-01-01", "2024-03-31", 4),
        ("2024-04-01", "2024-06-30", 5),
        ("2024-07-01", "2024-09-30", 6),
        ("2024-10-01", "2024-12-31", 7),
    ]
    facts = [
        dict(start=start, end=end, filed="2025-01-10", form="10-Q", val=v, accn="0000000001-25-000001")
        for start, end, v in periods
    ]
    facts.append(dict(facts[0], filed="2025-02-10", val=8, accn="0000000001-25-000002"))
    p.write_text(
        json.dumps(
            dict(cik=1, entityName="样本", facts={"us-gaap": {"NetIncomeLoss": {"units": {"USD": facts}}}})
        )
    )
    d = sec_companyfacts(p, received=ASOF)
    assert d.visible_records("2025-01-10T23:59:00-05:00") == []
    early = d.visible_records("2025-01-11T00:01:00-05:00")
    late = d.visible_records()
    assert financial_series(early, early[0], "ttm") == [("2024-12-31", 22)]
    assert financial_series(late, late[0], "ttm") == [("2024-12-31", 26)]
    assert not financial_series(late[1:], late[1], "ttm")
    nonadd = [dict(r, aggregation="nonadditive") for r in late]
    assert not financial_series(nonadd, nonadd[0], "ttm")
    assert len(financial_series(late, late[0])) == 4


def test_bls_monthly_vintage_and_official_request(monkeypatch):
    from workbench import market_explorer_feeds as feeds

    doc = dict(
        status="REQUEST_SUCCEEDED",
        Results={
            "series": [
                dict(
                    seriesID="CUUR0000SA0",
                    data=[
                        dict(year="2024", period="M02", value="123.45"),
                        dict(year="2024", period="M13", value="120"),
                        dict(year="2024", period="M12", value="0"),
                    ],
                )
            ]
        },
    )
    raw = json.dumps(doc).encode()
    s = feeds.cpi_snapshot(raw, 2024, ASOF)
    assert [(r["date"], r["value"]) for r in s.records] == [("2024-02-29", 123.45), ("2024-12-31", 0)]
    assert s.visible_records("2025-01-01T00:00:00Z") == []

    class Response(io.BytesIO):
        url = "https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0?startyear=2024&endyear=2024"

    def get(req, *, timeout):
        assert req.full_url == Response.url and timeout == 12 and req.data is None
        return Response(raw)

    monkeypatch.setattr(feeds, "urlopen", get)
    assert len(feeds.fetch_cpi(2024).records) == 2
    with pytest.raises(ValueError):
        feeds.fetch_cpi("2024&other")
    doc["Results"]["series"][0]["seriesID"] = "other"
    with pytest.raises(ValueError):
        feeds.cpi_snapshot(json.dumps(doc).encode(), 2024, ASOF)


def test_authorized_rss_atom_observed_versions_and_entities(tmp_path):
    from workbench.market_explorer_feeds import news_file

    p = tmp_path / "feed.xml"
    item = "<item><title> Test   headline </title><guid>one</guid><link>https://example.test/a</link><category>local</category><pubDate>Fri, 01 May 2026 08:00:00 GMT</pubDate></item>"
    p.write_text("<rss><channel><title>Example</title>" + item + item + "</channel></rss>")
    s = news_file(p, received=ASOF)
    assert len(s.records) == 1 and s.records[0]["title"] == "Test headline"
    assert s.records[0]["published_at"] < s.records[0]["known_at"] and not s.visible_records(FILING)
    p.write_text(
        "<rss><channel><title>X</title>" + item + item.replace("headline", "conflict") + "</channel></rss>"
    )
    with pytest.raises(ValueError, match="冲突"):
        news_file(p, received=ASOF)
    p.write_text(
        '<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title><entry><id>one</id><title>headline</title><published>2026-04-30T18:00:00Z</published><updated>2026-05-02T01:00:00Z</updated><link href="javascript:print(1)"/></entry></feed>'
    )
    s = news_file(p, received=ASOF)
    assert not s.visible_records(FILING) and s.visible_records("2026-05-03T00:00:00Z")[0]["reference"] == ""
    p.write_text('<!DOCTYPE rss [<!ENTITY x "fake">]><rss/>')
    with pytest.raises(ValueError, match="实体"):
        news_file(p, received=ASOF)


def test_cross_currency_sort_and_future_numbers_do_not_leak():
    d = Snapshot.from_doc(base())
    with pytest.raises(ValueError, match="币种"):
        screen(d.universe(), sort="market_cap")
    r = dict(
        kind="economic",
        key="eco",
        title="未来",
        known_at=FILING,
        date="2026-05-05",
        value=1,
        observed_at=FILING,
    )
    with pytest.raises(ValueError, match="未来"):
        Snapshot.from_doc(dict(base(), records=[r]))
    # Already 01 July locally although it is 30 June in UTC.
    local = dict(
        r, date="2026-07-01", known_at="2026-06-30T15:05:00Z", observed_at="2026-07-01T00:00:00+09:00"
    )
    assert Snapshot.from_doc(dict(base(), records=[local])).records[0]["value"] == 1
    assert (
        Snapshot.from_doc(dict(base(), records=[dict(r, value=None, estimate=12)])).records[0]["estimate"]
        == 12
    )


def test_ecb_daily_reference_quotes_never_labeled_tradable_or_fabricated_intraday():
    from workbench.market_explorer_feeds import ecb_fx

    raw = b"""<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"><Cube><Cube time="2026-06-26"><Cube currency="USD" rate="1.00"/><Cube currency="JPY" rate="180"/></Cube><Cube time="2026-06-29"><Cube currency="USD" rate="1.10"/></Cube></Cube></gesmes:Envelope>"""
    s = ecb_fx(raw, ASOF)
    assert not s.universe(FILING)
    fx = next(r for r in s.universe() if r["id"] == "ECB:EUR/USD")
    assert fx["change_pct"] == pytest.approx(10) and fx["status"] == "官方参考" and fx["observed_at"] == ""
    assert fx["currency"] == "USD" and fx["volume"] is None and native_as_code(fx) is None
    assert [r["trade_date"] for r in known_series(s, fx["id"], s.asof)] == ["2026-06-26", "2026-06-29"]
    with pytest.raises(ValueError):
        ecb_fx(raw.replace(b"2026-06-29", b"2026-07-29"), ASOF)
    with pytest.raises(ValueError):
        ecb_fx(raw.replace(b'currency="JPY"', b'currency="USD"'), ASOF)
