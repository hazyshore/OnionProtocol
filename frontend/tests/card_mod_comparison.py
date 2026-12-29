"""Preview integration checks with an isolated desktop bridge and local assets."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1240, "height": 840})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(r"""
    const group=(guid,count)=>({guid,state:"duplicate",packages:Array.from({length:count},(_,i)=>{
      const file="Backport clothes "+i+".zipmod", version="1.0."+i;
      return {name:"KKS Backport Clothes",file,version,folder:"D:/Mods",enabled:true,
        primary:guid,candidate:{source:"kk_mods",author:"Sample",path:"D:/Mods/"+guid+"/"+file,
        name:"KKS Backport Clothes",relative:guid+"/"+file,size:12000000+i*500000,version}};
    })});
    const rows=[group("alpha",2),group("beta",3)];
    window.calls=[];
    const remove=(kind,guid,path)=>{
      const row=rows.find(r=>r.guid===guid);
      calls.push([kind,guid,path]);
      row.packages=row.packages.filter(p=>p.candidate.path!==path);
      if(row.packages.length===1)row.state="installed";
      return {count:1};
    };
    window.go={desktop:{App:{
      Status:async()=>({revision:1,root:"D:/demo",found:2}),
      CardBrowserList:async()=>({cards:["a","b"].map(id=>({id,name:id,file:id+".png",game:"kk",
        kind:"character",width:128,height:176,bytes:1000,modified:Date.now()})),
        counts:{all:2},total:2,page:1,pages:1,revision:1}),
      CardBrowserFocus:async()=>({indexed:true,mods:structuredClone(rows)}),
      ShareOpenFolder:async()=>{},ModRepositoryRevealFromSource:async()=>{},
      ModRepositoryRecommend:async(left,right)=>({side:"right",reason:"identical_contents",leftList:["ChaList: 1"]}),
      ModRepositoryArchiveRecommended:async(guid,l,r,path)=>remove("auto",guid,path),
      ModRepositoryArchiveDuplicate:async(guid,path)=>remove("manual",guid,path),
      ModRepositoryArchiveDeepMatch:async(guid,l,r,a,b,path)=>remove("deep",guid,path),
      ModRepositoryFingerprints:async files=>files.map(f=>({size:f.size,entries:[],sha256:"test"})),
      ModRepositoryFinishDeepComparison:async()=>{},ModRepositorySaveDeepComparison:async()=>{},
      ModRepositoryBrowsePage:async()=>({sources:[],rows:[],total:0,page:1,pages:1}),
      ModRepositoryReview:async()=>({reports:[],duplicates:["other","beta"].map(guid=>({
        guid,source:"KK Mods",files:group(guid,2).packages.map(p=>p.candidate)
      }))})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    press = page.keyboard.press
    page.set_default_timeout(4000)
    loc(".rb-tile").first.click()
    loc("#cf-mod-list summary .cf-duplicate").last.click()
    expect(loc("#cf-compare-guid")).to_have_text("beta")
    expect(loc("#cf-group-index")).to_have_text("2 / 2")
    loc("#cf-pair select").first.select_option("2")
    expect(loc("#cf-pair select").last.locator("option").nth(2)).to_be_disabled()
    loc("#cf-more").click()
    expect(loc("#cf-pair pre").first).to_contain_text("ChaList")
    loc("#cf-more").click()
    press("ArrowRight")
    press("t")
    expect(loc("#rt-panel")).to_be_hidden()
    expect(loc("#cf-index")).to_have_text("1 / 2")
    for width, height in [(580, 440), (880, 630), (1100, 780), (1240, 840)]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("""() => ["rb-focus","cf-compare","cf-pair"].every(id=>{
          const node=document.getElementById(id);return node.scrollWidth<=node.clientWidth+1
        })"""), (width, height)
    loc("#cf-recommended").click()
    expect(loc("#cf-confirm")).to_be_visible()
    press("Escape")
    expect(loc("#cf-compare")).to_be_visible()
    assert not page.evaluate("calls.length")
    press("Escape")
    expect(loc("#cf-compare")).to_be_hidden()
    expect(loc("#rb-focus")).to_be_visible()
    loc("#cf-mod-list summary").last.click()
    loc("#cf-mod-list details[open] > button").last.click(button="right")
    loc("#cf-pack-menu button").last.click()
    expect(loc("#cf-archive-path")).to_contain_text("clothes 2")
    loc("#cf-archive").click()
    expect(loc("#cf-pair select")).to_have_count(0)
    expect(loc("#cf-compare-guid")).to_have_text("beta")
    loc("#cf-deep").click()
    expect(loc("#cf-advice")).to_contain_text("深度指纹一致")
    loc("#cf-recommended").click()
    loc("#cf-archive").click()
    expect(loc("#cf-compare-guid")).to_have_text("alpha")
    expect(loc("#cf-group-index")).to_have_text("1 / 1")
    loc("#cf-recommended").click()
    loc("#cf-archive").click()
    expect(loc("#cf-compare")).to_be_hidden()
    expect(loc("#cf-mod-summary")).to_have_text("已安装 2")
    expect(loc("#cf-index")).to_have_text("1 / 2")
    assert page.evaluate("calls.map(c=>c[0])") == ["manual", "deep", "auto"]
    press("Escape")
    expect(loc("#rb-focus")).to_be_hidden()
    page.reload(wait_until="networkidle")
    loc(".rb-tile").first.click()
    loc("#cf-mod-summary .cf-duplicate").click()
    page.evaluate("""() => {
      const api=window.go.desktop.App;
      api.ModRepositoryFingerprints=async files=>files.map(f=>({size:f.size,
        entries:[{name:"test",kind:"text",digest:f.path}]}));
      api.ModRepositoryArchiveDuplicate=async()=>({count:0,warnings:["文件已变化"]});
    }""")
    loc("#cf-deep").click()
    expect(loc("#cf-advice")).to_contain_text("深度指纹有差异")
    expect(loc("#cf-recommended")).to_be_disabled()
    loc(".cf-manual").first.click()
    loc("#cf-archive").click()
    expect(loc("#cf-advice")).to_contain_text("文件已变化")
    expect(loc("#cf-compare-guid")).to_have_text("alpha")
    loc("#cf-group-next").click()
    loc("#cf-repository").click()
    expect(loc("#mod-duplicate-value")).to_contain_text("beta")
    expect(loc("#rb-focus")).to_be_hidden()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Card Mod comparison checks passed")
        finally:
            browser.close()
            server.shutdown()
