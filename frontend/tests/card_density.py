"""Check thumbnail sizing, row geometry, and zoom across virtual pages."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)
    page.add_init_script("""
    let revision=1;
    const total=75000, ids=Array.from({length:total},(_,i)=>"c"+i);
    const fill=v=>Array(total).fill(v);
    window.go={desktop:{App:{
      Status:async()=>({revision,root:"D:/cards",found:total}),
      SetCardBrowserRating:async()=>({before:revision,revision:++revision}),
      CardBrowserList:async(_,filter)=>{
        const scenes=filter==="scene", kind=scenes?"scene":"character";
        const width=scenes?1600:252, height=scenes?900:352;
        return {total,revision,scenes:scenes?total:0,layout:[total,width,height],
          cards:ids.slice(0,48).map(id=>({id,name:id,file:id+".png",kind,width,height,
            bytes:1024,game:"kk",modified:1})),counts:{all:total,character:total,scene:total},
          folders:[{path:".",root:"D:/cards",count:total,total}],page:1,pages:Math.ceil(total/48),
          strip:{ids,names:ids.map(id=>id+".png"),sizes:fill(1024),modified:fill(1),
            kinds:fill(kind),dirs:fill(0),games:fill("kk")}};
      }
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    slider = loc("#rb-density")
    slider.focus()

    def size():
        page.wait_for_function("""() => !document.querySelector(".rb-tile")?.getAnimations().length""")
        return page.evaluate("""() => {
          const tiles=[...document.querySelectorAll(".rb-tile-art")];
          const card=tiles[0], bounds=document.getElementById("results").getBoundingClientRect();
          const rows=document.querySelectorAll(".rb-grid-row");
          return {width:card.offsetWidth,height:card.offsetHeight,count:rows[0].children.length,
            inside:tiles.every(t=>t.getBoundingClientRect().right<=bounds.right+1),
            mounted:tiles.length,stride:rows[1].offsetTop-rows[0].offsetTop,
            extent:rows[0].offsetHeight};
        }""")

    def level(value):
        slider.evaluate("""(s,n)=>{s.value=n;s.dispatchEvent(new Event("input"))}""",value)
        page.wait_for_timeout(265)
        layout=size()
        assert layout["inside"] and layout["extent"]<layout["stride"] and layout["mounted"]<500,layout
        return layout

    default=size()
    expect(loc("#rb-thumb-smaller")).to_be_enabled()
    loc("#rb-thumb-smaller").click()
    expect(slider).to_have_value("5")
    loc("#rb-thumb-larger").click()
    expect(slider).to_have_value("6")
    small=level(0)
    expect(loc("#rb-thumb-smaller")).to_be_disabled()
    assert small["width"]<=60 and small["count"]>default["count"]*2,small
    loc(".rb-entry").first.hover()
    loc(".rb-entry").first.locator(".rb-rating-stars button").nth(3).click()
    expect(loc(".rb-entry").first.locator(".filled")).to_have_count(4)
    expect(loc("#rb-focus")).to_be_hidden()
    loc("#rb-multi").click()
    loc(".rb-tile").nth(1).click()
    expect(loc(".rb-tile").nth(1)).to_have_attribute("aria-pressed","true")
    loc("#rb-multi").click()
    widths=[small["width"]]
    for i in range(1,13):
        widths.append(level(i)["width"])
    assert all(b>a for a,b in zip(widths,widths[1:])),widths
    assert widths[-1]>=310,widths
    expect(loc("#rb-thumb-larger")).to_be_disabled()
    print("Portrait widths",widths)
    slider.dblclick()
    expect(slider).to_have_value("6")
    page.wait_for_timeout(300)
    loc("#results").evaluate("node=>node.scrollTop=node.scrollHeight*.5")
    page.wait_for_timeout(250)
    loc("#rb-detail-toggle").click()
    page.wait_for_timeout(200)
    card=loc(".rb-tile").evaluate_all("""tiles=>tiles.find(t=>{
      const y=t.getBoundingClientRect().top;return y>240&&y<570
    }).dataset.id""")
    target=loc('.rb-tile[data-id="'+card+'"]')
    target.click()
    expect(loc("#rb-focus")).to_be_hidden()
    level(0)
    expect(target).to_be_in_viewport()
    level(12)
    expect(target).to_be_in_viewport()
    loc("#results").evaluate("node=>node.scrollTop=node.scrollHeight")
    expect(loc('.rb-tile[data-id="c74999"]')).to_be_in_viewport()
    expect(loc("#rb-page-down")).to_be_disabled()
    loc("#rb-page-up").click()
    expect(loc("#rb-page-down")).to_be_enabled()
    page.wait_for_timeout(300)
    loc("#rb-locate").click()
    expect(target).to_be_in_viewport()
    page.keyboard.press("ArrowRight")
    expect(loc('.rb-tile[data-id="c'+str(int(card[1:])+1)+'"]')).to_be_in_viewport()
    loc("#rb-kinds [data-filter=scene]").click()
    small_scene=level(0)
    large_scene=level(12)
    assert small_scene["width"]*3<large_scene["width"],(small_scene,large_scene)
    level(2)
    page.reload(wait_until="networkidle")
    expect(slider).to_have_value("2")
    assert not errors,errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(headless=True)
        try:
            check(browser,f"http://127.0.0.1:{server.server_port}/")
            print("Card size checks passed")
        finally:
            browser.close()
            server.shutdown()
