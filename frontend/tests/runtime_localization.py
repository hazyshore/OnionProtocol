"""Runtime localization checks using synthetic names and parser output only."""
import json
import re

from localization import Assets, ROOT, Thread, ThreadingHTTPServer, expect, sync_playwright


def check(browser, url):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""window.go = {desktop:{App:{
      SettingsActiveLanguage:async()=>"en-US",
      GameMenu:async()=>({root:"D:/游戏", targets:{main:"KK.exe"}, problem:"",
        settings:{width:1440,height:900,quality:1,display:0,fullScreen:false}}),
      GameShortcuts:async()=>({inventory:true, skipped:["我的插件.cfg"], rows:
        [1,2].map(i=>({kind:"KeyCode", plugin:"保存", section:"打开", name:"操作"+i,
          file:"中文.cfg",line:i,value:"F7",default:"F6"}))})
    }}}""")
    page.goto(url, wait_until="networkidle")
    page.locator('[data-module="launcher"]').click()
    page.locator("#gl-keys").click()
    expect(page.locator(".gl-row")).to_have_count(2)
    page.locator(".gl-row button").first.click()
    expect(page.locator("#gl-warning")).to_be_visible()
    page.keyboard.press("Escape")

    page.evaluate(r"""() => {
      const data = {
        report:"已读取角色卡\n路径 · D:/保存/打开.png\n显示名 · 关闭\n昵称 · 保存\n性格 · 理性的\n社团 · 归宅部\nKKEx · 存在",
        scene:"场景卡分析结果\n  文件：D:/中文/测试.png\n  场景卡：是\n  首个对象类型：Folder / 文件夹\n  轨道：3；关键帧：9；角色运动轨道：3\n  - Camera / 相机 #23：保存 [可见] pos=(0, 0, 0)",
        problem:"场景头解析失败：场景版本字符串长度异常：64",
        summary:"KKEx 版本 3 · 插件 22 个 · MaterialEditor 贴图 12 张"
      };
      for (const [name,value] of Object.entries(data)) {
        const el = document.createElement(name === "scene" ? "textarea" : "pre");
        el.id = "sample-" + name;
        el.readOnly = true;
        document.body.append(el);
        window.onionI18n.present(el, () => window.onionReportText(value));
      }
      const page = document.querySelector("#model-page");
      const recovery = window.onionPreviewRecovery({}, id=>document.getElementById("model-"+id), page);
      recovery.show({roots:[{game:"kks",path:"D:/保存",problem:"此目录是 KK 游戏目录，请选择 KKS 的根目录"}]},()=>{});
    }""")
    for lang in ("en-US", "zh-TW", "ja-JP", "ko-KR", "ru-RU", "zh-CN", "en-US"):
        page.evaluate("lang => window.onionI18n.activate(lang)", lang)
        folder = ROOT / "locales" / lang
        labels = json.loads((folder / "editor.json").read_text(encoding="utf-8"))
        report = page.locator("#sample-report").text_content()
        scene = page.locator("#sample-scene").input_value()
        assert "D:/保存/打开.png" in report and " · 保存" in report and " · 关闭" in report
        assert labels["editor.options.personality.29"].split(" - ")[-1] in report
        assert "D:/中文/测试.png" in scene and "保存 [" in scene and "9" in scene
        assert "64" in page.locator("#sample-problem").text_content()
        assert "22" in page.locator("#sample-summary").text_content()
        expect(page.locator("#model-root-issues code")).to_have_text("D:/保存")
        expect(page.locator("#gl-note")).to_contain_text("我的插件.cfg")
        expect(page.locator(".gl-row b").first).to_contain_text("保存")
        examples = page.evaluate("""() => [
          "未找到 KK 或 KKS 主程序，请选择游戏安装目录", "此配置只支持单键",
          "缺少必需目录 mods、abdata。无法读取子目录 UserData",
          "请选择包含 Koikatu.exe 或 Koikatsu.exe 的游戏根目录",
          "FTP 续传失败，需要重新下载", "未找到模型资源包", "动作关键帧损坏",
          "已检查 6 张 PNG，识别 4 张卡片", "D:/卡片/测试.png · 无法识别卡片",
          "备份失败：EACCES", "角色卡数据被截断，仅可查看，无法保存或转换。"
        ].map(window.onionI18n.text)""")
        assert all(item and not re.search(r"\{v\d+\}", item) for item in examples), lang
        assert "D:/卡片/测试.png" in examples[-3] and "EACCES" in examples[-2]
        assert "Koikatu.exe" in examples[3] and "Koikatsu.exe" in examples[3]
        if lang in ("en-US", "ko-KR", "ru-RU"):
            checks = [report, scene, *examples]
            for selector in ["#gl-duplicates", "#gl-groups", "#model-root-issues span",
                             "#sample-problem", "#sample-summary"]:
                checks.append(page.locator(selector).text_content())
            for s in checks:
                s = re.sub(r"D:/\S+| · (保存|关闭)|保存 \[", "", s)
                assert not re.search("[一-龥]", s), (lang, s)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(headless=True)
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Runtime localization checks passed")
        finally:
            browser.close()
            server.shutdown()
