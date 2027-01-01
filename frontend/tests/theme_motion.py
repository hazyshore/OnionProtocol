"""Theme transitions, interruption and fallback, even with OS motion reduction."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880}, reduced_motion="reduce")
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc("[data-module=settings]").click()
    loc("#repository-settings").evaluate("e=>e.scrollTop=e.scrollHeight")
    page.evaluate("""() => {
      window.changes = [];
      window.effects = [];
      document.addEventListener('animationstart', e=>effects.push(e.animationName));
      const start = document.startViewTransition.bind(document);
      document.startViewTransition = fn => {
        const root = document.documentElement;
        const t = start(fn);
        t.ready.then(()=>{
          const transition = getComputedStyle(root,'::view-transition-new(root)');
          changes.push([root.dataset.themeMotion, transition.animationName,
              transition.animationDuration, transition.clipPath, getComputedStyle(root,'::view-transition-old(root)').clipPath]);
        },()=>{});
        return t;
      };
    }""")
    def wait_until(expression):
        page.evaluate("""async () => {
          const deadline = performance.now()+4000;
          while (!(%s)) {
            if (performance.now() > deadline) throw Error("motion timeout");
            await new Promise(requestAnimationFrame);
          }
        }""" % expression)

    glass = loc('#settings-themes [value="glass-dark"] + .theme-mini')
    glass.hover()
    wait_until("effects.includes('theme-shimmer')")
    page.mouse.move(30, 30)
    assert glass.evaluate("el=>getComputedStyle(el,'::before').animationName") == "none"

    def finished():
        wait_until("!document.documentElement.dataset.themeMotion")

    card = loc('#settings-themes [value="dark"] + .theme-mini')
    card.hover()
    expect(card).to_have_css("translate", "0px -3px")
    card.click()
    wait_until("changes.length===1")
    assert page.evaluate("changes[0]") == ["palette", "theme-crossfade", "0.25s", "none", "none"]
    finished()
    glass.click()
    wait_until("changes.length===2")
    assert page.evaluate("changes[1].slice(0,3)") == ["material", "theme-crossfade", "0.28s"]
    finished()
    loc('#settings-themes [value="glass-light"] + .theme-mini').click()
    wait_until("changes.length===3")
    assert page.evaluate("changes[2]") == ["palette", "theme-crossfade", "0.25s", "none", "none"]
    finished()
    loc('#settings-palettes [value="mint"]').check()
    wait_until("changes.length===4")
    assert page.evaluate("changes[3].slice(0,3)") == ["palette", "theme-crossfade", "0.25s"]
    assert page.evaluate("effects.includes('theme-indicator') && effects.includes('theme-tick')")
    # Interrupt a live animation; the final selection must survive reload.
    page.evaluate("""() => {
      for (const value of ['dark','glass-light','sakura','light','lavender']) {
        document.querySelector('#settings-themes [value="'+value+'"], #settings-palettes [value="'+value+'"]').click();
      }
    }""")
    expect(loc("html")).to_have_attribute("data-palette", "lavender")
    expect(loc("html")).to_have_attribute("data-appearance", "light")
    finished()
    page.reload(wait_until="networkidle")
    expect(loc("html")).to_have_attribute("data-palette", "lavender")
    assert not loc("html").get_attribute("data-theme-motion")
    loc("[data-module=settings]").click()
    page.evaluate("document.startViewTransition = undefined")
    loc('#settings-themes [value="dark"]').check()
    expect(loc("html")).to_have_attribute("data-appearance", "dark")
    wait_until("!document.documentElement.hasAttribute('data-theme-blend')")
    loc("#palette-new").click()
    loc("#pe-base").select_option("sakura")
    expect(loc("#pe-light-accent-dark")).to_have_value("#B52D60")
    loc("#pe-light-accent-dark").fill("#126b9e")
    assert loc("#pe-basic input[type=color]").first.evaluate("e=>getComputedStyle(e).backgroundColor") == "rgb(18, 107, 158)"
    loc("#pe-cancel").click()
    expect(loc("#palette-editor")).to_be_hidden()
    expect(loc("html")).to_have_attribute("data-palette", "lavender")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Theme motion checks passed")
        finally:
            browser.close()
            server.shutdown()
