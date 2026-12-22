// A candidate still needs a fresh line preview and explicit approval.
export function linkReason(entry) {
  if (entry.kind === 'attachment') return 'attachment';
  if (entry.kind && entry.kind !== 'unresolved' && entry.kind !== 'ambiguous') return 'unsupported';
  return entry.ambiguous || entry.kind === 'ambiguous' ? 'ambiguous' : 'unresolved';
}

export function linkQueue(entries, filter = 'all') {
  const groups = { unresolved: [], ambiguous: [], unsupported: [], attachment: [] };
  for (const entry of entries) groups[linkReason(entry)].push(entry);
  const counts = Object.fromEntries(Object.entries(groups).map(([key, rows]) => [key, rows.length]));
  const rows = Object.entries(groups).flatMap(([key, group]) => {
    if (filter === 'all' || filter === key || (filter === 'informational' && key !== 'unresolved')) return group;
    return [];
  });
  return { counts, rows };
}

export const states = ['Open', 'Reviewed', 'Deferred', 'Dismissed'];
const valid = id => typeof id === 'string' && /^[a-f0-9]{32}$/.test(id);
export const storageKey = data => 'navis.health.v1.' + data.scopeId;

export function loadWorkspace(data, storage) {
  if (!valid(data.scopeId)) throw new Error('Unavailable scope');
  const saved = JSON.parse(storage.getItem(storageKey(data)) ?? '{"marks":{}}');
  if (!saved?.marks || typeof saved.marks !== 'object' || Array.isArray(saved.marks) ||
      !Object.entries(saved.marks).every(([id, state]) => valid(id) && states.includes(state))) {
    throw new Error('Invalid decisions');
  }
  if (saved.baseline && (!Number.isFinite(Date.parse(saved.baseline.date)) ||
      !Object.keys(data.findingIds).every(key => Array.isArray(saved.baseline.ids?.[key]) &&
        saved.baseline.ids[key].every(valid)))) throw new Error('Invalid assessment');
  return saved;
}

export function markFinding(workspace, id, state) {
  if (!valid(id) || !states.includes(state)) throw new Error('Invalid decision');
  const marks = { ...workspace.marks };
  if (state === 'Open') delete marks[id];
  else marks[id] = state;
  return { ...workspace, marks };
}

export function compareAssessment(data, baseline) {
  if (!baseline || data.missing) return null;
  return Object.fromEntries(Object.entries(data.findingIds).map(([key, ids]) => {
    const old = new Set(baseline.ids[key]);
    const added = new Set(ids.filter(id => !old.delete(id)));
    return [key, { added, gone: old.size }];
  }));
}

export function queue(data, category, options) {
  const { cause, reason, eligibility, state, marks, added, query } = options;
  const ready = new Set(data.repairable);
  const term = query.trim().toLowerCase();
  const entries = data[category].map((item, index) => ({
    item, cause: data.causes?.[index], id: data.findingIds[category][index], ready: category === 'links' && ready.has(index),
  }));
  const ordered = category === 'links' ? linkQueue(entries.map(row => ({
    ...row, kind: row.item.kind, ambiguous: row.item.ambiguous,
  })), reason).rows.sort((a, b) => Number(b.ready) - Number(a.ready)) : entries;
  return ordered.filter(row => {
    if (category === 'links' && cause && row.cause !== cause) return false;
    if (category === 'links' && eligibility !== 'all' && row.ready !== (eligibility === 'ready')) return false;
    if (state === 'New' ? !added?.has(row.id) : state !== 'All' && (marks[row.id] || 'Open') !== state) return false;
    const ids = category === 'links' ? [row.item.source] : category === 'duplicates' ? row.item : [row.item];
    return !term || ids.some(id => data.nodes[id].path.toLowerCase().includes(term));
  });
}
