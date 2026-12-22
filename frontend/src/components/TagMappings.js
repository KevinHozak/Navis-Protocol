"use client";

import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { previewMappings } from '../lib/mappingPreview.mjs';
import { request } from './AreaTags';

const label = tag => tag.slice(6);
const describe = tags => tags.map(label).join(', ') || 'None';
const matching = n => n + (n === 1 ? ' matching note' : ' matching notes');
const field = 'rounded-lg border border-slate-600 bg-slate-950 p-2 text-slate-100';
const messages = {
  loading: 'Reading eligible Library tags…',
  saving: 'Checking sources and saving your mapping…',
  changed: 'The Library or mappings changed. Reload before reviewing again.',
  unavailable: 'Check Library permissions and local index settings.',
  uncertain: 'Save unverified. Reload to check current mappings.',
  invalid: 'This selection is no longer available.',
  limit: 'The scan reached its local limit.',
};

function GuidedReview({ data, control, cancel, approve }) {
  const [draft, setDraft] = useState(new Map());
  const [review, confirm] = useState(false);
  const heading = useRef(null);
  useEffect(() => { heading.current?.focus(); }, [review]);
  const { gain, shared, conflicts, details } = previewMappings(data.groups, draft);

  function toggle(key, tag, checked) {
    const next = new Map(draft);
    const current = next.get(key) || [];
    const tags = checked ? [...current, tag].sort() : current.filter(t => t !== tag);
    if (tags.length) next.set(key, tags);
    else next.delete(key);
    setDraft(next);
  }

  return <section className="space-y-3">
    <h3 ref={heading} tabIndex={-1} className="rounded text-lg font-semibold focus-visible:outline-teal-300 focus-visible:outline-offset-2">
      {review ? 'Confirm mappings' : 'Guided review'}
    </h3>
    {!review && <p>Ranked by additional notes if you map each tag in order. Leave a tag blank to skip it.</p>}
    {data.queue.map(({ key, gain: extra, overlap }) => {
      if (review && !draft.has(key)) return null;
      const item = data.rows.find(row => row.key === key);
      return <fieldset key={key} className="min-w-0 space-y-2 rounded-xl border border-teal-900 bg-slate-900/70 p-3">
        <legend className="max-w-full px-2 font-semibold text-teal-200">{item.aliases.join(' · ')}</legend>
        {review ? <p>Map to {describe(draft.get(key))} · {matching(item.count)}</p> : <>
          <p>+{extra} new · {overlap} shared with earlier tags · {matching(item.count)}</p>
          <p className="text-xs text-slate-300">{item.formats.join(' · ')} · Suggested sectors · {describe(item.suggested)}</p>
          <details><summary>Example notes</summary>
            <ul>{item.examples.map(path => <li key={path}>{path}</li>)}</ul>
          </details>
          <div className="flex flex-wrap gap-4">
            {data.areas.map(tag => <label key={tag} className="flex items-center gap-2">
              <input type="checkbox" checked={draft.get(key)?.includes(tag) || false}
                onChange={e => toggle(key, tag, e.target.checked)} />
              {label(tag)}
            </label>)}
          </div>
        </>}
      </fieldset>;
    })}
    <div aria-live="polite" className="space-y-1 rounded-lg bg-slate-950 p-3">
      <p>Library coverage · {data.covered} → {data.covered + gain} of {data.scanned} notes</p>
      <p>Shared notes · {shared} · Potential conflicts · {conflicts}</p>
      {!!conflicts && <p className="text-amber-300">Different sectors will coexist. Existing sectors stay in place.</p>}
      {details.map(({ chosen, count, sectors, mismatch }, i) =>
        <p key={i} className={mismatch ? 'text-amber-200' : 'text-slate-300'}>
          {count} × {chosen.map(key => key + ' → ' + describe(draft.get(key))).join(' + ')}
          {!!sectors.length && ' · Existing ' + describe(sectors)}
        </p>)}
    </div>
    <div className="flex flex-wrap gap-3">
      <button className={control} onClick={review ? () => confirm(false) : cancel}>
        {review ? 'Edit selections' : 'Back to tags'}</button>
      {review ? <button key="approve" className={control + ' border-teal-600 bg-teal-950 text-teal-100'}
        onClick={() => approve(Object.fromEntries(draft))}>
        Approve selected mappings ({draft.size})</button> :
        <button key="preview" className={control + ' disabled:opacity-40'} disabled={!draft.size} onClick={() => confirm(true)}>
          Review selections</button>}
    </div>
  </section>;
}

export default function TagMappings({ close, control, saving }) {
  const [data, setData] = useState({ state: 'loading' });
  const [revision, refresh] = useState(0);
  const [query, search] = useState('');
  const [filter, filterBy] = useState('all');
  const [guided, guide] = useState(false);
  const [key, choose] = useState('');
  const [selected, select] = useState([]);
  const [notice, notify] = useState('');
  const [limit, show] = useState(40);
  const editor = useRef(null);

  useEffect(() => {
    let active = true;
    request({ action: 'mapping-list' }).then(result => { if (active) setData(result); });
    return () => { active = false; };
  }, [revision]);

  function reload() {
    guide(false);
    choose('');
    setData({ state: 'loading' });
    refresh(n => n + 1);
  }
  const row = data.rows?.find(item => item.key === key);
  const rows = (data.rows || []).filter(item =>
    (filter === 'ambiguous' ? item.suggested.length > 1 : filter === 'all' || item[filter].length) && item.key.includes(query.trim().replace(/^#/, '').toLowerCase()));
  const different = row && selected.join() !== row.approved.join();
  // Only notes with no independent sector can gain or lose coverage.
  const exclusive = row?.overlaps.find(([other]) => !other.length)?.[1] ?? 0;
  const delta = row ? exclusive * (Number(!!selected.length) - Number(!!row.approved.length)) : 0;
  const conflicts = row?.overlaps.reduce((sum, [other, count]) =>
    sum + (selected.length && other.some(tag => !selected.includes(tag)) ? count : 0), 0);

  async function save(changes) {
    if ((!changes && !different) || saving.current) return;
    saving.current = true;
    setData({ state: 'saving' });
    const result = await request({ action: 'mapping-save', revision: data.revision, approved: true,
      ...(changes ? { changes } : { key, selected }) });
    saving.current = false;
    if (['saved', 'uncertain'].includes(result.state)) window.dispatchEvent(new Event('navis:area-tags-changed'));
    if (result.state === 'saved') {
      notify(changes ? 'Selected mappings saved' : selected.length ? 'Mapping saved for ' + key : 'Mapping removed for ' + key);
      reload();
    } else setData(result);
  }

  return <div className="mx-auto max-w-5xl space-y-4 [overflow-wrap:anywhere]">
    <header className="flex items-center justify-between gap-2">
      <h2 className="text-xl font-semibold">Tag mappings</h2>
      <button className={control} disabled={data.state === 'saving'} onClick={close}>Close mappings</button>
    </header>
    <p>Map existing Library tags to sectors. Approval covers every listed spelling and future matching notes. Original tags and notes stay unchanged.</p>
    <div role="status">{notice} {messages[data.state]}</div>
    {!['ready', 'loading', 'saving'].includes(data.state) && <button className={control} onClick={reload}>Reload inventory</button>}
    {data.state === 'ready' && <>
      <p>{data.scanned} notes scanned · {data.tagged} tagged · {data.skipped} skipped · {data.rows.length} mappable tags · {data.rows.filter(item => item.suggested.length > 1).length} with multiple suggestions</p>
      {Number.isInteger(data.covered) && <p>Library notes with a sector · {data.covered} of {data.scanned}</p>}
      <p className="text-teal-200">Native area tags · {Object.entries(data.native).map(([tag, n]) => label(tag) + ' (' + n + ')').join(', ') || 'None'}</p>
      {guided ? <GuidedReview data={data} control={control} cancel={() => guide(false)} approve={save} /> :
        row ? <motion.section initial={{ opacity: 0 }} animate={{ opacity: 1 }}
        className="space-y-4 rounded-xl border border-teal-900 bg-slate-900/70 p-4">
        <h3 ref={editor} tabIndex={-1} className="text-lg font-semibold">{row.aliases.join(' · ')}</h3>
        <p>{row.formats.join(' · ')} · {matching(row.count)}</p>
        {!!row.examples?.length && <details>
          <summary>Example notes</summary>
          <ul>{row.examples.map(path => <li key={path}>{path}</li>)}</ul>
        </details>}
        <p>Suggested sectors · {describe(row.suggested)}</p>
        <fieldset className="flex flex-wrap gap-4">
          <legend className="mb-2">Choose one or more sectors</legend>
          {data.areas.map(tag => <label key={tag} className="flex items-center gap-2">
            <input type="checkbox" checked={selected.includes(tag)} onChange={e =>
              select(e.target.checked ? [...selected, tag].sort() : selected.filter(t => t !== tag))} />
            {label(tag)}
          </label>)}
        </fieldset>
        <div aria-live="polite" className="space-y-1 rounded-lg bg-slate-950 p-3">
          <p>Approved · {describe(row.approved)}</p>
          <p>Preview · {describe(selected)}</p>
          {Number.isInteger(data.covered) && <p>Library coverage · {data.covered} → {data.covered + delta} of {data.scanned} notes</p>}
          {row.overlaps.map(([other, n]) => other.length > 0 &&
            <p key={other.join()}>{n} notes also have {describe(other)} through native tags or other mappings.</p>)}
          {!!conflicts && <p className="text-amber-300">Potential conflicts in {conflicts} {conflicts === 1 ? 'note' : 'notes'}. Existing sectors will be kept.</p>}
        </div>
        <div className="flex flex-wrap gap-3">
          <button className={control} onClick={() => choose('')}>Back to tags</button>
          {!!row.approved.length && <button className={control} onClick={() => select([])}>Clear selection</button>}
          <button className={control + ' disabled:opacity-40'} onClick={() => save()} disabled={!different}>
            {selected.length || !row.approved.length ? 'Approve mapping' : 'Remove mapping'}</button>
        </div>
      </motion.section> : <>
        <div className="flex flex-wrap gap-2">
          {!!data.queue?.length && <button className={control + ' text-teal-200'} onClick={() => { notify(''); guide(true); }}>
            Guided review ({data.queue.length})</button>}
          <input className={field + ' min-w-0 grow'} aria-label="Find tag" placeholder="Find tag" value={query}
            onChange={e => { search(e.target.value); show(40); }} />
          <select className={field} aria-label="Mapping status" value={filter} onChange={e => { filterBy(e.target.value); show(40); }}>
            <option value="all">All tags</option><option value="suggested">With suggestions</option>
            <option value="ambiguous">Multiple suggestions</option><option value="approved">Approved</option>
          </select>
        </div>
        {!rows.length && <p>No matching tags.</p>}
        <div className="grid gap-2 sm:grid-cols-2">{rows.slice(0, limit).map(item =>
          <button key={item.key} className={field + ' text-left hover:border-teal-300'} onClick={() => {
            notify(''); choose(item.key); select(item.approved); requestAnimationFrame(() => editor.current?.focus());
          }}>
            <strong>{item.aliases.join(' · ')}</strong> · {item.count} {item.count === 1 ? 'note' : 'notes'}
            <span className="block text-xs text-slate-300">{item.formats.join(' · ')}</span>
            <span className="block text-teal-200">{item.approved.length ? 'Approved · ' + describe(item.approved) :
              item.suggested.length ? 'Suggested · ' + describe(item.suggested) : 'Unmapped'}</span>
          </button>)}</div>
        {rows.length > limit && <button className={control} onClick={() => show(n => n + 40)}>Show more tags</button>}
      </>}
    </>}
  </div>;
}
