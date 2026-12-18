"""Tablekeeper Stage 2 domain logic.

Extends the Stage 1 reservations engine with combined-table (pair) bookings and
combined-table-aware availability. All mutable state lives in ``Service.state``.
Every check-then-commit path takes ``Service.lock`` so that double booking,
concurrent idempotent replays and batch moves are atomic.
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
    }
    if len(table_ids) == 1:
        payload["table_id"] = table_ids[0]
    return payload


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
        }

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

        with self.lock:
            rest = self.state["restaurants"].get(restaurant_id)
            if rest is None:
                raise ApiError(404, "not_found")
            reservations = list(self.state["reservations"].values())

        return self._availability(rest, target, party_size, reservations)

    @staticmethod
    def _opening_entry(rest, day):
        weekday = day.weekday()
        return next(
            (h for h in rest["opening_hours"]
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
    def _slot_violation(rest, minutes, end_utc, opens, closes, closes_utc):
        if minutes < opens or minutes >= closes:
            return "outside_opening_hours"
        if end_utc > closes_utc:
            return "outside_opening_hours"
        if (minutes - opens) % rest["slot_minutes"] != 0:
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

    def _availability(self, rest, target, party_size, reservations):
        tz = rest["timezone"]
        entry = self._opening_entry(rest, target)
        if entry is None:
            return {
                "restaurant_id": rest["id"],
                "date": target.isoformat(),
                "timezone": tz,
                "slots": [],
            }

        opens = _parse_hhmm(entry["opens"])
        closes = _parse_hhmm(entry["closes"])
        slot = rest["slot_minutes"]
        duration = rest["reservation_duration_minutes"]
        closes_utc = self._closing_instant(rest, target, closes)

        confirmed = [
            r for r in reservations
            if r["status"] == "confirmed" and r["restaurant_id"] == rest["id"]
        ]
        combinable = rest.get("combinable", [])
        tables_by_id = {t["id"]: t for t in rest["tables"]}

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
                        rest, minutes, end_utc, opens, closes, closes_utc) is None:
                    start_ts = start_utc.timestamp()
                    end_ts = end_utc.timestamp()
                    available = []
                    options = []
                    for table in rest["tables"]:
                        if table["capacity"] < party_size:
                            continue
                        if not self._table_is_free(
                                confirmed, table["id"], start_ts, end_ts):
                            continue
                        available.append(table["id"])
                        options.append({
                            "table_ids": [table["id"]],
                            "capacity": table["capacity"],
                        })
                    for pair in combinable:
                        capacity = sum(
                            tables_by_id[pid]["capacity"] for pid in pair
                        )
                        if capacity < party_size:
                            continue
                        if all(self._table_is_free(confirmed, pid, start_ts, end_ts)
                               for pid in pair):
                            options.append({
                                "table_ids": list(pair),
                                "capacity": capacity,
                            })
                    slots.append({
                        "starts_at_local": f"{target.isoformat()}T{minutes // 60:02d}:{minutes % 60:02d}",
                        "starts_at": render_local(start_utc, tz),
                        "available_table_ids": available,
                        "available_options": options,
                    })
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
        canonical = canonical_json(body)
        with self.lock:
            receipt_key = (user_id, RESERVATION_PATH, key)
            receipt = self.state["receipts"].get(receipt_key)
            if receipt is not None:
                if receipt["canonical"] == canonical:
                    return 200, copy.deepcopy(receipt["response"])
                raise ApiError(409, "idempotency_key_reuse")

            status, payload = self._create_locked(user_id, body)
            self.state["receipts"][receipt_key] = {
                "canonical": canonical,
                "status": status,
                "response": copy.deepcopy(payload),
            }
            return status, payload

    def _create_locked(self, user_id, body):
        restaurant_id, table_ids, starts_at_local, party_size = self._create_fields(body)
        rest = self.state["restaurants"].get(restaurant_id)
        if rest is None:
            raise ApiError(404, "not_found")
        info = self._resolve_booking(rest, table_ids, starts_at_local, party_size)
        for rec in self.state["reservations"].values():
            if (rec["status"] == "confirmed"
                    and rec["restaurant_id"] == restaurant_id
                    and set(_reservation_table_ids(rec)) & set(info["table_ids"])
                    and _overlaps(info["_start"], info["_end"],
                                  rec["_start"], rec["_end"])):
                raise ApiError(409, "table_unavailable")

        rec = {
            "id": self._new_reservation_id(),
            "reference": self._new_reference(),
            "user_id": user_id,
            "status": "confirmed",
            "created_at": _now_iso(),
            **info,
        }
        self.state["reservations"][rec["reference"]] = rec
        self.state["reservation_ids"].add(rec["id"])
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
            datetime.strptime(starts_at_local, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise ApiError(422, "validation_failed")
        if isinstance(party_size, bool) or not isinstance(party_size, int):
            raise ApiError(422, "validation_failed")
        if party_size < 1:
            raise ApiError(422, "validation_failed")

        table_ids = self._parse_selection_body(body, None)
        return restaurant_id, table_ids, starts_at_local, party_size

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

        naive = datetime.strptime(starts_at_local, "%Y-%m-%dT%H:%M")
        start_utc = resolve_local(naive, rest["timezone"])
        if start_utc is None:
            raise ApiError(422, "invalid_local_time")

        entry = self._opening_entry(rest, naive)
        if entry is None:
            raise ApiError(422, "outside_opening_hours")
        opens = _parse_hhmm(entry["opens"])
        closes = _parse_hhmm(entry["closes"])
        duration = rest["reservation_duration_minutes"]
        minutes = naive.hour * 60 + naive.minute
        end_utc = start_utc + timedelta(minutes=duration)
        closes_utc = self._closing_instant(rest, naive, closes)
        violation = self._slot_violation(
            rest, minutes, end_utc, opens, closes, closes_utc
        )
        if violation is not None:
            raise ApiError(422, violation)

        capacity = sum(tables_by_id[table_id]["capacity"] for table_id in table_ids)
        if party_size > capacity:
            raise ApiError(422, "party_exceeds_capacity")

        info = {
            "restaurant_id": rest["id"],
            "table_ids": list(table_ids),
            "party_size": party_size,
            "starts_at_local": starts_at_local,
            "starts_at": render_local(start_utc, rest["timezone"]),
            "ends_at": render_local(end_utc, rest["timezone"]),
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

    def cancel_reservation(self, user_id, reference):
        with self.lock:
            rec = self.state["reservations"].get(reference)
            if rec is None or rec["user_id"] != user_id:
                raise ApiError(404, "not_found")
            if rec["status"] == "cancelled":
                return _public(rec)
            rest = self.state["restaurants"][rec["restaurant_id"]]
            if self._cutoff_passed(rec, rest):
                raise ApiError(409, "cutoff_passed")
            rec["status"] = "cancelled"
            return _public(rec)

    def patch_reservation(self, user_id, reference, body):
        with self.lock:
            rec = self.state["reservations"].get(reference)
            if rec is None or rec["user_id"] != user_id:
                raise ApiError(404, "not_found")
            if rec["status"] == "cancelled":
                raise ApiError(409, "reservation_cancelled")
            rest = self.state["restaurants"][rec["restaurant_id"]]
            if self._cutoff_passed(rec, rest):
                raise ApiError(409, "cutoff_passed")

            self._check_provided_types(body)
            table_ids = self._parse_selection_body(
                body, _reservation_table_ids(rec))
            starts_at_local = body.get("starts_at_local", rec["starts_at_local"])
            party_size = body.get("party_size", rec["party_size"])
            self._check_semantic_fields(starts_at_local, party_size)
            info = self._resolve_booking(rest, table_ids, starts_at_local, party_size)

            for other in self.state["reservations"].values():
                if other is rec:
                    continue
                if (other["status"] == "confirmed"
                        and other["restaurant_id"] == info["restaurant_id"]
                        and set(_reservation_table_ids(other)) & set(info["table_ids"])
                        and _overlaps(info["_start"], info["_end"],
                                      other["_start"], other["_end"])):
                    raise ApiError(409, "table_unavailable")

            rec.pop("table_id", None)
            rec.update(info)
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

    def _cutoff_passed(self, rec, rest):
        cutoff = rest.get("cancellation_cutoff_minutes", 0)
        return time.time() >= rec["_start"] - cutoff * 60

    # ------------------------------------------------------------- moves
    def moves(self, user_id, key, body):
        canonical = canonical_json(body)
        with self.lock:
            receipt_key = (user_id, MOVES_PATH, key)
            receipt = self.state["receipts"].get(receipt_key)
            if receipt is not None:
                if receipt["canonical"] == canonical:
                    return 200, copy.deepcopy(receipt["response"])
                raise ApiError(409, "idempotency_key_reuse")

            status, payload = self._moves_locked(user_id, body)
            self.state["receipts"][receipt_key] = {
                "canonical": canonical,
                "status": status,
                "response": copy.deepcopy(payload),
            }
            return status, payload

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
        infos = []
        for rec, move in zip(records, moves):
            if rec["status"] == "cancelled":
                raise ApiError(409, "reservation_cancelled")
            if self._cutoff_passed(rec, rest):
                raise ApiError(409, "cutoff_passed")

            self._check_provided_types(move)
            table_ids = self._parse_selection_body(
                move, _reservation_table_ids(rec))
            starts_at_local = move.get("starts_at_local", rec["starts_at_local"])
            party_size = move.get("party_size", rec["party_size"])
            self._check_semantic_fields(starts_at_local, party_size)
            infos.append(self._resolve_booking(rest, table_ids,
                                               starts_at_local, party_size))

        for i in range(len(infos)):
            for j in range(i + 1, len(infos)):
                a, b = infos[i], infos[j]
                if (set(a["table_ids"]) & set(b["table_ids"])
                        and _overlaps(a["_start"], a["_end"],
                                      b["_start"], b["_end"])):
                    raise ApiError(409, "table_unavailable")

        for info in infos:
            for other in self.state["reservations"].values():
                if other["reference"] in listed:
                    continue
                if (other["status"] == "confirmed"
                        and other["restaurant_id"] == info["restaurant_id"]
                        and set(_reservation_table_ids(other)) & set(info["table_ids"])
                        and _overlaps(info["_start"], info["_end"],
                                      other["_start"], other["_end"])):
                    raise ApiError(409, "table_unavailable")

        for rec, info in zip(records, infos):
            rec.pop("table_id", None)
            rec.update(info)

        return 201, {"reservations": [_public(rec) for rec in records]}

    # ------------------------------------------------------- reset / export
    def reset(self, fixture):
        if not isinstance(fixture, dict):
            raise ApiError(400, "malformed_request")
        try:
            candidate = self._build_from_fixture(fixture)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApiError(422, "validation_failed")
        with self.lock:
            self.state = candidate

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
        }
        if len(table_ids) == 1:
            payload["table_id"] = table_ids[0]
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

        return {
            "users": users,
            "by_email": by_email,
            "tokens": tokens,
            "restaurants": restaurants,
            "restaurant_order": order,
            "reservations": reservations,
            "reservation_ids": reservation_ids,
            "receipts": receipts,
        }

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
        table_ids = cls._parse_reservation_tables(raw, rest)
        if isinstance(party_size, bool) or not isinstance(party_size, int) or party_size < 1:
            _invalid()
        if not isinstance(starts_at_local, str) or not LOCAL_RE.match(starts_at_local):
            _invalid()
        try:
            naive = datetime.strptime(starts_at_local, "%Y-%m-%dT%H:%M")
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
            "_start": start_utc.timestamp(),
            "_end": end_utc.timestamp(),
        }
        if len(table_ids) == 1:
            rec["table_id"] = table_ids[0]
        return rec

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
