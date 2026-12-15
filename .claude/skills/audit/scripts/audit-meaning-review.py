#!/usr/bin/env python3
"""Independent final evidence review. Preserve author control and report partial failures."""
import argparse
from decimal import Decimal, InvalidOperation
import importlib.util
from pathlib import Path
import re
import sys

spec=importlib.util.spec_from_file_location("r4",Path(__file__).with_name("audit-reader-repair.py"))
r4=importlib.util.module_from_spec(spec)
spec.loader.exec_module(r4)
base,prior=r4.base,r4.previous
require,string,digest=base.require,base.string,base.digest
SCHEMA="awt-meaning-review/1"
questions=r4.questions
BRIEF="""写后建议，不限制可改的位置。先修事实错误和编辑命题，再辨认决定论文主旨的独立贡献。问去掉该信息后读者会不会误解研究新增的知识、比较双方、结论方向或适用人群。重复支持同一结论的例子、额外数值与局部例外通常可以省略。若首句只写了一端，允许把原本分给结果或讨论的另一端放进主句，保持必要前提。核对每个新增含义的来源，尤其是范围、推断强度、单位、分母和相邻对照。有合适出处就补引，别只因某个从句缺证而舍弃整句。不要采用提示中未经原文核实的内容。"""
FINAL="""将证据落实到每个分句。修复漏引时首先补到确切原文。优先保留有根据的另一项核心贡献及限制。新增范围、条件、因果或比较关系分别核对。遇到一个无据分句，只去掉它或缩窄到可证范围，然后读通保留下来的文字。不能用别组、别时点或别口径里相同的数字充当证据。没有依据的计算改用直接原值。"""

def make_plan(b):
    p=r4.make_plan(b)
    items=[]
    for name,v in b["second"]["assessments"].items():
        tier=v.get("need")
        require(tier in {"central","essential","optional","reject"},"missing omission class")
        paths=p["reader_paths"][name]
        flags=p["reader_decisions"][name]
        if flags or v["kind"]=="reject" or tier=="reject":
            bucket="disputed"
        elif tier=="optional":
            bucket="optional"
        elif not paths:
            bucket="covered" if v["body"]=="full" else "inspect"
        elif tier=="central" and v["kind"]=="main":
            bucket="central"
        else:
            bucket="essential"
        items.append(dict(id=name,bucket=bucket,positions=paths,reason=v["why"],evidence=p["verified_refs"].get(name,[])))
    priority={"central":0,"essential":1}
    messages=[BRIEF]
    slots=set()
    for x in sorted(items,key=lambda z:priority.get(z["bucket"],3)):
        if x["bucket"] not in priority:continue
        slots.update(x["positions"])
        prefix="主旨" if x["bucket"]=="central" else "必要条件"
        messages.append(prefix+" "+x["id"]+" "+x["reason"][:80]+" "+" ".join(x["evidence"]))
    for x in p["tasks"]:
        if x.get("tag") or x["kind"] in ("absent","partial"):continue
        slots.add(x["row"])
        messages.append("复查 "+str(x["row"])+" "+x["hint"][:90])
    return dict(schema=SCHEMA,bundle_sha256=digest(b),items=items,recommended=sorted(slots),
                r4_positions=p["selected"],warnings=p["warnings"],advisory="\n".join(messages))

def rows_after(b,submission):
    plan=make_plan(b)
    require(submission.get("plan_sha256")==digest(plan),"stale plan")
    ids={str(x["run"]).strip()for x in [b["writer"],b["review"],b["second"],*b["readers"]]}
    require(string(submission.get("run"))and submission["run"].strip()not in ids,"editor reused")
    rows=list(b["writer"]["rows"])
    seen=set()
    require(isinstance(submission.get("updates"),list),"updates required")
    for change in submission["updates"]:
        require(isinstance(change,dict) and set(change)=={"text","refs","number","row"},"replacement format")
        n=change["row"]
        require(type(n)==int and 1<=n<=len(rows)and n not in seen,"ambiguous row")
        seen.add(n)
        row={key:v for key,v in change.items()if key!="row"}
        base.refs(row,b["source"]["records"])
        require(isinstance(row["number"],list),"missing number list")
        rows[n-1]=row
    return rows

def audit_input(b,submission):
    return dict(records=base.visible(b["source"]),original=b["writer"]["rows"],
                proposed=rows_after(b,submission),task=b.get("task",""))

# No evaluation of model-supplied expressions. Every operand must have an exact source.
def numeric(text):
    return set(prior.numbers(text))

def derived(c,loc):
    require(isinstance(c,list) and len(c)==4 and all(map(string,c)),"bad arithmetic")
    op,a,b,target=c
    require(a in numeric(loc) and (b in numeric(loc) or (op=="factor-growth" and b=="1")),"missing operands")
    require(op in ("difference","ratio","growth","percent","factor-growth"),"unknown operation")
    def num(s):
        require(re.fullmatch(r"[-+]?\d+(?:\.\d+)?%?",s) is not None,"bad operand")
        return Decimal(s.rstrip("%"))
    left,right=num(a),num(b)
    require(a.endswith("%")==b.endswith("%"),"different units")
    if op=="difference":
        value=left-right
        require(target.endswith("%")==a.endswith("%"),"difference unit")
    else:
        require(right!=0,"zero denominator")
        if op=="factor-growth":require(right==1,"factor base")
        value=left/right
        if op!="ratio":value=(value-int(op in ("growth","factor-growth")))*100
        require((op!="ratio")==target.endswith("%"),"ratio unit")
    require(num(target)==value,"not exact")
    return target

def block(pairs,records):
    require(isinstance(pairs,list) and 1<=len(pairs)<=6,"need evidence")
    ids,bad=prior.located(pairs,records)
    require(not bad and all(len(base.norm(q))>=4 or numeric(q)for _,q in pairs),"unlocated quote")
    return ids

def unit_check(u,rec):
    require(isinstance(u,list)and len(u)in (3,4),"bad assertion")
    snippet,kind,refs=u[:3]
    require(string(snippet) and kind in ("K","E","O","D","U","X"),"bad meaning")
    require(kind not in ("X","U"),"unsupported")
    ids=block(refs,rec)
    evidence=" ".join(rec[i]["body"]for i in ids)
    extra=numeric(snippet)-numeric(evidence)
    if kind=="D":
        require(len(u)==4,"need calculation")
        q=derived(u[3],evidence)
        require(q in numeric(snippet),"absent result")
        extra.discard(q)
    else:require(len(u)==3,"unexpected arithmetic")
    # Bind printed numbers, but exclude chemical and identifier digits handled in context.
    require(not extra,"new-number-unlocated")
    return ids

def assemble(items,number):
    refs=[]
    for u in items:
        for pair in u[2]:
            if pair not in refs:refs.append(pair)
    return dict(text="".join(u[0]for u in items),refs=refs,number=number)

def locate_unit(u,records):
    """Relocate a sufficiently long literal only when the matching source is unique."""
    require(isinstance(u,list) and len(u) in (3,4)and string(u[0]) and isinstance(u[2],list),"unit format")
    prior.located(u[2],records)
    pairs=[];moves=[]
    for code,quote in u[2]:
        needle=base.norm(quote)
        if len(needle)>=16 and (code not in records or needle not in base.norm(records[code]["body"])):
            choices=[k for k,r in records.items() if needle in base.norm(r["body"])]
            if len(choices)==1:
                moves.append([code,choices[0],quote]);code=choices[0]
        pairs.append([code,quote])
    return [u[0],u[1],pairs,*u[3:]],moves

def resolve(b,submission,receipt):
    p=make_plan(b)
    packet=audit_input(b,submission)
    require(isinstance(receipt,dict)and receipt.get("packet_sha256")==digest(packet),"stale final assessment")
    ids={str(x["run"]).strip()for x in [b["writer"],b["review"],b["second"],*b["readers"],submission]}
    require(string(receipt.get("run"))and receipt["run"].strip()not in ids and string(receipt.get("model")),"verifier identity")
    raw=receipt.get("rows");old=packet["original"];rec=packet["records"]
    require(isinstance(raw,list)and len(raw)==len(old),"one check per row")
    answers=[];audit=[];pending=[];warnings=[]
    for i,(orig,row) in enumerate(zip(old,raw),1):
        require(isinstance(row,dict) and isinstance(row.get("units"),list)and row["units"] and isinstance(row.get("number"),list),"empty review")
        units=[]
        for j,entry in enumerate(row["units"],1):
            u,moved=locate_unit(entry,rec)
            units.append(u)
            if moved:warnings.append([i,j,"check-relocated-evidence",moved])
        attempt=assemble(units,row["number"])
        failures=[];checks=[]
        for j,u in enumerate(units,1):
            t=dict(unit=j,statement=u[0],kind=u[1],new=u[0].strip("，。； ")not in orig["text"],refs=u[2])
            try:t["located"]=unit_check(u,rec)
            except (ValueError,TypeError,InvalidOperation)as ex:
                t["issue"]=str(ex);failures.append([j,str(ex)])
            if re.search(r"[，。；].+",u[0].strip()):warnings.append([i,j,"check-compound"])
            if u[1]=="O" and t["new"]:warnings.append([i,j,"optional"])
            checks.append(t)
        if len(attempt["refs"])>6:warnings.append([i,"more-than-six-quotes"])
        if orig["number"] or row["number"]:
            q=row["number"]
            if not(len(q)==2 and all(map(string,q)) and q[0]==q[1] and numeric(q[0]) and
                   numeric(q[0])<=numeric(attempt["text"])and any(numeric(q[0])<=numeric(v)for _,v in attempt["refs"])):
                failures.append([0,"numeric-anchor"])
        changed=attempt["text"]!=orig["text"]
        if changed and i not in p["recommended"]:warnings.append([i,"new-location"])
        if numeric(orig["text"])-numeric(attempt["text"]):warnings.append([i,"quantity-changed"])
        if failures:
            pending.append(i)
            # Do not silently revert to a potentially contaminated draft. Keep the proposal for review.
        answers.append(attempt)
        audit.append(dict(row=i,changed=changed,suggested=i in p["recommended"],outside=i not in p["recommended"]and changed,
                          r4_outside=changed and i not in p["r4_positions"],units=checks,unverified=failures,
                          proposal=packet["proposed"][i-1]["text"],original=orig["text"],candidate=attempt["text"]))
    length=len(answers[0]["text"])
    if length>90:warnings.append([1,"shorten-after-verification",length-90])
    return dict(schema=SCHEMA,approved=False,packet_sha256=digest(packet),receipt_sha256=digest(receipt),
                rows=answers,checked_rows=[None if i in pending else r for i,r in enumerate(answers,1)],
                pending=pending,trace=audit,warnings=warnings,lead_length=length,
                status="unverified content" if pending else "author semantic check required")

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("bundle");a.add_argument("--questions",action="store_true")
    a.add_argument("--submission");a.add_argument("--assessment")
    args=a.parse_args()
    try:
        b=base.read(args.bundle)
        require(not(args.questions and(args.submission or args.assessment)),"choose one phase")
        require(not args.assessment or args.submission,"submission missing")
        if args.questions:
            v=questions(b);r=dict(questions=v,questions_sha256=digest(v))
        elif not args.submission:
            v=make_plan(b);r=dict(plan=v,plan_sha256=digest(v))
        else:
            s=base.read(args.submission)
            if args.assessment:r=resolve(b,s,base.read(args.assessment))
            else:
                v=audit_input(b,s);r=dict(packet=v,packet_sha256=digest(v))
        print(base.pack(r))
        return int(bool(r.get("pending")))
    except (KeyError,IndexError,ValueError,OSError,TypeError,AttributeError)as ex:
        print(base.pack(dict(error=str(ex))),file=sys.stderr)
        return 2
if __name__=="__main__":sys.exit(main())
