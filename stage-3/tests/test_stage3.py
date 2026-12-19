"""Stage 3 integration tests: policies, explain, history, series, moves, upgrade.

Run against a live service:  BASE_URL=http://127.0.0.1:8099 python -m unittest discover -s tests
"""
from __future__ import annotations

import threading
import unittest
from datetime import date, datetime, timedelta

from test_api import (ADA, BOB, WEEKDAYS, all_week, booking_date, call, fixture,
                      local, new_key, restaurant, seeded)

MGR = {"id": "u_mgr", "email": "mgr@example.com", "password": "correct horse",
       "display_name": "Mgr"}


def s3_fixture(reservations=None, **rest_kwargs):
    rest = restaurant(**rest_kwargs)
    rest["manager_user_ids"] = ["u_mgr"]
    rest["combinable"] = [["t_1", "t_2"]]
    return fixture(users=[ADA, BOB, MGR], restaurants=[rest], reservations=reservations)


def policy(effective_from, **over):
    body = {
        "effective_from": effective_from,
        "slot_minutes": 30,
        "reservation_duration_minutes": 60,
        "cancellation_cutoff_minutes": 30,
        "opening_hours": all_week("17:00", "23:00"),
        "capacities": {"t_1": 3, "t_2": 5, "t_3": 7},
    }
    body.update(over)
    return body


class S3(unittest.TestCase):
    fixture_reservations = None

    def setUp(self):
        status, _ = call("POST", "/_test/reset", body=s3_fixture(self.fixture_reservations))
        self.assertEqual(status, 204)
        self.date = booking_date()
        self.ada = self.login(ADA["email"])
        self.bob = self.login(BOB["email"])
        self.mgr = self.login(MGR["email"])

    def login(self, email):
        status, body = call("POST", "/auth/login",
                            body={"email": email, "password": "correct horse"})
        self.assertEqual(status, 200, body)
        return body["token"]

    def assertError(self, response, status, code):
        actual_status, body = response
        actual_code = body.get("error", {}).get("code") if isinstance(body, dict) else None
        self.assertEqual((actual_status, actual_code), (status, code), body)

    def book(self, token=None, *, at="19:00", table_id="t_2", party_size=4,
             date_text=None, extra=None):
        body = {"restaurant_id": "r_anker", "starts_at_local": local(date_text or self.date, at),
                "party_size": party_size}
        if table_id is not None:
            body["table_id"] = table_id
        if extra:
            body.update(extra)
        return call("POST", "/reservations", body=body, token=token or self.ada, key=new_key())

    def ok_book(self, **kw):
        status, body = self.book(**kw)
        self.assertEqual(status, 201, body)
        return body

    def publish(self, body, token=None, key=None):
        return call("POST", "/restaurants/r_anker/policies", body=body,
                    token=token or self.mgr, key=key or new_key())

    def history(self, ref, token=None):
        return call("GET", f"/reservations/{ref}/history", token=token or self.ada)


class TestExplain(S3):
    def avail(self, **extra):
        params = {"restaurant_id": "r_anker", "date": self.date, "party_size": "4"}
        params.update(extra)
        return call("GET", "/availability", params=params)

    def test_plain_has_no_explain(self):
        status, body = self.avail()
        self.assertEqual(status, 200)
        self.assertTrue(all("explain" not in s for s in body["slots"]))

    def test_explain_shape(self):
        self.ok_book(table_id="t_2", at="19:00")
        status, body = self.avail(explain="true")
        self.assertEqual(status, 200)
        slot = next(s for s in body["slots"] if s["starts_at_local"].endswith("T19:00"))
        self.assertEqual([e["table_id"] for e in slot["explain"]], ["t_1", "t_2", "t_3"])
        t1, t2, t3 = slot["explain"]
        self.assertEqual(t1["rules"], [{"rule": "capacity", "holds": False},
                                       {"rule": "no_overlap", "holds": True}])
        self.assertEqual(t2["rules"], [{"rule": "capacity", "holds": True},
                                       {"rule": "no_overlap", "holds": False}])
        self.assertTrue(t3["available"])
        self.assertEqual(slot["available_table_ids"], ["t_3"])
        self.assertTrue(all(e["policy_version"] == 0 for e in slot["explain"]))

    def test_both_false(self):
        self.ok_book(table_id="t_1", party_size=2, at="19:00")
        status, body = self.avail(explain="true", party_size="3")
        slot = next(s for s in body["slots"] if s["starts_at_local"].endswith("T19:00"))
        self.assertEqual(slot["explain"][0]["rules"],
                         [{"rule": "capacity", "holds": False},
                          {"rule": "no_overlap", "holds": False}])

    def test_bad_explain_values(self):
        for value in ("false", "1", "", "TRUE", "yes"):
            self.assertError(self.avail(explain=value), 422, "validation_failed")

    def test_closed_day(self):
        status, _ = call("POST", "/_test/reset", body=s3_fixture(opening_hours=[]))
        status, body = self.avail(explain="true")
        self.assertEqual(body["slots"], [])

    def test_policy_changes_availability(self):
        status, p = self.publish(policy("2000-01-01", capacities={"t_1": 3, "t_2": 3, "t_3": 7}))
        self.assertEqual(status, 201, p)
        status, body = self.avail(explain="true")
        slot = body["slots"][0]
        self.assertEqual(slot["available_table_ids"], ["t_3"])
        self.assertEqual(slot["explain"][0]["policy_version"], 1)
        self.assertEqual(slot["starts_at_local"], f"{self.date}T17:00")


class TestPolicies(S3):
    def test_auth_order(self):
        self.assertError(call("POST", "/restaurants/r_anker/policies",
                              body=policy("2030-01-01"), key=new_key()), 401, "unauthenticated")
        self.assertError(call("POST", "/restaurants/nope/policies", body=policy("2030-01-01"),
                              token=self.mgr, key=new_key()), 404, "not_found")
        self.assertError(self.publish(policy("2030-01-01"), token=self.ada), 403, "forbidden")
        self.assertError(call("POST", "/restaurants/r_anker/policies", body=policy("2030-01-01"),
                              token=self.mgr), 400, "missing_idempotency_key")

    def test_versions_and_list(self):
        s, p1 = self.publish(policy("2031-01-01"))
        self.assertEqual((s, p1["policy_version"]), (201, 1))
        self.assertError(self.publish(policy("2031-01-01", slot_minutes=0)), 422, "validation_failed")
        s, p2 = self.publish(policy("2030-01-01"))
        self.assertEqual(p2["policy_version"], 2)
        status, body = call("GET", "/restaurants/r_anker/policies")
        self.assertEqual(status, 200)
        self.assertEqual([p["policy_version"] for p in body["policies"]], [1, 2])
        self.assertEqual(call("GET", "/restaurants/nope/policies")[0], 404)
        status, detail = call("GET", "/restaurants/r_anker")
        self.assertEqual(detail["reservation_duration_minutes"], 90)

    def test_replay_allocates_no_version(self):
        key = new_key()
        s1, b1 = self.publish(policy("2031-01-01"), key=key)
        s2, b2 = self.publish(policy("2031-01-01"), key=key)
        self.assertEqual((s1, s2), (201, 200))
        self.assertEqual(b1, b2)
        s3, b3 = self.publish(policy("2031-02-01"))
        self.assertEqual(b3["policy_version"], 2)
        self.assertError(self.publish(policy("2031-03-01"), key=key), 409, "idempotency_key_reuse")

    def test_validation(self):
        bad = [
            policy("2031-02-30"), policy("2031-1-01"), policy("x"),
            policy("2031-01-01", slot_minutes=True), policy("2031-01-01", slot_minutes=1441),
            policy("2031-01-01", reservation_duration_minutes=0),
            policy("2031-01-01", cancellation_cutoff_minutes=10081),
            policy("2031-01-01", cancellation_cutoff_minutes=-1),
            policy("2031-01-01", opening_hours=[{"weekday": "mon", "opens": "18:00", "closes": "19:00"},
                                                {"weekday": "mon", "opens": "20:00", "closes": "21:00"}]),
            policy("2031-01-01", opening_hours=[{"weekday": "mon", "opens": "19:00", "closes": "18:00"}]),
            policy("2031-01-01", capacities={"t_1": 2, "t_2": 4}),
            policy("2031-01-01", capacities={"t_1": 2, "t_2": 4, "t_3": 6, "t_4": 1}),
            policy("2031-01-01", capacities={"t_1": 2, "t_2": 4, "t_3": 101}),
            policy("2031-01-01", capacities={"t_1": 2, "t_2": 4, "t_3": True}),
        ]
        for body in bad:
            self.assertError(self.publish(body), 422, "validation_failed")
        incomplete = policy("2031-01-01")
        del incomplete["capacities"]
        self.assertError(self.publish(incomplete), 422, "validation_failed")
        s, ok = self.publish(policy("2031-01-01", unknown_field=1))
        self.assertEqual((s, ok["policy_version"]), (201, 1))

    def test_selection_and_terms(self):
        far = (date.fromisoformat(self.date) + timedelta(days=30)).isoformat()
        early = self.ok_book()
        self.assertEqual(early["revision"], 1)
        self.assertEqual(early["accepted_terms"]["policy_version"], 0)
        self.assertEqual(early["accepted_terms"]["reservation_duration_minutes"], 90)
        self.publish(policy(far, reservation_duration_minutes=45))
        # earlier date still policy 0; booking made before publication untouched
        status, again = call("GET", f"/reservations/{early['reference']}", token=self.ada)
        self.assertEqual(again, early)
        later = self.ok_book(date_text=far, at="19:00")
        self.assertEqual(later["accepted_terms"]["policy_version"], 1)
        self.assertEqual(later["ends_at"][11:16], "19:45")
        # same effective date: higher version wins
        self.publish(policy(far, reservation_duration_minutes=30))
        later2 = self.ok_book(date_text=far, at="20:00")
        self.assertEqual(later2["accepted_terms"]["policy_version"], 2)
        # policy capacities used for decisions
        self.assertError(self.book(date_text=far, at="21:00", table_id="t_1", party_size=4),
                         422, "party_exceeds_capacity")

    def test_past_effective_applies_without_editing(self):
        booking = self.ok_book()
        s, p = self.publish(policy("2000-01-01"))
        self.assertEqual(s, 201)
        s, decision = call("GET", f"/reservations/{booking['reference']}/decision", token=self.ada)
        self.assertEqual(decision["accepted_terms"]["policy_version"], 0)
        new = self.ok_book(table_id="t_3", at="21:00")
        self.assertEqual(new["accepted_terms"]["policy_version"], 1)

    def test_amend_adopts_new_policy(self):
        far = (date.fromisoformat(self.date) + timedelta(days=30)).isoformat()
        self.publish(policy(far, reservation_duration_minutes=45))
        b = self.ok_book()
        s, patched = call("PATCH", f"/reservations/{b['reference']}", token=self.ada,
                          body={"starts_at_local": local(far, "19:00")})
        self.assertEqual(s, 200, patched)
        self.assertEqual(patched["revision"], 2)
        self.assertEqual(patched["accepted_terms"]["policy_version"], 1)
        self.assertEqual(patched["ends_at"][11:16], "19:45")
        self.assertEqual(patched["reference"], b["reference"])

    def test_noop_patch(self):
        b = self.ok_book()
        s, r = call("PATCH", f"/reservations/{b['reference']}", token=self.ada,
                    body={"party_size": 4, "table_id": "t_2"})
        self.assertEqual((s, r), (200, b))
        s, h = self.history(b["reference"])
        self.assertEqual(len(h["entries"]), 1)

    def test_expected_revision(self):
        b = self.ok_book()
        ref = b["reference"]
        for bad in (0, -1, "1", True, 1.5, None):
            self.assertError(call("PATCH", f"/reservations/{ref}", token=self.ada,
                                  body={"expected_revision": bad, "party_size": 3}), 422,
                             "validation_failed")
        self.assertError(call("PATCH", f"/reservations/{ref}", token=self.ada,
                              body={"expected_revision": 2, "party_size": 99}), 409, "stale_revision")
        s, r = call("PATCH", f"/reservations/{ref}", token=self.ada,
                    body={"expected_revision": 1, "party_size": 3})
        self.assertEqual((s, r["revision"]), (200, 2))
        self.assertError(call("PATCH", f"/reservations/{ref}", token=self.ada,
                              body={"expected_revision": 1, "party_size": 2}), 409, "stale_revision")

    def test_concurrent_same_revision(self):
        b = self.ok_book()
        results = []

        def go(size):
            results.append(call("PATCH", f"/reservations/{b['reference']}", token=self.ada,
                                body={"expected_revision": 1, "party_size": size})[0])

        threads = [threading.Thread(target=go, args=(n,)) for n in (1, 2, 3, 4)]
        # party_size 4 is a no-op relative to the booking; use only real changes
        threads = threads[:3]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200, 409, 409])

    def test_cancel_revision(self):
        b = self.ok_book(date_text=(date.fromisoformat(self.date) + timedelta(days=3)).isoformat())
        s, c1 = call("POST", f"/reservations/{b['reference']}/cancel", token=self.ada)
        self.assertEqual((s, c1["revision"], c1["status"]), (200, 2, "cancelled"))
        s, c2 = call("POST", f"/reservations/{b['reference']}/cancel", token=self.ada)
        self.assertEqual(c2["revision"], 2)
        s, d = call("GET", f"/reservations/{b['reference']}/decision", token=self.ada)
        self.assertEqual((s, d["revision"]), (200, 2))
        self.assertEqual(set(d), {"reference", "revision", "accepted_terms"})

    def test_cutoff_uses_accepted_terms(self):
        # restaurant cutoff 120 min: a booking starting in 60 minutes is within cutoff
        status, _ = call("POST", "/_test/reset", body=s3_fixture(cancellation_cutoff_minutes=0))
        self.ada, self.mgr = self.login(ADA["email"]), self.login(MGR["email"])
        b = self.ok_book(date_text=self.date)
        far = (date.fromisoformat(self.date) + timedelta(days=60)).isoformat()
        self.publish(policy(far, cancellation_cutoff_minutes=10080))
        # old accepted cutoff (0) lets us amend even though new policy cutoff is huge
        s, r = call("PATCH", f"/reservations/{b['reference']}", token=self.ada,
                    body={"starts_at_local": local(far, "19:00")})
        self.assertEqual(s, 200, r)
        # now the accepted cutoff is 10080 minutes (7 days); start is far away -> still fine
        s, r2 = call("POST", f"/reservations/{b['reference']}/cancel", token=self.ada)
        self.assertEqual(s, 200)


class TestHistory(S3):
    def test_created_changed_cancelled(self):
        b = self.ok_book(date_text=(date.fromisoformat(self.date) + timedelta(days=3)).isoformat())
        ref = b["reference"]
        call("PATCH", f"/reservations/{ref}", token=self.ada,
             body={"table_id": "t_3", "party_size": 5})
        call("PATCH", f"/reservations/{ref}", token=self.ada, body={"party_size": 5})
        call("POST", f"/reservations/{ref}/cancel", token=self.ada)
        s, h = self.history(ref)
        self.assertEqual(s, 200)
        e = h["entries"]
        self.assertEqual([x["seq"] for x in e], [1, 2, 3])
        self.assertEqual([x["event"] for x in e], ["created", "changed", "cancelled"])
        self.assertEqual([c["field"] for c in e[0]["changes"]],
                         ["table_id", "starts_at_local", "party_size"])
        self.assertTrue(all(c["from"] is None for c in e[0]["changes"]))
        self.assertEqual(e[1]["changes"], [{"field": "table_id", "from": "t_2", "to": "t_3"},
                                           {"field": "party_size", "from": 4, "to": 5}])
        self.assertEqual(e[2]["changes"], [])
        self.assertEqual([x["revision"] for x in e], [1, 2, 3])
        self.assertTrue(all("accepted_terms" in x and "at" in x for x in e))

    def test_owner_only(self):
        b = self.ok_book()
        ref = b["reference"]
        self.assertError(self.history(ref, token=self.bob), 404, "not_found")
        self.assertError(self.history(ref, token=self.mgr), 404, "not_found")
        self.assertError(call("GET", f"/reservations/{ref}/history"), 404, "not_found")
        self.assertError(call("GET", f"/reservations/{ref}/decision"), 404, "not_found")
        self.assertError(self.history("NOPE1234"), 404, "not_found")

    def test_replay_records_nothing(self):
        key = new_key()
        body = {"restaurant_id": "r_anker", "table_id": "t_2",
                "starts_at_local": local(self.date, "19:00"), "party_size": 4}
        s, b = call("POST", "/reservations", body=body, token=self.ada, key=key)
        s2, b2 = call("POST", "/reservations", body=body, token=self.ada, key=key)
        self.assertEqual((s2, b2), (200, b))
        self.assertEqual(len(self.history(b["reference"])[1]["entries"]), 1)

    def test_pair_history(self):
        b = self.ok_book(table_id=None, extra={"table_ids": ["t_2", "t_1"]}, party_size=5)
        ref = b["reference"]
        self.assertEqual(b["table_ids"], ["t_1", "t_2"])
        e = self.history(ref)[1]["entries"][0]
        self.assertEqual(e["changes"][0], {"field": "table_ids", "from": None, "to": ["t_1", "t_2"]})
        # reversed pair is not an amendment
        s, r = call("PATCH", f"/reservations/{ref}", token=self.ada,
                    body={"table_ids": ["t_2", "t_1"]})
        self.assertEqual(r["revision"], 1)
        s, r = call("PATCH", f"/reservations/{ref}", token=self.ada,
                    body={"table_id": "t_3", "party_size": 4})
        self.assertEqual(s, 200, r)
        e = self.history(ref)[1]["entries"][1]
        self.assertEqual(e["changes"][0], {"field": "table_ids", "from": ["t_1", "t_2"], "to": ["t_3"]})


class TestSeries(S3):
    def series(self, anchor, count=3, interval=1, token=None, key=None):
        return call("POST", "/series", token=token or self.ada, key=key or new_key(),
                    body={"anchor_reference": anchor, "count": count, "interval_weeks": interval})

    def test_adopt(self):
        b = self.ok_book()
        s, body = self.series(b["reference"], count=4, interval=2)
        self.assertEqual(s, 201, body)
        self.assertEqual(body["revision"], 1)
        occ = body["occurrences"]
        self.assertEqual([o["index"] for o in occ], [0, 1, 2, 3])
        self.assertEqual(occ[0]["reference"], b["reference"])
        self.assertEqual(occ[0]["reservation"], b)
        d0 = date.fromisoformat(self.date)
        self.assertEqual(occ[2]["reservation"]["starts_at_local"],
                         f"{(d0 + timedelta(days=28)).isoformat()}T19:00")
        self.assertTrue(all(o["exception"] is False for o in occ))
        self.assertEqual(len({o["reference"] for o in occ}), 4)
        s, got = call("GET", f"/series/{body['series_id']}", token=self.ada)
        self.assertEqual(got, body)
        self.assertError(call("GET", f"/series/{body['series_id']}", token=self.bob), 404, "not_found")
        self.assertError(call("GET", f"/series/{body['series_id']}"), 404, "not_found")
        s, lst = call("GET", "/reservations", token=self.ada)
        self.assertEqual(len(lst["reservations"]), 4)
        h = self.history(occ[1]["reference"])[1]["entries"]
        self.assertEqual(h[0]["event"], "created")

    def test_errors(self):
        b = self.ok_book()
        self.assertError(call("POST", "/series", body={}, key=new_key()), 401, "unauthenticated")
        self.assertError(call("POST", "/series", token=self.ada,
                              body={"anchor_reference": b["reference"], "count": 3,
                                    "interval_weeks": 1}), 400, "missing_idempotency_key")
        for count, interval in ((1, 1), (13, 1), (True, 1), (3, 0), (3, 5), (3, True), ("3", 1), (None, 1)):
            self.assertError(call("POST", "/series", token=self.ada, key=new_key(),
                                  body={"anchor_reference": b["reference"], "count": count,
                                        "interval_weeks": interval}), 422, "validation_failed")
        self.assertError(self.series("NOPE1234"), 404, "not_found")
        self.assertError(self.series(b["reference"], token=self.bob), 404, "not_found")
        self.assertEqual(self.series(b["reference"])[0], 201)
        self.assertError(self.series(b["reference"]), 409, "already_in_series")

    def test_cancelled_anchor(self):
        b = self.ok_book(date_text=(date.fromisoformat(self.date) + timedelta(days=3)).isoformat())
        call("POST", f"/reservations/{b['reference']}/cancel", token=self.ada)
        self.assertError(self.series(b["reference"]), 409, "reservation_cancelled")

    def test_all_or_nothing(self):
        d0 = date.fromisoformat(self.date)
        blocker = self.ok_book(token=self.bob, date_text=(d0 + timedelta(days=14)).isoformat())
        b = self.ok_book()
        key = new_key()
        self.assertError(self.series(b["reference"], count=4, key=key), 409, "table_unavailable")
        s, lst = call("GET", "/reservations", token=self.ada)
        self.assertEqual(len(lst["reservations"]), 1)
        self.assertEqual(len(self.history(b["reference"])[1]["entries"]), 1)
        # key reusable after failure
        call("POST", f"/reservations/{blocker['reference']}/cancel", token=self.bob)
        self.assertEqual(self.series(b["reference"], count=4, key=key)[0], 201)

    def test_occurrence_uses_its_policy(self):
        d0 = date.fromisoformat(self.date)
        self.publish(policy((d0 + timedelta(days=7)).isoformat(), reservation_duration_minutes=45,
                            capacities={"t_1": 3, "t_2": 3, "t_3": 7}))
        b = self.ok_book()
        self.assertError(self.series(b["reference"]), 422, "party_exceeds_capacity")
        b2 = self.ok_book(table_id="t_3", at="21:00", party_size=3)
        s, body = self.series(b2["reference"], count=2)
        self.assertEqual(s, 201, body)
        self.assertEqual(body["occurrences"][1]["reservation"]["accepted_terms"]["policy_version"], 1)

    def test_exceptions_and_revision(self):
        d0 = date.fromisoformat(self.date)
        b = self.ok_book()
        s, body = self.series(b["reference"], count=3)
        sid = body["series_id"]
        r1, r2 = body["occurrences"][1]["reference"], body["occurrences"][2]["reference"]
        call("PATCH", f"/reservations/{r1}", token=self.ada, body={"party_size": 4})  # no-op
        self.assertEqual(call("GET", f"/series/{sid}", token=self.ada)[1]["revision"], 1)
        call("PATCH", f"/reservations/{r1}", token=self.ada, body={"party_size": 3})
        s, got = call("GET", f"/series/{sid}", token=self.ada)
        self.assertEqual(got["revision"], 2)
        self.assertEqual([o["exception"] for o in got["occurrences"]], [False, True, False])
        call("POST", f"/reservations/{r2}/cancel", token=self.ada)
        s, got = call("GET", f"/series/{sid}", token=self.ada)
        self.assertEqual(got["revision"], 3)
        self.assertEqual([o["exception"] for o in got["occurrences"]], [False, True, False])
        call("POST", f"/reservations/{r2}/cancel", token=self.ada)
        self.assertEqual(call("GET", f"/series/{sid}", token=self.ada)[1]["revision"], 3)
        # cancelling anchor leaves siblings confirmed
        call("POST", f"/reservations/{b['reference']}/cancel", token=self.ada)
        s, got = call("GET", f"/series/{sid}", token=self.ada)
        self.assertEqual(got["occurrences"][1]["reservation"]["status"], "confirmed")

    def test_replay(self):
        b = self.ok_book()
        key = new_key()
        s1, b1 = self.series(b["reference"], key=key)
        r1 = b1["occurrences"][1]["reference"]
        call("PATCH", f"/reservations/{r1}", token=self.ada, body={"party_size": 3})
        s2, b2 = self.series(b["reference"], key=key)
        self.assertEqual((s1, s2), (201, 200))
        self.assertEqual(b1, b2)


class TestMovesUnderPolicies(S3):
    def test_moves_revisions_and_series(self):
        d0 = date.fromisoformat(self.date)
        a = self.ok_book(at="19:00", table_id="t_2")
        b = self.ok_book(at="19:00", table_id="t_3")
        s, ser = call("POST", "/series", token=self.ada, key=new_key(),
                      body={"anchor_reference": a["reference"], "count": 2, "interval_weeks": 1})
        far = (d0 + timedelta(days=30)).isoformat()
        self.publish(policy(far, reservation_duration_minutes=45))
        body = {"moves": [
            {"reference": a["reference"], "table_id": "t_3"},
            {"reference": b["reference"], "table_id": "t_2", "expected_revision": 1},
        ]}
        s, r = call("POST", "/reservation-moves", token=self.ada, body=body, key=new_key())
        self.assertEqual(s, 201, r)
        self.assertEqual([x["revision"] for x in r["reservations"]], [2, 2])
        self.assertEqual(len(self.history(a["reference"])[1]["entries"]), 2)
        s, got = call("GET", f"/series/{ser['series_id']}", token=self.ada)
        self.assertEqual(got["revision"], 2)
        self.assertEqual([o["exception"] for o in got["occurrences"]], [True, False])

    def test_failed_batch_changes_nothing(self):
        a = self.ok_book(at="19:00", table_id="t_2")
        b = self.ok_book(at="19:00", table_id="t_3")
        body = {"moves": [{"reference": a["reference"], "table_id": "t_3", "expected_revision": 9},
                          {"reference": b["reference"], "table_id": "t_2"}]}
        self.assertError(call("POST", "/reservation-moves", token=self.ada, body=body, key=new_key()),
                         409, "stale_revision")
        s, got = call("GET", f"/reservations/{a['reference']}", token=self.ada)
        self.assertEqual(got, a)

    def test_noop_move(self):
        a = self.ok_book()
        s, r = call("POST", "/reservation-moves", token=self.ada, key=new_key(),
                    body={"moves": [{"reference": a["reference"], "table_id": "t_2"}]})
        self.assertEqual((s, r["reservations"][0]), (201, a))
        self.assertEqual(len(self.history(a["reference"])[1]["entries"]), 1)


class TestUpgrade(S3):
    def test_roundtrip_stage3(self):
        b = self.ok_book()
        self.publish(policy("2031-01-01"))
        s, ser = call("POST", "/series", token=self.ada, key=new_key(),
                      body={"anchor_reference": b["reference"], "count": 2, "interval_weeks": 1})
        s, doc = call("GET", "/_test/export")
        self.assertEqual(s, 200)
        call("POST", "/_test/reset", body=fixture())
        self.assertEqual(call("POST", "/_test/import", body=doc)[0], 204)
        self.assertEqual(call("GET", f"/series/{ser['series_id']}", token=self.ada)[1], ser)
        self.assertEqual(self.history(b["reference"])[0], 200)
        self.assertEqual(call("GET", "/restaurants/r_anker/policies")[1]["policies"][0]["policy_version"], 1)

    def test_import_old_export_shape(self):
        b = self.ok_book()
        s, doc = call("GET", "/_test/export")
        state = doc["state"]
        for k in ("policies", "restaurant_revisions", "series"):
            state.pop(k, None)
        for r in state["reservations"]:
            for k in ("revision", "accepted_terms", "history"):
                r.pop(k, None)
        call("POST", "/_test/reset", body=fixture())
        self.assertEqual(call("POST", "/_test/import", body=doc)[0], 204)
        s, got = call("GET", f"/reservations/{b['reference']}", token=self.ada)
        self.assertEqual(got["revision"], 1)
        self.assertEqual(got["accepted_terms"]["policy_version"], 0)
        s, h = self.history(b["reference"])
        self.assertEqual(len(h["entries"]), 1)
        s, ser = call("POST", "/series", token=self.ada, key=new_key(),
                      body={"anchor_reference": b["reference"], "count": 2, "interval_weeks": 1})
        self.assertEqual(s, 201, ser)


if __name__ == "__main__":
    unittest.main()
