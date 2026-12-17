"""uv run --offline --with playwright python -B tools/check_dashboard_language.py"""

import os
import re
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from check_dashboard import Preview, READY, ROOT, monitor


# Inspect the UI around research material. Source texts and model responses may
# be in their original language, even when the controls are in English.
CONTROLS = {
    "/": "#forecast-title, #time-label, #cost-label, #proof-sync, #remaining-label, #budget-label",
    "/architecture": "#pools-toggle, #pools-state, #flow-map button, #paper-cycle-heading, #pools-history summary",
    "/results": "#impact-title, #updates-title, #updates-status",
    "/calls": "#period button, #states button, #list-heading, #trend-heading, #search",
    "/graph": "#search, #fit, #minus, #plus, #totals, #categories button",
    "/research": "#branch-title, #reviewed, #how, #play, #formula-toggle, #expand",
    "/atlas": "#lookup, #category, #allWork, #indexCount, #found",
}
REFRESH = {
    "/": "/api/proof",
    "/architecture": "/api/research-pools",
    "/results": "/api/research-updates",
    "/research": "/api/status",
    "/calls": "/api/calls",
}
TOGGLE = "header button#language-toggle"
HAN = re.compile(r"[\u3400-\u9fff]")


def inspect(page, path, language, errors, extra=""):
    expect(page.locator("html")).to_have_attribute("lang", language)
    expect(page.locator(TOGGLE)).to_be_visible()
    expect(page.locator(TOGGLE)).to_have_accessible_name("中文" if language == "en" else "English")
    expect(page.locator("header nav > a")).to_have_count(len(CONTROLS))
    page.evaluate("document.fonts.ready")
    page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    title = page.locator("main h1").inner_text()
    if not title.strip() or bool(HAN.search(title)) != (language == "zh-CN"):
        errors.append(f"{language} heading: {title!r}")
    if language == "en":
        controls = "title, header .brand, header nav a, #connection, #refresh, " + CONTROLS[path] + extra
        untranslated = page.locator(controls).evaluate_all("""nodes => nodes.flatMap(node => {
            const labels = [node.innerText, node.title, node.placeholder, node.getAttribute('aria-label')]
            return labels.filter(s => s && /[\u3400-\u9fff]/.test(s))
                .map(s => (node.id || node.tagName) + ' ' + s.trim().slice(0, 70))
        })""")
        if untranslated:
            errors.append("untranslated: " + " | ".join(untranslated))
    layout = page.evaluate("""() => {
        const problems = []
        const width = document.documentElement.scrollWidth
        if (width > innerWidth) {
            const culprits = [...document.querySelectorAll('main *')].filter(n =>
                n.getBoundingClientRect().right > innerWidth + 1).slice(0, 6)
            problems.push('overflow ' + width + 'px ' + culprits.map(n => n.id || n.tagName))
        }
        const boxes = [...document.querySelectorAll('header nav a, #language-toggle, #refresh')]
            .map(el => el.getBoundingClientRect())
        if (boxes.some(b => !b.width || !b.height || b.left < 0 || b.right > innerWidth ||
            b.bottom > document.querySelector('header').getBoundingClientRect().bottom + 1))
            problems.push('clipped or hidden header controls')
        if (boxes.some((a,i) => boxes.slice(i+1).some(b =>
            a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom)))
            problems.push('overlapping header controls')
        return problems
    }""")
    errors.extend(f"{language} {issue}" for issue in layout)
    return title


def exercise(page, path):
    if path in REFRESH:
        # Wait for an ordinary second read instead of assuming all labels are
        # static. The preview cannot dispatch work or approve a proposal.
        with page.expect_event("requestfinished", predicate=lambda r: urlsplit(r.url).path == REFRESH[path]):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    if path == "/architecture":
        with page.expect_response("**/api/research-pools/samples?stage=research") as response:
            page.locator("#flow-research button").click()
        expect(page.locator("#flow-samples")).to_be_visible()
        samples = response.value.json()["samples"]
        if samples:
            rows = page.locator("#samples-list details")
            expect(rows).to_have_count(len(samples))
            text = rows.first.text_content()
            assert all(f["text"] in text for f in samples[0]["fields"]), "Sample source changed"
        else:
            expect(page.locator("#samples-status")).to_have_text(re.compile("No ", re.I))
        return ", #samples-status, #samples-title, #samples-close, #samples-list dt"
    if path == "/calls":
        page.locator("#search").fill("no-such-request-000")
        expect(page.locator("#empty")).to_be_visible()
        return ", #empty"
    if path == "/atlas":
        page.locator("#category").select_option("notes")
    if path == "/graph":
        page.locator("#fit").click()
    if path == "/research":
        page.locator("#tail-cost").click()
        expect(page.locator("#branch-note")).to_have_attribute("href", "/notes/tail-cost")
    if path == "/results":
        page.locator(".publication-index .links a").nth(1).click()
        expect(page.locator("article.publication:visible")).to_have_count(1)
    return ""


def visit(page, base, path):
    page.goto(base + path)
    page.locator(READY[path]).first.wait_for(state="attached")


def check(browser, base, width, path):
    errors = []
    context = browser.new_context(viewport={"width": width, "height": 850}, service_workers="block")
    context.set_default_timeout(9000)

    def local_read(route):
        request = route.request
        if request.method == "GET" and request.url.startswith(base + "/"):
            return route.continue_()
        errors.append(f"blocked {request.method} {request.url}")
        route.abort()

    context.route("**/*", local_read)
    context.on("page", lambda p: p.on("pageerror", lambda exc: errors.append(str(exc))))
    context.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    try:
        page = context.new_page()
        visit(page, base, path)
        original = inspect(page, path, "zh-CN", errors)
        page.locator(TOGGLE).click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        assert page.evaluate("localStorage.getItem('dashboard-language')") == "en", "English not saved"
        extra = exercise(page, path)
        inspect(page, path, "en", errors, extra)
        if path == "/architecture":
            page.locator("#samples-close").click()
        if path == "/":
            # A separate tab rules out language surviving only in sessionStorage.
            other = context.new_page()
            visit(other, base, "/architecture")
            inspect(other, "/architecture", "en", errors)
            other.locator("header nav a[href='/calls']").click()
            other.locator(READY["/calls"]).wait_for(state="attached")
            inspect(other, "/calls", "en", errors)
            other.close()
        page.locator(TOGGLE).click()
        restored = inspect(page, path, "zh-CN", errors)
        assert restored == original, "Chinese title not restored"
        assert page.evaluate("localStorage.getItem('dashboard-language')") != "en", "English still saved"
    except (AssertionError, Error) as exc:
        errors.append(str(exc))
    finally:
        context.close()
    print(f"{path} {width}px", " | ".join(errors) or "OK", flush=True)
    return not errors


def main():
    assert set(CONTROLS) == set(monitor.PAGES)
    env = os.environ.copy()
    libs = ROOT / ".tools/browser-libs"
    if libs.is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, (str(libs), env.get("LD_LIBRARY_PATH"))))
    fonts = ROOT / ".tools/dashboard-fonts.conf"
    if fonts.is_file():
        env.setdefault("FONTCONFIG_FILE", str(fonts))
    with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server, sync_playwright() as playwright:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            browser = playwright.chromium.launch(env=env)
            checks = [check(browser, base, width, path) for width in (320, 1280) for path in CONTROLS]
            browser.close()
            return all(checks)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
