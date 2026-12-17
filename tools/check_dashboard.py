"""Run from the project root with uv run --offline --with playwright python tools/check_dashboard.py /architecture."""

import argparse
import asyncio
import os
import re
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.async_api import Error, async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import monitor  # noqa: E402


class Preview(monitor.Handler):
    def do_POST(self):
        self.send_error(405)


READY = {
    "/graph": "#network [data-node]",
    "/calls": "main[data-synced]",
    "/architecture": "main[data-synced]",
    "/": "#proof-progress:has-text('%')",
    "/research": "#goal-count:not(:empty)",
    "/atlas": "#papers details",
    "/results": "#impact",
}

HEADLINE = ("proof-progress", "proof-days", "proof-cost")
NUMBERS = HEADLINE + ("remaining-time", "remaining-cost")
LABELS = (
    "daily-pace", "time-label", "cost-label", "elapsed-proof", "observed-cost",
    "remaining-label", "budget-label", "pace-note", "target-pace",
    "forecast-basis", "speed-value", "proof-speed", "proof-speed-note",
)
ZERO_FORECAST = ("0%", "4.00 天", "$144.00", "400.00 天", "$14,400.00")
AMOUNT = r"\d{1,3}(?:,\d{3})*\.\d{2}"
NUMBER_FORMAT = {
    "proof-progress": r"\d+(?:\.\d+)?%",
    "proof-days": AMOUNT + " 天",
    "proof-cost": r"\$" + AMOUNT,
    "remaining-time": AMOUNT + " 天",
    "remaining-cost": r"\$" + AMOUNT,
}


async def check_forecast(page, errors, stage, proof, *, sample=None):
    expected = proof["display"].copy()
    expected["time-label"] = "每推进 1 个百分点需要多久"
    expected["cost-label"] = "每推进 1 个百分点需要多少钱"
    if sample is not None:
        expected.update(zip(NUMBERS, sample, strict=True))
    if proof["points"] == 0:
        expected["daily-pace"] = "实测速率为每天 0 个百分点"
    forecast = page.locator("#forecast")
    content = await forecast.inner_text()
    if any(term in content for term in ("项/小时", "无法估算", "无法推算", "{{", "�")):
        errors.append(f"{stage}: unexpected throughput, unavailable estimate or broken text")
    if "预估部" not in content:
        errors.append(f"{stage}: missing forecast department")
    if await forecast.locator("input, select, textarea, [contenteditable=true]").count():
        errors.append(f"{stage}: forecasts must be read-only")
    panels = page.locator('#review-evidence, #six-months')
    if await panels.evaluate_all("items => items.some(item => item.open)"):
        errors.append(f"{stage}: unexpected expanded forecast notes")
    await panels.evaluate_all("items => items.forEach(item => item.open = true)")
    for field in NUMBERS + LABELS:
        section = "#six-months" if field == "target-pace" else "#forecast"
        if field == "proof-speed":
            section = "#speedometer"
        node = page.locator(f"{section} #{field}")
        if not await node.is_visible():
            errors.append(f"{stage}: hidden or missing {field}")
            continue
        actual = await node.inner_text()
        if not actual.strip() or actual != expected.get(field):
            errors.append(f"{stage}: {field} shows {actual!r}, expected {expected.get(field)!r}")
        if field in NUMBERS and not re.fullmatch(NUMBER_FORMAT[field], actual):
            errors.append(f"{stage}: invalid number or unit for {field}: {actual!r}")
        if field == "forecast-basis":
            basis = "模型" if proof["points"] == 0 else "实测"
            if basis not in actual:
                errors.append(f"{stage}: missing {basis} label in {actual!r}")
        if field in HEADLINE + ("forecast-basis",) and not await node.evaluate("""node => {
            const rect = node.getBoundingClientRect()
            return rect.top >= 0 && rect.bottom <= innerHeight &&
                   rect.left >= 0 && rect.right <= innerWidth
        }"""):
            errors.append(f"{stage}: {field} outside first viewport")


    await panels.evaluate_all("items => items.forEach(item => item.open = false)")


async def check_speedometer(page, errors, stage, proof):
    dial = page.locator("#speedometer")
    if not await dial.evaluate("""el => {
        const box = el.getBoundingClientRect()
        return box.top >= document.querySelector('.kpis').getBoundingClientRect().bottom &&
            box.left >= 0 && box.right <= innerWidth && el.scrollWidth <= el.clientWidth
    }"""):
        errors.append(f"{stage}: speedometer clipped or above the proof metrics")
    score = proof["points"] * 24 / proof["hours"] * 60 * 182 / 100
    text = f"{score:,.1f} 分" if score else "0 分"
    values = await page.locator("#speed-value, #proof-speed").all_text_contents()
    if values != [text, text]:
        errors.append(f"{stage}: inconsistent scores {values}, expected {text}")
    # Check the actual rendered SVG transform after the needle settles.
    angle = await dial.locator("#speed-needle").evaluate("""async node => {
        await Promise.all(node.getAnimations().map(animation => animation.finished))
        const matrix = node.getCTM()
        return Math.atan2(matrix.b, matrix.a) * 180 / Math.PI
    }""")
    if abs(angle - (min(120, score)*1.5 - 90)) > 0.001:
        errors.append(f"{stage}: dial angle {angle} does not match {text}")


async def check_institute(page, errors, stage, finances=None):
    # A VM can accrue another cent between the HTML and the first status poll.
    # Check the HTML independently, then compare each poll with its own data.
    expected = {}
    if finances is not None:
        costs = finances["institute"]
        total = finances["spent"] + costs["vm"] + (costs["backup"] or 0)
        if total != costs["total"]:
            errors.append(f"{stage}: institute total differs from unrounded components")
        expected = dict(instituteTotal=total, vmCost=costs["vm"], backupCost=costs["backup"])
    for field in ("instituteTotal", "vmCost", "backupCost"):
        node = page.locator("#" + field)
        if not await node.is_visible():
            errors.append(f"{stage}: missing {field}")
            continue
        actual = (await node.inner_text()).replace(",", "")
        if finances is None:
            if not re.fullmatch(r"\$\d+\.\d{2}", actual) and not (
                field == "backupCost" and actual == "待核对"
            ):
                errors.append(f"{stage}: unexpected initial {field} {actual!r}")
            continue
        value = expected[field]
        text = "待核对" if value is None else f"${value / 1e9:.2f}"
        if actual != text:
            errors.append(f"{stage}: {field} shows {actual!r}, expected {text!r}")


async def check_home(page, errors, release_status):
    proof = monitor.proof_snapshot(monitor.read(ROOT / "dashboard/proof.json"))
    if await page.locator("#six-months :is(#pace-note, #proof-progress, #proof-days, #proof-cost)").count():
        errors.append("Actual proof metrics must be outside the target section")
    await check_forecast(page, errors, "initial HTML", proof)
    await check_speedometer(page, errors, "initial HTML", proof)
    await check_institute(page, errors, "initial HTML")
    release_status.set()
    await page.locator("#connection:has-text('已同步')").wait_for()
    await page.locator("#proof-sync:has-text('已检查')").wait_for()
    await check_forecast(page, errors, "live sync", proof)
    await check_speedometer(page, errors, "live sync", proof)
    # Older tabs must continue updating fields they know after an API upgrade.
    evidence = page.locator("#review-evidence")
    if await evidence.evaluate("node => node.open"):
        errors.append("Review evidence should be collapsed by default")
    await evidence.evaluate("node => node.open = true")
    # Inspect the event synchronously before the next live proof poll.
    finding = await page.evaluate("""() => {
        const speed = {display: {'speed-angle': '-52.5', 'speed-value': '25'}}
        const proof = {display: {'new-proof-label': 'new', 'proof-finding': '同步测试'}}
        document.dispatchEvent(new CustomEvent('lab-status', {detail: {data: {speed, proof}}}))
        return document.getElementById("proof-finding").innerText
    }""")
    if finding != "同步测试":
        errors.append("Unexpected fields prevented the existing labels from syncing")
    await evidence.evaluate("node => node.open = false")
    await check_speedometer(page, errors, "legacy task data", proof)
    if not await page.locator(".totals").evaluate("""totals => {
        const box = totals.getBoundingClientRect()
        return box.top >= document.querySelector('header').getBoundingClientRect().bottom &&
            box.bottom <= Math.min(innerHeight, document.querySelector('.kpis').getBoundingClientRect().top) &&
            box.left >= 0 && box.right <= innerWidth &&
            totals.scrollWidth <= totals.clientWidth
    }"""):
        errors.append("Spending summary clipped or outside the top of the home page")

    record = {"started": "2026-12-13T08:00:00-08:00", "reviews": []}
    async def review(route):
        await route.fulfill(json={"proof": proof, "time": 1797404700})

    await page.route("**/api/proof", review)
    positive = ("2%", "1.00 天", "$36.00", "98.00 天", "$3,528.00")
    for stage, points, sample in (
        ("zero", 0, ZERO_FORECAST), ("positive", 2, positive),
        ("above scale", 4, ("4%", "0.50 天", "$18.00", "48.00 天", "$1,728.00")),
        ("retracted", 0, ("0%", "6.00 天", "$160.00", "600.00 天", "$16,000.00"))
    ):
        record["reviews"].append({
            "at": "2026-12-16T08:00:00-08:00" if stage == "retracted" else "2026-12-15T08:00:00-08:00",
            "points": points,
            "spent_nusd": 80_000_000_000 if stage == "retracted" else 72_000_000_000,
            "finding": f"复核样例 {stage}",
        })
        proof = monitor.proof_snapshot(record)
        # A new review may still show 0% while all four estimates have changed.
        await page.wait_for_function("value => document.getElementById('proof-finding').textContent === value",
                                     arg=record["reviews"][-1]["finding"], timeout=3500)
        await check_forecast(page, errors, stage, proof, sample=sample)
        await check_speedometer(page, errors, stage, proof)
    await page.unroute("**/api/proof", review)


async def check_budget(page, base, path, response, errors):
    # Replay the preview response with synthetic proposals. The preview
    # server rejects every POST even if interception fails.
    data = await response.json()
    proposal = {
        "key": "a" * 64, "state": "pending", "title": "模拟预算申请",
        "questions": ["模拟问题"], "files": ["BRANCH_TRIAL.md"],
        "model": "mock", "destination": "https://example.invalid/",
        "estimate": [100_000_000, 200_000_000], "cap": 500_000_000,
        "reservation": 500_000_000, "expires": 4_102_444_800,
    }
    cloud = dict(key="c" * 64, state="inconclusive", estimate_usd=0.57, budget_usd=0.60,
                 minutes=30, project="mock", zone="test", machine="mock-machine",
                 summary="模拟云主机任务", expires=4_102_444_800)
    decisions = []
    if path == "/":
        await check_institute(page, errors, "live sync", data["finances"])
        data["finances"].update(
            spent=72_340_000_000, held=13_560_000_000, approvals=2, approved_cap=25_000_000_000,
            latest_approved={"cap": 20_000_000_000, "spent": 3_120_000_000, "held": 0},
            cloud_count=1, cloud_estimate_usd=.57,
            institute=dict(total=73_770_000_000, vm=90_000_000, backup=1_340_000_000,
                           backup_at=data["time"], unpriced_vm=0),
            batches=[
                dict(kind="API", origin="自动审批", by="前任", title="复核实验",
                     at=1797409400, cap=20_000_000_000, spent=3_120_000_000, held=0),
                dict(kind="VM", origin="自动审批", by="前任", title="云端实验",
                     at=1797409300, cap=600_000_000, estimate_usd=.57, accrued=90_000_000),
                dict(kind="API", origin="用户网页审批", title="网页实验",
                     at=1797409200, cap=5_000_000_000, spent=1_100_000_000, held=0),
            ],
        )
        # Replay partial and pre-upgrade responses without changing the live ledger.
        async def replay(finances):
            await page.evaluate("""data => document.dispatchEvent(new CustomEvent('lab-status',
                {detail:{data, token:'mock'}}))""", dict(data, finances=finances, request=None, cloud=None))

        legacy = data["finances"].copy()
        costs = legacy.pop("institute")
        partial = dict(legacy, institute=dict(costs, backup=None, backup_at=None, total=72_430_000_000))
        await replay(partial)
        await check_institute(page, errors, "missing backup", partial)
        await replay(legacy)
        if await page.locator("#instituteTotal").inner_text() != "—":
            errors.append("Legacy API response showed a stale or API-only institute total")

    async def check_totals(stage, cap, spent):
        await check_institute(page, errors, stage, data["finances"])
        actual = await page.locator(".totals b").all_inner_texts()
        if actual != ["$72.34", "$13.56", cap, spent]:
            errors.append(f"{stage}: incorrect spending summary {actual}")

    async def status(route):
        if route.request.method != "GET":
            return await route.fallback()
        if route.request.url == base + "/api/status":
            data["request"] = proposal
            data["cloud"] = cloud
        else:
            data["pending"] = proposal["state"] == "pending"
        await route.fulfill(headers={"X-Lab-Token": "mock"}, json=data)

    async def decide(route):
        request = route.request
        if request.method != "POST" or request.headers.get("x-lab-token") != "mock":
            errors.append("Invalid budget submission")
            return await route.abort()
        decisions.append(request.post_data_json)
        target = cloud if request.url.endswith("/cloud-decision") else proposal
        target["state"] = "declined" if decisions[-1]["choice"] == "declined" else "starting"
        if target is proposal and proposal["state"] == "starting":
            data["finances"].update(
                approvals=3, approved_cap=25_500_000_000,
                latest_approved={"cap": proposal["cap"], "spent": 0, "held": 0},
            )
        await route.fulfill(status=204)

    await page.route(base + "/api/decision", decide)
    await page.route(base + "/api/cloud-decision", decide)
    await page.route(response.url, status)
    badge = page.locator("nav #progressLink #budgetBadge")
    panel = page.locator("#budget #proposal")
    link = page.locator("nav #progressLink")

    async def refresh():
        await page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    for key, button, choice in (("a", "no", "declined"), ("b", "yes", "approve_and_start")):
        proposal.update(key=key * 64, state="pending")
        await refresh()
        await badge.wait_for(state="visible")
        if await page.locator('nav a[href$="/#budget"], nav a[href$="/#roadmap"]').count() != 1:
            errors.append("Expected one shared progress and budget link")
        if await link.evaluate("a => a.href") != base + "/#budget":
            errors.append("Pending budget link does not point to the approval controls")
        if not await page.locator("nav").evaluate("""nav => {
            const links = [...nav.querySelectorAll(':scope > a')].map(a => a.getBoundingClientRect())
            return links.every((box, i) => box.left >= 0 && box.right <= innerWidth &&
                (!i || box.left >= links[i-1].right || box.top >= links[i-1].bottom))
        }"""):
            errors.append("Pending budget overlaps navigation or leaves the viewport")
        if path != "/":
            proposal["state"] = "expired"
            await refresh()
            await badge.wait_for(state="hidden")
            break
        await check_totals("pending", "$20.00", "$3.12")
        await link.click()
        await page.wait_for_url(base + "/#budget")
        await panel.get_by_text(proposal["title"], exact=True).wait_for()
        if await page.locator("#ceiling").inner_text() != "$0.50":
            errors.append("Wrong budget cap")
        if await page.evaluate("document.documentElement.scrollWidth > innerWidth"):
            errors.append("Horizontal overflow with pending budget")
        await page.locator("#" + button).click()
        await panel.wait_for(state="hidden")
        await badge.wait_for(state="hidden")
        await page.locator("#budget").wait_for(state="hidden")
        if choice == "declined":
            await check_totals("declined", "$20.00", "$3.12")
        else:
            await page.locator('#approvedCap:has-text("$0.50")').wait_for()
            await check_totals("approved", "$0.50", "$0.00")
            await page.locator('.totals a[href="#ledger"]').click()
            await page.wait_for_url(base + "/#ledger")
            await page.locator("#ledger[open] #costRows").wait_for()
            if "$25.50" not in await page.locator("#approvedHistory").inner_text():
                errors.append("Missing cumulative approval cap in the ledger")
            history = await page.locator("#batchRows").inner_text()
            if not all(v in history for v in ("用户网页审批", "自动审批", "前任", "$3.1200", "$1.1000", "$0.09", "估 $0.57")):
                errors.append("Approval origin, charges or VM estimates are missing")
            if not await page.locator("#batchTable").evaluate(
                """t => t.getBoundingClientRect().right <= t.parentElement.getBoundingClientRect().right &&
                        Array.from(t.querySelectorAll('td,th')).every(c=>c.scrollWidth<=c.clientWidth+1)"""
            ):
                errors.append("Approval details clipped in the ledger")
            if await page.locator("#totalExposure").inner_text() != "$85.90":
                errors.append("Incorrect expenses including reservations")
            if await page.locator("#instituteExposure").inner_text() != "$87.33":
                errors.append("Incorrect institute expenses including reservations")
            if await page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                errors.append("Horizontal overflow with the ledger open")
        if decisions != [{"key": proposal["key"], "choice": choice}]:
            errors.append(f"Incorrect or repeated decision for {button}")
        decisions.clear()
    if path == "/":
        budget = page.locator("#budget")
        cloud_panel = page.locator("#cloud-proposal")
        proposal.update(key="d" * 64, state="pending")
        cloud.update(state="pending")
        await refresh()
        await page.locator('#approval-count:has-text("2 项")').wait_for()
        if "mock-machine" in await budget.inner_text() or "模拟云主机任务" in await budget.inner_text():
            errors.append("Cloud details must be collapsed by default")
        if await page.evaluate("document.documentElement.scrollWidth > innerWidth"):
            errors.append("Horizontal overflow with both requests pending")
        await page.locator("#cloud-yes").click()
        await cloud_panel.wait_for(state="hidden")
        await page.locator('#approval-count:has-text("1 项")').wait_for()
        if not await panel.is_visible() or not await badge.is_visible():
            errors.append("Cloud decision hid an outstanding API request")
        await page.locator("#no").click()
        await budget.wait_for(state="hidden")
        await badge.wait_for(state="hidden")
        # Simulate a delayed status response sent before the decisions.
        await page.evaluate("""data => document.dispatchEvent(new CustomEvent('lab-status',
            {detail:{data, token:'mock'}}))""",
            dict(data, request=dict(proposal, state="pending"), cloud=dict(cloud, state="pending")))
        if await budget.is_visible() or await badge.is_visible():
            errors.append("A stale poll reopened an approved or declined request")
        cloud.update(state="inconclusive")
        await page.reload()
        await page.locator("#connection:has-text('已同步')").wait_for()
        if await budget.is_visible() or await badge.is_visible():
            errors.append("Closed requests visible on reload")
        cloud.update(key="e" * 64, state="pending")
        await refresh()
        await cloud_panel.wait_for()
        await page.route(base + "/api/cloud-decision", lambda route: route.abort(), times=1)
        await page.locator("#cloud-no").click()
        await page.locator('#cloud-receipt:has-text("无法确认")').wait_for()
        if not await cloud_panel.is_visible() or not await badge.is_visible():
            errors.append("Unconfirmed decision was treated as final")
        await page.locator("#cloud-no").click()
        await budget.wait_for(state="hidden")
        await badge.wait_for(state="hidden")
        if decisions != [{"key": "c" * 64, "choice": "approve_and_start"},
                         {"key": proposal["key"], "choice": "declined"},
                         {"key": cloud["key"], "choice": "declined"}]:
            errors.append("Incorrect API or cloud decision")
    if await link.evaluate("a => a.href") != base + "/#roadmap":
        errors.append("Progress link not restored after budget closure")


async def check_publications(page, errors):
    scores = {f"{i} / 25": i for i in range(26)}
    papers = page.locator("article.publication")
    count = await papers.count()
    if not count or await page.locator(".impact-rating").count() != count:
        errors.append("Expected one impact estimate per public paper")
    links = page.locator(".publication-index .links a")
    if await links.count() != count:
        errors.append("Expected one index link per public paper")
        return
    previous = 100
    for index in range(count):
        paper = papers.nth(index)
        await links.nth(index).click()
        await paper.wait_for(state="visible")
        if await page.locator("article.publication:visible").count() != 1:
            errors.append("Only the selected paper should be expanded")
        rating = paper.locator(".impact-rating")
        if await rating.count() != 1 or not await rating.locator(".impact-score").is_visible():
            errors.append(f"Paper {index + 1} lacks a visible score")
            continue
        toggle = rating.locator("summary")
        await toggle.click()
        parts = await rating.locator("dd").all_inner_texts()
        total = await rating.locator(".impact-score strong").inner_text()
        if (len(parts) != 4 or not all(part in scores for part in parts)
                or total != str(sum(scores[part] for part in parts))):
            errors.append(f"Paper {index + 1} has inconsistent scores: {parts} vs {total}")
        else:
            if int(total) > previous:
                errors.append(f"Paper {index + 1} is out of descending impact order")
            previous = int(total)
        link = links.nth(index)
        title = await paper.locator("h2").inner_text()
        if (await link.get_attribute("href") != "#" + await paper.get_attribute("id")
                or await link.inner_text() != f"{title} · {total} 分"):
            errors.append(f"Index entry {index + 1} does not match {title} ({total})")
        if not await rating.locator("dl").is_visible() or "证明黎曼猜想" not in await rating.inner_text():
            errors.append(f"Paper {index + 1} lacks an accessible scoring explanation")
        if await page.evaluate("document.documentElement.scrollWidth > innerWidth"):
            errors.append("Horizontal overflow with paper assessment open")
        await toggle.click()


async def check(browser, base, path, width):
    page = await browser.new_page(viewport={"width": width, "height": 840})
    page.set_default_timeout(8500)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    release_status = asyncio.Event()

    async def local_read(route):
        request = route.request
        if request.method == "GET" and request.url.startswith(base + "/"):
            if path == "/" and request.url in (base + "/api/status", base + "/api/proof"):
                await release_status.wait()
            await route.continue_()
        else:
            errors.append(f"Blocked {request.method} {request.url}")
            await route.abort()

    def response_received(response):
        if response.status >= 400:
            errors.append(f"{response.status} {response.url}")

    page.on("response", response_received)
    await page.route("**/*", local_read)
    try:
        if path == "/":
            # Exercise real proof polling while keeping the ledger stable in budget tests.
            await page.add_init_script("""const schedule = window.setInterval.bind(window)
                window.setInterval = (fn, ms) => ms === 1000 ? schedule(fn, ms) : 0""")
        status_url = base + ("/api/status" if path in ("/", "/research") else "/api/budget-status")
        async with page.expect_response(status_url) as initial:
            await page.goto(base + path)
            await page.locator(READY[path]).first.wait_for(state="attached")
            if path == "/":
                await check_home(page, errors, release_status)
        await page.evaluate("document.fonts.ready")
        content = await page.evaluate("document.documentElement.scrollWidth")
        if content > width:
            errors.append(f"Horizontal overflow of {content - width}px")
        if path == "/results":
            await check_publications(page, errors)
        if path == "/atlas":
            if await page.locator('#category option[value="题录"]').count() != 1:
                errors.append("Duplicate archive category")
            await page.locator("#routes button").first.click()
            await page.locator("#category").select_option("notes")
            expected = (await page.locator("#routes b").first.inner_text()).split()[0]
            if (await page.locator("#found").inner_text()).split()[0] != expected:
                errors.append("Annotated count differs from filtered results")
        if path == "/research":
            await page.locator("#records-tests > summary").click()
            first = page.locator("#records details").first
            await first.locator("summary").click()
            original = await first.element_handle()
            await page.locator("#more").click()
            if (await page.locator("#records details").count() != 33
                    or not await original.evaluate("node => node.isConnected && node.open")):
                errors.append("Loading the next page replaced existing experiment records")
            await page.locator("#records-tests > summary").click()
            for key, number in (("tail-cost", "4,096"), ("growth-samples", "2,059")):
                await page.locator("#" + key).click()
                if (number not in await page.locator("#branch-result").inner_text()
                        or await page.locator("#branch-note").get_attribute("href") != "/notes/" + key):
                    errors.append(f"Wrong research summary or evidence link for {key}")
        links = page.locator("nav > a")
        if await links.count() != len(monitor.PAGES) or await page.locator("nav details").count():
            errors.append("All pages should be linked directly in the header")
        if not await links.evaluate_all("""links => links.every(link => {
            const box = link.getBoundingClientRect()
            return box.width > 0 && box.height > 0 && box.left >= 0 && box.right <= innerWidth
        })"""):
            errors.append("Navigation links are hidden or clipped")
        await check_budget(page, base, path, await initial.value, errors)
    except Error as exc:
        errors.append(str(exc))
    finally:
        release_status.set()
        await page.close()
    print(f"{path} {width}px", " | ".join(errors) if errors else "OK", flush=True)
    return not errors


async def run(base, paths):
    env = os.environ.copy()
    fonts = ROOT / ".tools/dashboard-fonts.conf"
    if fonts.is_file():
        env.setdefault("FONTCONFIG_FILE", str(fonts))
    libs = ROOT / ".tools/browser-libs"
    if libs.is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(
            filter(None, (str(libs), env.get("LD_LIBRARY_PATH")))
        )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(env=env)
        # Keep both layouts concurrent without making every page compete for
        # the same local ledgers and cold caches during a site-wide check.
        results = []
        for path in paths:
            results.extend(await asyncio.gather(
                *(check(browser, base, path, width) for width in (390, 1280))
            ))
        await browser.close()
        return all(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help=", ".join(READY))
    paths = list(dict.fromkeys(parser.parse_args().paths)) or ["/"]
    if set(paths) - READY.keys():
        parser.error("Expected dashboard paths from " + ", ".join(READY))
    with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            ok = asyncio.run(run(f"http://127.0.0.1:{server.server_port}", paths))
        finally:
            server.shutdown()
            thread.join()
    sys.exit(0 if ok else 1)
