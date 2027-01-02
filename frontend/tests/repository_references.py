"""Mod detail reverse lookup, pagination and thumbnail lifetime."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1240, "height": 800}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(r"""
    window.mode="many";
    window.loads=[];
    window.release=[];
    const row={id:"one",guid:"mod.one",name:"测试 Mod",source:"KK Mods",enabled:true,sourceKey:"kk_mods"};
    window.go={desktop:{App:{
      Status:async()=>({revision:1,root:"D:/demo",found:0}),
      CardBrowserList:async()=>({cards:[],counts:{all:0},total:0,page:1,pages:1,revision:1}),
      ModRepositoryBrowsePage:async()=>({sources:[],rows:[row],total:1,indexed:1,page:0,limit:200}),
      ModRepositoryReferencingCards:async guid=>{
        if(guid!==row.guid)throw Error("wrong GUID");
        if(mode==="empty")return [];
        if(mode==="error")throw Error("读取失败");
        if(mode==="slow")return new Promise(resolve=>window.finish=resolve);
        return Array.from({length:42},(_,i)=>({name:"卡片"+i+".png",path:"D:/cards/"+i+".png",
            kind:["character","coordinate","scene"][i%3]}));
      },
      ShareCardThumbnail:async path=>{
        loads.push(path);
        if (mode==="many")await new Promise(resolve=>release.push(resolve));
        if (path.endsWith("/41.png"))throw Error("no thumbnail");
        return "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
      }
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    page.set_default_timeout(5000)
    loc = page.locator
    loc('[data-module="repository"]').click()
    actions = loc(".mod-detail-actions")
    lookup = actions.get_by_role("button", name="反查引用卡片")
    dialog = loc("#mod-refcards")
    expect(lookup).to_be_visible()
    assert actions.evaluate("el=>new Set([...el.children].map(b=>b.offsetTop)).size===1")
    lookup.click()
    expect(dialog).to_be_visible()
    expect(dialog.locator(".mod-refcard")).to_have_count(40)
    expect(dialog).to_contain_text("42 张")
    page.wait_for_function("loads.length===3")
    page.keyboard.press("Escape")
    expect(dialog.locator(".mod-refcard")).to_have_count(0)
    page.evaluate("release.splice(0).forEach(resolve=>resolve())")
    assert len(page.evaluate("loads")) == 3
    page.evaluate("mode='ready'")
    lookup.click()
    expect(dialog.locator("img").first).to_be_visible()
    assert len(page.evaluate("loads")) < 40
    dialog.get_by_text("下一页").click()
    expect(dialog.locator(".mod-refcard")).to_have_count(2)
    expect(dialog.locator(".mod-refcard").last).to_contain_text("场景卡")
    expect(dialog.locator("img")).to_have_count(1)
    page.set_viewport_size({"width": 530, "height": 510})
    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    dialog.get_by_text("上一页").click()
    expect(dialog.locator(".mod-refcard")).to_have_count(40)
    loc("#mod-refcards-footer").get_by_text("关闭").click()
    page.evaluate("mode='slow'")
    lookup.click()
    expect(dialog).to_contain_text("正在查询")
    page.keyboard.press("Escape")
    page.evaluate("mode='empty'")
    lookup.click()
    page.evaluate("finish([{name:'stale',path:'stale'}])")
    expect(dialog).to_contain_text("已检查的卡片中未找到引用")
    expect(dialog.locator(".mod-refcard")).to_have_count(0)
    page.keyboard.press("Escape")
    page.evaluate("mode='error'")
    lookup.click()
    expect(dialog).to_contain_text("读取失败")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Mod reference dialog checks passed")
        finally:
            browser.close()
            server.shutdown()
