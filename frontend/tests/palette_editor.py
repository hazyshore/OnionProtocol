"""Exercise local palette management and the portable JSON interchange."""
import json
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check_close_layout(page, editor, escape=False):
    # Sample layout coordinates so the intentional translate animation is ignored.
    editor.evaluate("""async dialog => {
      await Promise.all(dialog.getAnimations().map(a => a.finished));
      const layout = () => [dialog.offsetHeight, dialog.querySelector('#pe-window').offsetTop,
                            dialog.querySelector('#pe-cancel').offsetTop,
                            dialog.querySelector('#pe-modes').childElementCount];
      const before = layout();
      window.paletteExit = new Promise(resolve => {
        dialog.addEventListener('close', () => {
          function sample() {
            if (!dialog.offsetHeight) return resolve(null);
            const frame = layout();
            if (frame.some((value, i) => value !== before[i])) return resolve({before, frame});
            requestAnimationFrame(sample);
          }
          sample();
        }, {once: true});
      });
    }""")
    if escape:
        page.keyboard.press("Escape")
    else:
        page.locator("#pe-cancel").click()
    expect(editor).to_be_hidden()
    jump = page.evaluate("window.paletteExit")
    assert jump is None, jump


def check(browser, url):
    page = browser.new_page(viewport={"width": 1300, "height": 830}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(4500)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    click = lambda selector: loc(selector).click()
    click("[data-module=settings]")
    click("#settings-themes [value=glass-dark]")
    click("#settings-palettes [value=lavender]")
    editor = loc("#palette-editor")
    active = loc("html")
    personal = loc("[data-custom-choice]")

    def export(selector):
        with page.expect_download() as info:
            click(selector)
        assert info.value.suggested_filename.endswith(".opalette.json")
        return json.loads(info.value.path().read_text("utf8"))

    def upload(doc):
        raw = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        loc("#palette-file").set_input_files({"name": "demo.opalette.json",
                                             "mimeType": "application/json", "buffer": raw})

    builtin = export("#palette-export")
    assert builtin["format"] == "onion-palette" and builtin["version"] == 1
    assert len(builtin["light"]) == len(builtin["dark"]) == 16
    click("#palette-new")
    expect(editor).to_be_visible()
    loc("#pe-base").select_option("mint")
    click("#pe-undo")
    expect(loc("#pe-base")).to_have_value("lavender")
    loc("#pe-light-ink").fill("#ffffff")
    expect(loc("#pe-save")).to_be_disabled()
    expect(loc("#pe-export")).to_be_disabled()
    click("#pe-revert")
    loc("#pe-name").fill("Twilight")
    loc("#pe-dark-accent-dark").fill("#c0aaff")
    click("#pe-more summary")
    expect(loc("#pe-advanced input")).to_have_count(44)
    loc("#pe-light-line").fill("123456")
    click("#pe-modes [value=glass-light]")
    expect(loc("#pe-window")).to_have_attribute("data-theme", "light")
    expect(active).to_have_attribute("data-appearance", "glass-dark")
    draft = export("#pe-export")
    assert draft["light"]["line"] == "#123456" and draft["dark"]["accent-dark"] == "#c0aaff"
    click("#pe-save")
    expect(editor).to_be_hidden()
    expect(personal).to_have_count(1)
    key = active.get_attribute("data-palette")
    assert key.startswith("custom-")
    assert export("#palette-export") == draft
    page.reload(wait_until="networkidle")
    click("[data-module=settings]")
    expect(active).to_have_attribute("data-palette", key)
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent-dark').trim()") == "#c0aaff"
    click("#palette-edit")
    loc("#pe-name").fill("Renamed")
    click("#pe-save")
    expect(personal).to_have_text("Renamed")
    expect(active).to_have_attribute("data-palette", key)
    click("#palette-new")
    expect(loc("#pe-name")).to_have_value("Renamed (2)")
    click("#pe-save")
    expect(personal).to_have_count(2)
    upload(draft)
    expect(editor).to_be_visible()
    expect(loc("#pe-name")).to_have_value("Twilight")
    click("#pe-save")
    expect(personal).to_have_count(3)
    assert export("#palette-export") == draft
    upload(draft)
    expect(loc("#pe-name")).to_have_value("Twilight (2)")
    check_close_layout(page, editor)
    expect(personal).to_have_count(3)

    for bad in [b"invalid", b"x" * 32769, dict(draft, version=3), dict(draft, css="body{}"),
                dict(draft, light=dict(draft["light"], ink="url(x)"))]:
        upload(bad)
        expect(loc("#palette-notice")).to_have_class("share-hint pe-error")
        expect(editor).to_be_hidden()
        expect(personal).to_have_count(3)
    upload(dict(draft, light=dict(draft["light"], ink="#ffffff")))
    expect(editor).to_be_visible()
    expect(loc("#pe-save")).to_be_disabled()
    click("#pe-cancel")
    click("#palette-delete")
    click("#palette-confirm button[value=cancel]")
    expect(personal).to_have_count(3)
    click("#palette-delete")
    click("#palette-confirm button[value=delete]")
    expect(personal).to_have_count(2)
    expect(active).to_have_attribute("data-palette", "glacier")
    expect(active).to_have_attribute("data-appearance", "glass-dark")
    click("#palette-reset")
    expect(active).to_have_attribute("data-appearance", "light")
    expect(personal).to_have_count(2)
    page.set_viewport_size({"width":700,"height":540})
    click("#palette-new")
    expect(loc("#pe-save")).to_be_in_viewport()
    assert loc(".pe-content").evaluate("el=>el.clientWidth >= el.scrollWidth")
    check_close_layout(page, editor, escape=True)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Palette editor checks passed")
        finally:
            browser.close()
            server.shutdown()
