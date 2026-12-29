"""Single-click modes, preview handoff and sidebar reflow in a temporary profile."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    let revision=1;
    const cards=Array.from({length:72},(_,i)=>({id:"id"+i,name:"角色 "+i,file:"card-"+i+".png",
      kind:"character",game:"kks",width:252,height:352,bytes:123456,modified:Date.now()}));
    window.go={desktop:{App:{
      Status:async()=>({revision,root:"D:/demo",found:cards.length}),
      CardBrowserList:async()=>({cards:cards.slice(0,48),revision,total:72,page:1,pages:2,
        counts:{all:72,character:72,kks:72},layout:[72,252,352],folders:[{root:"D:/demo",path:".",total:72,count:72}],
        strip:{ids:cards.map(c=>c.id),names:cards.map(c=>c.file),games:cards.map(c=>c.game),
          kinds:cards.map(c=>c.kind),sizes:cards.map(c=>c.bytes),modified:cards.map(c=>c.modified),
          dirs:cards.map(()=>0),ratings:{},tags:{}}}),
      CardBrowserFocus:async id=>{
        if(id==="id1")await new Promise(resolve=>setTimeout(resolve,700));
        return {indexed:true,mods:[{guid:"sample",state:id==="id1"?"missing":"installed"}]};
      },
      CancelCardBrowserFocus:async()=>{},
      SetCardBrowserRating:async(id,rating)=>{
        cards.find(c=>c.id===id).rating=rating;
        return {before:revision,revision:++revision};
      },
      ChangeCardBrowserTags:async(ids,names,add)=>({before:revision,revision:++revision,changed:1,
        added:add,delta:[{id:ids[0],tag:names[0]}]})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc, press = page.locator, page.keyboard.press
    tile = lambda n: loc(f'.rb-tile[data-id="id{n}"]')
    focus, side = loc("#rb-focus"), loc("#inspector")
    expect(side).to_be_hidden()
    tile(0).click()
    expect(focus).to_be_visible()
    press("Escape")
    expect(focus).to_be_hidden()
    loc("#rb-detail-toggle").click()
    expect(side).to_be_visible()
    tile(1).click()
    expect(loc("#detail-name")).to_have_value("角色 1")
    expect(focus).to_be_hidden()
    page.wait_for_timeout(300)
    press("ArrowRight")
    expect(loc("#detail-name")).to_have_value("角色 2")
    expect(loc("#rb-side-summary")).to_contain_text("已安装")
    page.wait_for_timeout(520)
    expect(loc("#rb-side-summary")).to_contain_text("已安装")
    press("ArrowDown")
    expect(loc("#detail-name")).not_to_have_value("角色 2")
    press("ArrowUp")
    expect(loc("#detail-name")).to_have_value("角色 2")
    press("Space")
    expect(loc("#rb-lightbox")).to_be_visible()
    expect(focus).to_be_hidden()
    press("Escape")
    expect(loc("#rb-lightbox")).to_be_hidden()
    loc("#rb-side-stars button").nth(3).click()
    expect(loc("#rb-side-stars button.filled")).to_have_count(4)
    loc("#rb-side-star").click()
    expect(loc("#rb-side-star")).to_have_attribute("aria-pressed", "true")
    loc("#rb-side-rename").click()
    expect(loc("#rb-input-dialog")).to_be_visible()
    press("Escape")
    tile(2).dblclick()
    expect(focus).to_be_visible()
    expect(loc("#cf-rating-label")).to_have_text("4 星")
    expect(loc("#cf-star")).to_have_attribute("aria-pressed","true")
    press("ArrowRight")
    press("5")
    expect(loc("#cf-rating-label")).to_have_text("5 星")
    press("Escape")
    expect(focus).to_be_hidden()
    expect(side).to_be_visible()
    expect(loc("#detail-name")).to_have_value("角色 3")
    expect(loc("#rb-side-stars button.filled")).to_have_count(5)
    tile(2).click(modifiers=["Control"])
    expect(loc("#rb-detail-title")).to_have_text("多选信息")
    expect(loc("#rb-side-rating")).to_be_hidden()
    expect(focus).to_be_hidden()
    tile(0).click()
    tile(2).click(modifiers=["Shift"])
    expect(loc("#rb-selected-count")).to_contain_text("3")
    tile(0).click()
    loc("#rb-kinds [data-filter=character]").click()
    expect(side).to_be_visible()
    tile(1).click()
    loc("#rb-side-focus").click()
    expect(focus).to_be_visible()
    press("Escape")
    expect(focus).to_be_hidden()
    loc("#results").evaluate("node=>node.scrollTop=node.scrollHeight")
    tile(70).click()
    press("ArrowRight")
    expect(loc("#detail-name")).to_have_value("card-71")
    tile(71).dblclick()
    expect(loc("#cf-index")).to_have_text("72 / 72")
    press("Escape")
    expect(focus).to_be_hidden()
    expect(tile(71)).to_be_in_viewport()
    press("Control+t")
    expect(side).to_be_hidden()
    press("Control+w")
    expect(side).to_be_visible()
    expect(loc("#detail-name")).to_have_value("card-71")
    expect(tile(71)).to_be_in_viewport()
    loc("#rb-pin").click()
    page.reload(wait_until="networkidle")
    expect(side).to_be_visible()
    expect(loc("#rb-pin")).to_have_attribute("aria-pressed","true")
    loc("#rb-pin").click()
    tile(0).click()
    expect(focus).to_be_hidden()
    for width in (1380, 1120, 920, 810, 690, 580):
        page.set_viewport_size({"width":width,"height":760})
        page.wait_for_function("""() => {
          const results=document.querySelector("#results").getBoundingClientRect();
          const inspector=document.querySelector("#inspector").getBoundingClientRect();
          const tiles=Array.from(document.querySelectorAll(".rb-tile"));
          const tree=document.getElementById("rb-sidebar").getBoundingClientRect();
          return tree.right<=results.left+1 && results.width>100 && results.right<=inspector.left+1 && inspector.right<=innerWidth+1 &&
            tiles.length && tiles.every(node=>node.getBoundingClientRect().right<=inspector.left+1);
        }""")
    loc("#close-detail").click()
    expect(side).to_be_hidden()
    tile(0).click()
    expect(focus).to_be_visible()
    page.reload(wait_until="networkidle")
    expect(side).to_be_hidden()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Card sidebar checks passed")
        finally:
            browser.close()
            server.shutdown()
