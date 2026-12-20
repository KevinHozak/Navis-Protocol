"use client";

import { useEffect, useRef, useState } from 'react';
import { Minus, Plus, Maximize2 } from 'lucide-react';
import { hit, origin, title } from '../lib/knowledgeMap.mjs';

function draw(canvas, map, size, scale, view, selected, hover) {
  const { width, height } = size;
  const dpr = window.devicePixelRatio || 1;
  const ctx = canvas.getContext('2d');
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  ctx.scale(dpr, dpr);
  ctx.translate(width / 2 + view.x, height / 2 + view.y);
  ctx.scale(scale, scale);
  ctx.textAlign = 'center';
  const focus = hover || selected;
  const active = node => node === focus || node === focus?.a || node === focus?.b;
  for (const cell of map.cells) {
    const { x, y, color } = cell;
    const glow = ctx.createRadialGradient(x, y, 5, x, y, 143);
    glow.addColorStop(0, color + '20');
    glow.addColorStop(1, color + '00');
    ctx.fillStyle = glow;
    ctx.fillRect(x - 144, y - 144, 288, 288);
    ctx.strokeStyle = color + '32';
    ctx.lineWidth = 1 / scale;
    ctx.beginPath();
    ctx.ellipse(x, y + 5, 155, 112, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  function line(edge, highlighted) {
    const explicit = !!edge.linkedFrom.length;
    ctx.strokeStyle = explicit ? '#fbbf24' : '#7dd3fc';
    ctx.globalAlpha = highlighted ? 1 : focus ? 0.09 : map.edges.length > 250 ? 0.2 : 0.72;
    ctx.lineWidth = (highlighted ? 3 : explicit ? 1.8 : 1.3) / scale;
    ctx.setLineDash(explicit ? [] : [5 / scale, 4 / scale]);
    ctx.beginPath();
    ctx.moveTo(edge.a.x, edge.a.y);
    ctx.lineTo(edge.b.x, edge.b.y);
    ctx.stroke();
  }
  for (const edge of map.edges) line(edge, false);
  if (focus) for (const edge of focus.edges || [focus]) line(edge, true);
  ctx.globalAlpha = 1;
  ctx.setLineDash([]);
  for (const cell of map.cells) {
    if (scale < 0.24 && !cell.members.some(active)) continue;
    ctx.font = '600 ' + Math.min(32, 14 / scale) + 'px system-ui';
    ctx.fillStyle = cell.color;
    ctx.fillText(cell.label.toUpperCase(), cell.x, cell.y - 116, 325);
  }
  for (const node of map.nodes) {
    const { x, y, color } = node;
    const r = (active(node) ? 8 : 5) / Math.max(0.45, scale);
    ctx.fillStyle = active(node) ? '#fff' : color;
    ctx.beginPath();
    if (node.path.toLowerCase().startsWith('journal/')) ctx.rect(x - r, y - r, r * 2, r * 2);
    else ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
    if (active(node)) {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5 / scale;
      ctx.beginPath();
      ctx.arc(x, y, r * 1.65, 0, Math.PI * 2);
      ctx.stroke();
    }
    if (scale >= 2.2 || (scale > 0.62 && map.nodes.length <= 24)) {
      const name = title(node);
      ctx.font = (12 / scale) + 'px system-ui';
      ctx.strokeStyle = '#090e18';
      ctx.lineWidth = 4 / scale;
      const label = name.length > 21 ? name.slice(0, 20) + '…' : name;
      ctx.strokeText(label, x, y + 24 / scale, 140 / scale);
      ctx.fillStyle = '#e2e8f0';
      ctx.fillText(label, x, y + 24 / scale, 140 / scale);
    }
  }
}

export default function TopicCanvas({ map, selected, onSelect }) {
  const canvas = useRef(null);
  const drag = useRef(null);
  const [hover, setHover] = useState(null);
  const [size, setSize] = useState({ width: 1, height: 1 });
  const [view, setView] = useState(origin);
  const scale = view.zoom * Math.min(size.width / map.width, size.height / map.height);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width && height) setSize({ width, height });
    });
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const frame = requestAnimationFrame(() => draw(canvas.current, map, size, scale, view, selected, hover));
    return () => cancelAnimationFrame(frame);
  }, [map, size, scale, view, selected, hover]);

  function zoom(factor, x = 0, y = 0) {
    setHover(null);
    setView(v => {
      const next = Math.min(128, Math.max(0.5, v.zoom * factor));
      return { zoom: next, x: x + (v.x - x) * next / v.zoom, y: y + (v.y - y) * next / v.zoom };
    });
  }
  useEffect(() => {
    const node = canvas.current;
    function wheel(e) {
      e.preventDefault();
      zoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.offsetX - node.clientWidth / 2, e.offsetY - node.clientHeight / 2);
    }
    node.addEventListener('wheel', wheel, { passive: false });
    return () => node.removeEventListener('wheel', wheel);
  }, []);
  function locate(e) {
    const rect = e.currentTarget.getBoundingClientRect();
    return hit(map, (e.clientX - rect.left - size.width / 2 - view.x) / scale,
      (e.clientY - rect.top - size.height / 2 - view.y) / scale, scale);
  }
  const control = 'rounded-md p-2 hover:bg-white/10 focus-visible:ring-2 focus-visible:ring-cyan-300';
  return <div className="relative min-h-[300px] overflow-hidden rounded-xl border border-white/10 bg-[#080f1b]"
    style={{ backgroundImage: 'radial-gradient(#203245 0.8px,transparent 0.8px)', backgroundSize: '22px 22px' }}>
    <canvas ref={canvas} role="img" aria-label="Topic graph. Explore the same notes and connections in the list."
      className={'absolute inset-0 h-full w-full touch-none ' + (hover ? 'cursor-pointer' : 'cursor-grab active:cursor-grabbing')}
      onPointerDown={e => {
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { x: e.clientX, y: e.clientY, view };
      }}
      onPointerMove={e => {
        const start = drag.current;
        if (!start) return setHover(locate(e));
        const dx = e.clientX - start.x, dy = e.clientY - start.y;
        if (Math.hypot(dx, dy) > 3) {
          start.moved = true;
          setHover(null);
          setView({ ...start.view, x: start.view.x + dx, y: start.view.y + dy });
        }
      }}
      onPointerUp={e => {
        if (drag.current && !drag.current.moved) onSelect(locate(e));
        drag.current = null;
      }}
      onPointerCancel={() => { drag.current = null; }} onPointerLeave={() => setHover(null)} />
    <div className="absolute bottom-3 left-3 flex items-center rounded-lg border border-white/10 bg-zinc-950/90 text-slate-200">
      <button className={control} aria-label="Zoom out" onClick={() => zoom(0.75)}><Minus size={16} /></button>
      <output className="min-w-12 text-center text-xs tabular-nums">{Math.round(view.zoom * 100)}%</output>
      <button className={control} aria-label="Zoom in" onClick={() => zoom(1.4)}><Plus size={16} /></button>
      <button className={control} aria-label="Fit graph" onClick={() => setView(origin)}><Maximize2 size={15} /></button>
    </div>
    {hover && <div className="pointer-events-none absolute left-3 top-3 max-w-[90%] truncate rounded-md bg-black/90 px-3 py-2 text-xs text-white">
      {hover.path || (title(hover.a) + ' ↔ ' + title(hover.b))}
    </div>}
  </div>;
}
