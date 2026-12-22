"use client";

import { useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { ArrowUpRight, Copy, FileQuestion, Link2Off, Orbit, Search, Tags } from 'lucide-react';
import { compareAssessment, linkQueue, loadWorkspace, markFinding, queue, states, storageKey } from '../lib/vaultHealth.mjs';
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

const repairButton = 'rounded-lg border border-teal-500/60 bg-teal-900/30 px-3 py-2 text-sm text-teal-100 hover:bg-teal-800/50 disabled:opacity-50';

function RepairReview({ review, busy, back, approve }) {
  const heading = useRef(null);
  useEffect(() => { heading.current?.focus(); }, []);
  const { source, line, result } = review;
  return <motion.section initial={{ opacity: 0 }} animate={{ opacity: 1 }}
    className="mt-4 space-y-4 rounded-xl border border-white/10 bg-slate-950/80 p-4 [overflow-wrap:anywhere]">
    <h3 ref={heading} tabIndex={-1} className="font-semibold">Review line {line} · {source}</h3>
    <button disabled={busy} className={repairButton} onClick={back}>Back to findings</button>
    <p role="status">{busy ? (result.rows ? 'Verifying repair…' : 'Checking links…') :
      result.state === 'ready' ? (!result.rows.length && 'No unresolved links on this line.') :
      result.state === 'skipped' ? 'Repair skipped. Review again.' :
      result.state === 'limit' ? 'Review limit reached.' : 'Repair unavailable. Check access and refresh.'}</p>
    {!busy && result.rows?.map(row => <article key={row.column} className="space-y-2 border-t border-slate-700 pt-3">
      <p className="text-sm text-slate-300">Column {row.column} · {row.after ? 'Unique title match' : row.kind}</p>
      {row.context && <p className="whitespace-pre-wrap text-slate-300">{row.context}</p>}
      <p>Before <code className="whitespace-pre-wrap text-amber-200">{row.before}</code></p>
      {row.after ? <>
        <p>After <code className="whitespace-pre-wrap text-teal-200">{row.after}</code></p>
        <p className="text-sm">Destination · {row.target}</p>
        <button className={repairButton} onClick={() => approve(row)}>Approve repair at column {row.column}</button>
      </> : <p className="text-sm text-slate-400">No verified replacement.</p>}
    </article>)}
  </motion.section>;
}

export default function VaultHealth({ data, open, repair, busy }) {
  const [review, setReview] = useState(null);
  async function check(source, line, accepted) {
    const body = { source, line, generation: data.generation };
    if (!accepted) setReview({ source, line, result: {} });
    const result = await repair(accepted
      ? { ...body, action: 'repair-apply', approved: true, accepted }
      : { ...body, action: 'repair-preview' });
    setReview({ source, line, result });
  }
  const [active, setActive] = useState(() => categories.find(([key]) => data[key].length)?.[0] || 'links');
  const [query, setQuery] = useState('');
  const [limit, setLimit] = useState(30);
  const [key, label, , color] = categories.find(([id]) => id === active);
  const [cause, setCause] = useState('');
  const repeats = useMemo(() => {
    const result = new Map();
    for (const id of data.causes) result.set(id, (result.get(id) || 0) + 1);
    return result;
  }, [data]);
  const [reason, setReason] = useState('all');
  const [eligibility, setEligibility] = useState('all');
  const [state, setState] = useState('Open');
  const [workspace, setWorkspace] = useState(() => {
    try { return loadWorkspace(data, window.localStorage); }
    catch { return { marks: {}, temporary: true }; }
  });
  function save(change) {
    try {
      if (workspace.temporary) throw new Error();
      const next = change(loadWorkspace(data, window.localStorage));
      window.localStorage.setItem(storageKey(data), JSON.stringify(next));
      setWorkspace(next);
    } catch {
      setWorkspace({ ...change(workspace), temporary: true });
    }
  }
  const comparison = useMemo(() => compareAssessment(data, workspace.baseline), [data, workspace.baseline]);
  const counts = useMemo(() => linkQueue(data.links).counts, [data]);
  const rows = useMemo(() => queue(data, active, {
    cause, reason, eligibility, state, marks: workspace.marks, added: comparison?.[active].added, query,
  }), [data, active, cause, reason, eligibility, state, workspace.marks, comparison, query]);
  const filter = setter => event => { setter(event.target.value); setLimit(30); };
  const selectClass = 'max-w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-2 text-sm';
  if (review) return <RepairReview review={review} busy={busy} back={() => setReview(null)}
    approve={row => check(review.source, review.line, row)} />;
  const total = data.nodes.length;
  return <motion.section initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
    <div className="mt-5 flex flex-wrap items-center gap-3 text-sm">
      {!total && <span>No eligible notes in the indexed folders.</span>}
      <span className="rounded-full bg-teal-400/10 px-3 py-1 text-teal-200">{total.toLocaleString()} notes in scope</span>
      <button className={repairButton} disabled={data.missing} onClick={() => {
        save(current => ({ ...current, baseline: { date: new Date().toISOString(), ids: data.findingIds } }));
        setState('Open');
      }}>{workspace.baseline ? 'Replace baseline' : 'Save baseline'}</button>
      {data.missing ? <span>Comparison paused until all folders are available.</span> :
        comparison && <span>Compared with {new Date(workspace.baseline.date).toLocaleString()}</span>}
      {workspace.temporary && <span role="alert">Local storage unavailable. Changes last until this dashboard closes.</span>}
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
        <span className="block text-sm text-slate-300">{name}</span>
        {comparison && <span className="block text-xs text-slate-400">{comparison[id].added.size} new · {comparison[id].gone} no longer found</span>}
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
      <select className={selectClass} aria-label="Review status" value={state} onChange={filter(setState)}>
        {[...states, 'All', ...(comparison ? ['New'] : [])].map(s => <option key={s}>{s}</option>)}
      </select>
      {active === 'links' && <>
        <select className={selectClass} aria-label="Repair eligibility" value={eligibility} onChange={filter(setEligibility)}>
          <option value="all">All links</option>
          <option value="ready">Repair candidates ({data.repairable.length})</option>
          <option value="manual">Manual review ({data.links.length - data.repairable.length})</option>
        </select>
        <select className={selectClass} aria-label="Link reason" value={reason} onChange={filter(setReason)}>
          <option value="all">All reasons</option>
          {Object.entries(counts).map(([name, count]) =>
            <option key={name} value={name}>{name[0].toUpperCase() + name.slice(1)} ({count})</option>)}
        </select>
      </>}
      {active === 'links' && cause && <button className={repairButton} onClick={() => setCause('')}>Clear cause</button>}
      <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-slate-400 focus-within:border-teal-300">
        <Search size={15} />
        <input type="search" aria-label="Filter by note path" placeholder="Filter by note path" value={query}
          className="min-w-0 bg-transparent text-slate-100 outline-none" onChange={e => { setQuery(e.target.value); setLimit(30); }} />
      </label>
    </div>
    <div key={active + query + reason + eligibility + state + cause} className="max-h-[46dvh] overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/50">
      {!rows.length && <p className="p-12 text-center text-slate-300">{data[key].length ? 'No matching findings.' : 'No findings in this category.'}</p>}
      {rows.slice(0, limit).map(row => {
        const { ids, evidence, line } = finding(active, row.item);
        return <div key={row.id} className="grid items-start gap-2 border-b border-slate-800 p-3 last:border-0 md:grid-cols-[minmax(0,1fr)_280px]">
          <div>{ids.map(id => {
            const node = data.nodes[id];
            return <button key={id} onClick={() => open({ ...node, line })}
              className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left hover:bg-slate-800 focus-visible:outline-teal-300">
              <span className="min-w-0 break-all"><span className="block font-medium text-white">{title(node)}</span>
                <span className="text-xs text-slate-400">{node.path}</span></span>
              <ArrowUpRight className="ml-auto shrink-0 text-slate-400" size={16} />
            </button>;
          })}</div>
          <div className="flex flex-wrap items-center gap-2 px-2 py-2 text-sm text-slate-300">
            <span>{evidence}</span>
            {comparison?.[active].added.has(row.id) && <span className="text-amber-300">New</span>}
            <select aria-label={'Review status for ' + data.nodes[ids[0]].path + (line ? ' line ' + line : '')}
              className={selectClass} value={workspace.marks[row.id] || 'Open'}
              onChange={e => {
                const value = e.target.value;
                save(current => markFinding(current, row.id, value));
              }}>
              {states.map(s => <option key={s}>{s}</option>)}
            </select>
            {active === 'links' && !cause && repeats.get(row.cause) > 1 && <button className={repairButton}
              onClick={() => { setCause(row.cause); setLimit(30); setQuery(''); setState('All'); setEligibility('all'); }}>
              Same cause ({repeats.get(row.cause)})</button>}
            {active === 'links' && !row.ready && <span className="text-xs text-slate-400">Informational</span>}
            {row.ready && <button className={repairButton}
              onClick={() => check(data.nodes[ids[0]].path, line)}>Review line {line}</button>}
          </div>
        </div>;
      })}
      {rows.length > limit && <button className="p-4 text-teal-200" onClick={() => setLimit(n => n + 30)}>Show more</button>}
    </div>
  </motion.section>;
}
