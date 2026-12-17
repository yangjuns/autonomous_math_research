"""Run locally with uv run --offline --with playwright python tools/check_architecture.py."""

import os
import re
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from check_dashboard import ROOT, Preview


def check(browser, base, overview, width):
    page = browser.new_page(viewport={"width": width, "height": 850}, has_touch=width < 600,
                            service_workers="block")
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda response: errors.append((response.url, response.status))
            if not response.ok and response.request.resource_type in ("stylesheet", "script", "document") else None)
    now = datetime.fromtimestamp(overview["at"], timezone.utc)
    page.clock.install(time=now)
    page.clock.pause_at(now + timedelta(seconds=1))

    # Check the preview response first. Only this page receives the transitions below.
    data = overview
    offline = False
    calls = 0

    def intercept(route):
        nonlocal calls
        request = route.request
        path = urlsplit(request.url).path
        if request.method == "GET" and request.url.startswith(base + "/"):
            if path == "/api/architecture":
                calls += 1
                if offline:
                    return route.abort("internetdisconnected")
                return route.fulfill(json=data)
            if path == "/api/budget-status":
                return route.fulfill(json={"pending": False})
            if path in ("/api/research-pools", "/api/research-pools/samples"):
                return route.continue_()
            if not path.startswith("/api/"):
                return route.continue_()
        errors.append((request.method, request.url))
        return route.abort()

    page.route("**/*", intercept)
    page.goto(base + "/architecture")
    main = page.locator("main")
    connection = page.locator("#connection")
    def layout():
        expect(main.locator("#system-details, [data-node], #inspector, [id^=vm-], #pro-review")).to_have_count(0)
        old = re.compile(r"Qwen|Carbon|质控|已退役(?!未结算)|旧证明改写|历史双审|交办|旧云机|云端所长|双方退回|旧版共享池", re.I)
        # Include collapsed panels and accessible labels, not just visible text.
        copy = main.evaluate("""el => [el.textContent, ...Array.from(
            el.querySelectorAll('[aria-label]'), n => n.getAttribute('aria-label'))].join(' ')""")
        deprecated = old.search(copy)
        assert not deprecated, (width, deprecated.group())
        assert not re.search(r"undefined|NaN|\[object Object\]", copy)
        # The arrows deliberately extend outside the node borders into the grid gaps.
        overflow = page.evaluate("""() => [...document.querySelectorAll(
            'html, main, main section, main li:not(#flow-map li), #flow-map button, main p, main div, main h2, main h3, main dd, #connection'
            )].filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
              .map(el => el.id || el.className || el.tagName)""")
        assert not overflow, (width, overflow)

    def tick():
        before = calls
        page.clock.run_for(999)
        assert calls == before, "Polling faster than once per second"
        event = "requestfailed" if offline else "requestfinished"
        with page.expect_event(event, predicate=lambda req: urlsplit(req.url).path == "/api/architecture"):
            page.clock.run_for(1)
        assert calls == before + 1, "Expected exactly one GET per second"

    expect(connection).to_have_text("已连接")
    expect(main).to_have_attribute("data-synced", "true")
    expect(main.locator('a[href^="/agents"], #study-queue, #study-depth')).to_have_count(0)
    expect(page.locator("#workflow-status, #workflow-next, #focus-caption, #focus-evidence")).to_have_count(0)

    expect(page.locator("#focus-goal")).to_have_text("P vs NP")
    expect(page.locator("#focus-banner a")).to_have_attribute("href", "/#roadmap")
    expect(main.locator(":scope > section, :scope > details")).to_have_count(3)
    expect(main.locator(".workflow li")).to_have_count(6)
    expect(page.locator("#hypotheses, #lean-pool")).to_have_count(0)
    expect(page.locator("#flow-map li button")).to_have_count(10)
    layout()

    # Verify the live read-only sample path, including on touch screens.
    def activate(button):
        if width < 600:
            button.tap()
        else:
            button.click()

    with page.expect_response(base + "/api/research-pools/samples?stage=research") as result:
        activate(page.locator("#flow-research button"))
    assert result.value.ok, result.value.status
    samples = result.value.json()["samples"]
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    if samples:
        expect(dialog.locator("details")).to_have_count(len(samples))
        content = dialog.locator("details").first.inner_text()
        assert samples[0]["fields"][0]["text"] in content, "Sample text differs from the response"
    else:
        expect(dialog).to_contain_text("暂无")
    assert dialog.evaluate("""el => {
        const rect = el.getBoundingClientRect()
        return rect.left >= 0 && rect.top >= 0 && rect.right <= innerWidth && rect.bottom <= innerHeight &&
            [...el.querySelectorAll('div, summary, dd')].every(n => n.scrollWidth <= n.clientWidth + 1)
    }"""), (width, "sample dialog overflow")
    activate(dialog.get_by_role("button", name="关闭"))
    expect(dialog).to_be_hidden()

    at = now.timestamp()
    data = dict(at=at, knowledge_feed=dict(at=at, sources=[], items=[
        dict(title="Example theorem", source="arXiv", at=at, url="https://arxiv.org/abs/2401.00001")
    ]))
    revision = "a1" * 20
    source = "https://github.com/open-goat/pequalnp-proofs/tree/" + revision
    data["opengoat"] = dict(at=at, commit=revision, files=123, url=source)
    tick()
    page.evaluate("location.hash = '#knowledge-feed'")
    expect(page.locator("#knowledge-feed")).to_have_js_property("open", True)
    version = page.locator("#opengoat-version")
    expect(version).to_have_attribute("href", source)
    expect(version).to_have_text(revision[:12])
    expect(page.locator("#opengoat")).to_contain_text("123 个文件")
    expect(page.locator("#opengoat")).to_contain_text("不计入证明进度")
    expect(page.locator("#knowledge-items a")).to_have_text("Example theorem")
    page.locator("#knowledge-search").fill("unmatched")
    expect(page.locator("#knowledge-items li")).to_have_count(0)
    layout()
    data["opengoat"]["url"] = source[:-1] + "2"
    tick()
    expect(version).to_be_hidden()
    expect(page.locator("#opengoat a[href]")).to_have_count(0)
    data["opengoat"] = None
    tick()
    expect(page.locator("#opengoat-status")).to_have_text("版本信息暂不可用")
    page.locator("#knowledge-feed > summary").click()
    offline = True
    tick()
    expect(connection).to_contain_text("连接中断")
    expect(page.locator("#knowledge-feed")).to_be_hidden()
    offline = False
    tick()
    expect(connection).to_have_text("已连接")
    expect(page.locator("#knowledge-feed")).to_be_visible()
    layout()
    data["at"] -= 60
    tick()
    expect(connection).to_contain_text("过期")
    expect(page.locator("main[data-synced]")).to_have_count(0)
    assert not errors, errors
    page.close()
    print(f"/architecture {width}px OK")


def main():
    env = os.environ.copy()
    fonts = ROOT / ".tools/dashboard-fonts.conf"
    if fonts.is_file():
        env.setdefault("FONTCONFIG_FILE", str(fonts))
    libs = ROOT / ".tools/browser-libs"
    if libs.is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, (str(libs), env.get("LD_LIBRARY_PATH"))))
    with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server, sync_playwright() as playwright:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            client = playwright.request.new_context()
            response = client.get(base + "/api/architecture", max_redirects=0)
            assert response.ok, response.status
            overview = response.json()
            client.dispose()
            browser = playwright.chromium.launch(env=env)
            for width in (1280, 390, 320):
                check(browser, base, overview, width)
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
