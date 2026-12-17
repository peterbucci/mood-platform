"""Exercise the disposable walkthrough in a clean browser, using fictional data only."""

import re
import time
from pathlib import Path
from uuid import UUID, uuid5

from playwright.sync_api import APIRequestContext, Error, Page, Route, expect, sync_playwright

ORIGIN = "http://127.0.0.1:8095"
DIARY = f"{ORIGIN}/api/diary"
SCREENS = Path("tmp/demo-screens")
OWNER = UUID("ec7d9fb8-9d7c-44cd-9115-5984bd3f0a13")


def verify_fixtures(api: APIRequestContext) -> set[str]:
    """Refuse screenshots and writes unless this is the freshly seeded local demo."""
    deadline = time.monotonic() + 60
    while True:
        try:
            ready = api.get(f"{ORIGIN}/demo-ready", timeout=2000, max_redirects=0)
        except Error:
            if time.monotonic() >= deadline:
                raise RuntimeError("The local demo did not start.") from None
            time.sleep(1)
            continue
        if ready.status != 200 or ready.json() != {"demo": True}:
            raise RuntimeError("Expected the local demo server.")
        break

    history = api.get(f"{DIARY}?limit=100", headers={"Origin": ORIGIN}, max_redirects=0)
    if history.status != 200:
        raise RuntimeError("Could not verify demo history.")
    rows = history.json()
    synthetic = {str(uuid5(OWNER, f"day-{age}")) for age in range(32)}
    legacy = str(uuid5(OWNER, "legacy"))
    if (
        len(rows) != 25
        or any(row["revision"] > 1 or row["note"] for row in rows)
        or any(row["client_event_id"] not in synthetic and row["id"] != legacy for row in rows)
    ):
        raise RuntimeError("Start a fresh demo before running the walkthrough.")
    return {row["id"] for row in rows}


def screenshot(page: Page, name: str) -> None:
    expect(page.get_by_text("Demo", exact=True)).to_be_visible()
    expect(page.get_by_text("Use fictional entries only", exact=True)).to_be_visible()
    page.screenshot(path=SCREENS / f"{name}.png", animations="disabled")


def check_history(page: Page) -> None:
    page.goto(f"{ORIGIN}/diary")
    expect(page.get_by_text("Anxious, Tired", exact=True)).to_be_visible()
    expect(page.get_by_text("Motivated, Relaxed", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("Legacy entry"))).to_be_visible()
    screenshot(page, "diary")

    page.get_by_role("tab", name="Trends").click()
    for days, active in ((7, 5), (14, 10), (30, 22)):
        if days != 7:
            page.get_by_role("button", name=f"Last {days} days").click()
        # Each range has a gap at its oldest boundary, including across UTC midnight.
        expect(page.get_by_text(f"Check-ins on {active} of {days} days")).to_be_visible()
    for name in ("Pleasantness", "Stress", "Emotional activation", "Energy"):
        page.get_by_role("radio", name=re.compile(rf"^{name},")).click()
        expect(page.get_by_text(f"{name} by day", exact=True)).to_be_visible()
    expect(page.get_by_text("Very little energy", exact=True)).to_be_visible()
    screenshot(page, "trends")
    page.get_by_role("tab", name="Settings").click()
    expect(page.get_by_text(re.compile(r"^Skipped · "))).to_have_count(2)
    page.get_by_role("tab", name="Diary").click()


def rate(page: Page, label: str, value: int) -> None:
    page.get_by_role("radio", name=re.compile(rf"^{label}, {value} of 7,")).click()


def check_capture(page: Page, seeded: set[str]) -> None:
    def click(label: str) -> None:
        page.get_by_role("button", name=label, exact=True).click()

    click("Check in")
    for label, value in (
        ("Pleasantness", 6),
        ("Emotional activation", 2),
        ("Energy", 5),
        ("Stress", 1),
    ):
        rate(page, label, value)
    expect(page.get_by_text("4 of 4 answered", exact=True)).to_be_visible()
    # Include the save control in the screenshot, even when the form scrolls.
    page.set_viewport_size({"width": 412, "height": 990})
    expect(page.get_by_role("button", name="Save check-in")).to_be_in_viewport(ratio=1)
    screenshot(page, "capture")
    page.set_viewport_size({"width": 412, "height": 915})
    with page.expect_response(DIARY) as submission:
        click("Save check-in")
    assert submission.value.status == 201
    saved = submission.value.json()
    if (
        saved["id"] in seeded
        or saved["client_event_id"] != submission.value.request.post_data_json["client_event_id"]
    ):
        raise RuntimeError("The new check-in did not match the submitted event.")
    entry_id = UUID(saved["id"])
    url = f"{DIARY}/{entry_id}"
    click("View entry")
    page.wait_for_url(f"{ORIGIN}/diary/{entry_id}")
    with page.expect_response(f"{url}/readings") as first:
        click("Watch readings")
    assert first.value.json()["status"] == "pending"
    expect(page.get_by_text("Received after check-in").first).to_be_visible(timeout=45_000)
    readings = page.request.get(f"{url}/readings", headers={"Origin": ORIGIN}, max_redirects=0)
    later = readings.json()
    assert later["entry_id"] == saved["id"] and later["watch_status"]["steps"]["received_later"]
    assert later["status"] == "available" and later["signals"]["steps"]["value"] > 0
    screenshot(page, "readings")

    click("Correct entry")
    rate(page, "Energy", 4)
    with page.expect_response(lambda r: r.url == url and r.request.method == "PATCH") as edit:
        click("Save correction")
    revised = edit.value.json()
    assert revised["revision"] == 2 and revised["energy"] == 4
    assert revised["observed_at"] == saved["observed_at"]
    click("Entry details")
    click("Technical details")
    expect(page.get_by_text("Revision 2", exact=True)).to_be_visible()
    click("Delete entry")
    with page.expect_response(lambda r: r.url == url and r.request.method == "DELETE") as deletion:
        click("Delete permanently")
    assert deletion.value.status == 204
    assert page.request.get(url, headers={"Origin": ORIGIN}, max_redirects=0).status == 404


def main() -> None:
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="chrome")
        context = browser.new_context(
            viewport={"width": 412, "height": 915},
            timezone_id="UTC",
            locale="en-US",
            service_workers="block",
        )
        seeded = verify_fixtures(context.request)
        blocked = False

        def local_only(route: Route) -> None:
            nonlocal blocked
            request = route.request
            if not request.url.startswith(f"{ORIGIN}/") or request.header_value("authorization"):
                blocked = True
                route.abort()
            else:
                route.continue_()

        context.route("**/*", local_only)
        page = context.new_page()
        check_history(page)
        check_capture(page, seeded)
        assert not blocked, "Demo attempted an external request or sent credentials."
        browser.close()
        print("Synthetic demo walkthrough passed.")


if __name__ == "__main__":
    main()
