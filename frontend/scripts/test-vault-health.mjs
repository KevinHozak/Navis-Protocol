import assert from 'node:assert/strict';
import { compareAssessment, linkQueue, loadWorkspace, markFinding, queue, storageKey } from '../src/lib/vaultHealth.mjs';

const attachment = { source: 0, line: 2, kind: 'attachment' };
const ambiguous = { source: 0, line: 2, ambiguous: true };
const candidate = { source: 0, line: 2, ambiguous: false };
const next = { source: 1, line: 1, ambiguous: false };
const unknown = { source: 2, line: 7, kind: 'unknown' };
const entries = Object.freeze([attachment, ambiguous, candidate, unknown, next]);
assert.deepEqual(linkQueue(entries), {
  counts: { unresolved: 2, ambiguous: 1, unsupported: 1, attachment: 1 },
  rows: [candidate, next, ambiguous, unknown, attachment],
});
assert.deepEqual(linkQueue(entries, 'unresolved').rows, [candidate, next]);
assert.deepEqual(linkQueue(entries, 'informational').rows, [ambiguous, unknown, attachment]);
assert.deepEqual(linkQueue(entries, 'ambiguous').rows, [ambiguous]);
assert.deepEqual(linkQueue([], 'all').rows, []);

const id = n => n.toString(16).padStart(32, '0');
const data = {
  scopeId: id(8), nodes: [{ path: 'Library/A.md' }, { path: 'Journal/B.md' }, { path: 'Library/C.md' }],
  links: entries, repairable: [4], causes: [1, 2, 3, 4, 3],
  findingIds: { links: entries.map((_, i) => id(i)), skipped: [id(7)] },
};
const options = { state: 'Open', reason: 'all', eligibility: 'all', marks: {}, query: '' };
const show = patch => queue(data, 'links', { ...options, ...patch }).map(row => row.id);
assert.deepEqual(show({}), [4, 2, 1, 3, 0].map(id));
assert.deepEqual(show({ eligibility: 'ready' }), [id(4)]);
assert.deepEqual(show({ eligibility: 'manual', reason: 'unresolved' }), [id(2)]);
assert.deepEqual(show({ cause: 3 }), [id(4), id(2)]);
assert.deepEqual(show({ query: 'journal' }), [id(4)]);
const baseline = { ids: { links: [id(0), id(1), id(9)], skipped: [id(7)] }, date: new Date().toISOString() };
const changes = compareAssessment(data, baseline);
assert.equal(changes.links.gone, 1);
assert.deepEqual(show({ state: 'New', added: changes.links.added }), [4, 2, 3].map(id));
assert.equal(compareAssessment({ ...data, missing: true }, baseline), null);
let workspace = { marks: {}, baseline };
for (const state of ['Reviewed', 'Deferred', 'Dismissed']) {
  workspace = markFinding(workspace, id(4), state);
  assert.deepEqual(show({ state, marks: workspace.marks }), [id(4)]);
  assert.equal(show({ marks: workspace.marks }).length, 4);
  assert.deepEqual(compareAssessment(data, workspace.baseline), changes);
}
assert.deepEqual(markFinding(workspace, id(4), 'Open').marks, {});
assert.throws(() => markFinding(workspace, id(1), 'Approve'));
assert.throws(() => loadWorkspace(data, { getItem: () => '{"marks":{"path":"Dismissed"}}' }));
assert.deepEqual(loadWorkspace(data, { getItem: () => JSON.stringify(workspace) }), workspace);
assert.notEqual(storageKey(data), storageKey({ ...data, scopeId: id(99) }));
assert.ok(!JSON.stringify(workspace).includes('Library'));
