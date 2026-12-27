'use strict';
// Frontend Gann geometry must match workbench/gann.py (anchor-relative scale:
// anchor difference defines the 1x1 slope in price per bar).
const assert = require('node:assert');
const gann = require('../docs/prototypes/tv-workspace/chart-gann.js');

assert.deepStrictEqual(gann.fanRatios.map(([, label]) => label),
  ['1x8', '1x4', '1x3', '1x2', '1x1', '2x1', '3x1', '4x1', '8x1']);
assert.deepStrictEqual(gann.boxRatios, [0, .25, .382, .5, .618, .75, 1]);

// A(0,10), B(10,20): slope 1 price/bar.
const rays = Object.fromEntries(gann.fanGeometry({index: 0, value: 10}, {index: 10, value: 20})
  .map(ray => [ray.label, ray.priceAt(20)]));
assert.strictEqual(rays['1x1'], 30);
assert.strictEqual(rays['2x1'], 50);
assert.strictEqual(rays['1x2'], 20);
assert.strictEqual(rays['8x1'], 170);
assert.strictEqual(rays['1x8'], 12.5);

// Degenerate anchors never throw.
assert.deepStrictEqual(gann.fanGeometry({index: 5, value: 10}, {index: 5, value: 20}), []);
assert.ok(gann.fanGeometry({index: 0, value: 10}, {index: 10, value: 10})
  .every(ray => ray.priceAt(99) === 10));
const reversed = gann.fanGeometry({index: 10, value: 20}, {index: 0, value: 10});
assert.strictEqual(reversed.find(ray => ray.label === '1x1').priceAt(-10), 0);

// Box A(0,10), B(10,30); reversed anchors give identical lines.
const box = gann.boxGeometry({index: 0, value: 10}, {index: 10, value: 30});
const approx = (actual, expected) => actual.length === expected.length &&
  actual.every((value, i) => Math.abs(value - expected[i]) < 1e-9);
assert.ok(approx(box.horizontals, [10, 15, 17.64, 20, 22.36, 25, 30]));
assert.ok(approx(box.verticals, [0, 2.5, 3.82, 5, 6.18, 7.5, 10]));
assert.deepStrictEqual(gann.boxGeometry({index: 10, value: 30}, {index: 0, value: 10}), box);
assert.deepStrictEqual(gann.boxGeometry(null, {index: 1, value: 2}),
  {horizontals: [], verticals: []});
console.log('chart_gann ok');
