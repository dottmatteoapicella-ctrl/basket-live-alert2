"""Bounded-by-existing-budget result pagination, without guessing match identity."""
def next_page(state, dates):
    dates = sorted(set(dates), reverse=True)
    page = state.get("finished_page") or {}
    day = page.get("day")
    offset = page.get("offset", 0)
    if day not in dates or not isinstance(offset, int) or offset < 0:
        return dates[0], 0
    return day, offset

def advance(state, dates, day, offset, rows, pending):
    dates = sorted(set(dates), reverse=True)
    wanted = {str(r["game_code"]) for r in pending if r.get("game_code") is not None and not r.get("finalized")}
    received = {str(r["code"]) for r in rows if isinstance(r, dict) and r.get("code") is not None}
    print("BASKET_RECOVERY_CODES:", "wanted", len(wanted), "received", len(received), "overlap", len(wanted & received))
    if len(rows) >= 100:
        state["finished_page"] = {"day": day, "offset": offset + 100}
    else:
        state["finished_page"] = {"day": dates[(dates.index(day)+1) % len(dates)], "offset": 0}

def target(state, pending):
    import re
    attempts = state.setdefault("target_attempts", {})
    codes = {}
    for row in pending:
        code = str(row.get("game_code") or "")
        if not row.get("finalized") and re.fullmatch(r"[A-Za-z0-9_-]+", code):
            created = str(row.get("created_at") or "")
            codes[code] = min(codes.get(code, created), created)
    for code in list(attempts):
        if code not in codes:
            del attempts[code]
    return min(codes, key=lambda c: (attempts.get(c, ""), codes[c], c), default=None)

def target_rows(payload, code):
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("Invalid targeted recovery payload")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("Invalid targeted recovery data")
    # The detail endpoint must identify the exact requested match.
    if str(data.get("code") or "") != code:
        print("SPORTSTATS targeted identity mismatch")
        return []
    return [data]
