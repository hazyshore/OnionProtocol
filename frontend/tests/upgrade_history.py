"""Upgrade batch browser actions with a mocked desktop bridge, no real deletion."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def check(browser, url):
    page = browser.new_page(viewport={"width": 1280, "height": 840})
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""
    const root = "D:/Games/Koikatu";
    const names = ["[Hiro] eyebrow 00 v1.0.zipmod", "[Rio] Eyeliner.zipmod", "[Gala] Silk Bow.zipmod", "Old Cap.zipmod"];
    const files = Array.from({length:54}, (_,i) => ({
      id:"file"+i,path:root+"/mods/Sideloader Modpack/"+(names[i]||"Accessory "+i+".zipmod"),
      relative:"mods/Sideloader Modpack/"+(names[i]||"Accessory "+i+".zipmod"),
      action:i===3?"extra":i%3===1?"update":"new",status:i===3?"backed_up":"applied",
      guid:i===0?"hiro.eyebrow.00":i===2?"ribbon.blue":"accessory.item."+i,
      author:i===0?"Hiro":i===1?"Rio":i===2?"蓝色星球":"Demo Studio",
      size:417801+i*10345,reveal:i!==3,recycle:i!==3,restore:i===3||i%3===1
    }));
    const batches=[{batch_id:"recent",status:"completed",started_at:1798549764,finished_at:1798549862,items:files},
      {batch_id:"earlier",has_staging:true,status:"partial",started_at:1798458301,items:[],errors:["下载中断，暂存文件保留。"]}];
    window.changes=[];
    window.destination="game";
    window.go={desktop:{App:{
      UpgradeSettings:async()=>({games:[{game:"kk",ready:true,root:destination==="repository"?"E:/Library":root,installRoot:root,mods:destination==="repository"?"E:/Library":root+"/mods"}],downloadNode:"official",sources:[],destination,repository:"E:/Library"}),
      UpgradeSetDestination:async value=>{window.destination=value;},
      UpgradeCheck:async()=>({id:"plan",game:"kk",root,source:"官方清单",index:{files:100,identical:3,newer:2,inPlace:1,review:1},tasks:[{name:"Demo",id:"demo",path:"mods",status:"ready",items:[
        {id:"one",path:"one.zipmod",action:"update",modGuid:"test.one",target:root+"/mods/old-name.zipmod",localVersion:"1.0",remoteVersion:"2.0",method:"GUID + 版本",safe:true,selected:true,remoteSize:100},
        {id:"two",path:"two.zipmod",action:"new",review:true,safe:true,selected:false,remoteSize:50}
      ]}]}),
      UpgradeApply:async()=>window.partialResult||batches[0],
      UpgradeRetryPlan:async()=>({id:"retry",game:"kk",root,tasks:[{id:"demo",name:"Demo",status:"ready",
        items:[{id:"bad",path:"broken.zipmod",action:"new",safe:true,selected:true,remoteSize:50}]}]}),
      UpgradeHistory:async()=>batches,
      UpgradeClearStaging:async(game,ids)=>{
        window.cleaned={game,ids};
        batches[1].has_staging=false;
        return ids.length;
      },
      UpgradeHistoryFiles:async(game,id)=>id==="recent"?files:[],
      UpgradeRevealHistoryFile:async(game,id,key)=>{window.revealed=key;},
      UpgradeManageFiles:async(game,id,action,keys)=>{
        window.changes.push({game,id,action,keys});
        for (const f of files.filter(f=>keys.includes(f.id))) {
          f.status=action==="restore"?"restored":"recycled";f.recycle=false;f.reveal=action==="restore";
          if (action==="restore") f.restore=false;
        }
        return {count:keys.length,issues:[]};
      }, ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="upgrade"]').click()
    expect(loc("#upgrade-game-root")).to_have_text("D:/Games/Koikatu")
    expect(loc("#upgrade-destination option")).to_have_count(2)
    loc("#upgrade-check").click()
    expect(loc("#upgrade-apply")).to_be_enabled()
    expect(loc("#upgrade-status")).to_contain_text("保留本地新版 2 个")
    loc("#upgrade-select-safe").click()
    expect(loc("#upgrade-chosen")).to_contain_text("已选 1 个文件")
    loc(".upgrade-file-open").first.click()
    expect(loc(".upgrade-file-detail")).to_contain_text("test.one")
    expect(loc(".upgrade-file-detail")).to_contain_text("old-name.zipmod")
    loc("#upgrade-destination").select_option("repository")
    expect(loc("#upgrade-apply")).to_be_disabled()
    expect(loc("#upgrade-game-root")).to_have_text("D:/Games/Koikatu")
    expect(loc("#upgrade-mods-root")).to_have_text("E:/Library")
    loc("#upgrade-destination").select_option("game")
    expect(loc("#upgrade-mods-root")).to_have_text("D:/Games/Koikatu/mods")
    loc("#upgrade-check").click()
    loc("#upgrade-apply").click()
    loc("#upgrade-confirm-apply").click()
    loc("#upgrade-recent-files").click()
    history = loc("#upgrade-history")
    rows = loc(".upgrade-history-file")
    expect(rows).to_have_count(50)
    for w, h in [(1280, 840), (780, 680), (412, 710)]:
        page.set_viewport_size({"width": w, "height": h})
        assert history.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
        assert loc("#upgrade-history-rows").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
        if os.environ.get("ONION_HISTORY_SCREENSHOTS"):
            page.screenshot(animations="disabled", path=str(Path(os.environ["ONION_HISTORY_SCREENSHOTS"])/f"history-{w}.png"))
    page.set_viewport_size({"width":1280,"height":840})
    rows.first.click(button="right")
    loc("#upgrade-history-locate").click()
    assert page.evaluate("revealed") == "file0"
    rows.nth(1).get_by_text("定位").click()
    assert page.evaluate("revealed") == "file1"
    query = loc("#upgrade-history-query")
    for text in ["蓝色星球", "rIbBoN.Blue", "Silk Bow"]:
        query.fill(text)
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Silk Bow")
    query.clear()
    loc("#upgrade-history-filter").select_option("update")
    expect(rows).to_have_count(18)
    rows.first.get_by_text("恢复旧版").click()
    expect(loc("#upgrade-confirm")).to_contain_text("Eyeliner")
    loc("#upgrade-confirm-apply").click()
    expect(loc("#upgrade-history-feedback")).to_contain_text("已恢复 1")
    expect(rows.first).to_contain_text("已恢复")
    assert page.evaluate("changes[0].keys") == ["file1"]
    loc("#upgrade-history-filter").select_option("all")
    rows.first.get_by_role("checkbox").check()
    loc("#upgrade-history-next").click()
    expect(rows).to_have_count(4)
    rows.first.get_by_role("checkbox").check()
    expect(loc("#upgrade-history-selected")).to_contain_text("已选 2")
    loc("#upgrade-history-recycle").click()
    expect(loc("#upgrade-confirm")).to_contain_text("eyebrow")
    expect(loc("#upgrade-confirm")).to_contain_text("Accessory 50")
    loc('#upgrade-confirm [value="cancel"]').click()
    assert page.evaluate("changes.length") == 1
    loc("#upgrade-history-recycle").click()
    loc("#upgrade-confirm-apply").click()
    expect(loc("#upgrade-history-feedback")).to_contain_text("已移入回收站 2")
    assert page.evaluate("changes[1]") == dict(game="kk", id="recent", action="recycle", keys=["file0","file50"])
    expect(rows.first).to_contain_text("已移入回收站")
    loc("#upgrade-history-prev").click()
    loc("#upgrade-history-select").check()
    expect(loc("#upgrade-history-selected")).to_contain_text("已选 47")
    loc("#upgrade-history-list button").last.click()
    expect(loc("#upgrade-history-selected")).to_contain_text("已选 0")
    expect(loc("#upgrade-history-recycle")).to_be_disabled()
    expect(loc("#upgrade-history-rows")).to_contain_text("没有文件记录")
    history.get_by_text("关闭", exact=True).click()
    loc("#upgrade-history-open").click()
    expect(rows).to_have_count(50)
    loc("#upgrade-history-staging").click()
    expect(loc("#upgrade-confirm")).to_contain_text("回滚备份和更新记录会保留")
    loc('#upgrade-confirm [value="cancel"]').click()
    assert page.evaluate("window.cleaned") is None
    loc("#upgrade-history-staging").click()
    loc("#upgrade-confirm-apply").click()
    expect(loc("#upgrade-history-staging")).to_be_disabled()
    expect(loc("#upgrade-history-feedback")).to_contain_text("已清理下载暂存")
    assert page.evaluate("cleaned") == dict(game="kk", ids=["earlier"])
    history.get_by_text("关闭", exact=True).click()
    page.evaluate("""window.partialResult = {batch_id:"mixed",status:"partial",items:[
        {status:"applied",action:"new"},{status:"failed",action:"update"}],errors:["broken.zipmod 缺少 GUID"]}""")
    loc("#upgrade-check").click()
    loc("#upgrade-apply").click()
    expect(loc("#upgrade-confirm")).to_contain_text("仍会安装")
    loc("#upgrade-confirm-apply").click()
    expect(loc("#upgrade-status")).to_contain_text("部分完成 · 已更新 1 个 · 失败 1 个")
    expect(loc("#upgrade-status")).to_contain_text("重试时不会重复下载")
    loc("#upgrade-retry").click()
    expect(loc("#upgrade-confirm")).to_contain_text("50 B")
    loc('#upgrade-confirm [value="cancel"]').click()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    assets = partial(SimpleHTTPRequestHandler, directory=str(Path(__file__).resolve().parents[1]))
    with ThreadingHTTPServer(("127.0.0.1", 0), assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Upgrade history checks passed")
        finally:
            browser.close()
            server.shutdown()
