/* Exercise the production editing and save handlers in isolated chart sessions. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '../docs/prototypes/tv-workspace');
const interactions = fs.readFileSync(path.join(root, 'prototype-interactions.js'), 'utf8');
const menuStart = interactions.indexOf("document.querySelectorAll('[data-template-action]')");
const menuSource = interactions.slice(menuStart, interactions.indexOf('\n}));', menuStart) + 5);

function loadHandler(chart, name) {
  const start = interactions.indexOf(`function ${name}(`);
  vm.runInContext(interactions.slice(start, interactions.indexOf('\n}', start) + 2), chart);
}

function openChart(object, drawingTemplates = {}) {
  const saved = [];
  const status = {};
  const buttons = Object.fromEntries(['save', 'apply'].map(action => [action, {
    dataset: {templateAction: action}, addEventListener(_, handler) {this.click = handler;}
  }]));
  let modalOpen = false;
  const modal = {classList: {contains: () => modalOpen, toggle() {}}, contains: () => false, dataset: {}};
  const chart = vm.createContext({
    structuredClone, chartBoot: {production: true}, drawingTemplates, userObjects: [object],
    toolNames: {fib: '回撤', channel: '平行通道', trend: '趋势线'},
    chartCoordinates: {capture() {}}, bars: [], activeTimeframeUnit: 'daily',
    replayActive: false, viewCount: 204, viewOffset: 0, priceZoom: 1, priceCenterOffset: 0,
    bridgeRevision: 0, bridgeSaveChain: Promise.resolve(), bridgeSaveFailed: false,
    objectSettingsHistory: null, objectSettingsSnapshot: null, undoStack: [], indicatorUndoStack: [],
    indicatorSettings: {}, magnetEnabled: false, drawingsVisible: true,
    patternTool: () => null, objectAtSelection: () => object, showToast() {},
    openWorkspaceModal() {modalOpen = true;}, closeWorkspaceModal() {modalOpen = false;},
    renderToolSpecificSettings() {}, renderCoordinateSettings() {}, renderVisibilitySettings() {},
    updateObjectTree() {}, updateUndoButtons() {}, renderWorkspace() {},
    document: {querySelectorAll: () => Object.values(buttons), querySelector: id => ({
      '#favoriteTools': {style: {}}, '#templateMenu': {classList: {remove() {}}}, '.save-state': status,
      '#objectModal': modal, '#objectModalTitle': {}, '#objectNameInput': {}
    })[id]},
    window: {pywebview: {api: {save_state(state, revision) {
      saved.push(state);
      return Promise.resolve({revision: revision + 1});
    }}}}
  });
  vm.runInContext(fs.readFileSync(path.join(root, 'drawing-settings.js'), 'utf8'), chart);
  Object.assign(chart, {configureDrawingTabs() {}, renderDrawingTextSettings() {}});
  for (const name of ['savePrototypeState', 'rememberObjects', 'openObjectSettings',
    'closeObjectSettings', 'commitObjectSetting']) loadHandler(chart, name);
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
      buttons.save.click();
      await chart.bridgeSaveChain;
      return saved.at(-1);
    },
    async applyTemplateInSettings({before, after, cancel = false} = {}) {
      chart.openObjectSettings();
      const set = (target, key, value) => chart.commitObjectSetting(target, key, value);
      before?.(object, set);
      buttons.apply.click();
      after?.(object, set);
      chart.closeObjectSettings(cancel);
      await chart.bridgeSaveChain;
      return saved;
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
  const templateApplications = {};
  for (const [mode, options] of Object.entries({confirm: {}, cancel: {cancel: true}, edit: {
    before: (item, set) => set(item, 'dash', 'dotted'), after: (item, set) => set(item, 'width', 2)
  }})) {
    const chart = openChart({...drawing, type: 'trend', color: '#9900ff', width: 3, dash: 'dashed'},
      structuredClone(oldTemplate.templates));
    templateApplications[mode] = await chart.applyTemplateInSettings(options);
  }
  const channel = {...drawing, type: 'channel', c: {index: 0, value: 10}};
  const channelTemplate = {channel: {color: '#336699', width: 1,
    channelLevels: [0, .2, .3, .5, .75, 1, 1.25].map(value => ({value, enabled: true, color: '#336699', width: 1}))}};
  const latestChannelStyle = await openChart({...channel}).edit(item => {item.color = '#ff0000'; item.width = 4;});
  const channelTemplateApplication = await openChart(channel, channelTemplate).applyTemplateInSettings({
    after: (item, set) => set(item.channelLevels[1], 'width', 3)
  });
  process.stdout.write(JSON.stringify({windows, legacyStyle, latestStyle, oldTemplate, templateApplications,
    latestChannelStyle, channelTemplateApplication}));
}

main().catch(error => {console.error(error); process.exitCode = 1;});
