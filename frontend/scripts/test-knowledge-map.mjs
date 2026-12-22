import assert from 'node:assert/strict';
import { connectionLabel, explanation, readDismissals, layout, initial, hit, title } from '../src/lib/knowledgeMap.mjs';

const data = {
  nodes: ['Journal/day.md', 'Library/Guide.md', 'Library/Clay.md'].map((path, i) => ({
    path, date: '2026-12-1' + i, tags: i ? [] : ['#area/self'], group: i === 2 ? -1 : 0,
  })),
  edges: [{ a: 0, b: 1, topics: ['sleep'], linkedFrom: [] }],
  clusters: { 0: ['sleep'] },
};
const show = options => layout(data, { ...initial, ...options });
const map = show();
assert.deepEqual(map.cells.map(cell => cell.label), ['sleep', 'No visible connections']);
const [a, b] = map.nodes;
for (const scale of [0.5, 1, 5]) {
  assert.equal(hit(map, a.x, a.y, scale), a);
  assert.equal(hit(map, (a.x + b.x) / 2, (a.y + b.y) / 2, scale), map.edges[0]);
}
assert.deepEqual(show({ sector: '#area/self' }).nodes.map(title), ['day']);
assert.equal(show({ sector: 'untagged' }).edges.length, 0);
assert.equal(show({ start: b.date, end: b.date }).nodes[0].id, 1);
assert.equal(show({ query: 'SLEEP' }).edges.length, 1);
assert.equal(show({ query: 'missing' }).nodes.length, 0);
assert.deepEqual(show(), map);
const inferred = layout({ ...data, edges: [{ ...data.edges[0], basis: 'title',
  topics: ['orchard', 'irrigation', 'pumps'] }] }, initial).edges[0];
assert.equal(connectionLabel(inferred), 'Shared title terms · orchard · irrigation · pumps');
assert.equal(connectionLabel(map.edges[0]), 'sleep');
assert.equal(connectionLabel({ ...inferred, linkedFrom: [0] }), 'Wikilink');

const dismissalId = 'a'.repeat(64);
const suggested = { ...data, edges: [{ ...data.edges[0], dismissalId }] };
const preferences = readDismissals({ getItem: () => JSON.stringify([dismissalId]) });
const dismissed = layout(suggested, initial, preferences);
assert.equal(dismissed.edges.length, 0);
assert.equal(dismissed.nodes[0].edges.length, 0);
assert.equal(dismissed.hidden[0].dismissed, true);
assert.equal(layout(suggested, { ...initial, query: 'Journal' }, preferences).hidden.length, 0);
assert.equal(layout({ ...data, edges: [{ ...suggested.edges[0], linkedFrom: [1] }] }, initial, preferences).edges.length, 1);
assert.match(explanation(dismissed.hidden[0]), /Journal and Library.*note bodies/);
assert.match(explanation(inferred), /Library titles/);
preferences.clear();
assert.equal(layout(suggested, initial, preferences).edges.length, 1);
assert.throws(() => readDismissals({ getItem: () => '["invalid"]' }));
