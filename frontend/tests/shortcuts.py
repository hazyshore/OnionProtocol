"""Run with Python + Playwright Chromium. No desktop profile or user cards required."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Assets(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/media/"):
            self.path = "/assets/onion.png"
        super().do_GET()


def check_guide_motion(page):
    loc = page.locator
    guide = loc("#sk-guide")
    page.keyboard.press("F1")
    expect(loc("#sk-search")).to_be_focused()
    # Inspect immediately after switching so timing does not depend on frames.
    delays = guide.evaluate("""g=>{
      g.querySelector('[data-sk-view=all]').click();
      return [...g.querySelectorAll('.sk-row')].flatMap(row=>
        row.getAnimations().map(a=>a.effect.getTiming().delay));
    }""")
    assert 1 < len(delays) <= 12 and delays[0] < delays[-1]
    page.set_viewport_size({"width":580,"height":440})
    for view in ["mouse", "current", "manage"]:
        loc(f"[data-sk-view={view}]").evaluate("b=>b.click()")
    page.wait_for_function("""()=>{
      const nav=document.querySelector('#sk-guide nav'), b=nav.querySelector('[aria-pressed=true]');
      const slider=getComputedStyle(nav,'::before');
      return Math.abs(parseFloat(slider.translate)-b.offsetLeft)<1 &&
             Math.abs(parseFloat(slider.width)-b.offsetWidth)<1;
    }""")
    loc("#sk-search").press_sequentially("Ctrl+Shift+T")
    expect(loc("[data-action=restoreTab]")).to_be_visible()
    page.keyboard.press("F1")
    page.keyboard.press("F1")
    expect(guide).to_be_visible()
    expect(loc("#sk-search")).to_have_value("")
    page.emulate_media(reduced_motion="reduce")
    expect(loc("#sk-guide nav")).not_to_have_attribute("data-slider","")
    loc("[data-sk-view=manage]").click()
    loc("[data-action=find]").click()
    expect(loc(".sk-listening")).to_be_visible()
    assert guide.evaluate("g=>g.getAnimations({subtree:true}).length") == 0
    page.keyboard.press("Escape")
    expect(guide).to_be_visible()
    page.keyboard.press("Escape")
    expect(guide).to_be_hidden()
    page.emulate_media(reduced_motion="no-preference")
    page.set_viewport_size({"width":1240,"height":840})


def check(browser, url):
    context = browser.new_context(viewport={"width": 1240, "height": 840})
    context.add_init_script("""
    window.go={desktop:{App:{
      Status:async()=>({revision:1,root:"D:/demo",found:2}),
      CardBrowserList:async()=>({cards:["a","b"].map(id=>({id,name:id,file:id+".png",
        kind:"character",width:128,height:128,bytes:1000,modified:Date.now()})),
        counts:{all:2},total:2,page:1,pages:1,revision:1}),
      CardWindowRoute:async()=>window.opened=true
    }}};
    """)
    errors = []
    page, other = context.new_page(), context.new_page()
    for tab in (other, page):
        tab.on("pageerror", lambda e: errors.append(str(e)))
        tab.goto(url, wait_until="networkidle")
        tab.wait_for_selector(".rb-tile")
    loc = page.locator
    press = page.keyboard.press
    check_guide_motion(page)
    loc("#rb-new-tab").hover()
    expect(loc("#sk-tip")).to_contain_text("Ctrl")
    press("F1")
    expect(loc("#sk-page")).to_have_text("卡片浏览器")
    loc("[data-sk-view=all]").click()
    loc("#sk-search").fill("Ctrl + K")
    expect(loc(".sk-row")).to_have_count(2)
    loc("[data-sk-view=mouse]").click()
    expect(loc("#sk-items")).to_contain_text("中键")
    loc("[data-sk-view=manage]").click()
    loc("[data-action=newTab]").click()
    press("Control+n")
    expect(loc("#sk-status")).to_contain_text("已用于")
    press("Control+Shift+j")
    expect(other.locator("#rb-new-tab")).to_have_attribute("aria-keyshortcuts", "Control+Shift+J")
    loc("[data-action=tag]").click()
    press("1")
    expect(loc("#sk-status")).to_contain_text("数字键")
    press("g")
    press("Escape")
    press("Control+t")
    expect(loc(".rb-tab")).to_have_count(1)
    press("Control+Shift+j")
    expect(loc(".rb-tab")).to_have_count(2)
    press("Control+w")
    expect(loc(".rb-tab")).to_have_count(1)
    loc("#search").focus()
    press("g")
    expect(loc("#search")).to_have_value("g")
    expect(loc("#rt-panel")).to_be_hidden()
    loc("#search").fill("")
    loc("#search").blur()
    press("g")
    expect(loc("#rt-panel")).to_be_visible()
    press("Escape")
    loc(".rb-tile").first.click()
    press("F1")
    expect(loc("#sk-page")).to_have_text("卡片预览")
    press("Escape")
    expect(loc("#rb-focus")).to_be_visible()
    press("ArrowRight")
    expect(loc("#cf-index")).to_contain_text("2 / 2")
    press("Escape")
    expect(loc("#rb-focus")).to_be_hidden()
    loc("[data-module=settings]").click()
    loc("#sk-hints").uncheck()
    loc("#sk-hover").uncheck()
    page.reload(wait_until="networkidle")
    expect(loc(".sk-hints")).to_be_hidden()
    expect(loc("#rb-new-tab")).to_have_attribute("aria-keyshortcuts", "Control+Shift+J")
    loc("#rb-new-tab").hover()
    page.wait_for_timeout(500)
    expect(loc("#sk-tip")).to_be_hidden()
    loc("[data-module=settings]").click()
    loc("#sk-manage").click()
    expect(loc("#sk-board")).to_be_visible()
    loc("#sk-reset").click()
    loc("#sk-reset").click()
    press("Escape")
    expect(loc("#rb-new-tab")).to_have_attribute("aria-keyshortcuts", "Control+T")
    expect(loc("#sk-hover")).not_to_be_checked()
    loc("[data-module=repository]").click()
    press("Control+k")
    expect(loc("#mod-search")).to_be_focused()
    press("F1")
    expect(loc("#sk-page")).to_have_text("Mod 仓库")
    press("Escape")
    loc("[data-module=logs]").click()
    press("Control+f")
    expect(loc("#logs-search")).to_be_focused()
    press("F1")
    expect(loc("#sk-page")).to_have_text("运行日志")
    press("Escape")
    if loc("#gl-record").count():
        page.evaluate("""() => {
          const editor=document.getElementById("gl-editor");
          editor.showModal();
          document.getElementById("gl-record").setAttribute("aria-pressed","true");
          window.dispatchEvent(new KeyboardEvent("keydown",{key:"F1",code:"F1"}));
        }""")
        expect(loc("#sk-guide")).to_be_hidden()
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Shortcut checks passed")
        finally:
            browser.close()
            server.shutdown()
