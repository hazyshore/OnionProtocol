"""Exercise first load, all six locales and live changes without a real profile."""
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Assets(SimpleHTTPRequestHandler):
    # Windows MIME associations may map .js to text/plain, blocking ES modules.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *args):
        pass


def check_layout(page, lang):
    """Check translated controls at desktop and minimum window widths."""
    for width in (1380, 700):
        page.set_viewport_size({"width": width, "height": 880 if width > 700 else 650})
        page.evaluate("""() => document.getAnimations().forEach(a => {
          if (a instanceof CSSTransition) a.finish();
        })""")
        for module in ("cards", "launcher", "model", "editor", "share", "repository", "completion",
                       "upgrade", "plugins", "scenes", "unpack", "logs", "about", "settings"):
            page.locator(f'[data-module="{module}"]').evaluate("el => el.click()")
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => resolve(true)))")
            errors = page.evaluate(r"""() => {
              const errors = [];
              const lang = document.documentElement.lang;
              const foreign = ["en-US", "ko-KR", "ru-RU"].includes(lang);
              const han = /[\u3400-\u9fff]/u;
              const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== "hidden";
              for (const el of document.querySelectorAll(
                "#page-title,#page-subtitle,.module-link,#plugin-path,#rb-import,.rb-tab [role=tab] span,.sk-key"
              )) {
                if (!visible(el) || el.scrollWidth <= el.clientWidth + 2) continue;
                if (el.matches(".module-link") && el.closest(".navigation-collapsed")) continue;
                errors.push([el.id || el.className, "clipped", el.textContent]);
              }
              if (foreign) {
                for (const el of document.querySelectorAll("[aria-label],[title],[placeholder]")) {
                  if (!visible(el) || el.closest("[data-onion-literal],.settings-path-link")) continue;
                  for (const attr of ["title","aria-label","placeholder"]) {
                    const value = el.getAttribute(attr);
                    if (value && han.test(value) && !value.includes("朦胧の彼岸"))
                      errors.push([el.id, attr, value]);
                  }
                }
                for (const line of document.body.innerText.split("\n")) {
                  if (han.test(line) && !["保存","D:/游戏","简体中文","繁體中文","日本語","朦胧の彼岸"].includes(line.trim()))
                    errors.push(["text",line]);
                }
              }
              return errors;
            }""")
            assert not errors, (lang, width, module, errors[:5])
    page.set_viewport_size({"width": 1380, "height": 880})


def check_effects(page):
    """Mount the preview panels without a game and switch locale mid-edit."""
    page.locator('[data-module="model"]').evaluate("el=>el.click()")
    page.evaluate("""async()=>{
      const get=k=>document.getElementById("model-"+k);
      const oldFetch=window.fetch;
      window.fetch=(url,...args)=>String(url).startsWith('/model/data?asset=filters') ?
        Promise.resolve(String(url).includes('&studio') ? new Response(null,{status:404}) :
          Response.json([{name:'保存',guid:'123',asset:'custom',bundle:'custom.unity3d'}])) :oldFetch(url,...args);
      for(const id of ['utilities','effects'])get(id).hidden=false;
      get('effects').open=true;
      get('empty').hidden=true;
      const {filterPanel}=await import('./model-filters.js');
      const {particlePanel}=await import('./model-particles.js');
      const {photoPanel}=await import('./model-photo.js');
      const {softGlowPanel,advancedLightingPanel}=await import('./model-lighting.js');
      const refresh=()=>{};
      const filters=filterPanel(get,refresh),particles=particlePanel(get,refresh),
        soft=softGlowPanel(get,refresh),advanced=advancedLightingPanel(get,refresh);
      const photo=photoPanel(get,refresh,{particles,filters,soft,advanced});
      filters.load({game:'kk',id:'mock'},false);
      filters.supported(true);particles.attach(true);soft.attach(true);photo.attach(true);
      await filters.scan();
      get('filter-styles').firstElementChild.click();
      get('particles-styles').children[3].click();
      get('particles-more').open=true;
      get('particles-name').value='保存';
      get('particles-save').click();
      get('photo-name').value='夏日';
      get('photo-stars').value='37';
      get('fps-limit').value='90';
      get('fps-background').checked=true;
      get('soft-styles').children[1].click();
      window.fetch=oldFetch;
    }""")
    for lang in ['en-US','ru-RU','ja-JP','ko-KR','zh-TW','zh-CN','en-US']:
        ui=json.loads((ROOT/'locales'/lang/'model.json').read_text('utf8'))
        page.evaluate("lang=>window.onionI18n.activate(lang)",lang)
        for width in [1380,700]:
            page.set_viewport_size({"width":width,"height":880 if width>700 else 650})
            for panel in ['picture','soft','filters','atmosphere','lens','light','actor','presets']:
                result=page.evaluate(r"""async k=>{
                  const get=k=>document.getElementById("model-"+k);
                  const nested=!['picture','soft','filters'].includes(k);
                  const root=get('effects');
                  root.querySelector('[aria-controls="model-'+(nested?'particles':k)+'"]').click();
                  if(nested)get('photo-nav').querySelector('[data-fx="'+k+'"]').click();
                  await new Promise(r=>requestAnimationFrame(()=>r(true)));
                  const visible=[...root.querySelectorAll('.model-effects-panel *')].filter(n=>n.clientWidth&&n.getClientRects().length);
                  const clipped=visible.filter(n=>n.scrollWidth>n.clientWidth+3&&!n.matches("select,option,input,optgroup")).map(n=>[n.id||n.tagName,n.textContent.trim().slice(0,25),n.clientWidth,n.scrollWidth]);
                  const unbound=visible.flatMap(n=>[...n.childNodes].filter(c=>c.nodeType===3).map(c=>c.textContent.trim()).concat([n.title,n.placeholder,n.getAttribute("aria-label")])).filter(t=>t&&(/[\u3400-\u9fff]/u.test(t)||t.includes("model.fx."))&&t!=="保存");
                  return {width:get('effects').querySelector('.model-effects-panel').clientWidth,clipped,unbound,
                    opt:get('filter-a').querySelector('optgroup').label,
                    mod:get('filter-a').querySelector('option[value^="mod:"]').textContent,
                    saved:get('particles-saved').selectedOptions[0].textContent,
                    state:[get('filter-a').value,get('particles-name').value,get('photo-name').value,get('photo-stars').value,
                      get('fps-limit').value,get('fps-background').checked],
                    labels:['filter-count','filter-status','soft-note','particles-freeze','photo-compare'].map(id=>get(id).textContent)};
                }""",panel)
                assert result["width"] and not result["clipped"], (lang,width,panel,result["clipped"])
                if lang in {"en-US","ru-RU","ko-KR"}:
                    assert not result["unbound"], (lang,panel,result["unbound"])
                assert result["mod"] == result["saved"] == "保存"
                assert result["state"] == ["style:0","保存","夏日","37","90",True]
                assert result["opt"] == ui["model.fx.builtin"]
                assert result["labels"] == [
                    ui["model.fx.count"].format(count=1),ui["model.fx.active"],
                    ui["model.fx.soft_hint"],ui["model.fx.freeze"],ui["model.fx.compare"]
                ], (lang,panel,result["labels"])


def check(browser, url):
    context = browser.new_context(viewport={"width": 1380, "height": 880})
    context.add_init_script("""
    let lang = "en-US";
    window.go = {desktop:{App:{
      SettingsActiveLanguage:async()=>lang,
      SettingsChangeLanguage:async value=>lang=value,
      ChooseGamePath:async()=>"",
      SettingsRead:async()=>({
        paths:{kk_root:"D:/游戏",kks_root:"D:/KKS",mod_repository:"D:/MOD仓库"},
        pathExists:{}, gameStatus:{kk:"KK",kks:"KKS"}, workers:[3,1,2],
        workerLimits:[8,8,4],manualTools:{},detectedTools:{},language:lang}),
      GameMenu:async()=>({root:"D:/游戏",settings:{width:1440,height:900,quality:1,display:0,fullScreen:false},
        targets:{main:"KK.exe",studio:"Studio.exe"}}),
      GameShortcuts:async()=>({rows:[],inventory:true})
    }}};
    """)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    expect(loc("html")).to_have_attribute("lang", "en-US")
    loc('[data-module="launcher"]').click()
    expect(loc("#gl-monitor option").first).to_have_text("Monitor 1")
    loc("#gl-width").fill("1500")
    expect(loc("#gl-save")).to_be_enabled()
    loc('[data-module="settings"]').click()
    expect(loc("#upgrade-kk-root")).to_have_value("D:/游戏")
    page.evaluate("""() => {
      const node = document.createElement("span");
      node.id = "literal-name";
      node.dataset.onionLiteral = "";
      node.textContent = "保存";
      document.body.append(node);
      document.getElementById("editor-firstname").value = "游戏启动台";
    }""")
    checked = set()
    for lang in ["en-US", "ja-JP", "ko-KR", "ru-RU", "zh-TW", "zh-CN", "en-US"]:
        folder = ROOT / "locales" / lang
        ui = {}
        for name in ["shell", "settings", "launcher", "editor", "model"]:
            ui.update(json.loads((folder / (name + ".json")).read_text(encoding="utf-8")))
        loc("#settings-language").select_option(lang)
        expect(loc("html")).to_have_attribute("lang", lang)
        for module in ["launcher", "model"]:
            button = loc(f'[data-module="{module}"]')
            title = ui[f"page.{module}.title"]
            expect(button).to_have_text(title)
            expect(button).to_have_attribute("aria-label", title)
            expect(button).to_have_attribute("title", title)
        expect(loc("#page-title")).to_have_text(ui["page.settings.title"])
        expect(loc("#page-subtitle")).to_have_text(ui["page.settings.subtitle"])
        expect(loc("#model-heading")).to_have_text(ui["model.heading"])
        expect(loc("#gl-home")).to_have_text(ui["launcher.gl_home"])
        expect(loc("#gl-monitor option").first).to_have_text(ui["launcher.monitor"].format(number=1))
        expect(loc('[data-i18n="settings.section.card_paths_hint"]')).to_have_text(ui["settings.section.card_paths_hint"])
        for game in ["kk", "kks"]:
            exe = loc(f'[data-game-root="{game}"] [data-path-action="exe"]')
            expect(exe).to_have_text(ui["settings.path.exe"])
            expect(exe).to_have_attribute("aria-label", ui["settings.path.exe_label"].format(game=game.upper()))
        expect(loc("#editor-firstname")).to_have_value("游戏启动台")
        expect(loc("#literal-name")).to_have_text("保存")
        expect(loc("#gl-width")).to_have_value("1500")
        expect(loc("#gl-save")).to_be_enabled()
        expect(loc("#settings-source-mod_repository")).to_have_value("D:/MOD仓库")
        expect(loc('[data-editor-options="personality"] option[value="0"]').first).to_have_text(
            ui["editor.options.personality.0"])
        assert page.evaluate("""() => [...document.querySelectorAll(".module-link")].every(
          el => el.clientWidth >= el.scrollWidth - 1)"""), lang
        if lang not in checked:
            expect(loc("#archive-unpack-passwords")).to_have_attribute(
                "placeholder", json.loads((folder / "unpack.json").read_text(encoding="utf-8"))["unpack.archive_unpack_passwords.placeholder"])
            expect(loc("#settings-cloud-visibility")).to_have_attribute("title", ui["settings.cloud.show_key"])
            assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--cards-css_keep')") != ""
            check_layout(page, lang)
            checked.add(lang)
    assert page.evaluate("""() => window.onionI18n.t("launcher.start", {file:"保存 {file} $&"})""") == "Started 保存 {file} $&"
    check_effects(page)
    assert not errors, errors
    # Simulate one damaged locale module and verify per-module fallback.
    fallback = context.new_page()
    fallback.on("pageerror", lambda error: errors.append(str(error)))
    fallback.route("**/locales/ko-KR/model.json", lambda route: route.fulfill(status=404))
    fallback.goto(url, wait_until="networkidle")
    fallback.evaluate("window.onionI18n.activate('ko-KR')")
    expect(fallback.locator("#model-heading")).to_have_text(ui["model.heading"])
    expect(fallback.locator('[data-module="model"]')).to_have_text("캐릭터 미리보기")
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Localization checks passed")
        finally:
            browser.close()
            server.shutdown()
