import runpy,unittest,copy,sys,subprocess,json
from pathlib import Path
TOOL=Path(__file__).resolve().parents[1]/'.claude/skills/audit/scripts/audit-relations.py'
m=runpy.run_path(str(TOOL));prep=m['prepare'];plan=m['plan'];audit=m['inspect'];sha=m['digest'];find=m['search']
class TestReview(unittest.TestCase):
 def setUp(self):
  self.src={'records':{'A':{'body':'Yield increased in group A.'},'B':{'body':'Group B did not improve.'},'C':{'body':'The complete case analysis included only paired observations.'},'D':{'body':'No complete case analysis was conducted for a different outcome.'}},'answer':'secret'}
  self.rows=[{'text':'甲组产量增加，乙组未见改善。','refs':[['A','Yield increased'],['B','did not improve']]},{'text':'乙组未见改善。','refs':[['B','Group B']]}]
  self.w=dict(source_sha256=prep(self.src)['source_sha256'],model='same',run='w',rows=self.rows)
  self.r=dict(source_sha256=self.w['source_sha256'],model='same',run='r',items=[dict(claim='甲组增加但乙组未改善',parts=[['甲组增加','A','Yield increased'],['乙组未见改善','B','did not improve']])])
  self.f=dict(plan_sha256=sha(plan(self.src,self.w,[self.r])),rows=copy.deepcopy(self.rows),rows_sha256=sha(self.rows),run='f',routing=[['R1C1.1',1,'甲组产量增加','A'],['R1C1.2',1,'乙组未见改善','B']])
 def runcheck(self):return audit(self.src,self.w,[self.r],self.f)
 def test_clean(self):self.assertEqual(self.runcheck()['groups']['R1C1'],'same-lead')
 def test_hide(self):self.assertNotIn('secret',prep(self.src)['prompt'])
 def test_no_semantic_cert(self):self.assertIn('independent',self.runcheck()['semantic_status'])
 def test_shared(self):
  self.r['run']='w'
  with self.assertRaises(ValueError):self.runcheck()
 def test_reader_collision(self):
  with self.assertRaises(ValueError):plan(self.src,self.w,[self.r,self.r])
 def test_multi(self):
  p=plan(self.src,self.w,[self.r,dict(self.r,model='other',run='r2')])
  self.assertEqual(len(p['facets']),4);self.assertIn('来源重叠',p['advisory'])
 def test_forged(self):
  self.r['items'][0]['parts'][0][2]='fictional'
  self.assertTrue(plan(self.src,self.w,[self.r])['flags'])
 def test_drift(self):
  self.src['records']['A']['body']='Changed'
  with self.assertRaises(ValueError):self.runcheck()
 def test_stale(self):
  self.r['items'][0]['claim']='something else'
  with self.assertRaises(ValueError):self.runcheck()
 def test_editor(self):
  self.f['run']='r'
  with self.assertRaises(ValueError):self.runcheck()
 def test_partial(self):
  self.f['routing'].pop();q=self.runcheck()
  self.assertTrue(q['issues']);self.assertEqual(q['groups']['R1C1'],'incomplete')
 def test_defer(self):
  self.f['routing'][1]=['R1C1.2',0,'证据不足','']
  self.assertEqual(self.runcheck()['groups']['R1C1'],'incomplete')
 def test_uncited(self):
  self.f['routing'][0][-1]='C'
  self.assertTrue(self.runcheck()['issues'])
 def test_reused(self):
  self.f['routing'][1][2]='甲组产量增加'
  self.assertEqual(self.runcheck()['groups']['R1C1'],'incomplete')
 def test_split(self):
  self.f['routing'][1][1]=2
  self.assertEqual(self.runcheck()['groups']['R1C1'],'split')
 def test_boolean(self):
  self.f['routing'][1][1]=True
  with self.assertRaises(ValueError):self.runcheck()
 def test_duplicate(self):
  self.f['routing']*=2
  with self.assertRaises(ValueError):self.runcheck()
 def test_wrong_span(self):
  self.f['routing'][1][2]='甲组上升'
  self.assertTrue(self.runcheck()['issues'])
 def test_wrong_polarity(self):
  self.f['routing'][1][2]='乙组'
  self.assertIn('relation-risk',[v[0]for v in self.runcheck()['review']])
 def test_limit(self):self.assertIn('uncertain',m['relation_checks']('可能改善','改善'))
 def test_cond(self):self.assertIn('scope',m['relation_checks']('特定子组','总体'))
 def test_ranking(self):
  h=find(self.src,'完整病例')[0]
  self.assertEqual(h['state'],'inspect');self.assertEqual(set(x['id']for x in h['candidates']),{'C','D'})
  self.assertTrue(any(x['caution']and x['id']=='D'for x in h['candidates']))
  for x in h['candidates']:self.assertIn(x['quote'],self.src['records'][x['id']]['body'])
 def test_absent(self):self.assertEqual(find(self.src,'外部验证')[0]['state'],'unlocated')
 def test_cited(self):self.assertEqual(find(self.src,'完整病例',cited=['C'])[0]['state'],'cited_hit')
 def test_increment(self):
  self.f['rows'][0]['text']+='完整病例'
  self.f['rows_sha256']=sha(self.f['rows'])
  q=self.runcheck()
  self.assertTrue(q['queries'][0]['new']);self.assertTrue(q['queries'][0]['candidates'])
 def test_unaltered(self):
  original=sha([self.src,self.w,self.r,self.f]);self.runcheck()
  self.assertEqual(original,sha([self.src,self.w,self.r,self.f]))
 def test_no_notes(self):self.assertTrue(plan(self.src,self.w,[dict(self.r,items=[])])['flags'])
 def test_rehash(self):
  self.f['rows'][0]['text']+='改动'
  with self.assertRaises(ValueError):self.runcheck()
if __name__=='__main__':unittest.main()
