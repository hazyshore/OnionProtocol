"""Exercise all palettes and materials, including native save/fallback behavior."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    modules = loc("#module-navigation [data-module]").evaluate_all("items => items.map(el => el.dataset.module)")
    assert len(modules) >= 14
    for name in ("dark", "glass-light", "glass-dark", "light"):
        loc('[data-module="settings"]').click()
        choice = loc(f'#settings-themes input[value="{name}"]')
        choice.check()
        expect(loc("html")).to_have_attribute("data-appearance", name)
        dark = name.endswith("dark")
        glass = name.startswith("glass-")
        expect(loc("html")).to_have_attribute("data-theme", "dark" if dark else "light")
        expect(loc("html")).to_have_attribute("data-material", "glass" if glass else "solid")
        accents = set()
        for palette in ("sakura", "lavender", "mint", "apricot", "graphite", "glacier"):
            loc('[data-module="settings"]').evaluate("el=>el.click()")
            loc(f'#settings-palettes input[value="{palette}"]').check()
            expect(loc("html")).to_have_attribute("data-palette", palette)
            expect(loc("html")).to_have_attribute("data-appearance", name)
            preview = loc(".theme-mini").evaluate_all("""items => items.map(el => {
              const style = getComputedStyle(el);
              return [style.getPropertyValue('--tone').trim(),
                      getComputedStyle(el.querySelector('i'), '::before').backgroundColor];
            })""")
            assert len(preview) == 4 and preview[:2] == preview[2:] and preview[0] != preview[1]
            assert all(item[1].startswith("rgb(") for item in preview)
            accents.add(tuple(item[1] for item in preview))
            for module in modules:
                loc(f'[data-module="{module}"]').evaluate("el=>el.click()")
                expect(loc("#app-shell")).to_have_attribute("data-active-module", module)
                # Standalone mode can open a native-only notice on module entry.
                page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
                state = page.evaluate("""() => {
                  const style = selector => getComputedStyle(document.querySelector(selector));
                  const css = style('.app-content > section:not([hidden])');
                  return [css.colorScheme, style('.titlebar').backgroundColor,
                          style('.app-sidebar').backgroundColor, style('.settings-field').backgroundColor,
                          style('.settings-sheet').backgroundColor, css.getPropertyValue('--accent-dark').trim()];
                }""")
                assert state[0].split()[0] == ("dark" if dark else "light"), (name, module, state)
                assert all((" / " in bg or bg.startswith("rgba(")) == glass
                           for bg in (state[1], state[2], state[4])), (name, module, state)
                assert state[3].startswith("rgb("), state
                assert state[5] == preview[int(dark)][0], (palette, name, module, state)
            if palette == "mint":
                page.reload(wait_until="networkidle")
                expect(loc("html")).to_have_attribute("data-palette", palette)
        assert len(accents) == 6
        page.reload(wait_until="networkidle")
        expect(loc("html")).to_have_attribute("data-appearance", name)
    loc('[data-module="settings"]').click()
    page.set_viewport_size({"width": 700, "height": 540})
    loc('#settings-themes input[value="light"]').focus()
    page.keyboard.press("ArrowRight")
    expect(loc("html")).to_have_attribute("data-appearance", "dark")
    assert loc("#settings-themes").evaluate("el=>el.scrollWidth <= el.clientWidth")
    loc('#settings-palettes input[value="glacier"]').focus()
    page.keyboard.press("ArrowRight")
    expect(loc("html")).to_have_attribute("data-palette", "sakura")
    assert loc("#settings-palettes").evaluate("el=>el.scrollWidth <= el.clientWidth")
    assert not errors, errors
    page.close()

    page = browser.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""window.go={desktop:{App:{SettingsSetAppearance:async (name,palette)=>{
      if(palette==="mint")throw Error("failed palette");
      if(name==="dark")throw Error("failed save");
      return name.replace("glass-","");
    }}}};""")
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="settings"]').click()
    loc('input[value="glass-dark"]').check()
    expect(loc("#settings-theme-fallback")).to_be_visible()
    loc('#settings-palettes input[value="mint"]').evaluate("el=>el.click()")
    expect(loc("#settings-theme-error")).to_be_visible()
    expect(loc('#settings-palettes input[value="glacier"]')).to_be_checked()
    page.evaluate("""()=>{
      document.querySelector('#settings-palettes input[value="sakura"]').click();
      document.querySelector('#settings-themes input[value="light"]').click();
      document.querySelector('#settings-themes input[value="glass-dark"]').click();
    }""")
    expect(loc("html")).to_have_attribute("data-palette", "sakura")
    expect(loc("#settings-theme-error")).to_be_hidden()
    expect(loc("html")).to_have_attribute("data-material", "solid")
    expect(loc("html")).to_have_attribute("data-theme", "dark")
    loc('#settings-themes input[value="dark"]').evaluate("el=>el.click()")
    expect(loc("#settings-theme-error")).to_be_visible()
    expect(loc('input[value="glass-dark"]')).to_be_checked()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Appearance checks passed")
        finally:
            browser.close()
            server.shutdown()
