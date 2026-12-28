"""Public, pure ESPN NBA free-agent request preview; no authentication or HTTP calls."""
PLATFORM_VERSION="39d8c12d1154b14e46ace36ecf2ecb81603e7f7b"
SOURCE_SHA256="0df291887dc2aef3c3f6a331bbfeeac4d0b57900e51bb31a448567194de35711"

def preview(*, league_id,season,team_id,period,add_player_id,drop_player_id,bid=0):
    ids=(league_id,season,team_id,period,add_player_id,drop_player_id)
    if any(type(x) is not int or x<=0 for x in ids) or add_player_id==drop_player_id or type(bid) is not int or bid!=0:
        raise ValueError("Exact distinct player pair, immediate zero-FAAB acquisition only")
    return {"method":"POST","path":f"/apis/v3/games/fba/seasons/{season}/segments/0/leagues/{league_id}/transactions/",
            "params":{"platformVersion":PLATFORM_VERSION},
            "headers":{"Accept":"application/json","Content-Type":"application/json","X-Fantasy-Platform":"espn-fantasy-web","X-Fantasy-Source":"kona"},
            "body":{"isLeagueManager":False,"teamId":team_id,"type":"FREEAGENT","scoringPeriodId":period,
                    "executionType":"EXECUTE","items":[{"playerId":add_player_id,"type":"ADD","toTeamId":team_id},
                    {"playerId":drop_player_id,"type":"DROP","fromTeamId":team_id}]},
            "preview_only":True,"provider_live_acceptance":"unverified"}
