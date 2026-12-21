"""Bounded, local passage matching over the configured read-only index."""
from collections import Counter
from pathlib import Path
import re
import time

from services.knowledge_text import matching_lines
from services.vault_settings import settings
from services.vault_access import VaultAccessError, VaultPolicy, _path_input, _snapshot
from services.vault_index import _check, search_vault
from services.vault_limits import scan_timeout_seconds

# Small, auditable vocabulary. Unlisted terms still match literally.
GROUPS = (
    "sleep sleeping rest bedtime", "improve improving better", "exercise workout training",
    "stress stressed tension", "anxiety anxious worry worries", "calm calming relax relaxation",
    "walk walking walks stroll", "evening evenings night nightly", "habit habits routine routines",
    "budget budgeting spending expenses", "save saving savings", "money finances financial",
    "focus concentration concentrating", "distractions interruptions", "reading read books",
    "backup backups snapshots", "restore recovery recover", "notes note journal journaling",
    "tasks task todo", "plan plans planning", "garden gardening", "plants planting",
)
FORMS = {group.split()[0]: group.split() for group in GROUPS}
CANONICAL = {word: key for key, words in FORMS.items() for word in words}
STOP = set("""the and for with about from into that this these those have been had were was are
will would could should after before when what how why where which who their they them there
here then than some only also more just very like need want today yesterday tomorrow again
your you our but not out all make made can did doing get got has using use trying try""".split())
WORD = re.compile(r"[^\W\d_]{3,36}")


def concepts(text):
    for word in WORD.findall(text.casefold()):
        if word not in STOP:
            yield CANONICAL.get(word, word)


class Discovery:
    def __init__(self, source, passage, active_digest, *, keys=None):
        self.active_digest = active_digest
        self.source = source.casefold()
        if keys is None:
            keys = (key for _, _, line in matching_lines(passage) for key in concepts(line))
        self.keys = {key for key, _ in Counter(keys).most_common(12)}
        # Only alphabetic tokens from WORD or FORMS enter the FTS expression.
        self.query = " OR ".join(f'"{term}"' for key in sorted(self.keys)
                                 for term in FORMS.get(key, [key]))
        self.matches = {}

    def includes(self, relative):
        name = relative.casefold()
        return name != self.source and name.startswith(("journal/", "library/"))

    def consider(self, path, text, digest, deadline, files=None):
        if digest == self.active_digest or digest in self.matches:
            return
        best = 1
        lines = text.splitlines()
        try:
            for number, _, scoring in matching_lines(text):
                _check(deadline)
                line = lines[number - 1]
                # Overlap windows so the explanation and visible excerpt agree.
                for start in range(0, len(scoring), 140):
                    excerpt = line[start:start + 220].strip()
                    shared = self.keys.intersection(concepts(scoring[start:start + 220]))
                    if len(shared) > best:
                        previous = lines[number - 2][-180:] if number > 1 else ""
                        following = lines[number][:180] if number < len(lines) else ""
                        context = line[max(0, start - 240):start + 460]
                        best = len(shared)
                        self.matches[digest] = {
                            "path": path, "line": number, "excerpt": excerpt,
                            "reason": sorted(shared), "passage": "\n".join((previous, context, following)).strip(),
                        }
        except ValueError:
            self.matches.pop(digest, None)

    def results(self):
        # Stable sort keeps FTS rank as the tie breaker.
        return sorted(self.matches.values(), key=lambda item: -len(item["reason"]))[:3]


def discover(root, body):
    try:
        config = Path.home() / ".codex" / "config.toml"
        env = settings(config)
        if Path(root) != Path(env["NAVIS_ROOT"]):
            return {"state": "unavailable"}
        policy = VaultPolicy.from_env(env)
        source, passage = body["source"], body["passage"]
        if not isinstance(passage, str) or len(passage) > 1200 or not isinstance(source, str):
            return {"state": "unavailable"}
        source = source.replace("\\", "/")
        if source:
            if not source.casefold().startswith(("journal/", "library/")):
                return {"state": "unavailable"}
            _, _, active_digest, _ = _snapshot(policy, _path_input(source))
        else:
            # Unsaved Library composer draft.
            if not policy.allows(("Library",)):
                return {"state": "unavailable"}
            active_digest = None
        strategy = Discovery(source, passage, active_digest)
        strategy.semantic_query = passage
        if len(strategy.keys) < 2:
            return {"state": "empty"}
        matches = search_vault(policy, env.get("NAVIS_MCP_STATE_DIR"), {"limit": 20},
                               deadline=time.monotonic() + scan_timeout_seconds(env), discovery=strategy)
        if settings(config) != env:
            return {"state": "unavailable"}
        if source and _snapshot(policy, _path_input(source))[2] != active_digest:
            return {"state": "stale"}
        return {"state": "ready" if matches else "empty", "matches": matches}
    except VaultAccessError as exc:
        return {"state": "stale" if exc.code in {"source_changed", "index_stale"} else "unavailable"}
    except (KeyError, ValueError, OSError, TypeError):
        return {"state": "unavailable"}
