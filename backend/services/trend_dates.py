"""Conservative date evidence for Library trends. Never infer dates from note prose."""
from datetime import date, datetime
import re

from services.knowledge_text import prose

FIELDS = {
    "created": ("created", "created at", "created on", "date created", "creation date", "created date"),
    "acquired": ("acquired", "acquired at", "acquired on", "date acquired", "acquisition date",
                 "acquired date", "purchased", "purchase date", "date added", "added"),
    "published": ("published", "published on", "published at", "publication date", "date published",
                  "published date", "publication year", "published year"),
    "converted": ("converted", "conversion date", "transmuted"),
}
KEYS = {label: basis for basis, labels in FIELDS.items() for label in labels}
FIELD = re.compile(r"^(?:- )?[*_]{0,2}([a-zA-Z _-]{3,32}?)[*_]{0,2}:\s*[*_]{0,2}\s*(.*)$")
FOOTER = re.compile(r"^\*Transmuted from [^*\r\n]{1,80} on (\d{4}-\d\d-\d\d)\.?\*$", re.I)
ISO = re.compile(r"\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?")
SLASH = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})(?: (\d{1,2}):(\d\d)(?::(\d\d))?)?")
MONTHS = "january february march april may june july august september october november december".split()


def parse(raw, tz):
    value = raw.split(" #", 1)[0].strip().strip("'\"\x60*").strip()
    try:
        if ISO.fullmatch(value):
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo:
                stamp = stamp.astimezone(tz)
            return {"date": stamp.date().isoformat()}
        if re.fullmatch(r"\d{4}(?:-\d\d)?", value):
            date.fromisoformat(value + ("-01-01" if len(value) == 4 else "-01"))
            return {"date": value}
        slash = SLASH.fullmatch(value)
        if slash:
            a, b, year, h, m, s = (int(part or 0) for part in slash.groups())
            dates = {}
            for order, month, day in (("mdy", a, b), ("dmy", b, a)):
                try:
                    dates[order] = datetime(year, month, day, h, m, s).date().isoformat()
                except ValueError:
                    continue
            if len(set(dates.values())) == 1:
                return {"date": next(iter(dates.values()))}
            return dates
        parts = value.lower().replace(",", " ").split()
        if len(parts) == 3 and re.fullmatch(r"\d{4}", parts[2]):
            name, day = (parts[1], parts[0]) if parts[0].isdigit() else parts[:2]
            month = next(i for i, word in enumerate(MONTHS, 1) if name in (word, word[:3]))
            return {"date": date(int(parts[2]), month, int(day)).isoformat()}
    except (ValueError, OverflowError, StopIteration):
        pass
    return {}


def library_dates(text, tz):
    """Only recognized, line-addressable metadata. Exclude code and hidden comments."""
    result = {}
    raw = text.splitlines()
    metadata = bool(raw and raw[0].strip() == "---")
    pending = None
    hidden = False
    # Preserve original backtick-wrapped field values on prose lines.
    visible = {n for n, line in prose(text) if line.strip()}
    for n, line in enumerate(raw, 1):
        if metadata and n > 1 and line.strip() in ("---", "..."):
            metadata = False
            pending = None
            continue
        if hidden or "<!--" in line:
            hidden = "-->" not in line or line.rfind("<!--") > line.rfind("-->")
            pending = None
            continue
        if not metadata and n not in visible:
            pending = None
            continue
        footer = FOOTER.fullmatch(line.strip())
        field = FIELD.fullmatch(line)
        if footer:
            key, value = "transmuted", footer[1]
        elif field:
            key = " ".join(re.split(r"[ _-]+", field[1].lower().strip()))
            value = field[2].strip()
        elif pending and re.match(r"^\s*['\x60\"]?(?:\d|[A-Za-z]{3,9} \d)", line):
            key, value = pending, line.strip()
        else:
            pending = None
            continue
        pending = None
        if key not in KEYS:
            continue
        if not value:
            pending = key
            continue
        rows = result.setdefault(KEYS[key], [])
        if len(rows) < 8:
            rows.append({"field": key, "line": n, **parse(value, tz)})
        elif len(rows) == 8:
            rows.append({"field": "additional fields", "line": n})
    return result
