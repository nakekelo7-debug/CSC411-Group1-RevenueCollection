"""Drive the portal in a real browser and save screenshots (used for the report).

    python scripts/ui_walkthrough.py http://127.0.0.1:8000 docs/screenshots
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/screenshots")
OUT.mkdir(parents=True, exist_ok=True)
errors = []


def shot(page, name):
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
    print("saved", name)


def signin(page, tab, user):
    page.click(f"[data-tab={tab}]")
    box = page.locator(f"#{tab} .login")
    box.locator("select").select_option(user)
    box.locator("button").click()
    page.wait_for_timeout(700)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1280, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept("Documents checked"))
    page.goto(BASE)
    page.wait_for_selector("#svc option", state="attached")
    page.select_option("#svc", "DRL")
    page.fill("[name=payer_name]", "Nokuthula Dube")
    page.fill("[name=payer_id_number]", "9504120900456")
    page.fill("[name=payer_phone]", "76543210")
    shot(page, "01-citizen-apply-form")
    page.click("#applyForm button.primary")
    page.wait_for_selector(".bigref")
    ref = page.inner_text(".bigref").strip()
    print("ref", ref)
    shot(page, "02-citizen-reference")

    signin(page, "counter", "eptc.manzini")
    page.fill("#payRef", ref)
    page.click("#lookupForm button")
    page.wait_for_selector("#payForm:not(.hidden)")
    page.fill("[name=tendered]", "400")
    shot(page, "03-eptc-lookup")
    page.click("#payBtn")
    page.wait_for_selector("#payOut .result.ok")
    shot(page, "04-eptc-receipt")

    signin(page, "ers", "ers.officer")
    page.wait_for_selector("#colOut table")
    shot(page, "05-ers-collections-verified")

    signin(page, "ministry", "gov.officer")
    page.wait_for_selector("#reqOut table")
    shot(page, "06-ministry-verified-list")
    page.click(f"#reqOut button.ok")
    page.wait_for_timeout(800)
    page.select_option("#reqStatus", "")
    page.wait_for_timeout(800)
    shot(page, "07-ministry-approved")

    # supervisor settlement
    page.click("[data-tab=counter]")
    page.locator("#counter .login button").click()  # sign out (reloads)
    page.wait_for_selector("#svc option", state="attached")
    signin(page, "counter", "eptc.supervisor")
    page.click("#setLoad")
    page.wait_for_timeout(800)
    shot(page, "08-eptc-settlement-xml")
    page.click("#setSend")
    page.wait_for_selector("#setOut .result")
    shot(page, "09-ers-settlement-result")

    signin(page, "ers", "ers.officer")
    page.wait_for_selector("#setList table")
    import json, urllib.request
    req = urllib.request.Request(BASE + "/gov/api/v1/service-requests", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"service_code": "VIS", "payer_name": "Test Forgery", "payer_id_number": "TEST000001", "payer_phone": "76000000"}).encode())
    fresh = json.loads(urllib.request.urlopen(req).read())["reference"]
    page.fill("#faultRef", fresh)
    page.click("#faultForm button")
    page.wait_for_selector("#faultOut .result")
    shot(page, "10-ers-reconciliation-and-exception")
    page.select_option("#soapOp", "summary")
    page.click("#soapSend")
    page.wait_for_timeout(800)
    page.locator("#soapOut").scroll_into_view_if_needed()
    shot(page, "11-ers-soap")

    signin(page, "treasury", "mof.analyst")
    page.click("#repRun")
    page.wait_for_selector("#repOut .kpis")
    shot(page, "12-treasury-revenue-report")

    page.click("[data-tab=citizen]")
    page.fill("#trackRef", ref)
    page.click("#trackForm button")
    page.wait_for_selector("#trackOut .result")
    shot(page, "13-citizen-track")

    page.click("[data-tab=system]")
    page.click("#auditLoad")
    page.wait_for_selector("#auditOut .result")
    shot(page, "14-system-audit-outbox")

    page.goto(BASE + "/ers/docs")
    page.wait_for_timeout(1500)
    shot(page, "15-swagger-ers")
    b.close()

print("page errors:", errors)
sys.exit(1 if errors else 0)
