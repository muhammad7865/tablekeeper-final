"""Stage 4 integration tests: closure replans and series amendments.

Run against a live service:  BASE_URL=http://127.0.0.1:8101 python -m unittest discover -s tests
"""
from __future__ import annotations

import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from test_api import ADA, BOB, call, fixture, local, new_key
from test_stage3 import MGR, S3, policy, s3_fixture


class S4(S3):
    def window(self, hhmm_from="18:00", hhmm_to="23:00", date_text=None):
        tz = ZoneInfo("Europe/Berlin")
        day = date.fromisoformat(date_text or self.date)

        def inst(hhmm):
            h, m = int(hhmm[:2]), int(hhmm[3:])
            return datetime(day.year, day.month, day.day, h, m, tzinfo=tz).isoformat()

        return inst(hhmm_from), inst(hhmm_to)

    def replan(self, table_id="t_2", window=None, token=None, key=None, body=None):
        f, t = window or self.window()
        payload = body if body is not None else {"table_id": table_id, "from": f, "to": t}
        return call("POST", "/restaurants/r_anker/replans", body=payload,
                    token=token or self.mgr, key=key or new_key())

    def apply(self, plan_id, token=None, key=None):
        return call("POST", f"/restaurants/r_anker/replans/{plan_id}/apply", body={},
                    token=token or self.mgr, key=key or new_key())

    def reservation(self, ref):
        return call("GET", f"/reservations/{ref}", token=self.ada)[1]


class TestReplanPreview(S4):
    def test_auth_and_validation(self):
        f, t = self.window()
        body = {"table_id": "t_2", "from": f, "to": t}
        self.assertError(call("POST", "/restaurants/r_anker/replans", body=body, key=new_key()),
                         401, "unauthenticated")
        self.assertError(self.replan(token=self.ada), 403, "forbidden")
        self.assertError(call("POST", "/restaurants/nope/replans", body=body, token=self.mgr,
                              key=new_key()), 404, "not_found")
        self.assertError(call("POST", "/restaurants/r_anker/replans", body=body,
                              token=self.mgr), 400, "missing_idempotency_key")
        self.assertError(self.replan(table_id="t_9"), 404, "not_found")
        for bad in ({"table_id": "t_2", "from": t, "to": f},
                    {"table_id": "t_2", "from": f, "to": f},
                    {"table_id": "t_2", "from": "2026-09-28T18:00:00", "to": t},
                    {"table_id": "t_2", "from": "nonsense", "to": t},
                    {"table_id": "t_2", "from": f}):
            self.assertError(self.replan(body=bad), 422, "validation_failed")

    def test_empty_plan_and_revision(self):
        s, plan = self.replan()
        self.assertEqual(s, 201, plan)
        self.assertEqual(plan["assignments"], [])
        self.assertEqual((plan["moved_count"], plan["unused_seats"], plan["restaurant_revision"]),
                         (0, 0, 0))
        self.ok_book()
        s, plan2 = self.replan(window=self.window("12:00", "13:00"))
        self.assertEqual((plan2["restaurant_revision"], plan2["assignments"]), (1, []))

    def test_minimal_move_and_ranks(self):
        a = self.ok_book(table_id="t_2", party_size=4)
        s, plan = self.replan("t_2")
        self.assertEqual(s, 201, plan)
        self.assertEqual(plan["assignments"],
                         [{"reference": a["reference"], "table_ids": ["t_3"], "changed": True}])
        self.assertEqual((plan["moved_count"], plan["unused_seats"]), (1, 2))
        # nothing changed by preview
        self.assertEqual(self.reservation(a["reference"])["table_ids"], ["t_2"])
        self.assertEqual(self.replan("t_2")[1]["restaurant_revision"], 1)

    def test_unaffected_table_closure_keeps_booking(self):
        a = self.ok_book(table_id="t_2")
        s, plan = self.replan("t_3")
        self.assertEqual(plan["assignments"],
                         [{"reference": a["reference"], "table_ids": ["t_2"], "changed": False}])
        self.assertEqual(plan["moved_count"], 0)

    def test_no_feasible(self):
        self.ok_book(table_id="t_3", party_size=6)
        self.ok_book(table_id="t_2", party_size=4)
        s, plan = self.replan("t_3")
        self.assertError((s, plan), 409, "no_feasible_plan")

    def test_boundaries_half_open(self):
        a = self.ok_book(table_id="t_2", at="19:00")  # 19:00-20:30
        f, t = self.window("20:30", "22:00")
        s, plan = self.replan(window=(f, t))
        self.assertEqual(plan["assignments"], [])
        f, t = self.window("17:00", "19:00")
        self.assertEqual(self.replan(window=(f, t))[1]["assignments"], [])
        f, t = self.window("17:00", "19:01")
        self.assertEqual(len(self.replan(window=(f, t))[1]["assignments"]), 1)

    def test_replay(self):
        self.ok_book()
        key = new_key()
        s1, p1 = self.replan(key=key)
        s2, p2 = self.replan(key=key)
        self.assertEqual((s1, s2, p1), (201, 200, p2))

    def test_accepted_terms_capacity(self):
        far = (date.fromisoformat(self.date) + timedelta(days=30)).isoformat()
        self.publish(policy(far, capacities={"t_1": 3, "t_2": 5, "t_3": 3}))
        a = self.ok_book(date_text=far, table_id="t_2", at="19:00", party_size=4)
        self.assertEqual(a["accepted_terms"]["policy_version"], 1)
        s, plan = self.replan("t_2", window=self.window(date_text=far))
        # t_3 has 3 seats under its terms, t_1 3 seats, t_1+t_2 closed: infeasible
        self.assertError((s, plan), 409, "no_feasible_plan")

    def test_planning_limit(self):
        tables = [{"id": f"t_{i}", "label": str(i), "capacity": 4} for i in range(1, 8)]
        fx = s3_fixture(tables=tables)
        fx["restaurants"][0]["combinable"] = []
        call("POST", "/_test/reset", body=fx)
        self.mgr = self.login(MGR["email"])
        self.assertError(self.replan("t_1"), 422, "planning_limit")


class TestReplanApply(S4):
    def booked_plan(self):
        a = self.ok_book(table_id="t_2", party_size=4)
        s, plan = self.replan("t_2")
        self.assertEqual(s, 201, plan)
        return a, plan

    def test_apply_effects(self):
        a, plan = self.booked_plan()
        key = new_key()
        s, res = self.apply(plan["plan_id"], key=key)
        self.assertEqual(s, 201, res)
        self.assertEqual(res["restaurant_revision"], plan["restaurant_revision"] + 1)
        got = res["reservations"][0]
        self.assertEqual((got["table_ids"], got["table_id"], got["revision"]), (["t_3"], "t_3", 2))
        self.assertEqual(got["accepted_terms"], a["accepted_terms"])
        self.assertEqual((got["starts_at"], got["ends_at"]), (a["starts_at"], a["ends_at"]))
        h = self.history(a["reference"])[1]["entries"]
        self.assertEqual(h[-1]["event"], "reassigned")
        self.assertEqual(h[-1]["plan_id"], plan["plan_id"])
        self.assertEqual(h[-1]["changes"], [{"field": "table_ids", "from": ["t_2"], "to": ["t_3"]}])
        self.assertEqual(h[-1]["revision"], 2)
        # replay: original response with 200, even after later changes
        self.ok_book(table_id="t_1", party_size=2, at="21:00")
        s2, again = self.apply(plan["plan_id"], key=key)
        self.assertEqual((s2, again), (200, res))
        # different key -> already applied
        self.assertError(self.apply(plan["plan_id"]), 409, "plan_already_applied")

    def test_closure_blocks_everything(self):
        self.booked_plan()
        a2 = self.ok_book(table_id="t_1", party_size=2, at="19:00")
        s, plan = self.replan("t_2")
        self.assertEqual(self.apply(plan["plan_id"])[0], 201)
        self.assertError(self.book(table_id="t_2", party_size=2, at="20:00"), 409, "table_unavailable")
        self.assertError(self.book(table_id=None, extra={"table_ids": ["t_1", "t_2"]},
                                   party_size=5, at="21:30"), 409, "table_unavailable")
        params = {"restaurant_id": "r_anker", "date": self.date, "party_size": "2",
                  "explain": "true"}
        s, av = call("GET", "/availability", params=params)
        slot = next(x for x in av["slots"] if x["starts_at_local"].endswith("T19:00"))
        self.assertNotIn("t_2", slot["available_table_ids"])
        ex = next(e for e in slot["explain"] if e["table_id"] == "t_2")
        self.assertEqual(ex["rules"][1], {"rule": "no_overlap", "holds": False})
        self.assertTrue(all("t_2" not in o["table_ids"] for o in slot["available_options"]))
        # amend onto the closed table and moves
        s, r = call("PATCH", f"/reservations/{a2['reference']}", token=self.ada,
                    body={"table_id": "t_2"})
        self.assertError((s, r), 409, "table_unavailable")
        self.assertError(call("POST", "/reservation-moves", token=self.ada, key=new_key(),
                              body={"moves": [{"reference": a2["reference"], "table_id": "t_2"}]}),
                         409, "table_unavailable")
        # outside closure window still bookable
        self.assertEqual(self.book(table_id="t_2", party_size=2, at="18:00",
                                   date_text=(date.fromisoformat(self.date) + timedelta(days=1)).isoformat())[0], 201)

    def test_stale_and_errors(self):
        a, plan = self.booked_plan()
        self.ok_book(table_id="t_1", party_size=2, at="21:00")
        self.assertError(self.apply(plan["plan_id"]), 409, "stale_plan")
        self.assertError(self.apply("plan_nope"), 404, "not_found")
        self.assertError(self.apply(plan["plan_id"], token=self.ada), 403, "forbidden")
        self.assertError(call("POST", f"/restaurants/r_anker/replans/{plan['plan_id']}/apply",
                              body={}, key=new_key()), 401, "unauthenticated")
        self.assertEqual(self.reservation(a["reference"])["revision"], 1)

    def test_other_restaurant_closure_does_not_invalidate(self):
        fx = s3_fixture()
        other = dict(fx["restaurants"][0])
        other = {**other, "id": "r_two", "tables": [dict(t) for t in other["tables"]],
                 "manager_user_ids": ["u_mgr"], "combinable": []}
        fx["restaurants"].append(other)
        call("POST", "/_test/reset", body=fx)
        self.ada, self.mgr = self.login(ADA["email"]), self.login(MGR["email"])
        a, plan = self.booked_plan()
        f, t = self.window()
        s, res = call("POST", "/restaurants/r_two/replans", token=self.mgr, key=new_key(),
                      body={"table_id": "t_2", "from": f, "to": t})
        self.assertEqual(s, 201)
        self.assertEqual(call("POST", f"/restaurants/r_two/replans/{res['plan_id']}/apply",
                              body={}, token=self.mgr, key=new_key())[0], 201)
        self.assertEqual(self.apply(plan["plan_id"])[0], 201)

    def test_concurrent_applies(self):
        a, plan = self.booked_plan()
        results = []

        def go():
            results.append(self.apply(plan["plan_id"])[0])

        threads = [threading.Thread(target=go) for _ in range(5)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(sorted(results), [201, 409, 409, 409, 409])
        self.assertEqual(self.reservation(a["reference"])["revision"], 2)

    def test_pair_reassignment_and_series_member(self):
        a = self.ok_book(table_id=None, extra={"table_ids": ["t_1", "t_2"]}, party_size=6)
        s, ser = call("POST", "/series", token=self.ada, key=new_key(),
                      body={"anchor_reference": a["reference"], "count": 2, "interval_weeks": 1})
        self.assertEqual(s, 201, ser)
        s, plan = self.replan("t_1")
        self.assertEqual(s, 201, plan)
        self.assertEqual(plan["assignments"][0]["table_ids"], ["t_3"])
        self.assertEqual(self.apply(plan["plan_id"])[0], 201)
        got = call("GET", f"/series/{ser['series_id']}", token=self.ada)[1]
        self.assertEqual(got["revision"], 2)
        self.assertEqual([o["exception"] for o in got["occurrences"]], [False, False])
        self.assertEqual(got["occurrences"][0]["reservation"]["table_ids"], ["t_3"])
        self.assertEqual(got["occurrences"][1]["reservation"]["table_ids"], ["t_1", "t_2"])


class TestSeriesAmend(S4):
    def adopt(self, count=4, interval=1, **kw):
        b = self.ok_book(**kw)
        s, ser = call("POST", "/series", token=self.ada, key=new_key(),
                      body={"anchor_reference": b["reference"], "count": count,
                            "interval_weeks": interval})
        self.assertEqual(s, 201, ser)
        return ser

    def amend(self, ser, token=None, key=None, **fields):
        body = {"expected_revision": ser["revision"], "from_index": 1, "local_time": "20:00"}
        body.update(fields)
        return call("POST", f"/series/{ser['series_id']}/amend", body=body,
                    token=token or self.ada, key=key or new_key())

    def test_amend_basic(self):
        ser = self.adopt()
        s, res = self.amend(ser)
        self.assertEqual(s, 201, res)
        self.assertEqual(res["revision"], 2)
        times = [o["reservation"]["starts_at_local"][11:] for o in res["occurrences"]]
        self.assertEqual(times, ["19:00", "20:00", "20:00", "20:00"])
        self.assertEqual([o["reservation"]["revision"] for o in res["occurrences"]], [1, 2, 2, 2])
        self.assertTrue(all(o["exception"] is False for o in res["occurrences"]))
        ref = res["occurrences"][2]["reference"]
        e = self.history(ref)[1]["entries"]
        self.assertEqual([x["event"] for x in e], ["created", "changed"])
        self.assertEqual(e[1]["changes"], [{"field": "starts_at_local",
                                            "from": e[0]["changes"][1]["to"],
                                            "to": res["occurrences"][2]["reservation"]["starts_at_local"]}])
        self.assertEqual(self.replan()[1]["restaurant_revision"], 3)  # booking, adoption, amend

    def test_validation_and_stale(self):
        ser = self.adopt()
        self.assertError(call("POST", f"/series/{ser['series_id']}/amend", body={}, key=new_key()),
                         401, "unauthenticated")
        self.assertError(self.amend(ser, token=self.bob), 404, "not_found")
        self.assertError(call("POST", "/series/nope/amend", body={}, token=self.ada, key=new_key()),
                         404, "not_found")
        for fields in ({"expected_revision": 0}, {"expected_revision": True},
                       {"from_index": -1}, {"from_index": 4}, {"from_index": True},
                       {"from_index": "1"}, {"local_time": "24:00"}, {"local_time": "9:00"},
                       {"local_time": "20:60"}, {"local_time": 2000}, {"local_time": "20:00:00"}):
            self.assertError(self.amend(ser, **fields), 422, "validation_failed")
        self.assertError(self.amend(ser, expected_revision=7), 409, "stale_revision")
        self.assertEqual(self.amend(ser)[0], 201)
        self.assertError(self.amend(ser), 409, "stale_revision")

    def test_noop_and_skip_rules(self):
        ser = self.adopt()
        s, res = self.amend(ser, local_time="19:00")
        self.assertEqual((s, res["revision"]), (201, 1))
        self.assertEqual(res, call("GET", f"/series/{ser['series_id']}", token=self.ada)[1])
        r1 = ser["occurrences"][1]["reference"]
        call("PATCH", f"/reservations/{r1}", token=self.ada, body={"party_size": 3})  # exception
        r2 = ser["occurrences"][2]["reference"]
        call("POST", f"/reservations/{r2}/cancel", token=self.ada)
        cur = call("GET", f"/series/{ser['series_id']}", token=self.ada)[1]
        s, res = self.amend(cur)
        self.assertEqual(s, 201, res)
        o = res["occurrences"]
        self.assertEqual(o[1]["reservation"]["starts_at_local"][11:], "19:00")
        self.assertEqual(o[2]["reservation"]["starts_at_local"][11:], "19:00")
        self.assertEqual(o[3]["reservation"]["starts_at_local"][11:], "20:00")
        self.assertEqual([x["exception"] for x in o], [False, True, False, False])
        self.assertEqual(res["revision"], cur["revision"] + 1)

    def test_replay(self):
        ser = self.adopt()
        key = new_key()
        s1, r1 = self.amend(ser, key=key)
        ref = r1["occurrences"][1]["reference"]
        call("POST", f"/reservations/{ref}/cancel", token=self.ada)
        s2, r2 = self.amend(ser, key=key)
        self.assertEqual((s1, s2, r1), (201, 200, r2))

    def test_conflict_is_atomic(self):
        d0 = date.fromisoformat(self.date)
        ser = self.adopt(count=3)
        blocker = self.ok_book(token=self.bob, date_text=(d0 + timedelta(days=14)).isoformat(),
                               at="20:30", table_id="t_2")
        s, res = self.amend(ser)
        self.assertError((s, res), 409, "table_unavailable")
        cur = call("GET", f"/series/{ser['series_id']}", token=self.ada)[1]
        self.assertEqual(cur, ser)
        self.assertEqual(len(self.history(ser["occurrences"][1]["reference"])[1]["entries"]), 1)

    def test_nonoccupancy_precedence(self):
        d0 = date.fromisoformat(self.date)
        ser = self.adopt(count=3)
        self.ok_book(token=self.bob, date_text=(d0 + timedelta(days=7)).isoformat(),
                     at="20:30", table_id="t_2")  # occupancy conflict on index 1
        s, res = self.amend(ser, local_time="23:30")  # outside hours for every occurrence
        self.assertError((s, res), 422, "outside_opening_hours")

    def test_amend_adopts_policy_of_date(self):
        d0 = date.fromisoformat(self.date)
        self.publish(policy((d0 + timedelta(days=7)).isoformat(), reservation_duration_minutes=45))
        ser = self.adopt(count=2)
        s, res = self.amend(ser)
        self.assertEqual(s, 201, res)
        occ = res["occurrences"][1]["reservation"]
        self.assertEqual(occ["accepted_terms"]["policy_version"], 1)
        self.assertEqual(occ["ends_at"][11:16], "20:45")

    def test_closure_blocks_amend(self):
        d0 = date.fromisoformat(self.date)
        ser = self.adopt(count=2)
        day = (d0 + timedelta(days=7)).isoformat()
        f, t = self.window("20:00", "21:00", date_text=day)
        s, plan = self.replan("t_2", window=(f, t))  # occurrence 1 at 19:00-20:30 overlaps
        self.assertEqual(s, 201, plan)
        self.assertEqual(self.apply(plan["plan_id"])[0], 201)
        # occurrence now on t_3; closure on t_2 no longer matters
        self.assertEqual(self.amend(ser)[0], 409)  # stale: series revision moved
        cur = call("GET", f"/series/{ser['series_id']}", token=self.ada)[1]
        self.assertEqual(cur["occurrences"][1]["reservation"]["table_ids"], ["t_3"])
        s, res = self.amend(cur)
        self.assertEqual(s, 201, res)

    def test_concurrent_same_revision(self):
        ser = self.adopt()
        results = []

        def go(time):
            results.append(self.amend(ser, local_time=time)[0])

        threads = [threading.Thread(target=go, args=(t,)) for t in ("20:00", "20:30", "21:00")]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(sorted(results), [201, 409, 409])

    def test_import_stage3_shaped_export(self):
        ser = self.adopt()
        s, doc = call("GET", "/_test/export")
        state = doc["state"]
        for k in ("closures", "plans"):
            state.pop(k, None)
        for series in state["series"]:
            for occ in series["occurrences"]:
                occ.pop("scheduled_date", None)
        call("POST", "/_test/reset", body=fixture())
        self.assertEqual(call("POST", "/_test/import", body=doc)[0], 204)
        s, res = self.amend(ser)
        self.assertEqual(s, 201, res)
        self.assertEqual([o["reservation"]["starts_at_local"][11:] for o in res["occurrences"]],
                         ["19:00", "20:00", "20:00", "20:00"])
        self.assertEqual(res["occurrences"][3]["reservation"]["starts_at_local"][:10],
                         (date.fromisoformat(self.date) + timedelta(days=21)).isoformat())

    def test_roundtrip_with_closures_and_plans(self):
        a = self.ok_book(table_id="t_2")
        s, plan = self.replan("t_2")
        self.apply(plan["plan_id"])
        s, doc = call("GET", "/_test/export")
        call("POST", "/_test/reset", body=fixture())
        self.assertEqual(call("POST", "/_test/import", body=doc)[0], 204)
        self.assertError(self.book(table_id="t_2", party_size=2, at="20:00"), 409, "table_unavailable")
        self.assertError(self.apply(plan["plan_id"]), 409, "plan_already_applied")
        self.assertEqual(self.reservation(a["reference"])["table_ids"], ["t_3"])


if __name__ == "__main__":
    unittest.main()
