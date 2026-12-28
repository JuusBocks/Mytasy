from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
import unittest
from mytasy.approval_gate import ApprovalGate
from mytasy.acquisition_executor import execute_claim

class ReferenceExecution(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);self.gate=ApprovalGate(Path(t.name)/'cards.db')
        self.id={'sender':'a','chat':'b','message':'c'};self.plan={'league_id':1,'season':2027,'team_id':2,'period':1,'player_in':3,'player_out':4,'bid':0}
        digest=self.gate.issue(code='x',account='synthetic',plan=self.plan,expires=20,now=10,**self.id)
        self.claim=self.gate.decide(code='x',approve=True,update_id='one',now=11,**self.id)
        self.pre=Mock(return_value={**{k:True for k in ('same_account','exact_pair','free_agent','drop_allowed','daily_capacity','legal_roster','lock_open','official_health','gain_still_positive')},'plan_digest':digest,'slots':{4:12,5:0},'season_adds':5,'faab_spent':0})
        self.post=Mock(return_value='EXECUTED');self.read=Mock(return_value={'same_account':True,'slots':{3:12,5:0},'season_adds':6,'faab_spent':0})
    def run_claim(self,claim=None,clock=lambda:11):
        return execute_claim(self.gate,'x',self.claim if claim is None else claim,read_preflight=self.pre,post_once=self.post,readback=self.read,clock=clock)
    def test_one_call_independent_readback(self):
        self.assertEqual(self.run_claim(),'applied');self.post.assert_called_once();repeat=self.gate.decide(code='x',approve=True,update_id='two',now=12,**self.id);self.assertEqual(self.run_claim(repeat),'no_action');self.assertEqual(self.run_claim(),'no_action');self.post.assert_called_once()
    def test_unchanged_or_partial_readback_uncertain(self):
        self.read.return_value['slots']={4:12,5:0};self.assertEqual(self.run_claim(),'uncertain');self.post.assert_called_once()
    def test_expired_no_call(self):
        self.assertEqual(self.run_claim(clock=lambda:21),'no_action');self.post.assert_not_called()
    def test_bad_daily_cap_no_call(self):
        self.pre.return_value['daily_capacity']=False;self.assertEqual(self.run_claim(),'held');self.post.assert_not_called()

if __name__=='__main__':unittest.main()
