#!/usr/bin/env python3
"""Reconcile local evidence, a proposed decision and optional independent records. No network."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from awt_quantities import compare, occurs, percentage_conflict, subset_issues


def signature(data):
    doc = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(doc.encode("utf-8")).hexdigest()


def check(test, message):
    if not test:
        raise ValueError(message)


def nonempty(x):
    return isinstance(x, str) and bool(x.strip())


def unique_object(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)


def references(obj, name):
    ids = obj.get(name)
    check(isinstance(ids, list) and all(map(nonempty, ids)), f"{name}: expected a list of identifiers")
    check(len(set(ids)) == len(ids), f"{name}: duplicate identifier")
    return set(ids)


def index(document, name, expected=None):
    check(isinstance(document, dict), name + ": expected a JSON object")
    rows = document.get("items")
    check(isinstance(rows, list) and rows, name + ": empty items")
    check(all(isinstance(x, dict) and nonempty(x.get("id")) for x in rows), name + ": missing id")
    keyed = {x["id"]: x for x in rows}
    check(len(rows) == len(keyed), name + ": duplicate id")
    if expected is not None:
        check(keyed.keys() == expected.keys(), name + ": records missing or unexpected")
    return keyed


def sources(bundle):
    data = index(bundle, "bundle")
    issues = bundle.get("open_ledger_issues", [])
    check(isinstance(issues, list) and all(map(nonempty, issues)), "invalid open ledger findings")
    for k, q in data.items():
        check(nonempty(q.get("claim")), k + ": missing claim")
        evidence = q.get("records")
        check(isinstance(evidence, dict) and evidence and
              all(nonempty(a) and nonempty(b) for a, b in evidence.items()), k + ": invalid records")
        references(q, "cites")
        if "eligible" in q:
            check(references(q, "eligible") <= evidence.keys(), k + ": unknown eligible source")
        check(isinstance(q.get("quantities", []), list), k + ": invalid quantities")
        for field in ("reason", "caption"):
            if field in q:
                raise ValueError(k + ": keep answers out of the source bundle")
    return data


def decision(pro, con):
    return "X" if pro and con else "S" if pro else "R" if con else "U"


def validate_answer(row):
    for field in ("all", "cited"):
        check(row.get(field) in ("S", "R", "U", "X"), row["id"] + ": invalid " + field)
    pro, con = references(row, "pro"), references(row, "con")
    check(not pro & con, row["id"] + ": one evidence id has two roles; split into passage ids")
    return pro, con


def answers(document, bundle, name):
    data = index(document, name, sources(bundle))
    check(document.get("source_sha256") == signature(bundle), name + ": source hash mismatch")
    check(all(nonempty(document.get(x)) for x in ("reviewer", "run_id")), name + ": missing run metadata")
    for a in data.values():
        validate_answer(a)
        if name == "primary":
            check(nonempty(a.get("reason")) and nonempty(a.get("caption")), a["id"] + ": incomplete draft")
    return data


# These are prompts for a reader, never replacements for a semantic judgment.
MENTION = re.compile(
    r"(?:所引(?:用的)?|被引用的|(?<![未不无否])引用了|实际引用的)\s*"
    r"(?:记录\s*)?([A-Za-z][\w.:-]*?)" r"(?=[^a-zA-Z0-9_.:-]|$)", re.ASCII
)
OPPOSITE = re.compile(r"(?:直接|明确)(?:反驳|反证|反对|否定)(?:了)?(?:原|该|这项|此)?\s*(?:主张|结论|说法|[0-9])")
NEGATED = re.compile(r"(?:未|不|不能|无法|没有|不足以|无从|尚未|并非|并未|并不|难以)\s*$")


# Prompt on newly asserted causation or universal subgroup conclusions. These
# cues are not truth labels. Leave questions, denials and unresolved cases alone.
CAUSAL = re.compile(r"(?:是.{1,14}的(?:唯一)?原因|导致|造成|归因于|促成|"
                    r"\b(?:caused by|causes?|results? in|attributable to)\b)", re.I)
CAUTION = re.compile(r"未|无法|不足|难以|不能|不一定|可能|尚无|不明|否定|排除|是否|"
                     r"\b(?:not|cannot|may|could|unclear|insufficient|without)\b", re.I)
SUBGROUP = re.compile(r"(?:各|每个|所有|[二三四五六七八九十两\d]+个?)"
                      r"(?:预设)?(校区|中心|医院|分组|亚组|站点|机构|城市)[^。！？；;，,\n]{0,14}?(?:均|都|全部)")


def added_claims(text, supporting):
    for clause in re.split("[。！？；;!?]", text):
        if CAUTION.search(clause):
            continue
        if CAUSAL.search(clause) and not (CAUSAL.search(supporting) or "因果" in supporting):
            yield "check-added-causality", clause
        for m in SUBGROUP.finditer(clause):
            if m[1] not in supporting:
                yield "check-added-subgroups", m[0]


def inspect(q, a, other=None, review=None):
    flags = []

    def flag(code, detail):
        flags.append({"kind": code, "detail": detail})

    cites, inventory = set(q["cites"]), set(q["records"])
    eligible = set(q.get("eligible", inventory))
    if cites - inventory:
        flag("citation-not-archived", sorted(cites - inventory))
    for who, record in (("primary", a), ("independent", other)):
        if record is None:
            continue
        p, n = validate_answer(record)
        chosen = p | n
        if chosen - eligible:
            flag("evidence-outside-scope", [who, sorted(chosen - eligible)])
        if "active" in record:
            active = references(record, "active")
            if (active - inventory or chosen - active or
                    ("eligible" in q and active != eligible)):
                flag("source-assignment-mismatch", who)
        if decision(p, n) != record["all"]:
            flag("decision-vs-evidence", who)
        if decision(p & cites, n & cites) != record["cited"]:
            flag("decision-vs-citations", who)
    if other is not None:
        if (a["all"], a["cited"], *validate_answer(a)) != (
                other["all"], other["cited"], *validate_answer(other)):
            flag("reader-disagreement", "Reopen the underlying sources; do not vote.")
        if "active" in a and "active" in other and set(a["active"]) != set(other["active"]):
            flag("reader-assignment-disagreement", "Check version and section mapping.")
    if review is not None:
        for field in ("reason_ok", "caption_ok"):
            check(type(review.get(field)) is bool, q["id"] + ": incomplete review")
            if not review[field]:
                check(nonempty(review.get("why")), q["id"] + ": review issue needs an explanation")
                flag("review-" + field[:-3], review["why"])
        if "ambiguous" in review:
            check(type(review["ambiguous"]) is bool, "invalid ambiguity flag")
            if review["ambiguous"]:
                flag("ambiguous-source", review.get("note", "please review"))
    if a["all"] == "S":
        included = sorted(set(a["pro"]) & eligible)
        support = "\n".join(q["records"][k] for k in included)
        for issue, fragment in added_claims(a["caption"], support):
            flag(issue, fragment)
    for field in ("reason", "caption"):
        text = a[field]
        for code, snippet in subset_issues(text):
            flag(code, [field, snippet])
        for m in MENTION.finditer(text):
            if m[1] in inventory and m[1] not in cites and not NEGATED.search(text[:m.start()]):
                flag("check-citation-wording", [field, m[1]])
        if all(re.fullmatch("[A-Z]", k) for k in inventory):
            for ident in re.findall(r"(?<![A-Za-z0-9])([A-Z])(?=未提供|未给出|记录了|显示|指出|表明)", text):
                if ident not in inventory:
                    flag("check-unknown-reference", [field, ident])
    if a["all"] == "S" and any(not NEGATED.search(a["reason"][:m.start()]) for m in OPPOSITE.finditer(a["reason"])):
        flag("check-verdict-wording", "S with an explicit statement of refutation")
    if a["all"] == "S" and percentage_conflict(q["claim"], a["caption"]):
        flag("check-percentage-wording", "Single exact percent differs from the proposed wording.")
    for link in q.get("quantities", []):
        check(isinstance(link, dict) and all(nonempty(link.get(k)) for k in
              ("source", "original", "reported", "scope")), q["id"] + ": incomplete quantity binding")
        key, original, reported = link["source"], link["original"], link["reported"]
        if (key not in eligible or not occurs(original, q["records"][key])
                or not occurs(reported, a["caption"])):
            flag("quantity-not-linked", link)
            continue
        if link["scope"] not in q["records"][key] or link["scope"] not in a["caption"]:
            flag("quantity-scope-missing", link)
        issue = compare(original, reported)
        if issue:
            flag(issue, link)
    action = "hold" if flags else ("revise" if a["all"] != "S" or a["cited"] != "S" else "no-conflict-detected")
    return {"id": q["id"], "action": action, "issues": flags}


def reconcile(bundle, primary, independent=None, review=None):
    items = sources(bundle)
    draft = answers(primary, bundle, "primary")
    second, notes = {}, {}
    runs = {primary["run_id"]}
    if independent is not None:
        second = answers(independent, bundle, "independent")
        check(independent["run_id"] not in runs, "independent answer reuses run id")
        check(independent["reviewer"] != primary["reviewer"], "use a distinct independent reviewer")
        runs.add(independent["run_id"])
    if review is not None:
        notes = index(review, "review", items)
        check(review.get("primary_sha256") == signature(primary), "review no longer matches primary")
        check(nonempty(review.get("run_id")) and review["run_id"] not in runs,
              "use a fresh review run")
        check(nonempty(review.get("reviewer")) and review["reviewer"] != primary["reviewer"],
              "reviewer must differ from the writer")
    results = [inspect(q, draft[k], second.get(k), notes.get(k)) for k, q in items.items()]
    return {
        "open_ledger_issues": bundle.get("open_ledger_issues", []),
        "source_sha256": signature(bundle), "primary_sha256": signature(primary),
        "independent_checked": bool(second), "review_checked": bool(notes),
        "counts": dict(Counter(r["action"] for r in results)), "items": results,
        "limits": "Consistency only. No automatic approval, correction or verification of model identity."
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, help="frozen claim/source JSON")
    parser.add_argument("--primary")
    parser.add_argument("--independent")
    parser.add_argument("--review")
    parser.add_argument("--require-both", action="store_true", help="refuse partial checking")
    parser.add_argument("--fingerprint", action="store_true", help="print hashes only; no audit")
    args = parser.parse_args(argv)
    try:
        bundle = load(args.bundle)
        items = sources(bundle)
        if args.fingerprint:
            check(not (args.independent or args.review or args.require_both), "fingerprint cannot review")
            info = {"purpose": "fingerprint-only", "items": len(items), "source_sha256": signature(bundle)}
            if args.primary:
                first = load(args.primary)
                answers(first, bundle, "primary")
                info["primary_sha256"] = signature(first)
            print(json.dumps(info))
            return 0
        check(args.primary, "--primary required for an audit")
        check(not args.require_both or (args.independent and args.review), "both independent checks required")
        result = reconcile(bundle, load(args.primary),
                           load(args.independent) if args.independent else None,
                           load(args.review) if args.review else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["open_ledger_issues"]) or any(item["action"] != "no-conflict-detected" for item in result["items"]))
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "not-checked", "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
