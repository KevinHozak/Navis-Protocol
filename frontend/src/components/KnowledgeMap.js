"use client";

import { useEffect, useMemo, useRef, useState } from 'react';
import TagMappings from './TagMappings';
import DocumentSearch from './DocumentSearch';
import TopicTrends from './TopicTrends';
import HistoricalReview from './HistoricalReview';
import VaultHealth from './VaultHealth';
import { Activity, TrendingUp, History, Network, RefreshCw, X } from 'lucide-react';
import { API_BASE, apiFetch, isTauriRuntime } from '../lib/desktopApi';
import { connectionLabel, dismissalKey, explanation, initial, layout, readDismissals, title } from '../lib/knowledgeMap.mjs';
import TopicCanvas from './TopicCanvas';

const control = 'inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 hover:border-teal-400 focus-visible:outline-teal-300';
const messages = {
  loading: 'Checking eligible notes locally…',
  saved: 'Link repaired. Refresh after the next Vault index update.',
  changed: 'The repair changed. Refresh and review again.',
  partial: 'Save could not be verified. Check the source before retrying.',
  uncertain: 'Save could not be verified. Check the source before retrying.',
  stale: 'The Vault index is out of date. Refresh after the next index update.',
  limit: 'The scan reached its local limit. Try a smaller indexed scope.',
  unavailable: 'Scan unavailable. Check the local Vault index and read permissions.',
};

async function request(body) {
  try {
    if (!isTauriRuntime()) {
      const local = host => ['localhost', '127.0.0.1', '[::1]'].includes(host);
      const endpoint = new URL(API_BASE, location.origin);
      if (!local(location.hostname) || !local(endpoint.hostname) ||
          !['http:', 'https:'].includes(endpoint.protocol)) throw new Error();
    }
    const endpoint = /^(history|repair)-/.test(body.action) ? '/api/knowledge-notes/wikilinks' : '/api/knowledge-notes/map';
    const response = await apiFetch(endpoint, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), redirect: 'error', cache: 'no-store',
    });
    if (response.ok) return await response.json();
  } catch { /* Never expose local paths from transport errors. */ }
  return { state: ['history-apply', 'repair-apply'].includes(body.action) ? 'uncertain' : 'unavailable' };
}

function Modal({ label, close, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    const previous = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (previous?.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);
  return <dialog ref={ref} aria-label={label} onCancel={e => {
    if (e.target === e.currentTarget) { e.preventDefault(); close(); }
  }} className="m-auto max-h-[94dvh] w-[min(96vw,1440px)] max-w-none overflow-auto rounded-2xl border border-slate-700 bg-[#0d1420] p-5 text-left text-sm text-slate-200 shadow-2xl backdrop:bg-black/80 [color-scheme:dark]">
    {children}
  </dialog>;
}

function Reader({ backLabel, node, generation, close, invalidate }) {
  const [text, setText] = useState(null);
  useEffect(() => {
    let current = true;
    request({ action: 'read', generation, path: node.path }).then(result => {
      if (!current) return;
      if (result.state === 'opened') setText(result.text);
      else invalidate(result);
    });
    return () => { current = false; };
  }, [node, generation, invalidate]);
  const highlight = useRef(null);
  useEffect(() => {
    highlight.current?.scrollIntoView({ block: 'center' });
  }, [text]);
  let contents = text ?? 'Opening note…';
  if (text && node.line) {
    const lines = text.split(/\r\n|[\r\n]/);
    const target = node.line - 1;
    contents = <>{lines.slice(0, target).join('\n')}{target > 0 && '\n'}<mark ref={highlight}
      className="rounded bg-amber-300/20 text-amber-100">{lines[target]}</mark>{target < lines.length - 1 && '\n'}{lines.slice(target + 1).join('\n')}</>;
  }
  return <Modal label="Source note" close={close}>
    <div className="sticky top-0 flex items-center justify-between gap-4 bg-[#0d1420] pb-4">
      <h3 className="break-all text-teal-200">{node.path}</h3>
      <button className={control} onClick={close}>{backLabel}</button>
    </div>
    <pre className="mx-auto max-w-3xl whitespace-pre-wrap break-words font-sans leading-7">{contents}</pre>
  </Modal>;
}

function Results({ heading, map, selected, select, open, toggle }) {
  const [tab, setTab] = useState(0);
  const [limit, setLimit] = useState(30);
  const previous = useRef(null);
  const list = [map.nodes, map.edges, map.hidden][tab];
  function inspect(item, event) {
    previous.current = event.currentTarget;
    select(item);
    heading.current.focus();
  }
  function row(item) {
    const node = !!item.path;
    return <button key={node ? item.path : item.a.id + '-' + item.b.id}
      onClick={event => inspect(item, event)}
      className="block w-full border-b border-slate-800 p-3 text-left hover:bg-slate-800 focus-visible:outline-teal-300">
      <span className="block break-words text-slate-100">{node ? title(item) : title(item.a) + ' ↔ ' + title(item.b)}</span>
      <span className="block break-all text-xs text-slate-400">{node ? item.label + ' · ' + item.path : connectionLabel(item)}</span>
    </button>;
  }
  const sources = selected?.path ? [selected] : selected ? [selected.a, selected.b] : [];
  return <aside className="max-h-[61vh] overflow-auto rounded-xl border border-slate-800 bg-slate-950/50">
    <h3 ref={heading} tabIndex={-1} className="px-3 pt-3 font-semibold text-teal-200">{selected ? selected.path ? 'Note details' : 'Connection evidence' : 'Explore the map'}</h3>
    {selected && <section className="space-y-3 p-3">
      <button className={control} onClick={() => { select(null); previous.current?.focus(); }}>Back to list</button>
      {selected.path ? <p>{selected.label} · {selected.edges.length} visible connections</p> : <>
        {selected.linkedFrom.length ? <p className="text-amber-300">Saved wikilink from {sources.filter(n => selected.linkedFrom.includes(n.id)).map(title).join(' and ')}</p> : <p className="text-sky-300">{explanation(selected)}</p>}
        {!!selected.topics.length && <p className="break-words">{selected.topics.join(' · ')}</p>}
        {!selected.linkedFrom.length && selected.dismissalId && <button className={control} onClick={() => {
          toggle(selected);
          heading.current.focus();
        }}>{selected.dismissed ? 'Restore connection' : 'Dismiss suggestion'}</button>}
      </>}
      {sources.map(node => <div key={node.id} className="space-y-1 break-all">
        <button className={control} onClick={() => open(node)}>Open {title(node)}</button>
        <p className="text-xs text-slate-400">{node.path}</p>
        <p className="text-xs">{node.date} · {node.mapped ? 'Native ' + (node.native.join(' ') || 'none') + ' · Mapped ' + node.mapped.join(' ') : node.tags.join(' ') || 'No area tags'}</p>
      </div>)}
      {selected.edges?.map(row)}
    </section>}
    <div className="flex flex-wrap gap-2 p-3">
      {['Notes', 'Connections', 'Dismissed (' + map.hidden.length + ')'].map((name, i) => <button key={name} aria-pressed={tab === i}
        className={control + ' aria-pressed:border-teal-400 aria-pressed:text-teal-200'}
        onClick={() => { setTab(i); select(null); setLimit(30); }}>{name}</button>)}
    </div>
    {list.slice(0, limit).map(row)}
    {limit < list.length && <button className={control} onClick={() => setLimit(limit + 30)}>Show more</button>}
  </aside>;
}

function Explorer({ data, open }) {
  const heading = useRef(null);
  const [filters, setFilters] = useState(initial);
  const [revision, setRevision] = useState(0);
  const [selected, select] = useState(null);
  const [dismissed, setDismissed] = useState(() => {
    try { return readDismissals(window.localStorage); } catch { return new Set(); }
  });
  const [notice, setNotice] = useState('');
  function toggle(edge) {
    if (edge.linkedFrom.length || !edge.dismissalId) return;
    const change = ids => {
      if (edge.dismissed) ids.delete(edge.dismissalId);
      else ids.add(edge.dismissalId);
      return ids;
    };
    const message = edge.dismissed ? 'Connection restored.' : 'Suggestion dismissed.';
    try {
      const next = change(readDismissals(window.localStorage));
      window.localStorage.setItem(dismissalKey, JSON.stringify([...next]));
      setDismissed(next);
      setNotice(message);
    } catch {
      setDismissed(change(new Set(dismissed)));
      setNotice(message + ' Local storage unavailable. Change lasts until the map closes.');
    }
    select(null);
  }
  const map = useMemo(() => layout(data, filters, dismissed), [data, filters, dismissed]);
  function update(next) {
    select(null);
    setFilters(next);
    setRevision(r => r + 1);
  }
  const bind = key => ({ value: filters[key], onChange: e => update({ ...filters, [key]: e.target.value }) });
  return <>
    <div className="my-4 flex flex-wrap items-center gap-2">
      <input className={control} type="search" aria-label="Find note or topic" placeholder="Find note or topic" {...bind('query')} />
      <select className={control} aria-label="Sector" {...bind('sector')}>
        <option value="">All sectors</option>
        {['self', 'home', 'office', 'finance', 'world'].map(s => <option key={s} value={'#area/' + s}>{s}</option>)}
        <option value="untagged">No area tags</option>
      </select>
      {['start', 'end'].map(key => <label key={key}>{key === 'start' ? 'From ' : 'To '}<input className={control} type="date" {...bind(key)} /></label>)}
      <button className={control} onClick={() => update(initial)}>Reset view</button>
    </div>
    <div className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-slate-300">
      <span role="status">{map.nodes.length} of {data.nodes.length} notes · {map.edges.length} connections</span>
      <span>■ Journal day · ● Library modified date</span>
      <span className="text-amber-300">━━ Wikilink</span><span className="text-sky-300">┄┄ Shared terms</span>
    </div>
    {notice && <p role="status" className="mb-2 text-teal-200">{notice}</p>}
    {!map.edges.length && <p className="mb-3 text-amber-200">{!data.nodes.length ? 'No eligible notes in the indexed scope.' : !map.nodes.length ? 'No notes match these filters.' : 'No connections found among the visible notes.'}</p>}
    {!!map.nodes.length && <div key={revision} className="grid gap-3 lg:h-[61vh] lg:grid-cols-[minmax(0,1fr)_320px]">
      <TopicCanvas map={map} selected={selected} onSelect={item => {
        select(item);
        if (item) heading.current?.focus();
      }} />
      <Results toggle={toggle} heading={heading} map={map} selected={selected} select={select} open={open} />
    </div>}
  </>;
}

function VaultWindow({ close, action, saving }) {
  const [busy, setBusy] = useState(false);
  async function repair(body) {
    if (saving.current) return { state: 'unavailable' };
    saving.current = true;
    setBusy(true);
    try {
      const result = await request(body);
      if (['saved', 'partial', 'uncertain', 'stale', 'changed'].includes(result.state)) {
        setData({ state: result.state });
      }
      return result;
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  const health = action === 'health';
  const trends = action === 'trends';
  const label = trends ? 'Topic trends' : health ? 'Vault health' : 'Knowledge map';
  const [reader, open] = useState(null);
  function refresh() {
    open(null);
    setData({ state: 'loading' });
    setRevision(n => n + 1);
  }
  const [data, setData] = useState({ state: 'loading' });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let current = true;
    request({ action }).then(result => { if (current) setData(result); });
    return () => { current = false; };
  }, [revision, action]);
  return <Modal label={label} close={close}>
    <header className="flex flex-wrap items-center gap-3">
      <div className="mr-auto">
        <h2 className="text-xl font-semibold text-white">{label}</h2>
        {data.state === 'ready' && <p className="mt-1 text-xs text-slate-400">{health ? 'Review' : 'Read only'} · {data.scope.join(' + ')} · Indexed {new Date(data.indexedAt).toLocaleString()}{data.missing && ' · Some folders unavailable'}</p>}
      </div>
      <button className={control} disabled={busy || data.state === 'loading'} onClick={refresh}><RefreshCw size={15} />Refresh</button>
      <button disabled={busy} className={control} aria-label={trends ? 'Close trends' : health ? 'Close dashboard' : 'Close map'} onClick={close}><X size={16} /></button>
    </header>
    {data.state === 'ready' ? <>
      {trends ? <TopicTrends data={data} open={open} /> :
        health ? <VaultHealth data={data} open={open} repair={repair} busy={busy} /> : <Explorer data={data} open={open} />}
      {reader && <Reader node={reader} generation={data.generation} close={() => open(null)}
        backLabel={trends ? 'Back to trends' : health ? 'Back to dashboard' : 'Back to map'} invalidate={setData} />}
    </> :
      <p role="status" className="py-16 text-center text-slate-300">{messages[data.state] || messages.unavailable}</p>}
  </Modal>;
}

export default function KnowledgeMap() {
  const [action, setAction] = useState(null);
  const saving = useRef(false);
  function close() {
    if (!saving.current) setAction(null);
  }
  return <div className="flex flex-wrap gap-2">
    <button type="button" className={control + ' border-teal-800 text-teal-200'} onClick={() => setAction('map')}><Network size={17} />Knowledge map</button>
    <button type="button" className={control + ' border-cyan-800 text-cyan-200'} onClick={() => setAction('trends')}><TrendingUp size={17} />Topic trends</button>
    <button type="button" className={control + ' border-sky-800 text-sky-200'} onClick={() => setAction('health')}><Activity size={17} />Vault health</button>
    <button type="button" className={control + ' border-violet-800 text-violet-200'} onClick={() => setAction('history')}><History size={17} />Enrich existing notes</button>
    <button type="button" className={control} onClick={() => setAction('documents')}>Document search</button>
    <button type="button" className={control} onClick={() => setAction('mappings')}>Tag mappings</button>
    {action === 'mappings' ? <Modal label="Tag mappings" close={close}>
      <TagMappings close={close} control={control} saving={saving} />
    </Modal> : action === 'documents' ? <Modal label="Document search" close={close}>
      <DocumentSearch request={request} close={close} control={control} />
    </Modal> : action === 'history' ? <Modal label="Enrich existing notes" close={close}>
      <HistoricalReview request={request} close={close} saving={saving} />
    </Modal> : action && <VaultWindow action={action} close={close} saving={saving} />}
  </div>;
}
