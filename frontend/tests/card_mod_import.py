"""Preview-local Mod discovery, explicit review, conflict comparison and refresh."""
from http.server import ThreadingHTTPServer
from threading import Thread
from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width":1380,"height":880})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(5000)
    page.add_init_script("""
    window.calls=[];
    let ticket=0,installed=false;
    const file=(id,name,source,version="1.0")=>({id,name,source,version,author:"Sample",size:3200000,
      path:"D:/Download/mods/"+id+".zipmod",target:"D:/Game/mods/ForCharactersLoading/Sample/"+id+".zipmod"});
    const cards=["A","B"].map(id=>({id,name:"角色 "+id,file:id+".png",kind:"character",game:"kk",
      width:252,height:352,bytes:3210000,modified:Date.now()}));
    window.go={desktop:{App:{
      Status:async()=>({root:"D:/Cards",revision:1,found:2}),
      CardBrowserList:async()=>({cards,revision:1,total:2,page:1,pages:1,counts:{all:2,character:2}}),
      CardBrowserFocus:async(id)=>({game:"kk",title:"角色 "+id,indexed:true,importID:id+(++ticket),
        mods:["hair.back","winter.dress","eye.detail","face.overlay","studio.light"].map((guid,i)=>({
          guid,state:i>=3||installed||id==="B"?"installed":i===1?"repository":"missing"}))}),
      CancelCardModImport:async()=>{},
      PreviewCardModImport:async(key,paths,nearby)=>{
        calls.push(["scan",key,paths,nearby]);
        if(window.delay)await new Promise(resolve=>window.resume=resolve);
        return {id:"plan",game:"kk",destination:"D:/Game/mods",scanned:6,unrelated:1,installed:1,
          groups:[{guid:"hair.back",options:[file("hair","Back Hair","nearby")]},
          {guid:"winter.dress",options:[file("dress","Winter Dress","repository")]},
          {guid:"eye.detail",options:[file("eye1","Eye Detail","nearby"),file("eye2","Eye Detail","drop","2.0")]}]};
      },
      CompareCardModImport:async(id,left,right)=>{
        calls.push(["compare",id,left,right]);return {reason:"different_chalist",leftList:["A"],rightList:["B"]};
      },
      ApplyCardModImport:async(id,ids)=>{
        calls.push(["apply",id,ids]);installed=true;return {count:ids.length};
      },
      AddCardFolders:async()=>calls.push(["library"])
    }}};
    """)
    page.goto(url,wait_until="networkidle")
    loc,press=page.locator,page.keyboard.press
    loc(".rb-tile").first.click()
    expect(loc("#cf-supply-open")).to_have_text("一键补全 2")
    expect(loc("#cf-mod-list")).to_contain_text("附近找到")
    assert page.evaluate("calls.length")==1
    loc("#cf-supply-open").click()
    expect(loc("#cf-import-review")).to_be_visible()
    expect(loc("#cf-supply-dest")).to_contain_text("D:/Game/mods")
    expect(loc("#cf-supply-list input:checked")).to_have_count(2)
    press("Escape")
    expect(loc("#cf-import-review")).to_be_hidden()
    expect(loc("#rb-focus")).to_be_visible()
    loc(".cf-supply-match button").first.click()
    expect(loc("#cf-import-review")).to_be_visible()
    loc("#cf-supply-back").click()
    loc("#cf-supply-search").click()
    expect(loc("#cf-supply-apply")).to_be_enabled()
    loc("#cf-supply-back").click()
    page.evaluate("window.onionCardDrop(250,200,['D:/Download/mods','D:/new.zipmod'])")
    expect(loc("#cf-import-review")).to_be_visible()
    assert page.evaluate("calls.at(-1).slice(2)")==[["D:/Download/mods","D:/new.zipmod"],True]
    loc(".cf-supply-conflict button").first.click()
    expect(loc(".cf-supply-evidence")).to_contain_text("ChaList 条目有差异")
    assert not page.evaluate('calls.some(c=>c[0]==="apply"||c[0]==="library")')
    loc('input[value="eye2"]').check()
    expect(loc("#cf-supply-apply")).to_have_text("确认导入 3 个")
    for width,height in [(580,440),(930,650),(1380,880)]:
        page.set_viewport_size({"width":width,"height":height})
        expect(loc("#cf-supply-apply")).to_be_in_viewport()
        assert loc("#cf-import-review").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    loc("#cf-supply-apply").click()
    expect(loc("#cf-import-review")).to_be_hidden()
    expect(loc("#cf-supply")).to_be_hidden()
    expect(loc("#cf-mod-summary")).to_contain_text("已安装 5")
    expect(loc("#cf-index")).to_have_text("1 / 2")
    assert page.evaluate("calls.at(-1)")==["apply","plan",["hair","dress","eye2"]]
    page.reload(wait_until="networkidle")
    page.evaluate("window.delay=true")
    loc(".rb-tile").first.click()
    page.wait_for_function("()=>!!window.resume")
    press("ArrowRight")
    expect(loc("#cf-name")).to_have_text("角色 B")
    page.evaluate("window.resume()")
    expect(loc("#cf-supply")).to_be_hidden()
    expect(loc("#cf-mod-summary")).to_contain_text("已安装 5")
    assert not errors,errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1",0),Assets) as server,sync_playwright() as pw:
        Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(headless=True)
        try:
            check(browser,f"http://127.0.0.1:{server.server_port}/")
            print("Card Mod import checks passed")
        finally:
            browser.close()
            server.shutdown()
