"""No registration or trade state is needed for the synced manual review."""

from copy import deepcopy
import json

import pytest

from gui.chart_items import chart_items
from gui.observation_chart import load_shape_chart
from gui.startup_reads import match_rows
from tests.test_desktop_sync import sample, edit, ASOF
from tests.test_wdp_review import fixtures
from workbench.snapshot import snapshot_digest, load_snapshot, ReadOnlyStore
from workbench.store import dumps
from workbench.sync_client import apply_sync_source
from workbench.sync_packages import write_latest, write_package
from workbench.sync_source import write_sync_source
from workbench.wdp_delivery import validate, synced_review


def activate(out, desktop, tmp_path):
    remote = tmp_path / "remote"
    remote.mkdir()
    write_latest(remote, write_package(out, remote))
    assert apply_sync_source(desktop, remote)["status"] == "applied"


@pytest.mark.parametrize("mode", ["absent", "empty", "broken"])
def test_optional_delivery_does_not_remove_quant(sample, tmp_path, mode):
    _, desktop, out = sample

    def change(m):
        if mode == "absent":
            m.pop("wdp_review", None)
        else:
            m["wdp_review"] = dict(
                strategy="WDP-R1",
                asof=ASOF,
                expected=2,
                computed=2,
                excluded=0,
                suspended=0,
                items=[] if mode == "empty" else [{}],
            )

    edit(out, change)
    activate(out, desktop, tmp_path)
    rows, status = synced_review(ReadOnlyStore(desktop.root), "daily", "tickflow", ())
    assert not rows
    assert {"absent": "旧包未提供", "empty": "0 条", "broken": "不可用"}[mode] in status
    assert len(desktop.rows("select * from observations")) == 2


def test_delivery_to_sidebar_and_chart(sample, tmp_path, monkeypatch):
    _, desktop, source = sample
    server = fixtures(tmp_path / "research")
    day = server.rows("select end from datasets")[0]["end"]
    original = source.parent.parent / "snapshots" / ASOF / "snapshot.json"
    m = json.loads(original.read_bytes())
    m.update(
        asof=day,
        generated_at=day + "T18:00:00+08:00",
        hits=[],
        observation_ids=[],
        chart_errors={},
        coverage={"ready": 1},
    )
    m["sha256"] = snapshot_digest(m)
    server.write_artifact(f"snapshots/{day}/snapshot.json", dumps(m).encode())
    server.execute("UPDATE datasets SET created=?", (day + "T08:00:00+00:00",))
    monkeypatch.setattr(
        "workbench.sync_source.load_snapshot", lambda p: load_snapshot(p, today=day)
    )
    out = write_sync_source(ReadOnlyStore(server.root))
    manifest = json.loads((out / "manifest.json").read_bytes())
    receipt = manifest["wdp_review"]
    assert len(receipt["items"]) == 1 and not manifest["observations"]
    for field, bad in [("again", "2099-01-01"), ("sha256", "0" * 64), ("points", [])]:
        changed = deepcopy(receipt)
        changed["items"][0][field] = bad
        with pytest.raises(ValueError):
            validate(changed, manifest)
    activate(out, desktop, tmp_path)
    args = ("daily", tuple(day.split("-")), "tickflow", ())
    result = match_rows(desktop.root, (*args, None))
    cached = match_rows(desktop.root, (*args, result["cache"]))
    assert len(cached["all_rows"]) == 1 and result["all_rows"] == cached["all_rows"]
    row = cached["all_rows"][0]
    assert row["kind"] == "review" and row["code"] == "sh.600000"
    assert not synced_review(desktop, "weekly", "tickflow", ())[0]
    assert not synced_review(desktop, "daily", "tickflow", ("1990",))[0]
    item = chart_items([row], "candidate")[0]
    boot = load_shape_chart(desktop, item, dict(interactive=True))["boot"]
    v = boot["strategyEvidence"]
    assert v["availableDate"] == day and len(v["items"]) == 14
    bars = {r["date"]: r for r in boot["bars"]}
    for i in (0, 1):
        line = v["items"][i]
        assert line["dash"] == "--"
        assert [p["date"] for p in line["points"]] == row["points"][i::4]
        for p in line["points"]:
            assert p["value"] == bars[p["date"]]["low" if i else "high"]
    assert not desktop.rows("SELECT * FROM observations") and not desktop.rows(
        "SELECT * FROM plans"
    )
    item.shape["observation_id"] = "wdp:stale"
    with pytest.raises(ValueError, match="版本"):
        load_shape_chart(desktop, item, dict(interactive=True))
