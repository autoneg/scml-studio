"""Record the GIFs of the README and the docs from a running scml-studio.

    HOME=/tmp/demo scml-studio --port 8940 --no-browser &      # a clean home folder: no private paths
    uv run --no-project --with playwright python scripts/record_gifs.py http://127.0.0.1:8940 [scene ...]

Needs Google Chrome, ffmpeg and `playwright install ffmpeg`, and the filled-in template (docs/custom-agents.md) under My agents.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

OUT = Path(__file__).parent.parent / "docs" / "assets"
CURSOR = """
addEventListener('DOMContentLoaded', () => {
  const c = document.createElement('div');
  c.style.cssText = 'position:fixed;z-index:99999;width:22px;height:22px;border-radius:50%;background:rgba(194,65,12,.45);border:2px solid #C2410C;pointer-events:none;transform:translate(-50%,-50%);left:-50px;top:-50px;transition:width .12s,height .12s';
  document.body.append(c);
  addEventListener('mousemove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
  addEventListener('mousedown', () => { c.style.width = c.style.height = '34px'; setTimeout(() => { c.style.width = c.style.height = '22px'; }, 180); }, true);
});
"""


class Hand:
    """Moves the pointer where a person would, slowly enough to follow."""

    def __init__(self, page: Page):
        self.page = page

    def go(self, what, wait=350):
        loc = self.page.locator(what).first if isinstance(what, str) else what
        loc.scroll_into_view_if_needed()
        b = loc.bounding_box()
        assert b, what
        self.page.mouse.move(b["x"] + min(b["width"] / 2, 120), b["y"] + b["height"] / 2, steps=14)
        self.page.wait_for_timeout(wait)
        return loc

    def click(self, what, wait=700):
        self.go(what)
        self.page.mouse.down()
        self.page.mouse.up()
        self.page.wait_for_timeout(wait)

    def type(self, what, text, wait=600):
        self.click(what, 150)
        self.page.keyboard.press("ControlOrMeta+a")
        self.page.keyboard.type(text, delay=70)
        self.page.wait_for_timeout(wait)

    def scroll(self, dy, n=8):
        for _ in range(n):
            self.page.mouse.wheel(0, dy / n)
            self.page.wait_for_timeout(40)
        self.page.wait_for_timeout(700)


def run(p: Page, h: Hand, base: str):
    ready(p, f"{base}/#/new/world", "text=World parameters")
    yield
    h.click("button.pick-main:has-text('MyAgent')")
    h.type("label:has-text('Steps') input", "20")
    h.click(".params > button")
    h.type("input[aria-label='Search: World parameters']", "shortfall")
    h.type("#param-generate-shortfall_penalty", "0.2..0.5")
    h.click("button:has-text('Create world')", 1500)
    h.click("button:has-text('Play')", 14000)


def world(p: Page, h: Hand, base: str):
    r = p.request.post(f"{base}/api/live", data=dict(world="oneshot", agents=["myagent.myagent.MyAgent", "GreedyOneShotAgent", "RandDistOneShotAgent"], n_steps=20, seed=3, extra=dict(n_agents_per_process=5))).json()
    p.request.post(f"{base}/api/live/{r['id']}/step", data=dict(n=20))
    ready(p, f"{base}/#/live?id={r['id']}", "g[role=button]")
    yield
    for _ in range(4):
        h.click("button[aria-label='Previous step']", 450)
    h.click(p.locator("g[role=button] circle").nth(2), 1300)
    h.click("button:has-text('View…')", 1200)
    h.click("button:has-text('View…')", 500)
    h.click(p.locator("button.linkish:has-text('sell to'), button.linkish:has-text('buy from')").first, 1800)
    if p.locator("button.toggle:has-text('Utility')").count():
        h.click("button.toggle:has-text('Utility')", 300)
        p.wait_for_selector("text=Computing utilities", state="detached", timeout=60000)
        p.wait_for_timeout(1500)


def tournament(p: Page, h: Hand, base: str):
    ready(p, f"{base}/#/new/tournament", "text=Tournament parameters")
    yield
    h.click("button.pick-main:has-text('MyAgent')")
    h.type("label:has-text('Configurations') input", "2")
    h.type("label:has-text('Steps') input", "12")
    h.click("button:has-text('Start tournament')", 500)
    p.wait_for_selector("text=Leaderboard", timeout=120000)
    h.go("h1", 3000)
    p.wait_for_selector("text=Finished", timeout=120000)
    p.wait_for_timeout(1500)
    h.scroll(420)
    p.wait_for_timeout(1800)


def experiment(p: Page, h: Hand, base: str):
    ready(p, f"{base}/#/new/experiment", "text=World parameters")
    yield
    h.type("label:has-text('Agent: a built-in name') input", "myagent.myagent.MyAgent")
    h.click("button.toggle:has-text('Custom placement')")
    h.click("button:has-text('slot 2')")
    h.type("input[placeholder='exogenous_supply_predictability']", "shortfall_penalty")
    h.type("input[placeholder='0.5, 0.7, 0.9']", "0.2, 0.6, 1.0")
    h.type("label:has-text('Seeds') input", "3")
    h.type("label:has-text('Steps') input", "12")
    h.click("button[type=submit]", 500)
    p.wait_for_selector("text=Does the tested agent", timeout=120000)
    h.go("h1", 1500)
    p.wait_for_selector("text=Finished", timeout=180000)
    p.wait_for_timeout(3500)


def ready(p: Page, url: str, selector: str):
    p.goto(url)
    p.wait_for_selector(selector, timeout=120000)
    p.wait_for_timeout(1500)


def main(base: str, names: list[str]):
    scenes = dict(run=run, world=world, tournament=tournament, experiment=experiment)
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        for name in names or scenes:
            tmp = Path(tempfile.mkdtemp())
            size = dict(width=1200, height=760)
            ctx = browser.new_context(viewport=size, record_video_dir=str(tmp), record_video_size=size)
            ctx.add_init_script(CURSOR)
            page, t0 = ctx.new_page(), time.time()
            steps = scenes[name](page, Hand(page), base)
            next(steps)
            skip = time.time() - t0 - 0.8  # leave out the loading
            for _ in steps:
                pass
            ctx.close()
            video = next(tmp.glob("*.webm"))
            # keep each GIF well under 1 MB: GitHub shows nothing at all until a GIF has arrived completely
            # mpdecimate drops frames where nothing moves, so waits play three times faster; the end stays for 3 s
            vf = "mpdecimate=max=2,setpts=N/(10*TB),fps=4,tpad=stop_mode=clone:stop_duration=3,scale=760:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=32:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle"
            vf = "fps=10," + vf
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{skip:.2f}", "-i", str(video), "-filter_complex", vf, str(OUT / f"{name}.gif")], check=True)
            print(name, round((OUT / f"{name}.gif").stat().st_size / 1e6, 2), "MB")
            shutil.rmtree(tmp, ignore_errors=True)
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2:])
