// Mount the real panel with controlled time, viewport and deferred transport.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const React = require('react');
const { create, act } = require('react-test-renderer');
const swc = require('next/dist/build/swc');

const requests = [];
const storage = new Map();
let timer;
let scroll;
let visible = 'First fixture passage';
const moduleExports = {};
const apiFetch = (path, options) => new Promise(resolve => {
  assert.equal(path, '/api/knowledge-notes/related');
  requests.push({ ...JSON.parse(options.body), finish: result => resolve({ ok: true, json: async () => result }) });
});
const code = swc.transformSync(fs.readFileSync('src/components/RelatedNotes.js', 'utf8'), {
  filename: 'RelatedNotes.js', jsc: { parser: { syntax: 'ecmascript', jsx: true },
    transform: { react: { runtime: 'classic' } }, target: 'es2020' }, module: { type: 'commonjs' },
}).code;
vm.runInNewContext(code, {
  React, exports: moduleExports, console, innerHeight: 600, document: { activeElement: null },
  localStorage: { getItem: k => storage.get(k), setItem: (k, v) => storage.set(k, v) },
  window: { addEventListener: (_, cb) => { scroll = cb; }, removeEventListener: () => {} },
  requestAnimationFrame: cb => cb(), cancelAnimationFrame() {},
  setTimeout: cb => { timer = cb; }, clearTimeout: () => { timer = null; },
  require: id => id === 'react' ? React : id === 'framer-motion' ? { motion: { div: 'div' } }
    : { apiFetch, isTauriRuntime: () => true },
});
const element = source => React.createElement(moduleExports.default, { key: source, source });
const createNodeMock = () => ({
  contains: () => false, getBoundingClientRect: () => ({ bottom: 40 }),
  querySelectorAll: () => [{ textContent: visible, getBoundingClientRect: () => ({ top: 60, bottom: 100 }) }],
});
const ready = path => ({ state: 'ready', matches: [{ path, line: 3, excerpt: 'excerpt',
  reason: ['walk', 'evening'], passage: 'full passage' }] });

(async () => {
  let root;
  const tree = () => JSON.stringify(root.toJSON());
  const fire = () => act(async () => timer());
  await act(async () => { root = create(element('Journal/A.md'), { createNodeMock }); });
  await fire();
  assert.equal(requests[0].passage, visible);
  visible = 'Second fixture passage';
  await act(async () => scroll({}));
  await fire();
  await act(async () => requests[0].finish(ready('obsolete.md')));
  assert.doesNotMatch(tree(), /obsolete/);
  assert.equal(requests[1].passage, visible);
  const response = ready('Library/Guide.md');
  response.matches.push({ path: 'Library/Other.md', line: 7, similarity: 0.725,
    reason: [], excerpt: 'similar excerpt', passage: 'original wording' });
  await act(async () => requests[1].finish(response));
  assert.match(tree(), /Shared topics.*Local semantic match.*original wording/);
  assert.match(tree(), /Guide.md.*excerpt.*full passage/);
  await act(async () => root.update(element('Library/B.md')));
  assert.doesNotMatch(tree(), /Guide.md/);
  await fire();
  await act(async () => root.update(element('Library/C.md')));
  await act(async () => requests[2].finish(ready('old-note.md')));
  assert.doesNotMatch(tree(), /old-note/);
  await fire();
  await act(async () => requests[3].finish({ state: 'stale' }));
  assert.match(tree(), /Index out of date/);
  await act(async () => root.root.findAllByType('button')[0].props.onClick());
  await act(async () => root.update(element('Library/D.md')));
  assert.equal(root.root.findByType('button').props['aria-pressed'], false);
  assert.equal(timer, null);
  await act(async () => root.unmount());
  console.log('Related notes: viewport, late responses, source switching, stale index and persistent opt-out passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
