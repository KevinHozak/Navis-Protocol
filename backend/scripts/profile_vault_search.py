"""Standalone read-only timing probe. No query, paths, snippets or digests in output."""
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import sys
from time import monotonic
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import vault_index as index
from services.vault_access import VaultPolicy
from services.vault_limits import scan_timeout_seconds
from services.wikilinks import CONFIG, settings


def profile(policy, state, arguments, budget):
    """Instrument one synchronous search in a dedicated process only."""
    totals = Counter()
    inventories = []
    inventory, parallel, generation = index._inventory, index._parallel, index.open_generation

    def timed(key, fn):
        def wrapper(*args, **kwargs):
            start = monotonic()
            result = fn(*args, **kwargs)
            totals[key] += monotonic() - start
            return result
        return wrapper

    def walk(*args, **kwargs):
        start = monotonic()
        result = inventory(*args, **kwargs)
        inventories.append(monotonic() - start)
        return result

    def probes(*args, **kwargs):
        # Include worker startup and teardown, excluding consumer time.
        start = monotonic()
        for item in parallel(*args, **kwargs):
            totals["probe_wait"] += monotonic() - start
            yield item
            start = monotonic()
        totals["probe_wait"] += monotonic() - start

    @contextmanager
    def opened(*args, **kwargs):
        start = monotonic()
        with generation(*args, **kwargs) as (db, *metadata):
            totals["generation"] = monotonic() - start

            class Lookup:
                create_function = db.create_function

                def execute(self, *args):
                    cursor = timed("lookup", db.execute)(*args)
                    self.fetchall = timed("lookup", cursor.fetchall)
                    return self

            yield Lookup(), *metadata

    with (patch.object(index, "_inventory", walk), patch.object(index, "_parallel", probes),
          patch.object(index, "open_generation", opened),
          patch.object(index, "_snapshot", timed("hit_validation", index._snapshot)),
          patch.object(index, "_excerpt", timed("excerpts", index._excerpt))):
        start = monotonic()
        result = index.search_vault(policy, state, arguments, deadline=start + budget)
        duration = monotonic() - start
    totals["walk"] = sum(inventories) - totals["probe_wait"]
    start = monotonic()
    json.dumps(result, ensure_ascii=False).encode("utf8")
    serialization = monotonic() - start
    totals["other"] = duration - sum(totals.values())
    totals.update(total=duration, serialization=serialization)
    return result, {"ms": {k: round(v * 1000, 3) for k, v in totals.items()},
                    "inventory_ms": [round(t * 1000, 3) for t in inventories]}


def main():
    config = Path.home() / CONFIG
    env = settings(config)
    policy = VaultPolicy.from_env(env)
    runs = []
    first = None
    for _ in range(2):
        if settings(config) != env:
            raise ValueError
        result, timing = profile(policy, env["NAVIS_MCP_STATE_DIR"], {"query": "sleep"},
                                 scan_timeout_seconds(env))
        if settings(config) != env or (first is not None and result != first):
            raise ValueError
        first = result
        runs.append(timing)
    print(json.dumps({"identical": True, "first": runs[0], "repeat": runs[1]}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("No comparison available. Check permissions, freshness and scan budget.")
