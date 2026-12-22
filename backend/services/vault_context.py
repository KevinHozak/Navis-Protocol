"""Bounded context over fresh, policy-checked Journal and Library candidates."""
from datetime import datetime, timezone
import json
from pathlib import PurePosixPath
import re
from zoneinfo import ZoneInfo

from services import vault_index as index
from services.discovery import Discovery, FORMS, concepts
from services.knowledge_text import matching_lines
from services.trend_dates import library_dates
from services.vault_access import MAX_DATA_BYTES, VaultAccessError
from services.wikilinks import kind


def rank_context(matches, related, limit=5):
    """Keep each engine's rank, preferring direct matches over inferred connections."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ValueError("Invalid context limit")
    paths, digests, results = set(), set(), []
    for direct, hits in ((True, matches[:20]), (False, related[:3])):
        for hit in hits:
            path = hit["path"]
            collection = kind(path)
            digest = hit.get("sha256")
            if not collection or path.casefold() in paths or (digest and digest in digests):
                continue
            paths.add(path.casefold())
            if digest:
                digests.add(digest)
            line = hit["start_line"] if direct else hit["line"]
            row = {"path": path, "start_line": line, "end_line": hit["end_line"] if direct else line,
                   "evidence": "direct" if direct else "inferred",
                   "excerpt": hit["snippet"] if direct else hit["excerpt"]}
            if collection == "Journal":
                row.update(date=PurePosixPath(path).stem, date_basis="journal")
            elif hit.get("modified_at"):
                row.update(date=hit["modified_at"], date_basis="modified")
            if not direct:
                row["reason"] = hit["reason"]
            results.append(row)
            if len(results) == limit:
                return results
    return results


CHANGE = re.compile(r"\b(?:i (?:no longer|changed my mind|used to|now prefer)|superseded by|"
                    r"replaces (?:my |the )?(?:earlier|previous) (?:decision|plan)|"
                    r"reversed my decision)\b", re.I)
STANCE = re.compile(r"\bi (do not |don't |no longer )?(prefer|support|use|recommend|want) "
                    r"([^.!?;\n]{2,160})(?=[.!?;]|$)", re.I)


def view_signals(rows, candidates, keys):
    """Report review cues, never conclude that the newest file is authoritative."""
    claims = {}
    signals = []
    for rank, row in enumerate(rows, 1):
        if row["date_basis"] != "journal" or row["evidence"] != "direct":
            continue
        for line, prose in candidates[row["path"]]["lines"]:
            if not row["start_line"] <= line <= row["end_line"] or not keys.intersection(concepts(prose)):
                continue
            ref = {"rank": rank, "line": line}
            cue = CHANGE.search(prose)
            if cue:
                signals.append({"kind": "possible_revision", "source": ref, "cue": cue[0]})
                if len(signals) >= 8:
                    return signals
            for match in STANCE.finditer(prose):
                subject = " ".join(match[3].casefold().split())
                if not keys.intersection(concepts(subject)):
                    continue
                key = match[2].casefold(), subject
                negative = bool(match[1])
                previous = claims.get((key, not negative))
                if previous and previous["rank"] != rank:
                    older, newer = sorted((ref, previous), key=lambda r: rows[r["rank"] - 1]["date"])
                    signals.append({"kind": "possible_conflict", "source": newer, "other": older})
                claims[key, negative] = ref
                if len(signals) >= 8:
                    return signals[:8]
    return signals[:8]


class Context:
    def __init__(self, query, limit, tz):
        self.limit = limit
        self.tz = tz
        self.direct = []
        self.candidates = {}
        self.related = Discovery("", "", None, keys=concepts(query))
        self.expansion = None
        # Require a match for each selected concept. A lone shared term cannot
        # flood the candidate window. Never relax an explicit quoted phrase.
        if len(self.related.keys) >= 2 and '"' not in query:
            self.expansion = " AND ".join(
                "(" + " OR ".join(f'"{term}"' for term in FORMS.get(key, [key])) + ")"
                for key in sorted(self.related.keys)
            )

    def includes(self, path):
        return bool(kind(path))

    def consider(self, path, text, digest, info, offset, direct, deadline):
        item = {"sha256": digest, "modified_at": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
                "lines": [], "dates": {}}
        if direct:
            hit = index._excerpt(path, text, digest, info, offset)
            # Keep a short prefix on the same line so negations preceding
            # the first search term remain visible without moving the citation.
            prefix = min(160, hit["start_column"])
            hit["snippet"] = text[offset - prefix:offset] + hit["snippet"]
            self.direct.append(hit)
        else:
            self.related.consider(path, text, digest, deadline)
            if digest not in self.related.matches:
                return
        try:
            if kind(path) == "Library":
                item["dates"] = library_dates(text, self.tz)
            elif direct:
                item["lines"] = [(n, line[:2000]) for n, _, line in matching_lines(text)
                                 if hit["start_line"] <= n <= hit["end_line"]]
        except ValueError:
            pass
        self.candidates[path] = item

    def result(self, coverage, truncated):
        related = self.related.results()
        for hit in related:
            item = self.candidates[hit["path"]]
            hit.update(sha256=item["sha256"], modified_at=item["modified_at"])
        ranked = rank_context(self.direct, related, 10)
        rows = ranked[:self.limit]
        for row in rows:
            item = self.candidates[row["path"]]
            row["sha256"] = item["sha256"]
            for basis in ("published", "created", "acquired"):
                dates = item["dates"].get(basis, [])
                if len(dates) == 1 and "date" in dates[0]:
                    row.update(date=dates[0]["date"], date_basis=basis, date_line=dates[0]["line"])
                    break
        while True:
            result = {"status": "ok", "coverage": coverage, "continuation": None,
                      "truncated": truncated or len(ranked) > len(rows) or len(self.direct) + len(related) > 10
                      or len(self.related.matches) > 3,
                      "data": {"matches": rows, "signals": view_signals(rows, self.candidates, self.related.keys)}}
            if len(json.dumps(result, ensure_ascii=False).encode()) <= MAX_DATA_BYTES:
                return result
            if len(rows) <= 1:
                raise VaultAccessError("response_too_large")
            rows.pop()


def get_vault_context(policy, state_directory, arguments, *, deadline=None):
    if not isinstance(arguments, dict) or set(arguments) - {"query", "limit", "root"}:
        raise VaultAccessError("invalid_argument")
    query = arguments.get("query")
    index._query(query)
    limit = arguments.get("limit", 5)
    if (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10
            or ("root" in arguments and not isinstance(arguments["root"], str))):
        raise VaultAccessError("invalid_argument")
    strategy = Context(query, limit, ZoneInfo(policy.timezone))
    return index.search_vault(policy, state_directory, {**arguments, "limit": 20},
                              deadline=deadline, context=strategy)
