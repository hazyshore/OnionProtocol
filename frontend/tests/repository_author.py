"""Exercise the two author organization scopes with an isolated desktop bridge."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url, indexed):
    page = browser.new_page(viewport={"width": 1180, "height": 760})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(r"""
    const indexed = INDEX_COUNT;
    window.calls = [];
    const plan = (id, path) => {
      calls.push(id);
      const outputRoot = indexed ? "D:/game/Mods" : path;
      return {id,outputRoot,counts:{movable:1},items:[{id:0,name:"衣服",guid:"test.a",author:"示例作者",
        category:"Characters",status:"movable",source:"指定文件夹",relative:"a.zipmod",path,
        destination:outputRoot+"/Sideloader Modpack/示例作者/a.zipmod"}]};
    };
    const folder = (indexed ? "D:/game/Mods/" : "D:/下载/")+"新文件夹/".repeat(12)+"本次补全";
    const picks = ["",folder,"","D:/game/Mods/私人收藏/服装"];
    let enabled = true, rebuilt = false;
    window.go={desktop:{App:{
      Status:async()=>({revision:1,root:"D:/demo",found:0}),
      CardBrowserList:async()=>({cards:[],counts:{all:0},total:0,page:1,pages:1,revision:1}),
      ModRepositoryBrowsePage:async()=>{
        const file = enabled ? "a.zipmod" : "a.zi_mod";
        const row = {file,id:"test",name:"衣服",guid:"test.a",source:"KK Mods",sourceKey:"kk_mods",
          enabled,relative:file,path:"D:/game/Mods/"+file,toggleFile:enabled?"a.zi_mod":"a.zipmod"};
        return {sources:[],rows:indexed?[row]:[],total:indexed?1:0,page:0,limit:200,indexed};
      },
      ModRepositorySetEnabled:async(id,path,value)=>{calls.push([id,path,value]);enabled=value;return "kk"},
      ModRepositoryBuild:async()=>{rebuilt=true;return indexed},
      ModRepositorySources:async()=>indexed?[{key:"kk_mods",root:"D:/game/Mods",valid:indexed,label:"KK Mods"}]:[],
      ModRepositoryRules:async()=>({protected:[],sideloader:true,compatibility:true}),
      ModRepositoryChooseFolder:async()=>picks.shift(),
      ModRepositoryPlanFolder:async(path)=>plan(path===folder?"folder":"wrong",path),
      ModRepositoryPlan:async(kind,rules)=>{
        window.saved=structuredClone(rules);
        const p=plan("global","D:/game/Mods");
        if (!rebuilt) {
          p.counts.index_error=1;
          p.items.push({id:1,name:"旧文件",relative:"old.zipmod",path:"D:/game/Mods/old.zipmod",
            status:"index_error",reason:"原路径下找不到文件"});
        }
        return p;
      },
      ModRepositoryRevealPlanItem:async(id,index)=>calls.push("reveal "+id+" "+index),
      ModRepositoryPreviewEmptyFolders:async(root,rules)=>{
        window.cleanupRoot=root;
        return {id:"empty",folders:[folder+"/unused",folder+"/old"],warnings:[]}
      },
      ModRepositoryRemoveEmptyFolders:async(id,ids)=>{
        window.removed=[id,ids];
        return {count:ids.length,warnings:[]}
      },
      ModRepositoryApply:async(id)=>{calls.push("apply "+id);return {count:1}}
    }}};
    """.replace("INDEX_COUNT", str(indexed)))
    page.goto(url, wait_until="networkidle")
    page.set_default_timeout(4000)
    loc = page.locator
    loc('[data-module="repository"]').click()
    if indexed:
        loc('[data-mod-action="help"]').click()
        loc(".mod-help-question summary").filter(has_text="怎么切换").click()
        expect(loc("#mod-dialog-body")).to_contain_text(".zi_mod")
        loc("#mod-dialog-footer button").click()
        toggle = loc(".mod-status-action button")
        toggle.click()
        expect(loc("#mod-notice-body")).to_contain_text("a.zi_mod")
        loc("#mod-notice-footer").get_by_text("取消").click()
        assert page.evaluate("calls") == []
        for state, label in [(False, "禁用"), (True, "启用")]:
            toggle.click()
            loc("#mod-notice-footer").get_by_text("确认" + label).click()
            expect(loc("#mod-notice-title")).to_have_text("已" + label + " Mod")
            loc("#mod-notice-footer").get_by_text("确定").click()
            expect(toggle).to_have_text("禁用" if state else "启用")
        assert page.evaluate("calls.splice(0)") == [
            ["test", "D:/game/Mods/a.zipmod", False], ["test", "D:/game/Mods/a.zi_mod", True]]
    loc('[data-mod-action="author"]').click()
    scope = loc(".mod-author-scope")
    choose = scope.get_by_text("选择文件夹", exact=True)
    all_sources = scope.get_by_text("全部已索引来源", exact=True)
    apply = loc("#mod-workspace-footer .mod-primary")
    expect(apply).to_be_disabled()
    choose.click()
    assert page.evaluate("calls") == []
    choose.click()
    expect(apply).to_be_enabled()
    expect(loc(".mod-author-path")).to_contain_text("本次补全")
    scope.get_by_text("更换文件夹").click()
    expect(apply).to_be_enabled()
    assert page.evaluate("calls") == ["folder"]
    loc(".mod-plan-frame tbody tr").first.click()
    loc(".mod-plan-toolbar").get_by_text("在文件夹中显示").click()
    assert page.evaluate("calls.at(-1)") == "reveal folder 0"
    if indexed:
        loc(".mod-plan-settings input[type=checkbox]").first.uncheck()
        all_sources.click()
        expect(loc(".mod-plan-settings input[type=checkbox]").first).to_be_checked()
        expect(loc(".mod-author-path")).to_be_hidden()
        expect(loc(".mod-plan-frame")).to_contain_text("D:/game/Mods")
        assert page.evaluate("calls.at(-1)") == "global"
        expect(loc(".mod-plan-unavailable")).to_contain_text("已跳过 1 个文件")
        loc(".mod-plan-filters [data-status=index_error]").click()
        loc(".mod-plan-frame tbody tr").first.click()
        expect(loc(".mod-plan-toolbar").get_by_text("在文件夹中显示")).to_be_disabled()
        loc(".mod-plan-unavailable button").click()
        expect(loc(".mod-plan-unavailable")).to_be_hidden()
        loc(".mod-plan-settings summary").filter(has_text="保护文件夹").click()
        loc(".mod-protected-tools").get_by_text("选择并保护文件夹").click()
        expect(loc(".mod-protected-list")).to_contain_text("KK Mods · 私人收藏/服装")
        expect(apply).to_be_disabled()
        rule = loc(".mod-protected-tools input")
        rule.fill("../outside")
        rule.press("Enter")
        expect(loc(".mod-rule-feedback")).to_contain_text("相对路径")
        rule.fill("我的收藏")
        rule.press("Enter")
        scope.get_by_text("刷新预览").click()
        expect(apply).to_be_enabled()
        assert page.evaluate("saved.protected") == [
            {"source_key": "kk_mods", "path": "私人收藏/服装"},
            {"source_key": "all", "path": "我的收藏"}]
        scope.get_by_text("指定文件夹", exact=True).click()
        expect(loc(".mod-plan-settings input[type=checkbox]").first).not_to_be_checked()
        expect(loc(".mod-author-path")).to_contain_text("本次补全")
        expect(loc(".mod-plan-frame")).to_contain_text("D:/game/Mods/Sideloader Modpack/示例作者")
        expect(scope.get_by_text("打开目标目录")).to_be_visible()
    else:
        expect(all_sources).to_be_disabled()
        expect(scope.get_by_text("打开目标目录")).to_be_hidden()
        expect(loc(".mod-plan-frame")).to_contain_text("本次补全/Sideloader Modpack/示例作者")
    loc(".mod-plan-settings input[type=checkbox]").first.click()
    expect(apply).to_be_disabled()
    scope.get_by_text("刷新预览").click()
    expect(apply).to_be_enabled()
    for width in [1180, 760, 570]:
        page.set_viewport_size({"width": width, "height": 730})
        assert scope.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    apply.click()
    expect(loc("#mod-notice-body")).to_contain_text("本次补全")
    expect(loc("#mod-notice-body")).to_contain_text("D:/game/Mods" if indexed else "D:/下载")
    expect(loc("#mod-notice-body")).to_contain_text("Sideloader Modpack")
    loc("#mod-notice-footer").get_by_text("开始整理").click()
    expect(loc("#mod-notice-body")).to_contain_text("已处理 1 个 Mod")
    assert page.evaluate("calls.at(-1)") == "apply folder"
    expect(apply).to_be_disabled()
    loc("#mod-notice-footer button").last.click()
    scope.get_by_text("清理空文件夹",exact=True).click()
    expect(loc(".mod-empty-folders label")).to_have_count(2)
    assert page.evaluate("cleanupRoot.endsWith('本次补全')")
    remove = loc("#mod-dialog-footer").get_by_text("清理所选")
    expect(remove).to_be_disabled()
    loc(".mod-empty-folders input").first.check()
    remove.click()
    expect(loc("#mod-notice-body")).to_contain_text("删除选中的 1 个空文件夹")
    assert page.evaluate("window.removed") is None
    loc("#mod-notice-footer").get_by_text("确认清理").click()
    expect(loc("#mod-notice-body")).to_contain_text("已清理 1 个空文件夹")
    assert page.evaluate("window.removed")==["empty",[0]]
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            for count in [0, 10]:
                check(browser, f"http://127.0.0.1:{server.server_port}/", count)
            print("Mod author folder checks passed")
        finally:
            browser.close()
            server.shutdown()
