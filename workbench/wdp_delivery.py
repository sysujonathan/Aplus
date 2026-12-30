"""Optional read-only R1 evidence within the existing versioned delivery."""

from datetime import date
import json
import logging
import os

from .wdp_scales import REVISION


def attach_review(root, manifest):
    from .wdp_review import inventory, scan, ReadOnlyStore
    from .store import digest
    from .sources import calendar_file

    try:
        store = ReadOnlyStore(root)
        day, version, records, directory = inventory(store)
        if (
            day != manifest["asof"]
            or day != manifest["universe_date"]
            or digest(directory) != manifest["directories"][0]["sha256"]
            or digest(calendar_file(store, "tickflow").read_bytes())
            != manifest["calendar"]["sha256"]
            or {k: r["sha256"] for k, r in records.items()}
            != {r["id"]: r["sha256"] for r in manifest["datasets"]}
        ):
            raise ValueError("WDP inputs differ from export")
        report = scan(root)
        if report["snapshot"] != version or report["errors"]:
            raise ValueError("incomplete WDP calculation")
        result = dict(
            strategy=REVISION,
            asof=day,
            expected=report["expected"],
            computed=report["computed"],
            excluded=len(report["gaps"]),
            suspended=report["suspended"],
            items=[
                {
                    k: x[k]
                    for k in (
                        "dataset_id",
                        "code",
                        "sha256",
                        "points",
                        "first",
                        "pull",
                        "again",
                        "bull",
                        "lower",
                        "converging",
                    )
                }
                for x in report["items"]
            ],
        )
        validate(result, manifest)
        manifest["wdp_review"] = result
    except Exception as exc:
        # An optional review failure must never suppress the six signed results.
        logging.getLogger(__name__).warning("WDP 未交付 (%s)", type(exc).__name__)
        manifest["wdp_review"] = dict(
            strategy=REVISION, asof=manifest["asof"], unavailable=True
        )


def validate(r, manifest):
    day = manifest["asof"]
    counts = [r[k] for k in ("expected", "computed", "excluded", "suspended")]
    if (
        r["strategy"] != REVISION
        or r["asof"] != day
        or r.get("unavailable")
        or not all(type(n) is int and n >= 0 for n in counts)
        or sum(counts[1:]) != counts[0]
        or not counts[0]
        or not isinstance(r["items"], list)
        or len(r["items"]) > counts[1]
    ):
        raise ValueError("WDP 覆盖或版本不一致")
    records = {x["id"]: x for x in manifest["datasets"]}
    seen = set()
    for x in r["items"]:
        rec = records[x["dataset_id"]]
        dates = [*x["points"], x["first"], x["pull"], x["again"]]
        if (
            len(dates) != 9
            or dates != sorted(set(dates))
            or dates[-1] != day
            or any(date.fromisoformat(d).isoformat() != d for d in dates)
            or not all(type(x[k]) is bool for k in ("bull", "lower", "converging"))
            or rec["code"] != x["code"]
            or rec["end"] != day
            or rec["sha256"] != x["sha256"]
            or rec["source"] != "tickflow"
            or rec["timeframe"] != "daily"
            or rec["adjustment"] != "前复权"
            or x["code"] in seen
        ):
            raise ValueError("WDP 结构与行情不一致")
        seen.add(x["code"])


def synced_review(view, timeframe, source, asof):
    if (
        timeframe != "daily"
        or source != "tickflow"
        or any(os.getenv("APLUS_SNAPSHOT_" + k) for k in ("URL", "DIR"))
    ):
        return [], None
    from .sync_packages import is_sha, manifest_files
    from .sync_client import _validate_manifest

    try:
        state = {
            r["key"]: r["value"]
            for r in view.rows(
                "SELECT key,value FROM meta WHERE key IN ('sync_version','sync_asof','sync_digest')"
            )
        }
        version = state.get("sync_version")
        if not version:
            return [], "未同步"
        day = state["sync_asof"]
        if asof and any(t and str(t) != day.split("-")[i] for i, t in enumerate(asof)):
            return [], "非当前同步日"
        if not is_sha(version) or version != state["sync_digest"]:
            raise ValueError("同步版本不一致")
        m = json.loads(
            view.read_artifact(f"desktop-sync/versions/{version}/manifest.json")
        )
        _validate_manifest(m)
        manifest_files(m)
        if m["sha256"] != version or m["asof"] != day:
            raise ValueError("同步清单不一致")
        if "wdp_review" not in m:
            return [], "旧包未提供"
        r = m["wdp_review"]
        validate(r, m)
        result = [
            dict(
                x,
                kind="review",
                label="WDP 实验",
                strategy=REVISION,
                observation_id=f"wdp:{version}:{x['code']}",
                source="tickflow",
                timeframe="daily",
                start=x["points"][0],
                end=day,
                date=day,
            )
            for x in r["items"]
        ]
        return (
            result,
            f"{day} · {len(result)} 条 · 已核 {r['computed']}/{r['expected']}",
        )
    except (ValueError, TypeError, KeyError, IndexError, OSError, AttributeError):
        return [], "结果不可用"
