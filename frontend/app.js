(() => {
  const get = id => document.getElementById(id);
  const page = get("cards-page");
  const api = window.onionDesktopApp;
  const grid = get("grid");
  const results = get("results");
  const easeOut = "cubic-bezier(.18,.8,.2,1)";
  const pathBar = get("rb-location-tools");
  const pager = get("rb-pager");
  const prevPage = get("rb-page-up"), nextPage = get("rb-page-down");
  let pageMotion;
  const inspector = get("inspector");
  const detailOpen=()=>inspector.classList.contains("is-open");
  const pinKey="onion.cards.openDetailsOnStartup";
  const viewKey="onion.cards.lastView.v1";
  let savedView, pendingFolder="";
  let pinned=false;
  try { pinned=localStorage.getItem(pinKey)==="1"; } catch {}
  // Bulk selections store offsets in the current strip. Only materialize a
  // complete card when a command needs more than its ID or summary columns.
  const selected = new Map();
  const transferLimit = 4096; // Windows drag and clipboard only.
  function selectedCard(value, view = viewport) {
    return typeof value === "number" ? stripCard(view, value) : value;
  }
  const firstSelected = () => selectedCard(selected.values().next().value);
  function* selectedCards() {
    for (const value of selected.values()) yield selectedCard(value);
  }
  const expanded = new Set(["."]);
  const kinds = {character:"角色卡", coordinate:"服装卡", scene:"场景卡"};
  const sortNames = {name:"按文件名", modified:"按修改时间", size:"按文件大小"};
  const density = get("rb-density");
  const sizeHint = get("rb-density-value");
  let densityFrame=0, hintTimer, zoomAnchor;
  let scan = {root:"", revision:-1};
  let listing = {cards:[], counts:{}, page:1, pages:1, total:0};
  let folders = [];
  let filter = "all";
  let folder = "";
  let sort = "name";
  let descending = false;
  let recursive = false;
  let multiple = false;
  let focusedCard;
  let anchor;
  let request = 0;
  let cardTabs, initialState;
  let viewport;
  let paintFrame;
  let resolveTimer;
  let filterRefreshAt = 0;
  let selectionRequest = 0;
  let pollTimer;
  let searchTimer;
  let sidebarWidth = 246;
  const lightbox = get("rb-lightbox");
  const fullImage = get("rb-full-image");
  let imageIndex = -1;
  let imageRequest = 0;
  let contextFile = "";
  let contextFolder = "";
  let contextCard;
  let clipboardCheck = 0;
  let clipboardWrite = null, pasting = false;
  let folderPreferences = {marks:{}, recent:[]};
  const gameFolderLabels = new Map();
  let refreshGameLabels = true, gameRequest;
  let duplicateGroups = [];
  const duplicateByID = new Map();
  let showingDuplicates = false;
  let copiesOnly = false;
  let previousListing;
  let tagSettings = {counts:{}, groups:[], favorites:[], tagged:0};
  let selectedTagGroup = "all";
  let tagUI, tagRule = {}, tagRefresh = 0, deferredRefresh = false;
  const hasRule = () => !!(tagRule.untagged || tagRule.include?.length || tagRule.exclude?.length);
  let ratingFilter = "";
  let genderFilter = "";
  const genders={female:"女性",male:"男性",unknown:"未识别"};
  function queryFilter(){
    if(!genderFilter && !ratingFilter && !hasRule())return filter;
    const rule=filter.startsWith("tag:")?{base:"all",include:[filter.slice(4)]}:{...tagRule,base:filter};
    return "tags:"+JSON.stringify({...rule,rating:ratingFilter,gender:genderFilter});
  }
  let treeNodes = new Map();
  let springTimer;
  let undoMoveID;

  const media = (kind, card) => `/media/${kind}/${encodeURIComponent(card.id)}`;
  const currentName = (root = scan.root) => root.split(/[\\/]/).filter(Boolean).at(-1) || root;
  const filename = card => card.file.split("/").at(-1);
  function absolute(relative = "", base = scan.root) {
    const divider = relative.indexOf("|");
    if (divider !== -1) { base = relative.slice(0, divider); relative = relative.slice(divider + 1); }
    const root = base.replace(/[\\/]+$/, "");
    if (!root) return "";
    return relative && relative !== "." ? `${root}\\${relative.replaceAll("/", "\\")}` : base;
  }
  const cardPath = card => absolute(card.file, card.root || scan.root);
  const folderName = key => {
    const path = absolute(key);
    return currentName(path);
  };
  const selectedIDs = () => [...selected.keys()];
  const cardTile = id => grid.querySelector(`[data-id="${CSS.escape(id || "")}"]`);
  const registeredRoot = key => key === "." || key.endsWith("|.");
  const folderPathKey = path => path.replaceAll("\\", "/").toLowerCase();
  const folderPrefix = row => scan.roots?.length ? (row.root || scan.roots[0])+"|" : "";

  // Persist just the active main-window query, never a tab's selected IDs,
  // search text or virtual grid. Keep the root even for single-root views.
  function rememberView() {
    if (window.onionCardWindow || scan.revision < 0 || showingDuplicates || filter === "tags") return;
    const key = folder && !folder.includes("|") ? scan.root+"|"+folder : folder;
    const raw = JSON.stringify({folder:key,filter,genderFilter,ratingFilter,tagRule,recursive,sort,descending,density:density.valueAsNumber});
    if (raw === savedView) return;
    try { localStorage.setItem(viewKey, raw); savedView = raw; } catch {}
  }

  function restoreLastView() {
    let state;
    try {
      savedView = localStorage.getItem(viewKey);
      state = JSON.parse(savedView);
    } catch { return; }
    if (!state || typeof state !== "object") return;
    if(Number.isInteger(state.density) && state.density>=0 && state.density<=Number(density.max))density.valueAsNumber=state.density;
    const key = typeof state.folder === "string" ? state.folder : "";
    const [base,relative,extra] = key.split("|");
    const roots = scan.roots?.length ? scan.roots : [scan.root];
    const root = roots.find(path => path && folderPathKey(path) === folderPathKey(base));
    if (root && relative && extra === undefined && !relative.includes("\\") &&
        (relative === "." || relative.split("/").every(name => name && name !== "." && name !== ".."))) {
      pendingFolder = scan.roots?.length ? root+"|"+relative : relative;
    }
    const rule = state.tagRule || {};
    const tags = names => Array.isArray(names) ? names.filter(name => typeof name === "string" && name) : [];
    applyView({
      folder:pendingFolder,
      filter:typeof state.filter === "string" && (Object.hasOwn(kinds,state.filter) ||
        ["kk","kks"].includes(state.filter) || /^tag:.+/.test(state.filter)) ? state.filter : "all",
      genderFilter:typeof state.genderFilter === "string" ? state.genderFilter : "",
      ratingFilter:typeof state.ratingFilter === "string" && /^(?:[0-5]|[1-4]\+)$/.test(state.ratingFilter) ? state.ratingFilter : "",
      tagRule:{include:tags(rule.include),exclude:tags(rule.exclude),any:rule.any===true,untagged:rule.untagged===true},
      recursive:state.recursive===true,sort:typeof state.sort === "string" ? state.sort : "name",descending:state.descending===true
    });
  }
  const favoriteFolders = () => Object.values(folderPreferences.marks).filter(mark => mark.favorite).map(mark => mark.path).slice(0, 12);
  const parentFolderKey = card => scan.roots?.length ? `${card.root || scan.root}|${parentOf(card.file)}` : parentOf(card.file);

  function parentOf(file) {
    const index = file.lastIndexOf("/");
    return index < 0 ? "." : file.slice(0, index);
  }

  function tell(text) { get("rb-feedback").textContent = text; }

  async function run(action) {
    try { await action(); }
    catch (error) { tell(error?.message || String(error)); }
  }

  function showDialog(title, text) {
    get("rb-dialog-title").textContent = title;
    get("rb-dialog-text").textContent = text;
    if (!get("rb-dialog").open) get("rb-dialog").showModal();
  }

  function showToolEntry(title) {
    showDialog(title, "此入口目前提供界面预览。");
  }

  // Keep the full scroll range, but only mount the rows near the viewport.
  // The server sends compact size runs for the sorted, filtered result.
  function resetViewport(restore) {
    stopPaging();
    clearTimeout(resolveTimer);
    releaseGrid();
    grid.style.height = "0px";
    results.scrollTop = 0;
    const strip = !showingDuplicates && listing.strip;
    const local = showingDuplicates || (!strip && !listing.layout?.length && !(listing.pages > 1));
    const total = local ? listing.cards.length : listing.total;
    const size = Math.max(1, listing.cards.length);
    viewport = {
      total, size, local, strip, pages:new Map([[0, listing.cards]]), pending:new Map(),
      rows:new Map(), starts:[], widths:new Uint16Array(total), positions:new WeakMap(),
      query:listing.query, revision:listing.revision, restore, folders:listing.folders, root:scan.root, layout:listing.layout
    };
    listing.cards.forEach((card, i) => viewport.positions.set(card, i));
    if (lightbox.open) {
      imageIndex = strip ? strip.ids.indexOf(lightbox.dataset.id) : listing.cards.findIndex(c => c.id === lightbox.dataset.id);
      if (imageIndex < 0) lightbox.close();
      else updateImagePosition();
    }
    anchor = null;
    adjustDensity();
  }

  // The bridge sends the sorted columns once. Expand only the visible window
  // into objects, so even random jumps do not wait for a page round trip.
  function stripCard(view, i) {
    const s = view.strip;
    const dir = view.folders[s.dirs[i]];
    const name = s.names[i];
    const file = dir.path === "." ? name : dir.path + "/" + name;
    let lo = 0, hi = view.layout.length / 3 - 1;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (view.layout[mid * 3] <= i) lo = mid + 1;
      else hi = mid;
    }
    const id = s.ids[i];
    const card = {id, name:name.slice(0, -4), file, root:dir.root || view.root,
      kind:s.kinds[i], game:s.games[i], tags:s.tags?.[id], rating:s.ratings?.[id]||0, bytes:s.sizes[i], modified:s.modified[i],
      width:view.layout[lo*3+1], height:view.layout[lo*3+2]};
    view.positions.set(card, i);
    return card;
  }

  function stripPage(view, number) {
    const from = number * view.size;
    const cards = [];
    for (let i = from; i < Math.min(from + view.size, view.total); i++) cards.push(stripCard(view, i));
    view.pages.set(number, cards);
    return cards;
  }

  function capturePosition() {
    const view = viewport;
    if (!view?.stride || !view.total || !results.scrollTop) return;
    const top=galleryTop(view);
    const row = Math.floor(Math.max(0, top - 12) / view.stride);
    const index = view.starts[row];
    if (index == null) return;
    const id = view.strip?.ids[index] || view.pages.get(Math.floor(index / view.size))?.[index % view.size]?.id;
    return {index, id, fraction:(top - 12) / view.stride - row};
  }

  function rowForIndex(view, index) {
    let lo = 0, hi = view.starts.length - 1;
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      if (view.starts[mid] <= index) lo = mid;
      else hi = mid - 1;
    }
    return lo;
  }

  // Animate deliberate layout changes only. Scrolling and index updates
  // recycle rows without measuring or animating their contents.
  function visibleTiles() {
    const bounds = results.getBoundingClientRect();
    const tiles = new Map();
    for (const tile of grid.querySelectorAll(".rb-tile")) {
      const box = tile.getBoundingClientRect();
      if (box.bottom > bounds.top && box.top < bounds.bottom) tiles.set(tile.dataset.id, {tile:tile.parentElement,box});
    }
    return tiles;
  }

  function animateDensity(before) {
    for (const [id,{tile,box}] of visibleTiles()) {
      const previous = before.get(id)?.box;
      if (!previous || !box.width || !box.height) continue;
      const x = previous.left-box.left, y = previous.top-box.top;
      const first = `translate(${x}px,${y}px) scale(${previous.width/box.width},${previous.height/box.height})`;
      tile.animate([{transform:first,transformOrigin:"top left"},{transform:"none",transformOrigin:"top left"}],
        {duration:225,easing:easeOut});
    }
  }

  function adjustDensity() {
    const view = viewport;
    if (!view || grid.hidden) return;
    const available = grid.clientWidth - 6;
    if (available < 1) return;
    const level=density.valueAsNumber;
    const heightLimit=Math.max(200,innerHeight-230);
    if (view.available === available && view.density === level && view.heightLimit===heightLimit) {
      schedulePaint();
      return;
    }
    const resizing=view.density!=null && view.density!==level;
    const before = resizing && !density.matches(":active") ? visibleTiles() : null;
    stopPaging();
    const top = Math.max(0, galleryTop(view) - 12);
    const first = view.stride ? view.starts[Math.floor(top / view.stride)] || 0 : 0;
    if(resizing && (zoomAnchor?.view!==view || zoomAnchor.selected!==focusedCard)){
      const selectedIndex=selected.size===1?view.positions.get(firstSelected()):undefined;
      const selectedTop=selectedIndex==null?-1:rowForIndex(view,selectedIndex)*view.stride-top;
      const keepSelected=selectedTop>=0 && selectedTop+view.stride/2<galleryHeight();
      zoomAnchor={view,selected:focusedCard,index:keepSelected?selectedIndex:first,offset:keepSelected?selectedTop:0};
    }
    const focus = document.activeElement?.dataset.id;
    view.available = available;
    view.density=level;
    view.heightLimit=heightLimit;
    const scenes = view.local ? listing.cards.filter(card => card.kind === "scene").length : listing.scenes || 0;
    const landscape=scenes>0 && scenes===view.total;
    const mixed=scenes>0 && !landscape;
    // Size by pixels, not a fixed column count. Equal ratios keep the
    // slider responsive at both ends, even with both sidebars open.
    const ratio=landscape?16/9:252/352;
    const minHeight=landscape?54:78;
    const maxHeight=Math.max(minHeight,Math.min(landscape?300:mixed?400:470,heightLimit,Math.floor(available/ratio)));
    const height=Math.round(minHeight*Math.pow(maxHeight/minHeight,level/Number(density.max)));
    const gap=Math.max(6,Math.min(16,Math.round(height/14)));
    const compact=height<(landscape?80:132);
    page.style.setProperty("--rb-thumb-height", `${height}px`);
    grid.style.setProperty("--rb-tile-gap",gap+"px");
    grid.toggleAttribute("data-compact",compact);
    const size=mixed?`高 ${height} px`:`${Math.round(height*ratio)} × ${height} px`;
    sizeHint.value=size;
    density.title=size+" · 双击恢复默认大小";
    density.setAttribute("aria-valuetext",size);
    get("rb-thumb-smaller").disabled=level===Number(density.min);
    get("rb-thumb-larger").disabled=level===Number(density.max);

    // Compact tiles have a single caption line instead of the 46px footer.
    view.stride=height+(compact?20:46)+gap+4;
    view.gap=gap;
    view.starts = [];
    let used = 0, run = 0;
    for (let i = 0; i < view.total; i++) {
      let measured;
      if (view.local) {
        const card = listing.cards[i];
        measured = card.height > 0 ? card.width / card.height : card.kind === "scene" ? 16/9 : 1/1.42;
      } else if (listing.layout?.length) {
        while (listing.layout[run] <= i) run += 3;
        measured = listing.layout[run + 1] / listing.layout[run + 2];
      }
      // Reserve a standard portrait slot until the PNG header is known.
      const aspect = Number.isFinite(measured) && measured > 0 ? Math.max(.18, Math.min(4.8, measured)) : 252 / 352;
      const tileWidth = Math.min(available,Math.max(56,Math.round(height*aspect)));
      if (!used || used + gap + tileWidth > available) {
        view.starts.push(i);
        used = 0;
      }
      used += (used ? gap : 0) + tileWidth;
      view.widths[i] = tileWidth;
    }
    releaseGrid();
    // A single column of 75k large cards exceeds WebView's layout height.
    // Compress only the scrollbar; rendered cards keep their full pixel size.
    view.extent=view.starts.length*view.stride+8;
    view.track=Math.min(view.extent,16_000_000);
    grid.style.height=view.track+"px";
    grid.style.overflow=view.extent>view.track?"clip":"";
    view.scale=scrollScale(view,galleryHeight());
    if (view.restore && view.total) {
      const pos = view.restore;
      const match = view.strip ? view.strip.ids.indexOf(pos.id) : listing.cards.findIndex(c => c.id === pos.id);
      const index = match >= 0 ? match : Math.min(pos.index, view.total - 1);
      setGalleryTop(view,(rowForIndex(view, index) + pos.fraction) * view.stride + 12);
      view.restore = null;
    } else if (resizing && view.total) {
      const row=rowForIndex(view,zoomAnchor.index);
      setGalleryTop(view,row?row*view.stride+12-Math.min(zoomAnchor.offset,Math.max(0,galleryHeight()-view.stride)):0);
    } else if (first) setGalleryTop(view,rowForIndex(view,first)*view.stride+12);
    paintRows();
    if (before) animateDensity(before);
    if (focus) cardTile(focus)?.focus({preventScroll:true});
  }

  function schedulePaint() {
    if (paintFrame) return;
    paintFrame = requestAnimationFrame(() => { paintFrame = 0; paintRows(); });
  }

  async function loadCards(view, number) {
    if (view.pages.has(number)) return view.pages.get(number);
    if (view.strip) return stripPage(view, number);
    if (view.pending.has(number)) return view.pending.get(number);
    const task = fetchPage(number + 1, view.query).then(response => {
      if (viewport !== view || !response || response.revision !== view.revision) return;
      if (response.total !== view.total || response.page !== number + 1) {
        if (view.query === listing.query && !view.refreshing) {
          view.refreshing = true;
          void run(() => reload());
        }
        return;
      }
      response.cards.forEach((card, i) => view.positions.set(card, number * view.size + i));
      view.pages.set(number, response.cards);
      schedulePaint();
      return response.cards;
    }).finally(() => view.pending.delete(number));
    view.pending.set(number, task);
    return task;
  }

  function scheduleResolution(view, delay = 0) {
    if (!view || view.resolving || !api?.ResolveBrowserCards || !grid.querySelector('[data-kind="pending"]')) return;
    clearTimeout(resolveTimer);
    resolveTimer = setTimeout(() => run(() => resolveTiles(view)), delay);
  }

  async function resolveTiles(view) {
    if (view !== viewport || page.hidden || view.resolving) return;
    const pending = Array.from(grid.querySelectorAll('.rb-tile[data-kind="pending"]'));
    if (!pending.length) return;
    const center = (galleryTop(view) + galleryHeight() / 2) / view.stride;
    const distance = tile => tile.dataset.id === view.clicked ? -1 : Math.abs(Number(tile.closest(".rb-grid-row").dataset.row) + .5 - center);
    pending.sort((a,b) => distance(a) - distance(b));
    view.resolving = true;
    try {
      const batch = await api.ResolveBrowserCards(view.revision, pending.slice(0,256).map(tile => tile.dataset.id));
      if (view !== viewport || !batch) return;
      const resolved = new Map(batch.map(card => [card.id,card]));
      for (const tile of pending) {
        const card = resolved.get(tile.dataset.id);
        if (!tile.isConnected || !card || card.kind === "pending") continue;
        const index = Number(tile.dataset.index);
        const chunk = view.pages.get(Math.floor(index / view.size));
        if (!chunk || chunk[index % view.size].id !== card.id) continue;
        card.tags = chunk[index % view.size].tags;
        card.rating = chunk[index % view.size].rating;
        chunk[index % view.size] = card;
        view.positions.set(card,index);
        const oldEntry = tile.parentElement;
        oldEntry.replaceWith(makeEntry(card, view.widths[index]));
        recycleEntry(oldEntry);
        if (view.clicked === card.id) {
          view.clicked = null;
          if (kinds[card.kind]) await chooseCard(card,cardTile(card.id));
        }
      }
    } finally {
      view.resolving = false;
      if (view === viewport && scan.revision === view.revision) scheduleResolution(view, 45);
    }
  }

  // The path bar is sticky inside the scroll surface. Its height is part of
  // the scroll extent, but not part of the visible area used for paging.
  function galleryHeight() {
    return Math.max(1, results.clientHeight - pathBar.offsetHeight);
  }

  function scrollScale(view,height){
    return view.extent>view.track?(view.extent-height)/(view.track-height):1;
  }
  function galleryTop(view){
    return results.scrollTop*(view.scale||1);
  }
  function setGalleryTop(view,top){
    results.scrollTop=top/view.scale;
  }
  function revealTile(view,index,id){
    let tile=cardTile(id);
    if(!tile || view.scale>1){
      const y=rowForIndex(view,index)*view.stride;
      const top=galleryTop(view);
      const room=Math.max(0,galleryHeight()-view.stride);
      setGalleryTop(view,Math.max(y-room,Math.min(y,top)));
      paintRows();
      tile=cardTile(id);
    }
    if(view.scale===1)tile?.scrollIntoView({block:"nearest",inline:"nearest"});
    return tile;
  }

  function pageMetrics(view, height) {
    const step = Math.floor(Math.max(0,height-8)/view.stride)*view.stride || Math.max(1,height-20);
    const limit = Math.max(0,view.extent-height);
    const last = Math.ceil(limit/step);
    const top=galleryTop(view);
    const index = limit-top<view.scale ? last : Math.min(last-1,Math.floor((top+view.scale)/step));
    return {step,limit,last,index};
  }

  function updatePager(view,height) {
    const {limit,last,index} = pageMetrics(view,height);
    if (pager.hidden !== !last) pager.hidden = !last;
    if (!last) return;
    const next = `${index+1} / ${last+1}`;
    const label = get("rb-page-position");
    if (label.textContent !== next) {
      label.textContent = next;
      if (pageMotion) {
        label.animate([{opacity:.45,transform:`translateY(${pageMotion.direction*5}px)`},{opacity:1,transform:"none"}],
          {duration:160,easing:easeOut});
      }
    }
    const top = galleryTop(view);
    if (prevPage.disabled !== (top < 1)) prevPage.disabled = top < 1;
    if (nextPage.disabled !== (limit-top < view.scale)) nextPage.disabled = limit-top < view.scale;
  }

  function stopPaging() {
    if (!pageMotion) return;
    cancelAnimationFrame(pageMotion.frame);
    pageMotion = null;
  }

  function turnPage(direction) {
    if (!viewport?.starts.length || grid.hidden) return;
    const {step,limit} = pageMetrics(viewport,galleryHeight());
    const from = galleryTop(viewport);
    const base = pageMotion?.to ?? from;
    const index = direction > 0 ? Math.floor((base+viewport.scale)/step)+1 : Math.ceil((base-viewport.scale)/step)-1;
    const to = Math.max(0, Math.min(limit, index*step));
    if (to === base) return;
    stopPaging();
    if (Math.abs(to-from) > 2*step) {
      setGalleryTop(viewport,to);
      return;
    }
    const started = performance.now();
    const move = pageMotion = {to,direction};
    function advance(now) {
      const t = Math.min(1, Math.max(0,(now-started)/255));
      setGalleryTop(viewport,from + (to-from)*(1-(1-t)**3));
      if (t<1) move.frame = requestAnimationFrame(advance);
      else pageMotion = null;
    }
    move.frame = requestAnimationFrame(advance);
  }
  prevPage.onclick = () => turnPage(-1);
  nextPage.onclick = () => turnPage(1);
  function manualScroll(){stopPaging();zoomAnchor=null}
  results.addEventListener("wheel",manualScroll,{passive:true});
  results.addEventListener("pointerdown",manualScroll,{capture:true});
  new ResizeObserver(()=>{
    results.style.setProperty("--rb-path-height",pathBar.offsetHeight+"px");
    schedulePaint();
  }).observe(pathBar);

  function paintRows() {
    const view = viewport;
    if (!view?.starts.length || page.hidden || grid.hidden) {
      pager.hidden = true;
      return;
    }
    const height = galleryHeight();
    view.scale=scrollScale(view,height);
    updatePager(view,height);
    const scroll=galleryTop(view);
    const shift=Math.round(scroll-results.scrollTop);
    const top = Math.max(0, scroll - 12);
    const start = Math.max(0, Math.floor(top / view.stride) - 2);
    const end = Math.min(view.starts.length, Math.ceil((top + height) / view.stride) + 2);
    const low = Math.floor(view.starts[start] / view.size);
    const high = Math.floor(((view.starts[end] ?? view.total) - 1) / view.size);
    for (const [row, line] of view.rows) {
      if (row >= start && row < end) continue;
      recycleRow(line);
      view.rows.delete(row);
    }
    for (const number of view.pages.keys()) {
      if (number && (number < low - 2 || number > high + 2)) view.pages.delete(number);
    }
    if (view.strip) {
      for (let n = low; n <= high; n++) if (!view.pages.has(n)) stripPage(view,n);
    } else {
      for (let n = low; n <= high && view.pending.size < 3; n++) {
        if (!view.pages.has(n) && !view.pending.has(n)) void run(() => loadCards(view, n));
      }
    }
    // Insert backwards so existing rows keep their DOM nodes and tab order.
    let next = null;
    for (let row = end - 1; row >= start; row--) {
      const from = view.starts[row], to = view.starts[row + 1] ?? view.total;
      const a = Math.floor(from / view.size), b = Math.floor((to - 1) / view.size);
      const ready = view.pages.has(a) && view.pages.has(b);
      const previous = view.rows.get(row);
      const rowTop=12+row*view.stride-shift;
      if(previous && view.scale>1)previous.style.top=rowTop+"px";
      if (previous && (!ready || !previous.hasAttribute("aria-busy"))) { next = previous; continue; }
      if (previous) recycleRow(previous);
      const line = rowPool.pop() || document.createElement("div");
      line.className = "rb-grid-row";
      line.dataset.row = row;
      if (!ready) line.setAttribute("aria-busy", "true");
      else line.removeAttribute("aria-busy");
      const visible = (row + 1) * view.stride > top && row * view.stride < top + height;
      line.style.top = rowTop+"px";
      let occupied=(to-from-1)*view.gap;
      for (let i = from; i < to; i++) {
        occupied+=view.widths[i];
        const tile = ready ? makeEntry(view.pages.get(Math.floor(i / view.size))[i % view.size],view.widths[i],visible) : document.createElement("span");
        if (!ready) {
          tile.className = "rb-loading-tile";
          tile.textContent = String(i + 1);
          tile.style.width = `${view.widths[i]}px`;
        }
        line.append(tile);
      }
      // Keep large cards together instead of pushing two tiles to opposite edges.
      const sparse=view.available-occupied>(to-from)*view.gap*2;
      line.dataset.justify=sparse && (row<view.starts.length-1 || view.starts.length===view.total)
        ?"center":String(row<view.starts.length-1 && to-from>1);
      grid.insertBefore(line, next);
      view.rows.set(row, line);
      next = line;
    }
    scheduleResolution(view);
  }

  function makeFolder(row) {
    const node = document.createElement("div");
    node.className = "rb-folder-node";
    const wrapper = document.createElement("div");
    wrapper.className = "rb-folder-row";
    wrapper.dataset.open = String(expanded.has(row.path));
    const arrow = document.createElement("button");
    arrow.type = "button";
    arrow.className = "rb-folder-arrow";
    const pointer = document.createElement("span");
    pointer.className = "rb-folder-chevron";
    pointer.textContent = "▸";
    pointer.setAttribute("aria-hidden", "true");
    arrow.append(pointer);
    arrow.disabled = !row.children.length;
    arrow.setAttribute("aria-label", `${expanded.has(row.path) ? "折叠" : "展开"} ${row.name}`);
    arrow.setAttribute("aria-expanded", String(expanded.has(row.path)));
    arrow.onclick = () => {
      const before = getComputedStyle(pointer).transform;
      if (expanded.has(row.path)) expanded.delete(row.path);
      else expanded.add(row.path);
      renderFolders();
      const next = get("rb-folders").querySelector(`[data-folder-id="${CSS.escape(row.path)}"] .rb-folder-arrow`);
      next?.focus({preventScroll:true});
      const chevron = next?.firstElementChild;
      if (chevron) {
        const branch = next.closest(".rb-folder-node").querySelector(":scope > .rb-folder-children");
        branch?.animate([{opacity:.4,transform:"translateY(-5px)"},{opacity:1,transform:"none"}],{duration:180,easing:easeOut});
        chevron.animate([{transform:before}, {transform:getComputedStyle(chevron).transform}], {
          duration:128, easing:"cubic-bezier(.215, .61, .355, 1)"
        });
      }
    };
    wrapper.dataset.folderId = row.path;
    const select = document.createElement("button");
    select.type = "button";
    select.className = "rb-tree-row drop-feedback";
    select.classList.toggle("active", folder === row.path);
    select.setAttribute("aria-pressed", String(folder === row.path));
    select.title = absolute(row.path);
    const mark = folderPreferences.marks[folderPathKey(select.title)];
    if (mark?.text_color || mark?.bg_color) {
      select.dataset.marked = "";
      if (mark.text_color) select.style.setProperty("--folder-text", mark.text_color);
      if (mark.bg_color) select.style.setProperty("--folder-background", mark.bg_color);
    }
    const label = document.createElement("span");
    const icon = document.createElement("i");
    const name = document.createElement("span");
    const count = document.createElement("span");
    icon.className = "rb-folder-icon";
    icon.setAttribute("aria-hidden", "true");
    name.className = "rb-folder-name";
    name.textContent = mark?.favorite ? `★ ${row.name}` : row.name;
    count.textContent = (recursive ? row.total : row.count).toLocaleString();
    count.title = `当前文件夹 ${row.count.toLocaleString()} 张，含子文件夹 ${row.total.toLocaleString()} 张`;
    label.append(icon, name);
    select.append(label, count);
    select.onclick = () => run(() => openBrowserFolder(row.path));
    select.oncontextmenu = event => showContext(event, absolute(row.path), row.path);
    const root = row.path.endsWith("|.") ? row.path.split("|")[0] : "";
    select.draggable = Boolean(root || !registeredRoot(row.path));
    if (select.draggable) {
      select.ondragstart = event => {
        event.dataTransfer.effectAllowed = root ? "move" : "copyMove";
        event.dataTransfer.setData(root ? "application/onion-browser-root" : "application/onion-browser-folder", root || row.path);
      };
    }
    select.ondragenter = event => {
      if (select.contains(event.relatedTarget)) return;
      clearTimeout(springTimer);
      if (row.children.length && !expanded.has(row.path)) springTimer = setTimeout(() => {
        expanded.add(row.path);renderFolders();
      },700);
    };
    select.ondragover = event => {
      const types = event.dataTransfer.types;
      if (types.includes("Files")) {
        select.classList.add("is-drop-target");
        event.preventDefault();
        return;
      }
      if (!types.some(type => type === "application/onion-browser-cards" || type === "application/onion-browser-folder") &&
          !(root && types.includes("application/onion-browser-root"))) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = event.ctrlKey && !types.includes("application/onion-browser-root") ? "copy" : "move";
      select.classList.add("is-drop-target");
    };
    select.ondragleave = event => {
      if (!select.contains(event.relatedTarget)) {
        clearTimeout(springTimer);
        select.classList.remove("is-drop-target");
      }
    };
    select.ondrop = event => {
      clearTimeout(springTimer);
      select.classList.remove("is-drop-target");
      const dragged = event.dataTransfer.getData("application/onion-browser-root");
      const cards = event.dataTransfer.getData("application/onion-browser-cards");
      const source = event.dataTransfer.getData("application/onion-browser-folder");
      const forced = event.ctrlKey || event.shiftKey;
      const move = !event.ctrlKey;
      if (root && dragged && api?.ReorderCardBrowserRoots) {
        event.preventDefault();
        const rect = select.getBoundingClientRect();
        const after = event.clientY >= rect.top + rect.height / 2;
        void run(async () => {
          if (api.PlaceCardBrowserRoot) await api.PlaceCardBrowserRoot(dragged, root, after);
          else await api.ReorderCardBrowserRoots(dragged, root);
          await updateScan();
        });
      } else if (cards && api?.PreviewCardBrowserOperation) {
        event.preventDefault();
        void run(async () => {
          const action = await chooseDropAction(move, forced);
          if (action) await fileOperation(action, {ids:JSON.parse(cards),destination:row.path});
        });
      } else if (source && api?.PreviewCardBrowserFolderTransfer) {
        event.preventDefault();
        if (source === row.path) return;
        void run(async () => {
          const action = await chooseDropAction(move, forced);
          if (action) await commitPlan(await api.PreviewCardBrowserFolderTransfer(source, row.path, action === "move"));
        });
      }
    };
    wrapper.append(arrow, select);
    node.append(wrapper);
    if (expanded.has(row.path) && row.children.length) {
      const children = document.createElement("div");
      children.className = "rb-folder-children";
      children.append(...row.children.map(makeFolder));
      node.append(children);
    }
    return node;
  }

  function revealRememberedFolder() {
    if (!pendingFolder || pendingFolder !== folder) return;
    const tree = get("rb-folders");
    const row = tree.querySelector(".rb-tree-row.active");
    if (!row || !tree.clientHeight) return;
    row.scrollIntoView({block:"nearest"});
    // Tags load separately and shrink the folder pane on first display.
    if (!api?.CardBrowserTags || !get("rt-sidebar").hidden) pendingFolder = "";
  }

  function renderFolders() {
    const actualRoots = scan.roots?.length ? scan.roots : scan.root ? [scan.root] : [];
    const multipleRoots = Boolean(scan.roots?.length);
    const nodes = new Map();
    const roots = actualRoots.map(root => {
      const key = multipleRoots ? `${root}|.` : ".";
      const top = {path:key, name:gameFolderLabels.get(folderPathKey(root)) || currentName(root), count:0, children:[]};
      if (!nodes.has(key) && !renderedRoots.has(key)) expanded.add(key);
      renderedRoots.add(key);
      nodes.set(key, top);
      return top;
    });
    for (const entry of folders) {
      const prefix = folderPrefix(entry);
      const key = prefix + entry.path;
      if (entry.path === ".") {
        if (nodes.has(key)) nodes.get(key).count = entry.count;
        continue;
      }
      nodes.set(key, {...entry, path:key, parent:prefix+parentOf(entry.path), name:entry.path.split("/").at(-1), children:[]});
    }
    for (const node of nodes.values()) if (node.parent) nodes.get(node.parent)?.children.push(node);
    function countTree(node) {
      node.total = node.children.reduce((sum, child) => sum + countTree(child),node.count);
      return node.total;
    }
    roots.forEach(countTree);
    treeNodes = nodes;
    if (pendingFolder && pendingFolder === folder) {
      for (let node=nodes.get(folder); node?.parent; node=nodes.get(node.parent)) expanded.add(node.parent);
    }
    renderPath();
    get("rb-folder-count").textContent = `文件夹 (${nodes.size})`;
    const tree = get("rb-folders");
    const active = document.activeElement;
    const focused = tree.contains(active) && active.closest("[data-folder-id]")?.dataset.folderId;
    tree.replaceChildren(...roots.map(makeFolder));
    revealRememberedFolder();
    if (focused) {
      const selector = active.classList.contains("rb-folder-arrow") ? ".rb-folder-arrow" : ".rb-tree-row";
      tree.querySelector(`[data-folder-id="${CSS.escape(focused)}"] ${selector}`)?.focus({preventScroll:true});
    }
  }

  const renderedRoots = new Set();

  function renderPath() {
    const crumbs=get("rb-crumbs"), children=get("rb-children");
    crumbs.replaceChildren();
    children.replaceChildren();
    const node=treeNodes.get(folder);
    get("rb-location-tools").hidden=!node || showingDuplicates || filter==="tags";
    crumbs.hidden=!node;
    children.hidden=!node?.children.length;
    if(!node)return;
    function link(row,host) {
      const b=document.createElement("button");
      b.type="button";
      b.dataset.onionLiteral="";
      b.textContent=row.name;
      if (host === children) {
        const count = document.createElement("small");
        count.textContent = (recursive ? row.total : row.count).toLocaleString();
        b.append(count);
      }
      b.title=absolute(row.path);
      b.dataset.folderId=row.path;
      b.className="rb-folder-row rb-path-button";
      b.onclick=()=>run(()=>visitFolder(absolute(row.path)));
      b.oncontextmenu=e=>showContext(e,b.title,row.path);
      b.ondragover=e=>{e.preventDefault();b.classList.add("is-drop-target")};
      b.ondragleave=()=>b.classList.remove("is-drop-target");
      b.ondrop=e=>{
        b.classList.remove("is-drop-target");
        const ids=e.dataTransfer.getData("application/onion-browser-cards");
        if(!ids)return;
        e.preventDefault();
        void run(async()=>{
          const action=await chooseDropAction(!e.ctrlKey,e.ctrlKey||e.shiftKey);
          if(action)await fileOperation(action,{ids:JSON.parse(ids),destination:row.path});
        });
      };
      host.append(b);
    }
    const back=document.createElement("button");
    back.type="button";back.textContent="全部卡片";back.onclick=()=>run(()=>selectFilter("all"));
    crumbs.append(back);
    const path=[];
    for(let cur=node;cur;cur=treeNodes.get(cur.parent))path.unshift(cur);
    for(const part of path){crumbs.append(" / ");link(part,crumbs)}
    crumbs.lastElementChild.setAttribute("aria-current","location");
    for(const child of node.children)link(child,children);
  }

  function pushDetails(rows) {
    get("detail-fields").replaceChildren(...rows.flatMap(([label, value]) => {
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = value;
      return [dt, dd];
    }));
  }

  function formatBytes(size, digits = 2) {
    if (size >= 1048576) return `${(size / 1048576).toFixed(digits)} MB`;
    return size >= 1024 ? `${(size / 1024).toFixed(digits)} KB` : `${size} B`;
  }

  function repaintSelection() {
    // Modifier-click and Shift ranges also form a multi-selection, even
    // when the explicit multi-select toolbar is closed.
    grid.classList.toggle("rb-selecting", multiple || selected.size > 1);
    get("rb-fav-selected").textContent = allStarred() ? "取消收藏" : "收藏";
    get("rb-selection-tools").hidden=!multiple||filter==="tags";
    for(const id of ["rb-fav-selected","rb-tag-selected","rb-rename-selected","rb-check-selected"])get(id).disabled=!selected.size;
    for (const button of grid.querySelectorAll(".rb-tile[aria-pressed]")) {
      const active = selected.has(button.dataset.id);
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
    const count = get("rb-selected-count");
    count.hidden = !selected.size;
    const label = `已选 ${selected.size.toLocaleString()} 张`;
    if (count.textContent !== label) {
      count.textContent = label;
      if (multiple && selected.size) {
        for (const animation of count.getAnimations()) animation.cancel();
        count.animate([{transform:"translateY(3px)",opacity:.5},{transform:"translateY(-1px)",offset:.65},{transform:"none",opacity:1}],
          {duration:185,easing:easeOut});
      }
    }
    const total = selected.size;
    const card = total === 1 ? firstSelected() : null;
    let characters = false, bytes = 0;
    const details = detailOpen();
    for (const value of selected.values()) {
      const indexed = typeof value === "number";
      if ((indexed ? viewport.strip.kinds[value] : value.kind) === "character") characters = true;
      if (details) bytes += indexed ? viewport.strip.sizes[value] : value.bytes;
      else if (characters) break;
    }
    focusView.syncSelection(card);
    focusView.sidebar(details && !page.hidden ? card : null);
    tagUI?.selectionChanged();
    const isFolder = !total && Boolean(folder);
    const tags = filter === "tags";
    const preview = get("preview");
    const placeholder = get("preview-placeholder");
    const name = get("detail-name");
    const clear = get("rb-clear");
    clear.disabled = !total;
    clear.hidden = !total;
    get("rb-import").disabled = !total;
    get("rb-send").hidden = !total;
    const locate = get("rb-locate");
    locate.hidden = !card;
    locate.disabled = !card || !viewport?.positions.has(card);
    locate.title = card && locate.disabled ? "当前卡片不在筛选结果中" : "";
    get("rb-open-folder").disabled = !scan.root;
    get("rb-open-folder").hidden = tags;
    get("rb-detail-tags").hidden = !card;
    get("rb-detail-mods").hidden=get("rb-side-rating").hidden=get("rb-side-rename").hidden=!card;
    get("details").hidden = !total && !isFolder && !tags;
    get("rb-detail-title").textContent = total > 1 ? "多选信息" : "基本信息";
    get("rb-card-info").hidden = !card || card.kind !== "character";
    get("rb-edit-card").hidden = !card || card.kind !== "character";
    get("rb-model").hidden = !card || card.kind !== "character" || !get("model-page");
    get("send-card-to-editor").hidden = !characters;
    get("send-card-to-plugins").hidden = !total;
    get("send-card-to-scene").hidden = !card || card.kind !== "scene";
    get("rb-send-share").hidden = !total;
    get("rb-send-mods").hidden = !total;
    get("preview-stage").hidden = tags;
    get("rb-palette").hidden = tags;
    get("preview-stage").dataset.landscape = String(card?.kind === "scene");
    if (!details) return;
    if (card) {
      ratings.paint(sideStars,card);
      const starred=!!card.tags?.includes("收藏");
      const star=get("rb-side-star");
      star.setAttribute("aria-pressed",String(starred));
      star.ariaLabel=star.title=starred?"取消收藏":"收藏卡片";
      const source = media("preview", card);
      if (preview.getAttribute("src") !== source) {
        get("rb-palette").replaceChildren();
        preview.hidden = true;
        placeholder.hidden = false;
        placeholder.textContent = "读取中…";
        preview.alt = card.name;
        preview.src = source;
      }
      name.value = card.name;
      name.title = cardPath(card);
      const tagsHost = get("rb-current-tags");
      tagsHost.replaceChildren(...(card.tags || []).map(tag => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = tag + " ×";
        button.setAttribute("aria-label", `移除标签 ${tag}`);
        button.onclick = () => run(() => editSelectedTag(tag, false));
        return button;
      }));
      if (!tagsHost.childNodes.length) tagsHost.textContent = "未添加标签";
      const type = [card.game?.toUpperCase(), kinds[card.kind]].filter(Boolean).join(" ");
      pushDetails([["类型", type], ["尺寸", `${card.width} × ${card.height}`], ["文件大小", formatBytes(card.bytes)],
        ["修改日期", new Date(card.modified).toLocaleString("sv-SE").slice(0, 16).replaceAll("-", "/")]]);
    } else {
      preview.hidden = true;
      preview.removeAttribute("src");
      get("rb-palette").replaceChildren();
      placeholder.hidden = false;
      placeholder.textContent = total > 1 ? `已选 ${total} 张卡片` : isFolder ? "文件夹" : "选择资源";
      name.value = isFolder ? folderName(folder) : total > 1 ? `选中 ${total} 项` : "-";
      name.title = isFolder ? absolute(folder) : "";
      if (tags) {
        const count = Object.keys(tagSettings.counts).length;
        name.value = `标签管理 (${count})`;
        pushDetails([["标签数", String(count)], ["已标记资源", String(tagSettings.tagged)], ["未标记资源", String(Math.max(0,(listing.counts.all || 0)-tagSettings.tagged))]]);
      } else if (total > 1) {
        pushDetails([["已选资源", `${total} 项`], ["文件大小", formatBytes(bytes)]]);
      } else if (isFolder) {
        pushDetails([["文件夹", name.value], ["资源数", `${listing.total} 项`]]);
      }
    }
  }

  async function selectCard(card, event = {}) {
    const view = viewport;
    if (!kinds[card.kind]) return;
    view.clicked = null;
    const token = ++selectionRequest;
    const extend = multiple || event.ctrlKey || event.metaKey || event.shiftKey;
    if (!extend) selected.clear();
    const end = view.positions.get(card);
    if (event.shiftKey && anchor != null && end != null) {
      const low = Math.min(anchor, end), high = Math.max(anchor, end);
      const range = [];
      for (let n = Math.floor(low / view.size); n <= Math.floor(high / view.size); n++) {
        const cards = await loadCards(view, n);
        if (!cards || token !== selectionRequest || viewport !== view) return;
        range.push(...cards.slice(Math.max(0, low - n * view.size), high - n * view.size + 1));
      }
      if (range.some(item => !kinds[item.kind])) {
        tell("所选范围内有尚未确认的文件，请等待扫描完成。");
        return;
      }
      if (!event.ctrlKey && !event.metaKey) selected.clear();
      for (const item of range) selected.set(item.id, item);
    } else {
      if (extend && selected.has(card.id)) selected.delete(card.id);
      else selected.set(card.id, card);
      anchor = end;
    }
    focusedCard = card.id;
    repaintSelection();
  }

  // Reuse the controls independently of their pictures. Keep a small window
  // of completed images ready for reverse scrolling. WebView may reclaim
  // decoded pixels under memory pressure. Never retain unfinished requests.
  const entryPool = [], rowPool = [], recentImages = new Map();
  const imageBudget = 32 * 1024 * 1024;
  let retainedBytes = 0;

  function takeImage(id) {
    const item = recentImages.get(id);
    if (!item) return;
    recentImages.delete(id);
    retainedBytes -= item.bytes;
    return item.image;
  }

  function recycleEntry(entry) {
    const slot = entry.rbSlot;
    if (!slot) return;
    const {art, card} = slot;
    const image = art.firstElementChild;
    if (image) {
      image.onerror = null;
      image.remove();
      const bytes = image.naturalWidth * image.naturalHeight * 4;
      if (image.complete && bytes && bytes <= imageBudget) {
        takeImage(card.id);
        recentImages.set(card.id, {image, bytes});
        retainedBytes += bytes;
        while (retainedBytes > imageBudget || recentImages.size > 128) {
          takeImage(recentImages.keys().next().value);
        }
      } else image.removeAttribute("src");
    }
    slot.card = null;
    if (entryPool.length < 80) entryPool.push(entry);
  }

  function recycleRow(line) {
    line.remove();
    for (const animation of line.getAnimations({subtree:true})) animation.cancel();
    for (const entry of line.children) recycleEntry(entry);
    line.replaceChildren();
    if (rowPool.length < 12) rowPool.push(line);
  }

  function releaseGrid() {
    for (const line of viewport?.rows.values() || []) recycleRow(line);
    viewport?.rows.clear();
    grid.replaceChildren();
  }

  function createEntry() {
    const entry = document.createElement("div");
    entry.className = "rb-entry";
    const button = document.createElement("button");
    button.type = "button";
    const art = document.createElement("span");
    art.className = "rb-tile-art";
    const name = document.createElement("span");
    name.className = "rb-tile-name";
    const meta = document.createElement("span");
    meta.className = "rb-tile-meta";
    const game = document.createElement("b");
    const type = document.createElement("b");
    type.className = "rb-type";
    const size = document.createElement("span");
    size.className = "rb-tile-size";
    meta.append(size);
    button.append(art, name, meta);
    entry.append(button);
    const slot = entry.rbSlot = {button, art, name, meta, game, type, size, card:null};
    slot.stars=ratings.create(()=>slot.card);
    entry.append(slot.stars);
    cardDrag.bind(button, () => kinds[slot.card?.kind] ? slot.card : null);
    button.onclick = event => {
      const card = slot.card;
      if (!card) return;
      if (card.kind === "pending") {
        viewport.clicked = card.id;
        art.textContent = "正在识别…";
        scheduleResolution(viewport);
      } else if (kinds[card.kind] && event.detail<2) {
        void run(() => chooseCard(card, button, event));
      }
    };
    button.ondblclick=event=>{
      if(!detailOpen() || multiple || event.ctrlKey || event.metaKey || event.shiftKey)return;
      if(slot.card && selected.size===1 && selected.has(slot.card.id))openFocus(slot.card,button,event);
    };
    button.oncontextmenu = event => {
      const card = slot.card;
      if (!kinds[card?.kind]) return;
      if (!selected.has(card.id)) selectCard(card);
      showContext(event, cardPath(card), "", card);
    };
    return entry;
  }

  function makeEntry(card, width, visible = true) {
    const entry = entryPool.pop() || createEntry();
    entry.rbSlot.card = card;
    ratings.paint(entry.rbSlot.stars,card);
    entry.rbSlot.stars.hidden=!kinds[card.kind];
    const {button, art, name, meta, game, type, size} = entry.rbSlot;
    entry.style.width = `${width}px`;
    entry.toggleAttribute("data-narrow", width < 145);
    entry.toggleAttribute("data-small-rating", width < 86);
    button.className = "rb-tile";
    button.dataset.id = card.id;
    button.dataset.kind = card.kind;
    button.dataset.index = viewport.positions.get(card);
    button.title = card.file;
    button.disabled = !kinds[card.kind] && card.kind !== "pending";
    button.removeAttribute("data-duplicate");
    button.classList.toggle("rb-starred", !!card.tags?.includes("收藏"));
    name.textContent = card.name;
    size.textContent = formatBytes(card.bytes, 1);
    if (card.game) {
      game.textContent = card.game.toUpperCase();
      if (!game.parentNode) meta.prepend(game);
    } else game.remove();
    if (!kinds[card.kind]) {
      type.remove();
      button.removeAttribute("aria-pressed");
      art.textContent = {pending:"等待识别",ordinary:"普通图片",failed:"读取失败"}[card.kind] || "无法识别";
      return entry;
    }
    type.textContent = kinds[card.kind];
    if (!type.parentNode) meta.insertBefore(type, size);
    button.classList.toggle("active", selected.has(card.id));
    button.setAttribute("aria-pressed", String(selected.has(card.id)));
    const group = showingDuplicates && duplicateByID.get(card.id);
    if (group) button.dataset.duplicate = group.keep === card.id ? "keep" : "copy";
    let image = takeImage(card.id);
    if (!image) {
      image = new Image();
      image.draggable = false;
      image.loading = visible ? "eager" : "lazy";
      image.fetchPriority = visible ? "high" : "low";
      image.decoding = "async";
      image.alt = "";
      image.onerror = () => {
        if (image.parentNode === art) art.textContent = "预览不可用";
      };
      image.src = media(api?.CardBrowserList ? "tile" : "thumb", card);
    }
    art.replaceChildren(image);
    return entry;
  }

  const cardDrag = window.createCardDrag({
    page, tree:get("rb-folders"), selected, select:card=>selectCard(card),
    transferLimit, tell,
    start:()=>{
      focusView.close();
      if (page.classList.contains("rb-hide-tree")) showTree(true);
    },
    expand:key=>{expanded.add(key);renderFolders()},
    tag:(ids,name)=>tagUI.change([name],true,ids),
    destination:(ids,key,ctrl,shift)=>run(async()=>{
      const action=await chooseDropAction(!ctrl,ctrl||shift);
      if (action) await fileOperation(action,{ids,destination:key});
    }),
    external:api?.DragCardBrowserFiles ? ids=>{
      const drag = {ids, paths:new Set(Array.from(selectedCards(),card => folderPathKey(cardPath(card))))};
      window.onionNativeCardDrag = drag;
      void run(async () => {
        const message = await api.DragCardBrowserFiles(ids);
        if (message) tell(message);
      }).finally(() => {
        setTimeout(() => { if (window.onionNativeCardDrag === drag) window.onionNativeCardDrag = undefined; }, 800);
      });
    } : null
  });

  const ratings=window.createCardRatings({get,save:saveRating,filter:value=>run(async()=>{
    ratingFilter=value;
    await selectFilter(filter==="tags"?"all":filter,folder,true);
  })});
  const sideStars=ratings.create(firstSelected,get("rb-side-stars"));
  const focusView = window.createCardFocus({
    ratings,
    networkScope:()=>{
      const view=viewport;
      // Use exactly the order held by the preview, including rating filters.
      const local=view.pages.get(0);
      return {
        view, ids:view.strip?.ids || local.map(c=>c.id),
        card:i=>view.pages.get(Math.floor(i/view.size))?.[i%view.size] || stripCard(view,i),
        preview(card,i){
          if(view!==viewport)throw new Error("列表已变化，请返回预览后重新进入");
          ++imageRequest;
          selectPreviewCard(view,card,i,true,0);
        }
      };
    },
    openRepository:group=>moduleAction("mod-compare",group),
    get, api, media, formatBytes, cardPath, filename, kinds, drag:cardDrag, run, copy, tell, cardTile,
    position:card=>{
      const index=viewport?.positions.get(card);
      return index==null ? null : {index,total:viewport.total};
    },
    step:delta=>stepImage(delta,"focus")
  });

  async function chooseCard(card, button, event={}) {
    await selectCard(card,event);
    if (multiple || event.ctrlKey || event.metaKey || event.shiftKey || !selected.has(card.id)) return;
    if(detailOpen() && event.detail!==0)return;
    openFocus(card,button,event);
  }
  function openFocus(card,button,event){
    focusView.open(card,button,event);
    tagUI?.preview();
  }
  get("rb-side-focus").onclick=()=>{
    const card=firstSelected();
    if(card && selected.size===1)openFocus(card,cardTile(card.id));
  };

  function renderCounts() {
    for (const count of page.querySelectorAll("[data-count]")) {
      const kind = count.dataset.count;
      const extra = scan.candidates && listing.counts.pending && kind !== "all" ? scan.recognized?.[kind] || 0 : 0;
      const text = ((listing.counts[kind] || 0) + extra).toLocaleString();
      if (count.textContent !== text) count.textContent = text;
    }
  }

  function renderEmpty() {
    const empty = get("rb-empty");
    const add = !scan.root && !scan.roots?.length;
    const identifying=genderFilter && listing.genderPending;
    const busy = (scan.running || identifying) && !listing.total;
    empty.hidden = filter === "tags" || Boolean(showingDuplicates ? listing.cards.length : listing.total);
    if (empty.hidden) return;
    const action = get("rb-empty-action");
    get("rb-empty-title").textContent = identifying ? "正在读取角色卡性别" : busy ? "正在读取卡片" : add ? "添加卡片文件夹" : "没有匹配的卡片";
    get("rb-empty-hint").textContent = busy ? "识别完成的卡片会自动显示" : add ? "将文件夹拖入此处，或从电脑中选择" :
      folder && !recursive ? "可以包含子文件夹，或更换筛选条件" : "试试其他关键词或分类";
    action.hidden = busy;
    action.textContent = add ? "选择文件夹" : folder && !recursive ? "含子文件夹" : "查看全部卡片";
    action.disabled = add && !api?.ChooseFolder;
    action.onclick = () => {
      if (add) return get("pick").click();
      if (folder && !recursive) return get("rb-recursive").click();
      search.value = "";
      void run(() => selectFilter("all"));
    };
  }

  function renderListing(resetScroll, restore) {
    ratings.renderFilter(ratingFilter);
    const genderButton=get("rb-gender-filter");
    genderButton.textContent=genders[genderFilter]||"性别";
    genderButton.setAttribute("aria-pressed",String(!!genderFilter));
    for(const choice of get("rb-gender-menu").children){
      choice.setAttribute("aria-pressed",String(choice.dataset.gender===genderFilter));
    }
    const tabs = get("rb-kinds");
    const previous = tabs.querySelector('[aria-pressed="true"]');
    renderCounts();
    for (const button of page.querySelectorAll("[data-filter]")) {
      const active = (!folder || button.closest("#rb-kinds")) && button.dataset.filter === filter;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
    tabs.firstElementChild.setAttribute("aria-pressed", String(filter === "all"));
    const next = tabs.querySelector('[aria-pressed="true"]');
    if (previous && next && previous !== next && next.offsetWidth) {
      const x = previous.offsetLeft-next.offsetLeft;
      next.animate([{transform:`translateX(${x}px) scaleX(${previous.offsetWidth/next.offsetWidth})`},{transform:"none"}],
        {duration:205,easing:easeOut,pseudoElement:"::before"});
    }
    const total = showingDuplicates ? listing.cards.length : listing.total;
    const location = get("rb-location");
    location.toggleAttribute("data-onion-literal", Boolean(folder || filter.startsWith("tag:") || hasRule()));
    location.textContent = showingDuplicates ? "重复卡片" : folder ? gameFolderLabels.get(folderPathKey(absolute(folder))) || folderName(folder) :
      kinds[filter] || ({all:"全部卡片",tags:"标签管理",kk:"恋活 · KK",kks:"恋活 Sunshine"})[filter] || filter.replace(/^tag:/,"");
    if (hasRule()) location.textContent += " · " + (tagRule.untagged ? "未打标签" : [...(tagRule.include||[]),...(tagRule.exclude||[]).map(t=>"−"+t)].join("、"));
    if(ratingFilter && filter!=="tags")location.textContent+=" · "+ratings.label(ratingFilter);
    if(genderFilter)location.textContent+=" · "+(genderFilter==="unknown"?"性别未识别":genders[genderFilter]+"角色");
    location.title = folder ? absolute(folder) : location.textContent;
    cardTabs?.sync({title:location.textContent,folder,filter,search:get("search").value});
    get("rb-total").textContent = filter === "tags" ? `${Object.keys(tagSettings.counts).length} 个标签` :
      scan.candidates && listing.counts.pending && filter === "all" ? `${total.toLocaleString()} 个文件` : `${total.toLocaleString()} 张卡片`;
    renderEmpty();
    get("rb-tags-panel").hidden = filter !== "tags";
    grid.hidden = filter === "tags";
    if (resetScroll) resetViewport(restore);
    else if (grid.hidden) { stopPaging(); pager.hidden = true; releaseGrid(); viewport = null; }
    renderFolders();
    if (!resetScroll || showingDuplicates) repaintSelection();
  }

  function sortArgument() {
    if (sort === "name") return descending ? "name-desc" : "name";
    return descending ? sort : `${sort}-asc`;
  }

  async function fetchPage(number, query) {
    if (number === 1 && api?.CardBrowserList) return api.CardBrowserList(query.search, query.filter, query.sort, query.folder, query.recursive);
    if (!api?.Browse) return null;
    const args = [query.search, query.filter, query.sort, number];
    return api.BrowseCardFolder ? api.BrowseCardFolder(...args, query.folder, query.recursive) : api.Browse(...args);
  }

  // A score can remove the current card from the filtered result before
  // SetCardBrowserRating returns. Keep this preview's order until it closes.
  function holdRatingList(){
    if(!ratingFilter || !get("rb-focus").open)return false;
    deferredRefresh=true;
    return true;
  }
  async function reload(autoSelect = false, background = false, state = null) {
    const revision = ++request;
    if(!state && holdRatingList())return;
    if (pendingFolder !== folder) pendingFolder = "";
    rememberView();
    if (filter === "tags") {
      await refreshTagSettings();
      if (revision !== request) return;
      renderListing();
      return;
    }
    if (showingDuplicates) { renderDuplicates(); return; }
    const query = {search:get("search").value, filter:queryFilter(), sort:sortArgument(), folder, recursive};
    const response = await fetchPage(1, query);
    if (!response || revision !== request || response.revision < scan.revision) return;
    // The preview may have opened while the list was in flight.
    if(!state && holdRatingList())return;
    // An empty filtered result can still be a valid folder. Only the full
    // folder table of a completed scan can tell us it no longer exists.
    if (pendingFolder && !registeredRoot(folder) && !scan.running && !scan.error && !scan.canceled &&
        response.revision === scan.revision && !response.folders?.some(row => folderPrefix(row)+row.path === folder)) {
      folder = pendingFolder = "";
      return reload(autoSelect,background,state);
    }
    const restore = state ? state.position : background ? capturePosition() : null;
    const oldView = viewport;
    const retained = state ? new Set(state.ids || []) : new Map(selected);
    const previousPaths = new Set();
    if (!state) for (const value of retained.values()) {
      if (typeof value !== "number") previousPaths.add(cardPath(value));
    }
    const clicked = !state && background && viewport?.clicked;
    selected.clear();
    for (const card of response.cards) {
      if (kinds[card.kind] && (retained.has(card.id) || previousPaths.has(cardPath(card)))) selected.set(card.id, card);
    }
    if (response.folders) folders = response.folders;
    else if (api.BrowseCardFolder) folders = [];
    listing = {...response, query};
    renderListing(true, restore);
    if (!background && !page.hidden) {
      // Only the first few rows from this query, never newly scrolled rows.
      let delay = 0;
      for (const line of grid.children) {
        if (delay >= 88) break;
        line.animate([{transform:"translateY(9px)",opacity:.42},{transform:"none",opacity:1}],
          {duration:180,delay,fill:"backwards",easing:easeOut});
        delay += 22;
      }
    }
    if (response.strip && (retained.size || clicked)) {
      for (let i=0; i<response.total; i++) {
        const id = response.strip.ids[i];
        if (!retained.has(id) && clicked !== id) continue;
        const kind = response.strip.kinds[i];
        if (kinds[kind]) selected.set(id, i);
        else if (!state && kind === "pending" && retained.has(id)) {
          const old = selectedCard(retained.get(id), oldView);
          viewport.positions.set(old,i);
          selected.set(id,old);
        }
      }
    }
    if (state) {
      anchor = Number.isInteger(state.anchor) && state.anchor < viewport.total ? state.anchor : null;
      focusedCard = state.focused;
      get("rb-folders").scrollTop = state.treeTop || 0;
    }
    if (autoSelect && !multiple && !restore && !selected.size && kinds[listing.cards[0]?.kind]) {
      const first = listing.cards[0];
      selected.set(first.id, first);
      focusedCard = first.id;
    }
    repaintSelection();
  }

  function clearSelection() {
    selectionRequest++;
    if (viewport) viewport.clicked = null;
    selected.clear();
    anchor = null;
    repaintSelection();
  }

  function setTagRule(value) {
    tagRule = value || {};
    tagUI?.rule(tagRule);
  }
  async function selectFilter(next, nextFolder = "", preserveTags = false) {
    deferredRefresh=false;
    tagUI?.hide();
    if (!preserveTags) {
      setTagRule({});
      if(next==="all")ratingFilter="";
    }
    if(["coordinate","scene","tags"].includes(next) || next==="all" && !preserveTags)genderFilter="";
    if (showingDuplicates) leaveDuplicates();
    filter = next;
    folder = nextFolder;
    if (narrowTree()) showTree(false);
    clearSelection();
    tell("");
    await reload();
  }

  async function reloadFolderPreferences() {
    if (!api?.CardBrowserFolders) return;
    const state = await api.CardBrowserFolders();
    folderPreferences = {marks:state.marks || {}, recent:state.recent || []};
  }

  async function openBrowserFolder(key) {
    await selectFilter(Object.hasOwn(kinds,filter) ? filter : "all", key, true);
    await api?.RememberCardBrowserFolder?.(key);
    await reloadFolderPreferences();
    renderFolders();
  }

  function scheduleScanPoll(){
    clearTimeout(pollTimer);
    const delay = !scan.running ? 1200 : scan.discovering ? 80 : scan.candidates ? 280 : listing.total ? 90 : 40;
    if (!page.hidden) pollTimer = setTimeout(() => run(updateScan), delay);
  }
  async function updateScan() {
    if (!api?.Status) return;
    if (firstWindowState) await firstWindowState;
    if (deferredRefresh && !ratingFilter && !scan.running && (get("rb-focus").open||tagUI.opened()))return scheduleScanPoll();
    const response = await api.Status();
    if (response.revision < scan.revision) return scheduleScanPoll();
    const firstScan = scan.revision < 0;
    const hasRoots = status => Boolean(status.root || status.roots?.length);
    if (hasRoots(response) !== hasRoots(scan)) {
      window.dispatchEvent(new CustomEvent("onion:browser-roots-changed", {detail:hasRoots(response)}));
    }
    const changedRoot = response.root !== scan.root;
    const switchingCollection = !response.roots?.length && !scan.roots?.length;
    const changedRevision = response.revision !== scan.revision;
    scan = response;
    if (changedRoot && switchingCollection) {
      clearSelection();
      filter = "all";
      ratingFilter="";
      genderFilter="";
      setTagRule({});
      folder = "";
      folders = [];
      expanded.clear();
      renderedRoots.clear();
      expanded.add(".");
      get("search").value = "";
      tell("");
    }
    if (firstScan && !window.onionCardWindow) restoreLastView();
    const status = get("card-browser-title-status");
    status.textContent = scan.running ? "正在扫描" : scan.error ? "扫描失败" : "卡片浏览器";
    status.dataset.state = scan.running ? "busy" : scan.error ? "error" : "idle";
    status.title = scan.root || status.textContent;
    get("refresh").disabled = !scan.root || scan.running;
    get("scan-notice").hidden = !scan.running;
    const progress = get("rb-scan-progress");
    if (scan.candidates && !scan.discovering) {
      progress.max = scan.candidates;
      progress.value = Math.min(scan.scanned,scan.candidates);
    } else progress.removeAttribute("value");
    get("rb-duplicates").disabled = Boolean(scan.candidates);
    if (scan.candidates && !changedRevision) renderCounts();
    get("scan-text").textContent = scan.discovering ? `正在读取文件夹 · 已显示 ${scan.candidates} 张卡片` : scan.candidates
      ? `已检查 ${scan.scanned || 0} / ${scan.candidates} · 已识别 ${scan.found || 0}`
      : `已检查 ${scan.scanned || 0} · 已识别 ${scan.found || 0}`;
    if (scan.error || scan.warning) tell(scan.error || scan.warning);
    else if (scan.canceled) tell("扫描已停止");
    if (changedRevision) {
      await reloadFolderPreferences();
      if (folder && scan.roots?.length && !scan.roots.some(root => folderPathKey(root) === folderPathKey(folder.split("|")[0]))) folder = "";
      if (initialState) {
        const state = initialState;
        initialState = null;
        await restoreTab(state);
        await window.onionCardWindow.Ready();
      } else await reload(changedRoot || !scan.running && !selected.size && filter === "all" && !folder && !multiple, !(changedRoot && switchingCollection));
      if (filter !== "tags" && !scan.candidates) void run(refreshTagSettings);
      filterRefreshAt = performance.now();
    } else if (scan.candidates && filter !== "tags" && (filter !== "all" || genderFilter || ratingFilter || hasRule() || search.value.trim()) &&
               performance.now() - filterRefreshAt > 1500 && !selected.size) {
      filterRefreshAt = performance.now();
      await reload(false,true);
    }
    scheduleScanPoll();
  }

  window.addEventListener("onion:page", ({detail}) => {
    clearTimeout(pollTimer);
    stopPaging();
    if (detail === "cards") {
      revealRememberedFolder();
      schedulePaint();
      if(detailOpen())repaintSelection();
      void run(updateScan);
      if (refreshGameLabels && api?.CardBrowserGameFolders) {
        refreshGameLabels = false;
        void run(async () => {
          await gameFolders();
          if (!page.hidden && treeNodes.size) renderFolders();
        });
      }
    } else {
      tagUI?.hide();
      if (detail === "settings") refreshGameLabels = true;
      cardDrag.stop();
      focusView.sidebar(null);
      focusView.close();
      if (lightbox.open) lightbox.close();
      for (const menu of page.querySelectorAll(".rb-popover:popover-open")) menu.hidePopover();
      releaseGrid();
      recentImages.clear();
      retainedBytes = 0;
    }
  });

  page.addEventListener("dragend", () => {
    clearTimeout(springTimer);
    page.querySelectorAll(".is-drop-target").forEach(target => target.classList.remove("is-drop-target"));
  });
  page.addEventListener("drop", () => {
    clearTimeout(springTimer);
    page.querySelectorAll(".is-drop-target").forEach(target => target.classList.remove("is-drop-target"));
  },true);
  get("rb-folders").addEventListener("dragover", event => {
    const box = event.currentTarget.getBoundingClientRect();
    if (event.clientY < box.top+30) event.currentTarget.scrollTop -= 22;
    else if (event.clientY > box.bottom-30) event.currentTarget.scrollTop += 22;
  });

  results.addEventListener("scroll", schedulePaint, {passive:true});

  function openCurrentFolder(card) {
    if (card) return api.RevealCardBrowserFile(card.id);
    return api?.ShareOpenFolder?.(absolute(folder));
  }

  function copy(text) {
    if (window.runtime?.ClipboardSetText) return window.runtime.ClipboardSetText(text);
    return navigator.clipboard.writeText(text);
  }

  function placeMenu(menu, x, y) {
    menu.style.left = `${Math.max(4, Math.min(x, innerWidth - menu.offsetWidth - 4))}px`;
    menu.style.top = `${Math.max(4, Math.min(y, innerHeight - menu.offsetHeight - 4))}px`;
  }

  function currentPasteFolder(){
    if(folder)return folder;
    if(scan.roots?.length)return scan.roots.length===1 ? scan.roots[0]+"|." : "";
    return scan.root?".":"";
  }
  // Empty folders have no tile to right-click. Only expose actions for
  // the contents here, never Cut/Delete on the folder itself.
  results.addEventListener("contextmenu",event=>{
    if(event.defaultPrevented || grid.hidden || showingDuplicates ||
        event.target.closest("button,.rb-entry,#rb-location-tools,input,textarea,select"))return;
    const key=currentPasteFolder();
    if(key)showContext(event,absolute(key),key,undefined,true);
  });
  function showContext(event, file, key = "", card = undefined, background=false) {
    event.preventDefault();
    contextFile = file;
    contextFolder = key;
    contextCard = card;
    const isFolder = Boolean(key);
    const menu = get("rb-context-menu");
    menu.toggleAttribute("data-background",background);
    menu.dataset.folder = String(isFolder);
    get("rb-context-open").textContent = isFolder ? "打开文件夹" : "打开所在文件夹";
    for (const control of menu.querySelectorAll("[data-rb-context]")) control.hidden = control.dataset.rbContext !== (isFolder ? "folder" : "card");
    get("rb-folder-window").hidden = !isFolder || !api?.CardWindowRoute;
    get("rb-context-bulk-rename").disabled = selected.size < 2;
    get("rb-context-rename").disabled = selected.size !== 1;
    get("rb-context-star").textContent = allStarred() ? "取消收藏" : "收藏卡片";
    get("rb-context-copy").disabled = !api?.SetCardBrowserClipboard || (isFolder && registeredRoot(key));
    get("rb-context-cut").disabled = get("rb-context-copy").disabled;
    const paste = get("rb-context-paste");
    paste.title="粘贴到 "+absolute(key || parentFolderKey(card));
    paste.disabled = true;
    const revision = ++clipboardCheck;
    if (api?.CardBrowserHasClipboardFiles) {
      void run(async () => {
        if(clipboardWrite)await clipboardWrite;
        const available = await api.CardBrowserHasClipboardFiles();
        if (revision === clipboardCheck) paste.disabled = !available;
      });
    }
    get("rb-context-keep").hidden = isFolder || !showingDuplicates;
    get("rb-context-remove-root").hidden = !isFolder || !key.endsWith("|.");
    get("rb-context-rename-folder").disabled = key === "." || key.endsWith("|.");
    get("rb-context-delete-folder").disabled = key === "." || key.endsWith("|.");
    get("rb-context-new-sibling").disabled = !api?.CreateCardBrowserFolder || registeredRoot(key);
    const mark = folderPreferences.marks[folderPathKey(file)];
    get("rb-context-favorite").textContent = mark?.favorite ? "设置收藏文字颜色…" : "收藏文件夹…";
    get("rb-context-favorite").disabled = !api?.SetCardBrowserFolderMark;
    get("rb-context-unfavorite").hidden = !isFolder || !mark?.favorite;
    get("rb-context-background").disabled = !api?.SetCardBrowserFolderMark;
    get("rb-context-clear-color").disabled = !mark?.text_color && !mark?.bg_color;
    get("rb-context-favorites").disabled = !favoriteFolders().length;
    get("rb-context-recent").disabled = !folderPreferences.recent.length;
    if (!menu.matches(":popover-open")) menu.showPopover();
    placeMenu(menu, event.clientX, event.clientY);
  }

  function useNative(control, action) {
    get(control).addEventListener("click", () => run(action));
  }

  get("filters").addEventListener("click", event => {
    const button = event.target.closest("[data-filter]");
    if (button) void run(() => selectFilter(button.dataset.filter));
  });
  get("rb-kinds").addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button) void run(() => selectFilter(button.dataset.filter || "all", folder, true));
  });
  // The tree becomes a temporary drawer when both sidebars no longer fit.
  let treeCollapsed=false, treeNarrow=false;
  const narrowTree=()=>page.clientWidth <= (detailOpen()?680:560);
  function showTree(open) {
    if(!narrowTree())treeCollapsed=!open;
    page.classList.toggle("rb-hide-tree",!open);
    get("rb-sidebar-toggle").setAttribute("aria-expanded", String(open));
    if (open) revealRememberedFolder();
  }
  function fitTree(){
    if(!page.clientWidth || treeNarrow===narrowTree())return;
    treeNarrow=narrowTree();
    showTree(!treeNarrow && !treeCollapsed);
  }
  new ResizeObserver(fitTree).observe(page);
  get("rb-sidebar-toggle").onclick = () => showTree(page.classList.contains("rb-hide-tree"));
  function setDetail(open) {
    if (detailOpen() === open) return;
    const id=selected.size===1 ? selected.keys().next().value : null;
    const before=id && cardTile(id)?.getBoundingClientRect();
    const region=results.getBoundingClientRect();
    const visible=before && before.bottom>region.top && before.top<region.bottom;
    inspector.classList.toggle("is-open",open);
    page.classList.toggle("rb-details",open);
    fitTree();
    get("rb-detail-toggle").setAttribute("aria-expanded",String(open));
    get("rb-detail-toggle").title=open?"关闭侧栏，单击卡片进入沉浸预览":"打开侧栏，单击查看详情，双击沉浸预览";
    if (!open) {
      focusView.sidebar(null);
      get("preview").removeAttribute("src");
      get("preview").hidden = true;
    } else {
      if (page.clientWidth <= 680) showTree(false);
      repaintSelection();
    }
    // Recycle the old rows before another click can target a moved slot.
    if(!page.hidden && viewport && !grid.hidden){
      adjustDensity();
      if(visible){
        const index=viewport.positions.get(firstSelected());
        if(index!=null)revealTile(viewport,index,id);
      }
    }
  }
  function setPin(value) {
    pinned=value;
    get("rb-pin").setAttribute("aria-pressed",String(pinned));
    get("rb-pin").ariaLabel=get("rb-pin").title=pinned?"取消启动时打开侧栏":"启动时打开侧栏";
  }
  get("rb-detail-toggle").onclick = () => setDetail(!detailOpen());
  get("rb-pin").onclick = () => {
    try {localStorage.setItem(pinKey,pinned?"0":"1")}
    catch {tell("无法保存侧栏偏好");return}
    setPin(!pinned);
    tell(pinned?"下次启动时自动打开侧栏":"已取消启动时打开侧栏");
  };
  window.addEventListener("storage",e=>{if(e.key===pinKey)setPin(e.newValue==="1")});
  useNative("pick", async () => { if (await api?.ChooseFolder?.()) await updateScan(); });
  useNative("refresh", async () => { tell(""); if (api?.RefreshCardBrowserRoot) await api.RefreshCardBrowserRoot(folder); else await api?.Refresh?.(); await updateScan(); });
  useNative("cancel", async () => { await api?.Cancel?.(); await updateScan(); });
  useNative("rb-clear", clearSelection);
  useNative("rb-open-folder", () => openCurrentFolder(firstSelected()));
  useNative("rb-locate", async () => {
    if (selected.size !== 1 || !viewport) return;
    const view = viewport;
    const card = firstSelected();
    const index = view.positions.get(card);
    if (index == null) return;
    const cards = await loadCards(view, Math.floor(index / view.size));
    if (viewport !== view || cards?.[index % view.size]?.id !== card.id || !selected.has(card.id)) return;
    const tile = revealTile(view,index,card.id);
    if (!tile) return;
    tile.focus({preventScroll:true});
  });
  function setMultiple(value) {
    multiple = value;
    get("rb-multi").setAttribute("aria-pressed", String(multiple));
    get("rb-multi").title = multiple ? "退出多选" : "多选";
    get("rb-multi").setAttribute("aria-label",get("rb-multi").title);
    if (!multiple && selected.size > 1) clearSelection();
    else repaintSelection();
  }
  get("rb-multi").onclick = () => setMultiple(!multiple);
  function allStarred() {
    for (const [id,value] of selected) {
      const tags = typeof value === "number" ? viewport.strip.tags?.[id] : value.tags;
      if (!tags?.includes("收藏")) return false;
    }
    return selected.size > 0;
  }
  async function toggleStars() {
    if (!selected.size) return;
    await editSelectedTag("收藏", !allStarred());
  }
  useNative("rb-context-star", () => { closeContext(); return toggleStars(); });
  useNative("rb-fav-selected",toggleStars);
  get("cf-star").onclick = () => run(toggleStars);
  get("rb-side-star").onclick = () => run(toggleStars);
  get("rb-rename-selected").onclick = () => get(selected.size>1 ? "rb-context-bulk-rename" : "rb-context-rename").click();
  function selectResults(invert) {
    const view = viewport;
    if (!view || grid.hidden) return;
    if (scan.candidates || listing.counts.pending || (!view.strip && listing.cards.length !== view.total)) {
      tell("请等待卡片识别完成再全选");
      return;
    }
    selectionRequest++;
    view.clicked = null;
    const excluded = invert ? new Set(selected.keys()) : null;
    selected.clear();
    for (let i=0;i<view.total;i++) {
      const id = view.strip ? view.strip.ids[i] : listing.cards[i].id;
      if (excluded?.has(id)) continue;
      const kind = view.strip ? view.strip.kinds[i] : listing.cards[i].kind;
      if (kinds[kind]) selected.set(id,view.strip ? i : listing.cards[i]);
    }
    anchor=null;
    focusedCard = selected.keys().next().value;
    tell("");
    setMultiple(true);
  }
  get("rb-select-all").onclick=()=>selectResults(false);
  get("rb-invert").onclick=()=>selectResults(true);

  // Start a marquee in a gutter. Starting on a card must still initiate
  // normal Windows file drag. Only visit mounted tiles during edge scroll.
  results.addEventListener("pointerdown",event=>{
    if (!multiple || !viewport || grid.hidden || event.button!==0 || event.pointerType!=="mouse" ||
        event.target.closest("button") || !grid.contains(event.target)) return;
    const view=viewport, bounds=results.getBoundingClientRect();
    const visibleTop=bounds.top+pathBar.offsetHeight;
    const originX=event.clientX, originY=event.clientY+galleryTop(view);
    const retained=event.ctrlKey || event.metaKey ? new Map(selected) : new Map();
    const box=document.createElement("div");
    box.className="rb-marquee";
    results.append(box);
    const hits=new Map();
    let x=originX, y=event.clientY, frame;
    results.setPointerCapture(event.pointerId);
    event.preventDefault();
    function draw(){
      frame=0;
      if (view!==viewport || page.hidden) {finish(false);return}
      const speed=y<visibleTop+26 ? -14 : y>bounds.bottom-26 ? 14 : 0;
      if(speed)setGalleryTop(view,galleryTop(view)+speed);
      const scroll=galleryTop(view);
      const left=Math.min(x,originX),right=Math.max(x,originX);
      const top=Math.min(y+scroll,originY),bottom=Math.max(y+scroll,originY);
      const mounted=[];
      for(const tile of grid.querySelectorAll(".rb-tile")){
        if(!kinds[tile.dataset.kind])continue;
        const r=tile.getBoundingClientRect(), i=Number(tile.dataset.index);
        const card=view.pages.get(Math.floor(i/view.size))?.[i%view.size];
        if(!card)continue;
        mounted.push(tile);
        hits.set(card.id,{card,left:r.left,right:r.right,top:r.top+scroll,bottom:r.bottom+scroll});
      }
      selected.clear();
      for(const [id,card] of retained)selected.set(id,card);
      for(const [id,r] of hits){
        if (right>r.left && left<r.right && bottom>r.top && top<r.bottom)selected.set(id,r.card);
      }
      for(const tile of mounted)tile.classList.toggle("active",selected.has(tile.dataset.id));
      const visibleStart=Math.max(top-scroll,visibleTop);
      Object.assign(box.style,{left:left-bounds.left+"px",top:visibleStart+results.scrollTop-bounds.top+"px",width:right-left+"px",height:Math.max(0,Math.min(bottom-scroll,bounds.bottom)-visibleStart)+"px"});
      if(speed)frame=requestAnimationFrame(draw);
    }
    function move(e){
      x=Math.max(bounds.left,Math.min(bounds.right-12,e.clientX));
      y=Math.max(visibleTop,Math.min(bounds.bottom,e.clientY));
      if(!frame)frame=requestAnimationFrame(draw);
    }
    function finish(commit){
      cancelAnimationFrame(frame);
      results.removeEventListener("pointermove",move);
      results.removeEventListener("lostpointercapture",release);
      box.remove();
      if(commit && viewport===view){
        anchor=null;
        focusedCard=selected.keys().next().value;
        repaintSelection();
      }
    }
    function release(){
      if(frame && view===viewport){cancelAnimationFrame(frame);draw()}
      finish(true);
    }
    results.addEventListener("pointermove",move);
    results.addEventListener("lostpointercapture",release);
  });
  get("rb-recursive").onclick = () => run(async () => {
    recursive = !recursive;
    get("rb-recursive").setAttribute("aria-pressed", String(recursive));
    if (folder) { clearSelection(); await reload(); }
    else { rememberView(); renderFolders(); }
  });
  page.addEventListener("onion:card-browser-drop", ({detail}) => run(async () => {
    const paths = Array.isArray(detail) ? detail : detail?.paths;
    if (!paths?.length) return;
    if(detail.tag){
      const ids=await api.CardBrowserTagTargets(paths);
      return tagUI.change([detail.tag],true,ids);
    }
    const nativeDrag = window.onionNativeCardDrag;
    if (nativeDrag && paths.length === nativeDrag.paths.size && paths.every(path => nativeDrag.paths.has(folderPathKey(path)))) {
      window.onionNativeCardDrag = undefined;
      if (detail.destination) {
        const action = await chooseDropAction(!detail.control, detail.forced);
        if (action) await fileOperation(action, {ids:nativeDrag.ids,destination:detail.destination});
      }
      return;
    }
    if (!detail.destination && paths.every(path => /[.]png$/i.test(path))) {
      if (!folder) { tell("请拖到左侧文件夹或已打开的文件夹标签页。"); return; }
      detail.destination = folder;
    }
    if (detail.destination && api?.PreviewCardBrowserDrop) {
      const action = await chooseDropAction(detail.move, detail.forced);
      if (action) await commitPlan(await api.PreviewCardBrowserDrop(paths, detail.destination, action === "move"));
      return;
    }
    if (api?.AddCardFolders) await api.AddCardFolders(paths);
    else if (api?.OpenCardFolder) await api.OpenCardFolder(paths[0]);
    else return;
    await updateScan();
  }));
  for(const choice of get("rb-gender-menu").children){
    choice.onclick=()=>run(async()=>{
      get("rb-gender-menu").hidePopover();
      genderFilter=choice.dataset.gender;
      const base=genderFilter && ["scene","coordinate","tags"].includes(filter)?"all":filter;
      await selectFilter(base,folder,true);
    });
  }
  for (const [button, menuID] of [["sort", "rb-sort-menu"], ["rb-gender-filter","rb-gender-menu"], ["rb-rating-filter","rb-rating-menu"], ["rb-cleanup", "rb-cleanup-menu"], ["rb-send", "rb-send-menu"]]) {
    const menu = get(menuID);
    menu.addEventListener("toggle", event => {
      if (event.newState !== "open") return;
      const previewMenu=menuID==="rb-send-menu" && get("rb-focus").contains(menu);
      if(previewMenu && CSS.supports("position-area","bottom")){
        // Follow the trigger as the preview animates and its Mod list loads.
        menu.style.left=menu.style.top=menu.style.width="";
        return;
      }
      const origin = get(previewMenu?"cf-send":button).getBoundingClientRect();
      if(menuID==="rb-send-menu")menu.style.width=previewMenu?origin.width+"px":"";
      const top = origin.bottom + menu.offsetHeight + 7 <= innerHeight ? origin.bottom + 3 : origin.top - menu.offsetHeight - 3;
      placeMenu(menu, origin.right - menu.offsetWidth, top);
    });
  }
  window.addEventListener("onion:locale", renderSort);
  function renderSort() {
    const translate = window.onionI18n.text;
    get("rb-sort-mark").textContent = sortNames[sort].slice(1);
    get("sort").dataset.descending = String(descending);
    get("sort").title = `${translate(sortNames[sort])} · ${translate(descending ? "降序" : "升序")}`;
    for (const option of get("rb-sort-menu").children) {
      const value = option.dataset.rbSort;
      const order = value === sort ? descending : value !== "name";
      option.textContent = `${translate(sortNames[value])}（${translate(order ? "降序" : "升序")}）`;
      option.setAttribute("aria-pressed", String(value === sort));
    }
  }
  for (const option of get("rb-sort-menu").children) {
    option.onclick = () => run(async () => {
      const value = option.dataset.rbSort;
      descending = value === sort ? !descending : value !== "name";
      sort = value;
      get("rb-sort-menu").hidePopover();
      renderSort();
      await reload();
    });
  }
  renderSort();

  const search = get("search");
  const spot = get("rb-spot");
  const spotInput = spot.querySelector("input");
  const hits = get("rb-hits");
  let spotRequest = 0, spotTimer, activeHit = 0;
  async function searchLibrary() {
    const token = ++spotRequest;
    const q = spotInput.value.trim();
    const items = [];
    function add(title, hint, action, card) { items.push({title,hint,action,card}); }
    if (!q) {
      add("全部卡片","分类",()=>selectFilter("all"));
      add("收藏卡片","分类",()=>selectFilter("tag:收藏"));
      add("最近操作","历史",()=>get("rb-history").click());
      for (const path of folderPreferences.recent.slice(0,6)) add(currentName(path),path,()=>visitFolder(path));
    } else {
      const matches = [...treeNodes.values()].filter(n=>n.name.toLowerCase().includes(q.toLowerCase()));
      matches.sort((a,b)=>a.name.length-b.name.length);
      for (const n of matches.slice(0,6)) add(n.name,absolute(n.path),()=>visitFolder(absolute(n.path)));
      const result = await api?.Browse?.(q,"all","name",1);
      if (token!==spotRequest || !spot.open || spotInput.value.trim()!==q) return;
      for (const card of (result?.cards||[]).filter(item=>kinds[item.kind]).slice(0,8)) {
        add(card.name,card.file,async()=>{
          search.value=q;
          await selectFilter("all");
          const current=listing.cards.find(item=>item.id===card.id);
          if (!current || !viewport) return;
          selected.clear();
          selected.set(current.id,current);
          focusedCard=current.id;
          repaintSelection();
          get("rb-locate").click();
          setDetail(true);
        },card);
      }
      add("在全部卡片中搜索「"+q+"」","搜索",()=>{search.value=q;return selectFilter("all")});
    }
    activeHit=0;
    hits.replaceChildren(...items.map(({title,hint,action,card},i)=>{
      const row=document.createElement("button");
      row.type="button";
      row.classList.toggle("active",i===0);
      if (card) {
        const img=new Image();
        img.alt="";img.decoding="async";img.src=media("tile",card);
        row.append(img);
      }
      const name=document.createElement("b"), sub=document.createElement("small");
      name.textContent=title;sub.textContent=hint;
      row.append(name,sub);
      row.onclick=()=>{spot.close();void run(action)};
      return row;
    }));
    hits.scrollTop=0;
  }
  function openSpot() {
    spotInput.value="";
    spot.showModal();
    spotInput.focus();
    void run(searchLibrary);
  }
  get("rb-spot-open").onclick=openSpot;
  spot.onclose=()=>{spotRequest++;clearTimeout(spotTimer);hits.replaceChildren()};
  spotInput.oninput=()=>{
    clearTimeout(spotTimer);
    hits.replaceChildren();
    spotTimer=setTimeout(()=>run(searchLibrary),120);
  };
  spotInput.onkeydown=event=>{
    if(event.key==="Escape" && !event.isComposing){
      event.preventDefault();
      spot.close();
      return;
    }
    if (event.isComposing || !hits.children.length) return;
    if(event.key==="Enter"){event.preventDefault();hits.children[activeHit]?.click();return}
    if(event.key!=="ArrowDown" && event.key!=="ArrowUp")return;
    event.preventDefault();
    hits.children[activeHit].classList.remove("active");
    activeHit=(activeHit+(event.key==="ArrowDown"?1:-1)+hits.children.length)%hits.children.length;
    hits.children[activeHit].classList.add("active");
    hits.children[activeHit].scrollIntoView({block:"nearest"});
  };
  search.addEventListener("input", event => {
    clearTimeout(searchTimer);
    if (!event.isComposing) searchTimer = setTimeout(() => run(() => reload()), 140);
  });
  search.addEventListener("compositionend", () => { clearTimeout(searchTimer); void run(() => reload()); });

  function changeDensity(){
    clearTimeout(hintTimer);
    if(!densityFrame)densityFrame=requestAnimationFrame(()=>{
      densityFrame=0;
      adjustDensity();
      if(viewport && !grid.hidden)sizeHint.hidden=false;
      rememberView();
    });
    hintTimer=setTimeout(()=>{sizeHint.hidden=true;zoomAnchor=null},850);
  }
  density.oninput=changeDensity;
  density.ondblclick=()=>{
    density.value=density.defaultValue;
    changeDensity();
  };
  for (const [button, delta] of [["rb-thumb-smaller", -1], ["rb-thumb-larger", 1]]) {
    get(button).onclick = () => { density.valueAsNumber+=delta; changeDensity(); };
  }
  new ResizeObserver(adjustDensity).observe(results);
  const splitter = get("rb-splitter");
  function resizeSidebar(width) {
    sidebarWidth = Math.max(180, Math.min(560, width));
    page.style.setProperty("--rb-sidebar", `${sidebarWidth}px`);
    splitter.setAttribute("aria-valuenow", String(sidebarWidth));
  }
  splitter.onpointerdown = event => splitter.setPointerCapture(event.pointerId);
  splitter.onpointermove = event => {
    if (splitter.hasPointerCapture(event.pointerId)) resizeSidebar(Math.round(event.clientX - page.getBoundingClientRect().left));
  };
  splitter.onkeydown = event => {
    const delta = {ArrowLeft:-12, ArrowRight:12}[event.key];
    if (delta) { event.preventDefault(); resizeSidebar(sidebarWidth + delta); }
  };

  const preview = get("preview");
  get("preview-stage").onclick = () => {
    if (selected.size === 1) showImage(firstSelected());
  };
  preview.onload = () => {
    preview.hidden = false;
    get("preview-placeholder").hidden = true;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 32;
    const ctx = canvas.getContext("2d", {willReadFrequently:true});
    if (!ctx) return;
    ctx.drawImage(preview, 0, 0, 32, 32);
    const data = ctx.getImageData(0, 0, 32, 32).data;
    const colors = new Map();
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 168) continue;
      const key = `#${(data[i] >> 4).toString(16)}${(data[i + 1] >> 4).toString(16)}${(data[i + 2] >> 4).toString(16)}`;
      colors.set(key, (colors.get(key) || 0) + 1);
    }
    get("rb-palette").replaceChildren(...Array.from(colors).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([hex]) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.style.backgroundColor = hex;
      chip.title = hex;
      chip.setAttribute("aria-label", `复制颜色 ${hex}`);
      chip.onclick = () => run(() => copy(hex));
      return chip;
    }));
  };
  preview.onerror = () => {
    if (!preview.hasAttribute("src")) return;
    preview.hidden = true;
    get("preview-placeholder").hidden = false;
    get("preview-placeholder").textContent = "预览不可用";
  };

  for (const id of ["rb-folder-tab","rb-folder-window"]) {
    useNative(id, () => {
      closeContext();
      return cardTabs.folderTab(contextFolder, id==="rb-folder-window");
    });
  }
  useNative("rb-context-open", () => {
    const menu = get("rb-context-menu");
    menu.hidePopover();
    return contextCard ? openCurrentFolder(contextCard) : api?.ShareOpenFolder?.(contextFile);
  });
  useNative("copy-path", () => { get("rb-context-menu").hidePopover(); return copy(contextFile); });
  useNative("rb-context-refresh", async () => {
    get("rb-context-menu").hidePopover();
    if (api?.RefreshCardBrowserRoot) await api.RefreshCardBrowserRoot(contextFolder);
    else await api?.Refresh?.();
    await updateScan();
  });
  get("rb-context-plugin").onclick = () => { get("rb-context-menu").hidePopover(); get("send-card-to-plugins").click(); };
  const actionNames = {import:"导入到游戏", copy:"复制", move:"移动", rename:"重命名", delete:"移入回收站", undo:"撤销"};
  function ask(title, text, fields = [], confirm = "确定") {
    const dialog = get("rb-input-dialog");
    const host = get("rb-input-content");
    get("rb-input-title").textContent = title;
    get("rb-input-confirm").textContent = confirm;
    host.replaceChildren();
    if (text) {
      const description = document.createElement("p");
      description.textContent = text;
      host.append(description);
    }
    const controls = [];
    const dependent = [];
    for (const field of fields) {
      const row = document.createElement("label");
      row.textContent = field.label;
      const control = document.createElement(field.options ? "select" : "input");
      if (field.options) {
        for (const [value, label] of field.options) control.add(new Option(label, value));
      } else {
        control.type = field.type || "text";
        control.required = Boolean(field.required);
        if (field.min !== undefined) control.min = field.min;
        if (field.max !== undefined) control.max = field.max;
        if (field.type === "checkbox") control.checked = Boolean(field.value);
      }
      if (field.type !== "checkbox" && (!field.options || field.value !== undefined)) control.value = field.value ?? "";
      row.append(control);
      controls.push(control);
      if (field.when) dependent.push({row, control, when:field.when});
      host.append(row);
    }
    if (dependent.length) {
      const update = () => {
        for (const {row, control, when} of dependent) {
          row.hidden = controls[0].value !== when;
          control.disabled = row.hidden;
        }
      };
      controls[0].onchange = update;
      update();
    }
    dialog.returnValue = "";
    dialog.showModal();
    if (controls[0]) controls[0].focus();
    return new Promise(resolve => dialog.addEventListener("close", () => {
      const values = controls.map(control => control.type === "checkbox" ? control.checked : control.value);
      resolve(dialog.returnValue === "accept" ? values : null);
    }, {once:true}));
  }

  async function chooseDropAction(move, forced) {
    const preferred = move ? "move" : "copy";
    if (forced) return preferred;
    const choice = await ask("文件拖放", "", [{label:"操作", value:preferred, options:[["copy", "复制到这里"], ["move", "移动到这里"]]}], "继续");
    return choice?.[0];
  }

  async function executePlan(id) {
    if (!api.CardBrowserOperationProgress || !api.CancelCardBrowserOperation) return api.ExecuteCardBrowserOperation(id);
    const dialog = get("rb-operation-dialog");
    const progress = get("rb-operation-progress");
    const current = get("rb-operation-file");
    const cancel = get("rb-operation-cancel");
    progress.removeAttribute("value");
    current.textContent = "";
    cancel.disabled = false;
    async function requestCancel() {
      if (cancel.disabled) return;
      cancel.disabled = true;
      current.textContent = "正在取消…";
      await api.CancelCardBrowserOperation();
    }
    cancel.onclick = () => run(requestCancel);
    dialog.oncancel = event => { event.preventDefault(); void run(requestCancel); };
    dialog.showModal();
    const timer = setInterval(() => run(async () => {
      const status = await api.CardBrowserOperationProgress();
      if (!dialog.open || cancel.disabled || !status.total) return;
      progress.max = status.total;
      progress.value = status.current;
      current.textContent = `${status.current}/${status.total} · ${status.file}`;
    }), 350);
    try {
      return await api.ExecuteCardBrowserOperation(id);
    } finally {
      clearInterval(timer);
      dialog.close();
    }
  }

  async function commitPlan(plan) {
    let conflicts = plan.items.filter(item => item.conflict);
    while (conflicts.length) {
      const options = conflicts.map(item => ({
        label: item.target,
        value: "rename",
        options: [["rename", "自动重命名"], ["skip", "跳过"], ...(item.canReplace ? [["overwrite", "替换"]] : [])]
      }));
      const choices = await ask("处理同名项目", "选择每个同名文件或文件夹的处理方式。", options, "继续");
      if (!choices) return null;
      plan = await api.ResolveCardBrowserTransferConflicts(plan.id, Object.fromEntries(conflicts.map((item, index) => [item.source, choices[index]])));
      conflicts = plan.items.filter(item => item.conflict);
    }
    const ready = plan.items.filter(item => !item.skip);
    const lines = plan.items.slice(0, 18).map(item => [item.source, item.skip || item.target, item.overwrite && "替换同名项目"].filter(Boolean).join("  →  "));
    if (plan.items.length > lines.length) lines.push(`其余 ${plan.items.length-lines.length} 项`);
    const title = actionNames[plan.action] || "卡片操作";
    if (!ready.length) {
      showDialog(title, lines.join("\n") || "没有可处理的文件或文件夹。");
      return null;
    }
    const replacements = ready.filter(item => item.overwrite).length;
    const replacing = replacements ? `\n其中 ${replacements} 项会替换已有的文件或文件夹。` : "";
    const approved = await ask(title, `将处理 ${ready.length} 项。${replacing}\n\n${lines.join("\n")}`, [], replacements ? "确认替换" : title);
    if (!approved) return null;
    tell("正在处理文件…");
    const result = await executePlan(plan.id);
    if (showingDuplicates) leaveDuplicates();
    clearSelection();
    await updateScan();
    const summary = `完成 ${result.count} 项，跳过 ${result.skipped} 项。`;
    tell(summary);
    if (result.undoable && result.action === "move") showMoveUndo(result);
    if (result.issues?.length) showDialog(title, `${summary}\n\n${result.issues.join("\n")}`);
    return result;
  }

  function showMoveUndo(result) {
    undoMoveID=result.id;
    const notice=get("rb-undo-notice");
    notice.querySelector("span").textContent=`已移动 ${result.count} 张卡片`;
    notice.hidden=false;
  }
  get("rb-undo-close").onclick=()=>{get("rb-undo-notice").hidden=true};
  useNative("rb-undo-now",async()=>{
    if (!undoMoveID || !api?.UndoCardBrowserOperation) return;
    const id=undoMoveID;
    const btn=get("rb-undo-now");
    btn.disabled=true;
    try {
      const result=await api.UndoCardBrowserOperation(id);
      if(result.issues?.length) showDialog("撤销移动",result.issues.join("\n"));
      else if (undoMoveID===id) get("rb-undo-notice").hidden=true;
      await updateScan();
      tell(`已撤销 ${result.count} 项移动。`);
    } finally {btn.disabled=false;}
  });

  async function fileOperation(action, values = {}) {
    if (!api?.PreviewCardBrowserOperation) { showToolEntry(actionNames[action]); return null; }
    return commitPlan(await api.PreviewCardBrowserOperation({action, ids:selectedIDs(), ...values}));
  }

  useNative("rb-import", async () => {
    const options = await ask("导入到游戏", "卡片会复制到对应的游戏目录。识别不到游戏时使用所选目标。", [
      {label:"默认游戏", options:[["kk", "KK"], ["kks", "KKS"]], value:"kk"},
      {label:"导入前检查缺失 Mod", type:"checkbox", value:false}
    ], "预览导入");
    if (options) await fileOperation("import", {game:options[0], checkMods:options[1]});
  });

  function closeContext() { get("rb-context-menu").hidePopover(); }
  useNative("rb-context-preview", () => { closeContext(); if (contextCard) showImage(contextCard); });
  useNative("rb-context-detail", () => { closeContext(); setDetail(true); });
  async function renameCards() {
    closeContext();
    const cards = [...selectedCards()];
    const result = await ask("重命名", "", cards.map(card => ({label:filename(card), value:filename(card), required:true})), "预览重命名");
    if (result) await fileOperation("rename", {names:Object.fromEntries(cards.map((card, index) => [card.id, result[index]]))});
  }
  useNative("rb-context-rename", renameCards);
  useNative("rb-side-rename", renameCards);
  useNative("rb-context-bulk-rename", async () => {
    closeContext();
    const values = await ask("批量重命名", "模板支持 {stem} 原名、{name} 原文件名、{n} 编号和 {number} 补零编号。", [
      {label:"方式", value:"template", options:[["template", "按模板编号"], ["replace", "查找替换"], ["affix", "添加前后缀"], ["case", "大小写转换"]]},
      {label:"命名模板", value:"{stem}_{n}", required:true, when:"template"},
      {label:"起始编号", type:"number", value:1, min:0, max:999999, required:true, when:"template"},
      {label:"编号步长", type:"number", value:1, min:1, max:999999, required:true, when:"template"},
      {label:"补零位数", type:"number", value:0, min:0, max:12, required:true, when:"template"},
      {label:"查找", required:true, when:"replace"}, {label:"替换为", when:"replace"},
      {label:"前缀", when:"affix"}, {label:"后缀", when:"affix"},
      {label:"转换方式", value:"lower", options:[["lower", "小写"], ["upper", "大写"], ["title", "单词首字母大写"]], when:"case"}
    ], "预览重命名");
    if (!values) return;
    const [mode, template, start, step, pad, find, replace, prefix, suffix, letterCase] = values;
    await fileOperation("rename", {batch:{mode, template, start:Number(start), step:Number(step), pad:Number(pad), find, replace, prefix, suffix, case:letterCase}});
  });
  useNative("rb-context-delete", async () => { closeContext(); await fileOperation("delete"); });
  async function copyBrowserSelection(cut, key = "") {
    if (!api?.SetCardBrowserClipboard) return;
    if (!key && selected.size > transferLimit) {
      tell("剪贴板一次最多可传输 4,096 张卡片。");
      return;
    }
    const ids = key ? [] : selectedIDs();
    if (!key && !ids.length) return;
    const previous=clipboardWrite;
    const write=clipboardWrite=(async()=>{
      if(previous)await previous.catch(()=>{});
      await api.SetCardBrowserClipboard(ids,key,cut);
    })();
    try {
      await write;
      tell(`已${cut ? "剪切" : "复制"}${key ? "文件夹" : ` ${ids.length} 张卡片`}，请在目标文件夹粘贴。`);
    } catch(error) {
      if(clipboardWrite===write && !pasting)showDialog(cut?"剪切失败":"复制失败",error?.message||String(error));
    } finally {
      if(clipboardWrite===write)clipboardWrite=null;
    }
  }

  async function pasteBrowserSelection(key) {
    if(pasting || !api?.PreviewCardBrowserPaste)return;
    if(!key){tell("请先打开目标文件夹，或右键单击左侧文件夹粘贴。");return}
    pasting=true;
    try {
      if(clipboardWrite)await clipboardWrite;
      const plan=await api.PreviewCardBrowserPaste(key);
      await commitPlan(plan);
    } catch(error) {
      showDialog("粘贴未完成",error?.message||String(error));
    } finally {pasting=false}
  }

  for (const [button, cut] of [["rb-context-copy", false], ["rb-context-cut", true]]) {
    useNative(button, async () => {
      closeContext();
      await copyBrowserSelection(cut, contextFolder);
    });
  }
  useNative("rb-context-paste", async () => {
    closeContext();
    await pasteBrowserSelection(contextFolder || (contextCard && parentFolderKey(contextCard)));
  });
  useNative("rb-context-remove-root", async () => {
    closeContext();
    const root = contextFolder.split("|")[0];
    if (root && api?.RemoveCardBrowserRoot && await ask("移出浏览器", `将此文件夹移出卡片浏览器。\n${root}`, [], "移出")) {
      await api.RemoveCardBrowserRoot(root);
      await updateScan();
      await selectFilter("all");
    }
  });
  async function createBrowserFolder(sibling) {
    closeContext();
    const divider = contextFolder.indexOf("|");
    const prefix = divider < 0 ? "" : contextFolder.slice(0, divider + 1);
    const key = sibling ? prefix + parentOf(contextFolder.slice(divider + 1)) : contextFolder;
    const value = await ask(sibling ? "创建同级文件夹" : "创建文件夹", absolute(key), [{label:"新文件夹名", required:true}], "创建");
    if (value && api?.CreateCardBrowserFolder) { await api.CreateCardBrowserFolder(key, value[0]); await updateScan(); }
  }
  useNative("rb-context-new-folder", () => createBrowserFolder(false));
  useNative("rb-context-new-sibling", () => createBrowserFolder(true));
  for (const [id, action] of [["favorite", "favorite"], ["unfavorite", "unfavorite"], ["background", "background"], ["clear-color", "clear"]]) {
    useNative(`rb-context-${id}`, async () => {
      closeContext();
      if (!api?.SetCardBrowserFolderMark) return;
      const key = contextFolder;
      const mark = folderPreferences.marks[folderPathKey(contextFile)] || {};
      let color = "";
      if (action === "favorite" || action === "background") {
        const favorite = action === "favorite";
        const title = favorite ? "设置收藏文字颜色" : "设置背景颜色";
        const value = await ask(title, contextFile, [{label:"颜色", type:"color", value:(favorite ? mark.text_color : mark.bg_color) || (favorite ? "#f6c85f" : "#314259")}], "保存");
        if (!value) return;
        color = value[0];
      }
      await api.SetCardBrowserFolderMark(key, action, color);
      await reloadFolderPreferences();
      renderFolders();
    });
  }
  const places = get("rb-places");
  for (const [id, title, locations] of [["favorites", "收藏夹", favoriteFolders], ["recent", "最近位置", () => folderPreferences.recent.slice(0, 12)]]) {
    const trigger = get(`rb-${id}`);
    trigger.onclick = () => {
      const paths = locations();
      places.replaceChildren(...paths.map(path => {
        const choice = document.createElement("button");
        choice.type = "button";
        choice.textContent = path;
        choice.dataset.onionLiteral = "";
        choice.title = path;
        choice.onclick = () => { places.hidePopover(); void run(() => visitFolder(path)); };
        return choice;
      }));
      if (!paths.length) {
        const hint = document.createElement("p");
        hint.textContent = id === "favorites" ? "右键单击文件夹即可收藏" : "暂无最近访问的文件夹";
        places.append(hint);
      }
    };
    useNative(`rb-context-${id}`, async () => {
      closeContext();
      const paths = locations();
      if (!paths.length) return;
      const value = await ask(title, "", [{label:"文件夹", options:paths.map(path => [path, path])}], "打开");
      if (!value) return;
      await visitFolder(value[0]);
    });
  }
  places.addEventListener("toggle", event => {
    if (event.newState !== "open") return;
    const origin = page.querySelector(".rb-shortcuts").getBoundingClientRect();
    placeMenu(places,origin.left,origin.bottom+4);
  });
  get("rb-history").onclick = () => get("rb-context-history").click();
  function containingRoot(path) {
    const target = folderPathKey(path);
    const roots = scan.roots?.length ? scan.roots : [scan.root].filter(Boolean);
    return roots.filter(value => target === folderPathKey(value) || target.startsWith(folderPathKey(value).replace(/\/$/, "") + "/")).sort((a, b) => b.length - a.length)[0];
  }
  async function visitFolder(path) {
    const root = containingRoot(path);
    if (!root) {
      if (!api?.AddCardFolders) return;
      await api.AddCardFolders([path]);
      await updateScan();
      await openBrowserFolder(`${path}|.`);
      return;
    }
    const prefix = scan.roots?.length ? `${root}|` : "";
    const relative = path.slice(root.length).replace(/^[\\/]+/, "").replaceAll("\\", "/") || ".";
    expanded.add(prefix + ".");
    for (let parent = relative; parent !== "."; parent = parentOf(parent)) expanded.add(prefix + parent);
    await openBrowserFolder(prefix + relative);
  }

  const gameButton = get("rb-game-cards"), gameMenu = get("rb-game-folders");
  const gameSources = get("rb-game-sources"), addGames = get("rb-game-add-all");
  gameButton.hidden = !api?.CardBrowserGameFolders || !api?.AddCardFolders;
  function gameFolders() {
    return gameRequest ||= api.CardBrowserGameFolders().then(sources => {
      gameFolderLabels.clear();
      for (const source of sources) {
        if (source.available) gameFolderLabels.set(folderPathKey(source.path), source.label);
      }
      return sources;
    }).finally(() => { gameRequest = null; });
  }
  async function openGameCards(paths) {
    gameMenu.hidePopover();
    gameButton.disabled = true;
    try {
      const missing = paths.filter(path => !containingRoot(path));
      if (missing.length) {
        await api.AddCardFolders(missing);
        await updateScan();
      }
      clearTimeout(searchTimer);
      search.value = "";
      await visitFolder(paths[0]);
      get("rb-folders").querySelector(".rb-tree-row.active")?.scrollIntoView({block:"nearest"});
      if (missing.length) tell(`已添加 ${missing.length} 个游戏角色卡目录`);
    } finally {
      gameButton.disabled = false;
    }
  }
  function placeGameMenu() {
    const rect = gameButton.getBoundingClientRect();
    const top = rect.bottom+gameMenu.offsetHeight+8 <= innerHeight ? rect.bottom+4 : rect.top-gameMenu.offsetHeight-4;
    placeMenu(gameMenu,gameButton.parentElement.getBoundingClientRect().left,top);
  }
  new ResizeObserver(() => {
    if (gameMenu.matches(":popover-open")) placeGameMenu();
  }).observe(page);
  gameMenu.addEventListener("beforetoggle", event => {
    if (event.newState !== "open") return;
    gameSources.textContent = "正在检查角色卡目录…";
    addGames.hidden = true;
  });
  gameMenu.addEventListener("toggle", event => {
    if (event.newState !== "open") return;
    placeGameMenu();
    void run(async () => {
      let sources;
      try { sources = await gameFolders(); }
      catch (error) { gameSources.textContent = "无法读取游戏目录"; throw error; }
      if (!gameMenu.matches(":popover-open")) return;
      const additions = new Map();
      gameSources.replaceChildren(...sources.map(({label,path,available}) => {
        const button = document.createElement("button");
        button.type = "button";
        button.disabled = !available;
        const name = document.createElement("strong");
        const action = document.createElement("span");
        const location = document.createElement("small");
        name.textContent = label;
        location.dataset.onionLiteral = "";
        location.textContent = path || "请先设置游戏根目录";
        const added = available && containingRoot(path);
        action.textContent = !available ? (path ? "不可用" : "未设置") : added ? "打开" : "添加";
        button.title = location.textContent;
        button.append(name,action,location);
        if (available && !added) additions.set(folderPathKey(path),path);
        button.onclick = () => run(() => openGameCards([path]));
        return button;
      }));
      addGames.hidden = additions.size < 2;
      addGames.onclick = () => run(() => openGameCards([...additions.values()]));
      placeGameMenu();
    });
  });
  get("rb-game-settings").onclick = () => {
    gameMenu.hidePopover();
    void run(() => moduleAction("settings", []));
  };
  useNative("rb-context-rename-folder", async () => {
    closeContext();
    const key = contextFolder;
    const reply = await ask("重命名文件夹", contextFile, [{label:"新名称",value:folderName(key),required:true}], "重命名");
    if (reply && api?.EditCardBrowserFolder) {
      await api.EditCardBrowserFolder(key,reply[0],false);
      await selectFilter("all");
      await updateScan();
    }
  });
  useNative("rb-context-delete-folder", async () => {
    closeContext();
    const key = contextFolder;
    if (api?.EditCardBrowserFolder && await ask("删除文件夹", `将此文件夹移入回收站。\n${contextFile}`, [], "移入回收站")) {
      await api.EditCardBrowserFolder(key,"",true);
      await selectFilter("all");
      await updateScan();
    }
  });
  useNative("rb-context-history", async () => {
    closeContext();
    const history = await api?.CardBrowserHistory?.() || [];
    const summary = item => `${new Date(item.date*1000).toLocaleString()} · ${actionNames[item.action]} · 完成 ${item.count} 项，跳过 ${item.skipped} 项`;
    const text = history.map(item => summary(item) + (item.issues?.length ? `\n${item.issues.join("\n")}` : "")).join("\n") || "暂无文件操作记录。";
    const options = history.flatMap(item => [
      ...(item.retryable && api?.PreviewCardBrowserRetry ? [[`retry|${item.id}`, `重试失败项 · ${summary(item)}`]] : []),
      ...(item.undoable && api?.UndoCardBrowserOperation ? [[`undo|${item.id}`, `撤销 · ${summary(item)}`]] : [])
    ]);
    if (options.length) {
      const choice = await ask("最近操作", text, [{label:"选择操作", options}], "继续");
      if (!choice) return;
      const [action, id] = choice[0].split("|");
      if (action === "retry") await commitPlan(await api.PreviewCardBrowserRetry(id));
      else if (await ask("撤销文件操作", "还原移动和改名，或将复制的文件移入回收站。", [], "确认撤销")) {
        const result = await api.UndoCardBrowserOperation(id);
        await updateScan();
        showDialog("撤销文件操作", [`已撤销 ${result.count} 项。`, ...(result.issues || [])].join("\n"));
      }
    } else showDialog("最近操作", text);
  });
  useNative("rb-context-deps", async () => {
    closeContext();
    const card = contextCard;
    if (!card || !api?.CompletionCheck) return;
    const first = await api.CompletionCheck([{path:cardPath(card), name:card.name, kind:card.kind, game:card.game}]);
    const report = await window.onionReadCompletionReport(first);
    const rows = report.rows.map(row => `${row.name || row.guid} · ${row.local}`);
    showDialog("查看依赖", [...rows, ...(report.warnings || [])].join("\n") || "未发现需要检查的依赖。");
  });

  function renderDuplicates() {
    const cards = duplicateGroups.flatMap(group => group.cards.filter(card => !copiesOnly || group.keep !== card.id));
    const search = get("search").value.trim().toLowerCase();
    listing = {...previousListing, cards:cards.filter(card => !search || card.file.toLowerCase().includes(search)), page:1, pages:1};
    get("rb-duplicate-count").textContent = `重复组 ${duplicateGroups.length} · 建议副本 ${duplicateGroups.reduce((sum, group) => sum + group.cards.length - 1, 0)} 张`;
    renderListing(true);
  }
  function leaveDuplicates() {
    showingDuplicates = false;
    duplicateByID.clear();
    duplicateGroups = [];
    copiesOnly = false;
    listing = previousListing;
    previousListing = null;
    get("rb-duplicate-bar").hidden = true;
    get("rb-duplicate-only").setAttribute("aria-pressed", "false");
  }
  useNative("rb-duplicates", async () => {
    get("rb-cleanup-menu").hidePopover();
    if (!api?.FindCardBrowserDuplicates) { showToolEntry("查找重复卡片"); return; }
    tell("正在校验卡片内容…");
    const groups = await api.FindCardBrowserDuplicates({query:get("search").value,filter:queryFilter(),folder,recursive}) || [];
    tell("");
    if (!groups.length) { showDialog("查找重复卡片", "未找到完全相同的卡片。"); return; }
    duplicateGroups = groups;
    duplicateByID.clear();
    for (const group of groups) for (const card of group.cards) duplicateByID.set(card.id, group);
    if (!showingDuplicates) previousListing = listing;
    showingDuplicates = true;
    clearSelection();
    get("rb-duplicate-bar").hidden = false;
    renderDuplicates();
  });
  get("rb-duplicate-only").onclick = () => {
    copiesOnly = !copiesOnly;
    get("rb-duplicate-only").setAttribute("aria-pressed", String(copiesOnly));
    clearSelection();
    renderDuplicates();
  };
  useNative("rb-duplicate-exit", async () => { leaveDuplicates(); clearSelection(); await reload(); });
  useNative("rb-duplicate-delete", async () => {
    if (api?.PreviewCardBrowserDuplicateRemoval) await commitPlan(await api.PreviewCardBrowserDuplicateRemoval());
  });
  useNative("rb-context-keep", async () => {
    closeContext();
    if (!contextCard) return;
    const group = duplicateByID.get(contextCard.id);
    if (group && api?.SetCardBrowserDuplicateKeep) {
      await api.SetCardBrowserDuplicateKeep(group.id, contextCard.id);
      group.keep = contextCard.id;
      renderDuplicates();
    }
  });

  function editSelectedTag(name,add) {
    return tagUI.change([name],add);
  }
  useNative("rb-add-tag-group", async () => {
    const value = await ask("新建分组", "", [{label:"分组名称", required:true}, {label:"说明"}], "新建");
    if (value && api?.SetCardBrowserTagGroup) {
      await api.SetCardBrowserTagGroup("", {name:value[0],description:value[1],tags:[]});
      await refreshTagSettings();
    }
  });

  async function refreshTagSettings() {
    if (api?.CardBrowserTags) {
      const token=++tagRefresh;
      const state = await api.CardBrowserTags();
      if(token!==tagRefresh)return;
      tagSettings = {counts:state.counts || {}, groups:state.groups || [], favorites:state.favorites || [],
        tagged:state.tagged || 0, recent:state.recent || [], shortcuts:state.shortcuts || [], filters:state.filters || {}};
      tagUI?.settings(tagSettings,listing.counts.all||0);
      revealRememberedFolder();
    }
    get("rb-tag-count").textContent = Object.keys(tagSettings.counts).length;
    if (filter==="tags") renderTagItems();
  }

  function renderTagItems() {
    const labels = Object.keys(tagSettings.counts).sort((a,b)=>a.localeCompare(b,"zh-CN"));
    get("rb-tags-title").textContent = `标签树 (${labels.length})`;
    for (const item of get("rb-tags-panel").querySelectorAll("[data-rb-tag-filter]")) {
      item.classList.toggle("active", item.dataset.rbTagFilter === selectedTagGroup);
      item.setAttribute("aria-pressed", String(item.dataset.rbTagFilter === selectedTagGroup));
      item.lastElementChild.textContent = item.dataset.rbTagFilter === "all" ? labels.length : tagSettings.favorites.length;
      item.onclick = () => { selectedTagGroup=item.dataset.rbTagFilter; renderTagItems(); };
    }
    get("rb-tag-groups").replaceChildren(...tagSettings.groups.map(group => {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "rb-tree-row";
      row.classList.toggle("active", selectedTagGroup === group.name);
      const name = document.createElement("span"), count = document.createElement("span");
      name.textContent = group.name;
      count.textContent = group.tags?.length || 0;
      row.append(name, count);
      row.onclick = () => { selectedTagGroup=group.name; renderTagItems(); };
      row.oncontextmenu = event => {
        event.preventDefault();
        void run(async () => {
          const value = await ask("编辑标签分组", "", [{label:"分组名称", value:group.name, required:true},
            {label:"说明",value:group.description || ""}, {label:"删除此分组", type:"checkbox"}], "保存");
          if (!value) return;
          await api.SetCardBrowserTagGroup(group.name, {name:value[2] ? "" : value[0],description:value[1],tags:group.tags || []});
          selectedTagGroup = "all";
          await refreshTagSettings();
        });
      };
      return row;
    }));
    const group = tagSettings.groups.find(item => item.name === selectedTagGroup);
    const scope = selectedTagGroup === "common" ? tagSettings.favorites : group?.tags || labels;
    const query = get("rb-tag-search").value.trim().toLowerCase();
    const visible = scope.filter(name => name.toLowerCase().includes(query));
    get("rb-tag-empty").hidden = visible.length > 0;
    get("rb-tag-empty").textContent = query ? "没有匹配的标签" : "还没有标签。选中资源后，在详情标签区域添加标签。";
    get("rb-tag-items").replaceChildren(...visible.map(name => {
      const cell = document.createElement("div");
      cell.className = "rb-tag-item";
      const button = document.createElement("button"), favorite = document.createElement("button");
      const active = tagSettings.favorites.includes(name);
      button.type = favorite.type = "button";
      button.textContent = `${name} (${tagSettings.counts[name] || 0})`;
      favorite.textContent = active ? "★" : "☆";
      favorite.setAttribute("aria-label", `${active ? "取消收藏" : "收藏"} ${name}`);
      button.onclick = () => run(() => selectFilter(`tag:${name}`));
      favorite.onclick = () => run(async () => { await api.SetCardBrowserFavoriteTag(name, !active); await refreshTagSettings(); });
      button.oncontextmenu = event => {
        event.preventDefault();
        void run(async () => {
          const options = [["rename","重命名标签"], ["delete","删除标签"]];
          if (tagSettings.groups.length) options.push(["group","添加到分组"]);
          const action = await ask("标签操作", name, [{label:"操作",options}]);
          if (!action) return;
          if (action[0] === "rename") {
            const replacement = await ask("重命名标签", name, [{label:"新标签名称",value:name,required:true}], "重命名");
            if (replacement) { await api.EditCardBrowserTag(name,replacement[0]); await refreshTagSettings(); }
            return;
          }
          if (action[0] === "delete") {
            if (await ask("删除标签", `从已有卡片中移除标签「${name}」。`, [], "删除")) {
              await api.EditCardBrowserTag(name,"");
              await refreshTagSettings();
            }
            return;
          }
          const choice = await ask("添加标签到分组", name, [{label:"分组",options:tagSettings.groups.map(item=>[item.name,item.name])}], "添加");
          if (!choice) return;
          const target = tagSettings.groups.find(item => item.name === choice[0]);
          if (target) {
            await api.SetCardBrowserTagGroup(target.name, {...target,tags:[...new Set([...(target.tags || []),name])]});
            await refreshTagSettings();
          }
        });
      };
      cell.append(button, favorite);
      return cell;
    }));
  }
  get("rb-tag-search").oninput = renderTagItems;
  get("rb-card-info").onclick = () => {
    const card = firstSelected();
    if (card) showDialog("角色卡详细信息", `${filename(card)}\n${cardPath(card)}\n${card.width} × ${card.height} · ${formatBytes(card.bytes)}`);
  };

  function navigate(name) { document.querySelector(`[data-module="${name}"]`).click(); }
  function paths(kind) {
    const result = [];
    for (const card of selectedCards()) if (!kind || card.kind === kind) result.push(cardPath(card));
    return result;
  }
  async function moduleAction(name, items) {
    if (window.onionCardWindow) return api.CardWindowAction(name, JSON.stringify(items));
    switch (name) {
      case "mod-compare":
        navigate("repository");
        await window.modRepositoryUI.actions.review(2,items);
        break;
      case "settings":
        navigate("settings");
        get("settings-paths-title").scrollIntoView({block:"start"});
        break;
      case "model":
        if (!items[0]) return;
        navigate("model");
        get("model-page").dispatchEvent(new CustomEvent("onion:model-open", {detail:items[0]}));
        break;
      case "edit":
        if (!items[0] || !window.onionEditorNative) return;
        await window.onionEditorNative.load(items[0]);
        navigate("editor");
        break;
      case "editor":
        if (await window.onionEditorNative?.enqueue(items)) navigate("editor");
        break;
      case "plugins":
        if (!window.onionPluginUI) return;
        for (const path of items) window.onionPluginUI.enqueueCard(path);
        navigate("plugins");
        break;
      case "scene":
        if (!items[0]) return;
        get("scenes-page").dispatchEvent(new CustomEvent("onion:scene-select", {detail:items[0]}));
        navigate("scenes");
        break;
      case "share":
        if (!api?.ShareInspectQueue || !window.onionShareUI) return;
        await window.onionShareUI.addCards(items);
        navigate("share");
        break;
      case "completion": {
        const completion = window.onionCompletionNative;
        if (!completion) { tell("Mod 缺失补全暂不可用"); return; }
        if (completion.busy) { tell("检查队列正忙，请等待当前任务完成后重试。"); return; }
        navigate("completion");
        return completion.addBrowserCards(items);
      }
    }
  }
  useNative("rb-model", () => moduleAction("model",paths("character")));
  useNative("rb-edit-card", () => moduleAction("edit",paths("character")));
  useNative("send-card-to-editor", () => moduleAction("editor",paths("character")));
  useNative("send-card-to-plugins", () => moduleAction("plugins",paths()));
  useNative("send-card-to-scene", () => moduleAction("scene",paths("scene")));
  useNative("rb-send-share", () => moduleAction("share",paths()));
  function sendToCompletion() {
    if (selected.size) return moduleAction("completion",selectedIDs());
  }
  useNative("rb-check-selected", sendToCompletion);
  useNative("rb-send-mods", sendToCompletion);
  const sendMenu = get("rb-send-menu");
  sendMenu.addEventListener("click", event => {
    if (!event.target.closest("button"))return;
    if(sendMenu.matches(":popover-open"))sendMenu.hidePopover();
    if(get("rb-focus").contains(sendMenu))focusView.close();
  },true);

  function updateImagePosition() {
    get("rb-lightbox-pos").textContent = `${(imageIndex+1).toLocaleString()} / ${viewport.total.toLocaleString()}`;
    get("rb-prev").disabled = imageIndex <= 0;
    get("rb-next").disabled = imageIndex >= viewport.total - 1;
  }
  function showImage(card, direction=0) {
    if (get("rb-focus").open) return;
    const index = viewport?.positions.get(card);
    if (index == null || !kinds[card.kind]) return;
    setActual(false);
    imageIndex = index;
    lightbox.dataset.id = card.id;
    updateImagePosition();
    get("rb-lightbox-name").textContent = card.name;
    const state = get("rb-full-state");
    state.textContent = "读取中…";
    state.hidden = false;
    fullImage.hidden = true;
    fullImage.onload = () => {
      state.hidden = true;
      fullImage.hidden = false;
      for (const animation of fullImage.getAnimations()) animation.cancel();
      fullImage.animate([{opacity:.5,transform:`translateX(${direction*26}px) scale(.98)`},{opacity:1,transform:"none"}],
        {duration:175,easing:easeOut});
    };
    fullImage.onerror = () => { state.textContent = "预览不可用"; };
    fullImage.alt = card.name;
    fullImage.src = media("preview",card);
    if (!lightbox.open) lightbox.showModal();
  }
  function selectPreviewCard(view,card,i,focus,delta){
    selected.clear();
    selected.set(card.id,card);
    focusedCard=card.id;
    anchor=i;
    const tile=revealTile(view,i,card.id);
    if(focus)focusView.open(card,null,null,delta);
    else tile?.focus({preventScroll:true});
    repaintSelection();
  }
  async function stepImage(delta, mode="image", vertical=false) {
    const view = viewport;
    if (!view?.total) return;
    const side=mode==="side", focus=mode==="focus";
    const token = ++imageRequest;
    const currentIndex = side || focus ? view.positions.get(firstSelected()) : imageIndex;
    let start=currentIndex==null ? 0 : currentIndex+delta;
    if(vertical && currentIndex!=null){
      const row=rowForIndex(view,currentIndex), target=row+delta;
      if(target<0 || target>=view.starts.length)return;
      const column=currentIndex-view.starts[row];
      start=Math.min(view.starts[target]+column,(view.starts[target+1]??view.total)-1);
    }
    for (let i = start; i >= 0 && i < view.total; i += delta) {
      const number = Math.floor(i / view.size);
      const chunk = view.pages.get(number);
      let card = chunk?.[i % view.size] || (view.strip ? stripCard(view,i) : (await loadCards(view,number))?.[i % view.size]);
      if (card?.kind === "pending" && api?.ResolveBrowserCards) {
        // A filtered preview keeps the original order, but the pending
        // card may have finished indexing under a newer revision.
        const held=focus && ratingFilter;
        const revision=held?Math.max(view.revision,scan.revision,view.ratingRevision||0):view.revision;
        const batch = await api.ResolveBrowserCards(revision,[card.id]);
        if(token!==imageRequest || view!==viewport)return;
        if(held && batch?.length===0 && get("rb-focus").open)continue;
        card = batch?.[0] && {...batch[0],tags:card.tags,rating:card.rating};
        if (card) view.positions.set(card,i);
      }
      if (!card || token !== imageRequest || view !== viewport) return;
      if(side ? !detailOpen() || document.querySelector("dialog[open]") : !(focus ? get("rb-focus").open : lightbox.open))return;
      if (card.kind === "pending") return;
      if (!kinds[card.kind]) continue;
      if (focus || side) {
        selectPreviewCard(view,card,i,focus,delta);
      } else showImage(card,delta);
      return;
    }
  }
  const imageScroll=get("rb-image-scroll");
  function setActual(value) {
    imageScroll.classList.toggle("actual",value);
    get("rb-actual").setAttribute("aria-pressed",String(value));
    get("rb-actual").textContent=value?"适应窗口":"原始大小";
    imageScroll.scrollTo(0,0);
  }
  get("rb-actual").onclick=()=>setActual(!imageScroll.classList.contains("actual"));
  fullImage.onclick=get("rb-actual").onclick;
  let swipeStart;
  lightbox.addEventListener("touchstart",event=>{
    swipeStart=event.touches.length===1&&!imageScroll.classList.contains("actual")?event.touches[0]:null;
  },{passive:true});
  lightbox.addEventListener("touchend",event=>{
    if(!swipeStart)return;
    const dx=event.changedTouches[0].clientX-swipeStart.clientX;
    const dy=event.changedTouches[0].clientY-swipeStart.clientY;
    swipeStart=null;
    if(Math.abs(dx)>50 && Math.abs(dx)>Math.abs(dy))void run(()=>stepImage(dx<0?1:-1));
  },{passive:true});
  get("rb-lightbox-close").onclick = () => lightbox.close();
  useNative("rb-prev", () => stepImage(-1));
  useNative("rb-next", () => stepImage(1));
  lightbox.addEventListener("close", () => {
    imageRequest++;
    fullImage.removeAttribute("src");
  });
  get("close-detail").onclick = () => {
    setDetail(false);
    cardTile(focusedCard)?.focus();
  };
  get("rb-focus").addEventListener("close",()=>{
    if(!page.hidden && detailOpen() && !document.querySelector("dialog[open]") && selected.size===1)
      cardTile(firstSelected().id)?.focus({preventScroll:true});
  });
  document.addEventListener("keydown", event => {
    if (page.hidden || event.isComposing || event.defaultPrevented) return;
    const action = window.onionKeys.action(event,lightbox.open?"image":"cards");
    if (lightbox.open) {
      if (action==="imagePrev" || action==="imageNext") {
        event.preventDefault();
        void run(()=>stepImage(action==="imagePrev"?-1:1));
      } else if (action==="imageClose") {
        event.preventDefault();
        if (!event.repeat) lightbox.close();
      }
      return;
    }
    if (action==="spot" && (spot.open || !document.querySelector("dialog[open]"))) {
      event.preventDefault();
      if (spot.open) spot.close(); else openSpot();
      return;
    }
    if (document.querySelector("dialog[open]")) return;
    if(detailOpen() && !grid.hidden && !multiple && selected.size<=1 &&
       !event.ctrlKey && !event.altKey && !event.shiftKey && !event.metaKey &&
       /^(ArrowLeft|ArrowRight|ArrowUp|ArrowDown)$/.test(event.key) && !action &&
       !event.target.closest?.("input,textarea,select,[contenteditable],#rb-tabs,.rb-splitter,.rb-sidebar,#rt-panel") &&
       !page.querySelector(":popover-open") && !page.classList.contains("rb-dragging")){
      event.preventDefault();
      const delta=event.key==="ArrowLeft"||event.key==="ArrowUp"?-1:1;
      void run(()=>stepImage(delta,"side",event.key==="ArrowUp"||event.key==="ArrowDown"));
      return;
    }
    if ((action==="pageUp" || action==="pageDown") && !pager.hidden &&
        !event.target.closest?.("input, textarea, select, [contenteditable], .rb-inspector, .rb-popover") &&
        !page.querySelector(":popover-open") && !page.classList.contains("rb-dragging")) {
      event.preventDefault();
      turnPage(action==="pageDown"?1:-1);
      return;
    }
    if (action==="find") {
      event.preventDefault();
      search.focus();
      search.select();
      return;
    }
    if (action==="image" && !event.target.closest?.("input, textarea, select, [contenteditable], button:not(.rb-tile)") && !page.querySelector(":popover-open")) {
      const button = event.target.closest?.(".rb-tile");
      const index = Number(button?.dataset.index);
      const card = button && viewport ? viewport.pages.get(Math.floor(index / viewport.size))?.[index % viewport.size] : selectedCard(selected.get(focusedCard)) || firstSelected();
      if (card && kinds[card.kind]) {
        event.preventDefault();
        if (!event.repeat) showImage(card);
      }
    }
    if (action && !event.repeat && !event.target.closest?.("input, textarea, select, [contenteditable]") && (action==="paste" || !window.getSelection()?.toString())) {
      if (action==="all" && !grid.hidden && !page.querySelector(":popover-open")) {
        event.preventDefault();
        selectResults(false);
        return;
      }
      const menu=get("rb-context-menu");
      const inMenu=menu.matches(":popover-open");
      const focusedFolder=inMenu?contextFolder:event.target.closest?.("[data-folder-id]")?.dataset.folderId || "";
      const card = selectedCard(selected.get(focusedCard)) || firstSelected();
      const sourceFolder=!inMenu && selected.size ? "" : focusedFolder;
      if ((action==="copy" || action==="cut") && api?.SetCardBrowserClipboard &&
          !(inMenu && menu.hasAttribute("data-background")) &&
          (sourceFolder ? !registeredRoot(sourceFolder) : selected.size)) {
        event.preventDefault();
        if(inMenu)closeContext();
        void run(()=>copyBrowserSelection(action==="cut",sourceFolder));
      }
      if (action==="paste" && api?.PreviewCardBrowserPaste) {
        const target=focusedFolder || (inMenu && contextCard && parentFolderKey(contextCard)) ||
          folder || (card && parentFolderKey(card)) || currentPasteFolder();
        event.preventDefault();
        if(inMenu)closeContext();
        void run(()=>pasteBrowserSelection(target));
      }
    }
    if (event.key === "Escape" && !page.querySelector(".rb-popover:popover-open") &&
        inspector.classList.contains("is-open") && get("close-detail").getClientRects().length) get("close-detail").click();
  });

  function captureTab() {
    return {
      title:get("rb-location").textContent, folder, filter, tagRule, ratingFilter, genderFilter, recursive, sort, descending,
      search:search.value, density:density.value, multiple, ids:selectedIDs(), focused:focusedCard, anchor,
      position:capturePosition(), treeTop:get("rb-folders").scrollTop, expanded:[...expanded],
      hideTree:treeCollapsed, sidebarWidth,
      detail:detailOpen(),
      tagGroup:selectedTagGroup, tagSearch:get("rb-tag-search").value
    };
  }
  function applyView(state) {
    setTagRule(state.tagRule);
    ratingFilter=state.ratingFilter||"";
    genderFilter=Object.hasOwn(genders,state.genderFilter)?state.genderFilter:"";
    folder = state.folder || "";
    if (folder.includes("|") && !scan.roots?.some(root=>folderPathKey(root)===folderPathKey(folder.split("|")[0]))) folder="";
    filter = state.filter || "all";
    recursive = !!state.recursive;
    get("rb-recursive").setAttribute("aria-pressed",String(recursive));
    sort = Object.hasOwn(sortNames,state.sort) ? state.sort : "name";
    descending = !!state.descending;
    renderSort();
  }
  async function restoreTab(state) {
    deferredRefresh=false;
    tagUI.hide();
    clearTimeout(searchTimer);
    clearTimeout(springTimer);
    cardDrag.stop();
    focusView.close();
    if (lightbox.open) lightbox.close();
    for (const menu of page.querySelectorAll(".rb-popover:popover-open")) menu.hidePopover();
    if (showingDuplicates) leaveDuplicates();
    clearSelection();
    tell("");
    applyView(state);
    search.value = state.search || "";
    selectedTagGroup = state.tagGroup || "all";
    get("rb-tag-search").value = state.tagSearch || "";
    density.value = state.density ?? density.value;
    resizeSidebar(state.sidebarWidth || sidebarWidth);
    treeCollapsed=!!state.hideTree;
    setDetail(state.detail??pinned);
    showTree(!treeCollapsed && !narrowTree());
    expanded.clear();
    for (const key of state.expanded || ["."]) expanded.add(key);
    if (!state.expanded) {
      renderedRoots.clear();
      for (let node=treeNodes.get(folder);node?.parent;node=treeNodes.get(node.parent)) expanded.add(node.parent);
    }
    setMultiple(!!state.multiple);
    releaseGrid();
    viewport = null;
    await reload(false, true, state);
  }

  function tagSelection(idsOnly) {
    if(idsOnly)return {ids:selectedIDs()};
    const counts=new Map();
    for(const [id,value] of selected) {
      const tags=typeof value==="number" ? viewport.strip.tags?.[id] : value.tags;
      for(const name of tags||[])counts.set(name,(counts.get(name)||0)+1);
    }
    return {size:selected.size,first:selected.keys().next().value,counts};
  }

  // Reflect the committed transaction in the active virtual strip without
  // rebuilding the entire grid or replacing the card currently in preview.
  function patchTags(result,ids,names,local) {
    const view=viewport;
    if(!view)return;
    const edits=new Map();
    if(result.delta?.length) {
      for(const {id,tag} of result.delta) {
        if(!edits.has(id))edits.set(id,[]);
        edits.get(id).push(tag);
      }
    } else if(ids) {
      for(const id of ids)edits.set(id,names);
    } else return;
    function patch(tags,changes) {
      return result.added ? [...new Set([...(tags||[]),...changes])] :
        (tags||[]).filter(t=>!changes.includes(t));
    }
    // For a small edit the transaction already tells us which rows actually
    // changed. Update sidebar counts without re-reading the whole SQLite table.
    const precise=local&&result.delta?.length&&tagSettings.recent&&!showingDuplicates;
    let counted=!!precise;
    if(precise){
      const counts=new Map(Object.entries(tagSettings.counts));
      let tagged=tagSettings.tagged;
      for(const [id,changes] of edits){
        const card=view.strip?null:listing.cards.find(item=>item.id===id);
        if(!view.strip&&!card){counted=false;break}
        const before=(view.strip?view.strip.tags?.[id]:card.tags)||[];
        const after=patch(before,changes);
        if(Math.abs(before.length-after.length)!==changes.length){counted=false;break}
        tagged+=Number(!!after.length)-Number(!!before.length);
        for(const name of changes){
          const n=(counts.get(name)||0)+(result.added?1:-1);
          if(n>0)counts.set(name,n);else counts.delete(name);
        }
      }
      if(counted){
        tagRefresh++;
        const recent=result.added?[...new Set([...result.delta.map(d=>d.tag),...tagSettings.recent])]:tagSettings.recent;
        tagSettings={...tagSettings,counts:Object.fromEntries(counts),tagged,recent:recent.filter(t=>counts.has(t)).slice(0,12)};
        get("rb-tag-count").textContent=counts.size;
        tagUI.settings(tagSettings,listing.counts.all||0);
      }
    }
    if(view.strip) {
      const map=view.strip.tags ||= {};
      for(const [id,changes] of edits) {
        const next=patch(map[id],changes);
        if(next.length)map[id]=next;
        else delete map[id];
      }
    }
    function update(card) {
      const changes=edits.get(card.id);
      if(changes)card.tags=patch(card.tags,changes);
    }
    for(const cards of view.pages.values())for(const card of cards)update(card);
    for(const [id,value] of selected)if(typeof value!=="number"&&edits.has(id))update(value);
    for(const tile of grid.querySelectorAll(".rb-tile")) {
      const card=tile.parentElement.rbSlot?.card;
      if(card && edits.has(card.id))tile.classList.toggle("rb-starred",!!card.tags?.includes("收藏"));
    }
    repaintSelection();
    return counted;
  }
  async function saveRating(card,value) {
    const view=viewport;
    const result=await api.SetCardBrowserRating(card.id,value);
    if(!view || view!==viewport)return; // A newer view will pick up the revision through Status.
    view.ratingRevision=result.revision;
    const id=card.id;
    card.rating=value;
    if(view.strip){
      const map=view.strip.ratings ||= {};
      if(value)map[id]=value;
      else delete map[id];
    }
    const index=view.positions.get(card);
    const cached=view.pages.get(Math.floor(index/view.size))?.[index%view.size];
    if(cached?.id===id)cached.rating=value;
    const slot=cardTile(id)?.parentElement.rbSlot;
    if(slot){
      slot.card.rating=value;
      ratings.paint(slot.stars,slot.card);
    }
    const chosen=selected.get(id);
    if(chosen && typeof chosen!=="number")chosen.rating=value;
    if(get("rb-focus").open && selected.has(id))focusView.syncSelection(firstSelected());
    if(detailOpen() && selected.size===1 && selected.has(id))ratings.paint(sideStars,firstSelected());
    const local=!scan.running && result.before===scan.revision && result.revision===result.before+1;
    if(local)scan.revision=view.revision=listing.revision=result.revision;
    if(!local || ratingFilter){
      if(get("rb-focus").open||tagUI.opened())deferredRefresh=true;
      else await reload(false,true);
    }
  }
  async function commitTags(ids,names,add,token) {
    const view=viewport;
    let result;
    if(token) result=await api.UndoCardBrowserTags(token);
    else if(api?.ChangeCardBrowserTags) result=await api.ChangeCardBrowserTags(ids,names,add);
    else {
      if(!api?.SetCardBrowserTag)throw Error("当前版本不支持标签编辑");
      for(const name of names)await api.SetCardBrowserTag(ids,name,add);
      result={changed:ids.length*names.length,added:add};
    }
    if(!result.changed)return result;
    const local=view && view===viewport && !scan.running && result.before===scan.revision && result.revision===result.before+1;
    const counted=view===viewport&&patchTags(result,ids,names,local);
    if(local){
      scan.revision=result.revision;
      view.revision=listing.revision=result.revision;
    }
    const scoped=hasRule()||filter.startsWith("tag:")||!!search.value.trim();
    if(!local || token&&!result.delta?.length)await reload(false,true);
    else if(scoped){
      if(get("rb-focus").open||tagUI.opened())deferredRefresh=true;
      else await reload(false,true);
    }
    if(!counted) void run(refreshTagSettings);
    return result;
  }
  tagUI=window.createCardTags({
    get,api,run,tell,ask,selection:tagSelection,write:commitTags,step:delta=>stepImage(delta,"focus"),
    undo:token=>commitTags(null,null,false,token),
    async finish(){
      if(!deferredRefresh||get("rb-focus").open||tagUI.opened())return;
      deferredRefresh=false;
      await reload(false,true);
    },
    async shortcut(key,name){
      await api.SetCardBrowserTagShortcut(key,name);
      await refreshTagSettings();
    },
    async pin(name,value){
      await api.SetCardBrowserFavoriteTag(name,value);
      await refreshTagSettings();
    },
    async save(name,rule,remove){
      await api.SaveCardBrowserTagFilter(name,rule,remove);
      await refreshTagSettings();
      tell(remove?"已删除筛选":"已保存筛选「"+name+"」");
    },
    async filter(rule){
      setTagRule(rule);
      const base=filter==="tags"||filter.startsWith("tag:")?"all":filter;
      await selectFilter(base,folder,true);
    }
  });

  const firstWindowState = window.onionCardWindow?.Initial().then(raw => { initialState=JSON.parse(raw); });
  cardTabs=window.createCardTabs({get,api,capture:captureTab,restore:restoreTab,run,tell,action:moduleAction});
  const intake=window.createCardIntake({
    get,api,
    roots:()=>scan.roots?.length?scan.roots:[scan.root].filter(Boolean),
    current:key=>key?absolute(key):folder?absolute(folder):"",
    async collected(path){
      if(!containingRoot(path))await api.AddCardFolders([path]);
      await updateScan();
    },
    async reveal(path){
      search.value="";
      setTagRule({});
      filter="all";
      genderFilter=ratingFilter="";
      recursive=true;
      get("rb-recursive").setAttribute("aria-pressed","true");
      sort="modified";
      descending=true;
      renderSort();
      setMultiple(false);
      await visitFolder(path);
    }
  });
  // The native drop callback supplies absolute paths after the DOM drop.
  // Remember the destination and modifiers from the original pointer event.
  let cardDrop;
  const dropFolder = node => node?.closest(".rb-folder-row, .rb-tab[data-folder-id]")?.dataset.folderId;
  const dropTag=node=>node?.closest("[data-tag-drop]")?.dataset.tagDrop;
  document.addEventListener("drop", event => {
    if (page.hidden || !event.dataTransfer?.types.includes("Files")) return;
    cardDrop = {x:event.clientX, y:event.clientY, destination:dropFolder(event.target),tag:dropTag(event.target),
      move:event.shiftKey, control:event.ctrlKey, forced:event.shiftKey || event.ctrlKey, at:performance.now()};
  }, true);
  window.onionCardDrop = (x,y,paths) => {
    if(focusView.dropMods(paths)){cardDrop=null;return}
    const same = cardDrop && cardDrop.x===x && cardDrop.y===y && performance.now()-cardDrop.at<2000;
    const target=document.elementFromPoint(x,y);
    const detail = same ? {...cardDrop,paths} : {paths,destination:dropFolder(target),tag:dropTag(target)};
    cardDrop = null;
    if(intake.drop(paths,detail.destination,target))return;
    page.dispatchEvent(new CustomEvent("onion:card-browser-drop",{detail}));
  };
  if (window.onionCardWindow) window.runtime.OnFileDrop(window.onionCardDrop, true);
  get("pick").disabled = !api?.ChooseFolder;
  fitTree();
  setPin(pinned);
  if(pinned)setDetail(true);
  renderEmpty();
  if (api?.Status) void run(updateScan);
})();
