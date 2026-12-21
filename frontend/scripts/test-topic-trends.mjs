import assert from 'node:assert/strict';
import { dateCoverage, resolveDate, label, period, ranked, timeline } from '../src/lib/topicTrends.mjs';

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

const library = dates => ({ ...note('2026-03-12', ['sleep']), folder: 'library', dates });
const created = value => ({ field: 'created', line: 2, date: value });
const candidates = [
  library({}),
  library({ created: [created('2020-03-01'), created('2021-03-01')] }),
  library({ created: [created('2018')] }),
  library({ created: [{ field: 'created', line: 8, mdy: '2020-02-03', dmy: '2020-03-02' }] }),
  library({ created: [created('2020-03-01'), created('2020-03')] }),
];
const coverage = dateCoverage(candidates, 'created', 'strict', 1, '');
assert.deepEqual(coverage.counts, { unknown: 1, conflict: 1, ambiguous: 1, 'year only': 1 });
assert.equal(coverage.dated.length, 1);
assert.equal(coverage.rows[1].date, null);
assert.match(coverage.rows[1].origin, /L2.*2020.*2021/);
assert.equal(dateCoverage(candidates, 'modified', 'strict', 1, '').dated.length, 5);
assert.equal(dateCoverage(candidates, 'acquired', 'strict', 1, '').dated.length, 0);
assert.equal(resolveDate(candidates[3], 'created', 'mdy', 1).date, '2020-02-03');
assert.equal(resolveDate(candidates[3], 'created', 'dmy', 1).date, '2020-03-02');
assert.equal(period(resolveDate(candidates[2], 'created', 'strict', 12).date, 12), 2018);
assert.deepEqual(timeline(coverage.dated, 1, period('2020-03-01', 1), '').totals, [0, 0, 0, 0, 0, 1]);
