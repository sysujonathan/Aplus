/* Exercise the production editing and save handlers in isolated chart sessions. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '../docs/prototypes/tv-workspace');
const interactions = fs.readFileSync(path.join(root, 'prototype-interactions.js'), 'utf8');
const saveStart = interactions.indexOf('function savePrototypeState(');
const saveSource = interactions.slice(saveStart, interactions.indexOf('\n}', saveStart) + 2);
const menuStart = interactions.indexOf("document.querySelectorAll('[data-template-action]')");
const menuSource = interactions.slice(menuStart, interactions.indexOf('\n}));', menuStart) + 5);

function openChart(object) {
  const saved = [];
  const status = {};
  const button = {dataset: {templateAction: 'save'}, addEventListener(_, handler) {this.click = handler;}};
  const chart = vm.createContext({
    structuredClone, chartBoot: {production: true}, drawingTemplates: {}, userObjects: [object],
    toolNames: {fib: '回撤', channel: '平行通道', trend: '趋势线'},
    chartCoordinates: {capture() {}}, bars: [], activeTimeframeUnit: 'daily',
    replayActive: false, viewCount: 204, viewOffset: 0, priceZoom: 1, priceCenterOffset: 0,
    bridgeRevision: 0, bridgeSaveChain: Promise.resolve(), bridgeSaveFailed: false,
    patternTool: () => null, objectAtSelection: () => object, showToast() {},
    document: {querySelectorAll: () => [button], querySelector: id => ({
      '#favoriteTools': {style: {}}, '#templateMenu': {classList: {remove() {}}}, '.save-state': status
    })[id]},
    window: {pywebview: {api: {save_state(state, revision) {
      saved.push(state);
      return Promise.resolve({revision: revision + 1});
    }}}}
  });
  vm.runInContext(fs.readFileSync(path.join(root, 'drawing-settings.js'), 'utf8'), chart);
  vm.runInContext(saveSource, chart);
  vm.runInContext(menuSource, chart);
  return {
    async edit(change) {
      const previous = structuredClone(object);
      change(object);
      chart.window.AplusDrawingStyles.remember(object, previous);
      await chart.savePrototypeState();
      return saved.at(-1);
    },
    async saveTemplate() {
      button.click();
      await chart.bridgeSaveChain;
      return saved.at(-1);
    }
  };
}

async function main() {
  const drawing = {id: 'style', color: '#336699', width: 1,
    a: {index: 0, value: 9}, b: {index: 2, value: 11}};
  const levels = [0, .5, 1].map(value => ({value, enabled: true, color: '#336699', width: 1}));
  const windows = {};
  for (const [type, field] of [['fib', 'fibLevels'], ['channel', 'channelLevels']]) {
    const object = {...drawing, type, [field]: levels};
    if (type === 'channel') object.c = {index: 0, value: 10};
    const [first, second] = [openChart(structuredClone(object)), openChart(structuredClone(object))];
    windows[type] = [
      await first.edit(item => {item[field][0].color = '#ff0000'; item[field][1].value = 0;}),
      await second.edit(item => {item[field][0].alpha = .5; item[field][1].width = 4;})
    ];
  }
  const legacy = openChart({...drawing, type: 'fib', fibLevels: structuredClone(levels.slice(0, 2))});
  const legacyStyle = await legacy.edit(item => {item.fibLevels[0].color = '#009900';});
  const oldTrend = openChart({...drawing, type: 'trend'});
  const newTrend = openChart({...drawing, type: 'trend'});
  const latestStyle = await newTrend.edit(item => {item.color = '#ff0000'; item.width = 4;});
  const oldTemplate = await oldTrend.saveTemplate();
  process.stdout.write(JSON.stringify({windows, legacyStyle, latestStyle, oldTemplate}));
}

main().catch(error => {console.error(error); process.exitCode = 1;});
