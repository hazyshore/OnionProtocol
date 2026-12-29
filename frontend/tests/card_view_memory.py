"""Card browser startup query and folder tree in an isolated WebView-like profile."""
import json
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    context = browser.new_context(viewport={"width": 1380, "height": 880})
    context.set_default_timeout(4000)
    errors = []
    context.on("page", lambda page: page.on("pageerror", lambda error: errors.append(str(error))))
    context.add_init_script("""
    const mode=location.search.slice(1);
    const roots=mode==="single"?[]:mode==="removed"?["D:/other"]:["D:/other","E:/cards"];
    const root=roots[0]||"E:/cards";
    let running=mode==="scanning",revision=1;
    window.queries=[];
    window.finishScan=()=>{running=false;revision++};
    window.go={desktop:{App:{
      Status:async()=>({revision,root,roots,running}),
      CardBrowserTags:async()=>({counts:{"精选":1},favorites:["精选"]}),
      CardBrowserList:async(search,filter,sort,folder,recursive)=>{
        queries.push({search,filter,sort,folder,recursive});
        const folders=(roots.length?roots:[root]).flatMap(root=>{
          const paths=[".",...Array.from({length:24},(_,i)=>"dir"+i),"KK"];
          if(!running && (mode!=="deleted" || root==="D:/other"))paths.push("KK/角色");
          return paths.map(path=>({path,root,count:0}));
        });
        return {revision,cards:[],total:0,page:1,pages:1,counts:{all:0},folders};
      }
    }}};
    if(mode==="child"){
      window.runtime={OnFileDrop(){},EventsOn(){},WindowIsMaximised:async()=>false};
      window.onionCardWindow={
        Initial:async()=>JSON.stringify({folder:"D:/other|.",filter:"scene"}),
        Ready:async()=>{}
      };
    }
    """)
    page = context.new_page()
    loc = page.locator
    page.goto(url, wait_until="networkidle")
    child = "E:/cards|KK/角色"
    row = lambda key: loc(f'#rb-folders [data-folder-id="{key}"]')
    loc("#rb-kinds [data-filter=character]").click()
    loc("#rb-gender-filter").click()
    loc("#rb-gender-menu [data-gender=female]").click()
    loc("#rb-rating-filter").click()
    loc("#rb-rating-menu [data-rating='4+']").click()
    loc('#rt-choices [data-tag-drop="精选"] .rt-name').first.click()
    loc("#sort").click()
    loc("#rb-sort-menu [data-rb-sort=modified]").click()
    loc("#rb-recursive").click()
    row("E:/cards|KK").locator(".rb-folder-arrow").click()
    row(child).locator(".rb-tree-row").click()
    expect(loc("#rb-kinds [data-filter=character]")).to_have_attribute("aria-pressed", "true")
    loc("#search").fill("temporary")
    page.keyboard.press("Control+t")
    expect(loc("#rb-rating-label")).to_have_text("评分")
    page.keyboard.press("Control+w")
    expect(loc("#rb-rating-label")).to_have_text("4+")
    loc('#module-navigation [data-module="model"]').click()
    loc('#module-navigation [data-module="cards"]').click()
    expect(row(child).locator(".rb-tree-row.active")).to_be_visible()
    page.close()

    # A new main window must issue the scoped query first, including when
    # no cards match. No need to build an unfiltered catalog strip first.
    page = context.new_page()
    loc = page.locator
    page.goto(url, wait_until="networkidle")
    query = page.evaluate("queries[0]")
    assert query["folder"] == child and query["recursive"] and not query["search"], query
    assert query["sort"] == "modified"
    rule = json.loads(query["filter"].removeprefix("tags:"))
    assert (rule["base"], rule["gender"], rule["rating"]) == ("character", "female", "4+")
    assert rule["include"] == ["精选"]
    expect(row(child).locator(".rb-tree-row.active")).to_be_in_viewport()
    expect(loc("#rb-gender-filter")).to_have_text("女性")
    expect(loc("#rb-rating-label")).to_have_text("4+")
    expect(loc("#rb-recursive")).to_have_attribute("aria-pressed", "true")
    expect(loc("#sort")).to_have_attribute("data-descending", "true")
    other = context.new_page()
    other.goto(url+"?child", wait_until="networkidle")
    assert other.evaluate("queries[0].folder") == "D:/other|."
    other.locator("#rb-kinds [data-filter=coordinate]").click()
    other.close()
    page.reload(wait_until="networkidle")
    assert page.evaluate("queries[0]") == query
    loc("#sort").click()
    loc("#rb-sort-menu [data-rb-sort=modified]").click()
    page.goto(url+"?single", wait_until="networkidle")
    assert page.evaluate("queries[0].sort") == "modified-asc"
    expect(row("KK/角色").locator(".rb-tree-row.active")).to_be_in_viewport()
    page.goto(url+"?scanning", wait_until="networkidle")
    assert page.evaluate("queries.every(q=>q.folder===queries[0].folder) && queries[0].folder") == child
    page.evaluate("finishScan()")
    expect(row(child).locator(".rb-tree-row.active")).to_be_in_viewport()
    page.goto(url+"?deleted", wait_until="networkidle")
    assert page.evaluate("queries.at(-1).folder") == ""
    expect(loc("#rb-rating-label")).to_have_text("4+")
    row("E:/cards|.").locator(".rb-tree-row").click()
    page.goto(url+"?removed", wait_until="networkidle")
    assert page.evaluate("queries[0].folder") == ""
    page.evaluate("localStorage.setItem('onion.cards.lastView.v1','{bad')")
    page.reload(wait_until="networkidle")
    assert page.evaluate("queries[0].filter") == "all"
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Card view memory checks passed")
        finally:
            browser.close()
            server.shutdown()
