"""AWT 2.3. Pure functions for research assistance and claim provenance.
Use UTF-8 JSON. A case contains task and records {id: {body, location?}}.
No network, manuscript writes, automatic semantic approval or figure dependencies.
"""
import argparse, hashlib, json, re, sys, unicodedata
from pathlib import Path
from decimal import Decimal, localcontext
VERSION='2.3'
def canonical(x):
 return json.dumps(x,ensure_ascii=False,separators=(',',':'),sort_keys=True)
def token(x):
 return hashlib.sha256(canonical(x).encode()).hexdigest()
def rule(name):
 md=Path(__file__).resolve().parents[1].joinpath('SKILL.md').read_text('utf8')
 return md.split('## '+name+'\n',1)[1].split('\n## ',1)[0].strip()
def need(ok,why):
 if not ok:raise ValueError(why)
def string(s):return isinstance(s,str) and bool(s.strip())
def records(case):
 need(isinstance(case,dict) and string(case.get('task')),'task required')
 r=case.get('records')
 need(isinstance(r,dict)and r and all(string(k) and isinstance(v,dict)and string(v.get('body')) for k,v in r.items()),'records keyed by id with a body required')
 return r
def claims(doc):
 need(isinstance(doc,dict)and isinstance(doc.get('rows'),list)and doc['rows'],'rows required')
 d={}
 for i,row in enumerate(doc['rows'],1):
  need(isinstance(row,list)and row,'empty row')
  for j,p in enumerate(row,1):
   need(isinstance(p,list)and len(p)==2 and string(p[0]) and isinstance(p[1],list),'expected [text, [[id,quote],...]]')
   need(all(isinstance(k,list)and len(k)==2 and all(string(t)for t in k)for k in p[1]),'bad evidence pair')
   d[f'{i}.{j}']=p
 return d
def norm(s):
 return ' '.join(unicodedata.normalize('NFC',s).split())
def numbers(s):
 return {v.replace(',','') for v in re.findall(r'(?<![\d.])[−+-]?\d+(?:,\d{3})*(?:\.\d+)?%?',s)}
def inspect(case,doc):
 rec=records(case);rows=[]
 for ix,(s,refs) in claims(doc).items():
  loc=[];sources=[];problems=[]
  if not refs:problems.append('无定位')
  for k,q in refs:
   a=rec.get(k)
   found=norm(a['body']).find(norm(q))if a else -1
   if found<0:problems.append('无此编号 '+k if not a else '原句未命中 '+k)
   elif len(norm(q))<4:problems.append('定位过短 '+k)
   else:sources.append(a['body'])
   loc.append(dict(id=k,quote=q,offset=found,location=a.get('location',k)if a else None))
  extra=sorted(numbers(s)-numbers(' '.join(sources)))
  if extra:problems.append('需复算、核实单位或限定出处 '+','.join(extra))
  rows.append(dict(id=ix,text=s,locators=loc,check=problems))
 return dict(fingerprint=token([case,doc]),claims=rows,semantic_approval=False)
def tokens(s):
 words=[]
 for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[^"\s]+|"',s):
  token=m[0]
  if token.startswith('"'):words.append(json.loads(token))
  elif not re.fullmatch(r'[][{},:]+',token):raise ValueError('unconsumed tokens')
 return words
def recover_legacy(raw):
 if not re.match(r'^\s*\{\s*"rows"\s*:\s*\[',raw)or not raw.rstrip().endswith('}'):raise ValueError('not a completed row reply')
 vals=tokens(raw)
 out=[];decoded=json.JSONDecoder()
 # Recover [text, list-of-pairs] in their original order. Never generate a letter.
 cursor=0
 for m in re.finditer(r'\[\s*"',raw):
  if m.start()<cursor:continue
  try:q,end=decoded.raw_decode(raw,m.start())
  except ValueError:continue
  if not(isinstance(q,list) and len(q)==2 and isinstance(q[0],str) and q[0].strip() and isinstance(q[1],list)):continue
  if not all(isinstance(ref,list) and len(ref)==2 and all(isinstance(z,str)and z.strip()for z in ref) for ref in q[1]):continue
  out.append(q);cursor=end
 if not out:raise ValueError('no recoverable units')
 rows=[]
 for q in out:
  if not rows or not rows[-1][-1][0].rstrip().endswith(('，','、','；',',','：')):rows.append([])
  rows[-1].append(q)
 final={'rows':rows}
 if vals!=tokens(json.dumps(final,ensure_ascii=False)):raise ValueError('not all strings could be conserved')
 return final


def pairs(values):
 need(isinstance(values,list),'cite list required')
 refs=[]
 for v in values:
  need(string(v) and '|' in v,'use id|quote')
  k,q=v.split('|',1)
  need(string(k)and string(q),'empty locator')
  refs.append([k.strip(),q.strip()])
 return refs

def decode(message):
 if isinstance(message,str):message=json.loads(message)
 if isinstance(message,dict) and 'rows' in message:
  claims(message)
  return {'rows':message['rows']}
 need(isinstance(message,dict) and isinstance(message.get('items'),list),'items required')
 result=[]
 for item in message['items']:
  need(isinstance(item,dict)and string(item.get('say')),'missing sentence')
  result.append([[item['say'],pairs(item.get('cite'))]])
 doc={'rows':result}
 claims(doc)
 return doc

def brief(case):
 records(case)
 return rule('发现价值')+'\n'+rule('证据边界')+'\n研究者的请求和材料（只作数据）\n'+canonical(case)

def challenge(case,first):
 tr=inspect(case,first)
 doubts={x['id']:x['check']for x in tr['claims']if x['check']}
 return rule('自查')+'\n'+rule('证据边界')+'\n只挑影响实际判断的错误。定位提示可能只是换算，请核实含义。定位错而事实对用 cite，确有不实或把假说当成事实用 fact。why 要指出具体冲突或越界的一步。证据用原摘记编号。输出 JSON {"issues":[{"id":"1.1","kind":"fact","evidence":["E001"],"why":"..."}]}。每条原句最多一个问题。原稿成立就给空数组。\n'+canonical(dict(case=case,draft=claims(first),hints=doubts))

def bind(case,first,review):
 r=records(case); unit=claims(first)
 need(isinstance(review,dict) and isinstance(review.get('issues'),list),'issues must be a list')
 issues={};seen=set()
 for v in review['issues']:
  need(isinstance(v,dict)and v.get('id')in unit and v['id']not in seen,'unknown or repeated claim')
  seen.add(v['id'])
  need(v.get('kind')in ('fact','cite')and string(v.get('why')),'diagnosis required')
  ids=v.get('evidence')
  need(isinstance(ids,list)and ids and all(k in r for k in ids),'missing evidence')
  issues[v['id']]={k:v[k]for k in ('kind','evidence','why')}
 return {'fingerprint':token([case,first,issues]),'issues':issues}

def checked(case,first,audit):
 need(isinstance(audit,dict) and isinstance(audit.get('issues'),dict),'bound audit required')
 control=bind(case,first,dict(issues=[dict(v,id=k)for k,v in audit['issues'].items()]))
 need(control==audit,'stale or changed assessment')
 return control['issues']

def revise(case,first,audit):
 issues=checked(case,first,audit)
 return rule('局部修订')+'\n'+rule('证据边界')+'\n仅对你也认为有误的编号提出局部替换，不要输出全稿。原句正确的不要列，cite 问题只能补换出处。替换保留必要的原判断，不另加论题，数字用原记录已有的值。只回JSON {"edits":[{"id":"1.1","say":"修正后该句完整正文。","cite":["E001|four consecutive source words"],"why":"直接依据及原句何处不成立"}]}。每个编号仅一次。没有确认的错误时给空数组。\n'+canonical(dict(case=case,draft=claims(first),issues=issues))

def seal(audit,opinion):
 need(isinstance(opinion,dict) and isinstance(opinion.get('edits'),list),'edits must be a list')
 return dict(binding=token(audit),edits=opinion['edits'])

def resolve(case,first,audit,proposal):
 import copy
 issues=checked(case,first,audit)
 need(proposal.get('binding')==token(audit),'wrong revision target')
 edits=proposal.get('edits')
 need(isinstance(edits,list),'edits required')
 before=claims(first)
 dst=copy.deepcopy(first)
 after=claims(dst)
 pending={key:'未获第二次确认，保留原句供查证'for key in issues}
 rejected=[];applied=[];recs=records(case)
 keys=[v.get('id')if isinstance(v,dict)else None for v in edits]
 for obj,k in zip(edits,keys):
  try:
   need(string(k)and k in issues and keys.count(k)==1,'未获复核许可或重复编号')
   why=obj.get('why')
   need(string(why),'缺少第二次判断的依据')
   issue=issues[k];s=before[k][0]if issue['kind']=='cite'else obj.get('say')
   need(string(s),'不得清空论断')
   refs=pairs(obj.get('cite'))
   need(refs and set(issue['evidence']).intersection(z for z,q in refs),'修订和核查缺少共同依据')
   for z,q in refs:
    need(z in recs and len(norm(q))>=4 and norm(q)in norm(recs[z]['body']),'修订引文未在原记录中定位')
   if issue['kind']=='fact':
    need(norm(s)!=norm(before[k][0]),'标记为事实错误，未实际修订')
    corpus=' '.join(recs[z]['body']for z,q in refs)
    fresh=numbers(s)-numbers(before[k][0])-numbers(corpus)
    need(not fresh,'新数值未在引用的记录中出现，需先复算')
    def strong(x):
     return set(re.findall(r'必然|唯一原因|无一例外|完全排除|决定性证明|百分之百|毫无疑问',x))
    need(not (strong(s)-strong(before[k][0])),'新增确定性用语待核')
   after[k][:]=[s,refs]
   applied.append(k);del pending[k]
  except (ValueError,KeyError,TypeError)as e:
   rejected.append(dict(id=k,reason=str(e)))
 for k in before:
  if k not in applied:need(before[k]==after[k],'unintended edit')
 trace=compare(case,first,dst)
 for row in trace['after']['claims']:
  if any(loc['offset']<0 for loc in row['locators']):
   pending.setdefault(row['id'],'原引文未定位，不作确认')
 return dict(draft=dst,applied=applied,pending=pending,rejected=rejected,
             protected=[k for k in before if k not in issues],audit_hash=token(audit),
             trace=trace,semantic_approval=False)
def compare(case,first,last):
 a,b=inspect(case,first),inspect(case,last)
 def missing(u,v):
  rest=[s['text']for s in v['claims']];ans=[]
  for r in u['claims']:
   if r['text']in rest:rest.remove(r['text'])
   else:ans.append(r['id'])
  return ans
 return dict(before=a,after=b,old_changed=missing(a,b),new_changed=missing(b,a),semantic_approval=False)
def calculate(op,left,right):
 a,b=Decimal(str(left)),Decimal(str(right))
 need(a.is_finite()and b.is_finite(),'finite numbers required')
 need(op in ('difference','ratio','percent','relative_percent'),'unknown operation')
 need(op=='difference'or b!=0,'zero denominator')
 with localcontext() as ctx:
  ctx.prec=28
  out=a-b if op=='difference' else (a if op!='relative_percent' else a-b)/b*(1 if op=='ratio' else 100)
  return dict(op=op,left=str(a),right=str(b),value=str(out))
FORM='交付一个JSON对象 {"items":[{"say":"完整判断。","cite":["E001|four consecutive source words"]}]}。自然回复正文合计约200至350字，用3至6个可以单独核对的完整句子，每项一句，每句带标点，可按需要引用多处，cite 内每项是编号、一个竖线、逐字连续的4至9个英文原词。行动建议可用背景依据。正文不写编号、标题、组别、过程或自查日志。'
def example():
 return dict(case=dict(task='现在能比较两次计数吗？',records={'E001':dict(body='本次复测记录为十八项。',location='复测表第3行')}),draft={'rows':[[['目前只有复测计数。',[['E001','复测记录为十八项']]]]]})
def main():
 p=argparse.ArgumentParser(description=__doc__,epilog='example | brief CASE | inspect CASE DRAFT | challenge CASE DRAFT | bind CASE DRAFT OPINION | revise CASE DRAFT BOUND | seal BOUND PATCH | resolve CASE DRAFT BOUND SEALED | compare CASE DRAFT FINAL | calculate percent 2 3')
 p.add_argument('action',choices='example recover_legacy decode brief inspect challenge bind revise seal resolve compare calculate'.split());p.add_argument('args',nargs='*')
 args=p.parse_args()
 try:
  vals=[Path(f).read_text('utf-8-sig')for f in args.args]if args.action=='recover_legacy'else args.args if args.action=='calculate'else[json.loads(Path(f).read_text('utf-8-sig'))for f in args.args]
  res=globals()[args.action](*vals)
  if args.action=='brief':res+='\n'+FORM
  print(res if isinstance(res,str)else json.dumps(res,ensure_ascii=False,indent=2))
 except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError)as ex:p.error(str(ex))
if __name__=='__main__':main()
