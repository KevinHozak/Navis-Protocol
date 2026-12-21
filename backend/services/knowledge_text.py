"""Offset-preserving Markdown views for derived matching. Never use for source reads."""
import re

LINK = re.compile(r"(?<!!)\[\[([^\]\r\n|#]+)(?:#[^\]|\r\n]*)?(?:\|[^\]\r\n]*)?\]\]")
FENCE = re.compile(r"^(\x60{3,}|~{3,})")
CODE = re.compile(r"\x60+[^\x60]*\x60+")
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
HEADING = re.compile(r"^#{1,6}\s")
TEMPLATE = re.compile(
    r"^(?:findings \(reviewed\)|uncertainty and disagreements|practical application|"
    r"\*[\w-]+ from PDF on [^*\n]{1,80}\*|"
    r"selected source references|key takeaways|daily (?:journal|reflection)|"
    r"enter (?:your )?(?:answer|text|notes?) here|write (?:your )?(?:answer|notes?) here|"
    r"no (?:data|entries|items) (?:available|found))[\s.:…]*$", re.I)
FIELD = re.compile(
    r"^(?:[-*]\s+)?[*_]{0,2}(?:tags?|source(?: file| url)?|filename|file path|"
    r"generated(?: by| on| at)?|last (?:updated|modified)|created(?: at)?|"
    r"updated(?: at)?|imported(?: from)?|checksum|sha-?256|document id|"
    r"word count|page count|permalink|url)[*_]{0,2}\s*:[*_]{0,2}\s*", re.I)
LABEL = re.compile(r"^(?:[-*]\s+)?[*_]{0,2}(?:summary|description|author|title|"
                   r"question|answer|findings|notes?|date|category|topics?)[*_]{0,2}\s*:[*_]{0,2}\s*", re.I)
# Keep Markdown link labels and visible filename stems. A standalone term such
# as PDF, JSON or HTTP is different from a suffix or part of a destination.
NOISE = re.compile(
    r"(?<=\])\((?:[^()\n]|\([^()\n]*\))*\)"
    r"|!?\[\[[^\]\n]*\]\]"
    r"|(?:https?://|ftp://|file://|www\.)[^\s<>]+"
    r"|(?<![\w.-])(?:[\w-]+\.)+(?:com|org|net|edu|gov|io|dev|co\.uk)\b(?:[/?#][^\s<>]*)?"
    r"|\.(?:pdf|docx?|xlsx?|pptx?|epub|mobi|txt|md|csv|json|ya?ml|html?|xml|"
    r"png|jpe?g|webp|gif|svg|mp[34]|zip|py|tsx?|jsx?)\b"
    r"|(?<![\w/\\])#area/[\w-]+"
    r"|\{\{[^{}\n]*\}\}|<%[^%\n]*%>|\b[a-f0-9]{32,128}\b", re.I)


def blank(match):
    return " " * len(match[0])


def prose(text):
    """Yield Markdown outside front matter and code, retaining source columns."""
    lines = text.splitlines()
    metadata = bool(lines and lines[0].strip() == "---")
    fence = None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if metadata:
            if number > 1 and stripped in ("---", "..."):
                metadata = False
            continue
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = None
            continue
        marker = FENCE.match(stripped)
        if marker:
            fence = marker[1]
        elif not line.startswith(("    ", "\t")):
            yield number, CODE.sub(blank, line) if "\x60" in line else line
    if metadata or fence:
        raise ValueError("Unclosed Markdown block")


def matching_lines(text, *, trends=False):
    """Yield line number, structural prose for links, and masked scoring text."""
    references = False
    continuation = 0
    seen = set()
    comment = False
    for number, line in prose(text):
        if comment or "<!--" in line:
            if comment:
                end = line.find("-->")
                if end == -1:
                    continue
                line = " " * (end + 3) + line[end + 3:]
                comment = False
            if "<!--" in line:
                comment = line.rfind("<!--") > line.rfind("-->")
                line = COMMENT.sub(blank, line)
        stripped = line.strip()
        if not stripped:
            continue
        heading = HEADING.match(stripped)
        title = stripped[heading.end():].strip() if heading else stripped
        if heading:
            references = title.casefold() == "selected source references"
        field = FIELD.match(stripped)
        if references or (heading and trends) or TEMPLATE.fullmatch(title) or field or (number == continuation and not heading):
            if field and not stripped[field.end():] and "tag" in stripped.casefold():
                continuation = number + 1
            yield number, line, ""
            continue
        label = LABEL.match(stripped)
        scoring = line
        if label:
            end = len(line) - len(line.lstrip())
            end += label.end()
            scoring = " " * end + line[end:]
        if any(c in scoring for c in ".:/[{#<") or len(scoring) >= 32:
            scoring = NOISE.sub(blank, scoring)
        # A repeated prompt or footer must not outweigh a short passage.
        key = scoring.strip().casefold()
        if key in seen:
            scoring = ""
        elif key:
            seen.add(key)
        yield number, line, scoring
    if comment:
        raise ValueError("Unclosed comment")
