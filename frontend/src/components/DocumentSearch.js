"use client";

import { useState } from 'react';

const messages = {
  loading: 'Reading approved files locally…',
  unconfigured: 'No approved documents yet. Add note and file pairs to documents.json in the private Vault index directory.',
  stale: 'Sources changed. Refresh the Vault index and try again.',
  limit: 'Local processing limit reached. Approve a smaller batch or turn off OCR.',
  unavailable: 'Check your local index, approval file and permissions. Use up to 12 search words.',
};

function coverage(source) {
  if (source.status === 'duplicate') return 'Same contents as #' + (source.original + 1);
  if (source.status !== 'processed') return source.status.replaceAll('_', ' ');
  const counts = Object.entries(source.counts).map(([name, n]) =>
    n + ' ' + (name === 'scan_candidate' ? 'possible scan' : name.replaceAll('_', ' ')));
  if (source.omitted) counts.push(source.omitted + ' omitted');
  return counts.join(' · ');
}

export default function DocumentSearch({ request, close, control }) {
  const [query, setQuery] = useState('');
  const [ocr, setOcr] = useState(false);
  const [data, update] = useState(null);
  const busy = data?.state === 'loading';
  async function search(words) {
    update({ state: 'loading' });
    update(await request({ action: 'documents', query: words, ocr }));
  }
  return <div className="mx-auto max-w-4xl space-y-4 [overflow-wrap:anywhere]">
    <header className="flex items-center justify-between gap-3">
      <h2 className="text-xl font-semibold">Document search</h2>
      <button className={control} onClick={close}>Close documents</button>
    </header>
    <p>Search approved Library PDFs and UTF-8 text files. Leave the field empty for previews and shared terms. Each search builds a temporary local index.</p>
    <form onSubmit={event => { event.preventDefault(); search(query); }} className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <input className="min-w-0 grow rounded-lg border border-slate-600 bg-slate-950 px-3 py-2"
          aria-label="Document keywords" placeholder="Keywords" maxLength={160} value={query}
          disabled={busy} onChange={e => { setQuery(e.target.value); update(null); }} />
        <button className={control} disabled={busy}>Search documents</button>
      </div>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={ocr} disabled={busy} onChange={e => { setOcr(e.target.checked); update(null); }} />
        Try local English OCR on pages without text (slower, requires Tesseract)
      </label>
    </form>
    <div role="status">{data?.state === 'ready' ?
      (data.more ? 'Showing first 30 matches' : data.hits.length + (query.trim() ? ' matches' : ' previews')) :
      messages[data?.state]}</div>
    {data?.state === 'ready' && <>
      <details open={!data.hits.length}>
        <summary className="cursor-pointer text-sky-300">Coverage by file ({data.sources.length})</summary>
        {data.sources.map((source, i) => <p key={i} className="mt-2">#{i + 1} {source.file} · {coverage(source)}</p>)}
      </details>
      {!!data.topics.length && <div className="flex flex-wrap items-center gap-2">
        Shared terms
        {data.topics.map(([term, count]) => <button className={control} key={term}
          onClick={() => { setQuery(term); search(term); }}>{term} ({count})</button>)}
      </div>}
      {data.hits.map(hit => {
        const source = data.sources[hit.source];
        return <article key={hit.source + '-' + hit.page} className="space-y-2 rounded-xl border border-slate-700 bg-slate-900/70 p-4">
          <h3 className="font-medium text-teal-200">{source.file}{hit.page && ' · p. ' + hit.page} · {hit.method.replaceAll('_', ' ')}</h3>
          <p>{hit.excerpt}</p>
          <p className="text-xs text-slate-400">Library note · {source.note}</p>
        </article>;
      })}
    </>}
  </div>;
}
