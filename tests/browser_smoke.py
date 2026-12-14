"""Exercise the standalone app with synthetic data. Run from the repository root."""
import csv
import io
import json
import os
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

url = (Path(__file__).resolve().parents[1] / "OpenImageQC.html").as_uri()


def check(page):
    def ready(condition):
        for _ in range(150):
            if page.evaluate(condition):
                return
            page.wait_for_timeout(100)
        raise AssertionError(condition)

    errors, requests = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("https:", "http:")) else None)
    page.goto(url)
    ready("rows.length === 6 && !running")
    assert page.evaluate("rows.map(r=>r.issues)") == [[], [], ["small"], ["flat"], ["same"], []]
    page.click("#lang")
    assert page.locator("h1").inner_text() == "Проверка изображений"
    page.click("#next")
    assert page.inner_text("#filename") == "Evergreen.jpg"
    page.click("#larger")
    page.click("#big")
    page.click("#unzoom")
    page.keyboard.press("3")
    assert page.evaluate("rows[1].override") == "BAD"
    page.click("#settings")
    page.select_option("#mp", "0")
    page.select_option("#sim", "off")
    page.uncheck("#tone")
    page.click('button[value="save"]')
    ready("rows.every(r=>!r.issues.length)")
    assert page.evaluate("rows[1].override") == "BAD"
    page.click("#settings")
    page.select_option("#mp", "4")
    page.select_option("#sim", "exact")
    page.check("#tone")
    page.click('button[value="save"]')
    ready("options.mp === 4")
    buf = io.BytesIO()
    Image.linear_gradient("L").resize((750, 690)).save(buf, "PNG")
    files = [dict(name=name, mimeType="image/png", buffer=buf.getvalue())
             for name in ("=test.png", "copy.png")]
    files.append(dict(name="broken.png", mimeType="image/png", buffer=b"corrupt"))
    page.set_input_files("#files", files)
    ready("!demo && !running && rows.length === 3")
    assert page.evaluate("rows.map(r=>r.issues)") == [["small"], ["small", "same"], ["error"]]
    page.select_option("#decision", "GOOD")
    page.locator("#tabs button").nth(2).click()
    assert page.locator(".item").count() == 1
    for fmt in ["csv", "json"]:
        page.click("#export")
        with page.expect_download() as download:
            page.click("#" + fmt)
        content = download.value.path().read_text(encoding="utf-8-sig")
        items = list(csv.DictReader(io.StringIO(content))) if fmt == "csv" else json.loads(content)
        assert len(items) == 3 and items[0]["status"] == "GOOD"
        assert items[0]["file"] == ("'=test.png" if fmt == "csv" else "=test.png")
        assert items[2]["status"] == "ERROR"
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.body.scrollWidth <= 390")
    page.once("dialog", lambda d: d.accept())
    page.click("#reset")
    assert page.locator(".item").count() == 0
    assert not errors, errors
    assert not requests, requests


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        check(browser.new_page(locale="en-US", accept_downloads=True))
        browser.close()
        print("Browser smoke checks passed")

