"""Offline checks for the optional contributor handoff."""
import copy
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CMD = Path(__file__).resolve().parents[1]/".claude/skills/audit/scripts/audit-contributions.py"
mod = runpy.run_path(str(CMD))
digest, prepare, plan, check = (mod[n] for n in ("digest","prepare","plan","check"))

class Handoff(unittest.TestCase):
    def setUp(self):
        self.src={"title":"DO_NOT_SEND","request":"HIDDEN_TASK","records":{
            "z":{"body":"Small cohort only","label":"MASKED"},
            "a":{"head":"Results","body":"Output rose slightly"},
            "b":{"body":"Error fell in group X"}}}
        base={"source_sha256":prepare(self.src)["source_sha256"]}
        self.d=dict(base,run="m1",model="W",rows=[dict(text="Output rose",refs=[["a","rose"]]),dict(text="Small study",refs=[["z","Small"]])])
        self.r=dict(base,run="m2",model="R",items=[dict(id=k,role="limit"if k=="z"else"core",
                        claim=k+" claim",why="evidence",evidence=[k]) for k in ("a","b","z")])
        self.f={"run":"m3","plan_sha256":digest(plan(self.src,self.d,self.r)),
                "rows":[dict(text="产量升高，误差下降",refs=[["a","rose slightly"],["b","Error fell"]]),
                        dict(text="仅小队列",refs=[["z","Small cohort only"]])],
                "routing":[dict(id=k,row=pos,span=s,why="不同指标",evidence=[k])
                           for k,pos,s in [('a',1,'产量升高'),('b',1,'误差下降'),('z',2,'仅小队列')]]}
    def check(self):
        return check(self.src,self.d,self.r,self.f)
    def test_no_draft_or_key(self):
        prompt=prepare(self.src)['prompt']
        for t in ('DO_NOT_SEND','HIDDEN_TASK','MASKED','Small study'):
            self.assertNotIn(t,prompt)
    def test_discovery(self):
        self.assertEqual(plan(self.src,self.d,self.r)['not_cited_in_lead'],['b'])
    def test_no_meaning_claim(self):
        self.assertEqual(self.check()['state'],'linked')
        self.assertEqual(self.check()['semantic_status'],'not_adjudicated')
    def test_hold_same_reader(self):
        self.r['run']=" m1 "
        with self.assertRaises(ValueError):self.check()
    def test_source_stale(self):
        self.src['records']['a']['body']='retracted'
        with self.assertRaises(ValueError):self.check()
    def test_notes_changed(self):
        self.r['items'][0]['why']='changed'
        with self.assertRaises(ValueError):self.check()
    def test_draft_changed(self):
        self.d['rows'][0]['text']='new'
        with self.assertRaises(ValueError):self.check()
    def test_final_changed(self):
        self.f['rows_sha256']=digest(self.f['rows'])
        self.f['rows'][0]['text']+='?'
        with self.assertRaises(ValueError):self.check()
    def test_independent_same_model(self):
        self.r['model']='W'
        self.assertFalse(plan(self.src,self.d,self.r)['separate_model_labels'])
    def test_missing(self):
        self.f['routing'].pop()
        self.assertEqual(self.check()['issues'],[['missing-decision','z']])
    def test_negative(self):
        self.f['routing'][1].update(row=0,span='',why='Unconfirmed')
        self.assertEqual(self.check()['review'],[['not-used','b']])
    def test_downgrade(self):
        self.f['routing'][1].update(row=2,span='仅小')
        self.assertIn(['core-outside-lead','b',2],self.check()['review'])
    def test_preserve_working_citations(self):
        self.f['rows'][0]['refs'].pop()
        self.assertIn(['citation-not-in-row','b',1],self.check()['issues'])
    def test_reused(self):
        self.f['routing'][1]['span']='产量升高'
        self.assertIn(['shared-span','a','b'],self.check()['review'])
    def test_changed_punctuation_outside(self):
        self.f['rows'][0]['text']='产量升高，误差下降。'
        self.assertEqual(self.check()['state'],'linked')
    def test_space_equivalence(self):
        self.f['rows'][0]['text']='产量   升高，误差下降。'
        self.f['routing'][0]['span']='产量 升高'
        self.assertEqual(self.check()['state'],'linked')
    def test_ambiguous_span(self):
        self.f['rows'][0]['text']+='误差下降'
        self.assertTrue(self.check()['issues'])
    def test_unlinked_quote(self):
        self.f['rows'][0]['refs'][1][1]='fake quote'
        self.assertEqual(self.check()['state'],'incomplete')
    def test_duplicate_route(self):
        self.f['routing'].append(self.f['routing'][0])
        with self.assertRaises(ValueError):self.check()
    def test_invalid_routes(self):
        for key,bad in [('id','bad'),('evidence',['bad']),('row',True),('row',-1),('span',None),('why',' ')]:
            r=self.f['routing'][0]
            old=r[key];r[key]=bad
            with self.assertRaises(ValueError):self.check()
            r[key]=old
    def test_cli(self):
        with tempfile.TemporaryDirectory()as work:
            args=[]
            for name,doc in [('source',self.src),('writer',self.d),('reader',self.r),('final',self.f)]:
                f=Path(work)/(name+'.json');f.write_text(json.dumps(doc),'utf-8')
                args.extend(['--'+name,str(f)])
            for action,n,want in [('prepare',2,0),('plan',6,0),('check',8,0),('prepare',8,2)]:
                r=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(CMD),action,*args[:n]],capture_output=True)
                self.assertEqual(r.returncode,want,r.stderr)
                if action=='check':self.assertEqual(json.loads(r.stdout),self.check())
    def test_reader_ref(self):
        self.r['items'][0]['evidence']=['missing']
        with self.assertRaises(ValueError):self.check()
    def test_reason_and_identity(self):
        self.f['run']='m2'
        with self.assertRaises(ValueError):self.check()
    def test_unknown_role(self):
        self.r['items'][0]['role']='truth'
        with self.assertRaises(ValueError):self.check()
    def test_no_forced_pair(self):
        self.r['items']=self.r['items'][:1]
        self.assertEqual(plan(self.src,self.d,self.r)['core'],['a'])
        self.r['items'][0]['role']='limit'
        self.assertEqual(plan(self.src,self.d,self.r)['core'],[])
    def test_no_duplicate_keys(self):
        with self.assertRaises(ValueError):mod['unique']([('a',1),('a',2)])

if __name__=="__main__":unittest.main()
