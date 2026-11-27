(() => {
  const get = id => document.getElementById(id);
  const page = get("scenes-page");
  const choose = get("scene-choose");
  const analyze = get("scene-analyze");
  const extract = get("scene-extract");
  const exportJSON = get("scene-export");
  const picker = get("scene-file");
  const path = get("scene-path");
  const feedback = get("scene-feedback");
  const report = get("scene-report");
  const dialog = get("scene-dialog");
  const timeline = get("scene-timeline");
  const initialTimeline = timeline.textContent;
  const progressRow = get("scene-progress-row");
  const progressLabel = get("scene-progress-label");
  const progress = get("scene-progress");
  const api = window.onionDesktopApp;
  const nativeDrop = typeof window.runtime?.OnFileDrop === "function";
  const png = /\.png$/i;
  let selected, result;
  let busy = false;
  let hideProgress;

  function message(text = "") {
    feedback.textContent = text;
    feedback.hidden = !text;
  }

  function showDialog(title, text) {
    if (page.hidden || dialog.open) return;
    get("scene-dialog-title").textContent = title;
    get("scene-dialog-note").textContent = text;
    dialog.showModal();
  }

  function select(source, fromBrowser = false) {
    if (!source) return;
    selected = {path: source};
    path.textContent = source;
    result = undefined;
    report.value = fromBrowser ? "已从卡片浏览器接收场景卡。\n\n点击“分析场景”可查看场景结构、内嵌角色和依赖线索。" : "";
    timeline.textContent = initialTimeline;
    message();
    updateButtons();
  }

  function updateButtons() {
    choose.disabled = busy;
    analyze.disabled = busy || (!api?.SceneAnalyze && !selected);
    extract.disabled = busy || !api?.SceneExtractSelected;
    exportJSON.disabled = busy || !api?.SceneExport;
  }

  async function run(work, errorTitle) {
    if (busy) return;
    busy = true;
    updateButtons();
    try { await work(); }
    catch (error) { showDialog(errorTitle, error?.message || String(error)); }
    finally { busy = false; updateButtons(); }
  }

  function requireSource(exporting = false) {
    if (selected) return true;
    showDialog("提示", exporting ? "请先选择并分析场景卡。" : "请先选择场景卡。");
    return false;
  }

  async function analyzeSelected() {
    if (!api?.SceneAnalyze) {
      message("当前可预览界面。接入场景分析后，这里会显示 Timeline 信息和分析结果。");
      return;
    }
    const input = selected;
    result = undefined;
    message();
    report.value = "正在后台分析场景卡，界面仍可正常操作…";
    clearTimeout(hideProgress);
    progress.value = 0;
    progressLabel.textContent = "正在准备场景分析…";
    progressRow.hidden = false;
    let polling = false;
    let active = true;
    const timer = setInterval(async () => {
      if (polling || !api.SceneProgress) return;
      polling = true;
      try {
        const next = await api.SceneProgress();
        if (active && input===selected && next?.phase) {
          progress.value = next.current;
          progressLabel.textContent = next.phase + "  " + next.current + "%";
        }
      } catch {} finally { polling = false; }
    }, 150);
    try {
      const data = await api.SceneAnalyze(input.path);
      if (input!==selected) return;
      result = data;
      path.textContent = data.path;
      timeline.textContent = data.timeline;
      report.value = data.report;
      report.scrollTop = 0;
      return result;
    } catch (error) {
      if (input===selected) {
        report.value = "";
        timeline.textContent = initialTimeline;
        throw error;
      }
    } finally {
      active = false;
      clearInterval(timer);
      progress.value = 100;
      progressLabel.textContent = "场景分析完成  100%";
      hideProgress = setTimeout(() => { progressRow.hidden = true; }, 650);
    }
  }

  function drop(sources) {
    page.classList.remove("is-drop-active");
    if (busy) return;
    if (!Array.isArray(sources) || sources.length !== 1 || !png.test(sources[0])) {
      if (!api?.SceneIsCard) message("每次请拖入一张 PNG 场景卡。");
      return;
    }
    void run(async () => {
      const source = sources[0];
      if (api?.SceneIsCard && !(await api.SceneIsCard(source))) return;
      if (page.hidden) return;
      select(source);
      await analyzeSelected();
    }, "分析失败");
  }

  choose.addEventListener("click", async () => {
    if (!api?.SceneChooseCard) {
      picker.click();
      return;
    }
    await run(async () => select(await api.SceneChooseCard()), "无法选择场景卡");
    if (!page.hidden && !dialog.open) choose.focus();
  });
  picker.addEventListener("change", () => {
    if (picker.files.length) select(picker.files[0].name);
    picker.value = "";
  });
  analyze.addEventListener("click", () => {
    if (requireSource()) void run(analyzeSelected, "分析失败");
  });
  exportJSON.addEventListener("click", () => {
    if (!requireSource(true)) return;
    void run(async () => {
      const current = result || await analyzeSelected();
      if (!current) return;
      try {
        const target = await api.SceneChooseOutput(current.id, false);
        if (!target || current!==result) return;
        await api.SceneExport(current.id, target);
        if (current===result) showDialog("完成", "已导出：\n" + target);
      } catch (error) {
        showDialog("导出失败", error?.message || String(error));
      }
    }, "分析失败");
  });
  extract.addEventListener("click", () => {
    if (!requireSource()) return;
    const input = selected;
    void run(async () => {
      const output = await api.SceneExtractSelected(input.path);
      if (output.cancelled || input!==selected) return;
      const files = output.files || [];
      if (!files.length) {
        showDialog("没有可提取角色", "未发现可提取的内嵌角色卡。");
        return;
      }
      report.value = "已提取角色卡：\n" + files.join("\n");
      report.scrollTop = 0;
      message(output.warning);
      try { await api.ShareOpenFolder(output.folder); }
      catch (error) { message([output.warning,error?.message || String(error)].filter(Boolean).join(" ")); }
    }, "提取失败");
  });

  page.addEventListener("onion:scene-select", event => select(event.detail, true));
  page.addEventListener("onion:scene-drop", event => drop(event.detail));
  page.addEventListener("dragover", event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    if (!nativeDrop && !busy) page.classList.add("is-drop-active");
  });
  page.addEventListener("dragleave", event => {
    if (!page.contains(event.relatedTarget)) page.classList.remove("is-drop-active");
  });
  page.addEventListener("drop", event => {
    event.preventDefault();
    if (!nativeDrop && event.dataTransfer.files.length) drop(Array.from(event.dataTransfer.files, file => file.name));
  });
  updateButtons();
})();
