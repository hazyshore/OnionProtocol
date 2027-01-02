"""First-run settings and directory selection, using a mock Wails bridge."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


BRIDGE = """
window.testSetup = {roots:[], paths:{}, exists:{}, games:{}, calls:[], reads:0};
const setup = window.testSetup;
function install(game, root) {
  setup.paths[game+"_root"]=root;
  setup.games[game]=game.toUpperCase();
  for (const [kind,dir] of Object.entries({
    mods:"mods",bepinex:"BepInEx",female:"UserData/chara/female",male:"UserData/chara/male",
    coordinate:"UserData/coordinate",scene:"UserData/Studio/scene"
  })) {
    setup.paths[game+"_"+kind]=root+"/"+dir;
    setup.exists[game+"_"+kind]=!setup.missing?.includes(kind);
  }
}
window.go={desktop:{App:{
  SettingsActiveLanguage:async()=>setup.lang || "zh-CN",
  SettingsNeedsGameSetup:async()=>{
    const needed=!setup.roots.length && !setup.paths.kk_root && !setup.paths.kks_root;
    if (setup.delay) await new Promise(resolve=>setup.finish=resolve);
    return needed;
  },
  SettingsRead:async()=>{
    setup.reads++;
    return structuredClone({paths:setup.paths,pathExists:setup.exists,gameStatus:setup.games,
      workers:[3,1,2],workerLimits:[8,8,4],manualTools:{},detectedTools:{},language:setup.lang || "zh-CN"});
  },
  SettingsSetPath:async(key,path)=>{install(key.split("_")[0],path);return path;},
  SearchGameInstalls:async()=>({matches:[{game:"kks",path:"E:/KKS",exe:"KKS.exe"}]}),
  UseGameInstall:async(game,path)=>install(game,path),
  AddCardFolders:async paths=>{
    setup.calls.push(paths);
    const old=setup.roots.length;
    setup.roots=Array.from(new Set([...setup.roots,...paths]));
    return setup.roots.length-old;
  }
}}};
"""


def check(browser, url, mode):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    initial = {
        "existing": 'install("kks","E:/KKS")',
        "library": 'setup.roots=["D:/Cards"]',
        "empty": 'setup.missing=["male","female","scene","coordinate"]',
        "finder": 'setup.missing=["male"];setup.lang="en-US"',
    }
    page.add_init_script(BRIDGE + initial.get(mode, ""))
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    nav = loc('#module-navigation [data-module="settings"]')
    hint = loc("#settings-setup-hint")
    dialog = loc("#settings-standard-dirs")
    options = dialog.locator("input[type=checkbox]")
    feedback = loc('#upgrade-game-settings ~ [data-settings-feedback]')
    assert page.evaluate("testSetup.reads") == 0
    guided = mode not in ("existing", "library")
    assert nav.evaluate("el=>el.classList.contains('need-set')") == guided
    if mode == "launcher":
        page.evaluate("""() => {
          testSetup.paths.kk_root="D:/KK";
          testSetup.games.kk="KK";
          dispatchEvent(new CustomEvent("onion:game-installed",{detail:"launcher"}));
        }""")
        expect(loc(".module-link.need-set")).to_have_count(0)
        expect(dialog).to_be_hidden()
    else:
        if mode == "select":
            page.evaluate("testSetup.delay=true")
        nav.click()
        if mode == "existing":
            expect(loc("#settings-kks-status")).to_have_attribute("data-state", "ready")
        else:
            expect(loc("#settings-search-games .game-search-match")).to_be_visible()
        if guided:
            expect(hint).to_be_visible()
        else:
            expect(hint).to_be_hidden()
        if mode == "finder":
            loc("#settings-search-games .game-search-match button").click()
        else:
            loc("#upgrade-kk-root").fill("D:/KK")
            loc("#upgrade-kk-root").press("Enter")
        game = "kks" if mode == "finder" else "kk"
        expect(loc(f"#settings-{game}-status")).to_have_attribute("data-state", "ready")
        expect(hint).to_be_hidden()
        if mode in ("existing", "library", "empty"):
            expect(dialog).to_be_hidden()
            if mode == "empty":
                expect(feedback).to_contain_text("没有可新增")
        elif mode == "finder":
            expect(options).to_have_count(3)
            expect(dialog).to_contain_text("Add game card folders")
            loc("#settings-standard-dirs-add").click()
            expect(feedback).to_contain_text("Added 3 folders")
            assert page.evaluate("testSetup.calls[0]") == [
                "E:/KKS/UserData/chara/female", "E:/KKS/UserData/coordinate", "E:/KKS/UserData/Studio/scene"]
        elif mode == "select":
            expect(options).to_have_count(4)
            page.evaluate("testSetup.finish()")
            expect(loc(".module-link.need-set")).to_have_count(0)
            for check_box in options.all():
                check_box.uncheck()
            add = loc("#settings-standard-dirs-add")
            expect(add).to_be_disabled()
            options.first.check()
            options.last.check()
            page.evaluate("testSetup.roots.push('D:/KK/UserData/chara/female')")
            add.click()
            expect(feedback).to_contain_text("已添加 1 个目录")
            assert page.evaluate("testSetup.calls") == [["D:/KK/UserData/chara/female", "D:/KK/UserData/Studio/scene"]]
        else:
            expect(dialog).to_be_visible()
            loc("#settings-standard-dirs-skip").click()
            expect(dialog).to_be_hidden()
            nav.click()
            expect(dialog).to_be_hidden()
    if mode not in ("finder", "select"):
        assert page.evaluate("testSetup.calls") == []
    assert not errors, (mode, errors)
    page.close()


if __name__ == "__main__":
    assets = partial(SimpleHTTPRequestHandler, directory=str(Path(__file__).resolve().parents[1]))
    with ThreadingHTTPServer(("127.0.0.1", 0), assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            for mode in ("select", "skip", "existing", "library", "empty", "launcher", "finder"):
                check(browser, f"http://127.0.0.1:{server.server_port}/", mode)
            print("Settings setup checks passed")
        finally:
            browser.close()
            server.shutdown()
