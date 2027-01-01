"""Exercise launcher controls against an in-memory desktop bridge."""
import json

from localization import Assets, Thread, ThreadingHTTPServer, expect, sync_playwright


def check_motion(page):
    loc = page.locator
    tabs = loc("#gl-tabs")
    expect(tabs).to_have_attribute("data-slider", "")
    delays = page.evaluate("""() => {
        document.querySelector('#gl-presets').click();
        return [...document.querySelectorAll('#gl-profiles > section')].map(el =>
          el.getAnimations().find(a => a.animationName === 'gl-panel')?.effect.getTiming().delay);
    }""")
    assert len(delays) == 2 and delays[0] < delays[1]
    # Rapid selections reuse the focused control and replace the preview animation.
    assert page.evaluate("""() => {
        const buttons = document.querySelectorAll('#gl-profile-list button');
        for (const i of [1, 4, 2]) {buttons[i].focus(); buttons[i].click();}
        return document.activeElement === buttons[2] && buttons[2].ariaPressed === 'true'
          && document.querySelector('#gl-profile-detail').getAnimations().length === 1;
    }""")
    page.set_viewport_size({"width":460,"height":650})
    page.evaluate("onionI18n.activate('ru-RU')")
    for tab in ("health","home","presets","keys"):
        loc("#gl-"+tab).evaluate("b => b.click()")
    page.wait_for_function("""() => {
        const nav=document.querySelector('#gl-tabs'), b=nav.querySelector('[aria-pressed=true]');
        const slider=getComputedStyle(nav,'::before'), xy=slider.translate.split(' ').map(parseFloat);
        return b.offsetTop > nav.firstElementChild.offsetTop &&
          Math.abs(xy[0]-b.offsetLeft)<1 && Math.abs(xy[1]-b.offsetTop)<1
          && Math.abs(parseFloat(slider.width)-b.offsetWidth)<1 && Math.abs(parseFloat(slider.height)-b.offsetHeight)<1;
    }""", timeout=4000)
    loc("#gl-presets").click()
    page.emulate_media(reduced_motion="reduce")
    expect(tabs).not_to_have_attribute("data-slider", "")
    loc("#gl-profile-list button").first.click()
    loc("#gl-health").click()
    loc("#gl-issues summary").first.click()
    expect(loc("#gl-issues p").first).to_be_visible()
    assert loc("#launcher-page").evaluate("el => !el.getAnimations({subtree:true}).length")
    page.emulate_media(reduced_motion="no-preference")
    expect(tabs).to_have_attribute("data-slider", "")
    page.set_viewport_size({"width":1380,"height":880})
    page.evaluate("onionI18n.activate('zh-CN')")
    loc("#gl-home").click()


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880}, reduced_motion="no-preference")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""let display={width:1600,height:900,quality:2,display:0,fullScreen:false,revision:"draft"};
      const opts = Object.fromEntries(
        ["console","sfw","experimental","rim","autosave","post"].map((key,i) =>
        [key, {enabled:![1,2].includes(i),revision:key+"-1",depends:key==="post"}]));
      window.calls = [];
      window.go = {desktop:{App:{
        SettingsActiveLanguage:async()=>"zh-CN",
        GameMenu:async game=>({root:"D:/"+game, targets:{main:"Koikatu.exe",studio:"CharaStudio.exe",
            vr:"KoikatuVR.exe",init:"InitSetting.exe"},
          settings:display,
          options:game==="kk"?opts:{console:opts.console},
          manuals:{main:true,studio:true,vr:true,theater:game==="kks"}}),
        GameShortcuts:async()=>({inventory:true,rows:[]}),
        PluginScan:async()=>({}),
        PluginInventory:async()=>({ready:true,scanned:true,records:[]}),
        ModRepositoryBrowsePage:async q=>({page:1,pages:1,rows:[],total:0,indexed:0,sources:[],thumbnails:false}),
        GameDiagnostics:async game=>({
          folders:Object.fromEntries(["root","user","female","male","outfits","scenes","screens","mods","plugins"]
            .map(id=>[id,"D:/"+game+"/"+id])),
          executable:"Koikatu.exe",version:"5.6.2",core:true,bepinex:"5.4.23.5",display:true,
          scanned:true,sideloader:true,plugins:321,enabled:300,free:141733920768,
          issues:[{name:"Example.dll",reasons:["missing dependency"]}],
          mods:{files:15625,bytes:123456789123,duplicate:3,bad:0,updated:1700000000}}),
        GameLatestLog:async game=>({file:"D:/"+game+"/BepInEx/LogOutput.log",updated:1700000000000,
          errors:2,warnings:1,entries:[
            {source:"Example",count:2,line:"[Error : Example] Missing dependency"},
            {source:"Unity",warning:true,count:1,line:"[Warning : Unity] <button>literal</button>"}]}),
        ShareOpenFolder:async path=>window.folder=path,
        ApplyGameProfile:async(root,p,rev,confirm)=>{
          window.applied=[root,p,rev,confirm]; display=p.display;
          for (const [k,v] of Object.entries(p.options)) opts[k].enabled=v;
        },
        ExportGameProfile:async p=>{window.exported=p;return true},
        OpenGameManual:async(...args)=>calls.push(args),
        SaveGameOption:async(game,root,id,revision,enabled,confirm)=>{
          calls.push([game,root,id,revision,enabled,confirm]);
          if(id==="rim") throw Error("busy");
          opts[id].enabled=enabled;
        },
        SaveGameDisplay:async(game,d)=>calls.push([game,d.revision,d.width])
      }}}""")
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="launcher"]').click()
    expect(loc("#gl-switches button:visible")).to_have_count(6)
    expect(loc("#gl-manuals button:visible")).to_have_count(3)
    expect(loc("#gl-folders button")).to_have_count(9)
    check_motion(page)
    loc("#gl-folders button").nth(6).click()
    assert page.evaluate("window.folder") == "D:/kk/screens"
    loc("#gl-summary").click()
    expect(loc("#gl-checks")).to_contain_text("Koikatu.exe")
    expect(loc("#gl-issues")).to_contain_text("Example.dll")
    expect(loc(".gl-record")).to_have_count(2)
    expect(loc(".gl-record button")).to_have_count(0)
    loc("#gl-errors-only").check()
    expect(loc(".gl-record")).to_have_count(1)
    loc("#gl-log-folder").click()
    assert page.evaluate("window.folder") == "D:/kk/BepInEx"
    loc("#gl-presets").click()
    expect(loc("#gl-profile-list button")).to_have_count(5)
    loc("#gl-name").fill("My profile")
    loc("#gl-create-profile button").click()
    expect(loc("#gl-selected")).to_have_text("My profile")
    loc("#gl-export").click()
    assert "sfw" not in page.evaluate("window.exported.options")
    loc("#gl-copy-profile").click()
    expect(loc("#gl-selected")).to_have_text("My profile (2)")
    page.once("dialog", lambda d: d.accept())
    loc("#gl-delete-profile").click()
    loc("#gl-profile-list button").nth(3).click()
    page.once("dialog", lambda d: d.accept())
    loc("#gl-apply").click()
    expect(loc("#gl-width")).to_have_value("1280")
    assert page.evaluate("window.applied[0]") == "D:/kk"
    loc("#gl-profile-list button").last.click()
    page.once("dialog", lambda d: d.accept())
    loc("#gl-apply").click()
    expect(loc("#gl-width")).to_have_value("1600")
    imported = page.evaluate("window.exported")
    imported["name"] = "Imported"
    def load_file(data):
        loc("#gl-import-file").set_input_files({"name":"profile.json","mimeType":"application/json",
                                                "buffer":json.dumps(data).encode()})
    load_file(imported)
    expect(loc("#gl-selected")).to_have_text("Imported")
    load_file({**imported,"game":"kks"})
    expect(loc("#gl-profile-note")).to_contain_text("无效")
    load_file({**imported,"options":{"sfw":False}})
    expect(loc("#gl-profile-list button")).to_have_count(7)
    loc("#gl-home").click()
    for key in ["main", "studio", "vr"]:
        loc(f'[data-manual="{key}"]').click()
        assert page.evaluate("calls.at(-1)") == ["kk", "D:/kk", key]
    loc("#gl-resolution").select_option("1920x1080")
    loc("#gl-presets").click()
    expect(loc("#gl-apply")).to_be_disabled()
    loc("#gl-home").click()
    console = loc('[data-option="console"]')
    console.click()
    expect(console).to_have_attribute("aria-checked", "false")
    assert page.evaluate("calls.at(-1)") == ["kk","D:/kk","console","console-1",False,False]
    expect(loc("#gl-save")).to_be_enabled()
    expect(loc("#gl-width")).to_have_value("1920")
    page.once("dialog", lambda d: d.dismiss())
    loc('[data-option="experimental"]').click()
    assert page.evaluate("calls.length") == 4
    page.once("dialog", lambda d: d.accept())
    loc('[data-option="post"]').click()
    expect(loc('[data-option="post"]')).to_have_attribute("aria-checked", "false")
    assert page.evaluate("calls.at(-1)[5]") is True
    loc('[data-option="rim"]').click()
    expect(loc("#gl-message")).to_have_text("busy")
    expect(loc('[data-option="rim"]')).to_have_attribute("aria-checked", "true")
    loc("#gl-save").click()
    expect(loc("#gl-save")).to_be_disabled()
    assert page.evaluate("calls.at(-1)") == ["kk","draft",1920]
    for lang in ["zh-CN","en-US","zh-TW","ja-JP","ko-KR","ru-RU"]:
        page.evaluate("lang => onionI18n.activate(lang)", lang)
        for tab in ("health","presets","home"):
            loc("#gl-"+tab).click()
            assert page.evaluate("""() => {
              const page = document.getElementById("launcher-page");
              return !page.innerText.includes("launcher.") && page.scrollWidth <= page.clientWidth+1;
            }"""), (lang,tab)
        for width in (1380, 920, 700):
            page.set_viewport_size({"width":width,"height":880})
            assert page.evaluate("""() => [...document.querySelectorAll(
                "#gl-manuals button, #gl-switches button, #launcher-page"
            )].every(el => el.scrollWidth <= el.clientWidth+1)"""), (lang,width)
    loc("#gl-game").select_option("kks")
    expect(loc("#gl-folders button").first).to_have_attribute("title", "D:/kks/root")
    expect(loc("#gl-switches button:visible")).to_have_count(1)
    loc('[data-manual="theater"]').click()
    assert page.evaluate("calls.at(-1)") == ["kks","D:/kks","theater"]
    loc("#gl-presets").click()
    expect(loc("#gl-profile-list button")).to_have_count(5)
    loc("#gl-health").click()
    loc('[data-module-link="plugins"]').click()
    expect(loc("#plugin-game")).to_have_value("kks")
    loc('[data-module="launcher"]').click()
    loc('[data-module-link="repository"]').click()
    expect(loc("#mod-source")).to_have_value("kks_mods")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Launcher checks passed")
        finally:
            browser.close()
            server.shutdown()
