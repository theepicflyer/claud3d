"""Drive the review app in headless Chromium, for checking UI changes and taking screenshots.

    uv run --with playwright python tests/review_ui.py URL STEPS.py OUTDIR [--dark] [--size 1440x900]

Serve the project on a spare port first: `uv run cad review <name> --no-open --keep --port 8799`.
STEPS.py is the body of an async function with `page`, `shot(name, **screenshot_kwargs)` and `log` in scope;
`window.reviewDebug` exposes the app's state, camera and view functions to `page.evaluate`.
Console errors and page errors are printed at the end. Uses `chromium` from PATH when there is one,
otherwise Playwright's own browser (`uv run --with playwright playwright install chromium`).
"""

import argparse
import asyncio
import json
import shutil
import urllib.parse

from playwright.async_api import async_playwright


async def main(a: argparse.Namespace) -> None:
    w, h = (int(v) for v in a.size.split("x"))
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=shutil.which("chromium"),
                                          args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        ctx = await browser.new_context(viewport={"width": w, "height": h}, color_scheme="dark" if a.dark else "light")
        prefs = {"helpSeen": True, "sections": {"parts": True, "report": True, "features": False}}
        await ctx.add_cookies([{"name": "cad-review", "value": urllib.parse.quote(json.dumps(prefs)),
                                "domain": urllib.parse.urlparse(a.url).hostname, "path": "/"}])
        page = await ctx.new_page()
        errors = []
        page.on("console", lambda m: errors.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"page error: {e}"))
        await page.goto(a.url)
        await page.wait_for_function("() => window.reviewDebug?.state.builtAt")
        await page.wait_for_timeout(1000)

        async def shot(name, **kw):
            await page.screenshot(path=f"{a.outdir}/{name}.png", **kw)

        body = "\n".join("    " + line for line in open(a.steps).read().splitlines()) or "    pass"
        ns = {"page": page, "shot": shot, "log": print, "asyncio": asyncio}
        exec(f"async def steps():\n{body}", ns)
        await ns["steps"]()
        print("\n".join(errors) or "no console errors")
        await browser.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url")
    ap.add_argument("steps")
    ap.add_argument("outdir")
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--size", default="1440x900")
    asyncio.run(main(ap.parse_args()))
