"""Offline demonstration: exact approval, simulated verification, duplicate no-op."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from .approval_gate import ApprovalGate


def demo():
    with TemporaryDirectory() as temp:
        gate=ApprovalGate(Path(temp)/'approvals.db')
        identity={'sender':'fictional-user','chat':'fictional-private-chat','message':'fictional-message'}
        plan={'kind':'freeagent_add_drop','player_in':101,'player_out':102,'bid':0,'period':1}
        digest=gate.issue(code='00000001',account='fictional-league',plan=plan,expires=20,now=10,**identity)
        first=gate.decide(code='00000001',update_id='fictional-first',approve=True,now=11,**identity)
        # A real adapter would preflight and confirm independent ESPN readback here.
        # This is a deliberately fabricated provider response, not actual ESPN access.
        calls=int(first['execute'])
        if first['execute']:
            gate.finish('00000001',digest,'applied')
        restored=ApprovalGate(gate.file)
        repeat=restored.decide(code='00000001',update_id='fictional-repeat',approve=True,now=12,**identity)
        return {'mode':'offline simulation; no network, no account access, no real roster change',
                'proposal':plan,'first_approve':first['status'],'mock_provider_calls':calls,
                'repeat_after_restart':repeat,'total_mock_provider_calls':calls}

if __name__=='__main__':
    print(json.dumps(demo(),indent=2))
