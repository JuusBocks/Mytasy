"""Bounded read-only peer acquisition evidence, separate from roster optimization."""
from datetime import datetime, timedelta, timezone
import unicodedata
from .projection import project

LIMIT = 20
WINDOW = 7

def clean(s):
    return ' '.join(''.join(c for c in str(s or '') if not unicodedata.category(c).startswith('C')).split())[:100]

def integer(v):
    if isinstance(v,bool): return None
    try: return int(v) if str(v).isdigit() else None
    except (TypeError,ValueError): return None

def event_time(row):
    for key in ('processDate','executionDate','executedDate','proposedDate'):
        v = row.get(key)
        if isinstance(v,(int,float)) and not isinstance(v,bool) and v>0:
            try:return datetime.fromtimestamp(v/1000,timezone.utc).isoformat(), key
            except (ValueError,OverflowError,OSError):pass
    return None, None

def compact_transactions(rows, current, now):
    # No private member identities, proposed claims, or unexecuted transactions.
    events={}; uncertain=0; oldest=None
    for row in rows:
        if not isinstance(row,dict):continue
        timestamp,basis=event_time(row)
        if timestamp:
            t=datetime.fromisoformat(timestamp)
            if t>now:continue
            oldest=min(t,oldest) if oldest else t
        if row.get('status')!='EXECUTED':continue
        # Trades, lineup moves, commissioner moves and IR are not acquisitions.
        if row.get('type') not in ('ADD','DROP','WAIVER','ADD_DROP','WAIVER_CLAIM','FREE_AGENT','FREEAGENT'):continue
        period=integer(row.get('scoringPeriodId'))
        if timestamp:
            if t < now-timedelta(days=WINDOW):continue
        elif period is None or not current-WINDOW+1<=period<=current:
            continue
        eid=row.get('id') or row.get('transactionId')
        tid=integer(row.get('teamId'))
        if not isinstance(eid,(str,int)) or not str(eid) or tid is None:
            uncertain+=1;continue
        adds=[];drops=[]
        for item in row.get('items',[]):
            pid=integer(item.get('playerId'))
            if pid is None:continue
            if item.get('type') in ('ADD','WAIVER','CLAIM'):adds.append(pid)
            elif item.get('type')=='DROP':drops.append(pid)
        if not (adds or drops):uncertain+=1;continue
        value={'id':clean(eid),'team_id':tid,'kind':row.get('type'),
               'transaction_time':timestamp,'time_basis':basis,'period':period,'adds':sorted(set(adds)),'drops':sorted(set(drops))}
        if value['id'] in events and events[value['id']]!=value:
            uncertain+=1;continue
        events[value['id']]=value
    data=sorted(events.values(),key=lambda x:(x['transaction_time'] or '',x['period'] or 0,x['id']),reverse=True)
    # ESPN response is reused. Do not claim exhaustive retention or perfect history.
    return {'events':data[:LIMIT],'returned_events':len(data),'truncated':len(data)>LIMIT,
            'incomplete_rows':uncertain,'oldest_returned_timestamp':oldest.isoformat() if oldest else None,
            'scope':'past 7 days of league-visible executed transactions returned by ESPN; completeness not guaranteed'}

def collect_peer_players(base, peer_events, converter):
    wanted={p for event in peer_events.get('events',[]) for p in event['adds']+event['drops']}
    result={}
    for team in base.get('teams',[]):
        for entry in (team.get('roster') or {}).get('entries',[]):
            pid=integer(entry.get('playerId'))
            if pid not in wanted:continue
            try:
                pool=entry['playerPoolEntry'];p=converter(pool['player'],pool.get('status'))
                if p['id']==pid:result[pid]=p
            except (TypeError,ValueError,KeyError):pass
    return result

def analyze(snapshot, matchup, now):
    recent=snapshot.get('competitor_activity')
    available=bool(recent)
    recent=recent or {'events':[], 'scope':'No verified recent transaction feed'}
    peers={int(t['id']):t for t in snapshot['standings']}
    mine=matchup.my_team
    counts=[]
    for tid,t in sorted(peers.items()):
        c=t.get('transactions') or {}
        count=integer(c.get('acquisitions'))
        counts.append({'team':clean(t['name']),'team_id':tid,'season_adds':count,
                       'faab_spent':integer(c.get('acquisitionBudgetSpent'))})
    known=[i['season_adds'] for i in counts if i['season_adds'] is not None]
    own=next((i for i in counts if i['team_id']==mine),None)
    people={int(k):p for k,p in snapshot.get('competitor_players',{}).items()}
    people.update(matchup.players)
    def player(pid):
        p=people.get(pid)
        if not p:return {'id':pid,'context':'Player unavailable in current roster/market snapshot'}
        out={'id':pid,'name':clean(p['name']),'health':p.get('health')}
        model=matchup.models.get(pid) if pid in matchup.players else project(p,snapshot['season'],matchup.weights)
        if pid in matchup.today_models:model=matchup.today_models[pid]
        days=range(matchup.current,(matchup.end or matchup.current)+1)
        scheduled=sum(1 for d in days for g in matchup.schedule.get(d,{}).get(p['nba_team'],())
                      if g.get('lockable') and not g.get('official') and not g.get('uncertain') and (g.get('start_ms') or 0)>now.timestamp()*1000)
        out['remaining_scheduled_games']=scheduled
        if model:
            out.update({'expected_minutes':round(model.minutes,1),'projected_ppg':round(model.mean,1),
                'role_signals':[clean(x) for x in model.evidence[:4]]})
        return out
    moves=[]
    for event in recent['events']:
        tid=event['team_id']
        if tid==mine or tid not in peers:continue
        a=[player(pid) for pid in event['adds']];d=[player(pid) for pid in event['drops']]
        signals=[]
        if a:
            if d and all('remaining_scheduled_games' in x for x in a+d):
                diff=sum(x['remaining_scheduled_games'] for x in a)-sum(x['remaining_scheduled_games'] for x in d)
                if diff>0:signals.append(f'{diff} more remaining scheduled games before lineup/health constraints')
            if d and all('projected_ppg' in x for x in a+d):
                diff=sum(x['projected_ppg']*x['remaining_scheduled_games'] for x in a)-sum(x['projected_ppg']*x['remaining_scheduled_games'] for x in d)
                signals.append(f'{diff:+.1f} projected gross remaining points before lineup constraints; not a realized or historical gain')
            if any(x.get('health') in ('OUT','INJURY_RESERVE','DOUBTFUL') for x in d):signals.append('possible injury replacement')
            if not signals:signals.append('candidate for role/upside or streaming research; motive unverified')
        moves.append({**event,'team':clean(peers[tid]['name']),'current_opponent':tid==matchup.opponent,
                      'adds':a,'drops':d,'possible_motives':signals})
    return {'status':'Unavailable' if not available else 'Partial' if recent.get('truncated') or recent.get('incomplete_rows') or recent.get('missing_periods') else 'Observations',
            'coverage':{k:v for k,v in recent.items() if k!='events'},
            'source':'ESPN mTransactions2, mTeam, roster & schedule; projection as of this review, never retroactive proof',
            'as_of':now.isoformat(),'own':own,'teams_with_known_counts':len(known),
            'league_top_season_adds':sorted(counts,key=lambda t:-(t['season_adds'] or 0))[:3],
            'opponent':next((i for i in counts if i['team_id']==matchup.opponent),None),
            'own_remaining':matchup.limits().get('remaining'),'limits_verified':matchup.limits().get('limits_verified'),
            'recent_peer_moves':moves}
