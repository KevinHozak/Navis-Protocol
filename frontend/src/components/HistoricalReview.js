"use client";

import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { Check, ChevronLeft, ChevronRight, Link2, Tags, X } from 'lucide-react';

const field = 'rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 hover:border-teal-400 focus-visible:outline-teal-300 disabled:opacity-40';
const empty = { folder: '', query: '', start: '', end: '' };
const messages = {
  loading: 'Checking eligible notes…',
  saving: 'Verifying and saving selected changes…',
  stale: 'Index out of date. Preview again after the next index refresh.',
  changed: 'Notes or suggestions changed. Preview again before saving.',
  skipped: 'Save failed. The changes were rolled back or skipped.',
  partial: 'Rollback incomplete. Check the affected files before retrying.',
  uncertain: 'Save unconfirmed. Check the affected files before retrying.',
  unavailable: 'Review unavailable. Check the local index and Vault access.',
  limit: 'Local scan or note size limit reached.',
  invalid: 'Invalid selection. Preview again.',
};

function Suggestion({ option, checked, toggle }) {
  const Icon = option.tag ? Tags : Link2;
  return <label className={'flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors ' +
    (checked ? 'border-teal-400 bg-teal-400/10' : 'border-slate-800 bg-slate-950/60 hover:border-slate-500')}>
    <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-teal-300" checked={checked} onChange={toggle} />
    <span className="grid min-w-0 flex-1 gap-2">
      <span className="flex flex-wrap items-center gap-2 font-medium text-teal-200">
        <Icon size={15} />{option.tag || 'Wikilink'}
        <span className="break-words text-xs font-normal text-slate-400">{option.topics.join(' · ')}</span>
      </span>
      {!option.tag && <span className="grid gap-3 md:grid-cols-2">
        {option.notes.map(n => <span key={n.path} className="grid min-w-0 content-start gap-1 break-words">
          <span className="break-all text-xs text-slate-300">{n.path} · Line {n.line}</span>
          <span className="text-slate-400">{n.excerpt}</span>
          <code className="break-all whitespace-pre-wrap text-xs text-sky-300">{n.append || 'Already linked'}</code>
        </span>)}
      </span>}
    </span>
  </label>;
}

export default function HistoricalReview({ request, close, saving }) {
  const [filters, setFilters] = useState(empty);
  const [cursors, setCursors] = useState(['']);
  const [data, setData] = useState({ state: 'loading' });
  const [selected, setSelected] = useState([]);
  const [revision, setRevision] = useState(0);
  const list = useRef(null);
  const busy = ['loading', 'saving'].includes(data.state);
  const ready = data.state === 'ready';
  const rows = data.rows || [];
  const options = data.options || [];
  const paths = new Set(options.filter(o => selected.includes(o.id)).flatMap(o =>
    o.notes.filter(n => o.tag || n.append).map(n => n.path)));
  const after = cursors.at(-1);

  useEffect(() => {
    let current = true;
    if (filters.start && filters.end && filters.start > filters.end) return;
    const timer = setTimeout(async () => {
      const result = await request({ action: 'history-preview', filters: { ...filters, after } });
      if (current) setData(result);
    }, 300);
    return () => { current = false; clearTimeout(timer); };
  }, [filters, after, revision, request]);

  function reset(next, pages) {
    setSelected([]);
    setData({ state: 'loading' });
    setFilters(next);
    setCursors(pages);
    setRevision(r => r + 1);
    if (list.current) list.current.scrollTop = 0;
  }
  function bind(key) {
    return { value: filters[key], onChange: e => reset({ ...filters, [key]: e.target.value }, ['']) };
  }
  async function apply() {
    if (saving.current || !ready || !selected.length) return;
    saving.current = true;
    setData({ state: 'saving' });
    const result = await request({ action: 'history-apply', filters: { ...filters, after }, selected });
    saving.current = false;
    setSelected([]);
    setData({ ...result, more: data.more, last: rows.at(-1)?.path });
  }
  const count = (n, label) => n + ' ' + label + (n === 1 ? '' : 's');
  const invalid = filters.start && filters.end && filters.start > filters.end;
  const last = rows.at(-1)?.path || data.last;
  return <>
    <header className="flex items-center justify-between gap-3">
      <div>
        <h2 className="text-xl font-semibold text-white">Enrich existing notes</h2>
        <p className="mt-1 text-xs text-slate-400">Filters select starting notes. Links can also update the other note.</p>
      </div>
      <button className={field} aria-label="Close review" disabled={data.state === 'saving'} onClick={close}><X size={16} /></button>
    </header>
    <fieldset disabled={data.state === 'saving'} className="my-4 flex min-w-0 flex-wrap items-center gap-2">
      <select className={field} aria-label="Starting folder" {...bind('folder')}>
        <option value="">Journal + Library</option><option>Journal</option><option>Library</option>
      </select>
      <input className={field} type="search" aria-label="Filter by path" placeholder="Filter by path" {...bind('query')} />
      <label>From <input className={field} type="date" {...bind('start')} /></label>
      <label>To <input className={field} type="date" {...bind('end')} /></label>
      <button className={field} onClick={() => reset(empty, [''])}>Reset</button>
      <button className={field} onClick={() => reset(filters, cursors)}>Refresh preview</button>
    </fieldset>
    <div className="mb-3 flex flex-wrap justify-between gap-2 text-xs text-slate-400">
      <span>Journal day · Library modification date</span>
      {ready && <span>{data.scope.join(' + ')} · Indexed {new Date(data.indexedAt).toLocaleString()}{data.missing && ' · Some folders unavailable'}</span>}
    </div>
    <div ref={list} className="max-h-[50dvh] overflow-auto rounded-xl border border-slate-800">
      {ready ? <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
        {!rows.length && <p className="p-8 text-center">No eligible notes on this page.</p>}
        {rows.map(row => {
          const items = options.filter(o => o.notes[0].path === row.path);
          return <section key={row.path} className="grid gap-2 border-b border-slate-800 p-4 last:border-0">
            <h3 className="break-all font-medium text-white">{row.path} <span className="ml-2 text-xs text-slate-400">{row.date}</span></h3>
            {!items.length && <p className="text-xs text-slate-400">{row.skipped ? 'Skipped · Check Markdown formatting' : 'No additional suggestions'}</p>}
            {items.map(o => <Suggestion key={o.id} option={o} checked={selected.includes(o.id)}
              toggle={() => setSelected(ids => ids.includes(o.id) ? ids.filter(id => id !== o.id) : [...ids, o.id])} />)}
          </section>;
        })}
      </motion.div> : <div role="status" className="p-8 text-center">
        {invalid ? 'Choose an end date on or after the start date.' : data.state === 'saved' ? <>
          <p className="text-teal-200">Saved {count(data.count, 'suggestion')} across {count(data.files.length, 'file')}</p>
          {data.files.map(path => <p key={path} className="mt-1 break-all text-xs">{path}</p>)}
        </> : messages[data.state] || messages.unavailable}
      </div>}
    </div>
    <footer className="mt-4 flex flex-wrap items-center gap-2">
      <button className={field} aria-label="Previous batch" disabled={busy || cursors.length < 2}
        onClick={() => reset(filters, cursors.slice(0, -1))}><ChevronLeft size={18} /></button>
      <span className="text-xs text-slate-300">Batch {cursors.length}{ready && ' · ' + count(data.total, 'matching note')}</span>
      <button className={field} aria-label="Next batch" disabled={busy || !data.more || !last}
        onClick={() => reset(filters, [...cursors, last])}><ChevronRight size={18} /></button>
      <span className="ml-auto text-xs text-slate-300" aria-live="polite">{ready && selected.length + ' selected · ' + count(paths.size, 'file')}</span>
      <button className={field} disabled={!selected.length || busy} onClick={() => setSelected([])}>Clear</button>
      <button className={field + ' inline-flex items-center gap-2 border-teal-500 text-teal-200'}
        disabled={!ready || !selected.length} onClick={apply}><Check size={16} />Apply selected</button>
    </footer>
  </>;
}
