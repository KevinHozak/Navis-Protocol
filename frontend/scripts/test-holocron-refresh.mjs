import assert from 'node:assert/strict';
import { createHolocronRefresh, isHolocronInputChange } from '../src/lib/holocronRefresh.mjs';

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
assert.equal(isHolocronInputChange({ path: 'Bridge/Holocron/Weekly/2026-W49.json' }), false);
assert.equal(isHolocronInputChange({ path: 'Bridge/Holocron/weekly_manifest.json' }), false);
assert.equal(isHolocronInputChange({ path: 'Journal\\2026\\11\\2026-11-30.md' }), true);
assert.equal(isHolocronInputChange({ path: 'Journal/2026/11/2026-11-30.md.backup' }), false);

let calls = 0;
let finish;
const refresh = createHolocronRefresh(() => {
  calls++;
  return new Promise((resolve) => { finish = resolve; });
}, 10);
refresh.start();
for (let i = 0; i < 20; i++) {
  refresh.onChange({ path: 'Bridge/Holocron/Weekly/2026-W49.json' });
}
await wait(25);
assert.equal(calls, 1, 'generated output must not trigger another refresh');
for (let i = 0; i < 20; i++) refresh.onChange({ path: 'Journal/2026/11/2026-11-30.md' });
await wait(25);
assert.equal(calls, 1, 'refreshes must not overlap');
finish();
await wait(25);
assert.equal(calls, 2, 'a burst during a refresh should cause one follow-up');
finish();
refresh.stop();
refresh.onChange({ path: 'Journal/2026/11/2026-11-30.md' });
await wait(25);
assert.equal(calls, 2, 'stopped refreshes must stay stopped');
console.log('Holocron refresh feedback and burst handling passed.');
