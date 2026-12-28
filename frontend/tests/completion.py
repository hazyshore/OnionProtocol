"""Exercise large completion reports in headless Chromium with a mock Wails API."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    const total=410651, size=1024;
    const cards=Array.from({length:Math.ceil(total/26)},(_,i)=>({
      path:"D:/game/UserData/chara/female/角色"+i+".png",name:"角色"+i+".png",kind:"character",game:"kk"
    }));
    function batch(offset) {
      const rows=[];
      for(let i=offset;i<Math.min(offset+size,total);i++) {
        const card=cards[Math.floor(i/26)], guid=i===total-1?"test.last":"test.mod."+(i%130);
        rows.push({id:String(i+1),card:card.name,cardPath:card.path,game:"kk",guid,name:guid,
          category:"31",slot:String(i%130),local:"not_found",cloud:"unchecked",
          diagnostic:"索引没有对应的 GUID",downloadDirectory:"D:/game/mods"});
      }
      return JSON.parse(JSON.stringify(rows));
    }
    window.mode="full";
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:100,configured:true}),
      CompletionChooseCards:async()=>["fixture"],
      CompletionQueuePaths:async()=>({cards}),
      CompletionCheck:async()=>({id:"fixture",revision:1,total,rows:batch(0)}),
      CompletionReportPage:async(id,revision,offset)=>{
        if(id!=="fixture" || revision!==1) throw new Error("Unexpected report");
        if(mode==="empty") return [];
        if(mode==="wait") await new Promise(resolve=>window.resume=resolve);
        return batch(offset);
      },
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-add-files").click()
    run = loc("#completion-check")
    feedback = loc("#completion-result-feedback")
    run.click()
    expect(feedback).to_contain_text("410,651 条依赖记录", timeout=60000)
    expect(loc("#completion-result-rows tr")).to_have_count(50)
    loc("#completion-result-next").click()
    expect(loc("#completion-result-page")).to_have_text("2 / 3")
    loc("#completion-search").fill("test.last")
    expect(loc("#completion-result-rows tr")).to_have_count(1)
    expect(loc("#completion-result-rows tr")).to_have_attribute("data-id", "410651")
    page.evaluate("window.mode='empty'")
    run.click()
    expect(feedback).to_contain_text("依赖记录不完整")
    expect(loc("#completion-result-actions")).to_be_hidden()
    page.evaluate("window.mode='wait'")
    run.click()
    page.wait_for_function("!!window.resume")
    loc("#completion-cloud-cancel").click()
    page.evaluate("window.resume()")
    expect(feedback).to_contain_text("已停止加载结果")
    expect(run).to_be_enabled()
    expect(loc("#completion-result-rows tr")).to_have_count(0)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    assets = partial(SimpleHTTPRequestHandler, directory=str(Path(__file__).resolve().parents[1]))
    with ThreadingHTTPServer(("127.0.0.1", 0), assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Completion checks passed")
        finally:
            browser.close()
            server.shutdown()
