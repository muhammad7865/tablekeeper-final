"""Coordinator cross-check of the stage-4 replan planner against an independent brute force.

Usage: python3.12 planner_xcheck.py http://127.0.0.1:8110 [rounds] [seed]
Builds random restaurants (<=6 tables, <=4 declared pairs), books random bookings via the
API, previews a random closure, and compares the service's plan with an exhaustive optimum
computed here from the spec text (stage-4.md, "Among feasible plans minimize, in order").
"""
import datetime as dt
import itertools
import json
import random
import sys
import urllib.error
import urllib.request
import uuid
from zoneinfo import ZoneInfo

BASE = sys.argv[1].rstrip("/")
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 200
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else 1
TZ = ZoneInfo("Europe/Berlin")
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DUR = 90


def call(method, path, body=None, token=None, key=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    if key:
        req.add_header("Idempotency-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def login(email):
    s, b = call("POST", "/auth/login", {"email": email, "password": "correct horse"})
    assert s == 200, (s, b)
    return b["token"]


def overlaps(a0, a1, b0, b1):
    return a0 < b1 and b0 < a1


def run_round(rng, date):
    n_tables = rng.randint(2, 6)
    tables = [{"id": f"t_{i+1}", "label": str(i + 1), "capacity": rng.choice([2, 2, 4, 4, 6, 8])}
              for i in range(n_tables)]
    ids = [t["id"] for t in tables]
    all_pairs = list(itertools.combinations(ids, 2))
    rng.shuffle(all_pairs)
    pairs = [list(p) for p in all_pairs[:rng.randint(0, min(4, len(all_pairs)))]]
    rest = {"id": "r_x", "name": "X", "timezone": "Europe/Berlin", "slot_minutes": 30,
            "reservation_duration_minutes": DUR, "cancellation_cutoff_minutes": 120,
            "opening_hours": [{"weekday": d, "opens": "17:00", "closes": "23:30"} for d in WEEKDAYS],
            "tables": tables, "combinable": pairs, "manager_user_ids": ["u_ada"]}
    fixture = {"users": [{"id": "u_ada", "email": "ada@example.com", "password": "correct horse",
                          "display_name": "Ada"},
                         {"id": "u_bob", "email": "bob@example.com", "password": "correct horse",
                          "display_name": "Bob"}],
               "restaurants": [rest], "reservations": []}
    s, b = call("POST", "/_test/reset", fixture)
    assert s in (200, 204), (s, b)
    tok = login("bob@example.com")
    mgr = login("ada@example.com")
    cap = {t["id"]: t["capacity"] for t in tables}
    options = [[i] for i in ids] + [list(p) for p in pairs]
    opt_cap = [sum(cap[t] for t in o) for o in options]

    bookings = []  # (reference, table_ids, start_min, end_min, party)
    for _ in range(rng.randint(1, 9)):
        start = rng.choice(range(17 * 60, 22 * 60 + 1, 30))
        o = rng.choice(options)
        party = rng.randint(1, sum(cap[t] for t in o))
        body = {"restaurant_id": "r_x", "starts_at_local": f"{date}T{start//60:02d}:{start%60:02d}",
                "party_size": party, "table_ids": o}
        s, b = call("POST", "/reservations", body, tok, str(uuid.uuid4()))
        if s == 201:
            bookings.append((b["reference"], list(b["table_ids"]), start, start + DUR, party))

    closed = rng.choice(ids)
    c0 = rng.choice(range(17 * 60, 23 * 60, 30))
    c1 = rng.choice(range(c0 + 30, 24 * 60 + 1, 30))
    def inst(m):
        d = dt.date.fromisoformat(date)
        base = dt.datetime.combine(d, dt.time(0), tzinfo=TZ) + dt.timedelta(minutes=m)
        return base.isoformat()

    s, plan = call("POST", "/restaurants/r_x/replans",
                   {"table_id": closed, "from": inst(c0), "to": inst(c1)}, mgr, str(uuid.uuid4()))

    considered = sorted([b for b in bookings if overlaps(b[2], b[3], c0, c1)], key=lambda b: b[0])
    fixed = [b for b in bookings if not overlaps(b[2], b[3], c0, c1)]
    best = None
    best_assign = None
    choices = []
    for b in considered:
        ok = []
        for r, o in enumerate(options):
            if opt_cap[r] < b[4]:
                continue
            if closed in o:  # considered bookings all overlap the closure
                continue
            if any(set(o) & set(f[1]) and overlaps(b[2], b[3], f[2], f[3]) for f in fixed):
                continue
            ok.append(r)
        choices.append(ok)
    for combo in itertools.product(*choices):
        good = True
        for i in range(len(combo)):
            for j in range(i + 1, len(combo)):
                bi, bj = considered[i], considered[j]
                if set(options[combo[i]]) & set(options[combo[j]]) and overlaps(bi[2], bi[3], bj[2], bj[3]):
                    good = False
                    break
            if not good:
                break
        if not good:
            continue
        moved = sum(1 for k, r in enumerate(combo) if options[r] != considered[k][1])
        unused = sum(opt_cap[r] - considered[k][4] for k, r in enumerate(combo))
        key = (moved, unused, list(combo))
        if best is None or key < best:
            best, best_assign = key, combo

    if best is None:
        expected = ("409", "no_feasible_plan")
        got = (str(s), plan.get("error", {}).get("code") if isinstance(plan, dict) and isinstance(plan.get("error"), dict) else plan.get("error") if isinstance(plan, dict) else plan)
        return got == expected or (s == 409 and "no_feasible_plan" in json.dumps(plan)), (expected, s, plan, considered, fixed, options, closed, c0, c1)
    if s != 201:
        return False, ("expected 201", best, s, plan, considered, fixed, options, closed, c0, c1)
    exp_assign = [{"reference": considered[k][0], "table_ids": options[r],
                   "changed": options[r] != considered[k][1]} for k, r in enumerate(best_assign)]
    ok = (plan["assignments"] == exp_assign and plan["moved_count"] == best[0]
          and plan["unused_seats"] == best[1])
    return ok, (exp_assign, best, plan, considered, fixed, options, closed, c0, c1)


def main():
    rng = random.Random(SEED)
    date = (dt.datetime.now(TZ).date() + dt.timedelta(days=9)).isoformat()
    fails = 0
    nonempty = 0
    infeasible = 0
    for i in range(ROUNDS):
        ok, info = run_round(rng, date)
        if isinstance(info[0], tuple) and info[0] == ("409", "no_feasible_plan"):
            infeasible += 1
        elif ok and info[0]:
            nonempty += 1
        if not ok:
            fails += 1
            if fails <= 3:
                print("MISMATCH round", i, json.dumps(info, default=str)[:3000])
    print(f"rounds={ROUNDS} mismatches={fails} nonempty_plans={nonempty} infeasible={infeasible}")


if __name__ == "__main__":
    main()
