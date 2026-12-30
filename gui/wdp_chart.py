"""WDP uses the existing read-only date/price vector and chart visibility contract."""

from .theme import ANNOTATION, CHART_BG


def checked_evidence(view, frame, row):
    from workbench.wdp_scales import current

    token = view.rows("SELECT value FROM meta WHERE key='sync_version'")
    if not token or row["observation_id"] != f"wdp:{token[0]['value']}:{row['code']}":
        raise ValueError("同步版本已变化，请刷新匹配列表")
    # Only validate the selected instrument. No local universe scan.
    item = current(frame)
    if (
        not item
        or frame.date.iloc[-1] != row["end"]
        or any(
            item[k] != row[k]
            for k in ("points", "first", "pull", "again", "bull", "lower", "converging")
        )
    ):
        raise ValueError("WDP 与当前日线不一致，请重新同步")
    return vectors(frame, row)


def vectors(frame, row):
    bars = frame.set_index("date")
    points = [
        dict(date=d, value=float(bars.loc[d, "low" if i % 2 else "high"]))
        for i, d in enumerate(row["points"])
    ]

    def line(i, j, dash):
        return dict(
            kind="line",
            points=[points[i], points[j]],
            width=1,
            color=ANNOTATION,
            dash=dash,
        )

    items = [line(0, 4, "--"), line(1, 5, "--")]
    items.extend(line(i, i + 1, ":" if i == 4 else []) for i in range(5))
    labels = ["A", "L1", "R1", "L2", "R2", "L3?", "△"]
    for i, pt in enumerate(
        points + [dict(date=row["end"], value=float(bars.loc[row["end"], "low"]))]
    ):
        items.append(
            dict(
                kind="label",
                a=pt,
                b=pt,
                text=labels[i],
                color=ANNOTATION,
                vertical="top" if i % 2 or i == 6 else "bottom",
                align="right" if i == 5 else "center",
                size=11,
            )
        )
    facts = [
        "WDP 实验 · 仅人工复核，末谷可刷新",
        "虚线连接首尾峰谷，△ 表示再试",
        " · ".join(
            [
                "前涨保持" if row["bull"] else "前涨待核",
                "末谷创新低" if row["lower"] else "末谷未创新低",
                "斜率收敛" if row["converging"] else "未严格收敛",
            ]
        ),
        f"上试 {row['first']} · 回落 {row['pull']} · 再试 {row['again']}",
    ]
    return dict(items=items, facts=facts, availableDate=row["end"])


def draw_static(ax, dates, evidence):
    if evidence["availableDate"] > dates[-1]:
        return
    for mark in evidence["items"]:
        if mark["kind"] == "line":
            a, b = mark["points"]
            if a["date"] in dates and b["date"] in dates:
                ax.plot(
                    [dates.index(a["date"]), dates.index(b["date"])],
                    [a["value"], b["value"]],
                    color=ANNOTATION,
                    lw=0.85,
                    ls=mark["dash"] or "-",
                )
        elif mark["a"]["date"] in dates:
            a = mark["a"]
            ax.text(
                dates.index(a["date"]),
                a["value"],
                mark["text"],
                ha=mark["align"],
                va=mark["vertical"],
                color=ANNOTATION,
                fontsize=8,
                backgroundcolor=CHART_BG,
            )
