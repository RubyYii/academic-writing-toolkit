"""Shared prose boundaries on cleaned input. Does not attempt to interpret arbitrary TeX."""
import re

# This is also the set of script boundaries at which a numeric token can start/end.
CJK = r"\u3007\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U000323af"
EAST_ASIAN = re.compile("[" + CJK + "]")
CITE = re.compile(r"\\[a-zA-Z]*cite[a-zA-Z]*\*?(?:\s*\[[^\]]*\])*\s*\{([^}]*)\}")
# Scan once. Consume math and citation fragments before looking for terminal punctuation.
_TOKENS = re.compile(
    CITE.pattern
    + r"|\\\([^\n]*?\\\)|\\\[[^\n]*?\\\]|\$[^$\n]+\$"
    + r"|\n[ \t]*\n+|\\par\b|[。！？.!?]+[”’」』》】）\x22')\]]*"
)
_ABBR = re.compile(
    r"(?:\b(?:figs?|tabs?|eqs?|refs?|sec|dr|mr|ms|mrs|prof|vs|no|vol|pp|al|approx|e\.g|i\.e)"
    r"|(?:\b[A-Za-z]\.)+[A-Za-z])\.$", re.I
)
_TRAILING = re.compile(r"(?:[ \t]*" + CITE.pattern + r")+[ \t]*(?:[.。！？!?]+|(?=\n|$))")


def sentences(text):
    """Yield non-empty sentences. Retain postposed citation blocks with their sentence.

    Both '说明。 \\cite{k}.' and '说明\\cite{k}。' are used in older ledgers.
    A new sentence beginning with '\\cite{k} reports ...' stays on the right.
    """
    start = 0
    for match in _TOKENS.finditer(text):
        if match.start() < start:
            continue
        token = match.group()
        if token.startswith(("$", "\\")) and token != r"\par":
            continue
        edge = match.end()
        if token.startswith("\n") or token == r"\par":
            edge = match.start()
        elif token[0] in ".!?":
            if edge < len(text) and not text[edge].isspace() and not EAST_ASIAN.match(text, edge):
                continue
            if token == "." and _ABBR.search(text, max(start, edge - 24), edge):
                continue
        if edge == match.end():
            extra = _TRAILING.match(text, edge)
            if extra:
                edge = extra.end()
        chunk = text[start:edge].strip()
        if chunk:
            yield chunk
        start = match.start() if token == r"\par" else max(edge, match.end())
    last = text[start:].strip()
    if last:
        yield last
