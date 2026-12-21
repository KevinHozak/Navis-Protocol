"use client";

import { useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { ArrowUpRight, Copy, FileQuestion, Link2Off, Orbit, Search, Tags } from 'lucide-react';
import { title } from '../lib/knowledgeMap.mjs';

const categories = [
  ['links', 'Review links', Link2Off, '#fbbf24'],
  ['duplicates', 'Duplicate groups', Copy, '#c4b5fd'],
  ['untagged', 'No area tags', Tags, '#67e8f9'],
  ['isolated', 'Isolated notes', Orbit, '#5eead4'],
  ['skipped', 'Incomplete scans', FileQuestion, '#fda4af'],
];

function finding(category, entry) {
  switch (category) {
    case 'links':
      return { ids: [entry.source], line: entry.line, evidence: (entry.kind === 'attachment' ? 'Attachment outside note search'
        : entry.kind === 'unsupported' ? 'Unsupported target'
        : entry.ambiguous ? 'Multiple matches' : 'Unresolved in scope') + ' · Line ' + entry.line };
    case 'duplicates':
      return { ids: entry, evidence: entry.length + ' byte-identical files' };
    case 'untagged':
      return { ids: [entry], evidence: 'No recognized area tag' };
    case 'isolated':
      return { ids: [entry], evidence: 'No visible wikilinks or inferred connections' };
    default:
      return { ids: [entry], evidence: 'Check Markdown formatting · Partial analysis' };
  }
}

export default function VaultHealth({ data, open }) {
  const [active, setActive] = useState(() => categories.find(([key]) => data[key].length)?.[0] || 'links');
  const [query, setQuery] = useState('');
  const [limit, setLimit] = useState(30);
  const [key, label, , color] = categories.find(([id]) => id === active);
  const rows = useMemo(() => {
    const term = query.trim().toLowerCase();
    return data[active].map(item => finding(active, item)).filter(row =>
      row.ids.some(id => data.nodes[id].path.toLowerCase().includes(term)));
  }, [data, active, query]);
  const total = data.nodes.length;
  if (!total) return <p role="status" className="py-16 text-center">No eligible notes in the indexed folders.</p>;
  return <motion.section initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
    <div className="mt-5 flex flex-wrap items-center gap-3 text-sm">
      <span className="rounded-full bg-teal-400/10 px-3 py-1 text-teal-200">{total.toLocaleString()} notes in scope</span>
      {data.skipped.length > 0 && <span className="text-amber-200">Some notes could only be checked for duplicates.</span>}
    </div>
    <div className="my-5 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
      {categories.map(([id, name, Icon, accent]) => <button key={id} aria-pressed={active === id}
        onClick={() => { setActive(id); setLimit(30); }}
        style={active === id ? { borderColor: accent, backgroundColor: accent + '10' } : {}}
        className="rounded-xl border border-slate-700 bg-slate-900/60 px-4 py-3 text-left transition-colors hover:bg-slate-800 focus-visible:outline-white">
        <span className="flex items-center justify-between text-2xl font-semibold tabular-nums text-white">
          {data[id].length.toLocaleString()}<Icon size={19} color={accent} aria-hidden="true" />
        </span>
        <span className="text-sm text-slate-300">{name}</span>
      </button>)}
    </div>
    {active === 'links' && data.linkKinds && <p className="mb-3 text-sm text-slate-300">
      {Object.entries(data.linkKinds).map(([type, count]) => count.toLocaleString() + ' ' + type).join(' · ')}
    </p>}
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
      <div>
        <h3 className="text-base font-semibold" style={{ color }}>{label}</h3>
        <p role="status" className="text-xs text-slate-400">{rows.length} of {data[key].length} findings{active === 'links' && ' · First occurrence per target in each note'}</p>
      </div>
      <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-slate-400 focus-within:border-teal-300">
        <Search size={15} />
        <input type="search" aria-label="Filter by note path" placeholder="Filter by note path" value={query}
          className="min-w-0 bg-transparent text-slate-100 outline-none" onChange={e => { setQuery(e.target.value); setLimit(30); }} />
      </label>
    </div>
    <div key={active + query} className="max-h-[46dvh] overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/50">
      {!rows.length && <p className="p-12 text-center text-slate-300">{query.trim() ? 'No matching findings.' : 'No findings in this category.'}</p>}
      {rows.slice(0, limit).map(({ ids, evidence, line }, index) =>
        <div key={index} className="grid items-start gap-2 border-b border-slate-800 p-3 last:border-0 md:grid-cols-[minmax(0,1fr)_280px]">
          <div>{ids.map(id => {
            const node = data.nodes[id];
            return <button key={id} onClick={() => open({ ...node, line })}
              className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left hover:bg-slate-800 focus-visible:outline-teal-300">
              <span className="min-w-0 break-all"><span className="block font-medium text-white">{title(node)}</span>
                <span className="text-xs text-slate-400">{node.path}</span></span>
              <ArrowUpRight className="ml-auto shrink-0 text-slate-400" size={16} />
            </button>;
          })}</div>
          <span className="px-2 py-2 text-sm text-slate-300">{evidence}</span>
        </div>)}
      {rows.length > limit && <button className="p-4 text-teal-200" onClick={() => setLimit(n => n + 30)}>Show more</button>}
    </div>
  </motion.section>;
}
