"""Local Library area suggestions and reviewed, additive Markdown tags."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import time

from services import vault_index as index
from services.combat_completion import atomic_bytes
from services.discovery import concepts
from services.vault_access import MAX_FILE_BYTES, VaultAccessError, VaultPolicy, _path_input, _snapshot
from services.tag_metadata import vocabulary
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings
from services.wikilinks import CONFIG, prose, review_lock, verify

# Each synonym family contributes at most one vote. A single topic is too weak.
AREAS = {
    "SANCTUM": ("self", ("sleep bedtime insomnia", "exercise workout fitness jogging walk",
                         "stress anxiety mindfulness calm meditation", "habit routine",
                         "nutrition diet hydration", "health therapy wellness mood")),
    "DOMESTIC": ("home", ("home house household apartment domestic", "repair repairs maintenance plumbing",
                          "cleaning laundry chores vacuum", "garden plants yard lawn",
                          "family children parenting", "cooking kitchen groceries meals")),
    "FRONT": ("office", ("office workplace work employer", "team colleagues coworkers staff",
                         "client customer stakeholder", "meeting meetings agenda standup",
                         "deadline delivery milestone sprint", "project projects backlog deployment")),
    "GAUNTLET": ("finance", ("budget expenses spending", "money financial finances cash income salary",
                             "tax taxes taxation", "bank banking accounts credit", "debt loan mortgage",
                             "bill bills invoice payments", "savings investing retirement investment")),
    "OUTLAND": ("world", ("travel trip vacation journey tourism", "flight flights airport airline",
                          "hotel hostel accommodation", "passport visa customs",
                          "itinerary sightseeing destination", "community volunteering volunteer")),
}
PROFILES = {f"#area/{area}": [set(concepts(group)) for group in groups]
            for area, groups in AREAS.values()}
INLINE = re.compile(r"(?<![\w/\\])#area/[\w-]+(?![\w/-])", re.I)


def analyze(text):
    words = set()
    tags = {"#" + key for key in vocabulary(text)} if "area/" in text.lower() else set()
    references = False
    visible = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    if "<!--" in visible:
        raise ValueError("Unclosed comment")
    for _, line in prose(visible):
        references |= line.strip() == "## Selected source references"
        if not references:
            words.update(concepts(INLINE.sub("", line)))
    return tags & PROFILES.keys(), words - {"reviewed", "findings", "uncertainty", "disagreements",
                                            "practical", "application", "references", "selected", "source"}


def library(policy, env, deadline):
    """The index supplies candidate paths only. Include recent saves before the next refresh."""
    roots = tuple(p for p in policy.allowed if p[0].casefold() == "library")
    if not roots:
        raise VaultAccessError("not_found")
    scoped = replace(policy, allowed=roots)
    files, _ = index._inventory(scoped, deadline)
    with index.open_generation(policy, env.get("NAVIS_MCP_STATE_DIR"), deadline) as (db, _, recorded, _):
        candidates = {path for path, in db.execute("SELECT path FROM notes WHERE notes MATCH 'area'")
                      if path in files}
    changed = {path for path in files if files[path] != recorded.get(path)}
    if len(changed) > 128:
        raise VaultAccessError("index_stale")
    candidates.update(changed)

    def inspect(path):
        index._check(deadline)
        _, text, digest, info = _snapshot(scoped, _path_input(path))
        if index._metadata(info) != files[path]:
            raise VaultAccessError("source_changed")
        try:
            tags, words = analyze(text)
        except ValueError:
            return None
        return (path, digest, tags, words) if tags else None

    for row in index._parallel(inspect, sorted(candidates), deadline):
        if row and eligible(row[0]):
            yield row


def rank(words, existing, examples, source):
    scores, reasons, evidence = {}, {}, {}
    for tag, groups in PROFILES.items():
        topics = [min(group & words) for group in groups if group & words]
        if len(topics) >= 2:
            scores[tag] = len(topics)
            reasons[tag] = topics[:4]
    for path, digest, tags, terms in examples:
        if path == source:
            continue
        shared = words & terms
        if len(shared) < 3:
            continue
        for tag in tags:
            score = min(5, len(shared))
            if score > scores.get(tag, 0):
                scores[tag] = score
                reasons[tag] = sorted(shared)[:4]
                evidence[tag] = (path, digest)
    ranked = sorted(scores.keys() - existing, key=lambda tag: (-scores[tag], tag))[:3]
    return [{"tag": tag, "topics": reasons[tag], "example": evidence.get(tag, (None,))[0]}
            for tag in ranked], {evidence[t][0]: evidence[t][1] for t in ranked if t in evidence}


def eligible(path):
    # The existing note reader passes IDs through URL parsing. Do not route a
    # literal fragment or percent escape to a different note.
    return (isinstance(path, str) and path.startswith("Library/") and path.lower().endswith(".md")
            and not any(c in path for c in "#?%\\"))


def note(policy, path):
    if not eligible(path):
        raise ValueError("Library Markdown only")
    relative, text, digest, _ = _snapshot(policy, _path_input(path))
    if relative != path:
        raise ValueError("Noncanonical note")
    return text, digest


def append_tags(text, digest, tags):
    newline = "\r\n" if "\r\n" in text else "\n"
    prefix = "" if not text or text.endswith(newline * 2) else newline if text.endswith(newline) else newline * 2
    raw = text.encode("utf8")
    if sha256(raw).hexdigest() != digest:
        raw = b"\xef\xbb\xbf" + raw
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Encoding changed")
    result = raw + (prefix + " ".join(tags) + newline).encode("utf8")
    if len(result) > MAX_FILE_BYTES:
        raise ValueError("File too large")
    return result


def area_tags(root, body):
    try:
        env = settings(Path.home() / CONFIG)
        if Path(root) != Path(env["NAVIS_ROOT"]):
            return {"state": "unavailable"}
        policy = VaultPolicy.from_env(env)
        deadline = time.monotonic() + scan_timeout_seconds(env)
        from services import area_mappings as mappings
        action = body["action"]
        rules = mappings.load(policy, env)
        if action in ("mapping-list", "mapping-save"):
            return mappings.review(policy, env, rules, body, deadline)
        if action == "rail":
            tag = "#area/" + AREAS[body["sector"]][0]
            if rules:
                return mappings.review(policy, env, rules, body, deadline, target=tag)
            paths = [path for path, _, tags, _ in library(policy, env, deadline) if tag in tags]
            mappings.check(policy, env, rules)
            return {"state": "ready", "paths": paths}
        source = body["source"]
        text, digest = note(policy, source)
        existing, words = analyze(text)
        native = sorted(existing)
        mapped = mappings.mapped(vocabulary(text), rules) if rules else set()
        existing.update(mapped)
        if action == "open":
            if "#area/" + AREAS[body["sector"]][0] not in existing:
                return {"state": "unavailable"}
            verify(policy, env, {source: digest})
            mappings.check(policy, env, rules)
            return {"state": "opened"}
        if action not in ("preview", "apply"):
            return {"state": "unavailable"}
        if action == "apply":
            selected = body["selected"]
            if not isinstance(selected, list) or not 1 <= len(selected) <= 3 or not all(isinstance(t, str) for t in selected):
                return {"state": "invalid"}
            if set(selected) <= existing:
                return {"state": "linked"}
            if body.get("digest") != digest:
                return {"state": "changed"}
        suggestions, evidence = rank(words, existing, library(policy, env, deadline), source)
        expected = {source: digest, **evidence}
        verify(policy, env, expected)
        mappings.check(policy, env, rules)
        if action == "preview":
            return {"state": "ready" if suggestions else "empty", "suggestions": suggestions, "digest": digest,
                    "native": native, "mapped": sorted(mapped)}
        approved = [s["tag"] for s in suggestions if s["tag"] in selected]
        if approved != selected:
            return {"state": "invalid"}
        updated = append_tags(text, digest, approved)
        if not set(approved) <= analyze(updated.decode("utf-8-sig"))[0]:
            return {"state": "invalid"}
        with review_lock(policy, env):
            mappings.check(policy, env, rules)
            verify(policy, env, {**evidence, source: digest})
            atomic_bytes(policy.resolve(_path_input(source)), updated)
            try:
                verify(policy, env, {source: sha256(updated).hexdigest()})
            except (OSError, ValueError, VaultAccessError, KeyError, TypeError):
                return {"state": "uncertain"}
        return {"state": "saved", "tags": approved}
    except VaultAccessError as exc:
        return {"state": {"deadline_exceeded": "limit", "inventory_limit_exceeded": "limit", "index_stale": "stale", "source_changed": "changed"}.get(exc.code, "unavailable")}
    except (KeyError, TypeError, ValueError, OSError, AttributeError, sqlite3.Error):
        return {"state": "unavailable"}
