import assert from 'node:assert/strict';
import { label, period, ranked, timeline } from '../src/lib/topicTrends.mjs';

for (const span of [1, 3, 12]) {
  assert.equal(period('2025-12-31', span) + 1, period('2026-01-01', span));
}
assert.equal(label(period('2024-02-29', 1), 1), 'Feb 2024');
assert.equal(label(period('2025-04-01', 3), 3), 'Q2 2025');
assert.equal(label(period('2025-12-31', 12), 12), '2025');

const end = period('2026-03-01', 1);
const note = (date, topics, tags = []) => ({ date, topics, tags });
const nodes = [
  note('2025-09-30', ['garden']),
  note('2025-10-01', ['sleep', 'sleep', 'garden'], ['#area/self']),
  note('2025-12-31', ['garden']),
  note('2026-01-01', ['sleep'], ['#area/self']),
  note('2026-01-02', ['sleep']),
  note('2026-01-03', ['sleep']),
  note('2026-03-31', []),
  note('2026-04-01', ['garden']),
];
const data = timeline(nodes, 1, end, '');
assert.deepEqual(data.totals, [1, 0, 1, 3, 0, 1]);
assert.equal(data.early, 2);
assert.equal(data.late, 4);
const [up, down] = ranked(data.topics, '', 'up');
assert.deepEqual(up.hits, [1, 0, 0, 3, 0, 0]);
assert.equal(up.change, 25);
assert.equal(down.change, -100);
assert.equal(ranked(data.topics, '', 'down')[0].word, 'garden');
assert.equal(ranked(data.topics, 'SLEE', 'total').length, 1);
assert.equal(timeline(nodes, 1, end, '#area/self').topics[0].change, 0);
assert.equal(timeline(nodes, 1, end, 'untagged').notes.length, 4);
assert.equal(timeline(nodes.slice(3), 1, end, '').topics[0].change, null);
assert.equal(timeline([], 1, end, '').topics.length, 0);
