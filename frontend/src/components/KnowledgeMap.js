"use client";

import { useEffect, useMemo, useRef, useState } from 'react';
import { Network, RefreshCw, X } from 'lucide-react';
import { API_BASE, apiFetch, isTauriRuntime } from '../lib/desktopApi';
import { initial, layout, title } from '../lib/knowledgeMap.mjs';
import TopicCanvas from './TopicCanvas';

const control = 'inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 hover:border-teal-400 focus-visible:outline-teal-300';
const messages = {
  loading: 'Checking access and building topics locally…',
  stale: 'The Vault index is out of date. Refresh after the next index update.',
  limit: 'The map reached its local scan limit. Try a smaller indexed scope.',
  unavailable: 'Map unavailable. Check the local Vault index and read permissions.',
};

async function request(body) {
  try {
    if (!isTauriRuntime()) {
      const local = host => ['localhost', '127.0.0.1', '[::1]'].includes(host);
      const endpoint = new URL(API_BASE, location.origin);
      if (!local(location.hostname) || !local(endpoint.hostname) ||
          !['http:', 'https:'].includes(endpoint.protocol)) throw new Error();
    }
    const response = await apiFetch('/api/knowledge-notes/map', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), redirect: 'error', cache: 'no-store',
    });
    if (response.ok) return await response.json();
  } catch { /* Never expose local paths from transport errors. */ }
  return { state: 'unavailable' };
}

function Modal({ label, close, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} aria-label={label} onCancel={e => {
    if (e.target === e.currentTarget) { e.preventDefault(); close(); }
  }} className="m-auto max-h-[94dvh] w-[min(96vw,1440px)] max-w-none overflow-auto rounded-2xl border border-slate-700 bg-[#0d1420] p-5 text-left text-sm text-slate-200 shadow-2xl backdrop:bg-black/80 [color-scheme:dark]">
    {children}
  </dialog>;
}

function Reader({ node, generation, close, invalidate }) {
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
  return <Modal label="Source note" close={close}>
    <div className="sticky top-0 flex items-center justify-between gap-4 bg-[#0d1420] pb-4">
      <h3 className="break-all text-teal-200">{node.path}</h3>
      <button className={control} onClick={close}>Back to map</button>
    </div>
    <pre className="mx-auto max-w-3xl whitespace-pre-wrap break-words font-sans leading-7">{text ?? 'Opening note…'}</pre>
  </Modal>;
}

function Results({ heading, map, selected, select, open }) {
  const [links, setLinks] = useState(false);
  const [limit, setLimit] = useState(30);
  const previous = useRef(null);
  const list = links ? map.edges : map.nodes;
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
      <span className="block break-all text-xs text-slate-400">{node ? item.label + ' · ' + item.path : item.linkedFrom.length ? 'Wikilink' : item.topics.join(' · ')}</span>
    </button>;
  }
  const sources = selected?.path ? [selected] : selected ? [selected.a, selected.b] : [];
  return <aside className="max-h-[61vh] overflow-auto rounded-xl border border-slate-800 bg-slate-950/50">
    <h3 ref={heading} tabIndex={-1} className="px-3 pt-3 font-semibold text-teal-200">{selected ? selected.path ? 'Note details' : 'Connection evidence' : 'Explore the map'}</h3>
    {selected && <section className="space-y-3 p-3">
      <button className={control} onClick={() => { select(null); previous.current?.focus(); }}>Back to list</button>
      {selected.path ? <p>{selected.label} · {selected.edges.length} visible connections</p> : <>
        {selected.linkedFrom.length ? <p className="text-amber-300">Saved wikilink from {sources.filter(n => selected.linkedFrom.includes(n.id)).map(title).join(' and ')}</p> : <p className="text-sky-300">Inferred from shared terms</p>}
        {!!selected.topics.length && <p>{selected.topics.join(' · ')}</p>}
      </>}
      {sources.map(node => <div key={node.id} className="space-y-1 break-all">
        <button className={control} onClick={() => open(node)}>Open {title(node)}</button>
        <p className="text-xs text-slate-400">{node.path}</p>
        <p className="text-xs">{node.date} · {node.tags.join(' ') || 'No area tags'}</p>
      </div>)}
      {selected.edges?.map(row)}
    </section>}
    <div className="flex gap-2 p-3">
      {['Notes', 'Connections'].map((name, i) => <button key={name} aria-pressed={links === !!i}
        className={control + ' aria-pressed:border-teal-400 aria-pressed:text-teal-200'}
        onClick={() => { setLinks(!!i); select(null); setLimit(30); }}>{name}</button>)}
    </div>
    {list.slice(0, limit).map(row)}
    {limit < list.length && <button className={control} onClick={() => setLimit(limit + 30)}>Show more</button>}
  </aside>;
}

function Explorer({ data, invalidate }) {
  const heading = useRef(null);
  const [filters, setFilters] = useState(initial);
  const [revision, setRevision] = useState(0);
  const [selected, select] = useState(null);
  const [reader, open] = useState(null);
  const map = useMemo(() => layout(data, filters), [data, filters]);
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
    {!map.edges.length && <p className="mb-3 text-amber-200">{!data.nodes.length ? 'No eligible notes in the indexed scope.' : !map.nodes.length ? 'No notes match these filters.' : 'No connections found among the visible notes.'}</p>}
    {!!map.nodes.length && <div key={revision} className="grid gap-3 lg:h-[61vh] lg:grid-cols-[minmax(0,1fr)_320px]">
      <TopicCanvas map={map} selected={selected} onSelect={item => {
        select(item);
        if (item) heading.current?.focus();
      }} />
      <Results heading={heading} map={map} selected={selected} select={select} open={open} />
    </div>}
    {reader && <Reader node={reader} generation={data.generation} close={() => open(null)} invalidate={invalidate} />}
  </>;
}

function MapWindow({ close }) {
  const [data, setData] = useState({ state: 'loading' });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let current = true;
    request({ action: 'map' }).then(result => { if (current) setData(result); });
    return () => { current = false; };
  }, [revision]);
  return <Modal label="Knowledge map" close={close}>
    <header className="flex flex-wrap items-center gap-3">
      <div className="mr-auto">
        <h2 className="text-xl font-semibold text-white">Knowledge map</h2>
        {data.state === 'ready' && <p className="mt-1 text-xs text-slate-400">Read only · {data.scope.join(' + ')} · Indexed {new Date(data.indexedAt).toLocaleString()}{data.missing && ' · Some folders unavailable'}</p>}
      </div>
      <button className={control} disabled={data.state === 'loading'} onClick={() => {
        setData({ state: 'loading' }); setRevision(n => n + 1);
      }}><RefreshCw size={15} />Refresh</button>
      <button className={control} aria-label="Close map" onClick={close}><X size={16} /></button>
    </header>
    {data.state === 'ready' ? <Explorer data={data} invalidate={setData} /> :
      <p role="status" className="py-16 text-center text-slate-300">{messages[data.state] || messages.unavailable}</p>}
  </Modal>;
}

export default function KnowledgeMap() {
  const [visible, setVisible] = useState(false);
  return <>
    <button type="button" className={control + ' border-teal-800 text-teal-200'} onClick={() => setVisible(true)}><Network size={17} />Knowledge map</button>
    {visible && <MapWindow close={() => setVisible(false)} />}
  </>;
}
