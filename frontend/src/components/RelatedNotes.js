"use client";

import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { API_BASE, apiFetch, isTauriRuntime } from '../lib/desktopApi';

const preference = 'navis.discovery.disabled';
const messages = {
  pending: 'Finding connections…',
  empty: 'No close matches',
  stale: 'Index out of date',
  unavailable: 'Search unavailable for this note',
};

async function lookup(source, passage) {
  if (!isTauriRuntime()) {
    const local = name => ['localhost', '127.0.0.1', '[::1]'].includes(name);
    const endpoint = new URL(API_BASE, location.origin);
    if (!local(location.hostname) || !local(endpoint.hostname) ||
        !['http:', 'https:'].includes(endpoint.protocol)) throw new Error();
  }
  const response = await apiFetch('/api/knowledge-notes/related', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source, passage }), redirect: 'error', cache: 'no-store',
  });
  if (!response.ok) throw new Error();
  return response.json();
}

// Keep only the active paragraph or the text around the editor caret.
function currentText(element) {
  if (element.tagName !== 'TEXTAREA') return element.textContent.trim().slice(0, 1000);
  const { value, selectionStart: i, selectionEnd: j } = element;
  return (i !== j ? value.slice(i, j) :
    value.slice(Math.max(0, i - 500), i).split('\n').pop() +
    value.slice(i, i + 500).split('\n')[0]).trim().slice(0, 1000);
}

export default function RelatedNotes({ source = '', children, revision }) {
  const content = useRef(null);
  const panel = useRef(null);
  const [enabled, setEnabled] = useState(false);
  const [passage, changePassage] = useState('');
  const previous = useRef('');
  function setPassage(next) {
    if (next !== previous.current) {
      previous.current = next;
      setAnswer(null);
      changePassage(next);
    }
  }
  const [retry, setRetry] = useState(0);
  const [answer, setAnswer] = useState(null);
  const queue = useRef(Promise.resolve());

  useEffect(() => {
    try { setEnabled(localStorage.getItem(preference) !== '1'); } catch {}
  }, []);

  useEffect(() => {
    if (!enabled) return;
    const node = content.current;
    if (!node) return;
    let frame;
    function follow() {
      if (node.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA') {
        setPassage(currentText(document.activeElement));
        return;
      }
      const top = panel.current.getBoundingClientRect().bottom;
      for (const item of node.querySelectorAll('p,li,blockquote,pre')) {
        const rect = item.getBoundingClientRect();
        if (rect.top > innerHeight) break;
        if (rect.bottom > top && item.textContent.trim().length >= 12) {
          setPassage(currentText(item));
          return;
        }
      }
      setPassage('');
    }
    function scroll(event) {
      if (panel.current.contains(event.target)) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(follow);
    }
    follow();
    window.addEventListener('scroll', scroll, true);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', scroll, true);
    };
  }, [enabled, revision, source]);

  useEffect(() => {
    if (!enabled || !passage) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      // A native invocation cannot be aborted. Coalesce superseded requests.
      queue.current = queue.current.then(async () => {
        if (cancelled) return;
        let result;
        try { result = await lookup(source, passage); }
        catch { result = { state: 'unavailable' }; }
        if (!cancelled) setAnswer({ passage, source, result });
      });
    }, 650);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [enabled, passage, source, retry]);

  function select(event) {
    if (!enabled) return;
    const item = event.target.closest('textarea,p,li,blockquote,pre');
    if (item) setPassage(currentText(item));
    else if (event.target === content.current) setPassage('');
  }
  function toggle() {
    try { localStorage.setItem(preference, enabled ? '1' : '0'); } catch {}
    setEnabled(!enabled);
    setAnswer(null);
    setPassage('');
  }
  const result = answer?.passage === passage && answer.source === source ? answer.result : null;
  const state = result?.state || (passage ? 'pending' : 'empty');
  return <>
    <aside ref={panel} aria-label="Related notes" className="sticky top-0 z-10 mb-4 max-h-[35vh] overflow-auto rounded-xl border border-white/10 bg-zinc-950/90 p-3 text-sm backdrop-blur-md">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" aria-pressed={enabled} onClick={toggle} className="font-semibold text-cyan-300">
          Related notes · {enabled ? 'On' : 'Off'}
        </button>
        {enabled && <span role="status" className="text-xs text-white/70">{messages[state] || ''}</span>}
        {enabled && ['stale','unavailable'].includes(state) && <button type="button" className="text-cyan-200 underline" onClick={() => { setAnswer(null); setRetry(n => n + 1); }}>Retry</button>}
      </div>
      {enabled && state === 'ready' && <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mt-2 grid gap-2 md:grid-cols-3">
        {result.matches.map(match => <details key={match.path} className="min-w-0 rounded-lg border border-white/10 p-2 [overflow-wrap:anywhere] open:col-span-full">
          <summary className="cursor-pointer text-xs text-cyan-200">
            <span className="underline">{match.path} · L{match.line}</span>
            <span className="mt-1 block text-white/70">{match.similarity != null
              ? 'Local semantic match · cosine ' + match.similarity.toFixed(2)
              : 'Shared topics · ' + match.reason.join(', ')}</span>
            <span className="mt-1 block text-white/90">{match.excerpt}</span>
          </summary>
          <p className="mt-2 whitespace-pre-wrap border-l-2 border-cyan-400/50 pl-3 text-white">{match.passage}</p>
        </details>)}
      </motion.div>}
    </aside>
    <div ref={content} onClick={select} onInput={select} onSelect={select} onFocus={select}>{children}</div>
  </>;
}
