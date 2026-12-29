(() => {
  const bar = document.createElement("div");
  bar.id = "mod-index-notice";
  bar.setAttribute("role", "status");
  bar.setAttribute("aria-live", "polite");
  bar.setAttribute("aria-atomic", "true");
  // The parts library is a modal dialog. A manual popover can show the
  // update over it without moving focus or closing any editor.
  const popover = typeof bar.showPopover === "function";
  if (popover) bar.popover = "manual";
  else bar.hidden = true;
  const title = document.createElement("strong");
  const summary = document.createElement("span");
  bar.append(title, summary);
  document.body.append(bar);
  let timer;
  window.runtime?.EventsOn?.("onion:mods-indexed", (update) => {
    if (!update?.label) return;
    const { label, added, replaced, removed, invalid, failed } = update;
    if (!failed) window.dispatchEvent(new CustomEvent("onion:mods-indexed", { detail: update }));
    const counts = [[added, "新增"], [replaced, "更新"], [removed, "移除"], [invalid, "读取失败"]]
      .filter(([n]) => n > 0).map(([n, text]) => text + " " + n);
    bar.toggleAttribute("data-warning", failed || invalid > 0);
    title.textContent = failed ? "Mod 索引更新失败" : "Mod 索引已自动更新";
    summary.textContent = [label, ...(failed ? ["请查看运行日志"] : counts)].join(" · ");
    if (popover) {
      if (!bar.matches(":popover-open")) bar.showPopover();
    } else bar.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (popover) bar.hidePopover();
      else bar.hidden = true;
    }, 10000);
  });
})();
