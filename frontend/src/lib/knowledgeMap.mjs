export const title = node => node.path.split('/').pop().replace(/\.md$/i, '');
export const initial = { sector: '', start: '', end: '', query: '' };
export const origin = { zoom: 1, x: 0, y: 0 };
const palette = ['#5eead4', '#c4b5fd', '#fca5a5', '#7dd3fc', '#bef264', '#f9a8d4'];

export function connectionLabel(edge) {
  if (edge.linkedFrom.length) return 'Wikilink';
  const topics = edge.topics.join(' · ');
  return edge.basis === 'title' ? 'Shared title terms · ' + topics : topics;
}

export function explanation(edge) {
  const source = edge.basis === 'title' ? 'Library titles' : 'note bodies';
  const collections = new Set([edge.a, edge.b].map(n => n.path.split('/')[0].toLowerCase()));
  const lead = collections.size > 1 ? 'Journal and Library' : 'These notes';
  return lead + ' share terms in their ' + source + '.';
}

export const dismissalKey = 'navis.map.dismissed.v1';
export function readDismissals(storage) {
  const ids = JSON.parse(storage.getItem(dismissalKey) ?? '[]');
  if (!Array.isArray(ids) || !ids.every(id => typeof id === 'string' && /^[a-f0-9]{64}$/.test(id))) {
    throw new Error('Invalid map preferences');
  }
  return new Set(ids);
}

export function layout(data, filters, dismissed = new Set()) {
  const nodes = [], lookup = new Map();
  const query = filters.query.toLowerCase().trim();
  data.nodes.forEach((note, id) => {
    if (filters.sector === 'untagged' ? note.tags.length : filters.sector && !note.tags.includes(filters.sector)) return;
    if ((filters.start && note.date < filters.start) || (filters.end && note.date > filters.end)) return;
    const label = data.clusters[note.group]?.join(' · ') || '';
    if (query && !(note.path + ' ' + label).toLowerCase().includes(query)) return;
    const node = { ...note, id, label, edges: [] };
    nodes.push(node);
    lookup.set(id, node);
  });
  const edges = [], hidden = [];
  for (const edge of data.edges) {
    const a = lookup.get(edge.a), b = lookup.get(edge.b);
    if (!a || !b) continue;
    const connection = { ...edge, a, b };
    if (!edge.linkedFrom.length && edge.dismissalId && dismissed.has(edge.dismissalId)) {
      hidden.push({ ...connection, dismissed: true });
      continue;
    }
    a.edges.push(connection);
    b.edges.push(connection);
    edges.push(connection);
  }
  // Stable, non-overlapping cells. Keep singletons separate from linked notes.
  const groups = new Map();
  for (const node of nodes) {
    const key = !node.edges.length ? 'isolated' : node.group < 0 ? 'other' : node.group;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(node);
  }
  const cells = [];
  const entries = [...groups].sort(([a], [b]) => Number(typeof a === 'string') - Number(typeof b === 'string'));
  for (const [key, members] of entries) {
    const label = key === 'isolated' ? 'No visible connections' : key === 'other' ? 'Other connections' : members[0].label;
    const color = typeof key === 'string' ? '#94a3b8' : palette[cells.length % palette.length];
    for (let i = 0; i < members.length; i += 48) {
      cells.push({ label, color, members: members.slice(i, i + 48) });
    }
  }
  const cols = Math.max(1, Math.ceil(Math.sqrt(cells.length)));
  const rows = Math.max(1, Math.ceil(cells.length / cols));
  cells.forEach((cell, i) => {
    const count = Math.min(cols, cells.length - Math.floor(i / cols) * cols);
    cell.x = ((i % cols) - (count - 1) / 2) * 370;
    cell.y = (Math.floor(i / cols) - (rows - 1) / 2) * 280;
    const n = cell.members.length;
    cell.members.forEach((node, j) => {
      const angle = n <= 6 ? Math.PI * 2 * j / n : 2.39996 * j;
      const radius = n === 1 ? 0 : n <= 6 ? 76 : 108 * Math.sqrt((j + 0.5) / n);
      node.x = cell.x + Math.cos(angle) * radius * 1.2;
      node.y = cell.y + Math.sin(angle) * radius * 0.88 + 4;
      node.color = cell.color;
      node.label = cell.label;
    });
  });
  return { cells, nodes, edges, hidden, width: cols * 370, height: rows * 280 };
}

export function hit(map, x, y, scale) {
  let distance = Math.max(8, 9 / scale), result = null;
  for (const node of map.nodes) {
    const d = Math.hypot(x - node.x, y - node.y);
    if (d < distance) { result = node; distance = d; }
  }
  if (result) return result;
  distance = 6 / scale;
  for (const edge of map.edges) {
    const { a, b } = edge;
    const dx = b.x - a.x, dy = b.y - a.y;
    const t = Math.max(0, Math.min(1, ((x - a.x) * dx + (y - a.y) * dy) / (dx * dx + dy * dy)));
    const d = Math.hypot(x - a.x - t * dx, y - a.y - t * dy);
    if (d < distance) { result = edge; distance = d; }
  }
  return result;
}
