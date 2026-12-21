"""Read a small tag vocabulary without interpreting arbitrary YAML or rewriting notes."""
from collections import defaultdict
import csv
import re
import unicodedata

from services.knowledge_text import prose

FIELD = re.compile(r"^\s*[*_]{0,2}tags?[*_]{0,2}\s*:[*_]{0,2}\s*(.*)$", re.I)
HASH = re.compile(r"(?<![\w/\\?=&])#([^\W\d][\w+./-]{0,79})(?![\w+/-])")
VALUE = re.compile(r"[\w.][\w./+ -]{0,79}")
MAX_TAGS = 256


def canonical(value):
    return unicodedata.normalize("NFC", value).casefold()


def values(raw):
    raw = raw.strip().strip("*").strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    if len(raw) > 4096:
        return
    for part in next(csv.reader([raw], skipinitialspace=True), []):
        part = part.strip().strip("'\"").strip()
        for item in (part.split() if part.startswith(("#", chr(96))) else [part]):
            name = item.strip(chr(96)).removeprefix("#").strip()
            if VALUE.fullmatch(name) and any(c.isalpha() for c in name):
                yield name


def vocabulary(text):
    """Return canonical key -> source spellings and formats, once per note."""
    result = defaultdict(set)

    def include(name, kind):
        key = canonical(name)
        if key not in result and len(result) >= MAX_TAGS:
            raise ValueError("Too many tags")
        if len(result[key]) < 16:
            result[key].add((name, kind))

    visible = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    if "<!--" in visible:
        raise ValueError("Unclosed comment")
    lines = visible.splitlines()
    if lines and lines[0].strip() == "---":
        pending = False
        for line in lines[1:]:
            if line.strip() in ("---", "..."):
                break
            if line.lstrip().startswith("#"):
                continue
            field = re.match(r"^tags?\s*:\s*(.*)$", line, re.I)
            if field:
                raw = field[1]
                pending = not raw
            elif pending and line.strip() and not re.match(r"^\S[^:]*:", line):
                raw = line.strip()
                pending = raw.startswith("- ")
                if pending:
                    raw = raw[2:]
            else:
                if line.strip() and not line.lstrip().startswith("#"):
                    pending = False
                continue
            # Only quoted hashes are values in YAML. Ignore trailing comments.
            raw = re.sub(r"(^|\s)#.*$", "", raw)
            for name in values(raw):
                include(name, "YAML")

    continuation = 0
    for number, line in prose(visible):
        original = lines[number - 1].strip()
        field = FIELD.fullmatch(original)
        is_field = field or (number == continuation and not original.startswith(("# ", "##")))
        if is_field:
            continuation = number + 1 if field and not field[1] else 0
            for name in values(field[1] if field else original):
                include(name, "Markdown field")
        # A mixed field can also end with a native hashtag after a plain label.
        for name in HASH.findall(line):
            include(name.rstrip("."), "Markdown field" if is_field else "Hashtag")
    return dict(result)
