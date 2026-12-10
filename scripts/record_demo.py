"""Records the README demo and screenshots from a local server (python -m http.server -d site 18600)."""

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:18600/"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/media")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 1600, "height": 960}, record_video_dir="/tmp/leduc-video", record_video_size={"width": 1600, "height": 960})
        pg = await ctx.new_page()
        await pg.goto(URL)
        await pg.wait_for_timeout(3200)
        await pg.screenshot(path=OUT / "well.png")
        # change the oil price and watch the economics move
        inp = pg.locator('#calc input[data-k="oilPrice"]')
        await inp.scroll_into_view_if_needed()
        await pg.wait_for_timeout(500)
        await inp.fill("")
        await inp.type("65", delay=180)
        await pg.wait_for_timeout(1200)
        await pg.mouse.wheel(0, -2000)
        await pg.wait_for_timeout(600)
        # filter to a play and pick a well from the search
        await pg.click('#plays button:has-text("Clearwater")')
        await pg.wait_for_timeout(1200)
        await pg.click("#q")
        await pg.keyboard.type("clearwater", delay=60)
        await pg.wait_for_timeout(800)
        await pg.click("#hits button >> nth=2")
        await pg.wait_for_timeout(3000)
        await pg.screenshot(path=OUT / "clearwater.png")
        # hover the chart for a read-out
        box = await pg.locator("#chart svg").bounding_box()
        for k in range(12):
            await pg.mouse.move(box["x"] + box["width"] * (0.15 + k * 0.03), box["y"] + box["height"] * 0.5)
            await pg.wait_for_timeout(90)
        await pg.click('nav.tabs button[data-view="typecurves"]')
        await pg.wait_for_timeout(2200)
        await pg.screenshot(path=OUT / "typecurves.png")
        await pg.click('.tc-list button:has-text("Montney") >> nth=0')
        await pg.wait_for_timeout(1800)
        await pg.click('nav.tabs button[data-view="model"]')
        await pg.wait_for_timeout(2200)
        await pg.screenshot(path=OUT / "model.png")
        await pg.click('input[name=which][value="arps"]')
        await pg.wait_for_timeout(1500)
        await pg.click('input[name=which][value="ml"]')
        await pg.wait_for_timeout(1000)
        await pg.click('nav.tabs button[data-view="logs"]')
        await pg.wait_for_timeout(800)
        await pg.click("#synthetic")
        await pg.wait_for_timeout(2200)
        await pg.screenshot(path=OUT / "logs.png")
        await ctx.close()
        await b.close()


asyncio.run(main())
