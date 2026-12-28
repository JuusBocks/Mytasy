"""Reference single-request orchestration; callers supply authenticated private adapter.

The public runner never invokes this. It is an integration/test seam for a private
operator following the setup and validation guide. No live endpoint is called here.
"""
import time
from .approval_gate import canonical_digest
from .freeagent_contract import preview


def execute_claim(gate, code, claim, *, read_preflight, post_once, readback, clock=time.time):
    if claim.get('execute') is not True or claim.get('status')!='processing':
        return 'no_action'
    plan=claim['plan']; digest=claim['digest']
    if canonical_digest(plan)!=digest or clock()>=claim['expires']:
        return 'no_action'
    # Reserve before doing work; a concurrent replay may not alter the processing state.
    if not gate.reserve_execution(code,digest,now=clock()):return 'no_action'
    try:
        request=preview(league_id=plan['league_id'],season=plan['season'],team_id=plan['team_id'],period=plan['period'],
                        add_player_id=plan['player_in'],drop_player_id=plan['player_out'],bid=plan['bid'])
        verified=read_preflight(plan)
        # The private adapter must freshly verify these material invariants and exact identity.
        fields=('same_account','exact_pair','free_agent','drop_allowed','daily_capacity','legal_roster','lock_open','official_health','gain_still_positive')
        if any(verified.get(x) is not True for x in fields) or verified.get('plan_digest')!=digest or clock()>=claim['expires']:
            gate.finish(code,digest,'held');return 'held'
        before=dict(verified['slots']); expected=dict(before)
        if plan['player_out'] not in expected or plan['player_in'] in expected:
            gate.finish(code,digest,'held');return 'held'
        expected.pop(plan['player_out']);expected[plan['player_in']]=12
        adds=verified['season_adds']; spent=verified['faab_spent']
        if any(type(v) is not int or v<0 for v in (adds,spent)):
            raise ValueError('Invalid counter')
    except (KeyError,TypeError,ValueError,RuntimeError,OSError):
        gate.finish(code,digest,'held');return 'held'
    if clock()>=claim['expires']:
        gate.finish(code,digest,'held');return 'held'
    response=None
    try:
        # Only one combined request. The private transport must not retry or split it.
        response=post_once(plan,request)
    except Exception:
        pass
    result='uncertain'
    try:
        actual=readback(plan)
        if (response in (None,'EXECUTED') and actual.get('same_account') is True and
            actual.get('slots')==expected and actual.get('season_adds')==adds+1 and actual.get('faab_spent')==spent):
            result='applied'
    except (TypeError,ValueError,RuntimeError,OSError):
        pass
    gate.finish(code,digest,result)
    return result
