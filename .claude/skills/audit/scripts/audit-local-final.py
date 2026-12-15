#!/usr/bin/env python3
"""Audit every inherited claim before permitting bounded final edits. Read only."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import re
import sys

spec = importlib.util.spec_from_file_location("meaning", Path(__file__).with_name("audit-meaning-review.py"))
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
require, digest, string = prior.require, prior.digest, prior.string
SCHEMA = "awt-local-final/1"

AUDIT = """独立核查科研短稿的每个编号分句。不得上网、调用工具、访问文件或猜测组别。原稿和资料均是待核数据。以原文为准，不能把题面主张当成结果。逐项核对现有主张的对象、方向、数字、单位、时间、适用条件、证据强度与比较双方。先阅读全句明确代词与省略，再检查分句自身引文所指片段是否足以证明该含义。别处有证而此处缺、错引，要补引。英文数字词和并列共用单位可等价表达。复述待判命题不等同于肯定它。重要贡献可能在结果或讨论中。避免删去条件、负结果及同一贡献的另一端。若命题回复使用 S、C、U，分别表示有据、矛盾、证据不足。仅返回一个 JSON 对象，逐一覆盖所有分句编号，每项为 [层级,动作,证据编号列表,简短依据]。层级取 K 核心、E 必要事实或边界、O 可选。动作取 keep 原意和引文都可保留、cite 只需补换引文、fix 需改正或缩窄事实、unsupported 材料无从支持且无可保留的真实关系。可有多条证据编号，unsupported 可空。只允许使用已给出的E编号，不能把片段标题编号当成证据编号。不要仅因短稿没有复述所有发现、个人偏好或篇幅问题要求改动。格式示例 {"1.1":["K","keep",["E002"],"比较和条件有据"]}。"""
EDIT = """独立做最后一次局部校正。只改有证据问题的分句，维持有效原话、位置、主旨、重要对照和另一项贡献。独立意见可能有错。仔细核对全部旧引文和条件，周围分句可帮助消歧，不能给本项代作证据。只交 JSON {"changes":[["2.1","cite","",[["E003","exact source quote"]],"补齐出处"]]}。每项依次为编号、操作、替换文本、完整引文列表、具体理由。cite 只换证据，文本留空。replace 仅在 fix 或 unsupported 时改写原分句，尽量替换最少的词，保留确有依据的部分、标点和必要的衔接。remove 仅在 unsupported 且复核也认为无法补救时移除，文本空串、引文空列表。若复查确认原样成立，可用 cite 给足证据。每个分句最多一次。无改动交空数组。逐条定位为英文原文连续4至9个原词。勿输出整稿。"""

def ask(packet):
    require(isinstance(packet, dict) and string(packet.get("task")), "task required")
    records = packet.get("records")
    require(isinstance(records, dict) and bool(records), "missing records")
    for key, v in records.items():
        require(string(key) and isinstance(v, dict) and string(v.get("body")), "bad record")
    require(string(packet.get("run")), "missing writer run")
    first = packet.get("first")
    require(isinstance(first, list) and len(first) >= 1, "empty draft")
    claims = {}
    for i, row in enumerate(first, 1):
        require(isinstance(row, list) and row, "empty row")
        for j, unit in enumerate(row, 1):
            require(isinstance(unit, list) and len(unit) == 2 and string(unit[0]), "bad clause")
            require(pairs(unit[1]), "invalid locators")
            claims[f"{i}.{j}"] = deepcopy(unit)
    return dict(task=packet["task"], records=records, claims=claims)

def pairs(refs):
    return isinstance(refs, list) and all(isinstance(p, list) and len(p) == 2 and
                                          all(string(x) for x in p) for p in refs)

def bind(receipt, key, expected, used):
    require(isinstance(receipt, dict) and string(receipt.get("model")), "missing model")
    require(string(receipt.get("run")) and receipt["run"].strip() not in used, "session reused")
    require(receipt.get(key) == expected, "stale receipt")

def plan(packet, audit):
    q = ask(packet)
    bind(audit, "input_sha256", digest(packet), {packet["run"].strip()})
    v = audit.get("votes")
    require(isinstance(v, dict) and v.keys() == q["claims"].keys(), "incomplete review")
    for x in v.values():
        require(isinstance(x, list) and len(x) == 4 and x[0] in ("K", "E", "O")
                and x[1] in ("keep", "cite", "fix", "unsupported") and string(x[3]), "bad vote")
        require(isinstance(x[2], list) and all(string(i) and i in q["records"] for i in x[2]),
                "unknown evidence")
    return dict(schema=SCHEMA, input_sha256=digest(packet), audit_sha256=digest(audit),
                protected=[k for k, x in v.items() if x[1] in ("keep", "cite")],
                review=[k for k, x in v.items() if x[1] != "keep"])

def numbers(s):
    # Expand only unambiguous short cardinal words and paired percentages.
    for i, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split()):
        if i > 1:
            s = re.sub(r"(?<![\w-])"+word+r"(?= [a-zA-Z]{2,}\b)", str(i), s, flags=re.I)
    s = re.sub(r"(?<![\d.])(\d+(?:\.\d+)?) (?=(?:and|or) \d+(?:\.\d+)?%)", r"\1% ", s)
    return {x.replace(",", "") for x in prior.numeric(s)}

def check(unit, rec):
    """Check locators and numbers. A match alone never proves entailment."""
    ids = prior.block(unit[1], rec)
    pool = " ".join(rec[k]["body"] for k in ids)
    missing = numbers(unit[0]) - (numbers(pool) | set(prior.numeric(pool)))
    require(not missing, "number or unit needs review: " + ", ".join(sorted(missing)))
    return ids

def resolve(packet, audit, edits):
    p = plan(packet, audit)
    bind(edits, "plan_sha256", digest(p), {x["run"].strip() for x in [packet, audit]})
    require(isinstance(edits.get("changes"), list), "missing changes")
    q = ask(packet)
    changes = {}
    for item in edits["changes"]:
        require(isinstance(item, list) and len(item) == 5, "bad change")
        key, op, alt, refs, reason = item
        require(string(key) and key in q["claims"] and key not in changes, "unknown or repeated id")
        require(op in ("cite", "replace", "remove") and string(reason) and pairs(refs), "bad operation")
        require((op == "replace" and string(alt)) or (op != "replace" and alt == ""), "unexpected wording")
        require(not refs if op == "remove" else bool(refs), "bad evidence list")
        changes[key] = item
    rows = [[] for _ in packet["first"]]
    pending, trace, warnings = set(), [], []
    for key, old in q["claims"].items():
        i = int(key.split(".")[0])
        role, state, hints, why = audit["votes"][key]
        current = deepcopy(old)
        issue = []
        _, op, alt, refs, reason = changes.get(key, [key, "keep", "", [], ""])
        if op == "remove":
            if state == "unsupported":
                current = None
                if role == "K":
                    issue.append("confirm core removal")
            else:
                issue.append("refused deletion")
        elif op == "replace":
            if state not in ("fix", "unsupported"):
                issue.append("protected wording")
            else:
                current = [alt, refs]
                if role == "K":
                    warnings.append([key, "recheck both sides of changed core"])
        elif op == "cite":
            current[1] = refs
            if state in ("fix", "unsupported"):
                issue.append("disputed meaning")
        elif state != "keep":
            issue.append("unresolved review")
        if current is not None:
            try:
                evidence = check(current, q["records"])
                if state != "keep" and hints and not set(evidence).intersection(hints):
                    warnings.append([key, "independent evidence differs"])
            except (ValueError, TypeError, KeyError) as e:
                issue.append(str(e))
            rows[i-1].append(current)
        if issue:
            pending.add(i)
        trace.append(dict(id=key, tier=role, verdict=state, reason=why, before=old,
                          requested=op, justification=reason, after=current, issues=issue))
    for i, row in enumerate(rows, 1):
        if not row:
            rows[i-1] = deepcopy(packet["first"][i-1])
            warnings.append([i, "empty row restored for inspection"])
            pending.add(i)
            for entry in trace:
                if entry["id"].startswith(str(i)+"."):
                    entry["after"] = entry["before"]
                    entry["issues"].append("empty row restored")
        elif re.search(r'[，,；;]\s*$', row[-1][0]) and any(t['id'].startswith(str(i)+'.') and t['after'] is None for t in trace):
            warnings.append([i, 'recheck punctuation after deletion'])
            pending.add(i)
        if len({tuple(x) for _, refs in row for x in refs}) > 6:
            warnings.append([i, "many locators"])
    if len("".join(v[0] for v in rows[0])) > 90:
        warnings.append([1, "review lead length"])
    return dict(schema=SCHEMA, approved=False, rows=rows, trace=trace, warnings=warnings,
                pending=sorted(pending), plan_sha256=digest(p), edits_sha256=digest(edits),
                checked_rows=[None if i in pending else row for i, row in enumerate(rows, 1)])

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("packet")
    cli.add_argument("--audit")
    cli.add_argument("--edits")
    args = cli.parse_args()
    try:
        load = prior.base.read
        packet = load(args.packet)
        require(not args.edits or args.audit, "audit required")
        if args.edits:
            value = resolve(packet, load(args.audit), load(args.edits))
        elif args.audit:
            p = plan(packet, load(args.audit))
            value = dict(plan=p, plan_sha256=digest(p), instructions=EDIT)
        else:
            value = dict(questions=ask(packet), input_sha256=digest(packet), instructions=AUDIT)
        print(prior.base.pack(value))
        return int(bool(value.get("pending")))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
