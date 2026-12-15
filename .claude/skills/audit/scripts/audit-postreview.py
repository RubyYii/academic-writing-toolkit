#!/usr/bin/env python3
"""Post-draft only. Suggest a small, reversible set of changes. Never write the manuscript."""
import argparse
import collections
import difflib
import importlib.util
from pathlib import Path
import re
import sys

_spec = importlib.util.spec_from_file_location("relations", Path(__file__).with_name("audit-relations.py"))
rel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rel)
base = rel.base
digest, require, norm, string = base.digest, base.require, base.norm, base.string
SCHEMA = "awt-postreview/1"
INSTRUCTION = """只在下列许可栏中作必要修补，其余不交。优先把原稿遗漏且有证据的第二贡献或相反结果补在合适的正文栏。对照两端、前提及适用对象要在同一关系内读清，保住原有主干和正确数值。已有概括准确时，具体发现可以只补在结果或讨论。不要为了引用新证据重复定位，核对新增断言需要的定义、比较以及方向。仅返回有改动的完整栏，若没有足够把握可不改。"""
NUM = re.compile(r"(?<![A-Za-z0-9])(?:[−+-]?\d+(?:,\d{3})*(?:[.·]\d+)?%?)")
def numbers(text):
    return collections.Counter(m.group().replace("−", "-") for m in NUM.finditer(text))

def located(pairs, rec):
    require(isinstance(pairs, list), "expected list of locators")
    good, bad = [], []
    for p in pairs:
        require(isinstance(p, list) and len(p)==2 and all(map(string,p)), "invalid locator")
        i,q=p
        if i in rec and norm(q) in norm(rec[i]["body"]):
            good.append(i)
        else:
            bad.append(i)
    return list(dict.fromkeys(good)), bad

def make_plan(bundle):
    require(isinstance(bundle,dict), "bundle required")
    rec=base.visible(bundle.get("source"))
    w=bundle.get("writer")
    rv=bundle.get("review")
    readers=bundle.get("readers")
    require(isinstance(readers,list) and 1<=len(readers)<=2,"expect one or two readers")
    docs=[w, rv, *readers]
    key=digest(rec)
    for d in docs:
        base.bind(d,key)
    require(len({d["run"].strip() for d in docs})==len(docs),"reused session")
    rows=w.get("rows")
    require(isinstance(rows,list) and len(rows)>=2, "expected manuscript rows")
    require(rv.get("rows_sha256")==digest(rows),"review is stale")
    body=bundle.get("body_rows",list(range(1,len(rows)+1)))
    require(isinstance(body,list) and body and all(type(i)==int and 1<=i<=len(rows) for i in body)
            and len(set(body))==len(body),"body row selection")
    priority={}; tasks=[]; warnings=[]; valid=[]; grounded={}
    def offer(i,weight,kind,hint,ids):
        priority[i]=max(weight,priority.get(i,0))
        tasks.append(dict(row=i,weight=weight,kind=kind,hint=hint,ids=ids))
    for i,r in enumerate(rows,1):
        base.refs(r,rec)
        ids,bad=located(r["refs"],rec)
        valid.append(ids)
        if bad or not ids or len(r["refs"])>6:
            offer(i,110,"citation","核对原栏逐字引文、数量或空缺",bad)
    for n,reader in enumerate(readers,1):
        items=reader.get("items")
        require(isinstance(items,list) and len(items)<=4,"reader items required")
        for m,item in enumerate(items,1):
            require(isinstance(item,dict) and string(item.get("claim")) and isinstance(item.get("parts"),list)
                    and 2<=len(item["parts"])<=3,"invalid reader claim")
            tag=f"R{n}.{m}"
            for part in item["parts"]:
                require(isinstance(part,list) and len(part)==3 and all(map(string,part)),"invalid reader part")
                good,bad=located([part[1:]],rec)
                if good:grounded.setdefault(good[0],[]).append([tag,part[0]])
                if bad:warnings.append(["reader-quote",tag,bad])
    for typ in ["cores","issues"]:
        entries=rv.get(typ)
        require(isinstance(entries,list) and len(entries)<=4,"missing or overlong review")
        for x in entries:
            require(isinstance(x,dict) and type(x.get("row"))==int and 1<=x["row"]<=len(rows),"invalid review row")
            i=x["row"]; ids,bad=located(x.get("refs"),rec)
            if bad:warnings.append(["review-quote",i,bad])
            if typ=="cores":
                state=x.get("state")
                require(i in body and state in ("full","partial","absent","wrong") and string(x.get("claim")) and string(x.get("gap")),"invalid core")
                if state=="full":continue
                if bad or not ids:
                    warnings.append(["unverified-core",i,x["claim"]])
                    continue
                offer(i,{"wrong":109,"absent":96,"partial":90}[state],state,x["claim"]+" / "+x["gap"],ids)
            else:
                kind=x.get("kind")
                require(kind in ("unsupported","number","verdict","focus","citation") and string(x.get("why")),"bad issue")
                offer(i,{"unsupported":108,"number":107,"verdict":106,"citation":89,"focus":82}[kind],kind,x["why"],ids)
    # When neither reviewer nor the mechanical checks find an issue there is no rewrite.
    selected=sorted(priority,key=lambda i:(-priority[i],i))[:2]
    tasks.sort(key=lambda x:(-x["weight"],x["row"]))
    lines=[INSTRUCTION,"许可栏 "+("、".join(map(str,selected)) or "无，原样保留")]
    for x in tasks:
        if x["row"] not in selected:continue
        related=list(dict.fromkeys(t[0] for z in x["ids"]for t in grounded.get(z,[])))
        lines.append(f"{x['row']} {x['kind']} "+x["hint"][:88]+" "+" ".join(x["ids"][:6])+" 同段笔记 "+" ".join(related))
    return dict(schema=SCHEMA,bundle_sha256=digest(bundle),rows_sha256=digest(rows),selected=selected,
                deferred=sorted(set(priority)-set(selected)),tasks=tasks,warnings=warnings,
                cited=valid,reader_links=grounded,advisory="\n".join(lines))

def differences(old,new):
    return [dict(offset=i,end=j,before=old[i:j],after=new[k:l]) for tag,i,j,k,l in
            difflib.SequenceMatcher(None,old,new,autojunk=False).get_opcodes() if tag!="equal"]

def propose(bundle,receipt):
    return _propose(bundle,receipt,make_plan(bundle))

def _propose(bundle,receipt,p,*,soft_limit=False):
    require(isinstance(receipt,dict) and receipt.get("plan_sha256")==digest(p),"stale or different plan")
    require(string(receipt.get("run")) and receipt["run"].strip()not in
            {v["run"].strip()for v in [bundle["writer"],bundle["review"],*bundle["readers"]]},"independent editor required")
    edits=receipt.get("updates")
    require(isinstance(edits,list),"updates required")
    rec=base.visible(bundle["source"])
    old=bundle["writer"]["rows"]; result=list(old); seen=set()
    log=[]; flags=[]
    for update in edits:
        require(isinstance(update,dict) and type(update.get("row"))==int and
                1<=update["row"]<=len(old) and update["row"]not in seen,"ambiguous row")
        i=update["row"]; seen.add(i)
        row={k:v for k,v in update.items()if k!="row"}
        require(set(row)=={"text","refs","number"} and string(row["text"]) and isinstance(row["number"],list),"row fields")
        prior=old[i-1]
        if row==prior:continue
        ids,bad=located(row["refs"],rec)
        reasons=[]
        if i not in p["selected"]:reasons.append("outside-target")
        if bad or not ids or len(row["refs"])>6:reasons.append("unverified-citation")
        source=" ".join(rec[z]["body"]for z in ids)
        pair=row["number"]; prev=prior.get("number",[])
        if pair or prev:
            if not (len(pair)==2 and all(map(string,pair))and pair[0]==pair[1]and numbers(pair[0]) and
                    numbers(pair[0])<=numbers(row["text"]) and
                    any(numbers(pair[0])<=numbers(q)for z,q in row["refs"])):
                reasons.append("number-binding")
        before=numbers(prior["text"]); after=numbers(row["text"])
        added=set(after)-set(before)
        if not added<=set(numbers(source)):reasons.append("new-number-unlocated")
        corrective=any(x["row"]==i and x["kind"]in ("wrong","unsupported","number","verdict")for x in p["tasks"])
        if prev and not corrective and before-after:reasons.append("lost-result-value")
        if i in bundle.get("body_rows",range(1,len(old)+1)) and i==1 and len(row["text"])>max(90,len(prior["text"])):
            if soft_limit:
                flags.append([i,"compress-without-dropping-meaning",len(row["text"])-90])
            else:
                reasons.append("lead-length")
        risks=rel.relation_checks(prior["text"],row["text"])
        if risks:flags.append([i,"read-qualifier-in-context",risks])
        if set(p["cited"][i-1])-set(ids):flags.append([i,"recheck-replaced-source"])
        for task in p["tasks"]:
            if task["row"]==i and task["kind"]in ("absent","partial","wrong"):
                if not set(task["ids"])&set(ids):flags.append([i,"verify-alternate-source",task["ids"]])
        if not reasons:result[i-1]=row
        log.append(dict(row=i,held=reasons,changes=differences(prior["text"],row["text"]),
                        old_ids=p["cited"][i-1],new_ids=ids,proposal=row))
    return dict(schema=SCHEMA,plan_sha256=digest(p),receipt_sha256=digest(receipt),
                original_sha256=digest(old),rows=result,rows_sha256=digest(result),
                changes=log,unresolved=p["deferred"],warnings=p["warnings"]+flags,
                unedited_targets=[i for i in p["selected"]if old[i-1]==result[i-1]],
                approved=False,semantic_status="independent review required")

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("bundle");a.add_argument("--proposal")
    args=a.parse_args()
    try:
        data=base.read(args.bundle)
        if args.proposal:
            z=propose(data,base.read(args.proposal))
        else:
            plan=make_plan(data);z=dict(plan=plan,plan_sha256=digest(plan))
        print(base.pack(z))
        return int(bool(args.proposal and any(x["held"]for x in z["changes"])))
    except (KeyError,TypeError,ValueError,OSError)as exc:
        print(base.pack({"error":str(exc)}),file=sys.stderr)
        return 2
if __name__=="__main__":sys.exit(main())
