// Each group counts distinct notes with identical queue keys and existing sectors.
export function previewMappings(groups, draft) {
  let gain = 0, shared = 0, conflicts = 0;
  const details = [];
  for (const { keys, sectors, count } of groups) {
    const chosen = keys.filter(key => draft.has(key));
    if (!chosen.length) continue;
    if (!sectors.length) gain += count;
    if (chosen.length > 1) shared += count;
    const first = draft.get(chosen[0]);
    const mismatch = chosen.some(key => draft.get(key).join() !== first.join()) ||
      sectors.some(tag => !first.includes(tag));
    if (mismatch) conflicts += count;
    if (mismatch || chosen.length > 1) {
      details.push({ chosen, count, sectors, mismatch });
    }
  }
  return { gain, shared, conflicts, details };
}
