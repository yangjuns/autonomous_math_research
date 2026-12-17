"""Run with uv run --offline --with playwright python tools/check_calls.py."""

from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import os
import re
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from check_dashboard import Preview, ROOT


def check(browser, base, width):
    page = browser.new_page(viewport={"width": width, "height": 840},
                            has_touch=width < 600, service_workers="block")
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    now = datetime(2026, 12, 16, 16, tzinfo=timezone.utc)
    page.clock.install(time=now - timedelta(seconds=1))
    page.clock.pause_at(now)
    at = int(now.timestamp())
    astra, other = "gpt-6.3-astra", "model-b"

    def call(key, model, age, state="inflight", end=None):
        transport = "streaming" if model == astra else "ledger"
        return dict(id=key, model=model, start=at - age, end=end, state=state, stage="推导",
                    transport=transport if state == "inflight" else None,
                    deadline=at + 300 if state == "inflight" else None)

    live = call("ab12345678", other, 75)
    calls = [
        call("bc23456789", other, 32, "success", at - 9),
        call("cd34567890", astra, 11),
        call("de45678901", astra, 14, "failed", at - 8),
        live,
        call("ef56789012", astra, 65, "held", at - 7),
        call("fa67890123", astra, 97),
    ]
    data = dict(time=at, models=[astra, other], calls=calls, sources=2, unavailable=0)
    status = 200

    def intercept(route):
        request = route.request
        path = urlsplit(request.url).path
        if request.method == "GET" and request.url.startswith(base + "/"):
            if path == "/api/calls":
                return route.fulfill(status=status, json=data if status == 200 else {})
            if path == "/api/budget-status":
                return route.fulfill(json={"pending": False})
            if not path.startswith("/api/"):
                return route.continue_()
        errors.append((request.method, request.url))
        return route.abort()

    def layout():
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

    def refresh():
        with page.expect_response("**/api/calls*") as response:
            page.locator("#refresh").click()
        assert response.value.status == status

    page.route("**/*", intercept)
    response = page.goto(base + "/calls")
    assert response.ok, response.status
    expect(page.locator("main[data-synced]")).to_be_visible()
    count = page.locator("#inflight-count")
    rows = page.locator("#requests tr:visible")
    model_b = page.locator('#models button[data-model="model-b"]')
    warning = page.locator("#warning")
    expect(count).to_have_text("3")
    expect(rows).to_have_count(6)
    expect(warning).to_be_hidden()
    layout()

    model_b.click()
    expect(count).to_have_text("1")
    expect(rows).to_have_count(2)
    expect(rows.locator(".elapsed")).to_have_text(["01:15", "00:23"])
    page.clock.run_for(1000)
    expect(rows.locator(".elapsed")).to_have_text(["01:16", "00:23"])
    page.locator("button[data-state=inflight]").click()
    expect(rows).to_have_count(1)
    expect(rows.locator(".elapsed")).to_have_text("01:16")
    layout()

    # The next automatic poll settles this call while both filters are active.
    live.update(state="success", end=at + 2, transport=None, deadline=None)
    data["time"] = at + 3
    with page.expect_response("**/api/calls*"):
        page.clock.run_for(2000)
    expect(count).to_have_text("0")
    expect(page.locator("#empty")).to_be_visible()
    page.locator("button[data-state=all]").click()
    expect(rows).to_have_count(2)
    expect(rows.locator(".elapsed").filter(has_text="01:17")).to_have_count(1)
    expect(rows.locator(".elapsed").filter(has_text="00:23")).to_have_count(1)
    page.locator('#models button[data-model=""]').click()
    expect(count).to_have_text("2")
    expect(rows).to_have_count(6)

    status = 503
    snapshot = page.locator("#snapshot").inner_text()
    page.clock.run_for(1000)
    refresh()
    expect(page.locator("#connection.error")).to_be_visible()
    expect(warning).to_be_visible()
    expect(page.locator("#snapshot")).to_have_text(snapshot)
    expect(count).to_have_text("2")
    expect(rows).to_have_count(6)
    layout()

    status = 200
    data.update(time=at + 4, calls=[], models=[], sources=0, unavailable=2)
    refresh()
    expect(count).to_have_text("—")
    expect(warning).to_be_visible()
    expect(rows).to_have_count(0)
    layout()
    data.update(time=at + 5, models=[astra], sources=2, unavailable=0)
    refresh()
    expect(count).to_have_text("0")
    expect(warning).to_be_hidden()
    expect(page.locator("#empty")).to_contain_text(re.compile("在途|请求"))
    layout()
    assert not errors, errors
    page.close()
    print(f"/calls {width}px OK")


def main():
    env = os.environ.copy()
    fonts = ROOT / ".tools/dashboard-fonts.conf"
    libs = ROOT / ".tools/browser-libs"
    if fonts.is_file():
        env.setdefault("FONTCONFIG_FILE", str(fonts))
    if libs.is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, (str(libs), env.get("LD_LIBRARY_PATH"))))
    with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server, sync_playwright() as playwright:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            browser = playwright.chromium.launch(env=env)
            for width in (1280, 390):
                check(browser, f"http://127.0.0.1:{server.server_port}", width)
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
