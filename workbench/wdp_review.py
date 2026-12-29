"""Read-only TickFlow daily research. Never produce orders, plans or scan observations."""

from pathlib import Path
import json
import pandas as pd

from .market import (
    BOARDS,
    completed_date,
    latest_datasets,
    load_dataset,
    dataset_records,
)
from .readiness import audit_scope
from .scan_reads import ScanReads
from .snapshot import ReadOnlyStore
from .sources import directory_file, directory_date, calendar_file
from .store import digest, dumps
from .sync_activate import _check_rows
from .sync_client import _validate_manifest
from .sync_packages import manifest_files
from .wdp_scales import REVISION, current, rank

SOURCE = "tickflow"


def inventory(store):
    day = directory_date(store, SOURCE)
    if not day or day > completed_date():
        raise ValueError("请先在盘前同步已收盘的 TickFlow 日线与股票目录")
    directory = directory_file(store, SOURCE).read_bytes()
    calendar = calendar_file(store, SOURCE).read_bytes()
    versions = store.rows("SELECT value FROM meta WHERE key='sync_version'")
    if versions:
        token = versions[0]["value"]
        m = json.loads(
            store.read_artifact(f"desktop-sync/versions/{token}/manifest.json")
        )
        manifest_files(m)
        _validate_manifest(m)
        _check_rows(m)
        if not (
            token == m["sha256"]
            and m["source"] == SOURCE
            and m["asof"] == m["universe_date"] == day
            and digest(directory) == m["directories"][0]["sha256"]
            and digest(calendar) == m["calendar"]["sha256"]
        ):
            raise ValueError("桌面目录、日历与同步版本不符")
        rows = dataset_records(store, [r["id"] for r in m["datasets"]])
        if any(
            any(rows[r["id"]][k] != v for k, v in r.items() if k != "created")
            for r in m["datasets"]
        ):
            raise ValueError("行情索引与同步清单不符")
    else:
        rows = {
            r["id"]: r
            for r in latest_datasets(store, SOURCE)
            if r["timeframe"] == "daily"
        }
        token = digest(
            dumps([day, digest(directory), digest(calendar), sorted(rows)]).encode()
        )
    if not rows or any(
        r["source"] != SOURCE
        or r["timeframe"] != "daily"
        or r["adjustment"] != "前复权"
        for r in rows.values()
    ):
        raise ValueError("需要 TickFlow 前复权日线")
    return day, token, rows, directory


def scan(root, progress=lambda *_: None, check_stop=lambda: None):
    from io import BytesIO

    store = ReadOnlyStore(Path(root))
    store._scan_reads = ScanReads(128 * 1024 * 1024)
    day, token, rows, raw = inventory(store)
    universe = pd.read_csv(BytesIO(raw), dtype=str).fillna("")
    names = dict(zip(universe.code, universe.code_name))
    a = audit_scope(
        store,
        [BOARDS[0]],
        day,
        list(rows),
        source=SOURCE,
        timeframe="daily",
        verify_files=True,
        check_stop=check_stop,
        progress=lambda n, t, c: progress("核验", n, t),
    )
    if not a["scan_allowed"] or a["expected_day"] != day:
        raise ValueError("未通过日线准入检查，请同步后重试。" + str(a["gaps"][:1]))
    errors = []
    matches = []
    ids = a["eligible_ids"]
    for n, did in enumerate(ids):
        check_stop()
        if n % 25 == 0:
            progress("匹配", n, len(ids))
        rec = rows[did]
        code = rec["code"]
        try:
            frame, _ = load_dataset(store, did, record=rec)
            bars = frame.loc[frame.date <= day].tail(300)
            if len(bars) < 125 or bars.date.iat[-1] != day:
                raise ValueError("当日日线或历史不足")
            item = current(bars)
            if item:
                matches.append(
                    dict(
                        code=code,
                        name=names[code],
                        dataset_id=did,
                        sha256=rec["sha256"],
                        **item,
                    )
                )
        except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
            errors.append(dict(code=code, error=str(exc)))
    if len(ids) + len(a["gaps"]) + a["suspended"] != a["expected"] or inventory(store)[
        :2
    ] != (day, token):
        raise ValueError("覆盖不一致或行情已更新，请重新匹配")
    return dict(
        strategy=REVISION,
        source="TickFlow 前复权日线",
        asof=day,
        snapshot=token,
        expected=a["expected"],
        computed=len(ids) - len(errors),
        gaps=a["gaps"],
        suspended=a["suspended"],
        errors=errors,
        items=sorted(matches, key=rank),
    )


def review_frame(root, item, day):
    frame, rec = load_dataset(ReadOnlyStore(root), item["dataset_id"])
    if rec["sha256"] != item["sha256"] or rec["code"] != item["code"]:
        raise ValueError("行情版本变化，请重新匹配")
    return frame.loc[frame.date <= day].tail(300).reset_index(drop=True)
