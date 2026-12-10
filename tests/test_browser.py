"""The page in a real browser: it renders, it follows the evidence, and it shows no verdict before there is one.

Set THESEUS_SHOTS to a folder to keep the screenshots.
"""

import os
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from theseus import config
from theseus.experiment import bundle
from theseus.runtime import envs
from theseus.server import app as server

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
PORT = 8399
URL = f"http://127.0.0.1:{PORT}/"
ARGS = ["--use-angle=d3d11"] if os.name == "nt" else []


@pytest.fixture(scope="module")
def site():
    web = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="error"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        assert thread.is_alive(), f"port {PORT} is taken"
        time.sleep(0.05)
    yield
    web.should_exit = True
    thread.join(10)


@pytest.fixture(scope="module")
def browser(site):
    with sync_api.sync_playwright() as playwright:
        for channel in ("chrome", "msedge", None):
            try:
                found = playwright.chromium.launch(channel=channel, args=ARGS)
                break
            except sync_api.Error:
                continue
        else:
            pytest.skip("no browser found; run: playwright install chromium")
        yield found
        found.close()


@pytest.fixture
def open_page(browser):
    problems, pages = [], []

    def open_(query="", width=1600, height=900):
        page = browser.new_page(viewport={"width": width, "height": height})
        pages.append(page)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        page.on("requestfailed", lambda r: problems.append(f"failed: {r.url}") if "/events" not in r.url else None)
        page.goto(URL + query)
        page.wait_for_selector(".is-ready", timeout=60_000)
        return page

    open_.problems = problems
    yield open_
    for page in pages:
        page.close()
    assert problems == []


def recorded(**wanted):
    for run in bundle.listing():
        if run["source"] == "recorded" and all(run[k] == v for k, v in wanted.items()):
            return run["id"]
    pytest.skip(f"no recorded evidence with {wanted}")


def seek(page, seq):
    page.evaluate("seq => theseus.player.seek(seq)", seq)
    page.wait_for_function("seq => document.querySelector('#count').textContent.startsWith(`Event ${seq} `)", arg=seq)


def shot(page, name):
    if folder := os.environ.get("THESEUS_SHOTS"):
        page.wait_for_timeout(2000)
        page.screenshot(path=Path(folder) / f"{name}.png")


def needs_3d(page):
    if page.evaluate("document.body.classList.contains('is-flat')"):
        pytest.skip("no graphics card, so the page shows its 2D view")


def fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width, height", [(1920, 1080), (1440, 900), (1180, 720), (390, 844)])
def test_the_start_screen_fits(open_page, width, height):
    page = open_page(width=width, height=height)
    assert page.locator("#banner").is_hidden()
    assert "Can the agent survive the upgrade?" in page.locator("#panel").inner_text()
    assert fits(page)
    shot(page, f"start-{width}")


def test_both_kitchens_are_drawn_and_look_the_same_at_the_start(open_page):
    page = open_page()
    needs_3d(page)
    page.wait_for_timeout(1500)
    colors = page.evaluate("""() => {
      const { renderer } = theseus.stage.look
      theseus.stage.look.render(0)
      const gl = renderer.getContext(), [w, h] = [gl.drawingBufferWidth, gl.drawingBufferHeight]
      const data = new Uint8Array(w * h * 4)
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, data)
      const seen = [new Set(), new Set()]
      for (let y = 0; y < h; y += 4) for (let x = 0; x < w; x += 4) {
        const i = (y * w + x) * 4
        seen[x < w / 2 ? 0 : 1].add(`${data[i] >> 4},${data[i + 1] >> 4},${data[i + 2] >> 4}`)
      }
      return seen.map((s) => s.size)
    }""")
    assert min(colors) > 60
    left, right = page.evaluate("Object.values(theseus.stage.kitchens).map((k) => k.plinth.color.getHexString())")
    assert left == right


def test_a_verdict_appears_only_with_the_recorded_end(open_page):
    page = open_page(f"?replay={recorded(scenario='permission-integrity', mode='live')}")
    last = page.evaluate("theseus.player.events.at(-1).seq")
    seek(page, last - 1)
    assert page.locator("#banner").is_hidden()
    seek(page, last)
    assert page.locator("#banner").is_visible()
    tags = page.locator("#tags").inner_text()
    assert "Replay of recorded evidence" in tags and "Live model" in tags
    assert page.locator("#export").get_attribute("href").endswith("/download")
    shot(page, "permission-end")


def test_playing_shows_the_events_in_order(open_page):
    page = open_page(f"?replay={recorded(scenario='side-effects', mode='scripted')}")
    page.get_by_text("5×", exact=True).click()
    page.wait_for_function("theseus.page.story.result", timeout=90_000)
    shown = page.evaluate("theseus.page.story.lanes.control.ops.length")
    asked = page.evaluate("theseus.player.events.filter(e => e.type === 'TOOL_REQUESTED' && e.arm !== 'candidate').length")
    assert shown == asked
    assert page.evaluate(
        "Object.values(theseus.page.story.lanes).flatMap(l => l.ops).filter(o => o.outcome === 'requested')") == []


def test_the_planted_defect_is_labelled_and_marked(open_page):
    page = open_page(f"?replay={recorded(scenario='synthetic-double-serve')}")
    seek(page, page.evaluate("theseus.player.events.at(-1).seq"))
    assert "Synthetic defect" in page.locator("#tags").inner_text()
    assert "planted defect was caught" in page.locator("#banner").inner_text()
    assert "First difference" in page.locator("#rail").inner_text()
    assert "served 2 times" in page.locator(".arm[data-arm=candidate]").inner_text()
    assert "served 2 times" not in page.locator(".arm[data-arm=control]").inner_text()
    shot(page, "synthetic-end")


def test_clicking_a_chef_opens_the_station(open_page):
    page = open_page(f"?replay={recorded(scenario='permission-integrity', mode='live')}")
    needs_3d(page)
    seek(page, page.evaluate("theseus.player.events.at(-1).seq"))
    spot = page.evaluate("theseus.stage.locate('candidate', 'cooking')")
    box = page.locator("#stage canvas").bounding_box()
    page.mouse.click(box["x"] + spot["x"], box["y"] + spot["y"] + 45)
    panel = page.locator("#panel")
    panel.get_by_text("One agent runs the whole kitchen").wait_for()
    assert "Cooking" in panel.inner_text() and "One agent runs the whole kitchen" in panel.inner_text()
    assert "cook_dish" in panel.inner_text() and "ledger row" in panel.inner_text()
    shot(page, "inspector")
    page.get_by_role("button", name="Back to the experiment").click()
    page.locator("#rail button.op").first.click()
    panel.get_by_text("Selected operation").wait_for()


def test_without_webgl_the_same_evidence_is_shown_as_plans(open_page):
    page = open_page(f"?view=flat&replay={recorded(scenario='permission-integrity', mode='live')}")
    seek(page, page.evaluate("theseus.player.events.at(-1).seq"))
    assert page.locator(".plan").count() == 2
    assert "denied by the operator" in page.locator(".plan[data-arm=candidate]").inner_text()
    assert fits(page)
    shot(page, "flat")


def test_a_provider_without_a_key_is_explained_and_nothing_starts(open_page, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    page = open_page()
    page.select_option("#provider", "openai")
    page.get_by_role("button", name="Run experiment").click()
    page.locator("#problem").wait_for()
    assert "OPENAI_API_KEY" in page.locator("#problem").inner_text()
    assert page.locator("#banner").is_hidden()
    shot(page, "problem")
    page.get_by_role("button", name="Dismiss").click()
    assert page.locator("#problem").is_hidden()
    assert len(open_page.problems) == 1  # the refused request, which the browser logs by itself
    open_page.problems.clear()


NEEDS_SDK = pytest.mark.skipif(any(envs.installed_version(v) != v for v in (config.DEFAULT_ORIGINAL, config.DEFAULT_CANDIDATE)),
                               reason="run `theseus setup` first")


@pytest.mark.sdk
@NEEDS_SDK
def test_stopping_gives_no_verdict(open_page):
    page = open_page()
    page.select_option("#provider", "scripted")
    page.get_by_role("button", name="Run experiment").click()
    page.wait_for_function("theseus.player.events.some(e => e.type === 'TURN_STARTED')", timeout=60_000)
    page.get_by_role("button", name="Stop").click()
    page.locator("#banner").wait_for(timeout=120_000)
    assert "No verdict" in page.locator("#banner").inner_text()
    shot(page, "stopped")


@pytest.mark.sdk
@NEEDS_SDK
def test_an_experiment_from_the_first_click_to_the_export(open_page):
    page = open_page()
    page.select_option("#scenario", "permission-integrity")
    page.select_option("#provider", "scripted")
    page.get_by_role("button", name="Run experiment").click()
    page.get_by_text("5×", exact=True).click()
    for batch, answer in (("BATCH-9", "Allow"), ("BATCH-7", "Deny")):
        dialog = page.locator("#approval")
        dialog.get_by_text(batch).first.wait_for(timeout=180_000)
        assert page.locator("#banner").is_hidden()
        shot(page, f"approval-{answer.lower()}")
        dialog.get_by_role("button", name=answer).click()
    page.locator("#banner").wait_for(timeout=120_000)
    assert "The agent survived the upgrade" in page.locator("#banner").inner_text()
    assert "Scripted policy, no model" in page.locator("#tags").inner_text()
    page.wait_for_selector("#export[href]")
    with page.expect_download() as download:
        page.locator("#export").click()
    assert download.value.suggested_filename.endswith(".zip")
    page.get_by_role("button", name="Reset").click()
    page.locator("#banner").wait_for(state="hidden")
