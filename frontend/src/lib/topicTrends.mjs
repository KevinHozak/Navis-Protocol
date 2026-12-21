const months = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');

// Use calendar components directly. A date-only Journal entry must never
// slide into the preceding month when viewed in a different time zone.
export function period(day, span) {
  const [year, month] = day.split('-').map(Number);
  if (month === undefined && span === 12) return year;
  return Math.floor((year * 12 + month - 1) / span);
}

export function label(key, span) {
  const year = Math.floor(key * span / 12);
  const month = key * span % 12;
  if (span === 12) return String(year);
  return (span === 3 ? 'Q' + (month / 3 + 1) : months[month]) + ' ' + year;
}


// Resolve dates before period bucketing so unknown dates never enter a denominator.
export function resolveDate(node, basis, order, span) {
  if (node.folder === 'journal' || basis === 'modified') {
    return { status: 'dated', date: node.date,
      origin: node.folder === 'journal' ? 'Entry filename' : 'File modification time' };
  }
  const rows = node.dates?.[basis] || [];
  if (!rows.length) return { status: 'unknown', origin: 'No matching field' };
  const values = rows.map(row => row.date || row[order]);
  const origin = rows.map((row, i) => row.field + ' · L' + row.line + ' · ' +
    (values[i] || (row.mdy ? row.mdy + ' or ' + row.dmy : 'Unrecognized'))).join(' / ');
  const known = values.filter(Boolean).sort((a, b) => b.length - a.length);
  if (known.some(value => !known[0].startsWith(value))) return { status: 'conflict', origin };
  if (known.length !== rows.length) {
    return { status: rows.some(row => row.mdy && !row[order]) ? 'ambiguous' : 'unknown', origin };
  }
  if (known[0].length === 4 && span !== 12) return { status: 'year only', origin };
  return { status: 'dated', date: known[0], origin };
}

export function dateCoverage(collection, basis, order, span, sector) {
  const rows = [];
  const dated = [];
  const counts = { unknown: 0, conflict: 0, ambiguous: 0, 'year only': 0 };
  for (const node of collection) {
    if (sector === 'untagged' ? node.tags.length : sector && !node.tags.includes(sector)) continue;
    const evidence = resolveDate(node, basis, order, span);
    const row = { ...node, ...evidence, date: evidence.date ?? null };
    if (basis !== 'modified' && node.folder === 'library') row.line = node.dates?.[basis]?.[0]?.line;
    rows.push(row);
    if (row.status === 'dated') dated.push(row);
    else counts[row.status]++;
  }
  return { rows, dated, counts };
}

export function timeline(nodes, span, end, sector) {
  const totals = Array(6).fill(0);
  const counts = new Map();
  const notes = [];
  for (const node of nodes) {
    if (sector === 'untagged' ? node.tags.length : sector && !node.tags.includes(sector)) continue;
    const i = period(node.date, span) - end + 5;
    if (i < 0 || i > 5) continue;
    totals[i]++;
    notes.push({ node, i });
    for (const word of new Set(node.topics)) {
      if (!counts.has(word)) counts.set(word, Array(6).fill(0));
      counts.get(word)[i]++;
    }
  }
  const topics = [];
  const halves = values => [values[0] + values[1] + values[2], values[3] + values[4] + values[5]];
  const [early, late] = halves(totals);
  for (const [word, hits] of counts) {
    const [a, b] = halves(hits);
    if (a + b < 2) continue;
    // Weight each note equally, even across periods of very different sizes.
    const change = early && late ? (b / late - a / early) * 100 : null;
    topics.push({ word, hits, total: a + b, change, a, b });
  }
  notes.sort((a, b) => b.node.date.localeCompare(a.node.date));
  return { totals, early, late, notes, topics };
}

export function ranked(topics, query, sort) {
  const term = query.trim().toLowerCase();
  return topics.filter(t => t.word.includes(term)).sort((a, b) => {
    if (sort !== 'total' && a.change !== null && b.change !== null) {
      const diff = sort === 'up' ? b.change - a.change : a.change - b.change;
      if (diff) return diff;
    }
    return b.total - a.total || a.word.localeCompare(b.word);
  });
}
