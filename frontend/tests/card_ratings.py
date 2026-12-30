"""Five-star controls on recycled cards and the keyboard preview."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    let revision=1;
    window.rescan=()=>++revision;
    window.scores={};
    const cards=Array.from({length:240},(_,i)=>({id:"c"+i,name:"角色 "+i,file:"demo-"+i+".png",
      kind:"character",game:"kk",width:252,height:352,bytes:1000,modified:Date.now()}));
    window.go={desktop:{App:{
      Status:async()=>({revision,root:"D:/demo",found:cards.length,running:!!window.scanning}),
      CardBrowserTags:async()=>({shortcuts:["","","","精选"],counts:{"精选":1}}),
      ChangeCardBrowserTags:async(ids,names,add)=>{
        window.lastTag=names[0];
        return {before:revision,revision:++revision,changed:1,added:add,delta:[{id:ids[0],tag:names[0]}]};
      },
      CardBrowserList:async(q,filter)=>{
        if(window.delayList){
          window.delayList=false;
          await new Promise(resolve=>window.resumeList=resolve);
        }
        const rule=filter.startsWith("tags:")?JSON.parse(filter.slice(5)):{};
        const rating=rule.rating;
        const matches=cards.filter((_,i)=>!rule.gender || ["female","male","unknown"][i%3]===rule.gender)
          .filter(({id})=>!rating || (rating.endsWith("+")?
          (scores[id]||0)>=Number(rating[0]):(scores[id]||0)===Number(rating)));
        const page={revision,cards:matches.slice(0,48).map(c=>({...c,rating:scores[c.id]})),
          counts:{all:cards.length,character:cards.length,kk:cards.length},
          folders:[{path:".",root:"D:/demo",count:cards.length,total:cards.length}],page:1,pages:Math.ceil(matches.length/48),
          total:matches.length,layout:matches.length?[matches.length,252,352]:[]};
        if(window.scanning)page.cards.find(c=>c.id==="c5").kind="pending";
        if(matches.length>48)page.strip={ids:matches.map(c=>c.id),names:matches.map(c=>c.file),
          kinds:matches.map(c=>c.kind),games:matches.map(c=>c.game),dirs:matches.map(()=>0),
          sizes:matches.map(c=>c.bytes),modified:matches.map(c=>c.modified),ratings:{...scores}};
        return page;
      },
      ResolveBrowserCards:async(rev,ids)=>{
        if(rev!==revision)return null;
        if(window.scanning)return [];
        window.resolvedAfterScan=ids;
        return cards.filter(c=>ids.includes(c.id));
      },
      SetCardBrowserRating:async(id,value)=>{
        await new Promise(resolve=>setTimeout(resolve,30));
        scores[id]=value;
        const result={before:revision,revision:++revision};
        if(window.delaySave)await new Promise(resolve=>window.resumeSave=resolve);
        return result;
      }
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc, press = page.locator, page.keyboard.press
    first = loc(".rb-entry:has([data-id=c0])")
    first.hover()
    first.locator(".rb-rating-stars button").nth(3).click()
    expect(first.locator(".filled")).to_have_count(4)
    expect(loc("#rb-focus")).to_be_hidden()
    first.locator(".rb-tile").click()
    expect(loc("#cf-rating-label")).to_have_text("4 星")
    press("5")
    press("ArrowRight")
    press("3")
    expect(loc("#cf-rating-label")).to_have_text("3 星")
    assert page.evaluate("scores") == {"c0": 5, "c1": 3}
    press("t")
    expect(loc("#rt-panel")).to_be_visible()
    press("4")
    page.wait_for_function("window.lastTag==='精选'")
    press("Escape")
    expect(loc("#cf-rating-label")).to_have_text("3 星")
    press("ArrowLeft")
    expect(loc("#cf-rating-label")).to_have_text("5 星")
    press("Escape")
    expect(loc("#rb-focus")).to_be_hidden()
    loc("#results").evaluate("node=>node.scrollTop=node.scrollHeight")
    last = loc(".rb-entry:has([data-id=c239])")
    last.hover()
    expect(last.locator(".filled")).to_have_count(0)
    last.locator(".rb-rating-stars button").nth(3).click()
    expect(last.locator(".filled")).to_have_count(4)
    loc("#rb-rating-filter").click()
    loc("#rb-rating-menu [data-rating='4+']").click()
    expect(loc(".rb-tile")).to_have_count(2)
    loc(".rb-tile").first.click()
    press("2")
    expect(loc("#cf-rating-label")).to_have_text("2 星")
    press("ArrowRight")
    expect(loc("#cf-rating-label")).to_have_text("4 星")
    press("Escape")
    expect(loc(".rb-tile")).to_have_count(1)
    loc("#rb-rating-filter").click()
    loc("#rb-rating-menu [data-rating='4']").click()
    expect(loc(".rb-tile").first).to_have_attribute("data-id", "c239")
    loc(".rb-tile").first.click()
    loc("#cf-rating-stars button").nth(3).click()
    expect(loc("#cf-rating-label")).to_have_text("未评分")
    press("Escape")
    expect(loc(".rb-tile")).to_have_count(0)
    loc("#rb-empty-action").click()
    expect(loc("#rb-rating-label")).to_have_text("评分")
    expect(loc(".rb-tile").first).to_have_attribute("data-id", "c0")
    loc("#rb-rating-filter").click()
    loc("#rb-rating-menu [data-rating='0']").click()
    expect(loc(".rb-tile").first).to_have_attribute("data-id", "c2")
    press("Control+t")
    expect(loc("#rb-rating-label")).to_have_text("评分")
    press("Control+w")
    expect(loc("#rb-rating-label")).to_have_text("未评分")
    expect(loc("#rb-feedback")).not_to_contain_text("Cannot read")
    def gender(value):
        loc("#rb-gender-filter").click()
        loc(f"#rb-gender-menu [data-gender='{value}']").click()

    gender("female")
    expect(loc(".rb-tile").first).to_have_attribute("data-id", "c3")
    gender("male")
    expect(loc(".rb-tile").first).to_have_attribute("data-id", "c4")
    gender("unknown")
    expect(loc(".rb-tile").first).to_have_attribute("data-id", "c2")
    press("Control+t")
    expect(loc("#rb-gender-filter")).to_have_text("性别")
    press("Control+w")
    expect(loc("#rb-gender-filter")).to_have_text("未识别")
    for width in (1440, 1326, 1280, 1274, 1210, 1150, 1060, 980, 800, 580):
        page.set_viewport_size({"width": width, "height": 720})
        assert loc("#rb-toolbar").evaluate("node=>node.scrollWidth<=node.clientWidth+1"), width
    gender("")
    expect(loc("#rb-rating-label")).to_have_text("未评分")
    # A list query started before preview can return after the rating
    # has already removed the current card from the backend's results.
    page.set_viewport_size({"width":1280,"height":800})
    # The navigation rail animates its width over several frames. A tile
    # selected mid-transition can be recycled before Playwright clicks it.
    page.evaluate("""async()=>{
      const frame=()=>new Promise(done=>requestAnimationFrame(done));
      await frame();
      await Promise.allSettled(document.getElementById("app-shell").getAnimations().map(a=>a.finished));
      await frame();
    }""")
    expect(loc(".rb-tile").first).to_have_attribute("data-id","c2")
    page.evaluate("window.delayList=true;rescan()")
    page.wait_for_function("()=>!!window.resumeList")
    loc('.rb-tile[data-id="c2"]').click()
    expect(loc("#cf-index")).to_have_text("1 / 238")
    press("5")
    expect(loc("#cf-rating-label")).to_have_text("5 星")
    page.evaluate("resumeList()")
    page.wait_for_timeout(300)
    expect(loc("#rb-focus")).to_be_visible()
    expect(loc("#cf-index")).to_have_text("1 / 238")
    press("ArrowRight")
    expect(loc("#cf-name")).to_have_text("角色 3")
    press("4")
    expect(loc("#cf-rating-label")).to_have_text("4 星")
    press("ArrowLeft")
    expect(loc("#cf-rating-label")).to_have_text("5 星")
    press("Escape")
    expect(loc(".rb-tile").first).to_have_attribute("data-id","c4")
    # A status poll sees the committed revision before the save reply.
    page.evaluate("window.scanning=true;window.delaySave=true;rescan()")
    expect(loc("#scan-notice")).to_be_visible()
    expect(loc('[data-id="c5"]')).to_have_attribute("data-kind","pending")
    loc('.rb-tile[data-id="c4"]').click()
    loc("#cf-rating-stars button").nth(2).click()
    page.wait_for_function("()=>!!window.resumeSave")
    page.wait_for_timeout(350)
    page.evaluate("window.scanning=false;window.delaySave=false;resumeSave();rescan()")
    expect(loc("#cf-rating-label")).to_have_text("3 星")
    expect(loc("#scan-notice")).to_be_hidden()
    expect(loc("#rb-focus")).to_be_visible()
    press("ArrowRight")
    expect(loc("#cf-name")).to_have_text("角色 5")
    assert "c5" in page.evaluate("window.resolvedAfterScan")
    press("Escape")
    expect(loc(".rb-tile").first).to_have_attribute("data-id","c5")
    gender("female")
    loc("#rb-kinds [data-filter=scene]").click()
    expect(loc("#rb-gender-filter")).to_have_text("性别")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Card ratings checks passed")
        finally:
            browser.close()
            server.shutdown()
