import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from concurrent.futures import ThreadPoolExecutor
from mytasy.approval_gate import ApprovalGate


class ApprovalGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'cards.sqlite3'; self.gate=ApprovalGate(self.path)
        self.identity=dict(sender='test-user',chat='private-chat',message='test-message')
    def issue(self,code='old',plan=None,expires=20,now=10,**override):
        return self.gate.issue(code=code,account='fictional',plan=plan or {'add':11,'drop':12},expires=expires,now=now,**(self.identity|override))
    def decide(self,code='old',update_id='one',approve=True,now=11,**override):
        return self.gate.decide(code=code,update_id=update_id,approve=approve,now=now,**(self.identity|override))
    def test_duplicate_completed_after_new_card_and_restart(self):
        digest=self.issue(); self.assertTrue(self.decide()['execute']); self.assertTrue(self.gate.finish('old',digest,'applied'))
        self.issue('new',{'add':13,'drop':14},message='new-message'); self.gate=ApprovalGate(self.path)
        self.assertEqual(self.decide(update_id='two'),{'status':'applied','execute':False})
        self.assertEqual(self.decide(update_id='one'),{'status':'applied','execute':False})
        self.assertTrue(self.decide('new',message='new-message')['execute'])
    def test_expired_and_denied_do_not_execute(self):
        self.issue(); self.assertEqual(self.decide(now=20)['status'],'expired')
        self.issue('new',{'add':13,'drop':14},expires=40,now=21); self.assertEqual(self.decide('new',approve=False,now=22)['status'],'denied')
        self.assertFalse(self.decide('new',update_id='two',now=23)['execute']); self.assertFalse(self.decide(now=23,update_id='three')['execute'])
    def test_wrong_identity_cannot_claim(self):
        self.issue(); self.assertFalse(self.decide(sender='other')['execute']); self.assertFalse(self.decide(chat='other')['execute']); self.assertFalse(self.decide(message='other')['execute'])
        self.assertTrue(self.decide()['execute'])
    def test_crash_uncertainty_blocks_replay_and_replacement(self):
        digest=self.issue(); self.assertTrue(self.decide()['execute']); self.gate=ApprovalGate(self.path)
        self.assertFalse(self.decide(update_id='two')['execute']); self.assertTrue(self.gate.finish('old',digest,'uncertain'))
        with self.assertRaises(sqlite3.IntegrityError): self.issue('new',{'add':13,'drop':14})
    def test_concurrent_claims_only_once(self):
        self.issue()
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies=list(pool.map(lambda x:self.decide(update_id=str(x)),range(8)))
        self.assertEqual(sum(r['execute'] for r in replies),1)
    def test_plan_digest_unique_and_mutation_refused(self):
        self.issue()
        with self.gate.connect() as db: db.execute("UPDATE cards SET plan='{}' WHERE code='old'")
        with self.assertRaises(ValueError): self.decide()

if __name__=='__main__': unittest.main()
