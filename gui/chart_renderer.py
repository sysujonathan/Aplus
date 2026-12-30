"""桌面与 Web 共用的纯图片绘制；无需 Tk 或桌面窗口。"""
from __future__ import annotations

import io
import threading
from functools import wraps
from PIL import Image

_RENDER_LOCK = threading.RLock()


def serialized_render(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with _RENDER_LOCK:
            return function(*args, **kwargs)
    return wrapped

from .chart_annotations import (
    annotation_kwargs, info_panel_lines, marker_specs,
    owns_risk_lines, restyle_strategy_annotations, signal_context, trend_specs,
    GAP_STRATEGIES, gap_annotation_frame,
)
from .theme import (
    ANNOTATION, AVERAGE, BORDER, CHART_BG, CONTROL_BG, DOWN, GRID, MUTED, STOP, TARGET, TEXT, UP,
    CANDLE_UP, CANDLE_DOWN,
)


def display_volumes(frame):
    """Volume and completeness for the chart only; never repair trading data."""
    import pandas as pd
    volume = pd.to_numeric(frame['volume'], errors='coerce').astype(float)
    volume = volume.where(volume.ge(0) & volume.lt(float('inf')))
    partial = frame.get('volume_partial', frame.get('volumePartial'))
    if partial is None:
        partial = pd.Series(False, index=frame.index)
    return volume, partial.fillna(False).astype(bool)


@serialized_render
def render_chart(frame, payload, title, meta, *, strategy=None, strategy_type="",
                 replay_events=(), view_bars=120, size=None, price_scale=1.0, view_offset=0,
                 code=None, instrument_type=None, research_overlay=(), replay_label_scale=1.0,
                 holding_levels=(), display_options=None):
    """绘制通用底图、冻结策略专属标注和通用信息层。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import mplfinance as mpf
    import pandas as pd

    end = max(1, len(frame) - min(max(0, view_offset), max(0, len(frame)-view_bars)))
    visible = frame.iloc[max(0, end-view_bars):end].copy()
    strategy_plot = visible.reset_index(drop=True).copy()
    plot = visible.copy()
    plot.index = pd.to_datetime(plot["date"])
    options = dict(display_options or {})
    show_volume = options.get('volume', True)
    colors = mpf.make_marketcolors(
        up=options.get('up', CANDLE_UP),
        down=options.get('down', CANDLE_DOWN),
        edge="inherit",
        wick="inherit",
        volume="in",
    )
    style = mpf.make_mpf_style(
        marketcolors=colors,
        facecolor=CHART_BG,
        figcolor=CHART_BG,
        gridcolor=GRID,
        gridstyle="-",
        y_on_right=True,
        rc={
            "font.family": ["Microsoft YaHei", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "axes.edgecolor": BORDER,
            "axes.labelcolor": MUTED,
            "text.color": TEXT,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
        },
    )
    adds = []
    legend_handles = []
    ema = None
    if options.get('ema', True):
        if display_options is not None:
            from workbench.chart_indicators import configured_ema
            ema = configured_ema(frame, options).loc[visible.index]
        else:
            ema = plot.get('ema20')
        if ema is not None and ema.notna().any():
            adds.append(mpf.make_addplot(ema, color=options.get('ema_color', AVERAGE), width=1.35))
    signal_column = meta.get("signal_column")
    h2 = signal_column == 'signal_gap_h2' and payload.get('plan_kind') == 'gap-h2-next-session'
    mtr = strategy_type == 'MTR_MASTER'
    mtr_vectors = None
    if mtr:
        from .mtr_chart import mtr_evidence
    structure_unavailable = False
    if not h2 and strategy_type in GAP_STRATEGIES:
        structure = gap_annotation_frame(frame, payload, strategy_type)
        if structure is not None:
            strategy_plot = structure.loc[structure.date.isin(visible.date)].reset_index(drop=True)
        anchor = str(payload.get('setup_date') or payload.get('asof') or '')[:10]
        structure_unavailable = structure is None or anchor not in visible.date.astype(str).str[:10].tolist()
    # Precision belongs to the security, not the strategy or observed digits.
    code = code or frame.attrs.get('code')
    instrument_type = instrument_type or frame.attrs.get('instrument_type')
    if code or instrument_type:
        from decimal import Decimal
        from workbench.prices import tick_size
        tick = tick_size(code, float(visible.close.iloc[-1]), instrument_type=instrument_type)
        decimals = max(0, -Decimal(str(tick)).as_tuple().exponent)
    else:
        # Compatibility for old stock charts without security context; H2
        # plans already carry precision established by the same tick rules.
        decimals = payload.get('price_decimals', 2) if h2 else 2
    if mtr:
        mtr_vectors = mtr_evidence(frame, payload, decimals=decimals)
    for trend in trend_specs(strategy_type):
        if trend.column in plot and plot[trend.column].notna().any():
            adds.append(
                mpf.make_addplot(
                    plot[trend.column], color=trend.color,
                    linestyle=trend.linestyle, width=trend.width,
                )
            )
            legend_handles.append(
                Line2D([0], [0], color=trend.color, linestyle=trend.linestyle,
                       linewidth=trend.width, label=trend.label)
            )
    for marker in ([] if h2 else marker_specs(strategy_type, meta)):
        if marker.column not in plot or marker.price_column not in plot:
            continue
        marks = (
            plot[marker.price_column]
            .where(plot[marker.column].fillna(False).astype(bool))
            * marker.multiplier
        )
        if marks.notna().any():
            adds.append(
                mpf.make_addplot(
                    marks,
                    type="scatter",
                    marker=marker.marker,
                    markersize=marker.size,
                    color=marker.color,
                )
            )
            legend_handles.append(
                Line2D(
                    [0], [0], marker=marker.marker, color=CHART_BG,
                    label=marker.label, markerfacecolor=marker.color,
                    markersize=max(6, marker.size ** .5),
                )
            )
    strategy_info = {} if h2 or mtr else signal_context(strategy, frame, payload)
    owns_levels = not h2 and not structure_unavailable and owns_risk_lines(strategy_type)
    risk_levels = []
    lines, line_colors, styles = [], [], []
    new_h2_pricing = h2 and str(payload.get('pricing_basis', '')).startswith('gap-floor-sl-2r-')
    h2_levels = (("entry", TARGET, ":"), ("stop", STOP, "-."),
                 ("sl1_plan_price", ANNOTATION, ":"), ("target", TARGET, "--"),
                 ("mm_target", ANNOTATION, "--")) if new_h2_pricing else (
                 ("entry", TARGET, ":"), ("stop", STOP, "-."), ("mm_target", TARGET, "--"))
    levels = h2_levels if h2 else (
        ("stop", STOP, "-."), ("target", TARGET, "--"))
    for key, color, dash in levels:
        if h2 and key != 'mm_target' and payload.get('pending_state') != 'PENDING':
            continue
        if payload.get(key) is not None and float(payload[key]) > 0:
            value = float(payload[key])
            risk_levels.append(value)
            if not owns_levels:
                lines.append(value)
                line_colors.append(color)
                styles.append(dash)
    for mark in research_overlay:
        if mark['date'] <= str(visible.date.iloc[-1])[:10]:
            value = float(mark['price'])
            risk_levels.append(value)
            lines.append(value)
            line_colors.append(mark.get('color', ANNOTATION))
            styles.append('--')
    for level in holding_levels:
        if level.get('price') is not None:
            risk_levels.append(float(level['price']))
            lines.append(float(level['price']))
            line_colors.append(level['color'])
            styles.append(level['style'])
    kwargs = {}
    if show_volume:
        volumes, partial = display_volumes(visible)
        # plot has a DatetimeIndex; assign positionally, not by source labels.
        plot['volume'] = volumes.to_numpy()
        if not volumes.gt(0).any():
            # mplfinance normally infers its axis from finite heights. Keep a
            # real, empty/zero volume pane without inventing a positive bar.
            kwargs['volume_ylim'] = (0, 1)
    if adds:
        kwargs["addplot"] = adds
    if lines:
        kwargs["hlines"] = dict(hlines=lines, colors=line_colors, linestyle=styles, linewidths=1)
    # 远离当前价格区间的止损/目标仍显示在参数框中，但不再把整段 K 线
    # 压缩到图角。接近当前行情的价位线会纳入可视范围。
    price_low = float(plot["low"].min())
    price_high = float(plot["high"].max())
    price_span = max(price_high - price_low, abs(price_high) * .02, .01)
    view_low = price_low - price_span * .06
    view_high = price_high + price_span * .06
    if h2:
        view_low = price_low - price_span * .12
        view_high = price_high + price_span * .18
    for level in risk_levels:
        holding_level = any(mark.get('price') == level for mark in holding_levels)
        if holding_level or price_low - price_span * .18 <= level <= price_high + price_span * .18:
            view_low = min(view_low, level - price_span * .02)
            view_high = max(view_high, level + price_span * .02)
    center, half = (view_low+view_high)/2, (view_high-view_low)/2 * price_scale
    view_low, view_high = center-half, center+half
    kwargs["ylim"] = (view_low, view_high)
    fig = None
    try:
        fig, axes = mpf.plot(
            plot,
            type="candle",
            style=style,
            volume=show_volume,
            panel_ratios=(7, 1) if show_volume else (1,),
            title=dict(title=title, fontsize=9 if size[0]<1000 else 12) if size else title,
            ylabel="",
            figsize=(max(100, size[0])/110, max(100, size[1])/110) if size else (12.2, 7.5),
            tight_layout=True,
            returnfig=True,
            **kwargs,
        )
        ax = axes[0]
        for level in holding_levels:
            value = level.get('price')
            if value is not None and view_low <= value <= view_high:
                ax.text(.015, value, f"{level['label']} {level['value']:.4f}",
                        transform=ax.get_yaxis_transform(), color=level['color'],
                        fontsize=8 * replay_label_scale,
                        va='top' if value > view_high - (view_high-view_low)*.08 else 'bottom',
                        bbox=dict(facecolor=CHART_BG, edgecolor='none', alpha=.8), clip_on=True)
        if size:
            # Reserve coordinate-label pixels, not a percentage of a large
            # monitor. Both panels share the same edges and retain 7:1 height.
            width, height = max(100, size[0]), max(100, size[1])
            left, right = 8/width, 1-min(64, width*.3)/width
            bottom, top = min(48, height*.2)/height, 1-min(30, height*.15)/height
            if mtr:
                top = 1-min(100, height*.25)/height  # Keep the facts above candles and nodes.
            volume_height = (top-bottom)/8 if show_volume else 0
            for text in fig.texts:
                text.set_position(((left+right)/2, 1-4/height))
                text.set_verticalalignment('top')
        for index, axis in enumerate(axes):
            if size:
                is_price = index < 2
                axis.set_position([left, bottom+volume_height if is_price else bottom,
                                   right-left, (top-bottom-volume_height) if is_price else volume_height])
            axis.set_facecolor(CHART_BG)
            axis.tick_params(colors=MUTED, labelsize=8)
            for spine in axis.spines.values():
                spine.set_color(BORDER)
        if mtr:
            ax.set_xlim(-.5, len(plot)+12)  # Same observation space as the interactive chart.
            if not size:
                for axis in axes[:2]:
                    position = axis.get_position()
                    top = min(position.y1, 1-90/(fig.get_figheight()*fig.dpi))
                    axis.set_position([position.x0, position.y0, position.width, top-position.y0])
        if h2:
            from .h2_chart import draw_h2
            draw_h2(ax, plot, payload)
        open_gap_count = 0
        annotate = getattr(strategy, "annotate_chart", None)
        if not h2 and not mtr and not structure_unavailable and callable(annotate):
            previous = {id(artist) for artist in [*ax.lines, *ax.collections, *ax.patches]}
            result = annotate(
                ax,
                strategy_plot,
                strategy_type,
                **annotation_kwargs(payload, strategy_info),
            )
            if isinstance(result, int):
                open_gap_count = result
            restyle_strategy_annotations(ax, strategy_type, previous)
            if strategy_type in GAP_STRATEGIES and 'GAP_H2' not in strategy_type:
                for text in list(ax.texts):
                    if text.get_text() == 'H2':
                        text.remove()
        facts = [] if h2 else info_panel_lines(
            payload, strategy_info, frame, open_gap_count=open_gap_count
        )
        if mtr:
            facts = mtr_vectors['facts']
        if structure_unavailable:
            facts.append('原信号结构待核对（保留归档计划价格）')
        if facts:
            ax.text(
                .02,
                1.02 if mtr else .965,
                "\n".join(facts),
                transform=ax.transAxes,
                fontsize=8,
                color=TEXT,
                va="bottom" if mtr else "top",
                bbox=dict(
                    boxstyle="round,pad=.28",
                    facecolor=CONTROL_BG,
                    alpha=.94,
                    edgecolor=BORDER,
                ),
            )
        if mtr:
            from .mtr_chart import draw_mtr
            draw_mtr(ax, visible, mtr_vectors, decimals)
        h2_labels = (("stop", "SL", STOP), ("sl1_plan_price", "SL1", ANNOTATION),
                     ("target", "2R", TARGET), ("mm_target", "MM", ANNOTATION)) if new_h2_pricing else (
                     ("stop", "SL1", STOP), ("mm_target", "MM / TP", TARGET))
        labels = h2_labels if h2 else (
            ("stop", "SL", STOP), ("target", "TP1", TARGET))
        h2_label_offsets = {}
        if new_h2_pricing:
            visible_levels = sorted(
                ((key, float(payload[key])) for key, _label, _color in h2_labels
                 if payload.get(key) is not None and view_low <= float(payload[key]) <= view_high),
                key=lambda item: item[1], reverse=True,
            )
            groups = []
            for item in visible_levels:
                if (not groups or
                        groups[-1][-1][1] - item[1] >= (view_high - view_low) * .018):
                    groups.append([item])
                else:
                    groups[-1].append(item)
            for group in groups:
                if len(group) > 1:
                    for index, (key, _value) in enumerate(group):
                        h2_label_offsets[key] = (len(group) - 1 - 2 * index) * 6
        for key, label, color in labels:
            if owns_levels:
                continue
            if payload.get(key) is not None and float(payload[key]) > 0:
                value = float(payload[key])
                if value > view_high:
                    ax.text(
                        .99, .985, f"{label}↑ {value:.{decimals}f}", transform=ax.transAxes,
                        ha="right", va="top", color=color, fontsize=8,
                    )
                elif value < view_low:
                    ax.text(
                        .99, .015, f"{label}↓ {value:.{decimals}f}", transform=ax.transAxes,
                        ha="right", va="bottom", color=color, fontsize=8,
                    )
                else:
                    offset = h2_label_offsets.get(key)
                    if offset is None:
                        ax.text(
                            .99, value, f"{label}: {value:.{decimals}f}",
                            transform=ax.get_yaxis_transform(), ha="right", va="bottom",
                            color=color, fontsize=8,
                        )
                    else:
                        ax.annotate(
                            f"{label}: {value:.{decimals}f}",
                            xy=(.99, value), xycoords=ax.get_yaxis_transform(),
                            xytext=(0, offset), textcoords="offset points",
                            ha="right", va="bottom" if offset > 0 else "top",
                            color=color, fontsize=8,
                        )
        if legend_handles:
            legend = ax.legend(
                handles=legend_handles,
                loc="lower left",
                framealpha=.9,
                fontsize=8,
            )
            legend.get_frame().set_facecolor(CONTROL_BG)
            legend.get_frame().set_edgecolor(BORDER)
            for label in legend.get_texts():
                label.set_color(TEXT)
        dates = visible.date.astype(str).str[:10].tolist()
        if strategy_type == 'WDP-R1' and payload.get('wdp'):
            from .wdp_chart import draw_static
            draw_static(ax, dates, payload['wdp'])
        for mark in research_overlay:
            if mark['date'] > str(visible.date.iloc[-1])[:10]:
                continue
            value = float(mark['price'])
            caption = f"{mark['label']} {value:.{decimals}f}"
            if view_low <= value <= view_high:
                ax.text(.01, value, caption, transform=ax.get_yaxis_transform(),
                        color=ANNOTATION, fontsize=9, va='bottom',
                        bbox=dict(facecolor=CHART_BG, edgecolor='none', alpha=.9))
            else:
                ax.text(.01,.025,caption + (' ↓' if value < view_low else ' ↑'),
                        transform=ax.transAxes,color=ANNOTATION,fontsize=9)
            if mark['date'] in dates and mark.get('anchor_price') is not None:
                x = dates.index(mark['date'])
                ax.annotate('候选 C', (x, mark['anchor_price']), xytext=(-30,-35),
                            textcoords='offset points',color=ANNOTATION,fontsize=9,
                            bbox=dict(facecolor=CHART_BG,edgecolor='none'),
                            arrowprops=dict(arrowstyle='->',color=ANNOTATION,linestyle='--'))
        for event in replay_events:
            if event['date'] not in dates or event.get('price') is None:
                continue
            x = dates.index(event['date'])
            label = event.get('label') or {'trigger': 'Trigger', 'fill': 'Fill', 'exit': 'Exit'}.get(event['kind'])
            if label:
                dx, dy = {'trigger': (-26, -34), 'fill': (20, -58), 'exit': (-12, -38)}.get(event['kind'], (-26, -22))
                candidate = event.get('event_source') == 'C'
                if candidate:
                    dx, dy = 26, abs(dy)
                if holding_levels:
                    # Keep the real fill arrow inside the price panel after
                    # wide targets expand its range; never move its anchor.
                    dy = abs(dy) if event['price'] < (view_low+view_high)/2 else -abs(dy)
                if x >= len(dates) - 4:
                    dx = min(dx, -18)
                ax.annotate(label, xy=(x, event['price']),
                            xytext=(dx * replay_label_scale, dy * replay_label_scale),
                            textcoords='offset points', ha='center', color=TEXT,
                            fontsize=8 * replay_label_scale,
                            bbox=dict(facecolor=CONTROL_BG, edgecolor=BORDER, alpha=.9),
                            arrowprops=dict(arrowstyle='->' if holding_levels else '-', color=ANNOTATION,
                                            shrinkB=4 if event.get('event_source') else 0,
                                            linestyle='--' if candidate else '-'))
        buf = io.BytesIO()
        # Default charts use a tight PNG crop. Retain its origin so mouse
        # coordinates remain correct when that image is later fitted to a slot.
        fig.canvas.draw()
        crop = fig.get_tightbbox(fig.canvas.get_renderer()).padded(.02) if not size else None
        factor = 110 / fig.dpi
        crop_x, crop_y = (crop.x0*110, crop.y0*110) if crop else (0, 0)
        fig.savefig(
            buf,
            format="png",
            dpi=110,
            bbox_inches=None if size else "tight",
            pad_inches=.02,
            facecolor=CHART_BG,
        )
        buf.seek(0)
        image = Image.open(buf).copy()
        box = ax.get_window_extent()
        volume_box = axes[2].get_window_extent() if show_volume else box
        candles = visible[['date', 'open', 'high', 'low', 'close']].to_dict('records')
        if show_volume:
            for candle, volume, is_partial in zip(candles, volumes, partial):
                candle.update(volume=float(volume), volume_partial=bool(is_partial))
        image.info['replay_view'] = dict(total=len(frame), bars=len(visible), offset=len(frame)-end,
            price_x=(box.x0*factor-crop_x, box.x1*factor-crop_x),
            price_y=(image.height-(box.y1*factor-crop_y), image.height-(box.y0*factor-crop_y)),
            plot_y=(image.height-(box.y1*factor-crop_y), image.height-(volume_box.y0*factor-crop_y)),
            candle_x=[float(ax.transData.transform((i, 0))[0])*factor-crop_x for i in range(len(plot))],
            candles=candles,
            volume_y=(image.height-(volume_box.y1*factor-crop_y),
                      image.height-(volume_box.y0*factor-crop_y)) if show_volume else None,
            decimals=decimals, price_bounds=(view_low, view_high),
            ema_label=f"EMA {options.get('ema_length', 20)}",
            ema_values=ema.to_numpy(dtype=float, na_value=float('nan')).tolist() if ema is not None else [])
        return image
    finally:
        if fig is not None:
            plt.close(fig)
