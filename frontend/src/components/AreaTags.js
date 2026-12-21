"use client";

import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { API_BASE, apiFetch, isTauriRuntime } from '../lib/desktopApi';

const changed = 'navis:area-tags-changed';
const messages = {
  loading: 'Checking area tags…',
  empty: 'No new area matches',
  limit: 'Area tag scan reached the local processing limit.',
  stale: 'Tag index out of date. Retry after the next refresh.',
  unavailable: 'Area tags unavailable',
  changed: 'Note changed. Review the latest version.',
  invalid: 'Suggestions changed. Review again.',
  linked: 'Already tagged',
  saving: 'Saving area tags…',
  saved: 'Area tags saved',
  uncertain: 'Save unverified. Check the note before retrying.',
};

export async function request(body) {
  try {
    if (!isTauriRuntime()) {
      const local = host => ['localhost', '127.0.0.1', '[::1]'].includes(host);
      const endpoint = new URL(API_BASE, location.origin);
      if (!local(location.hostname) || !local(endpoint.hostname) ||
          !['http:', 'https:'].includes(endpoint.protocol)) return { state: 'unavailable' };
    }
    const response = await apiFetch('/api/knowledge-notes/area-tags', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), redirect: 'error', cache: 'no-store',
    });
    if (!response.ok) throw new Error();
    return await response.json();
  } catch {
    return { state: ['apply', 'mapping-save'].includes(body.action) ? 'uncertain' : 'unavailable' };
  }
}

export default function AreaTags({ source, onRefresh }) {
  const [review, setReview] = useState({ state: 'loading' });
  const [selected, setSelected] = useState([]);
  const [revision, setRevision] = useState(0);
  const writing = useRef(false);

  useEffect(() => {
    let active = true;
    setSelected([]);
    setReview({ state: 'loading' });
    request({ action: 'preview', source }).then(data => {
      if (active) setReview(data);
    });
    return () => { active = false; };
  }, [source, revision]);

  const approved = (review.suggestions || []).map(item => item.tag).filter(tag => selected.includes(tag));
  async function apply() {
    if (!approved.length || writing.current) return;
    writing.current = true;
    setReview({ state: 'saving' });
    const result = await request({ action: 'apply', source, selected: approved, digest: review.digest });
    writing.current = false;
    setReview(result);
    if (['saved', 'linked', 'uncertain'].includes(result.state)) {
      window.dispatchEvent(new Event(changed));
      onRefresh?.(source);
    }
  }

  const ready = review.state === 'ready';
  return <section aria-label="Area tags" className="my-3 rounded-xl border border-white/10 bg-zinc-950/90 p-3 text-sm text-white backdrop-blur-md">
    <div className="flex flex-wrap items-center gap-3">
      <strong className="text-emerald-300">Area tags</strong>
      <span role="status" className="text-xs text-white/75">{messages[review.state]} {review.tags?.join(' ')}</span>
      {!ready && !['loading', 'saving'].includes(review.state) &&
        <button type="button" onClick={() => setRevision(value => value + 1)} className="text-cyan-300 underline">Review tags</button>}
    </div>
    {!!review.native?.length && <p>Native · {review.native.join(' ')}</p>}
    {!!review.mapped?.length && <p>Mapped · {review.mapped.join(' ')}</p>}
    {ready && <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mt-3 space-y-3">
      {review.suggestions.map(({ tag, topics, example }) => <label key={tag} className="flex cursor-pointer items-start gap-3">
        <input type="checkbox" checked={selected.includes(tag)} className="mt-1 accent-emerald-300"
          onChange={e => setSelected(e.target.checked ? [...selected, tag] : selected.filter(t => t !== tag))} />
        <span className="min-w-0"><code className="text-emerald-200">{tag}</code>
          <span className="ml-2 text-xs text-white/75">{topics.join(', ')}</span>
          {example && <span className="block break-all text-xs text-white/60">{example}</span>}
        </span>
      </label>)}
      {!!approved.length && <p className="break-words rounded bg-black/40 p-2 text-xs">Append <code className="text-emerald-200">{approved.join(' ')}</code></p>}
      <div className="flex gap-4">
        <button type="button" disabled={!approved.length} onClick={apply} className="rounded-lg bg-emerald-300 px-3 py-2 font-semibold text-zinc-950 disabled:opacity-40">Apply selected tags</button>
        <button type="button" onClick={() => setReview({ state: 'dismissed' })} className="text-white/80">Dismiss</button>
      </div>
    </motion.div>}
  </section>;
}

export function AreaNotes({ sector, filter, onSelect, activeEntityId }) {
  const [data, setData] = useState({ state: 'loading' });
  const [revision, setRevision] = useState(0);
  const [limit, setLimit] = useState(20);
  const sequence = useRef(null);
  useEffect(() => {
    const id = Symbol();
    sequence.current = id;
    const reload = () => setRevision(n => n + 1);
    setData({ state: 'loading' });
    request({ action: 'rail', sector }).then(result => {
      if (id === sequence.current) setData(result);
    });
    window.addEventListener(changed, reload);
    return () => { sequence.current = null; window.removeEventListener(changed, reload); };
  }, [sector, revision]);

  async function open(path) {
    const id = Symbol();
    sequence.current = id;
    const result = await request({ action: 'open', sector, source: path });
    if (id !== sequence.current) return;
    if (result.state === 'opened') onSelect({ id: path, name: path.split('/').pop().slice(0, -3), type: 'file' });
    else setData({ state: 'unavailable' });
  }

  const paths = (data.paths || []).filter(path => path.toLowerCase().includes(filter.toLowerCase()));
  return <section aria-label="Tagged Library notes" className="mt-3 space-y-1 border-t border-white/10 pt-3 text-xs text-white/70">
    <div className="flex items-center justify-between px-2">
      <strong className="text-emerald-300">Library notes</strong>
      <button type="button" disabled={data.state === 'loading'} onClick={() => setRevision(n => n + 1)} className="text-cyan-300">Refresh</button>
    </div>
    {data.state !== 'ready' ? <p role="status" className="p-2">{messages[data.state]}</p>
      : !paths.length ? <p className="p-2">No matching notes</p>
      : paths.slice(0, limit).map(path => <button type="button" key={path} title={path}
          aria-current={path === activeEntityId ? 'true' : undefined} onClick={() => open(path)}
          className="block w-full rounded-lg border border-white/10 bg-zinc-900 p-2 text-left hover:border-emerald-300 aria-current:border-emerald-300">
          <span className="block truncate text-white">{path.split('/').pop().slice(0, -3)}</span>
          <span className="block truncate text-[10px]">{data.origins?.[path] || 'Native'} · {path.slice(0, path.lastIndexOf('/'))}</span>
        </button>)}
    {paths.length > limit && <button type="button" className="p-2 text-cyan-300" onClick={() => setLimit(n => n + 20)}>Show more notes</button>}
  </section>;
}
