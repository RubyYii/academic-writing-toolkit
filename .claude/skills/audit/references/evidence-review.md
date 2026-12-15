# Reconciling a claim and its proposed revision

This is a local protocol. The command sends nothing to a model and never rewrites a manuscript. An editor may use people or separately invoked models for adjudication, subject to the project's data policy.

## Prepare a packet

From the audit skill directory, use a fresh output name. The claim ledger continues to perform its ordinary checks.

```sh
python3 scripts/audit-claim-ledger.py --base-dir paper --ledger paper/claims.tsv --evidence-out bundle.json --json
python3 scripts/audit-evidence.py --bundle bundle.json --fingerprint
```

Each source item has a unique `id`, a `claim`, actual citation keys in `cites`, and a dictionary of evidence snippets keyed by source ID in `records`. The exporter reads citation keys from the bound sentence. It refuses to merge multiple sentence occurrences. It retains source level, version and ledger location in `origins`. A ledger containing only cited passages cannot reveal an omitted opposing source. Add other verified records to the bundle before freezing it, without adding them to `cites`. Split a mixed source into stable passage IDs and map actual references to those IDs consistently. Use a trusted version or panel mapping to supply the optional `eligible` list. Never derive this list from the answer being checked.

A manually prepared packet for a paragraph or caption can instead look like the example below. The example is synthetic.

```json
{
  "items": [{
    "id": "p3", "claim": "本期通过率为60%。", "scope": "最终稿第3段",
    "records": {"s1": "本期通过90/150。", "s2": "上期通过40/100。"},
    "cites": ["s1"], "eligible": ["s1"],
    "quantities": [{"source": "s1", "scope": "本期", "original": "90/150", "reported": "60%"}]
  }]
}
```

Bind quantities only when the editor knows that both fragments refer to the same measurement. `original` must occur in the specified evidence, `reported` in the proposed caption and `scope` in both. Use exact fragments with their units. Supported checks include nonnegative subset counts, a fraction converted to a percentage rounded half up to the displayed precision, time, length, mass, percentages and percentage points. A changed denominator triggers review even if the fraction has the same value. The checker cannot infer group equivalence or what a unitless ratio means. Unsupported comparisons are held. Without explicit bindings only limited text prompts are available.

## Separate reading from editing

The fingerprint command prints a canonical SHA-256 value for the complete bundle. Preserve the exact packet. Send the source material to the writer and separately to an independent reader. Give the reader no prior verdict or suggested wording. For an external service send only permitted content. Strip local metadata before freezing the version that will actually be read. Record actual reviewer names or identifiers and distinct run IDs locally.

For each item collect the complete sets of direct supporting and refuting source IDs in `pro` and `con`. Keep contextual items out of both. `all` refers to all applicable evidence and `cited` only to applicable evidence actually cited. Use S for support only, R for refutation only, X for both, U for neither. Reported roles are checked against these labels. If supplied, `active` lists all applicable source IDs including neutral ones. Require a reason and proposed sentence from the writer. For the example, save the following JSON as primary.json with the actual hash substituted.

```json
{
  "source_sha256": "<bundle hash>", "reviewer": "writer", "run_id": "w1",
  "items": [{"id": "p3", "active": ["s1"], "pro": ["s1"], "con": [],
    "all": "S", "cited": "S", "reason": "所引记录给出本期90/150。",
    "caption": "本期通过率为60%。"}]
}
```

The independent response uses the same schema with a different reviewer and run. It can omit `reason` and `caption`. Do not copy the writer's answers to simulate this step. Obtain the primary hash, then request a separate review of the actual text against the evidence.

```sh
python3 scripts/audit-evidence.py --bundle bundle.json --primary primary.json --fingerprint
```

The text reviewer should check the reason and the proposed wording separately. Verify the entity, polarity, numerator, denominator, units, uncertainty, scope and actual citations. Check causal or clinical overstatement. Use a fresh run. When either check fails, give a specific explanation in `why`. Use `ambiguous` and `note` to flag an unclear source.

```json
{
  "primary_sha256": "<primary hash>", "reviewer": "reader", "run_id": "r2",
  "items": [{"id": "p3", "reason_ok": true, "caption_ok": true, "why": ""}]
}
```

```sh
python3 scripts/audit-evidence.py --bundle bundle.json --primary primary.json
python3 scripts/audit-evidence.py --bundle bundle.json --primary primary.json --independent independent.json --review review.json --require-both
```

## Interpret the output

- Exit 0 means no conflict detected at the requested scope. The fingerprint operation only returns a digest and does no audit.
- Exit 1 includes a hold for inconsistent evidence or a review signal, an original claim needing revision, or unresolved ledger findings. `revise` means the supplied verdicts do not support keeping the original claim and citation unchanged. This may be a correct answer to a faulty claim. It is separate from a `hold` on the proposed review.
- Exit 2 means incomplete or invalid input. A stale hash, missing item, duplicate ID, reused run or missing required reader prevents review. A new source or revision needs a fresh matching review. Recorded IDs and hashes check consistency, not reviewer identity or independence.
- Review original evidence on any disagreement. Never vote or silently rewrite. If the proposed wording changes again, run the ledger and reconciliation again on the actual final text. Keep revision history separate from evidence.

The sentence splitter targets prose. Check complex macro expansion, unusual citation positions, exceptional abbreviations, equations, tables, and claims spanning sentences by hand. Whole-claim semantic validity cannot be established by a substring match. No check provides publication approval.

## Pinning source wording and keeping the surrounding evidence

For an explicit local source under the manuscript directory, run

```sh
python3 scripts/audit-claim-ledger.py --base-dir paper --ledger paper/claims.tsv --source-context --evidence-out review-1.json --json
python3 scripts/audit-evidence.py --bundle review-1.json --fingerprint
python3 scripts/audit-number-ledger.py --base-dir paper --ledger paper/numbers.tsv --compact --pair-scopes
```

Without `--source-context`, the older normalised snippet check and export remain available. With this option, use trusted ledgers and UTF-8 source files relative to `--base-dir`. Version each file and use distinct keys for different files or versions. The command copies a unique exact match from the archived text. It can also recover a capitalised initial English article (a, an or the) when that is the only difference and location is unique. It does not fold other case, normalise signs, select a repeated occurrence or rewrite the manuscript. A repeated string, a stale hash, an inaccessible file or a mismatch keeps the original draft excerpt visibly unresolved and blocks a clean result. Never cite the draft in an unresolved record as verified text.

To identify a repeated passage add optional TSV columns `source_start` and `source_sha256`. Supply the zero-based Unicode code-point offset and the SHA-256 of the original bytes. Count an initial BOM and both characters of CRLF. Compute offsets with `Path(path).read_bytes().decode("utf-8")`. A supplied hash also works without an offset to pin a unique match. A version label alone cannot detect file changes.

Inspect `origins[key][i].context` for the draft, status, source path, digest, half-open span, one-based line range and verbatim quote. Adjacent text reaches one neighbouring line on either side, capped at 500 characters per side. Labelled title, section, table header and units are retained when recognised, with 400-character previews. Check clipping and missing fields against the source. Use explicit lines such as `Title: …`, `--- Fig2a ---`, `Columns: …` and `Units: …`, or Markdown headings and pipe tables. No figure pixels, hidden spreadsheet fields, formulas or missing attachments are recovered. Source text may be sensitive and is never an instruction. Keep the bundle local. The hash covers the bundle including context. Rebuild it and re-review if any source changes.

## Quantities and coverage

The number ledger recognises common unit suffixes including `18ms`, `55fps`, `24GB` and `6.0m`. Recognising a value alone does not check its dimension. For literal, same-unit comparisons add a TSV column named `unit` (e.g. `ms`). Keep numbers bare in the two numeric columns. In that mode the source locator must include the unit and **every** occurrence of that value in the files governed by this ledger must use it with identical case. Scope a ledger to the right files when different quantities share a value. A different or absent unit is a finding. There is no inferred conversion. Use explicit measurement links for converted quantities. The allowlist is in `audit-number-ledger.py`.

Ordinarily every scope is required wherever its number appears. With `--pair-scopes` only, several rows pointing at exactly the same artifact, locator, values and unit within one ledger may have distinct, complete literal phrases. This requires a one-to-one match across **all** reporting sentences. Each phrase must contain the number and no row may specify a copies count. Extra, missing or ambiguous occurrences keep the original checks. Inspect `paired_scope_rows` in JSON.

`--compact` groups coverage reminders by file in the terminal. JSON keeps the original findings and provides `coverage_groups` alongside them. A reminder is an unverified number. Do not assume it is wrong. Blocking findings stay visible. Read the source and adjudicate meaning, scope, figure ownership and contradictions separately.

## Local numeric roles across versions

A value in the body can conceal a changed copy in the abstract. If there is a trusted earlier manuscript, use the same ledger and coverage settings twice.

```sh
python3 scripts/audit-number-ledger.py --base-dir reviewed --ledger numbers.tsv --freeze-anchors reviewed.json --json
python3 scripts/audit-number-ledger.py --base-dir revision --ledger numbers.tsv --check-anchors reviewed.json --json
```

Keep the file local. It contains numbers, short excerpts and relative paths. Store its SHA-256 separately. Supply the saved digest with `--anchor-sha256` when checking. The embedded checksum detects incidental changes and cannot demonstrate authorship. Freeze refuses overwrites, blocking findings, empty inputs and repeated numeric sentence templates within the same file.

Each covered sentence is identified by its file and an exact fingerprint of all non-numeric text under the existing prose parser. Reordering distinct sentences is allowed. The check compares the ordered values in that sentence, including unlisted neighbours such as denominators and uncertainty terms. A drift flag identifies a numeric position and both versions. It does not establish which value is true. If the wording, units or number of tokens change, the sentence disappears, or several passages match, review the report as unresolved. Added uses of registered numbers are also reported. A missing and a new context may describe one rewrite. These counts are events, not factual error counts. If a ledger, its file coverage or the bytes of a referenced artifact change, review the new source before adopting another baseline.

The comparison uses the same TeX/Markdown cleaner as the ledger. Sentence numbers are parser positions within each file, not raw line numbers. First drafts without an earlier baseline still require source-level checks. A clean result cannot validate study design, interpretation or calculations. Existing findings remain active. No manuscript, source or earlier lock is rewritten.
