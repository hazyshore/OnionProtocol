"""Batch intake and drop routing with the local browser UI and a mock bridge."""
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser,url):
    page=browser.new_page(viewport={"width":1360,"height":840})
    page.set_default_timeout(5000)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.route("**/card-intake/**",lambda route:route.fulfill(path=Path(__file__).resolve().parents[1]/"assets"/"onion.png"))
    page.add_init_script(r"""
    const root="D:\\Cards",cards=Array.from({length:42},(_,i)=>({
      id:"c"+i,kind:"character",name:["小夏","小葵","小春","柚子"][i%4]+" "+(i+1),
      file:"character-"+i+".png",category:i%2?"KK\\角色卡\\女性":"KKS\\角色卡\\男性",
      package:"春日套装",source:"D:\\Downloads\\春日套装.7z › UserData\\chara\\character-"+i+".png",
      mods:i%2?[0,1]:[0]}));
    window.calls=[];
    window.go={desktop:{App:{
      Status:async()=>({revision:1,root,roots:[root],found:1}),
      CardBrowserList:async(q,f,s,folder,recursive)=>{
        calls.push(["list",folder,recursive]);
        return {revision:1,cards:[{id:"first",file:"first.png",name:"示例",kind:"character",width:252,height:352}],
          folders:[{path:".",root,count:1}],total:1,page:1,pages:1,counts:{all:1}};
      },
      PreviewCardIntake:async(paths,password)=>{
        calls.push(["preview",paths,password]);
        return {id:"batch",cards,ignored:2,mods:[{name:"Hair",version:"1.0"},{name:"Coat",version:"2.0"},{name:"Other"}]};
      },
      ApplyCardIntake:async(...args)=>{
        calls.push(["apply",...args]);
        return {cards:args[1].length,mods:1,skipped:0,destination:args[2]};
      },
      ChooseCardIntakeFiles:async()=>["D:\\Downloads\\pack.rar"],
      ChooseCardIntakeFolder:async()=>"E:\\Inbox",
      CancelCardIntake:async()=>calls.push(["cancel"]),
      AddCardFolders:async paths=>calls.push(["add",...paths]),
      CardBrowserFocus:async()=>({importID:"single",indexed:true,mods:[{guid:"hair",state:"missing"}]}),
      PreviewCardModImport:async(key,paths)=>{
        calls.push(["single",paths]);return {id:"one",groups:[],game:"kk",scanned:1,destination:"D:/game/mods"};
      }
    }}};
    """)
    page.goto(url,wait_until="networkidle")
    loc=page.locator
    drop=lambda files: page.evaluate("files=>window.onionCardDrop(400,300,files)",files)
    drop(["D:/Downloads/春日套装.7z","D:/Downloads/B.zip"])
    expect(loc("#rb-intake")).to_be_visible()
    expect(loc("#ri-apply")).to_have_text("确认收录 42 张")
    expect(loc("#ri-list .ri-card")).to_have_count(36)
    expect(loc("#ri-mods summary")).to_contain_text("2 个 Mod")
    assert not page.evaluate("calls.some(c=>['apply','add'].includes(c[0]))")
    loc("#ri-next").click()
    expect(loc("#ri-list .ri-card")).to_have_count(6)
    loc("#ri-all").uncheck()
    loc("#ri-prev").click()
    loc(".ri-card input").first.check()
    expect(loc("#ri-apply")).to_have_text("确认收录 1 张")
    expect(loc("#ri-mods summary")).to_contain_text("1 个 Mod")
    loc("#ri-mode").select_option("package")
    expect(loc("#ri-example")).to_contain_text("春日套装")
    loc("#ri-choose").click()
    expect(loc("#ri-example")).to_contain_text("Inbox")
    for width,height in [(580,440),(780,580),(1300,800)]:
        page.set_viewport_size({"width":width,"height":height})
        expect(loc("#ri-apply")).to_be_in_viewport()
        assert loc("#rb-intake").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    loc("#ri-filter").fill("小夏")
    expect(loc("#ri-list .ri-card")).to_have_count(11)
    loc("#ri-apply").click()
    expect(loc("#ri-apply")).to_have_text("查看收录目录")
    args=page.evaluate("calls.find(c=>c[0]==='apply')")
    assert args==["apply","batch",["c0"],"E:\\Inbox","package",True],args
    assert page.evaluate("calls.some(c=>c[0]==='add')")
    loc("#ri-close").click()
    loc("#rb-intake-open").click()
    loc("#ri-password").fill("sample")
    loc("#ri-files").click()
    expect(loc("#ri-apply")).to_be_enabled()
    assert page.evaluate("calls.filter(c=>c[0]==='preview').at(-1)[2]")=="sample"
    page.keyboard.press("Escape")
    expect(loc("#rb-intake")).to_be_hidden()
    loc(".rb-tile").first.click()
    expect(loc("#rb-focus")).to_be_visible()
    drop(["D:/mods.rar"])
    expect(loc("#cf-import-review")).to_be_visible()
    expect(loc("#rb-intake")).to_be_hidden()
    assert page.evaluate("calls.at(-1)")==["single",["D:/mods.rar"]]
    assert not errors,errors
    page.close()


if __name__=="__main__":
    with ThreadingHTTPServer(("127.0.0.1",0),Assets) as server,sync_playwright() as pw:
        Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(headless=True)
        try:
            check(browser,f"http://127.0.0.1:{server.server_port}/")
            print("Card intake checks passed")
        finally:
            browser.close()
            server.shutdown()
