"""Tablekeeper Stage 4 domain logic.

Extends the Stage 2 reservations engine with dated booking policies, accepted
terms and revisions, availability explanations, per-reservation history,
recurring series and policy-aware moves. All mutable state lives in
``Service.state``. Every check-then-commit path takes ``Service.lock`` so that
double booking, concurrent idempotent replays, amendments and batch moves are
atomic.
"""
from __future__ import annotations

import copy
import json
import re
import secrets
import threading
import time
import uuid
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from passwords import hash_password, verify_password
from timeutil import render_local, resolve_local, resolve_local_pushing_forward

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAY_INDEX = {name: i for i, name in enumerate(WEEKDAYS)}

LOCAL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REF_RE = re.compile(r"^[A-Z0-9]{6,12}$")
HHMM_RE = re.compile(r"^\d{2}:\d{2}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
DIGITS_RE = re.compile(r"^[0-9]+$")
REF_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

RESERVATION_PATH = "/reservations"
MOVES_PATH = "/reservation-moves"

SERIES_PATH = "/series"
LOCAL_FMT = "%Y-%m-%dT%H:%M"
POLICY_FIELDS = (
    "effective_from", "slot_minutes", "reservation_duration_minutes",
    "cancellation_cutoff_minutes", "opening_hours", "capacities",
)
TERMS_KEYS = (
    "policy_version", "slot_minutes", "reservation_duration_minutes",
    "cancellation_cutoff_minutes", "opening_hours", "capacities",
)
HISTORY_EVENTS = ("created", "changed", "cancelled", "reassigned")
PLAN_BODY_FIELDS = ("table_id", "from", "to")
INSTANT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})$",
    re.ASCII)
LOCAL_TIME_RE = re.compile(r"^\d{2}:\d{2}$", re.ASCII)
PLANNING_NODE_LIMIT = 1_000_000

class ApiError(Exception):
    def __init__(self, status, code, message=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message or code


def _invalid():
    raise ValueError("invalid state")


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_hhmm(value):
    if not isinstance(value, str) or not HHMM_RE.match(value):
        _invalid()
    hours, minutes = int(value[:2]), int(value[3:])
    if hours > 23 or minutes > 59:
        _invalid()
    return hours * 60 + minutes


def _overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def _reservation_table_ids(rec):
    ids = rec.get("table_ids")
    if ids is None:
        single = rec.get("table_id")
        ids = [single] if single else []
    return ids


def _policy_terms(version, slot, duration, cutoff, hours, capacities):
    return {
        "policy_version": version,
        "slot_minutes": slot,
        "reservation_duration_minutes": duration,
        "cancellation_cutoff_minutes": cutoff,
        "opening_hours": [
            {"weekday": h["weekday"], "opens": h["opens"], "closes": h["closes"]}
            for h in hours
        ],
        "capacities": dict(capacities),
    }


def _base_terms(rest):
    """Policy 0: the fixture's own rules."""
    return _policy_terms(
        0,
        rest["slot_minutes"],
        rest["reservation_duration_minutes"],
        rest["cancellation_cutoff_minutes"],
        rest["opening_hours"],
        {t["id"]: t["capacity"] for t in rest["tables"]},
    )


def _public(rec):
    table_ids = list(_reservation_table_ids(rec))
    payload = {
        "reservation_id": rec["id"],
        "reference": rec["reference"],
        "restaurant_id": rec["restaurant_id"],
        "table_ids": table_ids,
        "party_size": rec["party_size"],
        "status": rec["status"],
        "starts_at_local": rec["starts_at_local"],
        "starts_at": rec["starts_at"],
        "ends_at": rec["ends_at"],
        "created_at": rec["created_at"],
        "revision": rec["revision"],
        "accepted_terms": copy.deepcopy(rec["accepted_terms"]),
    }
    if len(table_ids) == 1:
        payload["table_id"] = table_ids[0]
    return payload


def _append_history(rec, event, changes, at=None, plan_id=None):
    history = rec["history"]
    entry = {
        "seq": len(history) + 1,
        "at": at or _now_iso(),
        "event": event,
        "changes": changes,
        "revision": rec["revision"],
        "accepted_terms": copy.deepcopy(rec["accepted_terms"]),
    }
    if plan_id is not None:
        entry["plan_id"] = plan_id
    history.append(entry)


def _created_changes(rec):
    ids = list(_reservation_table_ids(rec))
    if len(ids) == 1:
        first = {"field": "table_id", "from": None, "to": ids[0]}
    else:
        first = {"field": "table_ids", "from": None, "to": ids}
    return [
        first,
        {"field": "starts_at_local", "from": None, "to": rec["starts_at_local"]},
        {"field": "party_size", "from": None, "to": rec["party_size"]},
    ]


def _changed_changes(old_ids, old_local, old_party, new_ids, new_local, new_party):
    changes = []
    if old_ids != new_ids:
        if len(old_ids) == 1 and len(new_ids) == 1:
            changes.append({"field": "table_id", "from": old_ids[0], "to": new_ids[0]})
        else:
            changes.append({"field": "table_ids", "from": list(old_ids),
                            "to": list(new_ids)})
    if old_local != new_local:
        changes.append({"field": "starts_at_local", "from": old_local, "to": new_local})
    if old_party != new_party:
        changes.append({"field": "party_size", "from": old_party, "to": new_party})
    return changes


def _series_public(series, reservations):
    return {
        "series_id": series["id"],
        "revision": series["revision"],
        "interval_weeks": series["interval_weeks"],
        "occurrences": [
            {
                "index": occ["index"],
                "reference": occ["reference"],
                "exception": occ["exception"],
                "reservation": _public(reservations[occ["reference"]]),
            }
            for occ in series["occurrences"]
        ],
    }


class Service:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = self._empty_state()

    @staticmethod
    def _empty_state():
        return {
            "users": {},
            "by_email": {},
            "tokens": {},
            "restaurants": {},
            "restaurant_order": [],
            "reservations": {},
            "reservation_ids": set(),
            "receipts": {},
            "policies": {},
            "restaurant_revision": {},
            "series": {},
            "closures": {},
            "plans": {},
        }

    # ------------------------------------------------------------ idempotency
    def _idempotent(self, user_id, path, key, body, operation):
        """Run ``operation`` once per (user, path, key). Caller holds no lock."""
        canonical = canonical_json(body)
        with self.lock:
            receipt_key = (user_id, path, key)
            receipt = self.state["receipts"].get(receipt_key)
            if receipt is not None:
                if receipt["canonical"] == canonical:
                    return 200, copy.deepcopy(receipt["response"])
                raise ApiError(409, "idempotency_key_reuse")
            status, payload = operation()
            self.state["receipts"][receipt_key] = {
                "canonical": canonical,
                "status": status,
                "response": copy.deepcopy(payload),
            }
            return status, payload

    def _bump_restaurant(self, restaurant_id):
        revisions = self.state["restaurant_revision"]
        revisions[restaurant_id] = revisions.get(restaurant_id, 0) + 1

    # ------------------------------------------------------------------ auth
    def resolve_token(self, token):
        with self.lock:
            return self.state["tokens"].get(token)

    def signup(self, data):
        if "email" not in data or "password" not in data:
            raise ApiError(422, "validation_failed")
        email = data["email"]
        password = data["password"]
        if not isinstance(email, str) or not isinstance(password, str):
            raise ApiError(400, "malformed_request")
        display_name = data.get("display_name", "")
        if display_name is None:
            display_name = ""
        if not isinstance(display_name, str):
            raise ApiError(400, "malformed_request")
        if not EMAIL_RE.match(email):
            raise ApiError(422, "validation_failed")
        if len(password) < 8:
            raise ApiError(422, "validation_failed")

        lower = email.lower()
        with self.lock:
            if lower in self.state["by_email"]:
                raise ApiError(409, "email_taken")

        password_hash = hash_password(password)  # outside the lock

        with self.lock:
            if lower in self.state["by_email"]:
                raise ApiError(409, "email_taken")
            user_id = self._new_user_id()
            self.state["users"][user_id] = {
                "id": user_id,
                "email": email,
                "email_lower": lower,
                "password_hash": password_hash,
                "display_name": display_name,
            }
            self.state["by_email"][lower] = user_id
            token = uuid.uuid4().hex
            self.state["tokens"][token] = user_id
            return 201, {
                "user_id": user_id,
                "display_name": display_name,
                "token": token,
            }

    def login(self, data):
        if "email" not in data or "password" not in data:
            raise ApiError(401, "unauthenticated")
        email = data["email"]
        password = data["password"]
        if not isinstance(email, str) or not isinstance(password, str):
            raise ApiError(400, "malformed_request")
        lower = email.lower()
        with self.lock:
            user_id = self.state["by_email"].get(lower)
            user = self.state["users"].get(user_id) if user_id else None
            stored_hash = user["password_hash"] if user else None
            display_name = user["display_name"] if user else None
        if user is None or not verify_password(password, stored_hash):
            raise ApiError(401, "unauthenticated")
        with self.lock:
            token = uuid.uuid4().hex
            self.state["tokens"][token] = user_id
            return 200, {
                "user_id": user_id,
                "display_name": display_name,
                "token": token,
            }

    # ------------------------------------------------------------ public reads
    def list_restaurants(self):
        with self.lock:
            return {
                "restaurants": [
                    {
                        "id": self.state["restaurants"][rid]["id"],
                        "name": self.state["restaurants"][rid]["name"],
                        "timezone": self.state["restaurants"][rid]["timezone"],
                    }
                    for rid in self.state["restaurant_order"]
                ]
            }

    def get_restaurant(self, restaurant_id):
        with self.lock:
            rest = self.state["restaurants"].get(restaurant_id)
            if rest is None:
                raise ApiError(404, "not_found")
            return copy.deepcopy(rest)

    def availability(self, params):
        restaurant_id = params.get("restaurant_id")
        date_text = params.get("date")
        party_text = params.get("party_size")
        explain = params.get("explain")

        if not restaurant_id:
            raise ApiError(422, "validation_failed")
        if not date_text:
            raise ApiError(422, "validation_failed")
        if party_text is None or party_text == "":
            raise ApiError(422, "validation_failed")
        if not DATE_RE.match(date_text):
            raise ApiError(422, "validation_failed")
        try:
            target = date_cls.fromisoformat(date_text)
        except ValueError:
            raise ApiError(422, "validation_failed")
        if not DIGITS_RE.match(party_text):
            raise ApiError(422, "validation_failed")
        party_size = int(party_text)
        if party_size < 1:
            raise ApiError(422, "validation_failed")
        if explain is not None and explain != "true":
            raise ApiError(422, "validation_failed")

        with self.lock:
            rest = self.state["restaurants"].get(restaurant_id)
            if rest is None:
                raise ApiError(404, "not_found")
            terms = self._select_terms(rest, target)
            reservations = list(self.state["reservations"].values())
            return self._availability(rest, terms, target, party_size,
                                      reservations, explain is not None)

    # ------------------------------------------------------------- policies
    def _select_terms(self, rest, day):
        """Terms of the policy applying to a local start date."""
        day_text = day.isoformat()
        best = None
        for policy in self.state["policies"].get(rest["id"], []):
            if policy["effective_from"] > day_text:
                continue
            if best is None or (policy["effective_from"], policy["policy_version"]) > (
                    best["effective_from"], best["policy_version"]):
                best = policy
        if best is None:
            return _base_terms(rest)
        return _policy_terms(
            best["policy_version"], best["slot_minutes"],
            best["reservation_duration_minutes"],
            best["cancellation_cutoff_minutes"],
            best["opening_hours"], best["capacities"],
        )

    @staticmethod
    def _validate_policy(rest, body):
        def bad():
            raise ApiError(422, "validation_failed")

        for field in POLICY_FIELDS:
            if field not in body:
                bad()

        effective_from = body["effective_from"]
        if not isinstance(effective_from, str) or not DATE_RE.match(effective_from):
            bad()
        try:
            date_cls.fromisoformat(effective_from)
        except ValueError:
            bad()

        def int_in(value, low, high):
            if isinstance(value, bool) or not isinstance(value, int):
                bad()
            if value < low or value > high:
                bad()
            return value

        slot = int_in(body["slot_minutes"], 1, 1440)
        duration = int_in(body["reservation_duration_minutes"], 1, 1440)
        cutoff = int_in(body["cancellation_cutoff_minutes"], 0, 10080)

        hours_raw = body["opening_hours"]
        if not isinstance(hours_raw, list):
            bad()
        hours = []
        seen_days = set()
        for entry in hours_raw:
            if not isinstance(entry, dict):
                bad()
            weekday = entry.get("weekday")
            if not isinstance(weekday, str) or weekday not in WEEKDAY_INDEX:
                bad()
            if weekday in seen_days:
                bad()
            seen_days.add(weekday)
            try:
                opens = _parse_hhmm(entry.get("opens"))
                closes = _parse_hhmm(entry.get("closes"))
            except ValueError:
                bad()
            if closes <= opens:
                bad()
            hours.append({"weekday": weekday, "opens": entry["opens"],
                          "closes": entry["closes"]})

        caps_raw = body["capacities"]
        if not isinstance(caps_raw, dict):
            bad()
        table_ids = [t["id"] for t in rest["tables"]]
        if set(caps_raw.keys()) != set(table_ids):
            bad()
        capacities = {tid: int_in(caps_raw[tid], 1, 100) for tid in table_ids}

        return {
            "effective_from": effective_from,
            "slot_minutes": slot,
            "reservation_duration_minutes": duration,
            "cancellation_cutoff_minutes": cutoff,
            "opening_hours": hours,
            "capacities": capacities,
        }

    def create_restaurant_policy(self, user_id, key, restaurant_id, body):
        path = f"/restaurants/{restaurant_id}/policies"
        return self._idempotent(
            user_id, path, key, body,
            lambda: self._policy_locked(user_id, restaurant_id, body))

    def _policy_locked(self, user_id, restaurant_id, body):
        rest = self.state["restaurants"].get(restaurant_id)
        if rest is None:
            raise ApiError(404, "not_found")
        if user_id not in rest.get("manager_user_ids", []):
            raise ApiError(403, "forbidden")
        policy = self._validate_policy(rest, body)
        store = self.state["policies"].setdefault(restaurant_id, [])
        policy["policy_version"] = len(store) + 1
        store.append(policy)
        self._bump_restaurant(restaurant_id)
        return 201, copy.deepcopy(policy)

    def list_restaurant_policies(self, restaurant_id):
        with self.lock:
            if restaurant_id not in self.state["restaurants"]:
                raise ApiError(404, "not_found")
            return {"policies": copy.deepcopy(
                self.state["policies"].get(restaurant_id, []))}

    # --------------------------------------------------------- availability
    @staticmethod
    def _opening_entry(terms, day):
        weekday = day.weekday()
        return next(
            (h for h in terms["opening_hours"]
             if WEEKDAY_INDEX[h["weekday"]] == weekday),
            None,
        )

    @staticmethod
    def _closing_instant(rest, day, closes):
        closes_naive = datetime(
            day.year, day.month, day.day, closes // 60, closes % 60
        )
        return resolve_local_pushing_forward(closes_naive, rest["timezone"])

    @staticmethod
    def _slot_violation(terms, minutes, end_utc, opens, closes, closes_utc):
        if minutes < opens or minutes >= closes:
            return "outside_opening_hours"
        if end_utc > closes_utc:
            return "outside_opening_hours"
        if (minutes - opens) % terms["slot_minutes"] != 0:
            return "not_on_slot_grid"
        return None

    @staticmethod
    def _table_is_free(confirmed, table_id, start, end):
        for rec in confirmed:
            if table_id not in _reservation_table_ids(rec):
                continue
            if _overlaps(start, end, rec["_start"], rec["_end"]):
                return False
        return True

    def _availability(self, rest, terms, target, party_size, reservations, explain):
        tz = rest["timezone"]
        entry = self._opening_entry(terms, target)
        if entry is None:
            return {
                "restaurant_id": rest["id"],
                "date": target.isoformat(),
                "timezone": tz,
                "slots": [],
            }

        opens = _parse_hhmm(entry["opens"])
        closes = _parse_hhmm(entry["closes"])
        slot = terms["slot_minutes"]
        duration = terms["reservation_duration_minutes"]
        capacities = terms["capacities"]
        closes_utc = self._closing_instant(rest, target, closes)

        confirmed = [
            r for r in reservations
            if r["status"] == "confirmed" and r["restaurant_id"] == rest["id"]
        ] + self._closure_blockers(rest["id"])
        combinable = rest.get("combinable", [])

        slots = []
        minutes = opens
        while minutes < closes:
            naive = datetime(
                target.year, target.month, target.day, minutes // 60, minutes % 60
            )
            start_utc = resolve_local(naive, tz)
            if start_utc is not None:
                end_utc = start_utc + timedelta(minutes=duration)
                if self._slot_violation(
                        terms, minutes, end_utc, opens, closes, closes_utc) is None:
                    start_ts = start_utc.timestamp()
                    end_ts = end_utc.timestamp()
                    available = []
                    options = []
                    explanation = []
                    for table in rest["tables"]:
                        tid = table["id"]
                        fits = capacities[tid] >= party_size
                        free = self._table_is_free(confirmed, tid, start_ts, end_ts)
                        if fits and free:
                            available.append(tid)
                            options.append({
                                "table_ids": [tid],
                                "capacity": capacities[tid],
                            })
                        if explain:
                            explanation.append({
                                "table_id": tid,
                                "policy_version": terms["policy_version"],
                                "available": fits and free,
                                "rules": [
                                    {"rule": "capacity", "holds": fits},
                                    {"rule": "no_overlap", "holds": free},
                                ],
                            })
                    for pair in combinable:
                        capacity = sum(capacities[pid] for pid in pair)
                        if capacity < party_size:
                            continue
                        if all(self._table_is_free(confirmed, pid, start_ts, end_ts)
                               for pid in pair):
                            options.append({
                                "table_ids": list(pair),
                                "capacity": capacity,
                            })
                    item = {
                        "starts_at_local": f"{target.isoformat()}T{minutes // 60:02d}:{minutes % 60:02d}",
                        "starts_at": render_local(start_utc, tz),
                        "available_table_ids": available,
                        "available_options": options,
                    }
                    if explain:
                        item["explain"] = explanation
                    slots.append(item)
            minutes += slot
        return {
            "restaurant_id": rest["id"],
            "date": target.isoformat(),
            "timezone": tz,
            "slots": slots,
        }

    # ------------------------------------------------------------ selection
    @staticmethod
    def _parse_selection_body(body, current):
        """Parse ``table_id``/``table_ids`` from a write body.

        ``current`` is used when neither field is present (PATCH/moves); a caller
        that requires the selection passes ``None`` and checks presence first.
        """
        has_id = "table_id" in body
        has_ids = "table_ids" in body
        if has_id and has_ids:
            raise ApiError(422, "validation_failed")
        if not has_id and not has_ids:
            if current is None:
                raise ApiError(422, "validation_failed")
            return list(current)
        if has_id:
            raw = body["table_id"]
            if not isinstance(raw, str):
                raise ApiError(400, "malformed_request")
            return [raw]
        raw = body["table_ids"]
        if not isinstance(raw, list):
            raise ApiError(400, "malformed_request")
        ids = []
        for item in raw:
            if not isinstance(item, str):
                raise ApiError(400, "malformed_request")
            ids.append(item)
        if not ids:
            raise ApiError(422, "validation_failed")
        if len(set(ids)) != len(ids):
            raise ApiError(422, "validation_failed")
        return ids

    # ------------------------------------------------------------ reservation
    def create_reservation(self, user_id, key, body):
        return self._idempotent(
            user_id, RESERVATION_PATH, key, body,
            lambda: self._create_locked(user_id, body))

    def _closure_blockers(self, restaurant_id):
        return [
            {"table_ids": [c["table_id"]], "_start": c["from_ts"], "_end": c["to_ts"]}
            for c in self.state["closures"].get(restaurant_id, [])
        ]

    def _occupied(self, info, ignore=()):
        for blocker in self._closure_blockers(info["restaurant_id"]):
            if (set(blocker["table_ids"]) & set(info["table_ids"])
                    and _overlaps(info["_start"], info["_end"],
                                  blocker["_start"], blocker["_end"])):
                return True
        for rec in self.state["reservations"].values():
            if rec["reference"] in ignore:
                continue
            if (rec["status"] == "confirmed"
                    and rec["restaurant_id"] == info["restaurant_id"]
                    and set(_reservation_table_ids(rec)) & set(info["table_ids"])
                    and _overlaps(info["_start"], info["_end"],
                                  rec["_start"], rec["_end"])):
                return True
        return False

    def _new_record(self, user_id, info):
        rec = {
            "id": self._new_reservation_id(),
            "reference": self._new_reference(),
            "user_id": user_id,
            "status": "confirmed",
            "created_at": _now_iso(),
            "revision": 1,
            "history": [],
            **info,
        }
        _append_history(rec, "created", _created_changes(rec), at=rec["created_at"])
        self.state["reservations"][rec["reference"]] = rec
        self.state["reservation_ids"].add(rec["id"])
        return rec

    def _create_locked(self, user_id, body):
        restaurant_id, table_ids, starts_at_local, party_size = self._create_fields(body)
        rest = self.state["restaurants"].get(restaurant_id)
        if rest is None:
            raise ApiError(404, "not_found")
        info = self._resolve_booking(rest, table_ids, starts_at_local, party_size)
        if self._occupied(info):
            raise ApiError(409, "table_unavailable")
        rec = self._new_record(user_id, info)
        self._bump_restaurant(restaurant_id)
        return 201, _public(rec)

    def _create_fields(self, body):
        for field in ("restaurant_id", "starts_at_local", "party_size"):
            if field not in body:
                raise ApiError(422, "validation_failed")

        restaurant_id = body["restaurant_id"]
        starts_at_local = body["starts_at_local"]
        party_size = body["party_size"]

        if not isinstance(restaurant_id, str):
            raise ApiError(400, "malformed_request")
        if not isinstance(starts_at_local, str):
            raise ApiError(400, "malformed_request")
        if not LOCAL_RE.match(starts_at_local):
            raise ApiError(422, "validation_failed")
        try:
            datetime.strptime(starts_at_local, LOCAL_FMT)
        except ValueError:
            raise ApiError(422, "validation_failed")
        if isinstance(party_size, bool) or not isinstance(party_size, int):
            raise ApiError(422, "validation_failed")
        if party_size < 1:
            raise ApiError(422, "validation_failed")

        table_ids = self._parse_selection_body(body, None)
        return restaurant_id, table_ids, starts_at_local, party_size

    @staticmethod
    def _declared_order(rest, table_ids):
        """Pairs in declared combination order; anything else unchanged."""
        ids = list(table_ids)
        if len(ids) == 2:
            target = frozenset(ids)
            declared = next(
                (pair for pair in rest.get("combinable", [])
                 if frozenset(pair) == target),
                None,
            )
            if declared is not None:
                return list(declared)
        return ids

    def _resolve_booking(self, rest, table_ids, starts_at_local, party_size):
        tables_by_id = {t["id"]: t for t in rest["tables"]}
        for table_id in table_ids:
            if table_id not in tables_by_id:
                raise ApiError(404, "not_found")
        if len(table_ids) > 2:
            raise ApiError(422, "combination_not_allowed")
        if len(table_ids) == 2:
            target = frozenset(table_ids)
            declared = next(
                (pair for pair in rest.get("combinable", [])
                 if frozenset(pair) == target),
                None,
            )
            if declared is None:
                raise ApiError(422, "combination_not_allowed")
            table_ids = list(declared)

        naive = datetime.strptime(starts_at_local, LOCAL_FMT)
        start_utc = resolve_local(naive, rest["timezone"])
        if start_utc is None:
            raise ApiError(422, "invalid_local_time")

        terms = self._select_terms(rest, naive.date())
        entry = self._opening_entry(terms, naive)
        if entry is None:
            raise ApiError(422, "outside_opening_hours")
        opens = _parse_hhmm(entry["opens"])
        closes = _parse_hhmm(entry["closes"])
        duration = terms["reservation_duration_minutes"]
        minutes = naive.hour * 60 + naive.minute
        end_utc = start_utc + timedelta(minutes=duration)
        closes_utc = self._closing_instant(rest, naive, closes)
        violation = self._slot_violation(
            terms, minutes, end_utc, opens, closes, closes_utc
        )
        if violation is not None:
            raise ApiError(422, violation)

        capacity = sum(terms["capacities"][table_id] for table_id in table_ids)
        if party_size > capacity:
            raise ApiError(422, "party_exceeds_capacity")

        info = {
            "restaurant_id": rest["id"],
            "table_ids": list(table_ids),
            "party_size": party_size,
            "starts_at_local": starts_at_local,
            "starts_at": render_local(start_utc, rest["timezone"]),
            "ends_at": render_local(end_utc, rest["timezone"]),
            "accepted_terms": terms,
            "_start": start_utc.timestamp(),
            "_end": end_utc.timestamp(),
        }
        if len(table_ids) == 1:
            info["table_id"] = table_ids[0]
        return info

    def list_reservations(self, user_id):
        with self.lock:
            mine = [r for r in self.state["reservations"].values()
                    if r["user_id"] == user_id]
            mine.sort(key=lambda r: r["_start"], reverse=True)
            return {"reservations": [_public(r) for r in mine]}

    def get_reservation(self, user_id, reference):
        with self.lock:
            rec = self.state["reservations"].get(reference)
            if rec is None or rec["user_id"] != user_id:
                raise ApiError(404, "not_found")
            return _public(rec)


    def _owned(self, user_id, reference):
        rec = self.state["reservations"].get(reference)
        if rec is None or user_id is None or rec["user_id"] != user_id:
            raise ApiError(404, "not_found")
        return rec

    def get_history(self, user_id, reference):
        with self.lock:
            rec = self._owned(user_id, reference)
            return {
                "reference": rec["reference"],
                "entries": copy.deepcopy(rec["history"]),
            }

    def get_decision(self, user_id, reference):
        with self.lock:
            rec = self._owned(user_id, reference)
            return {
                "reference": rec["reference"],
                "revision": rec["revision"],
                "accepted_terms": copy.deepcopy(rec["accepted_terms"]),
            }

    # --------------------------------------------------- series bookkeeping
    def _touch_series(self, rec, exception):
        series_id = rec.get("series_id")
        if series_id is None:
            return
        series = self.state["series"][series_id]
        series["revision"] += 1
        if exception:
            series["occurrences"][rec["series_index"]]["exception"] = True

    @staticmethod
    def _check_expected_revision(source, rec):
        if "expected_revision" not in source:
            return
        value = source["expected_revision"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ApiError(422, "validation_failed")
        if value != rec["revision"]:
            raise ApiError(409, "stale_revision")

    def _apply_change(self, rec, info):
        old_ids = list(_reservation_table_ids(rec))
        old_local = rec["starts_at_local"]
        old_party = rec["party_size"]
        rec.pop("table_id", None)
        rec.update(info)
        rec["revision"] += 1
        changes = _changed_changes(
            old_ids, old_local, old_party,
            list(_reservation_table_ids(rec)),
            rec["starts_at_local"], rec["party_size"])
        _append_history(rec, "changed", changes)

    def _is_noop(self, rest, rec, table_ids, starts_at_local, party_size):
        return (self._declared_order(rest, table_ids) == list(_reservation_table_ids(rec))
                and starts_at_local == rec["starts_at_local"]
                and party_size == rec["party_size"])

    def cancel_reservation(self, user_id, reference):
        with self.lock:
            rec = self.state["reservations"].get(reference)
            if rec is None or rec["user_id"] != user_id:
                raise ApiError(404, "not_found")
            if rec["status"] == "cancelled":
                return _public(rec)
            if self._cutoff_passed(rec):
                raise ApiError(409, "cutoff_passed")
            rec["status"] = "cancelled"
            rec["revision"] += 1
            _append_history(rec, "cancelled", [])
            self._bump_restaurant(rec["restaurant_id"])
            self._touch_series(rec, exception=False)
            return _public(rec)

    def patch_reservation(self, user_id, reference, body):
        with self.lock:
            rec = self.state["reservations"].get(reference)
            if rec is None or rec["user_id"] != user_id:
                raise ApiError(404, "not_found")
            if rec["status"] == "cancelled":
                raise ApiError(409, "reservation_cancelled")
            rest = self.state["restaurants"][rec["restaurant_id"]]
            self._check_expected_revision(body, rec)
            if self._cutoff_passed(rec):
                raise ApiError(409, "cutoff_passed")

            self._check_provided_types(body)
            table_ids = self._parse_selection_body(
                body, _reservation_table_ids(rec))
            starts_at_local = body.get("starts_at_local", rec["starts_at_local"])
            party_size = body.get("party_size", rec["party_size"])
            self._check_semantic_fields(starts_at_local, party_size)
            if self._is_noop(rest, rec, table_ids, starts_at_local, party_size):
                return _public(rec)
            info = self._resolve_booking(rest, table_ids, starts_at_local, party_size)
            if self._occupied(info, ignore=(rec["reference"],)):
                raise ApiError(409, "table_unavailable")

            self._apply_change(rec, info)
            self._bump_restaurant(rec["restaurant_id"])
            self._touch_series(rec, exception=True)
            return _public(rec)

    def _check_provided_types(self, body):
        if "table_id" in body and not isinstance(body["table_id"], str):
            raise ApiError(400, "malformed_request")
        if "table_ids" in body:
            raw = body["table_ids"]
            if not isinstance(raw, list):
                raise ApiError(400, "malformed_request")
            for item in raw:
                if not isinstance(item, str):
                    raise ApiError(400, "malformed_request")
        if "starts_at_local" in body and not isinstance(body["starts_at_local"], str):
            raise ApiError(400, "malformed_request")
        if "party_size" in body:
            party = body["party_size"]
            if isinstance(party, bool) or not isinstance(party, int) or party < 1:
                raise ApiError(422, "validation_failed")

    @staticmethod
    def _check_semantic_fields(starts_at_local, party_size):
        if not LOCAL_RE.match(starts_at_local):
            raise ApiError(422, "validation_failed")
        try:
            datetime.strptime(starts_at_local, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise ApiError(422, "validation_failed")
        if isinstance(party_size, bool) or not isinstance(party_size, int) or party_size < 1:
            raise ApiError(422, "validation_failed")

    def _cutoff_passed(self, rec):
        cutoff = rec["accepted_terms"]["cancellation_cutoff_minutes"]
        return time.time() >= rec["_start"] - cutoff * 60

    # ------------------------------------------------------------- moves
    def moves(self, user_id, key, body):
        return self._idempotent(
            user_id, MOVES_PATH, key, body,
            lambda: self._moves_locked(user_id, body))

    def _moves_locked(self, user_id, body):
        moves = body.get("moves")
        if not isinstance(moves, list) or not (1 <= len(moves) <= 8):
            raise ApiError(422, "validation_failed")

        references = []
        for move in moves:
            if not isinstance(move, dict):
                raise ApiError(422, "validation_failed")
            reference = move.get("reference")
            if not isinstance(reference, str):
                raise ApiError(422, "validation_failed")
            references.append(reference)
        if len(set(references)) != len(references):
            raise ApiError(422, "validation_failed")

        records = []
        for reference in references:
            rec = self.state["reservations"].get(reference)
            if rec is None or rec["user_id"] != user_id:
                raise ApiError(404, "not_found")
            records.append(rec)

        restaurant_ids = {rec["restaurant_id"] for rec in records}
        if len(restaurant_ids) != 1:
            raise ApiError(422, "validation_failed")
        rest = self.state["restaurants"][next(iter(restaurant_ids))]

        listed = set(references)
        infos = []  # None marks an unchanged (no-op) booking
        for rec, move in zip(records, moves):
            if rec["status"] == "cancelled":
                raise ApiError(409, "reservation_cancelled")
            self._check_expected_revision(move, rec)
            if self._cutoff_passed(rec):
                raise ApiError(409, "cutoff_passed")

            self._check_provided_types(move)
            table_ids = self._parse_selection_body(
                move, _reservation_table_ids(rec))
            starts_at_local = move.get("starts_at_local", rec["starts_at_local"])
            party_size = move.get("party_size", rec["party_size"])
            self._check_semantic_fields(starts_at_local, party_size)
            if self._is_noop(rest, rec, table_ids, starts_at_local, party_size):
                infos.append(None)
            else:
                infos.append(self._resolve_booking(
                    rest, table_ids, starts_at_local, party_size))

        resulting = []
        for rec, info in zip(records, infos):
            if info is None:
                resulting.append({
                    "table_ids": list(_reservation_table_ids(rec)),
                    "_start": rec["_start"], "_end": rec["_end"],
                })
            else:
                resulting.append(info)
        for i in range(len(resulting)):
            for j in range(i + 1, len(resulting)):
                a, b = resulting[i], resulting[j]
                if (set(a["table_ids"]) & set(b["table_ids"])
                        and _overlaps(a["_start"], a["_end"],
                                      b["_start"], b["_end"])):
                    raise ApiError(409, "table_unavailable")

        for info in infos:
            if info is not None and self._occupied(info, ignore=listed):
                raise ApiError(409, "table_unavailable")

        touched_series = set()
        changed = False
        for rec, info in zip(records, infos):
            if info is None:
                continue
            changed = True
            self._apply_change(rec, info)
            series_id = rec.get("series_id")
            if series_id is not None:
                self.state["series"][series_id]["occurrences"][
                    rec["series_index"]]["exception"] = True
                touched_series.add(series_id)
        for series_id in touched_series:
            self.state["series"][series_id]["revision"] += 1
        if changed:
            self._bump_restaurant(rest["id"])

        return 201, {"reservations": [_public(rec) for rec in records]}

    # ------------------------------------------------------ closure replans
    def _manager_restaurant(self, user_id, restaurant_id):
        rest = self.state["restaurants"].get(restaurant_id)
        if rest is None:
            raise ApiError(404, "not_found")
        if user_id not in rest.get("manager_user_ids", []):
            raise ApiError(403, "forbidden")
        return rest

    @staticmethod
    def _parse_instant(value):
        if not isinstance(value, str):
            raise ApiError(400, "malformed_request")
        if not INSTANT_RE.match(value):
            raise ApiError(422, "validation_failed")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise ApiError(422, "validation_failed")
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ApiError(422, "validation_failed")
        return parsed.timestamp()

    def create_replan(self, user_id, key, restaurant_id, body):
        path = f"/restaurants/{restaurant_id}/replans"
        return self._idempotent(
            user_id, path, key, body,
            lambda: self._replan_locked(user_id, restaurant_id, body))

    def _replan_locked(self, user_id, restaurant_id, body):
        rest = self._manager_restaurant(user_id, restaurant_id)
        for field in PLAN_BODY_FIELDS:
            if field not in body:
                raise ApiError(422, "validation_failed")
        table_id = body["table_id"]
        if not isinstance(table_id, str):
            raise ApiError(400, "malformed_request")
        from_ts = self._parse_instant(body["from"])
        to_ts = self._parse_instant(body["to"])
        if not from_ts < to_ts:
            raise ApiError(422, "validation_failed")
        if table_id not in {t["id"] for t in rest["tables"]}:
            raise ApiError(404, "not_found")

        considered = sorted(
            (r for r in self.state["reservations"].values()
             if r["status"] == "confirmed" and r["restaurant_id"] == restaurant_id
             and _overlaps(r["_start"], r["_end"], from_ts, to_ts)),
            key=lambda r: r["reference"])
        tables = rest["tables"]
        pairs = rest.get("combinable", [])
        if len(tables) > 6 or len(pairs) > 4 or len(considered) > 6:
            raise ApiError(422, "planning_limit")

        considered_refs = {r["reference"] for r in considered}
        blockers = [
            r for r in self.state["reservations"].values()
            if r["status"] == "confirmed" and r["restaurant_id"] == restaurant_id
            and r["reference"] not in considered_refs
        ] + self._closure_blockers(restaurant_id) + [
            {"table_ids": [table_id], "_start": from_ts, "_end": to_ts}
        ]

        option_list = [[t["id"]] for t in tables] + [list(p) for p in pairs]
        options = []  # per considered booking: [(rank, ids, capacity)]
        for rec in considered:
            caps = rec["accepted_terms"]["capacities"]
            feasible = []
            for rank, ids in enumerate(option_list):
                if any(tid not in caps for tid in ids):
                    continue
                capacity = sum(caps[tid] for tid in ids)
                if capacity < rec["party_size"]:
                    continue
                if not all(self._table_is_free(blockers, tid, rec["_start"], rec["_end"])
                           for tid in ids):
                    continue
                feasible.append((rank, ids, capacity))
            options.append(feasible)

        best = self._search_plan(considered, options)
        if best is None:
            raise ApiError(409, "no_feasible_plan")
        moved, unused, _ranks, chosen = best

        assignments = [
            {
                "reference": rec["reference"],
                "table_ids": list(ids),
                "changed": set(ids) != set(_reservation_table_ids(rec)),
            }
            for rec, ids in zip(considered, chosen)
        ]
        plan_id = self._new_plan_id()
        revision = self.state["restaurant_revision"].get(restaurant_id, 0)
        response = {
            "plan_id": plan_id,
            "restaurant_revision": revision,
            "closure": {"table_id": table_id, "from": body["from"], "to": body["to"]},
            "assignments": assignments,
            "moved_count": moved,
            "unused_seats": unused,
        }
        self.state["plans"][plan_id] = {
            "id": plan_id,
            "restaurant_id": restaurant_id,
            "base_revision": revision,
            "closure": {"table_id": table_id, "from": body["from"], "to": body["to"],
                        "from_ts": from_ts, "to_ts": to_ts},
            "assignments": copy.deepcopy(assignments),
            "applied_key": None,
        }
        return 201, response

    @staticmethod
    def _search_plan(considered, options):
        """Lexicographic optimum of (moved, unused seats, rank vector)."""
        count = len(considered)
        best = [None]
        nodes = [0]
        chosen = []
        ranks = []

        def dfs(index, moved, unused):
            nodes[0] += 1
            if nodes[0] > PLANNING_NODE_LIMIT:
                return
            current = best[0]
            if current is not None and (
                    moved > current[0] or (moved == current[0] and unused > current[1])):
                return
            if index == count:
                candidate = (moved, unused, tuple(ranks))
                if current is None or candidate < current[:3]:
                    best[0] = candidate + (list(chosen),)
                return
            rec = considered[index]
            for rank, ids, capacity in options[index]:
                clash = False
                for j, other_ids in enumerate(chosen):
                    other = considered[j]
                    if (set(ids) & set(other_ids)
                            and _overlaps(rec["_start"], rec["_end"],
                                          other["_start"], other["_end"])):
                        clash = True
                        break
                if clash:
                    continue
                chosen.append(ids)
                ranks.append(rank)
                dfs(index + 1,
                    moved + (1 if set(ids) != set(_reservation_table_ids(rec)) else 0),
                    unused + capacity - rec["party_size"])
                ranks.pop()
                chosen.pop()

        dfs(0, 0, 0)
        return best[0]

    def apply_replan(self, user_id, key, restaurant_id, plan_id, body):
        path = f"/restaurants/{restaurant_id}/replans/{plan_id}/apply"
        return self._idempotent(
            user_id, path, key, body,
            lambda: self._apply_replan_locked(user_id, key, restaurant_id, plan_id))

    def _apply_replan_locked(self, user_id, key, restaurant_id, plan_id):
        self._manager_restaurant(user_id, restaurant_id)
        plan = self.state["plans"].get(plan_id)
        if plan is None or plan["restaurant_id"] != restaurant_id:
            raise ApiError(404, "not_found")
        if plan["applied_key"] is not None:
            raise ApiError(409, "plan_already_applied")
        if plan["base_revision"] != self.state["restaurant_revision"].get(restaurant_id, 0):
            raise ApiError(409, "stale_plan")

        closure = plan["closure"]
        self.state["closures"].setdefault(restaurant_id, []).append({
            "table_id": closure["table_id"],
            "from": closure["from"], "to": closure["to"],
            "from_ts": closure["from_ts"], "to_ts": closure["to_ts"],
            "plan_id": plan_id,
        })
        records = []
        touched_series = set()
        for item in plan["assignments"]:
            rec = self.state["reservations"][item["reference"]]
            records.append(rec)
            if not item["changed"]:
                continue
            old_ids = list(_reservation_table_ids(rec))
            new_ids = list(item["table_ids"])
            rec["table_ids"] = new_ids
            if len(new_ids) == 1:
                rec["table_id"] = new_ids[0]
            else:
                rec.pop("table_id", None)
            rec["revision"] += 1
            _append_history(
                rec, "reassigned",
                [{"field": "table_ids", "from": old_ids, "to": new_ids}],
                plan_id=plan_id)
            if rec.get("series_id") is not None:
                touched_series.add(rec["series_id"])
        for series_id in touched_series:
            self.state["series"][series_id]["revision"] += 1
        plan["applied_key"] = key
        self._bump_restaurant(restaurant_id)
        return 201, {
            "plan_id": plan_id,
            "restaurant_revision": self.state["restaurant_revision"][restaurant_id],
            "reservations": [_public(rec) for rec in records],
        }

    def _new_plan_id(self):
        while True:
            candidate = "plan_" + uuid.uuid4().hex
            if candidate not in self.state["plans"]:
                return candidate

    # ------------------------------------------------------- series amend
    def amend_series(self, user_id, key, series_id, body):
        path = f"/series/{series_id}/amend"
        return self._idempotent(
            user_id, path, key, body,
            lambda: self._amend_series_locked(user_id, series_id, body))

    def _amend_series_locked(self, user_id, series_id, body):
        series = self.state["series"].get(series_id)
        if series is None or series["user_id"] != user_id:
            raise ApiError(404, "not_found")

        def bad():
            raise ApiError(422, "validation_failed")

        expected = body.get("expected_revision")
        from_index = body.get("from_index")
        local_time = body.get("local_time")
        for value in (expected, from_index):
            if isinstance(value, bool) or not isinstance(value, int):
                bad()
        if expected < 1 or not 0 <= from_index < len(series["occurrences"]):
            bad()
        if not isinstance(local_time, str) or not LOCAL_TIME_RE.match(local_time):
            bad()
        if int(local_time[:2]) > 23 or int(local_time[3:]) > 59:
            bad()
        if expected != series["revision"]:
            raise ApiError(409, "stale_revision")

        first = next(iter(series["occurrences"]))
        rest = self.state["restaurants"][
            self.state["reservations"][first["reference"]]["restaurant_id"]]
        changes = []  # (rec, info)
        for occ in series["occurrences"]:
            if occ["index"] < from_index or occ["exception"]:
                continue
            rec = self.state["reservations"][occ["reference"]]
            if rec["status"] == "cancelled":
                continue
            new_local = f"{occ['scheduled_date']}T{local_time}"
            if new_local == rec["starts_at_local"]:
                continue
            if self._cutoff_passed(rec):
                raise ApiError(409, "cutoff_passed")
            info = self._resolve_booking(
                rest, list(_reservation_table_ids(rec)), new_local, rec["party_size"])
            changes.append((rec, info))

        rewritten = {rec["reference"] for rec, _ in changes}
        for rec, info in changes:
            if self._occupied(info, ignore=rewritten):
                raise ApiError(409, "table_unavailable")
        for i in range(len(changes)):
            for j in range(i + 1, len(changes)):
                a, b = changes[i][1], changes[j][1]
                if (set(a["table_ids"]) & set(b["table_ids"])
                        and _overlaps(a["_start"], a["_end"], b["_start"], b["_end"])):
                    raise ApiError(409, "table_unavailable")

        if changes:
            for rec, info in changes:
                self._apply_change(rec, info)
            series["revision"] += 1
            self._bump_restaurant(rest["id"])
        return 201, _series_public(series, self.state["reservations"])

    # ------------------------------------------------------------- series
    def create_series(self, user_id, key, body):
        return self._idempotent(
            user_id, SERIES_PATH, key, body,
            lambda: self._series_locked(user_id, body))

    def _series_locked(self, user_id, body):
        if "anchor_reference" not in body:
            raise ApiError(422, "validation_failed")
        reference = body["anchor_reference"]
        if not isinstance(reference, str):
            raise ApiError(400, "malformed_request")
        for field, low, high in (("count", 2, 12), ("interval_weeks", 1, 4)):
            value = body.get(field)
            if (isinstance(value, bool) or not isinstance(value, int)
                    or value < low or value > high):
                raise ApiError(422, "validation_failed")
        count = body["count"]
        interval = body["interval_weeks"]

        anchor = self.state["reservations"].get(reference)
        if anchor is None or anchor["user_id"] != user_id:
            raise ApiError(404, "not_found")
        if anchor["status"] == "cancelled":
            raise ApiError(409, "reservation_cancelled")
        if anchor.get("series_id") is not None:
            raise ApiError(409, "already_in_series")
        if self._cutoff_passed(anchor):
            raise ApiError(409, "cutoff_passed")

        rest = self.state["restaurants"][anchor["restaurant_id"]]
        base = datetime.strptime(anchor["starts_at_local"], LOCAL_FMT)
        table_ids = list(_reservation_table_ids(anchor))
        infos = []
        for index in range(1, count):
            try:
                local = (base + timedelta(days=7 * interval * index)).strftime(LOCAL_FMT)
            except OverflowError:
                raise ApiError(422, "validation_failed")
            info = self._resolve_booking(rest, table_ids, local, anchor["party_size"])
            if self._occupied(info):
                raise ApiError(409, "table_unavailable")
            for other in infos:
                if (set(other["table_ids"]) & set(info["table_ids"])
                        and _overlaps(info["_start"], info["_end"],
                                      other["_start"], other["_end"])):
                    raise ApiError(409, "table_unavailable")
            infos.append(info)

        series_id = self._new_series_id()
        occurrences = [{"index": 0, "reference": anchor["reference"],
                        "exception": False,
                        "scheduled_date": anchor["starts_at_local"][:10]}]
        anchor["series_id"] = series_id
        anchor["series_index"] = 0
        for index, info in enumerate(infos, start=1):
            rec = self._new_record(user_id, info)
            rec["series_id"] = series_id
            rec["series_index"] = index
            occurrences.append({"index": index, "reference": rec["reference"],
                                "exception": False,
                                "scheduled_date": rec["starts_at_local"][:10]})
        series = {
            "id": series_id,
            "user_id": user_id,
            "interval_weeks": interval,
            "revision": 1,
            "occurrences": occurrences,
        }
        self.state["series"][series_id] = series
        self._bump_restaurant(rest["id"])
        return 201, _series_public(series, self.state["reservations"])

    def get_series(self, user_id, series_id):
        with self.lock:
            series = self.state["series"].get(series_id)
            if series is None or user_id is None or series["user_id"] != user_id:
                raise ApiError(404, "not_found")
            return _series_public(series, self.state["reservations"])

    def reset(self, fixture):
        if not isinstance(fixture, dict):
            raise ApiError(400, "malformed_request")
        try:
            candidate = self._build_from_fixture(fixture)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApiError(422, "validation_failed")
        with self.lock:
            self.state = candidate

    # ------------------------------------------------------- reset
    # ------------------------------------------------------- reset / export
    def export_document(self):
        with self.lock:
            state = {
                "users": [
                    {
                        "id": u["id"],
                        "email": u["email"],
                        "password_hash": u["password_hash"],
                        "display_name": u["display_name"],
                    }
                    for u in self.state["users"].values()
                ],
                "tokens": dict(self.state["tokens"]),
                "restaurants": [
                    copy.deepcopy(self.state["restaurants"][rid])
                    for rid in self.state["restaurant_order"]
                ],
                "reservations": [
                    self._export_reservation(r)
                    for r in self.state["reservations"].values()
                ],
                "receipts": [
                    {
                        "user_id": key[0],
                        "path": key[1],
                        "key": key[2],
                        "canonical": receipt["canonical"],
                        "status": receipt["status"],
                        "response": copy.deepcopy(receipt["response"]),
                    }
                    for key, receipt in self.state["receipts"].items()
                ],
                "policies": copy.deepcopy(self.state["policies"]),
                "restaurant_revisions": dict(self.state["restaurant_revision"]),
                "series": [copy.deepcopy(s) for s in self.state["series"].values()],
                "closures": copy.deepcopy(self.state["closures"]),
                "plans": [copy.deepcopy(p) for p in self.state["plans"].values()],
            }
            return {
                "track": "tablekeeper",
                "format_version": 1,
                "state": copy.deepcopy(state),
            }

    @staticmethod
    def _export_reservation(rec):
        table_ids = list(_reservation_table_ids(rec))
        payload = {
            "id": rec["id"],
            "reference": rec["reference"],
            "user_id": rec["user_id"],
            "restaurant_id": rec["restaurant_id"],
            "table_ids": table_ids,
            "party_size": rec["party_size"],
            "status": rec["status"],
            "starts_at_local": rec["starts_at_local"],
            "starts_at": rec["starts_at"],
            "ends_at": rec["ends_at"],
            "created_at": rec["created_at"],
            "revision": rec["revision"],
            "accepted_terms": copy.deepcopy(rec["accepted_terms"]),
            "history": copy.deepcopy(rec["history"]),
        }
        if len(table_ids) == 1:
            payload["table_id"] = table_ids[0]
        if rec.get("series_id") is not None:
            payload["series_id"] = rec["series_id"]
            payload["series_index"] = rec["series_index"]
        return payload

    def import_document(self, document):
        if not isinstance(document, dict):
            raise ApiError(400, "malformed_request")
        if document.get("track") != "tablekeeper" or document.get("format_version") != 1:
            raise ApiError(422, "validation_failed")
        try:
            candidate = self._build_from_export(document.get("state"))
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            raise ApiError(422, "validation_failed")
        with self.lock:
            self.state = candidate

    # ---------------------------------------------------- state construction
    def _build_from_fixture(self, fixture):
        users_raw = fixture.get("users", [])
        restaurants_raw = fixture.get("restaurants", [])
        reservations_raw = fixture.get("reservations", [])
        if not isinstance(users_raw, list):
            _invalid()
        if not isinstance(restaurants_raw, list):
            _invalid()
        if not isinstance(reservations_raw, list):
            _invalid()

        users = {}
        by_email = {}
        for raw in users_raw:
            user = self._parse_user_fixture(raw)
            if user["id"] in users or user["email_lower"] in by_email:
                _invalid()
            users[user["id"]] = user
            by_email[user["email_lower"]] = user["id"]

        restaurants = {}
        order = []
        for raw in restaurants_raw:
            rest = self._parse_restaurant(raw, restaurants)
            restaurants[rest["id"]] = rest
            order.append(rest["id"])

        reservations = {}
        reservation_ids = set()
        created = _now_iso()
        for raw in reservations_raw:
            rec = self._parse_reservation_fixture(raw, restaurants, users, created)
            if rec["reference"] in reservations or rec["id"] in reservation_ids:
                _invalid()
            reservations[rec["reference"]] = rec
            reservation_ids.add(rec["id"])

        return {
            "users": users,
            "by_email": by_email,
            "tokens": {},
            "restaurants": restaurants,
            "restaurant_order": order,
            "reservations": reservations,
            "reservation_ids": reservation_ids,
            "receipts": {},
            "policies": {},
            "restaurant_revision": {rid: 0 for rid in restaurants},
            "series": {},
            "closures": {},
            "plans": {},
        }

    def _build_from_export(self, state):
        if not isinstance(state, dict):
            _invalid()

        users_raw = state.get("users")
        if not isinstance(users_raw, list):
            _invalid()
        users = {}
        by_email = {}
        for raw in users_raw:
            if not isinstance(raw, dict):
                _invalid()
            user_id = raw.get("id")
            email = raw.get("email")
            password_hash = raw.get("password_hash")
            display_name = raw.get("display_name", "")
            if not isinstance(user_id, str) or not user_id or len(user_id) > 64:
                _invalid()
            if user_id in users:
                _invalid()
            if not isinstance(email, str) or not email:
                _invalid()
            lower = email.lower()
            if lower in by_email:
                _invalid()
            if not isinstance(password_hash, str) or not password_hash:
                _invalid()
            if not isinstance(display_name, str):
                _invalid()
            users[user_id] = {
                "id": user_id,
                "email": email,
                "email_lower": lower,
                "password_hash": password_hash,
                "display_name": display_name,
            }
            by_email[lower] = user_id

        tokens_raw = state.get("tokens")
        if not isinstance(tokens_raw, dict):
            _invalid()
        tokens = {}
        for token, user_id in tokens_raw.items():
            if not isinstance(token, str) or not isinstance(user_id, str):
                _invalid()
            if user_id not in users:
                _invalid()
            tokens[token] = user_id

        restaurants_raw = state.get("restaurants")
        if not isinstance(restaurants_raw, list):
            _invalid()
        restaurants = {}
        order = []
        for raw in restaurants_raw:
            rest = self._parse_restaurant(raw, restaurants)
            restaurants[rest["id"]] = rest
            order.append(rest["id"])

        reservations_raw = state.get("reservations")
        if not isinstance(reservations_raw, list):
            _invalid()
        reservations = {}
        reservation_ids = set()
        for raw in reservations_raw:
            rec = self._parse_reservation_export(raw, restaurants, users)
            if rec["reference"] in reservations or rec["id"] in reservation_ids:
                _invalid()
            reservations[rec["reference"]] = rec
            reservation_ids.add(rec["id"])

        receipts_raw = state.get("receipts", [])
        if not isinstance(receipts_raw, list):
            _invalid()
        receipts = {}
        for raw in receipts_raw:
            if not isinstance(raw, dict):
                _invalid()
            user_id = raw.get("user_id")
            path = raw.get("path")
            key = raw.get("key")
            canonical = raw.get("canonical")
            status = raw.get("status")
            response = raw.get("response")
            if not isinstance(user_id, str) or user_id not in users:
                _invalid()
            if not isinstance(path, str) or not isinstance(key, str):
                _invalid()
            if not isinstance(canonical, str) or not isinstance(status, int) or isinstance(status, bool):
                _invalid()
            receipts[(user_id, path, key)] = {
                "canonical": canonical,
                "status": status,
                "response": copy.deepcopy(response),
            }

        policies = {}
        policies_raw = state.get("policies", {})
        if not isinstance(policies_raw, dict):
            _invalid()
        for rid, items in policies_raw.items():
            if rid not in restaurants or not isinstance(items, list):
                _invalid()
            stored = []
            for position, raw in enumerate(items, start=1):
                if not isinstance(raw, dict):
                    _invalid()
                try:
                    policy = self._validate_policy(restaurants[rid], raw)
                except ApiError:
                    _invalid()
                if raw.get("policy_version") != position:
                    _invalid()
                policy["policy_version"] = position
                stored.append(policy)
            policies[rid] = stored

        revisions = {rid: 0 for rid in restaurants}
        revisions_raw = state.get("restaurant_revisions", {})
        if not isinstance(revisions_raw, dict):
            _invalid()
        for rid, value in revisions_raw.items():
            if rid not in restaurants or isinstance(value, bool) \
                    or not isinstance(value, int) or value < 0:
                _invalid()
            revisions[rid] = value

        series = {}
        series_raw = state.get("series", [])
        if not isinstance(series_raw, list):
            _invalid()
        for raw in series_raw:
            if not isinstance(raw, dict):
                _invalid()
            series_id = raw.get("id")
            owner = raw.get("user_id")
            interval = raw.get("interval_weeks")
            revision = raw.get("revision")
            occ_raw = raw.get("occurrences")
            if not isinstance(series_id, str) or not series_id or series_id in series:
                _invalid()
            if not isinstance(owner, str) or owner not in users:
                _invalid()
            for number in (interval, revision):
                if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                    _invalid()
            if not isinstance(occ_raw, list) or not occ_raw:
                _invalid()
            occurrences = []
            for position, occ in enumerate(occ_raw):
                if not isinstance(occ, dict):
                    _invalid()
                reference = occ.get("reference")
                exception = occ.get("exception")
                if occ.get("index") != position or isinstance(occ.get("index"), bool):
                    _invalid()
                if not isinstance(reference, str) or reference not in reservations:
                    _invalid()
                if not isinstance(exception, bool):
                    _invalid()
                rec = reservations[reference]
                rec["series_id"] = series_id
                rec["series_index"] = position
                scheduled = occ.get("scheduled_date")
                if scheduled is not None:
                    if not isinstance(scheduled, str) or not DATE_RE.match(scheduled):
                        _invalid()
                    date_cls.fromisoformat(scheduled)
                occurrences.append({"index": position, "reference": reference,
                                    "exception": exception,
                                    "scheduled_date": scheduled})
            self._derive_scheduled_dates(occurrences, reservations, interval)
            series[series_id] = {
                "id": series_id, "user_id": owner, "interval_weeks": interval,
                "revision": revision, "occurrences": occurrences,
            }
        for rec in reservations.values():
            sid = rec.get("series_id")
            if sid is not None and (sid not in series
                                    or series[sid]["occurrences"][rec["series_index"]]
                                    ["reference"] != rec["reference"]):
                _invalid()

        closures = {}
        closures_raw = state.get("closures", {})
        if not isinstance(closures_raw, dict):
            _invalid()
        for rid, items in closures_raw.items():
            if rid not in restaurants or not isinstance(items, list):
                _invalid()
            table_ids = {t["id"] for t in restaurants[rid]["tables"]}
            stored = []
            for item in items:
                if not isinstance(item, dict) or item.get("table_id") not in table_ids:
                    _invalid()
                for field in ("from_ts", "to_ts"):
                    value = item.get(field)
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        _invalid()
                if not item["from_ts"] < item["to_ts"]:
                    _invalid()
                stored.append(copy.deepcopy(item))
            closures[rid] = stored

        plans = {}
        plans_raw = state.get("plans", [])
        if not isinstance(plans_raw, list):
            _invalid()
        for raw in plans_raw:
            if not isinstance(raw, dict):
                _invalid()
            plan_id = raw.get("id")
            if (not isinstance(plan_id, str) or plan_id in plans
                    or raw.get("restaurant_id") not in restaurants
                    or not isinstance(raw.get("assignments"), list)
                    or not isinstance(raw.get("closure"), dict)
                    or isinstance(raw.get("base_revision"), bool)
                    or not isinstance(raw.get("base_revision"), int)):
                _invalid()
            plans[plan_id] = copy.deepcopy(raw)

        return {
            "users": users,
            "by_email": by_email,
            "tokens": tokens,
            "restaurants": restaurants,
            "restaurant_order": order,
            "reservations": reservations,
            "reservation_ids": reservation_ids,
            "receipts": receipts,
            "policies": policies,
            "restaurant_revision": revisions,
            "series": series,
            "closures": closures,
            "plans": plans,
        }

    @staticmethod
    def _derive_scheduled_dates(occurrences, reservations, interval):
        """Fill ``scheduled_date`` for imported series that predate stage 4."""
        if all(o["scheduled_date"] is not None for o in occurrences):
            return
        step = timedelta(days=7 * interval)
        base = None
        for occ in occurrences:
            rec = reservations[occ["reference"]]
            if not occ["exception"]:
                day = date_cls.fromisoformat(rec["starts_at_local"][:10])
                base = day - step * occ["index"]
                break
        if base is None:
            base = date_cls.fromisoformat(
                reservations[occurrences[0]["reference"]]["starts_at_local"][:10])
        for occ in occurrences:
            if occ["scheduled_date"] is None:
                occ["scheduled_date"] = (base + step * occ["index"]).isoformat()

    @staticmethod
    def _parse_user_fixture(raw):
        if not isinstance(raw, dict):
            _invalid()
        user_id = raw.get("id")
        email = raw.get("email")
        password = raw.get("password")
        display_name = raw.get("display_name", "")
        if not isinstance(user_id, str) or not user_id or len(user_id) > 64:
            _invalid()
        if not isinstance(email, str) or not email:
            _invalid()
        if not isinstance(password, str):
            _invalid()
        if not isinstance(display_name, str):
            _invalid()
        return {
            "id": user_id,
            "email": email,
            "email_lower": email.lower(),
            "password_hash": hash_password(password),
            "display_name": display_name,
        }

    @staticmethod
    def _parse_restaurant(raw, seen):
        if not isinstance(raw, dict):
            _invalid()
        restaurant_id = raw.get("id")
        name = raw.get("name")
        tz_name = raw.get("timezone")
        slot = raw.get("slot_minutes")
        duration = raw.get("reservation_duration_minutes")
        cutoff = raw.get("cancellation_cutoff_minutes")
        if not isinstance(restaurant_id, str) or not restaurant_id or len(restaurant_id) > 64:
            _invalid()
        if restaurant_id in seen:
            _invalid()
        if not isinstance(name, str) or not isinstance(tz_name, str):
            _invalid()
        try:
            ZoneInfo(tz_name)
        except Exception:
            _invalid()
        for value in (slot, duration):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                _invalid()
        if isinstance(cutoff, bool) or not isinstance(cutoff, int) or cutoff < 0:
            _invalid()

        hours_raw = raw.get("opening_hours")
        if not isinstance(hours_raw, list):
            _invalid()
        hours = []
        for entry in hours_raw:
            if not isinstance(entry, dict):
                _invalid()
            weekday = entry.get("weekday")
            if weekday not in WEEKDAY_INDEX:
                _invalid()
            opens = _parse_hhmm(entry.get("opens"))
            closes = _parse_hhmm(entry.get("closes"))
            if closes <= opens:
                _invalid()
            hours.append(dict(entry))

        tables_raw = raw.get("tables")
        if not isinstance(tables_raw, list):
            _invalid()
        tables = []
        table_ids = set()
        for table in tables_raw:
            if not isinstance(table, dict):
                _invalid()
            table_id = table.get("id")
            capacity = table.get("capacity")
            if not isinstance(table_id, str) or not table_id or len(table_id) > 64:
                _invalid()
            if table_id in table_ids:
                _invalid()
            if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
                _invalid()
            table_ids.add(table_id)
            tables.append(dict(table))

        combinable_raw = raw.get("combinable", [])
        if not isinstance(combinable_raw, list):
            _invalid()
        combinable = []
        seen_pairs = set()
        for entry in combinable_raw:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                _invalid()
            first, second = entry
            if not isinstance(first, str) or not isinstance(second, str):
                _invalid()
            if first == second:
                _invalid()
            if first not in table_ids or second not in table_ids:
                _invalid()
            key = frozenset((first, second))
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            combinable.append([first, second])

        managers = raw.get("manager_user_ids", [])
        if not isinstance(managers, list) or not all(isinstance(m, str) for m in managers):
            _invalid()

        rest = dict(raw)
        rest["opening_hours"] = hours
        rest["tables"] = tables
        rest["combinable"] = combinable
        seen[restaurant_id] = True
        return rest

    @staticmethod
    def _parse_reservation_tables(raw, rest):
        has_id = "table_id" in raw
        has_ids = "table_ids" in raw
        if has_ids:
            raw_ids = raw.get("table_ids")
            if not isinstance(raw_ids, list) or not (1 <= len(raw_ids) <= 2):
                _invalid()
            table_ids = []
            for item in raw_ids:
                if not isinstance(item, str):
                    _invalid()
                table_ids.append(item)
            if len(set(table_ids)) != len(table_ids):
                _invalid()
        elif has_id:
            raw_id = raw.get("table_id")
            if not isinstance(raw_id, str):
                _invalid()
            table_ids = [raw_id]
        else:
            _invalid()
        valid_ids = {t["id"] for t in rest["tables"]}
        for table_id in table_ids:
            if table_id not in valid_ids:
                _invalid()
        return table_ids

    @classmethod
    def _parse_reservation_fixture(cls, raw, restaurants, users, created_default):
        if not isinstance(raw, dict):
            _invalid()
        res_id = raw.get("id")
        reference = raw.get("reference")
        user_id = raw.get("user_id")
        restaurant_id = raw.get("restaurant_id")
        party_size = raw.get("party_size")
        starts_at_local = raw.get("starts_at_local")
        status = raw.get("status", "confirmed")

        if not isinstance(res_id, str) or not res_id or len(res_id) > 64:
            _invalid()
        if not isinstance(reference, str) or not REF_RE.match(reference):
            _invalid()
        if not isinstance(user_id, str) or user_id not in users:
            _invalid()
        if not isinstance(restaurant_id, str) or restaurant_id not in restaurants:
            _invalid()
        rest = restaurants[restaurant_id]
        table_ids = cls._declared_order(
            rest, cls._parse_reservation_tables(raw, rest))
        if isinstance(party_size, bool) or not isinstance(party_size, int) or party_size < 1:
            _invalid()
        if not isinstance(starts_at_local, str) or not LOCAL_RE.match(starts_at_local):
            _invalid()
        try:
            naive = datetime.strptime(starts_at_local, LOCAL_FMT)
        except ValueError:
            _invalid()
        start_utc = resolve_local(naive, rest["timezone"])
        if start_utc is None:
            _invalid()
        end_utc = start_utc + timedelta(minutes=rest["reservation_duration_minutes"])
        if status not in ("confirmed", "cancelled"):
            _invalid()
        created_at = raw.get("created_at")
        if not isinstance(created_at, str) or not created_at:
            created_at = created_default

        rec = {
            "id": res_id,
            "reference": reference,
            "user_id": user_id,
            "restaurant_id": restaurant_id,
            "table_ids": table_ids,
            "party_size": party_size,
            "status": status,
            "starts_at_local": starts_at_local,
            "starts_at": render_local(start_utc, rest["timezone"]),
            "ends_at": render_local(end_utc, rest["timezone"]),
            "created_at": created_at,
            "revision": 1,
            "accepted_terms": _base_terms(rest),
            "history": [],
            "_start": start_utc.timestamp(),
            "_end": end_utc.timestamp(),
        }
        if len(table_ids) == 1:
            rec["table_id"] = table_ids[0]
        _append_history(rec, "created", _created_changes(rec), at=created_at)
        return rec

    @staticmethod
    def _valid_terms(terms):
        if not isinstance(terms, dict):
            _invalid()
        for field in TERMS_KEYS:
            if field not in terms:
                _invalid()
        version = terms["policy_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            _invalid()
        if not isinstance(terms["opening_hours"], list):
            _invalid()
        if not isinstance(terms["capacities"], dict):
            _invalid()
        return copy.deepcopy({field: terms[field] for field in TERMS_KEYS})

    @staticmethod
    def _valid_history(entries):
        if not isinstance(entries, list) or not entries:
            _invalid()
        for position, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict) or entry.get("seq") != position:
                _invalid()
            if entry.get("event") not in HISTORY_EVENTS:
                _invalid()
            if not isinstance(entry.get("at"), str):
                _invalid()
            if not isinstance(entry.get("changes"), list):
                _invalid()
            revision = entry.get("revision")
            if isinstance(revision, bool) or not isinstance(revision, int):
                _invalid()
            if not isinstance(entry.get("accepted_terms"), dict):
                _invalid()
        return copy.deepcopy(entries)

    @classmethod
    def _parse_reservation_export(cls, raw, restaurants, users):
        if not isinstance(raw, dict):
            _invalid()
        rec = cls._parse_reservation_fixture(raw, restaurants, users, _now_iso())
        starts_at = raw.get("starts_at")
        ends_at = raw.get("ends_at")
        if not isinstance(starts_at, str) or not isinstance(ends_at, str):
            _invalid()
        try:
            start_dt = datetime.fromisoformat(starts_at)
            end_dt = datetime.fromisoformat(ends_at)
        except ValueError:
            _invalid()
        if start_dt.tzinfo is None or end_dt.tzinfo is None:
            _invalid()
        rec["starts_at"] = starts_at
        rec["ends_at"] = ends_at
        rec["_start"] = start_dt.timestamp()
        rec["_end"] = end_dt.timestamp()

        revision = raw.get("revision")
        if revision is not None:
            if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
                _invalid()
            rec["revision"] = revision
        if raw.get("accepted_terms") is not None:
            rec["accepted_terms"] = cls._valid_terms(raw["accepted_terms"])
        if raw.get("history") is not None:
            rec["history"] = cls._valid_history(raw["history"])
        return rec

    # ------------------------------------------------------------- ids
    def _new_user_id(self):
        while True:
            candidate = "u_" + uuid.uuid4().hex
            if candidate not in self.state["users"]:
                return candidate

    def _new_reservation_id(self):
        while True:
            candidate = "res_" + uuid.uuid4().hex
            if candidate not in self.state["reservation_ids"]:
                return candidate

    def _new_reference(self):
        while True:
            candidate = "".join(secrets.choice(REF_ALPHABET) for _ in range(8))
            if candidate not in self.state["reservations"]:
                return candidate

    def _new_series_id(self):
        while True:
            candidate = "ser_" + uuid.uuid4().hex
            if candidate not in self.state["series"]:
                return candidate

