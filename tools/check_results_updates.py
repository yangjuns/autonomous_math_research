"""Run against the local dashboard with uv run --offline --with playwright python tools/check_results_updates.py."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


BASE = "http://127.0.0.1:8765"
API = BASE + "/api/research-updates"


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 840})
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.clock.install()
    updates = page.locator("#research-updates")
    papers = page.locator("#impact")
    recent = updates.locator("#recent-updates > li")

    def layout():
        assert updates.evaluate("""el => el.scrollWidth <= el.clientWidth &&
            document.documentElement.scrollWidth <= innerWidth"""), width
        assert papers.inner_html() == original, "The feed changed the published papers"

    with page.expect_response(API) as response:
        page.goto(BASE + "/results")
    actual = response.value.json()
    expect(updates).to_be_visible()
    visible = [row for row in actual["items"] if row["kind"] not in ("复编记录", "云端调度", "云端实验", "独立验收")]
    if visible:
        expect(recent.first).to_contain_text(visible[0]["title"])
    focus = updates.locator("#updates-focus")
    if actual["focus"]:
        for key in ("label", "next", "missing"):
            expect(focus).to_contain_text(actual["focus"][key])
    expect(papers.locator("article.publication").first).to_be_visible()
    expect(papers.locator("#research-updates")).to_have_count(0)
    original = papers.inner_html()
    layout()

    # Change only this tab's GET responses. No writes to research records.
    literal = "<mark data-sample>对照实验</mark>"
    items = [
        dict(at=f"2026-12-16T00:0{i}:00-08:00", kind="实验", title=f"模拟进展 {i}",
             text=literal, href="//example.invalid/", link="越站链接")
        for i in (4, 3, 2, 1)
    ]
    items[1].update(href="/research", link="实验详情")
    data = dict(items=items, focus=None)

    def refresh(status=200, *, foreground=False):
        page.route(API, lambda route: route.fulfill(status=status, json=data), times=1)
        with page.expect_response(API) as poll:
            if foreground:
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            else:
                page.clock.fast_forward(15_100)
        assert poll.value.status == status
        poll.value.finished()

    refresh()
    expect(recent).to_have_count(1)
    expect(focus).to_be_hidden()
    expect(recent.first).to_contain_text(items[0]["title"])
    expect(recent.first).to_contain_text(literal)
    expect(updates.locator("mark[data-sample], a[href*='example.invalid']")).to_have_count(0)
    older = updates.locator("#older-updates")
    older.locator("summary").click()
    expect(older.get_by_text("实验详情")).to_have_attribute("href", "/research")
    expect(older.locator("li").last).to_contain_text(items[-1]["title"])
    layout()

    first_row = recent.first.element_handle()
    refresh()
    expect(older.locator("li").first).to_be_visible()
    expect(recent).to_have_count(1)
    status = updates.locator("#updates-status")
    before = status.inner_text()
    refresh(503)
    expect(status).not_to_have_text(before)
    expect(recent.first).to_contain_text(items[0]["title"])
    assert first_row.evaluate("el => el.isConnected"), "Unchanged or failed poll rebuilt the feed"
    items[0]["title"] = "恢复同步后的新进展"
    refresh(foreground=True)
    expect(status).to_have_text(before)
    expect(recent.first).to_contain_text(items[0]["title"])
    expect(updates.get_by_text(items[0]["title"])).to_have_count(1)
    expect(recent).to_have_count(1)
    expect(older.locator("li")).to_have_count(3)
    layout()
    assert not errors, errors
    page.close()
    print(f"/results {width}px OK")


if __name__ == "__main__":
    tools = Path(__file__).resolve().parents[1] / ".tools"
    env = os.environ.copy()
    if (tools / "dashboard-fonts.conf").is_file():
        env.setdefault("FONTCONFIG_FILE", str(tools / "dashboard-fonts.conf"))
    if (tools / "browser-libs").is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(
            filter(None, (str(tools / "browser-libs"), env.get("LD_LIBRARY_PATH")))
        )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(env=env)
        for viewport in (390, 1280):
            check(browser, viewport)
        browser.close()
