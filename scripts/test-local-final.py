from pathlib import Path
from copy import deepcopy
import json, unittest, runpy

api=runpy.run_path(str(Path(__file__).resolve().parents[1]/'.claude/skills/audit/scripts/audit-local-final.py'))
plan,resolve,digest=(api[i] for i in ('plan','resolve','digest'))

class LocalFinal(unittest.TestCase):
    def setUp(self):
        self.r=[['e','six switches and 11 trials']]
        self.p=dict(records={'e':dict(body='six switches and 11 trials 25 and 45% lower risk')},run='author',task='report',
                    first=[[['6次切换，',self.r],['11次试验。',self.r]],[['降低25%。',[['e','25 and 45% lower risk']]]]])
        self.v={'1.1':['K','keep',['e'],'first'],'1.2':['E','keep',['e'],'second'],'2.1':['O','keep',['e'],'optional']}
    def audit(self):
        return dict(votes=self.v,run='reviewer',model='x',input_sha256=digest(self.p))
    def go(self,*changes):
        a=self.audit()
        e=dict(run='editor',model='x',plan_sha256=digest(plan(self.p,a)),changes=list(changes))
        return resolve(self.p,a,e)
    def test_identity(self):
        x=self.go()
        self.assertEqual(x['rows'],self.p['first'])
        self.assertFalse(x['approved'])
        self.assertEqual(x['pending'],[])
    def test_binding(self):
        v=self.audit()
        self.p['task']='other'
        with self.assertRaises(ValueError):plan(self.p,v)
    def test_session(self):
        v=self.audit()
        v['run']='author'
        with self.assertRaises(ValueError):plan(self.p,v)
    def test_missing(self):
        self.v.pop('1.2')
        with self.assertRaises(ValueError):self.go()
    def test_unknown(self):
        self.v['1.1'][2]=['missing']
        with self.assertRaises(ValueError):self.go()
    def test_stale(self):
        a=self.audit()
        with self.assertRaises(ValueError):resolve(self.p,a,dict(model='x',run='e',plan_sha256='other'))
    def test_duplicate(self):
        c=['1.1','cite','',self.r,'proof']
        with self.assertRaises(ValueError):self.go(c,c)
    def test_protect(self):
        for op,txt,ref in [('replace','X',self.r),('remove','',[])]:
            z=self.go(['1.1',op,txt,ref,'alternative'])
            self.assertEqual(z['rows'],self.p['first'])
            self.assertEqual(z['pending'],[1])
            self.assertIsNone(z['checked_rows'][0])
    def test_quote(self):
        self.p['first'][0][0][1]=[['e','unrelated quote']]
        self.assertEqual(self.go()['pending'],[1])
        self.v['1.1'][1]='cite'
        z=self.go(['1.1','cite','',self.r,'supply missing support'])
        self.assertEqual(z['pending'],[])
        self.assertEqual(z['rows'][0][0][0],'6次切换，')
    def test_cite_no_rewrite(self):
        with self.assertRaises(ValueError):self.go(['1.1','cite','modified',self.r,'why'])
    def test_correction(self):
        self.v['1.1'][1]='fix'
        self.assertEqual(self.go()['pending'],[1])
        z=self.go(['1.1','replace','六次切换，',self.r,'fix error'])
        self.assertEqual(z['rows'][0][1],self.p['first'][0][1])
        self.assertEqual(z['pending'],[])
        self.assertTrue(z['warnings'])
    def test_change_number(self):
        self.v['1.2'][1]='fix'
        self.assertEqual(self.go(['1.2','replace','12次。',self.r,'bad value'])['pending'],[1])
    def test_conflict(self):
        self.v['1.1'][1]='unsupported'
        self.assertEqual(self.go(['1.1','cite','',self.r,'still disputed'])['pending'],[1])
    def test_confirm_core(self):
        self.v['1.1'][1]='unsupported'
        x=self.go(['1.1','remove','',[],'unresolvable'])
        self.assertEqual(len(x['rows'][0]),1)
        self.assertEqual(x['pending'],[1])
    def test_empty(self):
        self.v['2.1'][1]='unsupported'
        x=self.go(['2.1','remove','',[],'unresolvable'])
        self.assertEqual(x['rows'],self.p['first'])
        self.assertEqual(x['pending'],[2])
    def test_bad_location(self):
        with self.assertRaises(ValueError):self.go(['8.1','remove','',[],'why'])
    def test_missing_reason(self):
        with self.assertRaises(ValueError):self.go(['1.1','cite','',self.r,' '])
    def test_unedited(self):
        self.p['first'][0][1][1]=[]
        self.assertEqual(self.go()['pending'],[1])
    def test_scope(self):
        self.p['first'][0][1][0]='不支持100次。'
        self.assertEqual(self.go()['pending'],[1])
    def test_remove_final(self):
        self.v['1.2'][1]='unsupported'
        self.assertEqual(self.go(['1.2','remove','',[],'wrong'])['pending'],[1])
    def test_copy(self):
        p=deepcopy(self.p)
        self.go(['1.1','cite','',self.r,'why'])
        self.assertEqual(self.p,p)
if __name__=='__main__':unittest.main()
