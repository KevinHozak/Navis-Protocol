"use client";

import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import MarkdownRenderer from './MarkdownRenderer';
import { API_BASE, apiFetch, isTauriRuntime } from '../lib/desktopApi';

const messages = {
  preview: 'Finding matching passages…',
  apply: 'Saving links…',
  open: 'Opening note…',
  empty: 'No new strong matches.',
  saved: 'Links saved. Search will update after the next index refresh.',
  linked: 'Already linked.',
  changed: 'Skipped. A note changed. Review the latest version.',
  unavailable: 'A note or search is unavailable. Check access and try again.',
  stale: 'Search index out of date. Retry after the next refresh.',
  skipped: 'Save failed. No links were added.',
  partial: 'Save incomplete. Check both notes before retrying.',
  uncertain: 'Save could not be verified. Check both notes before retrying.',
};

async function request(body) {
  if (!isTauriRuntime()) {
    const local = host => ['localhost', '127.0.0.1', '[::1]'].includes(host);
    const endpoint = new URL(API_BASE, location.origin);
    if (!local(location.hostname) || !local(endpoint.hostname) ||
        !['http:', 'https:'].includes(endpoint.protocol)) throw new Error();
  }
  const response = await apiFetch('/api/knowledge-notes/wikilinks', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), redirect: 'error', cache: 'no-store',
  });
  if (!response.ok) throw new Error();
  return response.json();
}

function LinkedNote({ note, close }) {
  const dialog = useRef(null);
  const highlight = useRef(null);
  useEffect(() => {
    dialog.current.showModal();
    highlight.current?.scrollIntoView?.({ block: 'center' });
  }, []);
  return <dialog ref={dialog} onClose={close} aria-label={note.path}
    className="m-auto max-h-[80vh] w-[min(90vw,48rem)] rounded-xl border border-white/10 bg-zinc-950 p-5 text-white backdrop:bg-black/70">
    <form method="dialog" className="sticky top-0 flex items-center justify-between gap-3 bg-zinc-950 pb-3">
      <strong className="break-all text-sm">{note.path}</strong>
      <button autoFocus className="shrink-0 text-cyan-300">Back to source</button>
    </form>
    {note.line === null && <p className="mb-3 text-sm text-amber-200">Heading or block missing or ambiguous. Showing the note.</p>}
    <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed">
      {note.line ? note.text.split(/(\r\n?|\n)/).map((part, i) => i === (note.line - 1) * 2
        ? <mark key={i} ref={highlight} className="bg-cyan-200">{part}</mark> : part) : note.text}
    </pre>
  </dialog>;
}

export default function WikilinkReview({ source, onRefresh, ...markdown }) {
  const [result, setResult] = useState(null);
  const sequence = useRef(0);
  const state = result?.state;
  const busy = ['preview', 'apply', 'open'].includes(state);

  useEffect(() => {
    sequence.current++;
    setResult(previous => ['apply', 'saved', 'partial', 'uncertain'].includes(previous?.state) ? previous : null);
  }, [source, markdown.content]);

  async function run(action, extra = {}) {
    if (busy) return;
    const id = ++sequence.current;
    setResult({ state: action });
    let next;
    try { next = await request({ source, action, ...extra }); }
    catch { next = { state: action === 'apply' ? 'uncertain' : 'unavailable' }; }
    if (id !== sequence.current && action !== 'apply') return;
    setResult(next);
    if (['saved', 'linked', 'partial', 'uncertain'].includes(next.state)) onRefresh?.(source);
  }

  return <>
    <section aria-label="Wikilinks" className="mb-5 rounded-xl border border-white/10 bg-zinc-950/90 p-3 text-sm text-white backdrop-blur-md">
      <div className="flex flex-wrap items-center gap-3">
        {state === 'ready'
          ? <button type="button" onClick={() => setResult(null)} className="text-cyan-300">Dismiss proposals</button>
          : <button type="button" disabled={busy} onClick={() => run('preview')} className="text-cyan-300 disabled:opacity-50">Review wikilinks</button>}
        <span role="status" className="text-xs text-white/75">{messages[state]}</span>
      </div>
      {state === 'ready' && result.pairs.map(pair =>
        <motion.article key={pair.notes[1].path} initial={{ opacity: 0 }} animate={{ opacity: 1 }}
          className="mt-3 space-y-3 border-t border-white/10 pt-3 [overflow-wrap:anywhere]">
          <h3 className="font-semibold">{pair.date} · {pair.topics.join(', ')}</h3>
          {pair.ambiguous && <p className="text-amber-300">Duplicate title. Check the full paths before linking.</p>}
          {pair.notes.map(note => <div key={note.path} className="space-y-1">
            <p className="text-xs text-cyan-200">{note.path} · L{note.line}</p>
            <p className="text-white/75">{note.excerpt}</p>
            <code className="block whitespace-pre-wrap text-emerald-300">{note.append || 'Existing link preserved'}</code>
          </div>)}
          <button type="button" className="rounded-lg bg-cyan-300 px-3 py-2 font-semibold text-zinc-950"
            onClick={() => run('apply', { accepted: pair.notes })}>Apply this pair</button>
        </motion.article>)}
    </section>
    <MarkdownRenderer {...markdown} onWikilink={target => run('open', { target })} />
    {state === 'opened' && <LinkedNote note={result} close={() => setResult(null)} />}
  </>;
}
