"""Exercise large completion reports in headless Chromium with a mock Wails API."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def candidate_dialog(browser, url, count=2, single=False):
    page = browser.new_page(viewport={"width": 1180, "height": 800})
    page.add_init_script("""
    const cards=["A","B"].map(dir=>({name:dir+".png",path:"D:/"+dir+"/"+dir+".png",game:"kk",kind:"character"}));
    const rows=Array.from({length:COUNT},(_,i)=>({
      id:String(i),card:cards[i%2].name,cardPath:cards[i%2].path,game:"kk",guid:"fixture."+Math.floor(i/2),
      local:"not_found",cloud:"multiple",candidates:[{id:"a",name:"One"},{id:"b",name:"Two"}]
    }));
    if (SINGLE) rows.push({...rows[0],guid:"solo",id:"solo",cloud:"available",candidates:[{id:"s",name:"Solo"}]});
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:100,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>cards.map(card=>card.path),
      CompletionQueuePaths:async()=>({cards}),
      CompletionCheck:async()=>({id:"example",rows}),
      CompletionChooseDownloadFolder:async()=>"D:/custom",
      CompletionPrepareDownloads:async()=>["game","repository","card"].map(mode=>({
        mode,targets:Object.fromEntries(rows.map(r=>[r.id,mode==="card"?r.cardPath.slice(0,4):"D:/"+mode]))
      })),
      CompletionDownloadTo:async(...args)=>{
        window.request=args;
        return {count:0,reused:1,report:{id:"example",rows:rows.map(row=>args[1].includes(row.id)
          ? {...row,local:"downloaded",cloud:"downloaded"} : row)}};
      },
      ModRepositoryProgress:async()=>({})
    }}};
    """.replace("COUNT", str(count)).replace("SINGLE", str(single).lower()))
    page.goto(url, wait_until="networkidle")
    for selector in ['[data-module="completion"]', "#completion-add-files", "#completion-check", "#completion-next"]:
        page.locator(selector).click()
    expect(page.locator("#completion-action")).to_be_visible()
    return page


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
        if(mode==="wait") await new Promise(resolve=>{
          window.resume=resolve;
          document.body.dataset.waitingForCompletion="true";
        });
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
    expect(loc("body")).to_have_attribute("data-waiting-for-completion","true")
    loc("#completion-cloud-cancel").click()
    page.evaluate("window.resume()")
    expect(feedback).to_contain_text("已停止加载结果")
    expect(run).to_be_enabled()
    expect(loc("#completion-result-rows tr")).to_have_count(0)
    assert not errors, errors
    page.close()


def check_candidate_navigation(browser, url):
    page = candidate_dialog(browser, url, count=20)
    groups = page.locator("#completion-candidate-list fieldset")
    jump = page.locator("#completion-candidate-next")
    for i in range(10):
        if i not in (1, 8, 9):
            groups.nth(i).locator("input").first.check()
    page.locator("#completion-candidate-list").evaluate("list => list.scrollTop=0")
    for i in (1, 8, 9, 1):
        jump.click()
        target = groups.nth(i).locator("input").first
        expect(target).to_be_focused()
        expect(target).to_be_in_viewport()
        expect(target).not_to_be_checked()
    for i in (1, 8, 9):
        groups.nth(i).locator("input").first.check()
    expect(jump).to_be_disabled()
    expect(page.locator("#completion-candidate-skip")).to_be_hidden()
    page.close()


def check_paged_report(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""
    const cards=Array.from({length:20},(_,i)=>({path:"D:/cards/"+i+".png",name:i+".png",game:"kk",kind:"character"}));
    const row=i=>({id:String(i),card:"0.png",cardPath:cards[0].path,game:"kk",guid:"test."+i,local:"not_found",cloud:"unchecked"});
    const first=()=>({id:"test",revision:1,total:1000000,rows:[row(1)]});
    let selected=0;
    window.fullReads=0;
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:1,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>["cards"],
      CompletionQueuePaths:async()=>({cards}),
      CompletionCheck:async()=>first(),
      CompletionReportPage:async()=>{window.fullReads++;throw new Error("full read")},
      CompletionReportOverview:async(id,rev,offset)=>offset?
        {counts:{[cards[1].path]:1},next:0}:{counts:{[cards[0].path]:999999},next:999999},
      CompletionReportView:async(id,rev,q,p,selecting,change)=>{
        if(q.search==="expired") throw new Error("检查结果已失效");
        if(q.search==="slow") await new Promise(resolve=>{
          document.body.dataset.pendingView="true";
          window.releaseSlow=resolve;
        });
        if(change.last) selected=change.checked?50:0;
        const counts={all:1000000,missing:1000000,query:1000000,unchecked:1000000,export:1000000};
        const items=Array.from({length:q.search?1:50},(_,i)=>({
          row:row(q.search==="last"?1000000:p*50+i+1),members:1,cards:1,checked:selected && p===1?1:0,sample:["0.png"]}));
        return {page:p,items,counts,scope:selecting?{all:selected,missing:selected,query:selected,unchecked:selected}:counts,
          selected,groups:q.search?1:1000000,matches:q.search?1:1000000,exportable:true};
      },
      CompletionActionPage:async(id,rev,kind,card,selecting,group,offset)=>{
        if(kind!=="query" || !selecting) throw new Error("bad scope");
        return {rows:Array.from({length:25},(_,i)=>({id:String(51+offset+i)})),next:offset?0:25};
      },
      CompletionCheckCloud:async(id,ids,restricted)=>{
        window.checked={ids,restricted};
        return {...first(),cloudCheck:{total:50,checked:50,available:0}};
      },
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-add-files").click()
    loc("#completion-check").click()
    expect(loc("#completion-result-feedback")).to_contain_text("1,000,000 条依赖记录")
    expect(loc("#completion-queue-status")).to_contain_text("2 张有缺失")
    loc("#completion-result-next").click()
    expect(loc("#completion-result-page")).to_have_text("2 / 20000")
    loc("#completion-scope").select_option("selected")
    loc("#completion-select-page").check()
    expect(loc("#completion-result-count")).to_contain_text("已勾选 50 条")
    loc("#completion-next").click()
    expect(loc("#completion-result-feedback")).to_contain_text("云端检查完成")
    assert page.evaluate("checked") == {"restricted": True, "ids": [str(i) for i in range(51, 101)]}
    search = loc("#completion-search")
    search.fill("slow")
    expect(loc("body")).to_have_attribute("data-pending-view", "true")
    search.fill("last")
    expect(loc("#completion-result-rows tr")).to_have_count(1)
    expect(loc("#completion-result-rows tr")).to_have_attribute("data-id", "1000000")
    page.evaluate("window.releaseSlow()")
    expect(loc("#completion-result-rows tr")).to_have_attribute("data-id", "1000000")
    search.fill("expired")
    expect(loc("#completion-result-feedback")).to_contain_text("检查结果已失效")
    expect(loc("#completion-count")).to_have_text("20")
    expect(loc("#completion-check")).to_be_enabled()
    assert page.evaluate("fullReads") == 0
    assert not errors, errors
    page.close()


def check_retained_choices(browser, url):
    page = candidate_dialog(browser, url)
    inputs = page.locator("#completion-candidate-list input")
    modes = page.locator("#completion-destination-options")
    inputs.first.check()
    modes.locator('[value="repository"]').check()
    expect(inputs.first).to_be_checked()
    modes.locator('[value="card"]').check()
    expect(inputs.nth(2)).to_be_checked()
    inputs.nth(2).uncheck()
    inputs.nth(3).check()
    modes.locator('[value="game"]').check()
    expect(page.locator("#completion-candidate-list input:checked")).to_have_count(0)
    expect(page.locator("#completion-candidate-list")).to_contain_text("选择不一致")
    modes.locator('[value="card"]').check()
    expect(inputs.first).to_be_checked()
    expect(inputs.nth(3)).to_be_checked()
    modes.locator('[value="game"]').check()
    page.locator("#completion-candidate-list button").click()
    modes.locator('[value="card"]').check()
    expect(page.locator("#completion-candidate-list input:checked")).to_have_count(4)
    page.locator('#completion-action [value="cancel"]').click()
    page.locator("#completion-next").click()
    expect(page.locator("#completion-candidate-list input:checked")).to_have_count(0)
    page.close()


def check_migration(browser, url):
    page = browser.new_page(viewport={"width": 1280, "height": 820})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    const card={name:"示例.png",path:"D:/game/示例.png",kind:"character",game:"kk"};
    const rows=[{id:"1",card:card.name,cardPath:card.path,guid:"old.package",name:"合并包",
      resolvedGUID:"new.package",diagnostic:"GUID 迁移：old.package → new.package",
      local:"installed",cloud:"unchecked",game:"kk"}];
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:2,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>[card.path],
      CompletionQueuePaths:async()=>({cards:[card]}),
      CompletionCheck:async()=>({id:"example",rows}),
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-add-files").click()
    loc("#completion-check").click()
    expect(loc("#completion-next")).to_be_hidden()
    expect(loc("#completion-result-rows")).to_contain_text("已安装 · GUID 迁移")
    expect(loc('[data-completion-filter="missing"] span')).to_have_text("0")
    loc("#completion-search").fill("new.package")
    loc("#completion-result-rows .completion-name").click()
    expect(loc("#completion-inspector")).to_contain_text("old.package → new.package")
    assert not errors, errors
    page.close()


def check_partial_download(browser, url):
    for single in (False, True):
        page = candidate_dialog(browser, url, count=4, single=single)
        loc = page.locator
        submit = loc('#completion-action [value="apply"]')
        expect(loc("#completion-candidate-progress")).to_contain_text("0 / 2")
        if single:
            expect(submit).to_be_enabled()
            ids, choices = ["solo"], {}
        else:
            expect(submit).to_be_disabled()
            loc('#completion-destination-options [value="custom"]').check()
            loc("#completion-destination-note button").click()
            expect(loc("#completion-action-message")).to_contain_text("D:/custom")
            expect(submit).to_be_disabled()
            loc('#completion-destination-options [value="game"]').check()
            loc("#completion-candidate-list button").first.click()
            expect(loc("#completion-candidate-progress")).to_contain_text("1 / 2")
            expect(loc("#completion-candidate-skip")).to_contain_text("跳过 1")
            expect(loc("#completion-action-message")).to_contain_text("2 个文件")
            ids, choices = ["0", "1"], {"0": ["a", "b"], "1": ["a", "b"]}
        submit.click()
        expect(loc("#completion-action")).to_be_hidden()
        assert page.evaluate("window.request") == ["example", ids, choices, "game", {i: "D:/game" for i in ids}]
        expect(loc("#completion-result-feedback")).to_contain_text("已复用 1 个已有文件")
        expect(loc("#completion-next")).to_be_enabled()
        page.close()


def check_cloud_feedback(browser, url):
    page = browser.new_page(viewport={"width": 1280, "height": 820})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    const card={name:"角色.png",path:"D:/game/角色.png",kind:"character",game:"kk"};
    const rows=Array.from({length:592},(_,i)=>({id:String(i),card:card.name,cardPath:card.path,
      guid:"example."+i,name:"测试 Mod "+i,local:"not_found",cloud:"unchecked",game:"kk"}));
    window.outcome={total:592,checked:0,available:0,issues:[{kind:"invalid_key",status:401,code:"unauthorized",count:1}]};
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:100,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>[card.path],
      CompletionQueuePaths:async()=>({cards:[card]}),
      CompletionCheck:async()=>({id:"example",rows}),
      CompletionCheckCloud:async(id,ids,restricted)=>{
        window.lastQuery={ids,restricted};
        const scope=restricted?rows.filter(row=>ids.includes(row.id)):rows;
        scope.forEach((row,i)=>{
          row.cloudPending=i>=outcome.checked;
          if (!row.cloudPending) row.cloud=i<outcome.available?"available":"not_listed";
        });
        return {id,rows,cloudCheck:outcome};
      },
      CompletionCardSources:async()=>[],
      CompletionCloudSettings:async()=>({enabled:true,hasToken:true}),
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-add-files").click()
    loc("#completion-check").click()
    run = loc("#completion-next")
    feedback = loc("#completion-result-feedback")
    run.click()
    expect(feedback).to_contain_text("云端检查失败")
    expect(feedback).to_contain_text("592 条未完成")
    expect(feedback).to_contain_text("会员 Key 验证失败")
    expect(run).to_have_text("仅重试未完成项")
    expect(loc("#completion-result-rows tr").first).to_contain_text("检查未完成")
    expect(feedback).not_to_contain_text("401")
    feedback.locator("summary").click()
    expect(feedback.locator("pre")).to_contain_text("HTTP 401 · unauthorized")
    feedback.get_by_role("button", name="打开云端设置").click()
    expect(loc("#completion-cloud-token")).to_be_focused()
    expect(loc("#completion-cloud-token")).to_be_in_viewport()
    loc('[data-module="completion"]').click()
    page.evaluate("outcome={total:592,checked:80,available:37,issues:[{kind:'server',status:503,count:3}]}")
    run.click()
    expect(feedback).to_contain_text("云端检查部分完成")
    expect(feedback).to_contain_text("云端可补 37 条")
    expect(feedback).to_contain_text("512 条未完成")
    feedback.locator("summary").click()
    expect(feedback.locator("pre")).to_contain_text("HTTP 503 · 共 3 次")
    page.evaluate("outcome={total:512,checked:0,available:0,canceled:true}")
    run.click()
    expect(feedback).to_contain_text("云端检查已取消")
    query = page.evaluate("lastQuery")
    assert query["restricted"] and query["ids"] == [str(i) for i in range(80, 592)]
    page.evaluate("outcome={total:512,checked:512,available:0}")
    run.click()
    expect(feedback).to_contain_text("云端检查完成")
    expect(feedback).to_contain_text("云端可补 0 条")
    expect(feedback.locator("details")).to_have_count(0)
    expect(loc("#completion-cloud-retry")).to_be_hidden()
    expect(loc("#completion-result-rows tr").first).not_to_contain_text("检查未完成")
    assert not errors, errors
    page.close()


def check_downloads(browser, url, custom=False):
    page = browser.new_page(viewport={"width": 1180, "height": 800})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    const card={name:"示例.png",path:"D:/game/示例.png",kind:"character",game:"kk"};
    const row={id:"1",card:card.name,cardPath:card.path,guid:"example.test",name:"Example",
      local:"not_found",cloud:"available",candidates:[{id:"a",name:"Example"}],game:"kk"};
    const folders=["D:/Example/Game/mods","E:/外部仓库"];
    const records=["KKUTS.zipmod","KKUTS (1).zipmod","KKUTS (2).zipmod"].map((name,i)=>({
      id:String(i),source:i===2?"mod_repository":"kk_mods",guid:"example.kkuts",dependencies:["KKUTS/Hair"],
      version:"1."+i,path:folders[i===2?1:0]+"/"+name,savedAt:1798531200000
    }));
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:100,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>[card.path],
      CompletionQueuePaths:async()=>({cards:[card]}),
      CompletionCheck:async()=>({id:"example",rows:[row]}),
      CompletionChooseDownloadFolder:async id=>{
        if (id!=="example") throw new Error("stale");
        if (window.invalidFolder) throw new Error("下载位置无效");
        return window.customFolder || "";
      },
      CompletionPrepareDownloads:async()=>[
        {mode:"game",targets:{"1":folders[0]}},{mode:"repository",targets:{"1":folders[1]}},
        {mode:"card",targets:{"1":"D:/game"}}],
      CompletionDownloadTo:async(id,ids,choices,mode,targets)=>{
        window.chosenDestination=[mode,targets["1"]];
        window.downloaded=true;
        if(mode==="custom") return {count:1,savedFolders:[targets["1"]],report:{id:"example",rows:[
          {...row,local:"downloaded_to_custom",cloud:"downloaded",downloadDirectory:targets["1"]}
        ]}};
        return {count:3,report:{id:"example",rows:[{...row,local:"downloaded",cloud:"downloaded"}]},savedFolders:folders};
      },
      CompletionDownloadHistory:async(query,latest,offset)=>{
        window.historyRange=latest;
        const files=window.downloaded?records.filter(record=>record.path.includes(query)):[];
        return {files:files.slice(offset,offset+2),total:files.length};
      },
      ModRepositorySources:async()=>[{key:"kk_mods",root:folders[0]}],
      ShareOpenFolder:async path=>window.openedFolder=path,
      CompletionRevealDownload:async id=>{if(id==="2")throw new Error("文件已移动");window.revealed=id;},
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-history-open").click()
    expect(loc("#completion-history-list")).to_contain_text("暂无下载记录")
    expect(loc("#completion-history-folders")).to_contain_text("D:/Example/Game/mods")
    loc("#completion-history-close").click()
    loc("#completion-add-files").click()
    loc("#completion-check").click()
    loc("#completion-next").click()
    expect(loc("#completion-destination-options input")).to_have_count(4)
    if custom:
        option = loc('#completion-destination-options [value="custom"]')
        option.check()
        submit = loc('#completion-action [value="apply"]')
        choose = loc("#completion-destination-note button")
        expect(submit).to_be_disabled()
        page.evaluate("window.invalidFolder=true")
        choose.click()
        expect(loc("#completion-destination-note")).to_contain_text("下载位置无效")
        expect(submit).to_be_disabled()
        page.evaluate("window.invalidFolder=false; window.customFolder='D:/自选'")
        choose.click()
        expect(loc("#completion-action-message")).to_contain_text("D:/自选")
        page.evaluate("window.customFolder=''")
        choose.click()
        expect(loc("#completion-action-message")).to_contain_text("D:/自选")
        loc('#completion-destination-options [value="card"]').check()
        option.check()
        expect(loc("#completion-action-message")).to_contain_text("D:/自选")
        submit.click()
        feedback = loc("#completion-result-feedback")
        expect(feedback).to_contain_text("D:/自选")
        expect(feedback).not_to_contain_text("D:/Example/Game/mods")
        expect(loc("#completion-result-rows")).to_contain_text("已保存到自定义目录")
        feedback.get_by_text("打开文件夹").click()
        assert page.evaluate("openedFolder") == "D:/自选"
        assert page.evaluate("chosenDestination") == ["custom", "D:/自选"]
        assert not errors, errors
        page.close()
        return
    expect(loc("#completion-action-message")).to_contain_text("D:/Example/Game/mods")
    loc('#completion-destination-options [value="repository"]').check()
    expect(loc("#completion-action-message")).to_contain_text("E:/外部仓库")
    loc('#completion-destination-options [value="card"]').check()
    expect(loc("#completion-action-message")).to_contain_text("D:/game")
    loc('#completion-action [value="apply"]').click()
    feedback = loc("#completion-result-feedback")
    expect(feedback).to_contain_text("D:/Example/Game/mods")
    assert page.evaluate("chosenDestination")==["card","D:/game"]
    expect(feedback).to_contain_text("E:/外部仓库")
    feedback.get_by_text("打开文件夹").last.click()
    assert page.evaluate("openedFolder") == "E:/外部仓库"
    feedback.get_by_text("查看本次下载").click()
    expect(loc("#completion-history-list")).to_contain_text("KKUTS (1).zipmod")
    assert page.evaluate("historyRange")
    loc(".completion-history-file button").last.click()
    assert page.evaluate("revealed") == "1"
    loc("#completion-history-next").click()
    expect(loc("#completion-history-list")).to_contain_text("KKUTS (2).zipmod")
    loc(".completion-history-file button").click()
    expect(loc("#completion-history-error")).to_contain_text("文件已移动")
    loc("#completion-history-prev").click()
    loc("#completion-history-query").fill("(1)")
    expect(loc(".completion-history-file")).to_have_count(1)
    expect(loc("#completion-history-list")).to_contain_text("KKUTS (1).zipmod")
    loc("#completion-history-close").click()
    loc("#completion-clear").click()
    loc('#completion-clear-dialog [value="clear"]').click()
    expect(loc("#completion-count")).to_have_text("0")
    loc("#completion-history-open").click()
    expect(loc(".completion-history-file")).to_have_count(2)
    assert not page.evaluate("historyRange")
    assert not errors, errors
    page.close()


def check_mod_cards(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 1400})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    const cards=Array.from({length:15},(_,i)=>({name:"卡片"+i+".png",path:"D:/cards/"+i+".png",game:"kk",kind:"character"}));
    const rows=Array.from({length:10},(_,group)=>[0,1,2].map(i=>({
      id:String(group*3+i+1),card:cards[i].name,cardPath:cards[i].path,game:"kk",
      guid:"test.mod."+group,name:"测试 Mod",local:"not_found",cloud:"unchecked"}))).flat();
    const png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
    window.thumbs=[];
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:10,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>cards.map(c=>c.path),
      CompletionQueuePaths:async()=>({cards}),
      CompletionCheck:async()=>({id:"example",rows}),
      ShareCardThumbnail:async path=>{window.thumbs.push(path);return png;},
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-add-files").click()
    loc("#completion-check").click()
    expect(loc("#completion-result-rows tr")).to_have_count(10)
    expect(loc("#completion-result-rows .completion-card-thumb img")).to_have_count(30)
    assert page.evaluate("thumbs.length") == 3
    loc("#completion-result-rows .completion-card-open").first.click()
    dialog = loc("#completion-cards-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator(".completion-card-tile")).to_have_count(3)
    expect(dialog.locator(".completion-card-tile-thumb img")).to_have_count(3)
    expect(loc("#completion-cards-count")).to_contain_text("3 / 3")
    dialog.locator("header button").click()
    expect(dialog).to_be_hidden()
    expect(dialog.locator(".completion-card-tile")).to_have_count(0)
    loc("#completion-view").select_option("card")
    expect(loc("#completion-result-rows tr")).to_have_count(30)
    expect(loc("#completion-result-rows .completion-card-thumb")).to_have_count(30)
    loc("#completion-result-rows .completion-card-open").first.click()
    expect(dialog).to_be_visible()
    expect(dialog.locator(".completion-card-tile")).to_have_count(1)
    dialog.locator("header button").click()
    assert page.evaluate("thumbs.length") == 3
    assert not errors, errors
    page.close()


def check_mod_cards_paged(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
    const cards=Array.from({length:180},(_,i)=>({name:"卡片"+i+".png",path:"D:/cards/"+i+".png",game:"kk",kind:"character"}));
    const row={id:"1",card:"卡片0.png",cardPath:"D:/cards/0.png",game:"kk",guid:"test.mod",
      name:"测试 Mod",local:"not_found",cloud:"unchecked"};
    const png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
    window.cardsCalls=[];
    window.thumbCalls=[];
    window.liveThumbs=new Set();
    const createURL=URL.createObjectURL.bind(URL), revokeURL=URL.revokeObjectURL.bind(URL);
    URL.createObjectURL=blob=>{
      const url=createURL(blob);
      if (blob.type==="image/png") liveThumbs.add(url);
      return url;
    };
    URL.revokeObjectURL=url=>{liveThumbs.delete(url);revokeURL(url);};
    window.go={desktop:{App:{
      CompletionIndex:async()=>({ready:true,count:10,configured:true,cloudReady:true}),
      CompletionChooseCards:async()=>cards.map(c=>c.path),
      CompletionQueuePaths:async()=>({cards}),
      CompletionCheck:async()=>({id:"example",revision:1,total:180,rows:[row]}),
      CompletionReportOverview:async()=>({counts:Object.fromEntries(cards.map(c=>[c.path,1])),next:0}),
      CompletionReportView:async()=>({page:0,groups:1,matches:180,selected:0,exportable:false,
        counts:{all:180,missing:180,available:0,cloud_available:0},scope:{all:180,missing:180},
        items:[{row,members:180,checked:0,cards:180,sample:["卡片0.png"],thumbs:cards.slice(0,3).map(c=>c.path)}]}),
      CompletionRowCards:async(id,revision,rowID,offset)=>{
        window.cardsCalls.push([id,revision,rowID,offset]);
        return {cards:cards.slice(offset,offset+60),total:cards.length,next:offset+60<cards.length?offset+60:0};
      },
      ShareCardThumbnail:async path=>{
        thumbCalls.push(path);
        if (thumbCalls.length===4) await new Promise(resolve=>window.finishThumb=resolve);
        return png;
      },
      ModRepositoryProgress:async()=>({})
    }}};
    """)
    page.goto(url, wait_until="networkidle")
    loc = page.locator
    loc('[data-module="completion"]').click()
    loc("#completion-add-files").click()
    loc("#completion-check").click()
    expect(loc("#completion-result-rows tr")).to_have_count(1)
    expect(loc("#completion-result-rows .completion-card-thumb img")).to_have_count(3)
    loc("#completion-result-rows .completion-card-open").click()
    dialog = loc("#completion-cards-dialog")
    expect(dialog).to_be_visible()
    tiles = dialog.locator(".completion-card-tile")
    page.wait_for_function("typeof window.finishThumb==='function'")
    for count in (60, 120, 180):
        if count > 60:
            loc("#completion-cards-more").click()
        expect(tiles).to_have_count(count)
        expect(loc("#completion-cards-count")).to_contain_text(f"{count} / 180")
    expect(loc("#completion-cards-more")).to_be_hidden()
    assert page.evaluate("window.cardsCalls") == [["example", 1, "1", i] for i in (0, 60, 120)]
    dialog.locator("header button").click()
    expect(tiles).to_have_count(0)
    page.evaluate("async()=>{finishThumb(); await new Promise(requestAnimationFrame)}")
    assert page.evaluate("[thumbCalls.length,liveThumbs.size]") == [4, 3]
    loc("#completion-result-rows .completion-card-open").click()
    for _ in range(2):
        loc("#completion-cards-more").click()
    for i in range(0, 180, 10):
        tiles.nth(i).scroll_into_view_if_needed()
        expect(tiles.nth(i).locator("img")).to_have_count(1)
    assert page.evaluate("new Set(thumbCalls).size > 96 && liveThumbs.size <= 96")
    assert dialog.locator(".completion-card-tile img").count() < 60
    page.keyboard.press("Escape")
    expect(tiles).to_have_count(0)
    assert page.evaluate("liveThumbs.size") <= 3
    loc("#completion-clear").click()
    loc('#completion-clear-dialog [value="clear"]').click()
    page.wait_for_function("liveThumbs.size===0")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    assets = partial(SimpleHTTPRequestHandler, directory=str(Path(__file__).resolve().parents[1]))
    with ThreadingHTTPServer(("127.0.0.1", 0), assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            url = f"http://127.0.0.1:{server.server_port}/"
            check_migration(browser, url)
            check_candidate_navigation(browser, url)
            check_paged_report(browser, url)
            check_retained_choices(browser, url)
            check_downloads(browser, url)
            check_partial_download(browser, url)
            check_cloud_feedback(browser, url)
            check_downloads(browser, url, custom=True)
            check_mod_cards(browser, url)
            check_mod_cards_paged(browser, url)
            check(browser, url)
            print("Completion checks passed")
        finally:
            browser.close()
            server.shutdown()
