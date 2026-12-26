/* Fib Channel (three anchors) and Fib Speed Resistance Fan (two anchors).
   Geometry mirrors workbench/fib_channel_fan.py; anchors are bar index/price. */
(() => {
  'use strict';
  const labels = {fibChannel: '斐波那契通道', fibFan: '斐波那契速度阻力扇'};
  const CHANNEL_LEVELS = [0, .382, .5, .618, .786, 1];
  const FAN_LEVELS = [.382, .5, .618];
  const isTool = k => Object.hasOwn(labels, k);
  const finitePoint = p => p && Number.isFinite(p.index) && Number.isFinite(p.value) && p.value > 0;

  // Lines through a + r*(c-a), parallel to a->b. Empty when degenerate.
  function channelLines(a, b, c) {
    if (![a, b, c].every(finitePoint)) return [];
    const dx = b.index - a.index, dy = b.value - a.value;
    const wx = c.index - a.index, wy = c.value - a.value;
    if (!dx && !dy) return [];
    if (dx * wy - dy * wx === 0) return []; // c on baseline: zero width
    return CHANNEL_LEVELS.map(ratio => ({
      ratio, index: a.index + ratio * wx, value: a.value + ratio * wy, dx, dy,
    }));
  }
  // Rays from a through (b.index, a.value + r*(b.value-a.value)).
  // The a->b trendline itself is not drawn, matching TV's speed lines.
  function fanRays(a, b) {
    if (![a, b].every(finitePoint) || a.index === b.index) return [];
    return FAN_LEVELS.map(ratio => ({
      ratio, index: b.index, value: a.value + ratio * (b.value - a.value),
    }));
  }

  function paint(ctx, view, object, draft = false) {
    const {left, width, right, y, xGlobal, candleWidth} = view;
    const plotRight = width - right;
    const xEnd = view.begin + (plotRight - xGlobal(view.begin)) / candleWidth;
    const xLeft = view.begin + (left - xGlobal(view.begin)) / candleWidth;
    ctx.save();
    ctx.strokeStyle = object.color || '#2962ff';
    ctx.fillStyle = object.color || '#2962ff';
    ctx.lineWidth = object.width || 2;
    ctx.globalAlpha = (draft ? .65 : 1) * (object.strokeAlpha ?? object.alpha ?? 1);
    ctx.setLineDash(dashPattern(object.dash));
    ctx.font = `${object.fibFontSize || 11}px sans-serif`;
    const showLevels = object.fibShowLevels !== false;
    const segment = (x1, v1, x2, v2, ratio) => {
      const px1 = xGlobal(x1), py1 = y(v1), px2 = xGlobal(x2), py2 = y(v2);
      if (![px1, py1, px2, py2].every(Number.isFinite)) return;
      ctx.beginPath(); ctx.moveTo(px1, py1); ctx.lineTo(px2, py2); ctx.stroke();
      if (!draft) registerSegment(object.id, px1, py1, px2, py2);
      if (showLevels) ctx.fillText(String(ratio), px1 + 4, py1 - 3);
    };
    if (object.type === 'fibChannel') {
      for (const line of channelLines(object.a, object.b, object.c)) {
        const at = index => line.value + (line.dy / line.dx) * (index - line.index);
        if (!line.dx) { // vertical baseline: lines are vertical segments
          segment(line.index, Math.min(object.a.value, object.b.value),
                  line.index, Math.max(object.a.value, object.b.value), line.ratio);
        } else {
          const start = Math.min(object.a.index, object.b.index);
          segment(start, at(start), xEnd, at(xEnd), line.ratio);
        }
      }
    } else if (object.type === 'fibFan') {
      // Extend along A->B: reversed anchors (B left of A) fan to the left.
      const end = object.b.index > object.a.index ? xEnd : xLeft;
      for (const ray of fanRays(object.a, object.b)) {
        const slope = (ray.value - object.a.value) / (ray.index - object.a.index);
        segment(object.a.index, object.a.value, end,
                object.a.value + slope * (end - object.a.index), ray.ratio);
      }
    }
    ctx.restore();
  }

  function style(object, host) {
    host.innerHTML = '<div class="tool-setting-stack">' +
      commonLineSettings(object, object.type === 'fibChannel' ? '通道线族' : '扇形线族') +
      '<label><input type="checkbox" data-fibfan-opt="fibShowLevels">显示比率标签</label>' +
      '<p class="notice">' + (object.type === 'fibChannel'
        ? '三锚点：基线两点加宽度一点，比率线过 A+r·(C−A) 且平行于基线。'
        : '两锚点：自起点向终点价格的 0.382 / 0.5 / 0.618 处引出射线。') + '</p></div>';
    bindDrawingStyle(host, object);
    const input = host.querySelector('[data-fibfan-opt]');
    input.checked = object.fibShowLevels !== false;
    input.addEventListener('change', () => {
      if (object.locked || indicatorSettings.lock_drawings) return;
      rememberObjects(); object.fibShowLevels = input.checked;
      savePrototypeState(); renderWorkspace('overlay');
    });
  }

  globalThis.AplusFibChannelFan = {labels, isTool, channelLines, fanRays, paint, style};
})();
