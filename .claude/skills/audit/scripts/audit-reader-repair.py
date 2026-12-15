#!/usr/bin/env python3
"""Source-grounded reader challenges and local repairs. Local, read-only, no model client."""
import argparse
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("previous", Path(__file__).with_name("audit-postreview.py"))
previous = importlib.util.module_from_spec(spec)
spec.loader.exec_module(previous)
base = previous.base
digest, require, string = base.digest, base.require, base.string
SCHEMA = "awt-reader-repair/1"
BRIEF = """先保住原来的有效主张，仅改需要修补的栏目。第一句应交代研究新增的关系与足以改变主旨的另一项贡献，压缩背景、模型名和局部数字，不要压掉限定对象、方向或反差。在90字符内优先让读者看懂研究做了什么和发现什么；细节移入结果或讨论。确需超长时保留真实含义供后续压缩。正文缺失和首句缺失分开处理，勿把提名清单当成正确答案。不同笔记若指相同发现，合写一次即可。若分歧无法由原文解决，缩窄表述或保留原稿。引用定义和实证时兼顾所在行的表头、条件和相邻片段。原稿有错时可修正文义或只修引文。不要添加无附件依据的细节。"""
def questions(bundle):
    """Anonymous intake, intentionally independent of the primary review and references."""
    require(isinstance(bundle,dict),"expected bundle")
    rec=base.visible(bundle.get("source"))
    w=bundle.get("writer")
    notes=bundle.get("readers")
    require(isinstance(notes,list) and 1<=len(notes)<=2,"expected one or two independent readers")
    runs=set()
    for d in [w,*notes]:
        base.bind(d,digest(rec))
        ident=d["run"].strip()
        require(ident not in runs,"session reuse")
        runs.add(ident)
    rows=w.get("rows")
    require(isinstance(rows,list) and len(rows)>=3,"lead, results and discussion required")
    require(bundle.get("body_rows")==[1,2,3] and all(type(k)==int for k in bundle["body_rows"]),"first three manuscript rows required")
    for row in rows:base.refs(row,rec)
    payload={}
    for i,d in enumerate(notes,1):
        items=d.get("items")
        require(isinstance(items,list) and len(items)<=4,"bad reader list")
        for j,v in enumerate(items,1):
            require(isinstance(v,dict) and string(v.get("claim")) and isinstance(v.get("parts"),list)
                    and 2<=len(v["parts"])<=3,"bad reading item")
            require(all(isinstance(t,list) and len(t)==3 and all(map(string,t))for t in v["parts"]),"bad reader citation")
            payload[f"R{i}.{j}"]=dict(claim=v["claim"],parts=v["parts"])
    return dict(records=rec,rows=[{k:r[k]for k in ["text","refs"]}for r in rows[:3]],notes=payload)

def make_plan(bundle):
    q=questions(bundle)
    old=previous.make_plan(bundle)
    review=bundle.get("second")
    require(isinstance(review,dict)and review.get("questions_sha256")==digest(q),"wrong second review")
    require(string(review.get("run"))and string(review.get("model")),"missing review identity")
    require(review["run"].strip()not in {r["run"].strip()for r in [bundle["writer"],bundle["review"],*bundle["readers"]]},"reused second review")
    verdict=review.get("assessments")
    require(isinstance(verdict,dict)and verdict.keys()==q["notes"].keys(),"missing or unknown reader challenge")
    tasks=list(old["tasks"]);warnings=list(old["warnings"])
    flags={};verified={};paths={}
    def schedule(i,weight,kind,hint,ids,tag):
        tasks.append(dict(row=i,weight=weight,kind=kind,hint=hint,ids=ids,tag=tag))
    # A reviewer can detect the right problem but recommend only a detail row.
    for t in old["tasks"]:
        if t["kind"]=="focus" and t["row"]in (2,3) and t["ids"]:
            schedule(1,85,"lead-review","核对首句是否须同时点明这一发现。"+t["hint"],t["ids"],"initial")
    for tag,item in q["notes"].items():
        v=verdict[tag]
        require(isinstance(v,dict)and string(v.get("why")),"expected challenge rationale")
        kind,body,lead,detail=(v.get(k)for k in ["kind","body","lead","detail"])
        require(kind in ("main","result","limit","minor","reject")and body in ("full","partial","absent","wrong")
                and lead in ("covered","missing","skip")and type(detail)==int and detail in (0,2,3),"unknown review code")
        own,bad=previous.located([x[1:]for x in item["parts"]],q["records"])
        ids,broken=previous.located(v.get("refs"),q["records"])
        flags[tag]=[]
        if bad or broken or not ids or len(v["refs"])>3 or any(len(base.norm(z[1]))<4 for z in v["refs"]):
            flags[tag].append("check-quote")
        if kind=="reject":flags[tag].append("unsupported-or-conflict")
        if not set(own).intersection(ids):flags[tag].append("independent-evidence-differs")
        if flags[tag]:
            warnings.append([tag,*flags[tag]])
            paths[tag]=[]
            continue
        verified[tag]=ids
        result=[]
        missing=body!="full"
        if kind=="main" and lead=="missing":
            result.append(1)
        if missing and kind in ("main","result","limit"):
            if detail:result.append(detail)
            elif kind=="main" and lead=="missing":pass
            else:result.append(3 if kind=="limit"else 2)
        paths[tag]=result
        for i in result:
            priority=109 if body=="wrong"else 98 if i==1 else 92 if kind=="main"else 87
            schedule(i,priority,"wrong"if body=="wrong"else"reader-"+kind,v["why"],ids,tag)
    # Directly conflicting assessments of the very same proposition are held for the author.
    withheld=set()
    for a,va in verdict.items():
        for b,vb in verdict.items():
            if a>=b or base.norm(q["notes"][a]["claim"])!=base.norm(q["notes"][b]["claim"]):continue
            if (va["kind"]=="reject")!=(vb["kind"]=="reject"):
                withheld.update([a,b]);warnings.append(["contradiction",a,b])
    for tag in withheld:paths[tag]=[]
    tasks=[t for t in tasks if t.get("tag")not in withheld]
    tasks.sort(key=lambda v:(-v["weight"],v["row"]))
    selected=list(dict.fromkeys(v["row"]for v in tasks))
    rows=sorted(set(selected)-set(old["selected"]))
    novel=sorted(set(i for ids in paths.values()for i in ids)-{v["row"]for v in old["tasks"]})
    spoken=set();lines=[BRIEF,"复核位置 "+("、".join(map(str,selected))or"无，保留原文")]
    for t in tasks:
        i=t["row"];msg=base.norm(t["hint"])[:75];sig=(i,msg)
        if sig in spoken:continue
        spoken.add(sig)
        role={1:"首句主旨",2:"结果对照",3:"条件与边界"}.get(i,"编辑回复")
        lines.append(f"{i} {role} "+t.get("tag","初核")+" "+msg+" "+" ".join(t["ids"][:4]))
    n=len(q["rows"][0]["text"])
    return dict(schema=SCHEMA,bundle_sha256=digest(bundle),rows_sha256=old["rows_sha256"],
                tasks=tasks,selected=selected,previous=old["selected"],additional=rows,reader_only=novel,
                deferred=[],warnings=warnings,reader_decisions=flags,reader_paths=paths,
                verified_refs=verified,lead_length=n,advisory="\n".join(lines),cited=old["cited"])

def propose(bundle,receipt):
    p=make_plan(bundle)
    require(isinstance(receipt,dict)and string(receipt.get("run"))and receipt["run"].strip()!=bundle["second"]["run"].strip(),"editor identity required")
    out=previous._propose(bundle,receipt,p,soft_limit=True)
    out["schema"]=SCHEMA
    old=bundle["writer"]["rows"]
    n=len(out["rows"][0]["text"])
    out["length"]=dict(before=len(old[0]["text"]),after=n,excess=max(0,n-90),
                       action="shorten-after-semantic-review"if n>90 else"within-target")
    review={}
    for tag,slots in p["reader_paths"].items():
        for i in slots:
            r=out["rows"][i-1];codes,_=previous.located(r["refs"],bundle["source"]["records"])
            touched=old[i-1]["text"]!=r["text"]
            anchors=sorted(set(codes)&set(p["verified_refs"][tag]))
            review.setdefault(tag,[]).append(dict(row=i,changed=touched,common=anchors))
            if not touched or not anchors:out["warnings"].append([i,tag,"check-unresolved-meaning"])
    out["reader_review"]=review
    return out

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("bundle")
    b=a.add_mutually_exclusive_group();b.add_argument("--questions",action="store_true");b.add_argument("--proposal")
    x=a.parse_args()
    try:
        v=base.read(x.bundle)
        if x.questions:
            q=questions(v);r=dict(questions=q,questions_sha256=digest(q))
        elif x.proposal:r=propose(v,base.read(x.proposal))
        else:
            p=make_plan(v);r=dict(plan=p,plan_sha256=digest(p))
        print(base.pack(r))
        return int(bool(x.proposal and any(t["held"]for t in r["changes"])))
    except (ValueError,KeyError,TypeError,OSError)as exc:
        print(base.pack(dict(error=str(exc))),file=sys.stderr)
        return 2
if __name__=="__main__":sys.exit(main())
