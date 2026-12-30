"""Exercise paste targets and asynchronous clipboard writes without touching Windows clipboard."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 820})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(4000)
    page.add_init_script("""
    const root="D:/cards", roots=[root,"E:/second"], dst="E:/second|empty";
    const cards=["one","two"].map(id=>({id,root,name:id,file:id+".png",kind:"character",
      game:"kk",bytes:1024,width:252,height:352,modified:1}));
    window.calls=[];
    let clipboard=null,revision=1;
    window.go={desktop:{App:{
      Status:async()=>({root,roots,revision,found:2}),
      CardBrowserList:async(q,f,sort,folder)=>{
        const items=folder===dst?[]:cards;
        return {cards:items,counts:{all:2},total:items.length,page:1,pages:1,revision,
          folders:[{root,path:".",count:2},{root:roots[1],path:".",count:0},
                   {root:roots[1],path:"empty",count:0}]};
      },
      SetCardBrowserClipboard:async(ids,folder,cut)=>{
        calls.push(["write",ids,folder,cut]);
        if(window.failWrite)throw Error("剪贴板暂时被占用");
        if(window.delay)await new Promise(resolve=>window.releaseWrite=resolve);
        clipboard={ids,cut};
      },
      CardBrowserHasClipboardFiles:async()=>!!clipboard,
      PreviewCardBrowserPaste:async key=>{
        calls.push(["paste",key,clipboard?.ids]);
        if(!clipboard)throw Error("empty clipboard");
        return {id:"plan",action:clipboard.cut?"move":"copy",
          items:clipboard.ids.map(id=>({source:root+"/"+id+".png",target:key+"/"+id+".png"}))};
      },
      ExecuteCardBrowserOperation:async id=>{
        calls.push(["apply",id]);revision++;
        if(clipboard.cut)clipboard=null;
        return {count:2,skipped:0,action:"move",issues:[]};
      }
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc, press = page.locator, page.keyboard.press
    dest = loc('#rb-folders [data-folder-id="E:/second|empty"] .rb-tree-row')
    loc("#rb-multi").click()
    press("Control+a")
    expect(loc(".rb-tile.active")).to_have_count(2)
    loc(".rb-tile").first.click(button="right")
    loc("#rb-context-cut").click()
    dest.click()
    expect(loc("#rb-empty")).to_be_visible()
    loc("#rb-empty-title").click(button="right")
    expect(loc("#rb-context-paste")).to_be_visible()
    expect(loc("#rb-context-delete-folder")).to_be_hidden()
    loc("#rb-context-paste").click()
    expect(loc("#rb-input-title")).to_have_text("移动")
    assert page.evaluate("calls") == [["write", ["one","two"], "", True],
                                      ["paste", "E:/second|empty", ["one","two"]]]
    press("Escape")
    expect(loc("#rb-input-dialog")).to_be_hidden()
    press("Control+v")
    expect(loc("#rb-input-dialog")).to_be_visible()
    loc("#rb-input-confirm").click()
    page.wait_for_function("()=>calls.at(-1)[0]==='apply'")
    # A folder menu must win over the keyboard focus on a source card.
    loc('#filters [data-filter="all"]').click()
    press("Control+a")
    page.evaluate("window.delay=true")
    press("Control+x")
    page.wait_for_function("()=>!!window.releaseWrite")
    dest.click(button="right")
    expect(loc("#rb-context-menu")).to_be_visible()
    press("Control+v")
    page.evaluate("releaseWrite()")
    expect(loc("#rb-input-dialog")).to_be_visible()
    assert page.evaluate("calls.slice(-2)") == [["write", ["one","two"], "", True],
                                               ["paste", "E:/second|empty", ["one","two"]]]
    press("Escape")
    expect(loc("#rb-input-dialog")).to_be_hidden()
    page.evaluate("window.delay=false")
    loc(".rb-tile").first.click(button="right")
    loc("#rb-context-copy").click()
    dest.click(button="right")
    loc("#rb-context-paste").click()
    expect(loc("#rb-input-title")).to_have_text("复制")
    press("Escape")
    expect(loc("#rb-input-dialog")).to_be_hidden()
    page.evaluate("window.failWrite=true")
    loc(".rb-tile").first.click(button="right")
    loc("#rb-context-cut").click()
    expect(loc("#rb-dialog-title")).to_have_text("剪切失败")
    expect(loc("#rb-dialog-text")).to_contain_text("剪贴板暂时被占用")
    press("Escape")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Card clipboard checks passed")
        finally:
            browser.close()
            server.shutdown()
