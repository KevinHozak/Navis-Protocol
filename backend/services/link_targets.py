"""Resolve wikilinks against visible Markdown names only. Never probe a target path."""
from collections import defaultdict
from pathlib import Path
import re
from urllib.parse import unquote

from services.knowledge_text import matching_lines
from services.vault_access import VaultAccessError, _parts, _path_input

ATTACHMENT = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|png|jpe?g|gif|webp|svg|mp[34]|wav|zip|txt|canvas|epub|csv|mov|m4a|html?)$", re.I)
ENCODED_SEPARATOR = re.compile(r"%(?:2f|5c)", re.I)


def destination(path):
    """Encode only reserved characters, once. Keep the usual readable paths."""
    name = path[:-3]
    if ATTACHMENT.search(name) or name.lower().endswith(".md"):
        name = path
    return re.sub(r"[%#\[\]\x60^]", lambda m: f"%{ord(m[0]):02X}", name)


def form(raw):
    path, anchor, _ = raw.partition("#")
    if anchor:
        yield "anchor"
    if re.search(r"%[0-9a-f]{2}", raw, re.I):
        yield "encoded"
    if "/" in path.replace("\\", "/") and not re.match(r"^(journal|library)[/\\]", path, re.I):
        yield "relative"


class Catalog:
    def __init__(self, files):
        self.paths = defaultdict(list)
        self.titles = defaultdict(list)
        for path in files:
            if path.split("/", 1)[0].casefold() not in ("library", "journal") or not path.lower().endswith(".md"):
                continue
            self.paths[path.casefold()].append(path)
            self.titles[Path(path).stem.casefold()].append(path)

    def unique(self, path):
        return self.paths.get(path.casefold()) == [path]

    def resolve(self, source, raw):
        if len(raw) > 4096 or any(ord(c) < 32 for c in raw):
            return "unsupported", None
        name, _, anchor = raw.partition("#")
        if not name and anchor:
            return "resolved", source
        if not name or ENCODED_SEPARATOR.search(name):
            return "unsupported", None
        if re.search(r"(?i)(?:^|[/\\])(?=[^/\\]*%2e)(?:%2e|\.){1,2}(?:[/\\]|$)", name):
            return "unsupported", None
        try:
            name = unquote(name, errors="strict").replace("\\", "/")
        except UnicodeError:
            return "unsupported", None
        parts = name.split("/")
        if name.startswith("/") or ":" in name:
            return "unsupported", None
        absolute = parts[0].casefold() in ("library", "journal") and len(parts) > 1
        short = len(parts) == 1
        if not absolute and not short:
            base = source.split("/")[:-1]
            if parts[0] == ".":
                parts = parts[1:]
            while parts and parts[0] == "..":
                if len(base) <= 1:
                    return "unsupported", None
                base.pop()
                parts = parts[1:]
            if not parts:
                return "unsupported", None
            parts = base + parts
        try:
            _parts(_path_input("/".join(parts)))
        except VaultAccessError:
            return "unsupported", None
        if ATTACHMENT.search(parts[-1]):
            return "attachment", None
        if parts[-1].lower().endswith(".md"):
            parts[-1] = parts[-1][:-3]
        if short:
            matches = self.titles.get(parts[-1].casefold(), ())
        else:
            matches = self.paths.get("/".join(parts).casefold() + ".md", ())
        if len(matches) > 1:
            return "ambiguous", None
        return ("resolved", matches[0]) if matches else ("unresolved", None)


def anchor_line(text, raw):
    """Only unique Markdown headings and block IDs can be highlighted."""
    anchor = unquote(raw.partition("#")[2]).strip().casefold()
    hits = []
    for number, line, _ in matching_lines(text):
        heading = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line.strip())
        if anchor.startswith("^"):
            if line.rstrip().casefold().endswith(" " + anchor) or line.strip().casefold() == anchor:
                hits.append(number)
        elif heading and heading[1].casefold() == anchor:
            hits.append(number)
    return hits[0] if len(hits) == 1 else None
