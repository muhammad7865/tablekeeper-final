"""Capture screenshots and one API transcript from a running stage-4 service.

Usage (from WSL):  python capture_screenshots.py http://127.0.0.1:8095 <out-dir>   (Windows Python with playwright)
The service must be freshly started with the default demo data (no reset).
"""
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone

from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")
# Optional: path to a specific Chromium; default is Playwright's own browser.
CHROME = os.environ.get("CHROME_PATH") or None


def tid(page, name):
    return page.locator(f'[data-testid="{name}"]')


def api(method, path, body=None, token=None, key=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    if key:
        req.add_header("Idempotency-Key", key)
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read()
        return resp.status, (json.loads(raw) if raw else None)


search_day = (date.today() + timedelta(days=4)).isoformat()
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=CHROME)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(BASE + "/login")
    page.screenshot(path=f"{OUT}/01-login.png")
    tid(page, "login-email").fill("demo@tablekeeper.test")
    tid(page, "login-password").fill("demo-password")
    tid(page, "login-submit").click()
    tid(page, "current-user").wait_for(timeout=5000)
    page.goto(BASE + "/")
    tid(page, "restaurant-select").wait_for(timeout=5000)
    page.screenshot(path=f"{OUT}/02-home-signed-in.png")
    tid(page, "restaurant-select").select_option("r_anker")
    tid(page, "date-input").fill(search_day)
    tid(page, "party-size-input").fill("2")
    tid(page, "search-button").click()
    tid(page, "availability-grid").wait_for(timeout=5000)
    page.screenshot(path=f"{OUT}/03-availability.png", full_page=True)
    page.locator('[data-available="true"]').first.click()
    tid(page, "booking-form").wait_for(timeout=5000)
    page.screenshot(path=f"{OUT}/04-booking-form.png", full_page=True)
    tid(page, "booking-submit").click()
    tid(page, "confirmation").wait_for(timeout=5000)
    page.screenshot(path=f"{OUT}/05-confirmation.png", full_page=True)
    reference = tid(page, "confirmation-reference").inner_text().strip()
    page.goto(BASE + "/lookup")
    tid(page, "lookup-reference-input").fill(reference)
    tid(page, "lookup-submit").click()
    tid(page, "reservation-detail").wait_for(timeout=5000)
    page.screenshot(path=f"{OUT}/06-lookup.png", full_page=True)
    mobile = browser.new_page(viewport={"width": 375, "height": 812})
    mobile.goto(BASE + "/")
    tid(mobile, "restaurant-select").wait_for(timeout=5000)
    mobile.screenshot(path=f"{OUT}/07-mobile-375.png", full_page=True)
    browser.close()

# Manager replan preview (API only; the spec has no replan screen).
status, login = api("POST", "/auth/login", {"email": "manager@tablekeeper.test",
                                           "password": "manager-password"})
token = login["token"]
booked_day = date.today() + timedelta(days=3)  # DEMO0001 is seeded 3 days ahead at 19:00 on t_3
# A UTC window around the whole local day, so the demo booking is covered in any season.
frm = (datetime(booked_day.year, booked_day.month, booked_day.day, tzinfo=timezone.utc)
       - timedelta(hours=12)).isoformat().replace("+00:00", "Z")
to = (datetime(booked_day.year, booked_day.month, booked_day.day, tzinfo=timezone.utc)
      + timedelta(hours=36)).isoformat().replace("+00:00", "Z")
request = {"table_id": "t_3", "from": frm, "to": to}
status, plan = api("POST", "/restaurants/r_anker/replans", request, token=token, key="evidence-replan-1")
with open(f"{OUT}/08-replan-preview.json", "w", encoding="utf-8") as fh:
    json.dump({"request": request, "status": status, "response": plan}, fh, indent=2)
print("reference", reference, "replan status", status)
