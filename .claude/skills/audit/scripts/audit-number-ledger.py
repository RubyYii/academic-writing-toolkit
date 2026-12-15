#!/usr/bin/env python3
r"""Bind the numbers a manuscript reports to the artifacts they come from.

    python3 audit-number-ledger.py --base-dir <manuscript> --ledger <numbers.tsv> [--ledger <more.tsv> ...]
                                   [--ledger-files <numbers.tsv>=<files,...> ...] [--json] [--pairs] [--allow-empty]

The gap this closes. A manuscript already has one guard on its numbers: a
frequency table of numeric tokens taken before and after a prose pass, so an
edit that moves a number shows up. That answers "did this pass change a
number". It cannot answer either of the two questions that have actually gone
wrong:

  - is this the artifact's number? Hand-copied figures drift, and three
    hand-counted totals in one day were each wrong by one or two.
  - is the sentence carrying the scope the number is only true within? A ratio
    true of 15 cells was written as if it held for all of them, and a pooled
    share was quoted alone against the manuscript's own warning not to.

A row binds one reported number to one artifact:

    printed<TAB>in_artifact<TAB>scope<TAB>artifact<TAB>locator
    63.5<TAB>0.635<TAB>pooled<TAB>figures/fig.tex<TAB>explained variance 0.635

`printed` is the value as the prose prints it; `in_artifact` is the value as the
file writes it. They are two columns because on a real manuscript they differ:
the figure carries `0.635` and the text prints `63.5\%`. A version with one
column reported that as a broken binding. Converting silently would have been
worse — the conversion is recorded and shown, never inferred. `scope` is the
qualifier every sentence reporting the number must carry, or `-`. `locator` is
the verbatim string in the artifact, so the binding can be re-read.

  locator-not-in-artifact    the locator is not verbatim in the artifact
  value-not-in-locator       the locator does not itself carry in_artifact, so
                             the row looks bound and binds nothing
  printed-artifact-mismatch  printed and in_artifact are neither equal nor the
                             same value as a proportion and a percentage
  unit-mismatch              an optional literal unit is absent or differs
                             in a reporting sentence or the source locator
  number-not-in-manuscript   the printed value is no longer reported; the row
                             is stale
  artifact-missing           the artifact is not on disk
  scope-missing              a sentence reports the number without its scope
  unledgered-number          PROMPT: a number reported with no row. Years,
                             counts of sections and sample sizes all land here,
                             so this is a coverage list, not a finding.

An optional sixth column, `copies`, is how many prose sentences report the
number. Without it the only test was "does the value appear somewhere", so a
number printed in the abstract and the introduction could drift in one of them
and still pass on the other copy:

  copies-changed             the number of sentences reporting it is not the
                             count the ledger records

`scope` is matched literally, and that is its limit. A scope ending in a digit
must not continue into another digit (K=1 is not found inside K=10), and a
locator ending in a digit must not continue into another digit or a decimal
point (0.635 is not found inside 0.6357). On the real manuscript,
the first scope token tried flagged two sentences that carry the scope in
other words; a token those sentences actually contain passed both. Pick
a token the correct sentences actually contain, or the column produces noise
rather than a guard. A scope of `-` switches the check off for that row.

What this does NOT do: decide whether the artifact is the right one, or whether
a number is correctly derived from it. Nor does it see two numbers swap places
inside one sentence ("from 2.1 to 30.5" for "from 30.5 to 2.1"): every value
and every scope is still present. Only a reader catches that. It checks that the value printed in the
prose is the value written in a file, under the scope the ledger records.

Exit: 1 on a hard finding, 2 when no row was checked at all unless
--allow-empty, 0 otherwise.
"""
import argparse
import fnmatch
import json
import os
import re
import sys
from pathlib import Path

# Support direct execution, including python -I in a staged skill installation.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from awt_sentences import CJK, sentences as prose_sentences

COLUMNS = ["printed", "in_artifact", "scope", "artifact", "locator"]
OPTIONAL = ["copies", "unit"]
# Consume a whole token once. Searching independently for 2.07, for example,
# also matched -2.07. An adjacent dash in 24-36 is a separator, not a sign.
START = rf"(?:(?<![\w.])|(?<=[{CJK}]))"
SIGN = r"(?:[+−-][ \t]*)?"
GROUPED = r"\d{1,3}(?:(?:,|\{,\})\d{3})+(?:\.\d+)?"
PLAIN = r"(?:\d+(?:\.\d+)?|\.\d+)"
# A suffix changes the permitted end, never the value returned by group().
# Exact unit audit is separate and preserves case (e.g. mW and MW).
UNITS = frozenset(("ns μs µs us ms s min h Hz kHz MHz GHz fps nm μm µm um mm cm m km "
                   "μg µg ug mg g kg μL µL mL L B kB KB MB GB TB KiB MiB GiB TiB Mb Gb "
                   "kbps Mbps Gbps W kW mW MW mV V mA A Pa kPa MPa K eV m/s km/h % °C").split())
BOUNDARY = rf"(?:(?!\w|\.\d)|(?=[{CJK}]))"
UNIT = "|".join(map(re.escape, sorted(UNITS, key=lambda u: (-len(u), u))))
SUFFIX = re.compile(rf"[ \t\u00a0\u202f]*({UNIT}){BOUNDARY}(?![/·^²³])")
END = rf"(?:[eE][+−-]?\d+)?(?=(?:(?:{UNIT}){BOUNDARY}(?![/·^²³])|{BOUNDARY}))"
NUMBER = re.compile(START + SIGN + rf"(?:{GROUPED}|{PLAIN})" + END)
# In CSV, 20,340 is two fields unless quoted.
CSV_NUMBER = re.compile(START + rf'(?:(?<="){SIGN}{GROUPED}|{SIGN}{PLAIN})' + END)


def number_key(raw):
    """Keep printed precision and grouping. ASCII and mathematical minus are equivalent."""
    return re.sub(r"\s+", "", raw).replace("−", "-").replace("{,}", ",").lstrip("+")


def numeric_values(text, pattern=NUMBER):
    return {number_key(m.group()) for m in pattern.finditer(text)}


def carries_unit(text, pattern, key, unit, *, every=False):
    observed = []
    for token in pattern.finditer(text):
        if number_key(token.group()) == key:
            suffix = SUFFIX.match(text, token.end())
            observed.append(suffix and suffix[1] == unit)
    return bool(observed) and (all(observed) if every else any(observed))


def has_locator(text, locator, pattern, *, ignore_case=False):
    """A literal match must also respect numeric boundaries at either edge."""
    literal = re.compile(re.escape(locator), re.IGNORECASE if ignore_case else 0)
    if not locator or not literal.search(text):
        return False
    left = pattern.match(locator) is not None
    right = any(m.end() == len(locator) for m in pattern.finditer(locator))
    with_unit = any((m := SUFFIX.match(locator, token.end())) and m.end() == len(locator)
                    for token in pattern.finditer(locator))
    if not left and not right and not with_unit:
        return True
    starts, ends = set(), set()
    for token in pattern.finditer(text):
        if left:
            starts.add(token.start())
        if right:
            ends.add(token.end())
        if with_unit:
            suffix = SUFFIX.match(text, token.end())
            if suffix:
                ends.add(suffix.end())
    return any((not left or m.start() in starts) and (not (right or with_unit) or m.end() in ends)
               for m in literal.finditer(text))


def clean_tex(text):
    text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
    text = re.sub(r"\\(?:label|ref|eqref|cite|citep|citet|input|include)\*?\{[^}]*\}", " ", text)
    text = re.sub(r"\\(?:chapter|section|subsection|subsubsection|paragraph)\*?\{[^}]*\}", "\n\n", text)
    text = re.sub(r"\\(?:emph|textbf|textit|texttt|text)\{([^}]*)\}", r"\1", text)
    return text.replace("~", " ").replace("\\%", "%").replace("$", "").replace("{,}", ",")


def clean_markdown(text):
    # A percentage is literal here. Keep the text following it on the same line.
    text = re.sub(r"(?m)^ {0,3}#{1,6}(?:[ \t]+.*)?$", "\n\n", text)
    text = re.sub(r"(?m)^ {0,3}[-+*][ \t]+", "\n\n", text)
    text = re.sub(r"(?<!\w)(_{1,2})(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    return text.replace("\\%", "%").replace("$", "")


def norm(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def source_files(base):
    out = []
    for suffix in ("*.tex", "*.md"):
        out += [p for p in sorted(base.rglob(suffix))
                if not any(part.startswith(".") or part in {"node_modules", "build", "results", "audit"}
                           for part in p.relative_to(base).parts)]
    return out


def sentences(base):
    """[(file, sentence)] over the manuscript prose."""
    out = []
    for path in source_files(base):
        clean = clean_tex if path.suffix.lower() == ".tex" else clean_markdown
        text = clean(path.read_text(encoding="utf-8", errors="replace"))
        for sentence in prose_sentences(text):
            out.append((str(path.relative_to(base)), re.sub(r"\s+", " ", sentence)))
    return out


def governs(rel, globs):
    """Whether a prose file is one a ledger answers for: a path, a directory prefix, or a glob (* crosses /)."""
    rel = rel.replace("\\", "/")
    globs = (g.replace("\\", "/") for g in globs)
    return any(rel == g or rel.startswith(g.rstrip("/") + "/") or fnmatch.fnmatch(rel, g) for g in globs)


def read_ledger(path):
    rows = []
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines:
        return rows
    header = lines[0].split("\t")
    if header[:len(COLUMNS)] != COLUMNS or any(h not in OPTIONAL for h in header[len(COLUMNS):]):
        sys.exit(f"LEDGER_COLUMNS: expected {COLUMNS} (+ optional {OPTIONAL}), found {header}")
    for n, line in enumerate(lines[1:], 2):
        parts = line.split("\t")
        if len(parts) < len(COLUMNS):
            sys.exit(f"LEDGER_COLUMNS: line {n} has {len(parts)} columns, expected {len(COLUMNS)}")
        row = dict(zip(header, parts))
        row["line"] = n
        rows.append(row)
    return rows


def scope_rx(scope):
    value = norm(scope)
    return re.escape(value) + (r"(?!\d)" if value[-1:].isdigit() else "")


def paired(rows, reporting, key):
    """Only disambiguate a complete one-to-one set of exact, numeric scope phrases."""
    if len(rows) < 2 or len(reporting) != len(rows):
        return False
    choices = []
    for row in rows:
        scope = row["scope"].strip()
        if key not in numeric_values(scope) or row.get("copies", "").strip() not in ("", "-"):
            return False
        matched = [i for i, (_, s) in enumerate(reporting) if re.search(re.escape(scope) + (r"(?!\d)" if scope[-1:].isdigit() else ""), s)]
        if len(matched) != 1:
            return False
        choices.extend(matched)
    return len(set(choices)) == len(reporting)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-dir", default=".")
    ap.add_argument("--ledger", required=True, action="append",
                    help="a ledger; give it more than once (the text's numbers, a supplement's), and the rows are read together")
    ap.add_argument("--ledger-files", action="append", default=[], metavar="LEDGER=FILES",
                    help="the prose files a ledger answers for, comma-separated paths, directories or globs: its "
                         "numbers are looked for, counted and scope-checked there only. A ledger named in none reads "
                         "every file. Unledgered numbers are looked for everywhere")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pair-scopes", action="store_true",
                    help="pair distinct exact scope phrases only for identical bindings with a unique full match")
    ap.add_argument("--compact", action="store_true",
                    help="show coverage reminders by file in text mode, preserving all hard findings")
    ap.add_argument("--pairs", action="store_true", help="print number/locator pairs for reading")
    ap.add_argument("--allow-empty", action="store_true")
    anchors = ap.add_mutually_exclusive_group()
    anchors.add_argument("--freeze-anchors", metavar="NEW_JSON",
                         help="save local sentence anchors from a trusted version after a clean audit")
    anchors.add_argument("--check-anchors", metavar="JSON",
                         help="audit every numeric role in previously anchored sentences")
    ap.add_argument("--anchor-sha256", help="optional trusted digest for --check-anchors")
    a = ap.parse_args(argv)
    if a.anchor_sha256 is not None and (not a.check_anchors or not re.fullmatch("[0-9a-fA-F]{64}", a.anchor_sha256)):
        ap.error("--anchor-sha256 requires --check-anchors and a 64-character SHA-256")
    tracking = a.freeze_anchors is not None or a.check_anchors is not None
    if tracking:
        import awt_number_anchors as local
        selected, anchor_sources = {}, []
    base = Path(a.base_dir).expanduser().resolve()
    ledger_paths = [Path(x).expanduser().resolve() for x in a.ledger]
    ledger_path = ledger_paths[0]
    if not base.is_dir():
        sys.exit(f"BASE_MISSING: {base}")
    for lp in ledger_paths:
        if not lp.is_file():
            sys.exit(f"LEDGER_MISSING: {lp}")
    # 09-27: a supplement read beside the text put a second copy of the text's numbers in view, and every copies count
    # in the text's ledger read as changed. Each ledger answers for its own files.
    covers = {}
    for spec in a.ledger_files:
        name, _, files = spec.partition("=")
        lp = Path(name).expanduser().resolve()
        globs = [g.strip() for g in files.split(",") if g.strip()]
        if lp not in ledger_paths:
            sys.exit(f"LEDGER_FILES_UNKNOWN: {name} is not one of the --ledger files")
        if not globs:
            sys.exit(f"LEDGER_FILES_EMPTY: {name} names no files")
        covers[lp] = covers.get(lp, []) + globs

    prose = sentences(base)
    rows = []
    for lp in ledger_paths:
        for row in read_ledger(lp):
            row["_ledger"] = lp
            rows.append(row)
    # An artifact is where a number comes from, not where the prose reports it. A table file read as prose kept a
    # number "reported" after the sentence carrying it was cut, and put every cell on the coverage list.
    sources = {(base / r["artifact"]).resolve() for r in rows}
    # Each ledger's own artifacts are not its prose, and only its own: a table that the text's ledger draws numbers
    # from is prose that the supplement's ledger counts copies in (09-27: read together, the table vanished from the
    # supplement's count). With one ledger this is the rule it always was.
    own_sources = {lp: {(base / r["artifact"]).resolve() for r in rows if r["_ledger"] == lp} for lp in ledger_paths}
    every = prose
    # Only prose admits a spaced range such as "24 - 36". Keep the original
    # sentence intact for literal scope checks and the diagnostic excerpt.
    values = {s: numeric_values(re.sub(r"(?<=\d)\s+-\s+(?=\d)", "–", s)) for _, s in every}
    prose = [(f, s) for f, s in every if (base / f).resolve() not in sources]
    read = {f for f, _ in every}
    for lp, globs in covers.items():
        if not any(governs(f, globs) for f in read):
            # A declared scope that reads nothing would pass every row as absent-or-fine: fail instead.
            sys.exit(f"LEDGER_FILES_MATCH_NOTHING: {lp.name} answers for {', '.join(globs)}, and no prose file matches")
    findings, pairs = [], []
    ledgered_numbers = set()
    siblings = {}
    paired_rows = []
    if a.pair_scopes:
        for row in rows:
            binding = tuple(row.get(k, "") for k in ("_ledger", "artifact", "locator", "printed", "in_artifact", "unit"))
            siblings.setdefault(binding, []).append(row)
            row["_binding"] = binding

    for row in rows:
        where = f"{row['_ledger'].name}:{row['line']}"
        number = row["printed"].strip()
        in_artifact = row["in_artifact"].strip()
        scope = row["scope"].strip()
        key = number_key(number)
        ledgered_numbers.add(key)

        relation = None
        if number == in_artifact:
            relation = "identical"
        elif key == number_key(in_artifact):
            relation = "the same number with different typography"
        else:
            try:
                bare = key.replace(",", "")
                printed_value = float(bare)
                artifact_value = float(number_key(in_artifact).replace(",", ""))
                # The prose prints the artifact's value to fewer decimals. Only exact rounding to the printed
                # precision counts: 36.18 printed as 36.2 is a relation, printed as 36.1 is a finding.
                places = len(bare.split(".")[1]) if "." in bare else 0
                if printed_value < 0 < artifact_value or artifact_value < 0 < printed_value:
                    # Percentage and rounding tolerances must never reverse a sign.
                    raise ValueError("opposite signs")
                if printed_value == artifact_value:
                    relation = "the same value, written with thousands separators"
                elif artifact_value and abs(printed_value - artifact_value * 100) < 1e-6:
                    relation = "printed as a percentage of the artifact's proportion"
                elif printed_value and abs(artifact_value - printed_value * 100) < 1e-6:
                    relation = "printed as a proportion of the artifact's percentage"
                elif abs(round(artifact_value, places) - printed_value) < 1e-9:
                    relation = f"the artifact's value rounded to {places} decimal place(s)"
                elif abs(round(artifact_value * 100, places) - printed_value) < 1e-9:
                    relation = f"the artifact's proportion as a percentage rounded to {places} decimal place(s)"
            except ValueError:
                pass
        if relation is None:
            findings.append({"kind": "printed-artifact-mismatch", "location": where, "number": number,
                             "detail": f"the prose prints {number} and the artifact writes {in_artifact}; "
                                       "record them as equal, or as a proportion and its percentage, or look again"})

        artifact = base / row["artifact"]
        if not artifact.is_file():
            artifact = row["_ledger"].parent / row["artifact"]
        pattern = CSV_NUMBER if artifact.suffix.lower() == ".csv" else NUMBER
        unit = row.get("unit", "").strip()
        if unit == "-":
            unit = ""
        if unit and unit not in UNITS:
            ap.error(f"{where}: unsupported literal unit {unit!r}")
        # Preserve SI prefixes in both the artifact and the locator.
        typed_locator = any(SUFFIX.match(row["locator"], token.end())
                            for token in pattern.finditer(row["locator"]))
        # Never lowercase the artifact before tokenising it: Hz, GB and mW are case sensitive.
        def normalise(value):
            return re.sub(r"\s+", " ", value).strip()
        locator = normalise(row["locator"])
        if not artifact.is_file():
            # The two places looked, relative to the base when they are under it: a caller that ran this on a copy of
            # a repository (the writing loop copies only the files its config lists) can tell a file left out of the
            # copy from one that is gone.
            tried = []
            for p in (base / row["artifact"], row["_ledger"].parent / row["artifact"]):
                p = Path(os.path.normpath(str(p)))
                rel = p.relative_to(base).as_posix() if p == base or base in p.parents else str(p)
                if rel not in tried:
                    tried.append(rel)
            findings.append({"kind": "artifact-missing", "location": where, "number": number,
                             "artifact": row["artifact"], "tried": tried,
                             "detail": f"artifact not found: {row['artifact']}"})
        else:
            text = normalise(artifact.read_text(encoding="utf-8", errors="replace"))
            if not has_locator(text, locator, pattern, ignore_case=not (unit or typed_locator)):
                findings.append({"kind": "locator-not-in-artifact", "location": where, "number": number,
                                 "detail": f'"{row["locator"][:70]}" is not verbatim in {row["artifact"]}'})
        if number_key(normalise(in_artifact)) not in numeric_values(locator, pattern):
            findings.append({"kind": "value-not-in-locator", "location": where, "number": number,
                             "detail": f'the locator "{row["locator"][:60]}" does not carry {in_artifact}'})

        mine, skip = covers.get(row["_ledger"]), own_sources[row["_ledger"]]
        reporting = [(f, s) for f, s in every if key in values[s] and (base / f).resolve() not in skip
                     and (mine is None or governs(f, mine))]
        if tracking:
            anchor_sources.append((row["artifact"], artifact))
            for file, sentence in reporting:
                selected.setdefault((file, sentence), set()).add(where)
        if unit:
            if not carries_unit(locator, pattern, number_key(in_artifact), unit, every=True):
                findings.append({"kind": "unit-mismatch", "location": where, "number": number,
                                 "detail": f"expected {in_artifact} {unit} in the locator"})
            for f, s in reporting:
                prose_line = re.sub(r"(?<=\d)\s+-\s+(?=\d)", "–", s)
                if not carries_unit(prose_line, NUMBER, key, unit, every=True):
                    findings.append({"kind": "unit-mismatch", "location": f, "number": number,
                                     "detail": f"{where} expects {number} {unit}: {s[:90]}"})
        if not reporting:
            findings.append({"kind": "number-not-in-manuscript", "location": where, "number": number,
                             "detail": f"{number} is no longer reported anywhere in the manuscript"})
        if reporting and (row.get("copies") or "").strip() not in ("", "-"):
            want = int(row["copies"])
            if len(reporting) != want:
                findings.append({"kind": "copies-changed", "location": where, "number": number,
                                 "detail": f"{number} is reported in {len(reporting)} sentence(s), the ledger records "
                                           f"{want}: a copy was changed, added or cut"})
        if reporting and scope and scope != "-":
            linked = a.pair_scopes and paired(siblings[row["_binding"]], reporting, key)
            if linked:
                paired_rows.append(where)
            for f, s in reporting:
                if not linked and not re.search(scope_rx(scope), norm(s)):
                    findings.append({"kind": "scope-missing", "location": f, "number": number,
                                     "detail": f'reports {number} without "{scope}", which it is only true within: {s[:90]}'})
        pairs.append({"printed": number, "in_artifact": in_artifact, "relation": relation,
                      "scope": scope, "artifact": row["artifact"], "locator": row["locator"]})

    seen = set()
    for f, s in prose:
        for value in sorted(values[s]):
            if re.fullmatch(r"-?\d", value):  # Explicit ledger rows still check single digits.
                continue
            if value in ledgered_numbers or (f, value) in seen:
                continue
            seen.add((f, value))
            findings.append({"kind": "unledgered-number", "prompt": True, "location": f, "number": value,
                             "detail": f"reported with no ledger row: {s[:90]}"})

    grouped = {}
    for finding in findings:
        if finding["kind"] == "unledgered-number":
            grouped.setdefault(finding["location"], []).append(finding["number"])
    hard_kinds = {"unit-mismatch", "locator-not-in-artifact", "value-not-in-locator", "printed-artifact-mismatch",
                  "number-not-in-manuscript", "artifact-missing", "scope-missing", "copies-changed"}
    hard = [f for f in findings if f["kind"] in hard_kinds]
    nothing = not rows
    anchor_report = None
    if tracking:
        anchor_issues = []
        try:
            inputs = local.fingerprints(ledger_paths, covers, anchor_sources)
            index = local.contexts(every, selected, NUMBER, number_key)
            if a.freeze_anchors is not None:
                if hard or nothing:
                    raise ValueError("freeze requires a nonempty ledger and no blocking findings")
                anchor_report = local.freeze(a.freeze_anchors, inputs, index)
            else:
                anchor_report, anchor_issues = local.compare(a.check_anchors, inputs, index, a.anchor_sha256)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            anchor_report = {"mode": "blocked"}
            anchor_issues = [dict(kind="anchor-invalid", location=ledger_path.name,
                                  number="-", status="unverified", detail=str(exc))]
        anchor_report["changes"] = sum(f["status"] == "changed" for f in anchor_issues)
        anchor_report["unverified"] = sum(f["status"] == "unverified" for f in anchor_issues)
        findings.extend(anchor_issues)
        hard.extend(anchor_issues)
    payload = {
        "schema_version": 1,
        "base": str(base),
        "ledger": str(ledger_path),
        "ledgers": [str(p) for p in ledger_paths],
        "ledger_files": {p.name: g for p, g in covers.items()},
        "prose_sentences": len(prose),
        "ledger_rows": len(rows),
        "findings": findings,
        "paired_scope_rows": paired_rows,
        "coverage_groups": [{"file": path, "numbers": values} for path, values in grouped.items()],
        "hard_finding_count": len(hard),
        "unledgered_count": sum(1 for f in findings if f["kind"] == "unledgered-number"),
        "nothing_checked": nothing,
        "limits": {
            "derivation": "not decided here: whether the artifact is the right one, or whether the number is correctly derived from it. This checks that the printed value is a value written in a file, under the scope the ledger records.",
            "coverage": "unledgered-number ignores single digits, so counts written as words or as one digit are invisible to it",
            "scope": "matched literally: a sentence that carries the scope in other words is flagged, so the token has to be one the correct sentences contain",
        },
    }
    if tracking:
        payload["anchors"] = anchor_report
    if a.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        unledgered = payload["unledgered_count"]
        covered = len(rows) + unledgered
        print(f"number ledger: {len(rows)} row(s) against {len(prose)} sentence(s) under {base}")
        print(f"coverage: {len(rows)} of {covered} reported number(s) carry a row; "
              f"{unledgered} do not, and nothing here checks them")
        if paired_rows:
            print(f"paired scopes for {len(paired_rows)} rows with unique literal matches")
        if a.compact:
            for filename, numbers in grouped.items():
                print(f"  {filename} · {len(numbers)} unledgered numbers (review): {', '.join(numbers)}")
        if tracking:
            print("anchors:", json.dumps(anchor_report, ensure_ascii=False))
        for kind in ["anchor-invalid", "anchor-input-changed", "anchor-number-changed",
                     "anchor-context-unresolved", "anchor-context-added", "unit-mismatch", "locator-not-in-artifact", "value-not-in-locator", "printed-artifact-mismatch",
                     "number-not-in-manuscript", "artifact-missing", "scope-missing", "copies-changed",
                     "unledgered-number"]:
            if a.compact and kind == "unledgered-number":
                continue
            group = [f for f in findings if f["kind"] == kind]
            if not group:
                continue
            print(f"\n{kind}{' (prompt, not a finding)' if group[0].get('prompt') else ''} ({len(group)})")
            for f in (group[:40] if group[0].get("prompt") else group):
                print(f"  {f['location']}  [{f['number']}]\n    {f['detail']}")
            if group[0].get("prompt") and len(group) > 40:
                print(f"  … {len(group) - 40} more")
        if nothing:
            print("\nNOTHING CHECKED: no ledger row. This is not a pass.")
        print(f"\nNot decided here: {payload['limits']['derivation']}")
    if a.pairs:
        for p in pairs:
            print(f"\n[{p['printed']} printed · {p['in_artifact']} in the artifact · {p['relation']}]"
                  f"\n  scope:    {p['scope']}\n  artifact: {p['artifact']}\n  locator:  {p['locator']}")
    return 1 if hard else (2 if nothing and not a.allow_empty else 0)


if __name__ == "__main__":
    sys.exit(main())
