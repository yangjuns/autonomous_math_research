"""Run with uv run --offline --with playwright python tools/check_parallel_updates.py."""

from http.server import ThreadingHTTPServer
import os
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from check_dashboard import Preview, ROOT

# Historical queue and operations data can still arrive from an older API.
OPERATIONS = ("复编记录", "云端调度", "云端实验", "独立验收")


def check(browser, base, width):
    page = browser.new_page(viewport={"width": width, "height": 840},
                            has_touch=width < 600, service_workers="block")
    page.set_default_timeout(4000)
    page.clock.install()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    api = base + "/api/research-updates"
    board = page.locator("#research-updates")
    status = board.locator("#updates-status")
    latest = board.locator("#recent-updates")
    older = board.locator("#older-updates")
    focus = board.locator("#updates-focus")
    impact = page.locator("#impact")

    def readonly(route):
        request = route.request
        if request.method != "GET" or not request.url.startswith(base + "/"):
            errors.append("unexpected outbound request or write")
            return route.abort()
        if request.url == base + "/api/budget-status":
            return route.fulfill(json={"pending": False})
        return route.continue_()

    def layout():
        expect(page.locator("#parallel-directions, #parallel-history, .parallel-pool, .parallel-duty")).to_have_count(0)
        assert board.evaluate("""b => document.documentElement.scrollWidth <= innerWidth + 1 &&
            [b, ...b.querySelectorAll('div,details,summary,li,h3,p')].every(
                e => e.scrollWidth <= e.clientWidth + 1)"""), width
        expect(impact).to_be_visible()

    def check_feed(items, topic):
        expect(latest.locator("li")).to_have_count(min(1, len(items)))
        expect(older.locator("li")).to_have_count(max(0, len(items) - 1))
        if items:
            expect(latest.locator("h3")).to_have_text(items[0]["title"])
            expect(latest.locator("time")).to_have_attribute("datetime", items[0]["at"])
        if len(items) > 1:
            expect(older).to_be_visible()
            expect(older.locator("li h3")).to_have_text([row["title"] for row in items[1:]])
        else:
            expect(older).to_be_hidden()
        if topic:
            expect(focus).to_be_visible()
            expect(focus.locator("h3")).to_contain_text(topic["label"])
            expect(focus.locator("p")).to_have_text([topic["next"], topic["missing"]])
        else:
            expect(focus).to_be_hidden()
        layout()

    page.route("**/*", readonly)
    with page.expect_response(api) as initial:
        page.goto(base + "/results")
    assert initial.value.ok, initial.value.status
    live = initial.value.json()
    expect(status).to_contain_text("每 15 秒自动检查")
    expect(board.locator('a[href="/architecture"]')).to_be_visible()
    check_feed([row for row in live["items"] if row["kind"] not in OPERATIONS], live.get("focus"))

    def refresh(data, code=200):
        page.route(api, lambda route: route.fulfill(status=code, json=data), times=1)
        with page.expect_response(api) as response:
            page.clock.fast_forward(15_100)
        assert response.value.status == code
        response.value.finished()

    # Inject retired fields, operational notices and literal markup only in this tab.
    sample = dict(at="2026-12-16T09:00:00Z", kind="证明复核", title="复核记录",
                  text="补充说明 <mark data-verdict>待核对</mark>", href="/#roadmap")
    previous = dict(sample, at="2026-12-16T08:00:00Z", title="上一份记录", href="//example.invalid/")
    hidden = [dict(sample, kind=label, title="旧队列记录") for label in OPERATIONS]
    topic = dict(label="当前研究方向", next="核对新回执", missing="独立复验尚未完成")
    data = dict(items=[*hidden, sample, previous], focus=topic,
                parallel=dict(online=True, pool=dict(busy=3, qc=2, queued=8, slots=10),
                              duty=dict(busy=0, slots=2), rows=[]))
    refresh(data)
    check_feed([sample, previous], topic)
    expect(latest.locator("p")).to_contain_text(sample["text"])
    expect(latest.locator("mark")).to_have_count(0)
    expect(latest.locator("a")).to_have_attribute("href", sample["href"])
    expect(older.locator("a")).to_have_count(0)
    expect(older).to_have_js_property("open", False)
    older.locator("summary").click()
    expect(older.locator("li")).to_be_visible()
    layout()

    # Queue changes have no place in a results feed and must not reset an open archive.
    data["parallel"]["pool"].update(busy=0, queued=0)
    refresh(data)
    expect(older.locator("li")).to_be_visible()
    expect(board).not_to_contain_text("共享队列")
    check_feed([sample, previous], topic)

    refresh({}, 503)
    expect(status).to_contain_text("保留上次记录")
    expect(page.locator("#updates-status.error")).to_be_visible()
    check_feed([sample, previous], topic)
    refresh(dict(items=hidden, focus=None))
    expect(status).to_contain_text("暂无研究动态")
    expect(page.locator("#updates-status.error")).to_have_count(0)
    check_feed([], None)
    refresh(dict(items=[previous], focus=topic))
    expect(status).to_contain_text("洛杉矶时间")
    check_feed([previous], topic)
    assert not errors, errors
    page.close()
    print(f"/results updates {width}px OK")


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
            browser = playwright.chromium.launch(env=env)
            for width in (390, 1280):
                check(browser, f"http://127.0.0.1:{server.server_port}", width)
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
