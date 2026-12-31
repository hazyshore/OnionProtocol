// Only localize the report labels authored by the desktop readers. File names,
// character names, plugin data, vectors and the underlying export stay verbatim.
(() => {
  const {text} = window.onionI18n;
  const enumFields = new Set(["性格", "社团", "敏感部位", "类型", "Parameter", "About", "KKEx"]);
  const sceneFields = new Set(["PNG", "场景卡", "游戏倾向", "首个对象类型", "分类", "存在 Timeline", "SFX", "分类置信度", "解析错误"]);
  const labels = new Set(["路径", "版本", "显示名", "昵称", "血型", "生日", "提问", "特点", "H 接受项", "字段", "大小"]);
  const names = new Set(["显示名", "昵称", "路径", "文件", "背景", "画框", "尾标", "插件数据", "块", "头信息", "角色依赖 GUID"]);
  function personality(value) {
    for (const [key, source] of Object.entries(window.onionI18n.personalityLabels)) {
      if (value === source) return window.onionI18n.t(key).replace(/^\d+ - /, "");
    }
    return text(value);
  }
  function lineText(line, separator) {
    const exact = text(line);
    if (!line.includes(" · ") && !line.includes("：") && !line.includes(" / ")) return exact;
    const object = /^- (.+?) (#\d+)：(.*) \[(可见|隐藏)\] (pos=.*)$/.exec(line);
    if (object) {
      const [, kind, id, name, state, position] = object;
      const label = text(kind);
      return "- " + label + " " + id + separator + (name === kind + " " + id ? label + " " + id : name)
        + " [" + text(state) + "] " + position;
    }
    // Translate the value separately only for fields containing built-in enums.
    const field = /^([^：]+?)：(.+)$/.exec(line);
    if (field) {
      const [, name, value] = field;
      if (sceneFields.has(name) || /^(Camera|Light|Folder|Character|Route|Item|Text) \//.test(name)) {
        const label = text(name);
        if (label !== name || /^[A-Za-z]+$/.test(name)) return label + separator + text(value);
      }
      if (exact !== line) return exact;
      if (names.has(name) || labels.has(name)) return text(name) + separator + value;
      if (name === "场景头解析失败" || name === "场景对象树解析失败") return text(name + "：") + " " + text(value);
    }
    const split = line.indexOf(" · ");
    if (split > 0) {
      const key = line.slice(0,split);
      const value = line.slice(split+3);
      if (enumFields.has(key) || labels.has(key)) {
        const rendered = key === "性格" ? personality(value)
          : enumFields.has(key) || value === "未读取" ? text(value) : value;
        return text(key) + " · " + rendered;
      }
    }
    return exact;
  }
  window.onionReportText = (value, plugin = false) => {
    if (!value || document.documentElement.lang === "zh-CN") return value || "";
    const separator = /^(zh|ja)/.test(document.documentElement.lang) ? "：" : ": ";
    return value.split("\n").map((line, index) => {
      if (plugin && !index) return line;
      const body = line.trimStart();
      if (!body || /^#\d+ /.test(body)) return line;
      let rendered = lineText(body, separator);
      if (body.startsWith("- ") && rendered === body) rendered = "- " + lineText(body.slice(2), separator);
      if (/^(Pupil IDs: |- Hair IDs: |(?:sub|accessories)=|\[\d+\] clothes=)/.test(body)) {
        rendered = body.replace(/(未解析|无)$/, text);
      }
      return line.slice(0, line.length-body.length) + rendered;
    }).join("\n");
  };
})();
