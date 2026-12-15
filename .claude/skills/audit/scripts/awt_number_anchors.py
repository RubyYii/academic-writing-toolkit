"""Optional, file-local checks for numeric roles in a reviewed draft. No automatic edits."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import json
import re


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return sha256(raw).hexdigest()


def contexts(sentences, selected, pattern, number_key):
    """Index all sentences, even where the expected number has disappeared."""
    index = defaultdict(list)
    counters = Counter()
    for name, text in sentences:
        file = Path(name).as_posix()
        counters[file] += 1
        line = re.sub(r"(?<=\d)\s+-\s+(?=\d)", "–", text)
        parts, tokens, end = [], [], 0
        for token in pattern.finditer(line):
            parts.append(line[end:token.start()])
            tokens.append(number_key(token.group()))
            end = token.end()
        if not tokens:
            continue
        parts.append(line[end:])
        # Keep all intervening text, including units, signs on words, nouns and punctuation.
        key = (file, digest(parts))
        index[key].append(dict(file=file, shape=key[1], sentence=counters[file],
                               values=tokens, rows=sorted(selected.get((name, text), ())),
                               excerpt=text[:220]))
    return index


def freeze(path, inputs, index):
    records = []
    for matches in index.values():
        if not any(m["rows"] for m in matches):
            continue
        first = matches[0]
        if len(matches) != 1:
            raise ValueError(f"ambiguous baseline in {first['file']} near sentence {first['sentence']}")
        records.append(first)
    if not records:
        raise ValueError("no unambiguous ledger-covered sentences")
    data = dict(schema="awt-number-anchors-v1", inputs=inputs, records=records)
    doc = {"data": data, "digest": digest(data)}
    raw = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode()
    with Path(path).open("xb") as handle:
        handle.write(raw)
    return dict(mode="freeze", sentences=len(records), file_sha256=sha256(raw).hexdigest())


def compare(path, inputs, index, trusted_hash):
    raw = Path(path).read_bytes()
    receipt = sha256(raw).hexdigest()
    if trusted_hash and receipt != trusted_hash.lower():
        raise ValueError("anchor file does not match the trusted SHA-256")
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict) or not isinstance(obj.get("data"), dict):
        raise ValueError("invalid anchor file")
    data = obj["data"]
    if data.get("schema") != "awt-number-anchors-v1" or digest(data) != obj.get("digest"):
        raise ValueError("unknown format or damaged anchor file")
    records = data.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError("empty or invalid anchor list")
    info = dict(mode="check", sentences=len(records), file_sha256=receipt,
                externally_pinned=bool(trusted_hash), matched=0)
    issues = []
    if inputs != data.get("inputs"):
        issues.append(dict(kind="anchor-input-changed", status="unverified", number="-",
                           location=Path(path).name, detail="ledger, coverage settings or source bytes changed"))
        return info, issues
    visited = set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("file"), str) or not isinstance(
                record.get("shape"), str) or not isinstance(record.get("values"), list) or not record["values"]:
            raise ValueError("invalid anchor record")
        key = record["file"], record["shape"]
        if key in visited:
            raise ValueError("duplicate baseline location")
        visited.add(key)
        matches = index.get(key, [])
        prior = record["values"]
        where = f"{key[0]} (baseline sentence {record.get('sentence')})"
        if len(matches) != 1:
            issues.append(dict(kind="anchor-context-unresolved", status="unverified", location=where,
                               detail=f"{len(matches)} matches for the earlier wording. Review the passage.",
                               number=", ".join(prior), baseline=record, candidates=[m["sentence"] for m in matches]))
            continue
        current = matches[0]
        if len(prior) != len(current["values"]):
            raise ValueError("unexpected token count in anchor")
        if prior == current["values"]:
            info["matched"] += 1
            continue
        for pos, (was, now) in enumerate(zip(prior, current["values"]), 1):
            if was == now:
                continue
            issues.append(dict(kind="anchor-number-changed", status="changed",
                               location=f"{key[0]} (sentence {current['sentence']})", number=was,
                               detail=f"numeric position {pos}: {was} -> {now}. {current['excerpt']}",
                               position=pos, before=was, after=now, baseline=record, current=current))
    for key, group in index.items():
        if key in visited:
            continue
        for current in group:
            if current["rows"]:
                issues.append(dict(kind="anchor-context-added", status="unverified",
                                   location=f"{key[0]} (sentence {current['sentence']})",
                                   number=", ".join(current["values"]), current=current,
                                   detail="new or reworded use of a ledger value: " + current["excerpt"]))
    return info, issues


def fingerprints(ledgers, covers, artifacts):
    return dict(ledgers=[dict(name=f.name, sha256=sha256(f.read_bytes()).hexdigest(),
                              files=covers.get(f, [])) for f in ledgers],
                artifacts=[dict(name=name, sha256=sha256(path.read_bytes()).hexdigest() if path.is_file() else None)
                           for name, path in artifacts])
