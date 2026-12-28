/* Gann fan/box: two manual anchors. Anchor-relative scale only: the anchor
   difference defines the 1x1 slope in price per bar; it is not a fixed
   time/price ratio, and switching timeframe changes the fan angle. */
(() => {
  'use strict';
  const labels = {gannFan: '江恩扇', gannBox: '江恩箱'};
  // Same tables as workbench/gann.py; tests/chart_gann.cjs pins them together.
  const fanRatios = [[1/8,'1x8'],[1/4,'1x4'],[1/3,'1x3'],[1/2,'1x2'],[1,'1x1'],
                     [2,'2x1'],[3,'3x1'],[4,'4x1'],[8,'8x1']];
  const boxRatios = [0, .25, .382, .5, .618, .75, 1];
  const valid = p => p && Number.isFinite(p.index) && Number.isFinite(p.value) && p.value > 0;

  function fanGeometry(a, b) {
    if (!valid(a) || !valid(b) || a.index === b.index) return [];
    const slope = (b.value - a.value) / (b.index - a.index);
    return fanRatios.map(([ratio, label]) => ({
      ratio, label, priceAt: x => a.value + ratio * slope * (x - a.index),
    }));
  }

  function boxGeometry(a, b) {
    if (!valid(a) || !valid(b)) return {horizontals: [], verticals: []};
    const xLo = Math.min(a.index, b.index), xHi = Math.max(a.index, b.index);
    const pLo = Math.min(a.value, b.value), pHi = Math.max(a.value, b.value);
    return {
      horizontals: boxRatios.map(r => pLo + r * (pHi - pLo)),
      verticals: boxRatios.map(r => xLo + r * (xHi - xLo)),
    };
  }

  // ctx style (color/width/dash/alpha) is set by drawUserObject before dispatch.
  function paint(ctx, view, object, draft, registerSegment, registerRect) {
    const {left, width, right, y, xGlobal, candleWidth} = view;
    const plotRight = width - right;
    const ax = xGlobal(object.a.index), ay = y(object.a.value);
    const bx = xGlobal(object.b.index), by = y(object.b.value);
    const baseAlpha = ctx.globalAlpha;
    if (object.type === 'gannFan') {
      const rays = fanGeometry(object.a, object.b);
      // Extend toward the side B sits on; reversed anchors fan leftwards.
      const endIndex = object.b.index >= object.a.index
        ? view.begin + (plotRight - xGlobal(view.begin)) / candleWidth
        : view.begin;
      const endX = xGlobal(endIndex);
      for (const ray of rays) {
        const endY = y(ray.priceAt(endIndex));
        ctx.save();
        if (ray.ratio !== 1) ctx.globalAlpha = baseAlpha * .55;
        ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(endX, endY); ctx.stroke();
        ctx.restore();
        if (!draft) registerSegment(object.id, ax, ay, endX, endY);
        if (Number.isFinite(endY)) {
          ctx.save(); ctx.setLineDash([]); ctx.font = '11px Segoe UI';
          ctx.textAlign = endX >= ax ? 'right' : 'left';
          ctx.fillText(ray.label, endX + (endX >= ax ? -4 : 4), endY - 4);
          ctx.restore();
        }
      }
      if (!rays.length && !draft) registerSegment(object.id, ax, ay, bx, by);
    } else if (object.type === 'gannBox') {
      const {horizontals, verticals} = boxGeometry(object.a, object.b);
      const x1 = Math.min(ax, bx), x2 = Math.max(ax, bx);
      const y1 = Math.min(ay, by), y2 = Math.max(ay, by);
      for (const price of horizontals) {
        const py = y(price);
        ctx.beginPath(); ctx.moveTo(x1, py); ctx.lineTo(x2, py); ctx.stroke();
        if (!draft) registerSegment(object.id, x1, py, x2, py);
      }
      for (const index of verticals) {
        const px = xGlobal(index);
        ctx.beginPath(); ctx.moveTo(px, y1); ctx.lineTo(px, y2); ctx.stroke();
        if (!draft) registerSegment(object.id, px, y1, px, y2);
      }
      if (!draft) registerRect(object.id, x1, y1, x2, y2);
    }
  }

  const api = {labels, fanRatios, boxRatios, fanGeometry, boxGeometry, paint,
               isTool: k => Object.hasOwn(labels, k)};
  if (typeof window !== 'undefined') window.AplusGann = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
