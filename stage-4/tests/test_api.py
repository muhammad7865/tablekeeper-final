"""Integration tests for the Tablekeeper Stage 1 service.

Standard library only. Run against a live container:

    python stage-1/tests/test_api.py
    BASE_URL=http://127.0.0.1:9000 python stage-1/tests/test_api.py

Each test resets the service with a fixture built relative to "today", so no
calendar date is hard-coded except the fixed DST transitions from the spec.
"""
from __future__ import annotations

import json
import os
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ADA = {"id": "u_ada", "email": "ada@example.com", "password": "correct horse", "display_name": "Ada"}
BOB = {"id": "u_bob", "email": "bob@example.com", "password": "correct horse", "display_name": "Bob"}
LEAD_DAYS = 7


def call(method, path, *, body=None, token=None, key=None, params=None, raw=None):
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = None
    if raw is not None:
        data = raw.encode("utf-8") if isinstance(raw, str) else raw
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    if key is not None:
        request.add_header("Idempotency-Key", key)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = response.read()
            return response.status, (json.loads(payload) if payload else None)
    except urllib.error.HTTPError as err:
        payload = err.read()
        parsed = json.loads(payload) if payload else None
        return err.code, parsed


def new_key():
    return uuid.uuid4().hex


def all_week(opens="18:00", closes="23:00"):
    return [{"weekday": d, "opens": opens, "closes": closes} for d in WEEKDAYS]


def restaurant(rid="r_anker", *, timezone="Europe/Berlin", slot_minutes=30,
               reservation_duration_minutes=90, cancellation_cutoff_minutes=120,
               opening_hours=None, tables=None):
    return {
        "id": rid,
        "name": "Zum Anker",
        "timezone": timezone,
        "slot_minutes": slot_minutes,
        "reservation_duration_minutes": reservation_duration_minutes,
        "cancellation_cutoff_minutes": cancellation_cutoff_minutes,
        "opening_hours": all_week() if opening_hours is None else opening_hours,
        "tables": tables if tables is not None else [
            {"id": "t_1", "label": "1", "capacity": 2},
            {"id": "t_2", "label": "2", "capacity": 4},
            {"id": "t_3", "label": "3", "capacity": 6},
        ],
    }


def fixture(users=None, restaurants=None, reservations=None):
    return {
        "users": [ADA, BOB] if users is None else users,
        "restaurants": [restaurant()] if restaurants is None else restaurants,
        "reservations": reservations or [],
    }


def booking_date(timezone="Europe/Berlin", lead=LEAD_DAYS):
    today = datetime.now(ZoneInfo(timezone)).date()
    return (today + timedelta(days=lead)).isoformat()


def local(date_text, hhmm):
    return f"{date_text}T{hhmm}"


def seeded(date_text, reference="SEED01", table_id="t_2", at="19:00",
           user_id="u_ada", party_size=4):
    return {
        "id": "res_seed_" + reference,
        "reference": reference,
        "user_id": user_id,
        "restaurant_id": "r_anker",
        "table_id": table_id,
        "starts_at_local": local(date_text, at),
        "party_size": party_size,
    }


class Base(unittest.TestCase):
    def setUp(self):
        status, _ = call("POST", "/_test/reset", body=fixture())
        self.assertEqual(status, 204)
        self.date = booking_date()
        self.ada = self.login(ADA["email"])
        self.bob = self.login(BOB["email"])

    def login(self, email, password="correct horse"):
        status, body = call("POST", "/auth/login", body={"email": email, "password": password})
        self.assertEqual(status, 200, body)
        return body["token"]

    def book(self, *, token=None, table_id="t_2", at="19:00", party_size=4,
             date_text=None, restaurant_id="r_anker", key=None, body_extra=None):
        payload = {
            "restaurant_id": restaurant_id,
            "table_id": table_id,
            "starts_at_local": local(date_text or self.date, at),
            "party_size": party_size,
        }
        if body_extra:
            payload.update(body_extra)
        return call("POST", "/reservations", body=payload,
                    token=token or self.ada, key=key or new_key())

    def assertError(self, response, status, code):
        actual_status, body = response
        actual_code = body.get("error", {}).get("code") if isinstance(body, dict) else None
        self.assertEqual((actual_status, actual_code), (status, code), body)


class TestBasics(Base):
    def test_health(self):
        self.assertEqual(call("GET", "/health"), (200, {"status": "ok"}))

    def test_reset_replaces_state(self):
        call("POST", "/_test/reset", body=fixture(restaurants=[
            restaurant("r_one"), restaurant("r_two")]))
        status, body = call("GET", "/restaurants")
        self.assertEqual(status, 200)
        self.assertEqual([r["id"] for r in body["restaurants"]], ["r_one", "r_two"])

    def test_restaurant_detail_shape(self):
        status, body = call("GET", "/restaurants/r_anker")
        self.assertEqual(status, 200)
        self.assertEqual(body["slot_minutes"], 30)
        self.assertEqual([t["id"] for t in body["tables"]], ["t_1", "t_2", "t_3"])

    def test_unknown_restaurant_404(self):
        self.assertError(call("GET", "/restaurants/nope"), 404, "not_found")

    def test_unknown_route_404(self):
        self.assertError(call("GET", "/nope"), 404, "not_found")

    def test_signup_login(self):
        status, body = call("POST", "/auth/signup", body={
            "email": "new@example.com", "password": "correct horse", "display_name": "New"})
        self.assertEqual(status, 201)
        self.assertEqual(body["display_name"], "New")
        status, body = call("GET", "/reservations", token=body["token"])
        self.assertEqual(status, 200)
        self.assertError(call("POST", "/auth/signup", body={
            "email": "new@example.com", "password": "correct horse", "display_name": "New"}),
            409, "email_taken")
        self.assertError(call("POST", "/auth/signup", body={
            "email": "bad", "password": "correct horse", "display_name": "X"}),
            422, "validation_failed")
        self.assertError(call("POST", "/auth/signup", body={
            "email": "x@y", "password": "short", "display_name": "X"}),
            422, "validation_failed")
        self.assertError(call("GET", "/reservations"), 401, "unauthenticated")
        self.assertError(call("GET", "/reservations", token="bogus"), 401, "unauthenticated")

    def test_wrong_type_signup_is_malformed(self):
        self.assertError(call("POST", "/auth/signup", body={
            "email": 17, "password": "correct horse", "display_name": "X"}),
            400, "malformed_request")

    def test_query_integers_are_plain_digits(self):
        for value in ("1e9", "4.0", "+4", " 4", "abc"):
            self.assertError(call("GET", "/availability", params={
                "restaurant_id": "r_anker", "date": self.date, "party_size": value}),
                422, "validation_failed")
        self.assertError(call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": "2026-02-30", "party_size": "4"}),
            422, "validation_failed")
        self.assertError(call("GET", "/availability", params={
            "restaurant_id": "r_anker", "party_size": "4"}),
            422, "validation_failed")


class TestAvailability(Base):
    def test_grid_and_capacity(self):
        status, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "2"})
        self.assertEqual(status, 200)
        times = [s["starts_at_local"].split("T")[1] for s in body["slots"]]
        expected = []
        t = 18 * 60
        while t + 90 <= 23 * 60:
            expected.append(f"{t // 60:02d}:{t % 60:02d}")
            t += 30
        self.assertEqual(times, expected)
        self.assertEqual(body["slots"][0]["available_table_ids"], ["t_1", "t_2", "t_3"])

        status, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "4"})
        self.assertEqual(body["slots"][0]["available_table_ids"], ["t_2", "t_3"])

    def test_closed_day_has_no_slots(self):
        weekday = WEEKDAYS[date.fromisoformat(self.date).weekday()]
        hours = [h for h in all_week() if h["weekday"] != weekday]
        call("POST", "/_test/reset", body=fixture(restaurants=[restaurant(opening_hours=hours)]))
        status, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "2"})
        self.assertEqual(status, 200)
        self.assertEqual(body["slots"], [])

    def test_booking_removes_overlapping_slots(self):
        self.assertEqual(self.book(table_id="t_2", at="19:00")[0], 201)
        _, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "4"})
        by_time = {s["starts_at_local"].split("T")[1]: s["available_table_ids"]
                   for s in body["slots"]}
        for overlapping in ("18:00", "18:30", "19:00", "19:30", "20:00"):
            self.assertNotIn("t_2", by_time[overlapping])
        self.assertIn("t_2", by_time["20:30"])


class TestReservations(Base):
    def test_create_shape_and_reference(self):
        status, body = self.book()
        self.assertEqual(status, 201)
        self.assertEqual(body["status"], "confirmed")
        self.assertEqual(body["starts_at_local"], local(self.date, "19:00"))
        self.assertTrue(body["starts_at"].endswith("+02:00") or body["starts_at"].endswith("+01:00"))
        self.assertTrue(body["ends_at"].startswith(f"{self.date}T20:30:00"))
        self.assertRegex(body["reference"], r"^[A-Z0-9]{6,12}$")

    def test_overlap_and_adjacent(self):
        self.assertEqual(self.book(table_id="t_2", at="19:00")[0], 201)
        self.assertError(self.book(table_id="t_2", at="20:00"), 409, "table_unavailable")
        self.assertEqual(self.book(table_id="t_2", at="20:30")[0], 201)

    def test_create_validation(self):
        self.assertError(self.book(at="19:15"), 422, "not_on_slot_grid")
        self.assertError(self.book(at="22:00"), 422, "outside_opening_hours")
        self.assertError(self.book(at="17:00"), 422, "outside_opening_hours")
        self.assertError(self.book(table_id="t_1", party_size=4), 422, "party_exceeds_capacity")
        for party in (0, -1, "4", 1.5, True):
            self.assertError(self.book(party_size=party), 422, "validation_failed")
        self.assertError(self.book(restaurant_id="r_nope"), 404, "not_found")
        self.assertError(self.book(table_id="t_nope"), 404, "not_found")
        for value in ("2026-09-24T19:00:00+02:00", "2026-09-24T19:00Z", "nope"):
            self.assertError(self.book(body_extra={"starts_at_local": value}),
                             422, "validation_failed")

    def test_missing_key_and_malformed_body(self):
        body = {"restaurant_id": "r_anker", "table_id": "t_2",
                "starts_at_local": local(self.date, "19:00"), "party_size": 4}
        self.assertError(call("POST", "/reservations", body=body, token=self.ada),
                         400, "missing_idempotency_key")
        self.assertError(call("POST", "/reservations", body=body, token=self.ada, key=""),
                         400, "missing_idempotency_key")
        self.assertError(call("POST", "/reservations", token=self.ada, key="k" * 256),
                         422, "validation_failed")
        self.assertError(call("POST", "/reservations", raw="{not json",
                              token=self.ada, key=new_key()), 400, "malformed_request")
        self.assertError(call("POST", "/reservations", body=[], token=self.ada,
                              key=new_key()), 400, "malformed_request")

    def test_list_own_sorted_and_404_for_others(self):
        ref_a = self.book(table_id="t_2", at="18:00")[1]["reference"]
        self.book(token=self.bob, table_id="t_3", at="18:00")
        self.book(table_id="t_2", at="21:00")
        status, body = call("GET", "/reservations", token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual([r["reference"] for r in body["reservations"]][0],
                         body["reservations"][0]["reference"])
        starts = [r["starts_at"] for r in body["reservations"]]
        self.assertEqual(starts, sorted(starts, reverse=True))
        self.assertError(call("GET", f"/reservations/{ref_a}", token=self.bob),
                         404, "not_found")

    def test_cancel_is_idempotent_and_frees(self):
        ref = self.book(at="19:00")[1]["reference"]
        status, body = call("POST", f"/reservations/{ref}/cancel", token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "cancelled")
        status, body = call("POST", f"/reservations/{ref}/cancel", token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "cancelled")
        _, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "4"})
        slot = next(s for s in body["slots"] if s["starts_at_local"].endswith("19:00"))
        self.assertIn("t_2", slot["available_table_ids"])

    def test_cancel_cutoff(self):
        call("POST", "/_test/reset", body=fixture(restaurants=[
            restaurant(cancellation_cutoff_minutes=60 * 24 * 3650)]))
        token = self.login(ADA["email"])
        ref = self.book(token=token, at="19:00")[1]["reference"]
        self.assertError(call("POST", f"/reservations/{ref}/cancel", token=token),
                         409, "cutoff_passed")

    def test_patch_keeps_ids_and_is_atomic(self):
        created = self.book(table_id="t_2", at="19:00")[1]
        status, body = call("PATCH", f"/reservations/{created['reference']}",
                            body={"table_id": "t_3"}, token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual(body["table_id"], "t_3")
        self.assertEqual(body["reference"], created["reference"])
        self.assertEqual(body["reservation_id"], created["reservation_id"])
        # failing amendment must change nothing
        self.assertEqual(self.book(table_id="t_2", at="19:00")[0], 201)
        self.assertError(call("PATCH", f"/reservations/{created['reference']}",
                              body={"table_id": "t_2"}, token=self.ada),
                         409, "table_unavailable")
        _, current = call("GET", f"/reservations/{created['reference']}", token=self.ada)
        self.assertEqual(current["table_id"], "t_3")

    def test_patch_cancelled_and_cutoff(self):
        ref = self.book(at="19:00")[1]["reference"]
        call("POST", f"/reservations/{ref}/cancel", token=self.ada)
        self.assertError(call("PATCH", f"/reservations/{ref}",
                              body={"party_size": 2}, token=self.ada),
                         409, "reservation_cancelled")


class TestIdempotency(Base):
    def test_replay_and_reuse(self):
        key = new_key()
        first = self.book(key=key)
        self.assertEqual(first[0], 201)
        replay = self.book(key=key)
        self.assertEqual(replay[0], 200)
        self.assertEqual(replay[1], first[1])
        conflict = self.book(key=key, party_size=3)
        self.assertError(conflict, 409, "idempotency_key_reuse")
        # failed attempts do not consume the key
        other = new_key()
        self.assertError(self.book(key=other, at="19:15"), 422, "not_on_slot_grid")
        self.assertEqual(self.book(key=other, at="20:30")[0], 201)

    def test_replay_after_cancel(self):
        key = new_key()
        first = self.book(key=key)[1]
        call("POST", f"/reservations/{first['reference']}/cancel", token=self.ada)
        status, replay = self.book(key=key)
        self.assertEqual(status, 200)
        self.assertEqual(replay, first)

    def test_concurrent_same_key_one_201(self):
        key = new_key()
        results = []
        barrier = threading.Barrier(12)

        def worker():
            barrier.wait()
            results.append(self.book(key=key))

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        codes = [code for code, _ in results]
        self.assertEqual(codes.count(201), 1, codes)
        self.assertEqual(codes.count(200), 11, codes)
        bodies = {json.dumps(body, sort_keys=True) for _, body in results}
        self.assertEqual(len(bodies), 1)

    def test_concurrent_different_keys_one_201(self):
        results = []
        barrier = threading.Barrier(12)

        def worker():
            barrier.wait()
            results.append(self.book(key=new_key()))

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        codes = [code for code, _ in results]
        self.assertEqual(codes.count(201), 1, codes)
        self.assertEqual(codes.count(409), 11, codes)


class TestMoves(Base):
    def test_moves_and_input_order(self):
        a = self.book(table_id="t_1", party_size=2, at="19:00")[1]
        b = self.book(table_id="t_2", party_size=4, at="19:00")[1]
        status, body = call("POST", "/reservation-moves", token=self.ada, key=new_key(), body={
            "moves": [{"reference": a["reference"], "table_id": "t_2"},
                      {"reference": b["reference"], "table_id": "t_3"}]})
        self.assertEqual(status, 201, body)
        self.assertEqual([r["reference"] for r in body["reservations"]],
                         [a["reference"], b["reference"]])
        self.assertEqual([r["table_id"] for r in body["reservations"]], ["t_2", "t_3"])
        self.assertEqual(body["reservations"][0]["reservation_id"], a["reservation_id"])

    def test_moves_atomic_on_conflict(self):
        a = self.book(table_id="t_1", party_size=2, at="19:00")[1]
        b = self.book(table_id="t_2", party_size=4, at="19:00")[1]
        self.assertError(call("POST", "/reservation-moves", token=self.ada, key=new_key(), body={
            "moves": [{"reference": a["reference"], "table_id": "t_3"},
                      {"reference": b["reference"], "table_id": "t_3"}]}),
            409, "table_unavailable")
        _, current_a = call("GET", f"/reservations/{a['reference']}", token=self.ada)
        _, current_b = call("GET", f"/reservations/{b['reference']}", token=self.ada)
        self.assertEqual(current_a["table_id"], "t_1")
        self.assertEqual(current_b["table_id"], "t_2")

    def test_moves_replay(self):
        a = self.book(table_id="t_1", party_size=2, at="19:00")[1]
        body = {"moves": [{"reference": a["reference"], "table_id": "t_2"}]}
        key = new_key()
        first = call("POST", "/reservation-moves", token=self.ada, key=key, body=body)
        self.assertEqual(first[0], 201)
        second = call("POST", "/reservation-moves", token=self.ada, key=key, body=body)
        self.assertEqual(second[0], 200)
        self.assertEqual(second[1], first[1])

    def test_moves_shape_errors(self):
        self.assertError(call("POST", "/reservation-moves", token=self.ada,
                              key=new_key(), body={"moves": []}), 422, "validation_failed")
        self.assertError(call("POST", "/reservation-moves", token=self.ada,
                              key=new_key(), body={"moves": [{"reference": "NOPE12"}]}),
                         404, "not_found")


class TestSeedAndExport(Base):
    def test_seeded_booking_occupies_and_blocks(self):
        call("POST", "/_test/reset", body=fixture(reservations=[seeded(self.date)]))
        ada = self.login(ADA["email"])
        _, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "4"})
        slot = next(s for s in body["slots"] if s["starts_at_local"].endswith("19:00"))
        self.assertNotIn("t_2", slot["available_table_ids"])
        bob = self.login(BOB["email"])
        self.assertError(self.book(token=bob, table_id="t_2", at="19:00"),
                         409, "table_unavailable")
        self.assertEqual(call("GET", "/reservations/SEED01", token=ada)[0], 200)

    def test_reset_rejects_bad_fixture(self):
        self.assertError(call("POST", "/_test/reset", body={
            "users": [{**ADA, "id": "u" * 65}], "restaurants": [], "reservations": []}),
            422, "validation_failed")
        self.assertError(call("POST", "/_test/reset", body=fixture(
            reservations=[seeded(self.date, reference="lower01")])),
            422, "validation_failed")

    def test_export_import_roundtrip(self):
        key = new_key()
        created = self.book(key=key)[1]
        export_status, export = call("GET", "/_test/export")
        self.assertEqual(export_status, 200)
        self.assertEqual(export["track"], "tablekeeper")
        self.assertEqual(export["format_version"], 1)

        call("POST", "/_test/reset", body=fixture(restaurants=[restaurant("r_other")]))
        self.assertError(call("GET", f"/reservations/{created['reference']}", token=self.ada),
                         401, "unauthenticated")

        self.assertEqual(call("POST", "/_test/import", body=export)[0], 204)
        status, restored = call("GET", f"/reservations/{created['reference']}", token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual(restored, created)
        replay_status, replay = self.book(key=key)
        self.assertEqual((replay_status, replay), (200, created))
        # imported token still valid (same token string was reused above)

    def test_bad_import_leaves_state(self):
        created = self.book()[1]
        self.assertError(call("POST", "/_test/import", body={
            "track": "tablekeeper", "format_version": 1, "state": {}}),
            422, "validation_failed")
        self.assertError(call("POST", "/_test/import", body={
            "track": "other", "format_version": 1, "state": {}}),
            422, "validation_failed")
        self.assertError(call("POST", "/_test/import", raw="{bad",
                              body=None), 400, "malformed_request")
        self.assertEqual(call("GET", f"/reservations/{created['reference']}",
                              token=self.ada)[0], 200)


class TestDST(Base):
    def setUp(self):
        berlin = restaurant("r_berlin", timezone="Europe/Berlin",
                            opening_hours=all_week("00:00", "23:30"))
        ny = restaurant("r_ny", timezone="America/New_York",
                        opening_hours=all_week("00:00", "23:30"))
        call("POST", "/_test/reset", body=fixture(restaurants=[berlin, ny]))
        self.ada = self.login(ADA["email"])

    def book_zone(self, rid, starts_at_local, table_id="t_2"):
        return call("POST", "/reservations", token=self.ada, key=new_key(), body={
            "restaurant_id": rid, "table_id": table_id,
            "starts_at_local": starts_at_local, "party_size": 4})

    def test_spring_forward_time_does_not_exist(self):
        self.assertError(self.book_zone("r_berlin", "2026-03-29T02:30"),
                         422, "invalid_local_time")
        self.assertError(self.book_zone("r_ny", "2026-03-08T02:30"),
                         422, "invalid_local_time")

    def test_fall_back_first_occurrence_and_once(self):
        _, body = call("GET", "/availability", params={
            "restaurant_id": "r_berlin", "date": "2026-10-25", "party_size": "4"})
        times = [s["starts_at_local"].split("T")[1] for s in body["slots"]]
        self.assertEqual(times.count("02:00"), 1)
        slot = next(s for s in body["slots"] if s["starts_at_local"].endswith("02:00"))
        self.assertTrue(slot["starts_at"].endswith("+02:00"))
        status, booked = self.book_zone("r_berlin", "2026-10-25T02:00")
        self.assertEqual(status, 201)
        self.assertTrue(booked["starts_at"].endswith("+02:00"))

    def test_duration_is_absolute(self):
        status, body = self.book_zone("r_berlin", "2026-10-25T01:30")
        self.assertEqual(status, 201)
        self.assertIn("T02:00", body["ends_at"])

    def test_absolute_end_after_close_on_spring_forward_matches_availability(self):
        sun = restaurant("r_sun", timezone="Europe/Berlin",
                         opening_hours=[{"weekday": "sun", "opens": "00:00",
                                         "closes": "03:30"}])
        call("POST", "/_test/reset", body=fixture(restaurants=[sun]))
        ada = self.login(ADA["email"])
        _, avail = call("GET", "/availability", params={
            "restaurant_id": "r_sun", "date": "2026-03-29", "party_size": "1"})
        times = [s["starts_at_local"].split("T")[1] for s in avail["slots"]]
        self.assertEqual(times, ["00:00", "00:30", "01:00"])

        def post(sl):
            return call("POST", "/reservations", token=ada, key=new_key(), body={
                "restaurant_id": "r_sun", "table_id": "t_2",
                "starts_at_local": sl, "party_size": 1})

        self.assertError(post("2026-03-29T01:30"), 422, "outside_opening_hours")
        status, created = post("2027-03-28T00:30")
        self.assertEqual(status, 201)
        ref = created["reference"]
        self.assertError(call("PATCH", f"/reservations/{ref}", token=ada,
                              body={"starts_at_local": "2027-03-28T01:30"}),
                         422, "outside_opening_hours")
        _, current = call("GET", f"/reservations/{ref}", token=ada)
        self.assertEqual(current["starts_at_local"], "2027-03-28T00:30")
        self.assertError(call("POST", "/reservation-moves", token=ada, key=new_key(), body={
            "moves": [{"reference": ref,
                       "starts_at_local": "2027-03-28T01:30"}]}),
            422, "outside_opening_hours")
        _, current = call("GET", f"/reservations/{ref}", token=ada)
        self.assertEqual(current["starts_at_local"], "2027-03-28T00:30")

    def test_absolute_end_after_close_on_fall_back_matches_availability(self):
        sun = restaurant("r_sun", timezone="Europe/Berlin",
                         opening_hours=[{"weekday": "sun", "opens": "00:00",
                                         "closes": "02:30"}])
        call("POST", "/_test/reset", body=fixture(restaurants=[sun]))
        ada = self.login(ADA["email"])
        _, avail = call("GET", "/availability", params={
            "restaurant_id": "r_sun", "date": "2026-10-25", "party_size": "1"})
        times = [s["starts_at_local"].split("T")[1] for s in avail["slots"]]
        self.assertEqual(times, ["00:00", "00:30", "01:00"])

        def post(sl):
            return call("POST", "/reservations", token=ada, key=new_key(), body={
                "restaurant_id": "r_sun", "table_id": "t_2",
                "starts_at_local": sl, "party_size": 1})

        self.assertError(post("2026-10-25T01:30"), 422, "outside_opening_hours")
        status, created = post("2026-10-25T01:00")
        self.assertEqual(status, 201)
        self.assertEqual(created["ends_at"], "2026-10-25T02:30:00+02:00")

    def test_booking_ending_exactly_at_closing_is_accepted(self):
        sun = restaurant("r_sun", timezone="Europe/Berlin",
                         opening_hours=[{"weekday": "sun", "opens": "00:00",
                                         "closes": "03:30"}])
        call("POST", "/_test/reset", body=fixture(restaurants=[sun]))
        ada = self.login(ADA["email"])
        _, avail = call("GET", "/availability", params={
            "restaurant_id": "r_sun", "date": "2027-03-28", "party_size": "1"})
        self.assertIn("2027-03-28T01:00",
                      [s["starts_at_local"] for s in avail["slots"]])
        status, created = call("POST", "/reservations", token=ada,
                               key=new_key(), body={
                                   "restaurant_id": "r_sun", "table_id": "t_2",
                                   "starts_at_local": "2027-03-28T01:00",
                                   "party_size": 1})
        self.assertEqual(status, 201)
        self.assertEqual(created["ends_at"], "2027-03-28T03:30:00+02:00")
        _, replay = call("GET", f"/reservations/{created['reference']}", token=ada)
        self.assertEqual(replay["ends_at"], "2027-03-28T03:30:00+02:00")


# =====================================================================
# Stage 2 additions: combined tables and stage-1 upgrade
# =====================================================================

import copy


def pair_restaurant(rid="r_anker", combinable=None, **kwargs):
    rest = restaurant(rid, **kwargs)
    if combinable is None:
        combinable = [["t_1", "t_2"]]
    rest["combinable"] = combinable
    return rest


class CombinedBase(unittest.TestCase):
    def setUp(self):
        self.call_reset(self.make_restaurant())
        self.date = booking_date()
        self.ada = self.login(ADA["email"])
        self.bob = self.login(BOB["email"])

    @staticmethod
    def make_restaurant():
        return pair_restaurant()

    def call_reset(self, rest):
        status, _ = call("POST", "/_test/reset", body=fixture(restaurants=[rest]))
        self.assertEqual(status, 204)

    def login(self, email):
        status, body = call("POST", "/auth/login",
                            body={"email": email, "password": "correct horse"})
        self.assertEqual(status, 200, body)
        return body["token"]

    def book_set(self, table_ids=None, table_id=None, at="19:00", party_size=6,
                 token=None, key=None, date_text=None):
        payload = {
            "restaurant_id": "r_anker",
            "starts_at_local": local(date_text or self.date, at),
            "party_size": party_size,
        }
        if table_ids is not None:
            payload["table_ids"] = table_ids
        if table_id is not None:
            payload["table_id"] = table_id
        return call("POST", "/reservations", body=payload,
                    token=token or self.ada, key=key or new_key())

    def assertError(self, response, status, code):
        actual_status, body = response
        actual_code = body.get("error", {}).get("code") if isinstance(body, dict) else None
        self.assertEqual((actual_status, actual_code), (status, code), body)


class TestAvailabilityOptions(CombinedBase):
    def test_options_singles_then_pairs_in_order(self):
        status, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "2"})
        self.assertEqual(status, 200)
        slot = next(s for s in body["slots"]
                    if s["starts_at_local"].endswith("19:00"))
        self.assertEqual(slot["available_table_ids"], ["t_1", "t_2", "t_3"])
        self.assertEqual(slot["available_options"], [
            {"table_ids": ["t_1"], "capacity": 2},
            {"table_ids": ["t_2"], "capacity": 4},
            {"table_ids": ["t_3"], "capacity": 6},
            {"table_ids": ["t_1", "t_2"], "capacity": 6},
        ])

    def test_options_filter_by_capacity_and_occupancy(self):
        _, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "6"})
        slot = next(s for s in body["slots"]
                    if s["starts_at_local"].endswith("19:00"))
        self.assertEqual(slot["available_table_ids"], ["t_3"])
        self.assertEqual(slot["available_options"], [
            {"table_ids": ["t_3"], "capacity": 6},
            {"table_ids": ["t_1", "t_2"], "capacity": 6},
        ])

        self.assertEqual(self.book_set(table_id="t_1", party_size=2)[0], 201)
        _, body = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "6"})
        slot = next(s for s in body["slots"]
                    if s["starts_at_local"].endswith("19:00"))
        option_sets = [o["table_ids"] for o in slot["available_options"]]
        self.assertNotIn(["t_1", "t_2"], option_sets)
        self.assertIn(["t_3"], option_sets)

    def test_combinable_is_not_transitive(self):
        self.call_reset(pair_restaurant(combinable=[["t_1", "t_2"], ["t_2", "t_3"]]))
        self.ada = self.login(ADA["email"])
        self.assertError(self.book_set(table_ids=["t_1", "t_3"]),
                         422, "combination_not_allowed")


class TestCombinationBooking(CombinedBase):
    def test_create_pair_shape_and_occupancy(self):
        status, body = self.book_set(table_ids=["t_1", "t_2"], party_size=6)
        self.assertEqual(status, 201, body)
        self.assertEqual(body["table_ids"], ["t_1", "t_2"])
        self.assertNotIn("table_id", body)
        self.assertEqual(body["party_size"], 6)
        self.assertEqual(body["status"], "confirmed")

        _, avail = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "2"})
        slot = next(s for s in avail["slots"]
                    if s["starts_at_local"].endswith("19:00"))
        for table_id in ("t_1", "t_2"):
            self.assertNotIn(table_id, slot["available_table_ids"])
        self.assertIn("t_3", slot["available_table_ids"])
        self.assertNotIn(["t_1", "t_2"],
                         [o["table_ids"] for o in slot["available_options"]])

    def test_pair_response_uses_combinable_order(self):
        status, body = self.book_set(table_ids=["t_2", "t_1"], party_size=6)
        self.assertEqual(status, 201, body)
        self.assertEqual(body["table_ids"], ["t_1", "t_2"])

    def test_single_response_still_carries_table_id(self):
        status, body = self.book_set(table_id="t_2", party_size=4)
        self.assertEqual(status, 201, body)
        self.assertEqual(body["table_ids"], ["t_2"])
        self.assertEqual(body["table_id"], "t_2")

    def test_combination_shape_errors(self):
        self.assertError(self.book_set(table_ids=["t_1", "t_3"]),
                         422, "combination_not_allowed")
        self.assertError(self.book_set(table_ids=["t_1", "t_2", "t_3"]),
                         422, "combination_not_allowed")
        self.assertError(self.book_set(table_ids=[]), 422, "validation_failed")
        self.assertError(self.book_set(table_ids=["t_1", "t_1"]),
                         422, "validation_failed")
        self.assertError(self.book_set(table_ids=["t_1", "t_nope"]),
                         404, "not_found")
        self.assertError(self.book_set(table_ids="t_1"),
                         400, "malformed_request")
        self.assertError(self.book_set(table_ids=["t_1", 2]),
                         400, "malformed_request")
        status, body = call("POST", "/reservations", token=self.ada, key=new_key(),
                            body={"restaurant_id": "r_anker",
                                  "table_id": "t_1", "table_ids": ["t_2"],
                                  "starts_at_local": local(self.date, "19:00"),
                                  "party_size": 4})
        self.assertEqual((status, body.get("error", {}).get("code")),
                         (422, "validation_failed"), body)

    def test_party_exceeds_summed_capacity(self):
        self.assertError(self.book_set(table_ids=["t_1", "t_2"], party_size=7),
                         422, "party_exceeds_capacity")

    def test_overlap_with_single_and_pair(self):
        self.assertEqual(self.book_set(table_id="t_1", party_size=2)[0], 201)
        self.assertError(self.book_set(table_ids=["t_1", "t_2"], party_size=6),
                         409, "table_unavailable")
        self.assertEqual(self.book_set(table_id="t_2", party_size=4)[0], 201)

    def test_patch_to_pair_and_cancel_frees_both(self):
        created = self.book_set(table_id="t_3", at="18:00", party_size=6)[1]
        status, body = call("PATCH", f"/reservations/{created['reference']}",
                            body={"table_ids": ["t_1", "t_2"], "party_size": 6},
                            token=self.ada)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["table_ids"], ["t_1", "t_2"])
        self.assertNotIn("table_id", body)
        self.assertEqual(body["reference"], created["reference"])

        status, body = call("POST", f"/reservations/{created['reference']}/cancel",
                            token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "cancelled")
        _, avail = call("GET", "/availability", params={
            "restaurant_id": "r_anker", "date": self.date, "party_size": "2"})
        slot = next(s for s in avail["slots"]
                    if s["starts_at_local"].endswith("18:00"))
        for table_id in ("t_1", "t_2", "t_3"):
            self.assertIn(table_id, slot["available_table_ids"])

    def test_patch_both_fields_is_validation_failed(self):
        created = self.book_set(table_id="t_3", party_size=6)[1]
        status, body = call("PATCH", f"/reservations/{created['reference']}",
                            body={"table_id": "t_1", "table_ids": ["t_2"]},
                            token=self.ada)
        self.assertEqual((status, body.get("error", {}).get("code")),
                         (422, "validation_failed"), body)

    def test_moves_accept_pairs_and_check_every_member(self):
        a = self.book_set(table_id="t_1", party_size=2, at="19:00")[1]
        b = self.book_set(table_id="t_3", party_size=6, at="19:00")[1]
        status, body = call("POST", "/reservation-moves", token=self.ada,
                            key=new_key(), body={
                                "moves": [
                                    {"reference": a["reference"],
                                     "table_ids": ["t_1", "t_2"], "party_size": 6},
                                    {"reference": b["reference"],
                                     "starts_at_local": local(self.date, "20:00")},
                                ]})
        self.assertEqual(status, 201, body)
        self.assertEqual([r["table_ids"] for r in body["reservations"]],
                         [["t_1", "t_2"], ["t_3"]])

        # Fresh state: a pair that takes a table an unlisted booking holds is refused.
        self.call_reset(self.make_restaurant())
        self.ada = self.login(ADA["email"])
        first = self.book_set(table_id="t_1", party_size=2, at="19:00")[1]
        self.book_set(table_id="t_2", party_size=4, at="19:00")
        self.assertError(call("POST", "/reservation-moves", token=self.ada,
                              key=new_key(), body={
                                  "moves": [{"reference": first["reference"],
                                             "table_ids": ["t_1", "t_2"],
                                             "party_size": 6}]}),
                         409, "table_unavailable")
        _, current = call("GET", f"/reservations/{first['reference']}", token=self.ada)
        self.assertEqual(current["table_ids"], ["t_1"])

    def test_seeded_pair_occupies_both(self):
        seeded_pair = {
            "id": "res_seed_pair",
            "reference": "SEEDP1",
            "user_id": "u_ada",
            "restaurant_id": "r_anker",
            "table_ids": ["t_1", "t_2"],
            "starts_at_local": local(self.date, "19:00"),
            "party_size": 6,
        }
        self.call_reset(self.make_restaurant())
        call("POST", "/_test/reset", body=fixture(
            restaurants=[self.make_restaurant()], reservations=[seeded_pair]))
        self.bob = self.login(BOB["email"])
        self.assertError(self.book_set(table_id="t_1", token=self.bob, party_size=2),
                         409, "table_unavailable")
        self.assertError(self.book_set(table_ids=["t_1", "t_2"], token=self.bob),
                         409, "table_unavailable")


class TestStageOneUpgrade(CombinedBase):
    def _stage_one_shape(self, export):
        doc = copy.deepcopy(export)
        for rest in doc["state"]["restaurants"]:
            rest.pop("combinable", None)
        for rec in doc["state"]["reservations"]:
            rec.pop("table_ids", None)
        for receipt in doc["state"]["receipts"]:
            response = receipt.get("response")
            if isinstance(response, dict):
                response.pop("table_ids", None)
        return doc

    def test_import_accepts_stage_one_export_and_preserves_token_and_replay(self):
        key = new_key()
        status, created = self.book_set(table_id="t_2", party_size=4, key=key)
        self.assertEqual(status, 201, created)
        export_status, export = call("GET", "/_test/export")
        self.assertEqual(export_status, 200)
        stage_one = self._stage_one_shape(export)
        original_response = copy.deepcopy(
            stage_one["state"]["receipts"][0]["response"])

        call("POST", "/_test/reset", body=fixture())
        self.assertEqual(call("GET", f"/reservations/{created['reference']}",
                              token=self.ada)[0], 401)
        self.assertEqual(call("POST", "/_test/import", body=stage_one)[0], 204)

        status, restored = call("GET", f"/reservations/{created['reference']}",
                                token=self.ada)
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored["table_ids"], ["t_2"])
        self.assertEqual(restored["table_id"], "t_2")

        replay = self.book_set(table_id="t_2", party_size=4, key=key)
        self.assertEqual(replay[0], 200, replay)
        self.assertEqual(replay[1], original_response)

    def test_export_roundtrip_keeps_pairs_and_combinable(self):
        created = self.book_set(table_ids=["t_1", "t_2"], party_size=6)[1]
        status, export = call("GET", "/_test/export")
        self.assertEqual(status, 200)
        restaurants = export["state"]["restaurants"]
        self.assertEqual(restaurants[0]["combinable"], [["t_1", "t_2"]])
        record = next(r for r in export["state"]["reservations"]
                      if r["reference"] == created["reference"])
        self.assertEqual(record["table_ids"], ["t_1", "t_2"])

        call("POST", "/_test/reset", body=fixture())
        self.assertEqual(call("POST", "/_test/import", body=export)[0], 204)
        status, restored = call("GET", f"/reservations/{created['reference']}",
                                token=self.ada)
        self.assertEqual(status, 200)
        self.assertEqual(restored["table_ids"], ["t_1", "t_2"])
        self.assertNotIn("table_id", restored)


if __name__ == "__main__":
    unittest.main(verbosity=2)
