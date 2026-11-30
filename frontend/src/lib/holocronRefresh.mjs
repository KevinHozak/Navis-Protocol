// Holocron files are outputs of this refresh, not inputs to it. Watching them
// here creates a feedback loop because the current-week endpoint persists them.
export function isHolocronInputChange(event) {
  const path = (event?.path || '').replace(/\\/g, '/').replace(/^\/+/, '').toLowerCase();
  return path.startsWith('journal/') && path.endsWith('.md');
}

export function createHolocronRefresh(refresh, delay = 250) {
  let active = true;
  let running = false;
  let pending = false;
  let timer;

  const run = async () => {
    if (!active) return;
    if (running) { pending = true; return; }
    running = true;
    try { await refresh(); } finally {
      running = false;
      if (active && pending) { pending = false; schedule(); }
    }
  };
  const schedule = () => {
    if (!active) return;
    clearTimeout(timer);
    timer = setTimeout(run, delay);
  };
  return {
    start: run,
    onChange: (event) => { if (isHolocronInputChange(event)) schedule(); },
    stop: () => { active = false; clearTimeout(timer); },
  };
}
