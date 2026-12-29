"""The single-card preview and details panel share the same queue menu."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url, width=1280, height=800):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    window.sent=[];
    window.go={desktop:{App:{
      Status:async()=>({revision:1,root:"D:\\\\demo",found:3}),
      CardBrowserList:async()=>({cards:["character","coordinate","scene"].map((kind,i)=>({
        id:"item"+i,name:kind,file:kind+".png",kind,game:"kk",width:252,height:352,
        bytes:1000,modified:Date.now()})),counts:{all:3},total:3,page:1,pages:1,revision:1}),
      CardWindowAction:async(name,raw)=>sent.push([name,JSON.parse(raw)])
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc, press = page.locator, page.keyboard.press
    menu = loc("#rb-send-menu")
    focus = loc("#rb-focus")
    loc(".rb-tile").first.click()
    loc("#cf-send").click()
    expect(menu.locator("button:visible")).to_have_count(4)
    page.wait_for_function("""() => {
      const trigger=document.getElementById("cf-send").getBoundingClientRect();
      const menu=document.getElementById("rb-send-menu").getBoundingClientRect();
      return Math.abs(trigger.left-menu.left)<2 && Math.abs(trigger.width-menu.width)<2 &&
        (menu.top>=trigger.bottom || menu.bottom<=trigger.top) && menu.top>=0 && menu.bottom<=innerHeight;
    }""")
    press("Escape")
    expect(menu).to_be_hidden()
    expect(focus).to_be_visible()
    loc("#cf-send").click()
    press("ArrowRight")
    expect(loc("#cf-index")).to_have_text("2 / 3")
    expect(menu).to_be_hidden()
    loc("#cf-send").click()
    expect(menu.locator("button:visible")).to_have_count(3)
    expect(loc("#send-card-to-editor")).to_be_hidden()
    page.evaluate("window.onionCompletionNative={addBrowserCards:ids=>sent.push(['completion',ids])}")
    loc("#rb-send-mods").click()
    expect(focus).to_be_hidden()
    expect(loc("#completion-page")).to_be_visible()
    assert page.evaluate("sent") == [["completion", ["item1"]]]
    if width == 580:
        assert not errors, errors
        page.close()
        return
    loc('[data-module="cards"]').click()
    loc("#rb-detail-toggle").click()
    loc("#rb-send").click()
    expect(loc("#inspector #rb-send-menu")).to_be_visible()
    press("Escape")
    loc("#close-detail").click()
    # Use the auxiliary window's forwarding branch, with no real queue writes.
    page.evaluate("window.onionCardWindow={}")
    for index, button, target, filename in [
        (0, "send-card-to-editor", "editor", "character"),
        (1, "rb-send-share", "share", "coordinate"),
        (2, "send-card-to-plugins", "plugins", "scene"),
    ]:
        loc(".rb-tile").nth(index).click()
        loc("#cf-send").click()
        expect(loc("#rb-focus #rb-send-menu")).to_be_visible()
        expect(menu.locator("button:visible")).to_have_count(4 if index == 0 else 3)
        loc("#" + button).click()
        expect(focus).to_be_hidden()
        assert page.evaluate("sent.at(-1)") == [target, ["D:\\demo\\" + filename + ".png"]]
    assert page.evaluate("sent.length") == 4
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            check(browser, f"http://127.0.0.1:{server.server_port}/", 580, 440)
            print("Preview queue checks passed")
        finally:
            browser.close()
            server.shutdown()
