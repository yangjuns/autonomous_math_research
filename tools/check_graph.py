"""Run with uv run --offline --with playwright python tools/check_graph.py."""

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from check_dashboard import Preview, ROOT
from tools import theorem_graph


# Recover the directed graph from the actual rendered path endpoints and
# arrowheads. This also detects reversed lines and missing reciprocal arrows.
READ_GRAPH = """svg => {
    const entries = [...svg.querySelectorAll('g[data-node]')].map(node => ({
        id: node.dataset.node, box: node.querySelector('.frame').getBoundingClientRect(),
        text: node.querySelector('text'),
        kind: ['theorem','hypothesis'].find(k => node.classList.contains(k))
    }))
    const bounds = svg.getBoundingClientRect()
    for (const {id, box, text} of entries) {
        if (!box.width || !box.height || box.left < bounds.left || box.top < bounds.top ||
            box.right > bounds.right || box.bottom > bounds.bottom)
            throw Error('Missing or clipped node ' + id)
        const label = text.getBoundingClientRect()
        if (label.left < box.left || label.right > box.right ||
            label.top < box.top || label.bottom > box.bottom)
            throw Error('Label outside node ' + id)
        for (const other of entries) {
            const b = other.box
            if (other.id !== id && box.right > b.left && box.left < b.right &&
                box.bottom > b.top && box.top < b.bottom)
                throw Error('Overlapping nodes ' + id + ' and ' + other.id)
        }
    }
    function endpoint(path, length) {
        const {x, y} = path.getPointAtLength(length).matrixTransform(path.getScreenCTM())
        const near = entries.filter(({box: b}) => {
            const gap = Math.max(b.left - x, x - b.right, b.top - y, y - b.bottom)
            return gap >= -1 && gap <= 5 * path.getScreenCTM().a
        })
        if (near.length !== 1) throw Error('Detached arrow ' + path.getAttribute('d'))
        return near[0].id
    }
    const edges = [], lines = []
    for (const wire of svg.querySelectorAll('g.edge .wire')) {
        const kind = ['implies','gap','uses','reference'].find(k => wire.parentNode.classList.contains(k))
        const start = endpoint(wire, 0), end = endpoint(wire, wire.getTotalLength())
        if (wire.parentNode.dataset.from !== start || wire.parentNode.dataset.to !== end)
            throw Error('Arrow mislabelled ' + start + ' → ' + end)
        if ((getComputedStyle(wire).strokeDasharray === 'none') !== (kind === 'implies'))
            throw Error('Incorrect line style for ' + kind + ' ' + start + ' → ' + end)
        const mid = wire.getPointAtLength(wire.getTotalLength() / 2).matrixTransform(wire.getScreenCTM())
        for (const other of lines) {
            if (other.start === end && other.end === start &&
                Math.hypot(mid.x - other.mid.x, mid.y - other.mid.y) < 2)
                throw Error('Overlapping opposite arrows ' + start + ' / ' + end)
        }
        lines.push({start, end, mid})
        const marker = attr => {
            const ref = wire.getAttribute(attr)
            return ref && svg.querySelector(ref.slice(4, -1))?.tagName === 'marker'
        }
        if (!marker('marker-end')) throw Error('Missing arrowhead ' + start + ' → ' + end)
        edges.push([start, end, kind])
        if (marker('marker-start')) edges.push([end, start, kind])
    }
    return {nodes: entries.map(({id,kind,text}) => [id,kind,text.textContent]), edges}
}"""


def check_layout(page):
    overflow = page.evaluate("""() => [...document.querySelectorAll(
        'html,.toolbar,.under,#matches,#inspector,#pathStrip,.researchGap'
    )].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.id || el.className || el.tagName)""")
    assert not overflow, overflow
    expect(page.locator("#notice")).to_be_hidden()
    expect(page.locator("#detail")).not_to_contain_text("undefined")


def check_graph(page, data, *, background=False):
    group = data["group"]
    nodes, edges = data["nodes"], data["edges"]
    if group.startswith("pool-"):
        if background:
            nodes = [n for n in nodes if n["id"].startswith(("lean:", "pool:"))]
            edges = [e for e in edges if e["kind"] in ("uses", "reference")]
        else:
            nodes = [n for n in nodes if not n["id"].startswith("lean:")]
            edges = [e for e in edges if e["kind"] in ("implies", "gap")]
    expected = sorted([n["id"], n["kind"], n["label"]] for n in nodes)
    page.wait_for_function("""keys => [...document.querySelectorAll('#network g[data-node]')]
        .map(el => el.dataset.node).sort().join() === keys.join()""", arg=[n[0] for n in expected])
    actual = page.locator("#network").evaluate(READ_GRAPH)
    assert sorted(actual["nodes"]) == expected, group
    expected = sorted([e["source"], e["target"], e["kind"]] for e in edges)
    assert sorted(actual["edges"]) == expected, (group, actual["edges"], expected)
    check_layout(page)


def check_path(page, data, key, *route):
    """Check the actual highlighted SVG and its text equivalent independently."""
    path = (key, *route)
    labels = {n["id"]: n["label"] for n in data["nodes"]}
    steps = [(a, b, "gap" if a.startswith("pool:") or a in ("co-eq", "nonuniform") else "implies")
             for a, b in zip(path, route)]
    expected = set(steps)
    strip = page.locator("#pathStrip")
    expect(strip).to_be_visible()
    expect(strip.locator("b")).to_have_text([labels[node] for node in path])
    expect(strip.locator("button")).to_have_text(["待证" if kind == "gap" else "已证" for _, _, kind in steps])
    actual = page.locator("#network").evaluate("""svg => {
        const viewport = svg.parentNode.getBoundingClientRect()
        for (const frame of svg.querySelectorAll('g[data-node].lit .frame')) {
            const r = frame.getBoundingClientRect()
            if (r.left < viewport.left - 1 || r.right > viewport.right + 1 ||
                r.top < viewport.top - 1 || r.bottom > viewport.bottom + 1)
                throw Error('Highlighted node off canvas ' + frame.parentNode.dataset.node)
        }
        const nodes = [...svg.querySelectorAll('g[data-node].lit')].map(n => n.dataset.node)
        const edges = [...svg.querySelectorAll('g.edge.lit')].map(g => [
            g.dataset.from, g.dataset.to, g.classList.contains('gap') ? 'gap' : 'implies',
            g.querySelector('.wire').hasAttribute('marker-start')
        ])
        const opacity = g => getComputedStyle(g).opacity * getComputedStyle(g.querySelector('.wire')).opacity
        const lit = [...svg.querySelectorAll('g.edge.lit')].map(opacity)
        const other = [...svg.querySelectorAll('g.edge:not(.lit)')].map(opacity)
        return {nodes, edges, dimmed: Math.min(...lit) > Math.max(...other)}
    }""")
    assert set(actual["nodes"]) == set(path), (path, actual)
    edges = set()
    for source, target, kind, both in actual["edges"]:
        if both and (target, source, kind) in expected:
            source, target = target, source
        edges.add((source, target, kind))
    assert edges == expected, (path, edges, expected)
    assert actual["dimmed"], (path, "unselected paths not dimmed")


def topics(page, groups):
    categories = page.locator("#categories button")
    topic = page.locator("#topic")
    for category in dict.fromkeys(group["category"] for group in groups):
        button = categories.filter(has_text=category)
        if button.get_attribute("aria-pressed") != "true":
            button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        for group in (g["id"] for g in groups if g["category"] == category):
            if topic.input_value() != group:
                topic.select_option(group)
            data = theorem_graph.query({"group": [group]})
            check_graph(page, data)
            yield data


def check(browser, base, width):
    mobile = width <= 860
    page = browser.new_page(viewport={"width": width, "height": 840}, has_touch=mobile,
                            is_mobile=mobile, service_workers="block")
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

    def local_only(route):
        request = route.request
        if request.method == "GET" and request.url.startswith(base + "/"):
            if request.url == base + "/api/budget-status":
                return route.fulfill(json={"pending": False})
            return route.continue_()
        errors.append((request.method, request.url))
        return route.abort()

    def activate(element):
        if mobile:
            element.tap()
        else:
            element.click()

    def inline(group):
        return group.startswith("pool-") or group in {"core", "proofs", "reductions", "conditions"}

    def close_details():
        if mobile:
            if inline(page.locator("#topic").input_value()):
                expect(page.locator("#dock #detail")).to_be_visible()
                assert page.locator("#dock").evaluate("""dock =>
                    dock.getBoundingClientRect().top >= document.querySelector('#viewport').getBoundingClientRect().bottom""")
            else:
                expect(page.locator("#sheet #detail")).to_be_visible()
                activate(page.locator("#close"))
        expect(page.locator("#sheet")).to_be_hidden()

    def detail(key):
        data = theorem_graph.query({"node": [key]})
        expect(page.locator('#network [aria-pressed=true][data-node]')).to_have_attribute("data-node", key)
        inspector = page.locator("#detail")
        expect(inspector).to_be_visible()
        expect(inspector).to_contain_text(data["statement"])
        expect(inspector).to_contain_text(data["scope"])
        expect(inspector.locator("a").first).to_have_attribute("href", data["url"])
        expect(inspector.locator("a").first).to_contain_text(data["source"])
        if key.startswith("pool:"):
            note = data["research"]
            for field in ("route", "purpose", "explanation", "gap"):
                expect(inspector).to_contain_text(note[field])
        check_layout(page)
        close_details()

    def select_node(key):
        activate(page.locator(f'#network [data-node="{key}"]'))
        detail(key)

    def check_step(data, path, index):
        start, end = path[index:index + 2]
        edge = next(e for e in data["edges"] if e["source"] == start and e["target"] == end)
        activate(page.locator("#pathStrip button").nth(index))
        expect(page.locator("#detail .evidence").filter(has_text=edge["reason"])).to_be_visible()
        if (start, end) == ("sat", "eq"):
            expect(page.locator("#detail h2")).to_have_text("SAT ∈ P ↔ P = NP")
        check_path(page, data, *path)
        close_details()

    def check_citation(data, kind):
        edge = next(e for e in data["edges"] if e["kind"] == kind)
        page.locator(f'.edge.{kind}[data-from="{edge["source"]}"][data-to="{edge["target"]}"]').press("Enter")
        expect(page.locator("#detail")).to_contain_text(edge["reason"])
        expect(page.locator("#pathStrip .proved:visible, #network .edge.lit.implies")).to_have_count(0)
        close_details()

    def check_pool(data):
        button = page.locator("#showReferences")
        expect(button).to_be_visible()
        expect(page.locator("#network .goal.hypothesis")).to_have_count(2)
        questions = [n["id"] for n in data["nodes"] if n["id"].startswith("pool:")]
        targets = {"eq": {"eq", "sat"}, "neq": {"neq"}}
        selected = page.locator('#network [data-node][aria-pressed=true]')
        expect(selected).to_have_attribute("data-node", questions[0])
        for key in questions:
            select_node(key)
            intermediate = "hard-sat" if key in ("pool:signed-cover", "pool:affine-moment") else "tally"
            targets["neq"].update((key, intermediate))
            check_path(page, data, key, intermediate, "neq")
            if key in ("pool:count-transfer", "pool:signed-cover"):
                for index in (0, 1):
                    check_step(data, (key, intermediate, "neq"), index)
        for goal, relevant in targets.items():
            select_node(goal)
            expect(page.locator("#topic")).to_have_value(data["group"])
            lit = page.locator("#network g.lit[data-node]").evaluate_all("nodes => nodes.map(n => n.dataset.node)")
            assert set(lit) == relevant, (goal, lit)
            expect(page.locator("#network .edge.lit.gap")).to_have_count(len(questions) if goal == "neq" else 0)
        if data["group"] == "pool-frontier":
            for source, target in (("pool:count-transfer", "tally"), ("tally", "neq")):
                edge = next(e for e in data["edges"] if e["source"] == source and e["target"] == target)
                page.locator(f'.edge[data-from="{source}"][data-to="{target}"]').press("Enter")
                expect(page.locator("#detail")).to_contain_text(edge["reason"])
                expect(page.locator("#sheet")).to_be_hidden()
                check_layout(page)
        activate(button)
        check_graph(page, data, background=True)
        expect(button).to_have_attribute("aria-pressed", "true")
        check_citation(data, "reference")
        activate(button)
        check_graph(page, data)
        expect(button).to_have_attribute("aria-pressed", "false")
        return len(questions)

    page.route("**/*", local_only)
    response = page.goto(base + "/graph")
    assert response.ok, response.status
    expect(page.locator("#topic")).to_have_value("core")
    expect(page.locator("#network .goal.hypothesis")).to_have_count(2)
    expect(page.locator("#sheet")).to_be_hidden()

    # A horizontal SVG line has zero geometric height. Hit the middle of
    # its visible stroke with a real pointer and follow the cited theorem.
    edge = page.locator('.edge[data-from="eq"][data-to="sat"]')
    x, y = edge.evaluate("""g => {
        const r = g.getBoundingClientRect()
        return [r.x + r.width / 2, r.y + r.height / 2]
    }""")
    (page.touchscreen.tap if mobile else page.mouse.click)(x, y)
    expect(page.locator("#kind")).to_have_text("双向蕴含")
    core = theorem_graph.query({})
    reasons = [e["reason"] for e in core["edges"] if {e["source"], e["target"]} == {"eq", "sat"}]
    expect(page.locator("#detail .evidence")).to_have_text(reasons)
    expect(page.locator("#detail .via")).to_contain_text("SAT 完备")
    activate(page.locator("#detail .via"))
    detail("npc-sat")

    node = page.locator('#network [data-node="eq"]')
    activate(page.locator("#fit"))
    expect(page.locator("#minus")).to_be_disabled()
    assert page.locator("#viewport").evaluate(
        "el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight")
    initial = node.bounding_box()["width"]
    activate(page.locator("#plus"))
    assert node.bounding_box()["width"] > initial
    activate(page.locator("#minus"))
    assert abs(node.bounding_box()["width"] - initial) < 1

    activate(page.locator('#network [data-node="neq"]'))
    detail("neq")
    activate(page.locator('#network [data-node="npc-sat"]'))
    detail("npc-sat")

    groups = core["groups"]
    examples = {
        "core": [("co-eq", "eq"), ("nonuniform", "eq"), ("3sat", "sat", "eq"),
                 ("hard-clique", "hard-sat", "neq")],
        "proofs": [("bounded", "taut", "co-eq", "eq"), ("unbounded", "no-taut", "co-neq", "neq")],
        "reductions": [("vc", "clique", "sat", "eq")],
        "conditions": [("unary", "neq")],
    }
    questions = 0
    for data in topics(page, groups):
        group = data["group"]
        if group.startswith("pool-"):
            questions += check_pool(data)
        else:
            expect(page.locator("#showReferences")).to_be_hidden()
            for path in examples.get(group, ()):
                select_node(path[0])
                check_path(page, data, *path)
                if path[0] == "3sat":
                    # The double arrow is drawn eq → sat. This step uses its reverse.
                    check_step(data, path, 1)
            if group in ("conditions", "sparse"):
                check_citation(data, "reference" if group == "conditions" else "uses")
    assert questions == core["questions"], questions
    for query, key in (("P!=NP", "neq"), ("SparseWitness.firstExists", "lean:SparseWitness.firstExists")):
        page.locator("#search").fill(query)
        match = page.locator("#matches button").first
        data = theorem_graph.query({"node": [key]})
        expect(match).to_contain_text(data["label"])
        check_layout(page)
        activate(match)
        expect(page.locator("#topic")).to_have_value(data["group"])
        expect(page.locator("#showReferences")).to_be_hidden()
        expect(page.locator("#matches")).to_be_hidden()
        detail(key)

    page.locator("#categories button").filter(has_text="经典命题").click()
    page.locator("#topic").select_option("conditions")
    page.locator('.edge[data-from="unary"][data-to="neq"]').press("Enter")
    expect(page.locator("#detail .via")).to_contain_text("一元对角判据")
    activate(page.locator("#detail .via"))
    expect(page.locator("#topic")).to_have_value("criteria")
    detail("criterion")
    assert not errors, errors
    page.close()
    print(f"/graph {width}px · {len(groups)} topics · {questions} question paths OK", flush=True)


def main():
    env = os.environ.copy()
    fonts = ROOT / ".tools/dashboard-fonts.conf"
    libs = ROOT / ".tools/browser-libs"
    if fonts.is_file():
        env.setdefault("FONTCONFIG_FILE", str(fonts))
    if libs.is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, (str(libs), env.get("LD_LIBRARY_PATH"))))
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server, \
            sync_playwright() as playwright:
        theorem_graph.DATABASE = Path(tmp) / "graph.sqlite3"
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
