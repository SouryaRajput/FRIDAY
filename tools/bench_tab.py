"""Exercise the exact extension DOM function in isolated Chromium, without user tabs."""

import json
import time
from pathlib import Path
from statistics import median

from playwright.sync_api import sync_playwright

js = Path("browser_bridge/worker.js").read_text()
js = js[js.index("function interact(") :]
with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=str(
            next(
                (Path.home() / ".cache/ms-playwright").glob(
                    "chromium-*/chrome-linux64/chrome"
                )
            )
        )
    )
    page = browser.new_page(viewport={"width": 1100, "height": 680})
    page.set_content(
        '<style>button{display:block;margin:12px;padding:8px}</style><input aria-label="Search"><select aria-label="State"><option>OK</option><option>Down</option></select><input type="file" aria-label="Upload"><input type="password" aria-label="Secret"><button>Duplicate</button><button>Duplicate</button>'
        + "".join(
            f'<button onclick="window.selected={i}"><span>{name} {i}</span></button>'
            for i, name in enumerate(
                ["Service", "Logs", "View events", "Project", "Settings"] * 20
            )
        )
    )
    page.evaluate("window.fridayAct = (" + js + ");void 0")

    def act(op, **args):
        return page.evaluate("arg=>window.fridayAct(arg)", {"op": op, **args})

    reads, clicks = [], []
    for i in range(100):
        start = time.perf_counter()
        observed = act("read")
        assert "Secret" not in observed
        token = json.loads(observed)["id"]
        reads.append((time.perf_counter() - start) * 1000)
        label = (
            ["Service", "Logs", "View events", "Project", "Settings"][i % 5]
            + " "
            + str(i)
        )
        start = time.perf_counter()
        assert act("click", target=label, observed=token).startswith("Clicked")
        clicks.append((time.perf_counter() - start) * 1000)
        assert page.evaluate("window.selected") == i
    print(
        "DOM fixtures 100/100. Median/p95 ms",
        [(median(t), sorted(t)[94]) for t in (reads, clicks)],
    )
    assert act("click", target="Duplicate").startswith("Error")
    assert act("type", target="Secret", value="no").startswith("Error")
    assert act("type", target="Search", value="test").startswith("Updated")
    assert act("select", target="State", value="Down").startswith("Updated")
    assert act(
        "upload", target="Upload", file={"data": "YQ==", "name": "fixture.txt"}
    ).startswith("Updated")
    assert (
        page.evaluate("document.querySelector('[type=file]').files[0].name")
        == "fixture.txt"
    )
    page.evaluate("window.scrollTo(0,0)")
    assert "didn't move" in act("scroll", value=-1)
    assert act("scroll", value=1) == "Scrolled"
    token = json.loads(act("read"))["id"]
    page.evaluate("""() => {
        const first = document.querySelector('button[onclick]');
        first.replaceWith(first.cloneNode(true));
    }""")
    assert "Control changed" in act("click", target="Service 0", observed=token)
    assert page.evaluate("window.selected") == 99
    assert "Page changed" in act("click", target="Logs 1", observed="obsolete")
    page.mouse.click(4, 4)
    assert "Manual" in act("read")
    page.set_content(
        '<main style="height:200px;overflow:auto"><article>North <button>Details</button></article>'
        '<div style="height:600px"></div><article>South <button id="south" '
        'onclick="window.hit=1">Details</button></article></main>'
    )
    page.evaluate("window.fridayPaused=false")
    search = json.loads(act("find", target="South Details"))
    assert len(search["controls"]) == 1
    assert search["controls"][0][3] == "South Details"
    assert act("scroll", value=1, observed=search["id"]) == "Scrolled"
    assert page.evaluate("document.querySelector('main').scrollTop") > 0
    search = json.loads(act("find", target="South"))
    assert act("click", target="#1", observed=search["id"]) == "Clicked #1"
    assert page.evaluate("window.hit") == 1
    page.evaluate("document.querySelector('#south').replaceWith(document.querySelector('#south').cloneNode(true))")
    assert "Control changed" in act("click", target="#1", observed=search["id"])
    browser.close()
