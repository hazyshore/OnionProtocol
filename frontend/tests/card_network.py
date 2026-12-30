"""Local association graph with an isolated list and mock desktop bridge."""
from http.server import ThreadingHTTPServer
from threading import Thread
from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page=browser.new_page(viewport={"width":1380,"height":880})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(4500)
    page.add_init_script("""
      const cards=Array.from({length:900},(_,i)=>({id:"c"+i,name:"角色 "+i,file:"角色 "+i+".png",
        kind:"character",width:252,height:352,bytes:80000,modified:Date.now()}));
      const mods=["com.example.hair","white.dress","eye.detail","winter.coat","lace","high.heels","headmod","face.overlay"];
      window.reads=[];
      window.go={desktop:{App:{
        Status:async()=>({root:"D:/demo",revision:1,found:900}),
        CardBrowserList:async()=>location.search?{cards:cards.slice(0,5),counts:{all:5},total:5,page:1,pages:1,revision:1}:
          ({cards:cards.slice(0,20),counts:{all:900},total:900,page:1,pages:15,revision:1,
          folders:[{path:".",name:"demo"}],layout:[0,252,352],
          strip:{ids:cards.map(c=>c.id),names:cards.map(c=>c.file),dirs:cards.map(()=>0),kinds:cards.map(c=>c.kind),
            games:cards.map(()=>"kk"),sizes:cards.map(c=>c.bytes),modified:cards.map(c=>c.modified)}}),
        CardBrowserFocus:async(id)=>({title:id,mods:mods.map((guid,i)=>({guid,state:"installed",packages:[{thumbnail:"mock-"+i}]}))}),
        CardBrowserNetworkMods:async id=>mods.map((guid,i)=>({guid,packages:[{thumbnail:"mock-new-"+i}]})),
        CardBrowserNetwork:async ids=>{
          reads.push(ids);
          if(window.hold)await new Promise(resolve=>window.resume=resolve);
          return ids.slice(0,20).map(id=>{
            const n=Number(id.slice(1));
            return {id,title:["八重沢 なとり","千夏","美咲","星野","雪乃","有栖","春野","遥香"][n%8]+" "+n,
              mods:window.empty?[]:!n?mods:n===2?["other"]:[mods[n%7],"other","set"+(n%26),"hair"+(n%49),"face"+(n%17)]};
          });
        }
      }}};
    """)
    page.route("**/mods/thumb/mock-*",lambda route:route.fulfill(
        content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="#d7ecfa"/><path d="M5 10L16 4 27 10V22L16 28 5 22Z M5 10L16 16 27 10M16 16V28" stroke="#2270a2" stroke-width="2" fill="none"/></svg>'))
    page.goto(url,wait_until="networkidle")
    loc=page.locator
    loc(".rb-tile").first.click()
    loc("#cf-network").click()
    expect(loc("#cn-progress")).to_contain_text("768 / 900")
    expect(loc("#cn-count")).to_contain_text("767 张关联卡")
    assert int(loc("#cn-count").inner_text().split(" · ")[-1].split()[0].replace(",",""))>1200
    assert loc("#rb-network").evaluate("d=>getComputedStyle(d).backgroundImage.includes('radial-gradient')")
    expect(loc("#cn-spin")).to_be_visible()
    expect(loc("#cn-mods button").last).to_contain_text("face.overlay")
    assert page.evaluate("Math.max(...reads.map(a=>a.length))")<=32
    for w,h in [(580,440),(740,530),(950,650),(1150,760),(2070,1320),(1380,880)]:
        page.set_viewport_size({"width":w,"height":h})
        page.wait_for_timeout(180)
        assert loc("#cn-nodes button").evaluate_all("""buttons=>{
          const stage=document.querySelector("#cn-stage").getBoundingClientRect();
          const rects=[...buttons,...document.querySelectorAll('#cn-icons button,.cn-node span:not([hidden])')].map(b=>b.getBoundingClientRect());
          return buttons.length>1 && buttons.length<=45 && rects.every((a,i)=>a.left>=stage.left-1 && a.top>=stage.top-1 && a.right<=stage.right+1 && a.bottom<=stage.bottom+1 &&
            rects.every((b,j)=>i===j||a.right<=b.left||a.bottom<=b.top||a.left>=b.right||a.top>=b.bottom));
        }""")
        expect(loc("#cn-preview")).to_be_in_viewport()
    def canvas():
        return loc('#cn-links').evaluate("c=>c.toDataURL().slice(-95000)")
    before=canvas()
    stage=loc("#cn-stage").bounding_box()
    x,y=stage["x"]+10,stage["y"]+140
    page.mouse.move(x,y)
    page.mouse.down()
    page.mouse.move(x+130,y+30,steps=6)
    page.mouse.up()
    page.wait_for_timeout(150)
    assert canvas()!=before
    loc("#cn-reset").click()
    root=loc(".cn-root")
    before=root.bounding_box()
    page.mouse.move(x,y)
    page.mouse.down(button="right")
    page.mouse.move(x+40,y+20)
    page.mouse.up(button="right")
    page.wait_for_timeout(80)
    assert abs(root.bounding_box()["x"]-before["x"]-40)<1
    loc("#cn-reset").click()
    loc("#cn-spin").click()
    expect(loc("#cn-spin")).to_have_attribute("aria-pressed","true")
    page.wait_for_timeout(200)
    loc("#cn-reset").click()
    expect(loc("#cn-spin")).to_have_attribute("aria-pressed","false")
    icon=loc("#cn-icons button:has(img)").first
    expect(icon).to_be_visible()
    icon=loc("#cn-icons button").nth(icon.evaluate("b=>[...b.parentElement.children].indexOf(b)"))
    guid=icon.get_attribute("data-guid")
    icon.locator("img").evaluate("img=>img.src='/no-such-thumbnail'")
    expect(icon.locator("img")).to_have_count(0)
    assert icon.evaluate("b=>getComputedStyle(b,'::after').maskImage.includes('package-closed')")
    icon.click()
    expect(loc("#cn-filter")).to_contain_text(guid)
    loc("#cn-filter").click()
    expect(loc("#cn-count")).to_contain_text("767 张关联卡")
    page.evaluate("window.hold=true")
    loc("#cn-scan").click()
    page.wait_for_function("()=>!!window.resume")
    loc("#cn-scan").click()
    page.evaluate("window.hold=false; window.resume()")
    expect(loc("#cn-scan")).to_have_text("扫描剩余")
    expect(loc("#cn-progress")).to_contain_text("788 / 900")
    loc("#cn-scan").click()
    expect(loc("#cn-progress")).to_contain_text("900 / 900")
    expect(loc("#cn-scan")).to_be_hidden()
    loc("#cn-more").click()
    expect(loc("#cn-count")).to_contain_text("899 张关联卡",timeout=12000)
    loc("#cn-mods button").last.click()
    expect(loc("#cn-count")).to_contain_text("0 张关联卡")
    expect(loc("#cn-message")).to_contain_text("没有符合条件")
    loc("#cn-filter").click()
    expect(loc("#cn-count")).to_contain_text("899 张关联卡")
    loc("#cn-nodes button:not(.cn-root)").first.click()
    expect(loc("#cn-label")).to_contain_text("共同")
    loc("#cn-center").click()
    expect(loc("#cn-origin")).to_be_visible()
    expect(loc("#cn-count")).to_contain_text("899 张关联卡")
    loc("#cn-plus").click()
    expect(loc("#cn-reset")).to_have_text("120%")
    loc("#cn-origin").click()
    expect(loc("#cn-reset")).to_have_text("100%")
    page.keyboard.press("Escape")
    expect(loc("#rb-network")).to_be_hidden()
    expect(loc("#rb-focus")).to_be_visible()
    loc("#cf-network").click()
    expect(loc("#cn-count")).to_contain_text("767 张关联卡")
    node=loc("#cn-nodes button:not(.cn-root)").first
    index=int(node.get_attribute("data-index"))
    node.click()
    loc("#cn-preview").click()
    expect(loc("#cf-name")).to_have_text("c"+str(index))
    expect(loc("#cf-index")).to_have_text(f"{index+1} / 900")
    page.keyboard.press("ArrowRight")
    expect(loc("#cf-name")).to_have_text("c"+str(index+1))
    page.reload(wait_until="networkidle")
    page.evaluate("window.hold=true")
    loc(".rb-tile").first.click()
    loc("#cf-network").click()
    page.wait_for_function("()=>!!window.resume")
    loc("#cn-back").click()
    page.evaluate("window.hold=false; window.empty=true; window.resume()")
    loc("#cf-network").click()
    expect(loc("#cn-message")).to_contain_text("没有检测到")
    assert page.evaluate("reads.length")==2
    page.goto(url+"?local",wait_until="networkidle")
    loc(".rb-tile").first.click()
    loc("#cf-network").click()
    expect(loc("#cn-progress")).to_contain_text("5 / 5")
    expect(loc("#cn-count")).to_contain_text("4 张关联卡")
    loc('.cn-node[data-index="2"]').click()
    expect(loc("#cn-role")).to_have_text("间接关联")
    expect(loc("#cn-route button")).to_have_count(3)
    expect(loc("#cn-mods")).to_contain_text("other")
    loc('.cn-node[data-index="2"]').dblclick()
    expect(loc("#cn-origin")).to_be_visible()
    loc("#cn-preview").click()
    expect(loc("#cf-index")).to_have_text("3 / 5")
    assert not errors,errors
    page.close()


if __name__=="__main__":
    with ThreadingHTTPServer(("127.0.0.1",0),Assets) as server,sync_playwright() as pw:
        Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(headless=True)
        try:
            check(browser,f"http://127.0.0.1:{server.server_port}/")
            print("Card network checks passed")
        finally:
            browser.close()
            server.shutdown()
