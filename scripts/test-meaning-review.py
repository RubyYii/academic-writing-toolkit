"""Offline routing, identity, length and preservation tests."""
from pathlib import Path
import runpy,unittest,copy
module=runpy.run_path(str(Path(__file__).resolve().parents[1]/'.claude/skills/audit/scripts/audit-reader-repair.py'))
questions,plan,propose,digest=map(module.get,['questions','make_plan','propose','digest'])
class Fixture(unittest.TestCase):
    def setUp(self):
        records={'A':dict(head='',body='A long-term trend was observed at 12 sites.'),'B':dict(head='',body='A comparison at other sites suggested possible confounding.')}
        def doc(id):return dict(run=id,model='model',source_sha256=digest(records))
        r=dict(text='发现长期变化。',number=[],refs=[['A','A long-term trend was observed']])
        rows=[r,dict(r,text='研究涉及12处。',number=['12','12'],refs=[['A','observed at 12 sites']]),dict(r,text='存在变化。'),dict(r,text='S 确实如此。')]
        it=dict(claim='长期趋势受混杂影响',parts=[['趋势','A','A long-term trend'],['解释','B','suggested possible confounding']])
        self.b=dict(source=dict(records=records),body_rows=[1,2,3],writer=dict(doc('w'),rows=rows),readers=[dict(doc('q'),items=[it])],review=dict(doc('r'),rows_sha256=digest(rows),cores=[],issues=[]))
        self.vote=dict(kind='main',body='partial',lead='missing',detail=3,why='混杂',refs=[['B','suggested possible confounding']])
        self.b['second']=dict(run='v',model='new',questions_sha256=digest(questions(self.b)),assessments={'R1.1':self.vote})
m=runpy.run_path(str(Path(__file__).resolve().parents[1]/'.claude/skills/audit/scripts/audit-meaning-review.py'))
class Meaning(Fixture):
    def setUp(self):
        super().setUp()
        self.vote['need']='central'
    def receipt(self):
        b=self.b;p=m['make_plan'](b)
        sub=dict(run='edit',updates=[],plan_sha256=digest(p))
        packet=m['audit_input'](b,sub)
        rows=[dict(units=[[r['text'],'E',r['refs']]],number=r['number'])for r in packet['original']]
        return sub,dict(packet_sha256=digest(packet),model='v',run='final',rows=rows)
    def runone(self,u=None):
        s,z=self.receipt()
        if u is not None:z['rows'][0]['units']=[u]
        return m['resolve'](self.b,s,z)
    def test_core(self):self.assertEqual(m['make_plan'](self.b)['recommended'],[1,3])
    def test_extra(self):
        self.vote['need']='optional'
        self.assertEqual(m['make_plan'](self.b)['recommended'],[])
    def test_disputed(self):
        self.vote['refs']=[['A','not present']]
        self.assertEqual(m['make_plan'](self.b)['items'][0]['bucket'],'disputed')
    def test_unseen(self):
        self.vote['need']='optional'
        r=self.runone(['发现趋势。','K',[['A','A long-term trend']]])
        self.assertTrue(r['trace'][0]['outside'])
        self.assertEqual(r['checked_rows'][0]['text'],'发现趋势。')
    def test_location(self):
        x=self.runone(['变化。','K',[['B','A long-term trend was observed']]])
        self.assertEqual(x['rows'][0]['refs'][0][0],'A')
        self.assertTrue(any(z[2]=='check-relocated-evidence'for z in x['warnings']))
    def test_ambiguous(self):
        v={'a':dict(body='sample shared excerpt'),'b':dict(body='sample shared excerpt')}
        a,moves=m['locate_unit'](['abc','K',[['c','sample shared excerpt']]],v)
        self.assertFalse(moves)
    def test_short(self):
        self.assertEqual(self.runone(['abc','K',[['B','long-term']]])['pending'],[1])
    def test_wrong(self):self.assertEqual(self.runone(['wrong','X',[['B','sites']]])['pending'],[1])
    def test_missing(self):self.assertIsNone(self.runone(['wrong','U',[]])['checked_rows'][0])
    def test_bad_number(self):
        self.assertEqual(self.runone(['涉及123处。','E',[['A','observed at 12 sites']]])['pending'],[1])
    def test_pending_is_local(self):
        s,z=self.receipt();z['rows'][2]['units'].append(['错误。','U',[]])
        r=m['resolve'](self.b,s,z)
        self.assertEqual(r['pending'],[3])
        self.assertIsNotNone(r['checked_rows'][1])
        self.assertEqual(r['trace'][2]['unverified'][0][0],2)
    def test_derive(self):
        self.assertEqual(m['derived'](['factor-growth','1.9','1','90%'],'was 1.9 times'),'90%')
    def test_percentage(self):
        self.assertEqual(m['derived'](['percent','3','12','25%'],'3 of 12'),'25%')
    def test_scale(self):
        self.assertRaises(ValueError,m['derived'],['ratio','3','12','25%'],'3 of 12')
    def test_fake(self):
        self.assertRaises(ValueError,m['derived'],['growth','12','6','99%'],'6 12')
    def test_source(self):
        self.assertRaises(ValueError,m['derived'],['difference','12','6','6'],'12 9')
    def test_zero(self):self.assertRaises(ValueError,m['derived'],['ratio','12','0','6'],'12 0')
    def test_reviewer(self):
        s,z=self.receipt();z['run']='edit'
        self.assertRaises(ValueError,m['resolve'],self.b,s,z)
    def test_reuse(self):
        s,z=self.receipt();s['run']='q'
        self.assertRaises(ValueError,m['resolve'],self.b,s,z)
    def test_task_binding(self):
        s,z=self.receipt();self.b['task']='other'
        self.assertRaises(ValueError,m['resolve'],self.b,s,z)
    def test_touching_proposal(self):
        s,z=self.receipt();s['updates']=[dict(self.b['writer']['rows'][0],row=1,text='other')]
        self.assertRaises(ValueError,m['resolve'],self.b,s,z)
    def test_empty(self):
        s,z=self.receipt();z['rows'][0]['units']=[]
        self.assertRaises(ValueError,m['resolve'],self.b,s,z)
    def test_binding(self):
        s,z=self.receipt();z['rows'][1]['number']=['77','77']
        self.assertEqual(m['resolve'](self.b,s,z)['pending'],[2])
    def test_optional(self):
        x=self.runone(['额外描述。','O',[['A','trend was observed']]])
        self.assertIn([1,1,'optional'],x['warnings'])
    def test_blind(self):
        s,z=self.receipt()
        self.assertEqual(set(m['audit_input'](self.b,s)),{'records','original','proposed','task'})
    def test_original(self):
        b=copy.deepcopy(self.b);self.assertFalse(self.runone()['approved']);self.assertEqual(self.b,b)
    def test_length(self):
        self.assertEqual(self.runone(['字'*95,'K',[['A','trend was observed']]])['lead_length'],95)
if __name__=='__main__':unittest.main()
