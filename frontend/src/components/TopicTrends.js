"use client";

import { useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { ArrowUpRight } from 'lucide-react';
import { dateCoverage, label, period, ranked, timeline } from '../lib/topicTrends.mjs';

const field = 'max-w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 hover:border-teal-400 focus-visible:outline-teal-300';
const percent = (n, total) => total ? Math.round(1000 * n / total) / 10 + '%' : '—';
const delta = value => value === null ? '—' : (value > 0 ? '+' : '') + Number(value.toFixed(1)) + ' pp';

function DateCoverage({ coverage, open, timezone, basis, view, span, end }) {
  const [filter, setFilter] = useState('');
  const [limit, setLimit] = useState(20);
  const rows = coverage.rows.filter(row => !filter || row.status === filter);
  const gaps = view.totals.flatMap((total, i) => !total && end != null ? [label(end - 5 + i, span)] : []);
  return <div className="mb-3 space-y-2 rounded-xl border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-300">
    <p>{coverage.dated.length} of {coverage.rows.length} dated across all periods · {timezone}
      {Object.entries(coverage.counts).map(([key, n]) => n > 0 && <span key={key}> · {n} {key}</span>)}</p>
    {basis === 'modified' && <p className="text-amber-200">File dates can cluster after a bulk import or change after edits.</p>}
    {basis === 'converted' && <p>Conversion dates record when notes were processed. Acquisition and publication are tracked separately.</p>}
    {coverage.counts['year only'] > 0 && <p>Select Yearly to include year-only records.</p>}
    {!!gaps.length && <p>No dated notes · {gaps.join(', ')}</p>}
    <details>
      <summary className="cursor-pointer text-teal-200">Inspect date sources</summary>
      <select aria-label="Date status" className={field + ' my-2'} value={filter}
        onChange={e => { setFilter(e.target.value); setLimit(20); }}>
        <option value="">All dates</option>
        {['dated', ...Object.keys(coverage.counts)].map(status => <option key={status} value={status}>{status}</option>)}
      </select>
      <div className="max-h-48 overflow-auto">
        {!rows.length && <p>No records with this status.</p>}
        {rows.slice(0, limit).map(node => <button key={node.path} onClick={() => open(node)}
          className="block w-full break-all border-t border-slate-800 p-2 text-left hover:bg-slate-800">
          <span className="text-teal-200">{node.date || node.status}</span> · {node.origin}
          <span className="block">{node.path}</span>
        </button>)}
        {rows.length > limit && <button className={field} onClick={() => setLimit(n => n + 20)}>More dates</button>}
      </div>
    </details>
  </div>;
}

function Evidence({ data, topic, span, end, open }) {
  const [selected, select] = useState(null);
  const [limit, setLimit] = useState(25);
  const sources = data.notes.filter(({ node, i }) =>
    (selected === null || selected === i) && node.topics.includes(topic.word));
  const name = i => label(end - 5 + i, span);
  return <section className="min-w-0 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h3 className="break-all text-xl font-medium capitalize text-teal-200">{topic.word}</h3>
      <span className="text-xs text-slate-300">Share of notes · {topic.total} of {data.notes.length}</span>
    </div>
    <div className="my-3 grid grid-cols-6 gap-1 sm:gap-3">
      {data.totals.map((total, i) => {
        const hits = topic.hits[i];
        return <button key={i} disabled={!total} aria-pressed={selected === i}
          aria-label={name(i) + (total ? ' · ' + hits + ' of ' + total + ' notes' : ' · No notes')}
          className="flex min-w-0 flex-col items-stretch gap-2 rounded-lg border border-transparent py-2 text-[10px] tabular-nums enabled:hover:bg-slate-800 aria-pressed:border-teal-400 sm:text-xs"
          onClick={() => { select(i === selected ? null : i); setLimit(25); }}>
          <span className="text-white">{percent(hits, total)}</span>
          <span aria-hidden="true" className="relative mx-auto block h-28 w-3/5 overflow-hidden rounded-md bg-slate-800/80">
            {total ? <motion.span initial={{ height: 0 }} animate={{ height: (hits / total * 100) + '%' }}
              className={'absolute inset-x-0 bottom-0 rounded-t ' + (i < 3 ? 'bg-sky-400' : 'bg-teal-300')} /> :
              <span className="absolute inset-0" style={{ background: 'repeating-linear-gradient(135deg,transparent 0 5px,#475569 5px 6px)' }} />}
          </span>
          <span className="text-slate-300">{total ? hits + '/' + total : 'No notes'}</span>
          <span className="text-slate-400">{name(i)}</span>
        </button>;
      })}
    </div>
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-900 p-3 text-xs tabular-nums">
      <span className="text-sky-300">First three · {topic.a}/{data.early} · {percent(topic.a, data.early)}</span>
      <span className="text-teal-300">Last three · {topic.b}/{data.late} · {percent(topic.b, data.late)}</span>
      <span>{topic.change === null ? 'One half has no notes' : delta(topic.change) + ' (percentage points)'}</span>
    </div>
    <div className="my-3 flex flex-wrap items-center justify-between gap-2">
      <h4 role="status">Sources · {selected === null ? 'All periods' : name(selected)} ({sources.length})</h4>
      {selected !== null && <button className="text-xs text-teal-200 underline" onClick={() => select(null)}>All periods</button>}
    </div>
    <div key={selected} className="max-h-[20vh] overflow-y-auto">
      {!sources.length && <p className="text-slate-400">No matching notes in this period.</p>}
      {sources.slice(0, limit).map(({ node }) =>
        <button key={node.path} className="flex w-full flex-wrap items-center gap-2 border-t border-slate-800 p-2 text-left text-xs hover:bg-slate-800 focus-visible:outline-teal-300"
          onClick={() => open(node)}>
          <span className="text-slate-400">{node.date} · {node.origin}</span>
          <span className="min-w-0 flex-1 break-all">{node.path}</span><ArrowUpRight size={15} />
        </button>)}
      {limit < sources.length && <button className={field} onClick={() => setLimit(n => n + 25)}>More sources</button>}
    </div>
  </section>;
}

export default function TopicTrends({ data, open }) {
  const [folder, setFolder] = useState(() => data.nodes.some(n => n.folder === 'journal') ? 'journal' : data.nodes[0]?.folder || 'journal');
  const [sector, setSector] = useState('');
  const [basis, setBasis] = useState('modified');
  const [order, setOrder] = useState('strict');
  const [span, setSpan] = useState(1);
  const [last, setLast] = useState(null);
  const [sort, setSort] = useState('total');
  const [query, setQuery] = useState('');
  const [word, setWord] = useState('');
  const [limit, setLimit] = useState(30);
  const collection = useMemo(() => data.nodes.filter(n => n.folder === folder), [data, folder]);
  const coverage = useMemo(() => dateCoverage(collection, basis, order, span, sector),
    [collection, basis, order, span, sector]);
  const nodes = coverage.dated;
  const ends = useMemo(() => [...new Set(nodes.map(n => period(n.date, span)))].sort((a, b) => b - a), [nodes, span]);
  const end = last ?? ends[0];
  const view = useMemo(() => timeline(nodes, span, end, ''), [nodes, span, end]);
  const results = useMemo(() => ranked(view.topics, query, sort), [view, query, sort]);
  const topic = results.find(t => t.word === word) || results[0];
  const skipped = data.skipped[folder] || 0;
  const range = [folder, basis, order, span, end, sector].join('/');
  function resetList() { setWord(''); setLimit(30); }
  return <>
    <div className="my-4 flex flex-wrap items-end gap-2">
      <select className={field} aria-label="Collection" value={folder} onChange={e => {
        setFolder(e.target.value); setLast(null); setQuery(''); setSector(''); resetList();
      }}>
        <option value="journal">Journal · Entry date</option><option value="library">Library</option>
      </select>
      {folder === 'library' && <>
        <label className="grid gap-1 text-xs">Date basis
          <select className={field} value={basis} onChange={e => { setBasis(e.target.value); setLast(null); resetList(); }}>
            <option value="modified">Last modified</option><option value="created">Created</option>
            <option value="acquired">Acquired</option><option value="published">Published</option>
            <option value="converted">Converted</option>
          </select>
        </label>
        {basis !== 'modified' && <label className="grid gap-1 text-xs">Ambiguous slash dates
          <select className={field} value={order} onChange={e => { setOrder(e.target.value); setLast(null); resetList(); }}>
            <option value="strict">Exclude ambiguous dates</option>
            <option value="mdy">Month / day / year</option><option value="dmy">Day / month / year</option>
          </select>
        </label>}
      </>}
      <select className={field} aria-label="Period length" value={span} onChange={e => {
        setSpan(Number(e.target.value)); setLast(null); resetList();
      }}>
        <option value="1">Monthly</option><option value="3">Quarterly</option><option value="12">Yearly</option>
      </select>
      <select className={field} aria-label="Ending period" value={end ?? ''} onChange={e => { setLast(Number(e.target.value)); resetList(); }}>
        {!ends.length && <option value="">No dates</option>}
        {ends.map(k => <option key={k} value={k}>Through {label(k, span)}</option>)}
      </select>
      <select className={field} aria-label="Trend sector" value={sector} onChange={e => { setSector(e.target.value); setLast(null); resetList(); }}>
        <option value="">All sectors</option>
        {['self', 'home', 'office', 'finance', 'world'].map(s => <option key={s} value={'#area/' + s}>{s}</option>)}
        <option value="untagged">No area tags</option>
      </select>
    </div>
    {folder === 'library' && <DateCoverage key={range} coverage={coverage} open={open}
      timezone={data.timezone} basis={basis} view={view} span={span} end={end} />}
    <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
      <span>{view.notes.length} {view.notes.length === 1 ? 'note' : 'notes'} · {view.topics.length} recurring {view.topics.length === 1 ? 'topic' : 'topics'}</span>
      <span>Top 48 terms per note · Synonyms grouped · Two or more notes per topic</span>
      {skipped > 0 && <span className="text-amber-200">Skipped in collection · {skipped} undated or unreadable</span>}
      {end >= period(data.today, span) && end - 5 <= period(data.today, span) && <span className="text-amber-200">Current period in progress</span>}
    </div>
    <div className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
      <section className="flex min-w-0 flex-col gap-2">
        <input className={field} aria-label="Find topic" type="search" placeholder="Find topic" value={query}
          onChange={e => { setQuery(e.target.value); resetList(); }} />
        <select className={field} aria-label="Sort topics" value={sort} onChange={e => { setSort(e.target.value); resetList(); }}>
          <option value="total">Most frequent</option><option value="up">Largest increase</option><option value="down">Largest decrease</option>
        </select>
        <div key={range + query + sort} className="max-h-48 overflow-auto lg:max-h-[47vh]">
          {results.slice(0, limit).map(t => <button key={t.word} aria-pressed={t === topic}
            className="flex w-full items-center gap-2 rounded-lg border border-transparent p-3 text-left hover:bg-slate-800 aria-pressed:border-teal-500/60 aria-pressed:bg-teal-400/10"
            onClick={() => setWord(t.word)}>
            <span className="min-w-0 flex-1 break-all capitalize">{t.word}</span>
            <span className="text-xs tabular-nums text-slate-400">{t.total} · {delta(t.change)}</span>
          </button>)}
          {limit < results.length && <button className={field} onClick={() => setLimit(n => n + 30)}>More topics</button>}
        </div>
      </section>
      {topic ? <Evidence key={range + topic.word} data={view} topic={topic} span={span} end={end} open={open} /> :
        <p role="status" className="py-10 text-center text-slate-300">{!view.notes.length ? 'No eligible notes in this selection.' :
          !view.topics.length ? 'No topic occurs in two or more notes here.' : 'No matching topics.'}</p>}
    </div>
  </>;
}
