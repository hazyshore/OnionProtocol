"""Check organization preview and completed result paging with the desktop bridge mocked."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def check(browser, url):
    page = browser.new_page(viewport={"width": 1360, "height": 800})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    let applied = false, applying = false;
    const total = 2101;
    function batch(offset) {
      return Array.from({length: Math.min(total-offset,500)}, (_,i)=>({
        source:"D:/input/card"+(i+offset)+".png", category:"角色卡", game:"kk",
        name:"card"+(i+offset), target:"D:/out/"+(i+offset)+".png", size_bytes:1024,
        status:applied?"copied":"pending"
      }));
    }
    const plan=()=>({id:"one",kind:"cleanup",output:"D:/out",total,ready:total-1,awaiting_review:1,entries:batch(0)});
    window.go={desktop:{App:{
      SettingsActiveLanguage:async()=>"zh-CN",
      SharePreviewOrganization:async()=>{await new Promise(r=>setTimeout(r,600));return plan()},
      ShareProgress:async()=>applying
        ? {phase:"正在处理",current:1,total,file:"EROS",transfer:{
            stage:"pack",member:"abdata/example.unity3d",size:14*2**30,read:2**30,
            rate:96*2**20,processed:2**30,total:21*2**30}}
        : {phase:"正在识别整理文件",current:800,total,file:"card.png"},
      ShareOrganizationPage:async (id,offset)=>batch(offset),
      ShareSetCleanupMove:async()=>plan(),
      ShareApplyPlan:async()=>{
        applying=true;
        await new Promise(resolve=>window.finishOrganization=resolve);
        applied=true;
        return {copied:total,entries:batch(0),output:"D:/out"}
      }
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="share"]').click()
    loc("#share-tab-organize").click()
    loc("#share-organize-mode").select_option("cleanup")
    loc("#share-cleanup-source").fill("D:/input")
    loc("#share-cleanup-output").fill("D:/out")
    loc("#share-cleanup-scan").click()
    expect(loc("#share-work-title")).to_contain_text("800 / 2,101")
    expect(loc("#share-organize-count")).to_have_text("2,101 项")
    expect(loc("#share-organize-prev")).to_be_disabled()
    rows = loc("#share-organize-preview tbody tr")
    expect(rows).to_have_count(500)
    loc("#share-organize-next").click()
    expect(loc("#share-organize-page")).to_have_value("2")
    loc("#share-organize-page").fill("5")
    loc("#share-organize-page").press("Enter")
    expect(rows).to_have_count(101)
    expect(loc("#share-organize-preview")).to_contain_text("card2100.png")
    expect(loc("#share-organize-next")).to_be_disabled()
    loc("#share-organize-details summary").click()
    expect(loc("#share-organize-results tbody tr")).to_have_count(101)
    loc("#share-cleanup-run").click()
    expect(loc("#share-confirm-message")).to_contain_text("2100 项 · 1 项待确认，保留原件")
    loc('#share-confirm-dialog [value="apply"]').click()
    expect(loc("#share-work-title")).to_contain_text("正在打包 Mod · 1 / 2,101")
    expect(loc("#share-work-file")).to_have_text("EROS / abdata/example.unity3d")
    expect(loc("#share-work-size")).to_have_text("1 GB / 14 GB")
    expect(loc("#share-work-rate")).to_have_text("96 MB/s")
    expect(loc("#share-work-bytes")).to_have_text("1 GB / 21 GB")
    assert loc("#share-work-progress").evaluate("el => el.position") == 1 / 14
    assert loc("#share-work-total").evaluate("el => el.position") == 1 / 21
    page.evaluate("window.finishOrganization()")
    expect(loc("#share-cleanup-run")).to_be_disabled()
    expect(loc("#share-organize-page")).to_have_value("1")
    loc("#share-organize-next").click()
    expect(rows.first).to_contain_text("已复制")
    expect(loc("#share-organize-page")).to_have_value("2")
    loc("#share-organize-prev").click()
    expect(loc("#share-organize-page")).to_have_value("1")
    loc("#share-cleanup-scene").uncheck()
    expect(loc("#share-organize-pages")).to_be_hidden()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    assets = partial(SimpleHTTPRequestHandler, directory=str(Path(__file__).resolve().parents[1]))
    with ThreadingHTTPServer(("127.0.0.1", 0), assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Organization preview and result paging passed")
        finally:
            browser.close()
            server.shutdown()
