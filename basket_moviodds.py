"""Conservative MoviOdds fallback; disabled until shared quota is confirmed."""
import math
import re
from datetime import timedelta
import requests

LEAGUES={
    "greeceeliteleague":"greeceeliteleague",
    "turkeytb2l":"turkiyetb2l",
    "asiaasiacupqualificationprequalification2":"fibaasiacupprequalifiers",
}
ALIASES={"anagennisi":"asanagennisipetralonon","kronosagioudimitriou":"kronosagdimitriou",
         "komotini":"gaskomotini","koroivos":"asakoroivos","bayrampasa":"bayrampasabelediyespor"}

LIVE_DAILY_LIMIT = 8
LIVE_MARKET = "112"
LIVE_MAX_AGE = timedelta(seconds=90)
NBA_CITIES = {
    "atl": "Atlanta", "bos": "Boston", "bkn": "Brooklyn", "cha": "Charlotte",
    "chi": "Chicago", "cle": "Cleveland", "dal": "Dallas", "den": "Denver",
    "det": "Detroit", "gs": "Golden State", "gsw": "Golden State",
    "hou": "Houston", "ind": "Indiana", "la": "Los Angeles",
    "lac": "Los Angeles", "lal": "Los Angeles", "mem": "Memphis", "mia": "Miami",
    "mil": "Milwaukee", "min": "Minnesota", "no": "New Orleans", "nop": "New Orleans",
    "ny": "New York", "nyk": "New York", "okc": "Oklahoma City", "orl": "Orlando",
    "phi": "Philadelphia", "phx": "Phoenix", "pho": "Phoenix", "por": "Portland",
    "sac": "Sacramento", "sa": "San Antonio", "sas": "San Antonio",
    "tor": "Toronto", "uta": "Utah", "was": "Washington", "wsh": "Washington",
}


def daily_budget(state, now):
    budget = state.setdefault("moviodds_budget", {})
    day = now.date().isoformat()
    if budget.get("day") != day:
        budget.clear()
        budget.update(day=day, requests=0)
    return budget


def fetch_live_board(state, now, api_key, enabled, save):
    if not enabled or not api_key:
        return {}
    budget = daily_budget(state, now)
    if budget.get("blocked") or budget.get("live_requests", 0) >= LIVE_DAILY_LIMIT:
        print("BASKET_MOVIODDS_LIVE: budget_unavailable")
        return {}
    budget["live_requests"] = budget.get("live_requests", 0) + 1
    save(state)
    try:
        response = requests.get(
            "https://moviodds.com/odds", params={"sport": "basketball", "in_play": "1", "groups": LIVE_MARKET},
            headers={"X-API-Key": api_key, "Accept": "application/json"}, timeout=6, allow_redirects=False,
        )
        print("BASKET_MOVIODDS_LIVE: HTTP", response.status_code, "budget", budget["live_requests"])
        if response.status_code in (401, 403, 429):
            budget["blocked"] = True
            save(state)
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict):
                return data
    except (requests.RequestException, ValueError):
        print("BASKET_MOVIODDS_LIVE: unavailable")
    return {}


def live_price(board, match, scores, underdog, now, parse, key, team_key):
    """Return a fresh full-game in-play price for the exact alert score."""
    def timestamp(value):
        return parse(value) if isinstance(value, str) else None

    def league_key(label):
        league = key(label) if isinstance(label, str) else ""
        return "nba" if league == "usanba" else LEAGUES.get(league, league)

    league = league_key(match.get("league_name"))

    def side_key(value):
        if not isinstance(value, str):
            return ""
        parts = value.split(maxsplit=1)
        if league == "nba" and len(parts) == 2 and parts[0].lower() in NBA_CITIES:
            value = NBA_CITIES[parts[0].lower()] + " " + parts[1]
        return team_key(value)

    start = timestamp(match.get("start_at"))
    names = [side_key((match.get(side) or {}).get("name")) for side in ("home_team", "away_team")]
    matches = board.get("matches")
    if not isinstance(matches, list) or not league or not start or not all(names) or names[0] == names[1]:
        return None
    candidates = []
    for row in matches:
        if not isinstance(row, dict) or row.get("in_play") is not True or league_key(row.get("league")) != league:
            continue
        kickoff = timestamp(row.get("kickoff_utc"))
        row_names = [side_key(row.get(side)) for side in ("home", "away")]
        if kickoff and abs(start - kickoff) <= timedelta(minutes=30) and row_names in (names, names[::-1]):
            candidates.append((row, row_names))
    if len(candidates) != 1:
        return None
    row, row_names = candidates[0]
    score = row.get("score")
    expected = scores if row_names == names else scores[::-1]
    if row.get("stale") is True or not isinstance(score, str) or not re.fullmatch(r"[0-9]{1,3}-[0-9]{1,3}", score):
        return None
    if tuple(map(int, score.split("-"))) != tuple(expected):
        return None
    groups = row.get("group_status")
    group = groups.get(LIVE_MARKET) if isinstance(groups, dict) else None
    polled = timestamp(group.get("polled_at")) if isinstance(group, dict) else None
    if not polled or group.get("stale") is True or not timedelta(0) <= now - polled <= LIVE_MAX_AGE:
        return None
    quotes = row.get("quotes")
    if not isinstance(quotes, list):
        return None
    prices = {}
    for quote in quotes:
        if (not isinstance(quote, dict) or str(quote.get("group_id")) != LIVE_MARKET
                or quote.get("group_name") != "Game" or quote.get("line") != "To Win"
                or quote.get("phase") != "inplay" or quote.get("period")):
            continue
        side, price = side_key(quote.get("side")), quote.get("odds_dec")
        if (side not in names or side in prices or quote.get("suspended") is True
                or type(price) not in (int, float) or not math.isfinite(price) or price <= 1):
            return None
        prices[side] = price
    if len(prices) != 2:
        return None
    return prices[names[0 if underdog == "home" else 1]], polled


def collect(payload,now,parse,key):
    out={}
    for m in payload.get("matches",[]):
        if not isinstance(m,dict) or m.get("in_play") is not False or m.get("stale") is True: continue
        league=key(m.get("league"))
        if not league or any(x in league for x in ("ebasket","virtual","esport","3x3")): continue
        start,polled=parse(m.get("kickoff_utc")),parse(m.get("polled_at"))
        if not start or start<=now+timedelta(minutes=5) or not polled or not 0<=(now-polled).total_seconds()<=900: continue
        names=[key(m.get(k)) for k in ("home","away")]
        if not all(names) or names[0]==names[1]: continue
        prices={}
        for q in m.get("quotes") or []:
            if not isinstance(q,dict) or q.get("group_name")!="Game" or q.get("line")!="To Win" or q.get("suspended") is True or str(q.get("phase","")).lower() in ("live","inplay","in_play"): continue
            ts=parse(q.get("ts"))
            side=key(q.get("side"))
            if not ts or not 0<=(now-ts).total_seconds()<=7200 or ts>=start or side not in names: continue
            try: price=float(q.get("odds_dec"))
            except (TypeError,ValueError): continue
            if not math.isfinite(price) or price<=1: continue
            if side in prices and prices[side]!=price: prices={}; break
            prices[side]=price
        if len(prices)!=2 or prices[names[0]]==prices[names[1]]: continue
        if m.get("id") is None: continue
        out[str(m["id"])]=dict(league=league,names=names,prices=[prices[n] for n in names],start=start.isoformat(),captured=now.isoformat())
    return out

def favorite(match,state,parse,key):
    start=parse(match.get("start_at"))
    league=key(match.get("league_name"))
    names=[key((match.get(k) or {}).get("name")) for k in ("home_team","away_team")]
    if not start or not all(names) or names[0]==names[1]: return None
    target=LEAGUES.get(league,league)
    def alias(n): return ALIASES.get(n,n) if target in LEAGUES.values() else n
    names=list(map(alias,names))
    candidates=[]
    for r in state.get("moviodds_games",{}).values():
        kickoff,captured=parse(r["start"]),parse(r["captured"])
        if r["league"]!=target or not kickoff or not captured or captured>=min(start,kickoff) or abs((start-kickoff).total_seconds())>5400: continue
        rn=list(map(alias,r["names"]))
        if rn==names: prices=r["prices"]
        elif rn==names[::-1]: prices=r["prices"][::-1]
        else: continue
        candidates.append(prices)
    if len(candidates)!=1: return None
    h,a=candidates[0]
    return {"favorite":"home" if h<a else "away","prices":{"home":h,"away":a},"source":"moviodds"}

def refresh(state,now,parse,key,api_key,enabled,save):
    if not enabled or not api_key: return
    budget=daily_budget(state,now)
    last=parse(state.get("moviodds_last"))
    if budget.get("blocked") or budget["requests"]>=8 or (last and now-last<timedelta(hours=3)): return
    budget["requests"]+=1
    state["moviodds_last"]=now.isoformat()
    save(state)
    try:
        res=requests.get("https://moviodds.com/odds",params={"sport":"basketball"},headers={"X-API-Key":api_key,"Accept":"application/json"},timeout=25,allow_redirects=False)
        if res.status_code!=200:
            if res.status_code in (401,403,429): budget["blocked"]=True
            print("MoviOdds HTTP",res.status_code); save(state); return
        records=collect(res.json(),now,parse,key)
        cache=state.setdefault("moviodds_games",{})
        cache.update(records)
        state["moviodds_games"]={k:v for k,v in cache.items() if parse(v["start"]) and now-parse(v["start"])<timedelta(days=3)}
        print("MoviOdds valid prematch",len(records),"budget",budget["requests"])
    except (requests.RequestException,ValueError,TypeError): print("MoviOdds unavailable")
    save(state)
