import unittest,copy,runpy
from pathlib import Path
api=runpy.run_path(str(Path(__file__).resolve().parents[1]/'.claude/skills/audit/scripts/audit-postreview.py'))
digest,plan,propose=map(api.get,['digest','make_plan','propose'])
class Review(unittest.TestCase):
 def setUp(self):
  r=dict(A=dict(head='',body='The mean was 12 points for this group.'),B=dict(head='',body='The effect was smaller in another site.'))
  def d(k):return dict(run=k,model='reader',source_sha256=digest(r))
  a=dict(text='支持结果。',refs=[['A','The mean was 12']],number=[])
  b=dict(text='量为12点。',refs=[['A','The mean was 12']],number=['12','12'])
  w=dict(**d('w'),rows=[a,b,copy.deepcopy(a)])
  self.core=dict(row=1,state='partial',claim='缺第二发现',gap='条件',refs=[['B','smaller in another site']])
  self.inspect=dict(**d('v'),rows_sha256=digest(w['rows']),cores=[self.core],issues=[])
  self.reader=dict(**d('q'),items=[dict(claim='finding',parts=[['limit','B','smaller in another site'],['result','A','mean was 12']])])
  self.b=dict(source=dict(records=r),writer=w,review=self.inspect,body_rows=[1,2],readers=[self.reader])
  self.u=dict(row=1,text='另一处效应较小。',refs=[['B','smaller in another site']],number=[])
 def receipt(self):return dict(plan_sha256=digest(plan(self.b)),run='e',updates=[self.u])
 def runit(self):return propose(self.b,self.receipt())
 def bad(self):self.assertRaises(ValueError,plan,self.b)
 def held(self,n):self.assertIn(n,self.runit()['changes'][0]['held'])
 def test_unmodified(self):
  b=copy.deepcopy(self.b);r=self.runit()
  self.assertEqual(b,self.b);self.assertEqual(r['rows'][1:],b['writer']['rows'][1:])
  self.assertFalse(r['approved']);self.assertEqual(r['rows'][0]['text'],self.u['text'])
 def test_stale(self):
  self.b['writer']['rows'][0]['text']='replaced';self.bad()
 def test_stale_source(self):
  self.b['source']['records']['A']['body']='tampered';self.bad()
 def test_duplicate(self):
  self.inspect['run']='w';self.bad()
 def test_nil(self):
  self.inspect['cores']=[];self.assertEqual(plan(self.b)['selected'],[])
 def test_full(self):
  self.core['state']='full';self.held('outside-target')
 def test_out(self):
  self.u['row']=3;self.held('outside-target')
 def test_unknown(self):
  self.core['refs'][0][0]='absent';self.held('outside-target')
 def test_badnote(self):
  self.reader['items'][0]['parts'][0][2]='fiction'
  self.assertNotIn('B',plan(self.b)['reader_links'])
 def test_corrupt(self):
  self.u['refs'][0][1]='invented';self.held('unverified-citation')
 def test_long(self):
  self.u['text']='w'*91;self.held('lead-length')
 def test_bad_slot(self):
  self.u['row']=True;self.assertRaises(ValueError,self.runit)
 def test_bad_key(self):
  self.core['row']=3;self.bad()
 def test_numbers(self):
  self.u['text']='9 个。';self.held('new-number-unlocated')
 def test_number_lost(self):
  self.core['row']=self.u['row']=2;self.held('lost-result-value')
 def test_number_binding(self):
  self.u['number']=['12','13'];self.held('number-binding')
 def test_limit(self):
  self.inspect['issues']=[dict(row=i,kind='unsupported',refs=[],why='uncertain')for i in [2,3]]
  self.assertEqual(plan(self.b)['deferred'],[1])
 def test_twice(self):
  v=self.receipt();v['updates']*=2;self.assertRaises(ValueError,propose,self.b,v)
 def test_two(self):
  self.b['readers'].append(dict(self.reader,run='new',model='other'))
  self.assertEqual(len(plan(self.b)['reader_links']['A']),2)
 def test_editor(self):
  self.assertRaises(ValueError,propose,self.b,dict(self.receipt(),run='q'))
 def test_lock(self):
  v=self.receipt();self.core['gap']='new';self.assertRaises(ValueError,propose,self.b,v)
 def test_none(self):
  r=propose(self.b,dict(self.receipt(),updates=[]))
  self.assertEqual(r['rows'],self.b['writer']['rows']);self.assertEqual(r['unedited_targets'],[1])
 def test_partial(self):
  self.inspect['issues']=[dict(row=2,kind='citation',refs=[],why='bad')]
  e=self.receipt();e['updates'].append(dict(self.u,row=2));r=propose(self.b,e)
  self.assertEqual(r['rows'][1],self.b['writer']['rows'][1])
  self.assertEqual(r['rows'][0]['text'],self.u['text'])
 def test_risk(self):
  self.u['text']='小于12%';self.held('new-number-unlocated')
 def test_empty(self):
  self.b['readers']=[];self.bad()
 def test_receipt_required(self):
  self.assertRaises(ValueError,propose,self.b,None)
if __name__=='__main__':unittest.main()
