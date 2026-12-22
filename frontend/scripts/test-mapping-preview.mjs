import assert from 'node:assert/strict';
import { previewMappings } from '../src/lib/mappingPreview.mjs';

const groups = [
  { keys: ['alpha'], sectors: [], count: 2 },
  { keys: ['alpha', 'beta'], sectors: [], count: 3 },
  { keys: ['beta'], sectors: [], count: 1 },
  { keys: ['beta'], sectors: ['home'], count: 4 },
  { keys: ['alpha', 'beta', 'gamma'], sectors: ['work'], count: 1 },
];
function check(draft, expected) {
  const { gain, shared, conflicts } = previewMappings(groups, new Map(Object.entries(draft)));
  assert.deepEqual([gain, shared, conflicts], expected);
}
check({}, [0, 0, 0]);
check({ beta: ['home'] }, [4, 0, 1]);
check({ alpha: ['home'], beta: ['home'] }, [6, 4, 1]);
check({ alpha: ['work'], beta: ['home'] }, [6, 4, 4]);
check({ alpha: ['work'], beta: ['self'], gamma: ['home'] }, [6, 4, 8]);
check({ alpha: ['home', 'work'], beta: ['home', 'work'] }, [6, 4, 0]);
console.log('Guided tag coverage and conflict previews passed.');
