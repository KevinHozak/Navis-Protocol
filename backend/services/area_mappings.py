"""Reviewed Library mappings, private to a Vault and its current access scope."""
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
import json
import stat

from services import vault_index as index
from services.area_tags import PROFILES, eligible
from services.combat_completion import atomic_bytes
from services.discovery import concepts
from services.tag_metadata import vocabulary
from services.vault_access import VaultAccessError, _no_links
from services.wikilinks import review_lock, verify

MAX_STATE = 512 * 1024


def location(policy, env):
    directory = index._state_directory(policy, env["NAVIS_MCP_STATE_DIR"])
    return directory / ("area-mappings-" + index._fingerprint(policy) + ".json")


def valid(tags):
    return (isinstance(tags, list) and len(tags) <= len(PROFILES)
            and all(isinstance(t, str) and t in PROFILES for t in tags)
            and tags == sorted(set(tags)))


def load(policy, env):
    path = location(policy, env)
    try:
        _no_links(path)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_STATE or info.st_nlink > 1:
            raise ValueError
        with index._open_probe(path) as stream:
            data = stream.read(MAX_STATE + 1)
    except FileNotFoundError:
        return {}
    if len(data) != info.st_size:
        raise ValueError
    rules = json.loads(data)
    if not isinstance(rules, dict) or not all(valid(tags) for tags in rules.values()):
        raise ValueError
    return rules


def mapped(keys, rules):
    return {tag for key in keys for tag in rules.get(key, ())}


def check(policy, env, rules):
    verify(policy, env, {})
    if load(policy, env) != rules:
        raise VaultAccessError("source_changed")


def suggest(key):
    words = set(concepts(key.replace("-", " ").replace("_", " ")))
    return sorted(tag for tag, groups in PROFILES.items()
                  if key == tag[6:] or any(group & words for group in groups))


def review(policy, env, rules, body, deadline, *, target=None):
    roots = tuple(p for p in policy.allowed if p[0].casefold() == "library")
    if not roots:
        raise VaultAccessError("not_found")
    scoped = replace(policy, allowed=roots)
    docs = {}
    files, coverage = index._inventory(scoped, deadline, capture=docs)
    if coverage["missing_roots"]:
        raise VaultAccessError("source_changed")
    revision = sha256(json.dumps([index._fingerprint(policy), rules], sort_keys=True).encode())
    counts, native_counts = Counter(), Counter()
    aliases, formats, overlaps = defaultdict(set), defaultdict(set), defaultdict(Counter)
    paths, origins = [], {}
    samples = defaultdict(list)
    skipped = tagged = covered = 0
    for path in sorted(docs):
        index._check(deadline)
        if not eligible(path):
            skipped += 1
            continue
        text, digest = docs[path]
        revision.update(json.dumps([path, digest]).encode())
        try:
            keys = vocabulary(text)
        except ValueError:
            skipped += 1
            continue
        native = {"#" + k for k in keys if "#" + k in PROFILES}
        if target:
            via = mapped(keys, rules)
            if target in native or target in via:
                paths.append(path)
                origins[path] = ("Native + mapped" if target in native and target in via else
                                 "Native" if target in native else "Mapped")
            continue
        covered += bool(native or mapped(keys, rules))
        native_counts.update(native)
        tagged += bool(keys)
        active = keys.keys() & rules.keys()
        for key, variants in keys.items():
            if "#" + key in PROFILES:
                continue
            counts[key] += 1
            if len(samples[key]) < 3:
                samples[key].append(path)
            aliases[key].update(name for name, _ in variants)
            formats[key].update(kind for _, kind in variants)
            others = native | mapped(active - {key}, rules)
            overlaps[key][tuple(sorted(others))] += 1
        if len(counts) > 25000:
            raise VaultAccessError("inventory_limit_exceeded")
    if index._inventory(scoped, deadline) != (files, coverage):
        raise VaultAccessError("source_changed")
    check(policy, env, rules)
    if target:
        return {"state": "ready", "paths": paths, "origins": origins}
    token = revision.hexdigest()
    if body["action"] == "mapping-save":
        key, selected = body["key"], body["selected"]
        if not valid(selected) or key not in counts:
            return {"state": "invalid"}
        if token != body.get("revision"):
            return {"state": "changed"}
        updated = dict(rules)
        if selected:
            updated[key] = selected
        else:
            updated.pop(key, None)
        data = json.dumps(updated, sort_keys=True, ensure_ascii=False).encode()
        if len(data) > MAX_STATE:
            return {"state": "limit"}
        with review_lock(policy, env):
            index._check(deadline)
            check(policy, env, rules)
            if rules != updated:
                atomic_bytes(location(policy, env), data)
            try:
                check(policy, env, updated)
            except (ValueError, OSError, VaultAccessError):
                return {"state": "uncertain"}
        return {"state": "saved"}
    rows = []
    for key, count in counts.most_common():
        index._check(deadline)
        rows.append({"key": key, "aliases": sorted(aliases[key]), "formats": sorted(formats[key]),
                     "count": count, "examples": samples[key], "suggested": suggest(key), "approved": rules.get(key, []),
                     "overlaps": list(overlaps[key].items())})
    return {"state": "ready", "revision": token, "rows": rows, "native": dict(native_counts),
            "covered": covered, "scanned": len(docs) - skipped, "skipped": skipped, "tagged": tagged,
            "areas": sorted(PROFILES)}
