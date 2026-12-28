import unittest
from mytasy.evidence_delta import apply,pack
class EvidenceDelta(unittest.TestCase):
    def test_exact_roundtrip(self):
        base={"research":{"players":[{"name":"Player A","notes":"x"*1000}],"decision":"hold"}}
        new={"research":{**base["research"],"decision":"review"}}
        packet=pack(base,new)
        self.assertEqual(apply(base,packet),new)
    def test_wrong_baseline_never_applied(self):
        base={"notes":"x"*1000,"decision":"hold"}
        new={**base,"decision":"review"}
        packet=pack(base,new)
        self.assertEqual(packet["mode"],"delta")
        with self.assertRaises(ValueError):apply({"notes":"changed"},packet)
