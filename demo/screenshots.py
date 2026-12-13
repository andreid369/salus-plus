"""Take the README screenshots from a running demo (demo/run_demo.sh). Needs: pip install playwright && playwright install chromium"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

A = "http://127.0.0.1:9101"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots")
OUT.mkdir(parents=True, exist_ok=True)


def login(pg, shot=None):
    pg.goto(A + "/login.html")
    if shot:
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(OUT / shot))
    pg.fill("[name=email]", "demo@example.com")
    pg.fill("[name=password]", "demo-password-123")
    pg.click("form > button")
    pg.wait_for_selector("#spin")
    pg.wait_for_timeout(5000)


def card(pg, sel, name, pad=0):
    el = pg.locator(sel)
    el.scroll_into_view_if_needed()
    pg.wait_for_timeout(700)
    el.screenshot(path=str(OUT / name))


with sync_playwright() as p:
    br = p.chromium.launch()
    for theme in ("light", "dark"):
        ctx = br.new_context(viewport={"width": 760, "height": 1000}, device_scale_factor=1.5, color_scheme=theme)
        ctx.add_init_script("try{localStorage.setItem('lang','en');localStorage.setItem('theme','%s')}catch(e){}" % theme)
        pg = ctx.new_page()
        login(pg)
        if theme == "light":
            card(pg, "#now", "now.png")
            card(pg, "#schedcard", "schedule.png") if pg.locator("#schedcard").count() else None
            card(pg, "#wcard", "weather.png")
            card(pg, "#c_temp", "chart-temperature.png")
            card(pg, "#c_run", "chart-runtime.png")
            card(pg, "#c_cmp", "chart-indoor-outdoor.png")
            card(pg, "#c_dep", "chart-runtime-vs-outdoor.png")
            card(pg, "#c_cyc", "cycles.png")
            card(pg, "#gascard", "gas.png")
            card(pg, "#boilercard", "boiler.png")
        else:
            card(pg, "#now", "now-dark.png")
            card(pg, "#c_temp", "chart-temperature-dark.png")
        ctx.close()
    # phone
    ctx = br.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    ctx.add_init_script("try{localStorage.setItem('lang','en')}catch(e){}")
    pg = ctx.new_page()
    login(pg)
    pg.screenshot(path=str(OUT / "mobile-top.png"))
    pg.locator("#c_temp").scroll_into_view_if_needed(); pg.wait_for_timeout(800)
    pg.screenshot(path=str(OUT / "mobile-chart.png"))
    br.close()
print("done")
