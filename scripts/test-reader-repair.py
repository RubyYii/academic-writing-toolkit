"""Offline routing, identity, length and preservation tests."""
from pathlib import Path
import runpy,unittest,copy
module=runpy.run_path(str(Path(__file__).resolve().parents[1]/'.claude/skills/audit/scripts/audit-reader-repair.py'))
questions,plan,propose,digest=map(module.get,['questions','make_plan','propose','digest'])
class Routing(unittest.TestCase):
    def setUp(self):
        records={'A':dict(head='',body='A long-term trend was observed at 12 sites.'),'B':dict(head='',body='A comparison at other sites suggested possible confounding.')}
        def doc(id):return dict(run=id,model='model',source_sha256=digest(records))
        r=dict(text='发现长期变化。',number=[],refs=[['A','A long-term trend was observed']])
        rows=[r,dict(r,text='研究涉及12处。',number=['12','12'],refs=[['A','observed at 12 sites']]),dict(r,text='存在变化。'),dict(r,text='S 确实如此。')]
        it=dict(claim='长期趋势受混杂影响',parts=[['趋势','A','A long-term trend'],['解释','B','suggested possible confounding']])
        self.b=dict(source=dict(records=records),body_rows=[1,2,3],writer=dict(doc('w'),rows=rows),readers=[dict(doc('q'),items=[it])],review=dict(doc('r'),rows_sha256=digest(rows),cores=[],issues=[]))
        self.vote=dict(kind='main',body='partial',lead='missing',detail=3,why='混杂',refs=[['B','suggested possible confounding']])
        self.b['second']=dict(run='v',model='new',questions_sha256=digest(questions(self.b)),assessments={'R1.1':self.vote})
    def report(self):return plan(self.b)
    def slots(self):return set(self.report()['selected'])
    def suggest(self,n=1,text='发现趋势，但可能存在混杂。',**kwargs):
        x=dict(row=n,text=text,refs=[['B','suggested possible confounding']],number=[]);x.update(kwargs)
        return propose(self.b,dict(plan_sha256=digest(plan(self.b)),run='ed',updates=[x]))
    def refresh(self):self.b['second']['questions_sha256']=digest(questions(self.b))
    def test_reader(self):self.assertEqual(self.slots(),{1,3})
    def test_covered(self):
        self.vote.update(lead='covered',body='full');self.assertFalse(self.slots())
    def test_lead_only(self):
        self.vote['body']='full';self.assertEqual(self.slots(),{1})
    def test_detail_only(self):
        self.vote.update(kind='result',lead='skip',detail=2);self.assertEqual(self.slots(),{2})
    def test_condition(self):
        self.vote.update(kind='limit',detail=0);self.assertEqual(self.slots(),{3})
    def test_secondary(self):
        self.vote.update(kind='minor');self.assertFalse(self.slots())
    def test_reject(self):
        self.vote.update(kind='reject');self.assertFalse(self.slots())
    def test_bad_excerpt(self):
        self.vote['refs'][0][1]='not in the paper';self.assertFalse(self.slots())
    def test_unverified_note(self):
        self.b['readers'][0]['items'][0]['parts'][0][2]='not present';self.refresh();self.assertFalse(self.slots())
    def test_disjoint(self):
        self.b['readers'][0]['items'][0]['parts'][1]=['new','A','A long-term trend']
        self.refresh();self.assertFalse(self.slots())
    def test_vote_complete(self):
        self.b['second']['assessments']={};self.assertRaises(ValueError,self.report)
    def test_first(self):
        self.vote['kind']='reject';self.b['review']['issues']=[dict(row=2,kind='focus',refs=[['B','suggested possible confounding']],why='遗漏')]
        self.assertEqual(self.slots(),{1,2})
    def test_citation(self):
        self.vote['kind']='minor';self.b['review']['issues']=[dict(row=2,kind='citation',refs=[],why='表头')]
        self.assertEqual(self.slots(),{2})
    def test_conflict(self):
        self.b['readers'].append(dict(self.b['readers'][0],run='q2'))
        self.b['second']['assessments']['R2.1']=dict(self.vote,kind='reject')
        self.refresh();self.assertFalse(self.slots())
    def test_bad_location(self):
        self.vote['detail']=4;self.assertRaises(ValueError,self.report)
    def test_document(self):
        self.b['writer']['rows'][0]['text']='变动';self.assertRaises(ValueError,self.report)
    def test_review_identity(self):
        self.b['second']['run']='w';self.assertRaises(ValueError,self.report)
    def test_stale_vote(self):
        self.b['second']['questions_sha256']='stale';self.assertRaises(ValueError,self.report)
    def test_readers_distinct(self):
        self.b['readers'][0]['run']='w';self.assertRaises(ValueError,self.report)
    def test_missing_id(self):
        self.b['second']['model']='';self.assertRaises(ValueError,self.report)
    def test_private(self):
        self.b['review']['private']='SECRET';self.assertNotIn('SECRET',str(questions(self.b)))
        self.assertNotIn('确实如此',str(questions(self.b)))
    def test_length(self):
        r=self.suggest(text='测'*99)
        self.assertEqual(r['length']['excess'],9);self.assertEqual(len(r['rows'][0]['text']),99)
        self.assertFalse(r['approved']);self.assertTrue(r['warnings'])
    def test_boundary(self):
        self.assertEqual(self.suggest(text='测'*90)['length']['excess'],0)
    def test_evidence_overrides_length(self):
        self.assertTrue(self.suggest(text='测'*99,refs=[['B','missing']])['changes'][0]['held'])
    def test_quantity(self):
        self.assertIn('new-number-unlocated',self.suggest(text='测量42个')['changes'][0]['held'])
    def test_outside(self):
        self.assertIn('outside-target',self.suggest(n=4)['changes'][0]['held'])
    def test_copy(self):
        b=copy.deepcopy(self.b)
        x=self.suggest()
        self.assertEqual(b,self.b);self.assertEqual(b['writer']['rows'][1:],x['rows'][1:])
    def test_earlier_vote(self):
        self.assertRaises(ValueError,propose,self.b,dict(run='v',plan_sha256=digest(self.report()),updates=[]))
    def test_pending(self):self.assertIn(3,self.suggest()['unedited_targets'])
    def test_no_automatic_approval(self):
        self.assertFalse(propose(self.b,dict(run='independent',plan_sha256=digest(self.report()),updates=[]))['approved'])
if __name__=='__main__':unittest.main()
