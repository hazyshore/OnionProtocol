"""Exercise the preview drawers and real CSS with a lightweight renderer stub."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets, ROOT


class PreviewAssets(Assets):
    extensions_map = {**Assets.extensions_map, ".js": "text/javascript"}


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    script = (ROOT / "model.js").read_text("utf8").rsplit("})();", 1)[0] + """
      window.previewFixture=async()=>{
        const lightingUI=await import("./model-lighting.js");
        const {environment}=await import("./model-environment.js");
        card={game:"kk",id:"fixture",graphics:{shadowDepth:.29,selfShadow:true}};
        viewer={physicsRoles:new Set(["hair","clothes","chest"]),chains:23,direct:true,hasEyelids:true,
          visible(){},view(){},parts:{state(){return "true"},reset(){}},
          configure(options){
            window.frameOptions=options;
            const {timeOfDay,brightness,background}=options;
            canvas.style.background=environment(timeOfDay,brightness,background).background;
            return "srgb";
          }};
        advanced=lightingUI.advancedLightingPanel(get,applyEffects);
        advanced.attach({advancedLighting:true});
        toon=lightingUI.lightingPanel(get,applyEffects);
        graphicDefaults(card,{ramps:[{id:1,name:"a"},{id:2,name:"b"}]},false);
        skin=(await import("./model-skin.js")).skinPanel(get,applyEffects);
        skin.attach({skinFinish:true,skinScale:true},"/mock");
        get("compare").hidden=false;
        display();applyEffects();get("engine").hidden=false;
      };
    })();"""
    page.route("**/model.js", lambda route: route.fulfill(body=script, content_type="text/javascript"))
    scans = []

    def background(route):
        if "kind=bg" in route.request.url:
            return route.fulfill(path=ROOT / "assets/onion.png", content_type="image/png")
        scans.append(1)
        route.fulfill(json={"bg": ["studio.png"], "adv": []})

    page.route("**/model/data?asset=background*", background)
    loc = page.locator

    def start():
        page.goto(url, wait_until="networkidle")
        loc('[data-module="model"]').click()
        page.evaluate("previewFixture()")

    def show(name):
        loc("#model-" + name + " > summary").click()
        expect(loc(".model-effects[open]")).to_have_count(1)
        expect(loc("#model-" + name + "[open] .model-effects-panel")).to_be_visible()

    def set_value(name, value):
        loc("#model-" + name).evaluate(
            "(el,v)=>{el.value=v;el.dispatchEvent(new Event('input',{bubbles:true}))}", value)

    start()
    expect(loc("#model-utilities summary span")).to_have_text(["光影", "皮肤", "背景", "画面", "物理"])
    show("lighting")
    loc('[data-time="50"]').click()
    loc("#model-light-compare").click()
    assert page.evaluate("frameOptions.timeOfDay===0")
    loc("#model-light-compare").click()
    assert page.evaluate("frameOptions.timeOfDay===.5")
    loc('[aria-controls="model-shadow-controls"]').click()
    set_value("shadow-depth", 62)
    loc("#model-shadow-compare").click()
    assert page.evaluate("frameOptions.shadowDepth===.29")
    loc("#model-shadow-compare").click()
    assert page.evaluate("frameOptions.shadowDepth===.62")
    loc('[aria-controls="model-advanced-light"]').click()
    loc("#model-advanced-enabled").check()
    show("skin-panel")
    loc("#model-skin-style").select_option("dewy")
    show("physics-panel")
    set_value("wind", 33)
    show("background-panel")
    loc('[data-bg="gradient"]').click()
    loc("#model-bg-first-hex").fill("#8120CA")
    loc("#model-bg-second-hex").fill("66AACC")
    set_value("bg-angle", 122)
    loc("#model-bg-name").fill("紫蓝")
    loc("#model-bg-save").click()
    css = page.evaluate("frameOptions.background.css")
    assert css == "linear-gradient(122deg,#8120ca,#66aacc)", css
    show("effects")
    loc('[aria-controls="model-post"]').click()
    set_value("saturation", 135)
    loc('[aria-controls="model-picture"]').click()
    loc("#model-defaults").click()
    assert page.evaluate("frameOptions.post.saturation===1.35")
    loc('[aria-controls="model-post"]').click()
    loc("#model-post-reset").click()
    assert page.evaluate("frameOptions.post.saturation===1")
    assert page.evaluate("""frameOptions.physics && frameOptions.wind===.33 &&
        frameOptions.timeOfDay===.5 && frameOptions.shadowDepth===.62 &&
        !!frameOptions.skinFinish && !!frameOptions.advancedLighting""")
    assert page.evaluate("frameOptions.background.css") == css
    start()
    show("background-panel")
    loc("#model-bg-saved").get_by_text("紫蓝").click()
    assert page.evaluate("frameOptions.background.css") == css
    loc("#model-bg-saved button:last-child").click()
    expect(loc("#model-bg-saved")).to_be_empty()
    loc('#model-bg-swatches [aria-label="绿幕"]').click()
    assert page.evaluate("frameOptions.background.css==='#00ff00'")
    loc('[data-bg="image"]').click()
    with page.expect_file_chooser() as picker:
        loc("#model-scene-file").click()
    picker.value.set_files(ROOT / "assets/onion.png")
    expect(loc("#model-local-background")).to_be_visible()
    assert not scans
    set_value("scene-blur", 6)
    set_value("scene-light", 70)
    assert page.evaluate("document.getElementById('model-local-background').style.filter==='blur(6px) brightness(70%)'")
    loc('[data-bg="scene"]').click()
    expect(loc("#model-scenery")).to_be_visible()
    expect(loc("#model-local-background")).to_be_hidden()
    loc("#model-bg-reset").click()
    expect(loc("#model-scenery")).to_be_hidden()
    expect(loc('[data-bg="auto"]')).to_have_attribute("aria-pressed", "true")
    page.set_viewport_size({"width": 700, "height": 540})
    expect(loc("#model-utilities summary span").first).to_be_hidden()
    for drawer, tab in [("lighting", "shadow-controls"), ("effects", "post"),
                        ("skin-panel", None), ("physics-panel", None), ("background-panel", "gradient")]:
        show(drawer)
        if tab == "gradient":
            loc('[data-bg="gradient"]').click()
        elif tab:
            loc(f'[aria-controls="model-{tab}"]').click()
        panel = loc(".model-effects[open] .model-effects-panel")
        page.wait_for_timeout(280)
        assert panel.evaluate("""panel=>{
          const box=panel.querySelector('.model-effects-body'),footer=panel.querySelector('footer:not([hidden])');
          const header=box.previousElementSibling;
          const top=header.getBoundingClientRect().bottom,bottom=footer.getBoundingClientRect().top;
          box.scrollTop=box.scrollHeight;
          const bounds=box.getBoundingClientRect();
          return bounds.top>=top && bounds.bottom<=bottom && box.scrollWidth<=box.clientWidth+1 &&
            top===header.getBoundingClientRect().bottom && bottom===footer.getBoundingClientRect().top &&
            footer.getBoundingClientRect().bottom<=innerHeight && box.clientHeight>70;
        }"""), drawer
    page.keyboard.press("Escape")
    expect(loc(".model-effects[open]")).to_have_count(0)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), PreviewAssets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Preview panel checks passed")
        finally:
            browser.close()
            server.shutdown()
