"""Local, reversible evidence locations. Never treat a match as semantic support."""
from bisect import bisect_right
from hashlib import sha256
from pathlib import Path
import re

HEADER = re.compile(r"^(?:--- .+ ---|#{1,6} .+|(?:Section|Table|Figure|Sheet|Units?|Columns?|表头|单位|章节)[:： ].+)$")
TITLE = re.compile(r"^(?:Title: |标题[：:] *|# )\S")
SHEET = re.compile(r"^[A-Z]+[0-9]+=")
ARTICLE = re.compile(r"^(the|a|an) (?=\S)", re.ASCII)


def find_quote(text, draft, start=None):
    """Only a unique literal or sentence-initial English article may be copied."""
    if not draft.strip():
        return None, "empty"
    original = [draft]
    if ARTICLE.match(draft):
        original.append(draft[0].upper() + draft[1:])
    if start is not None:
        if not re.fullmatch(r"[0-9]{1,16}", start):
            return None, "invalid-start"
        at = int(start)
        if not text.startswith(tuple(original), at):
            return None, "position-mismatch"
    else:
        at = None
        for token in original:
            i = text.find(token)
            if i == -1:
                continue
            if at is not None or text.find(token, i + 1) >= 0:
                return None, "ambiguous"
            at = i
        if at is None:
            return None, "not-found"
    if text.startswith(draft, at):
        return at, "literal"
    if at and (text[at - 1].isalnum() or text[at - 1] == "_"):
        return None, "not-found"
    return at, "initial-article"


def describe(text, start, end):
    """Offsets count Unicode code points in the original UTF-8 stream including BOM and CRLF."""
    offsets = [0] + [m.end() for m in re.finditer(r"\r\n?|\n", text)]
    first = bisect_right(offsets, start) - 1
    last = bisect_right(offsets, end - 1) - 1
    offsets.append(len(text))

    def part(i):
        return text[offsets[i]:offsets[i+1]].rstrip("\r\n")
    def entry(i):
        line = part(i)
        return {"line": i + 1, "text": line[:400], "truncated": len(line) > 400}

    title = section = header = units = None
    for i in range(first + 1):
        line = part(i).lstrip("\ufeff").strip()
        if not title and i < 12 and TITLE.match(line):
            title = entry(i)
        if HEADER.match(line):
            if re.match(r"^(Units?|单位)[:： ]", line):
                units = entry(i)
            elif re.match(r"^(Columns?|表头)[:： ]", line):
                header = entry(i)
            else:
                section, header, units = entry(i), None, None
        elif "|" in line and not header and (SHEET.match(line) or line.startswith("|")
                                              or section and re.match(r"^(Table|--- )", section["text"])):
            header = entry(i)
    left = max(start - 500, offsets[max(first - 1, 0)])
    right = min(end + 500, offsets[min(last + 2, len(offsets) - 1)])
    return {"title": title, "section": section, "header": header, "units": units,
            "span": [start, end], "line_range": [first + 1, last + 1],
            "quote": text[start:end], "before": text[left:start], "after": text[end:right],
            "window_span": [left, right], "window_clipped": left > offsets[max(first - 1, 0)]
            or right < offsets[min(last + 2, len(offsets) - 1)]}


def locate(base, row, cache):
    """Only explicit local sources below the resolved manuscript root are eligible."""
    source = Path(row["source_file"])
    data = {"draft": row["snippet"], "status": "outside-root"}
    if source.is_absolute() or source.drive or source.root or ".." in source.parts:
        return data
    try:
        path = (base / source).resolve(strict=True)
        if base not in path.parents:
            return data
        if not path.is_file():
            return dict(data, status="unavailable")
        if path not in cache:
            raw = path.read_bytes()
            cache[path] = raw.decode("utf-8"), sha256(raw).hexdigest()
        text, digest = cache[path]
    except (OSError, UnicodeError, RuntimeError, ValueError):
        return dict(data, status="unavailable")
    data.update(file=path.relative_to(base).as_posix(), sha256=digest)
    expect = row.get("source_sha256")
    pos = row.get("source_start")
    if expect and expect.lower() != digest:
        return dict(data, status="stale-source")
    if pos and not expect:
        return dict(data, status="hash-required")
    at, status = find_quote(text, data["draft"], pos or None)
    data.update(status=status)
    if at is not None:
        data.update(describe(text, at, at + len(data["draft"])))
    return data
