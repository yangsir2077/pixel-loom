(() => {
  "use strict";

  const TOKEN = document.querySelector('meta[name="studio-token"]')?.content || "";
  const APP_VERSION = document.querySelector('meta[name="app-version"]')?.content || "";
  const qs = new URLSearchParams(window.location.search);

  const $ = (id) => document.getElementById(id);
  const stageCanvas = $("stage-canvas");
  const stageCtx = stageCanvas.getContext("2d");
  const navCanvas = $("navigator-canvas");
  const navCtx = navCanvas.getContext("2d");

  const SKIN_PRESETS = {
    solar_gold: { target: ["#7a3a10", "#c97418", "#ffb336", "#fff1a8"], label: "暖金烈阳换肤" },
    jade_flame: { target: ["#0e4a38", "#189468", "#42e39c", "#d6ffeb"], label: "翠焰毒灵换肤" },
    crimson_ember: { target: ["#631420", "#b82538", "#ff5947", "#ffd2a6"], label: "绯红熔岩换肤" },
    arcane_violet: { target: ["#3b1763", "#7632b8", "#b96eff", "#f2dbff"], label: "幽紫秘法换肤" },
  };

  const state = {
    doc: null,
    view: {
      tool: "pen",
      brushSize: 1,
      symmetry: "off",
      filled: true,
      grid: false,
      onion: false,
      tile3x3: qs.get("tile") === "1",
      backdrop: "checker",
      timelineView: qs.get("timeline") === "filmstrip" ? "filmstrip" : "matrix",
      activeColor: "#38bdf8",
      activeColorIdx: 22,
      paletteCollapsed: false,
      playing: false,
      playFrame: 0,
      playSpeed: 1,
      zoom: 9,
      panX: 0,
      panY: 0,
      fittedOnce: false,
      hover: null,
      spaceDown: false,
    },
    gesture: null,
    frameImages: new Map(), // frameIdx -> HTMLImageElement
    imageRevisionKey: "",
    samplingCanvas: document.createElement("canvas"),
    samplingCtx: null,
    samplingKey: "",
    playTimer: null,
    pollTimer: null,
    cmdIndex: 0,
    cmdFiltered: [],
    pixelizeDataUrl: null,
    pixelizeFilename: "",
  };
  state.samplingCtx = state.samplingCanvas.getContext("2d", { willReadFrequently: true });

  // ---------- HTTP Client ----------
  async function api(method, path, body = null) {
    const opts = {
      method,
      headers: { "X-Studio-Token": TOKEN },
    };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (err) {
      throw new Error("无法连接到本地 Studio 后台（可能窗口已断开或上传体积过大）。请检查右上角状态灯，或关闭旧窗口后重新打开「打开像素织机.cmd」。");
    }
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      if (typeof data.error === "string" && data.error.startsWith("Unknown API endpoint:")) {
        throw new Error("后台运行的是旧版 Studio 服务，请关闭窗口后重新打开「打开像素织机.cmd」以加载新接口。");
      }
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function frameUrl(frameIdx, scale = 1, checker = 0, revKey = "") {
    const k = revKey || `${state.doc?.document_id || "x"}-${state.doc?.revision || 0}`;
    return `/api/frame.png?frame=${frameIdx}&scale=${scale}&checker=${checker}&r=${encodeURIComponent(k)}&token=${encodeURIComponent(TOKEN)}`;
  }

  function showToast(msg, isError = false) {
    const stack = $("toast-stack");
    while (stack.children.length >= 3) {
      stack.firstElementChild.remove();
    }
    const el = document.createElement("div");
    el.className = `toast${isError ? " error" : ""}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 2600);
  }

  // ---------- Command Execution ----------
  async function runOps(ops, label, extra = {}) {
    try {
      const data = await api("POST", "/api/command", {
        ops,
        label,
        symmetry: state.view.symmetry,
        ...extra,
      });
      applyServerState(data, { fromSelf: true });
      return data;
    } catch (err) {
      showToast(err.message, true);
      return null;
    }
  }

  async function postAction(path, body = {}, labelToast = "") {
    try {
      const data = await api("POST", path, body);
      applyServerState(data, { fromSelf: true });
      if (labelToast) showToast(labelToast);
      return data;
    } catch (err) {
      showToast(err.message, true);
      return null;
    }
  }

  // ---------- State Application & Frame Preloading ----------
  function applyServerState(data, { fromSelf = false } = {}) {
    if (!data || data.unchanged) return;
    const prevKey = state.doc ? `${state.doc.document_id}:${state.doc.revision}` : "";
    const prevDocId = state.doc?.document_id || "";
    const prevSize = state.doc ? `${state.doc.width}x${state.doc.height}` : "";
    state.doc = data;
    const newKey = `${data.document_id}:${data.revision}`;
    const newSize = `${data.width}x${data.height}`;

    if (prevKey && prevKey !== newKey && !fromSelf) {
      showToast(`AI / 外部已同步更新 · r${data.revision}`);
    }

    if (newKey !== state.imageRevisionKey) {
      state.imageRevisionKey = newKey;
      preloadFrames(data, newKey);
    }

    if (!state.view.fittedOnce || prevSize !== newSize || prevDocId !== data.document_id) {
      fitCanvas();
      state.view.fittedOnce = true;
    }

    // Keep active color valid if palette changed
    const pal = data.palette || [];
    if (pal.length && (state.view.activeColorIdx === null || state.view.activeColorIdx >= pal.length)) {
      const firstOpaque = pal.findIndex((c) => !c.endsWith("00"));
      state.view.activeColorIdx = firstOpaque >= 0 ? firstOpaque : 0;
      state.view.activeColor = normalizeHex(pal[state.view.activeColorIdx] || "#ffffffff");
    }

    renderAll();
  }

  function preloadFrames(doc, revKey) {
    const count = (doc.frames || []).length;
    for (let i = 0; i < count; i++) {
      const img = new Image();
      img.onload = () => {
        if (state.imageRevisionKey !== revKey) return;
        state.frameImages.set(i, img);
        if (i === currentDisplayFrame() || i === (currentDisplayFrame() - 1 + count) % count) {
          renderStage();
          renderNavigator();
        }
      };
      img.src = frameUrl(i, 1, 0, revKey);
    }
  }

  function currentDisplayFrame() {
    if (!state.doc) return 0;
    const n = Math.max(1, (state.doc.frames || []).length);
    return (state.view.playing ? state.view.playFrame : state.doc.active_frame) % n;
  }

  // ---------- Color Helpers ----------
  function normalizeHex(val) {
    let s = String(val || "").trim();
    if (!s.startsWith("#")) s = "#" + s;
    if (s.length === 7) return s.toLowerCase() + "ff";
    if (s.length === 9) return s.toLowerCase();
    return "#ffffffff";
  }

  function shortHex(val) {
    const h = normalizeHex(val);
    return h.endsWith("ff") ? h.slice(0, 7).toUpperCase() : h.toUpperCase();
  }

  function activePaintColor() {
    if (state.view.tool === "eraser") return 0;
    if (state.view.activeColorIdx === 0) return 0;
    return state.view.activeColor;
  }

  function pickColorValue(hexOrIndex) {
    const pal = state.doc?.palette || [];
    if (typeof hexOrIndex === "number" && pal[hexOrIndex]) {
      state.view.activeColorIdx = hexOrIndex;
      state.view.activeColor = normalizeHex(pal[hexOrIndex]);
    } else {
      const norm = normalizeHex(hexOrIndex);
      const found = pal.findIndex((c) => normalizeHex(c) === norm);
      state.view.activeColorIdx = found >= 0 ? found : null;
      state.view.activeColor = norm;
    }
    syncColorHero();
    renderPalette();
  }

  // ---------- Stage Math & Rendering ----------
  function resizeStageCanvas() {
    const rect = $("canvas-stage").getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(1, Math.floor(rect.width * dpr));
    const h = Math.max(1, Math.floor(rect.height * dpr));
    if (stageCanvas.width !== w || stageCanvas.height !== h) {
      stageCanvas.width = w;
      stageCanvas.height = h;
    }
    return { width: rect.width, height: rect.height, dpr };
  }

  function fitCanvas() {
    if (!state.doc) return;
    const rect = $("canvas-stage").getBoundingClientRect();
    const padW = Math.max(120, rect.width - 110);
    const padH = Math.max(120, rect.height - 110);
    const z = Math.max(1, Math.min(36, Math.floor(Math.min(padW / state.doc.width, padH / state.doc.height))));
    state.view.zoom = z;
    state.view.panX = 0;
    state.view.panY = 0;
  }

  function stageOrigin(viewRect) {
    const w = state.doc.width * state.view.zoom;
    const h = state.doc.height * state.view.zoom;
    return {
      ox: Math.round((viewRect.width - w) / 2 + state.view.panX),
      oy: Math.round((viewRect.height - h) / 2 + state.view.panY),
      w,
      h,
    };
  }

  function clientToPixel(clientX, clientY) {
    if (!state.doc) return null;
    const rect = stageCanvas.getBoundingClientRect();
    const { ox, oy } = stageOrigin(rect);
    const x = Math.floor((clientX - rect.left - ox) / state.view.zoom);
    const y = Math.floor((clientY - rect.top - oy) / state.view.zoom);
    return { x, y, inside: x >= 0 && y >= 0 && x < state.doc.width && y < state.doc.height };
  }

  function drawCheckerBackdrop(ctx, x, y, w, h, z) {
    ctx.fillStyle = "#1c1c21";
    ctx.fillRect(x, y, w, h);
    const cell = Math.max(6, Math.min(16, Math.round(z)));
    ctx.fillStyle = "#25252b";
    const cols = Math.ceil(w / cell);
    const rows = Math.ceil(h / cell);
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        if ((r + c) % 2 === 1) {
          const rx = x + c * cell;
          const ry = y + r * cell;
          ctx.fillRect(rx, ry, Math.min(cell, x + w - rx), Math.min(cell, y + h - ry));
        }
      }
    }
  }

  function renderStage() {
    if (!state.doc) return;
    const view = resizeStageCanvas();
    const dpr = view.dpr;
    stageCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    stageCtx.clearRect(0, 0, view.width, view.height);

    const { ox, oy, w, h } = stageOrigin(view);
    const z = state.view.zoom;
    const frameIdx = currentDisplayFrame();
    const frameImg = state.frameImages.get(frameIdx);

    // Subtle ambient drop shadow under canvas frame
    stageCtx.save();
    stageCtx.shadowColor = "rgba(0, 0, 0, 0.65)";
    stageCtx.shadowBlur = 28;
    stageCtx.shadowOffsetY = 8;
    stageCtx.fillStyle = "#141417";
    stageCtx.fillRect(ox, oy, w, h);
    stageCtx.restore();

    // Optional 3x3 seamless tile preview around main canvas
    if (state.view.tile3x3 && frameImg) {
      stageCtx.save();
      stageCtx.imageSmoothingEnabled = false;
      stageCtx.globalAlpha = 0.45;
      for (let ty = -1; ty <= 1; ty++) {
        for (let tx = -1; tx <= 1; tx++) {
          if (tx === 0 && ty === 0) continue;
          const gx = ox + tx * w;
          const gy = oy + ty * h;
          stageCtx.fillStyle = state.view.backdrop === "light" ? "#d4d4dc" : "#18181b";
          stageCtx.fillRect(gx, gy, w, h);
          stageCtx.drawImage(frameImg, gx, gy, w, h);
        }
      }
      stageCtx.restore();
    }

    // Main canvas backdrop
    if (state.view.backdrop === "checker") {
      drawCheckerBackdrop(stageCtx, ox, oy, w, h, z);
    } else if (state.view.backdrop === "dark") {
      stageCtx.fillStyle = "#0b0b0d";
      stageCtx.fillRect(ox, oy, w, h);
    } else {
      stageCtx.fillStyle = "#e4e4ea";
      stageCtx.fillRect(ox, oy, w, h);
    }

    stageCtx.imageSmoothingEnabled = false;

    // Onion skin
    const framesCount = (state.doc.frames || []).length;
    if (state.view.onion && framesCount > 1 && !state.view.playing) {
      const prevIdx = (frameIdx - 1 + framesCount) % framesCount;
      const prevImg = state.frameImages.get(prevIdx);
      if (prevImg) {
        stageCtx.save();
        stageCtx.globalAlpha = 0.24;
        stageCtx.drawImage(prevImg, ox, oy, w, h);
        stageCtx.restore();
      }
    }

    // Active frame pixels
    if (frameImg) {
      stageCtx.drawImage(frameImg, ox, oy, w, h);
    }

    // Live local gesture preview overlay
    drawGesturePreview(stageCtx, ox, oy, z);

    // Pixel grid
    if (state.view.grid && z >= 6) {
      stageCtx.strokeStyle = "rgba(255, 255, 255, 0.08)";
      stageCtx.lineWidth = 1;
      stageCtx.beginPath();
      for (let x = 1; x < state.doc.width; x++) {
        const px = ox + x * z + 0.5;
        stageCtx.moveTo(px, oy);
        stageCtx.lineTo(px, oy + h);
      }
      for (let y = 1; y < state.doc.height; y++) {
        const py = oy + y * z + 0.5;
        stageCtx.moveTo(ox, py);
        stageCtx.lineTo(ox + w, py);
      }
      stageCtx.stroke();
    }

    // Document selection marquee
    if (state.doc.selection) {
      const [sx, sy, sw, sh] = state.doc.selection;
      stageCtx.save();
      stageCtx.strokeStyle = "#ffffff";
      stageCtx.lineWidth = 1;
      stageCtx.setLineDash([4, 4]);
      stageCtx.strokeRect(ox + sx * z + 0.5, oy + sy * z + 0.5, sw * z, sh * z);
      stageCtx.restore();
    }

    // Canvas border ring
    stageCtx.strokeStyle = state.view.tile3x3 ? "rgba(76, 139, 245, 0.65)" : "rgba(255, 255, 255, 0.14)";
    stageCtx.lineWidth = 1;
    stageCtx.strokeRect(ox - 0.5, oy - 0.5, w + 1, h + 1);

    // Symmetry axes guide
    if (state.view.symmetry !== "off") {
      stageCtx.save();
      stageCtx.strokeStyle = "rgba(76, 139, 245, 0.35)";
      stageCtx.setLineDash([4, 4]);
      if (state.view.symmetry.includes("x")) {
        const mx = ox + (state.doc.width / 2) * z;
        stageCtx.beginPath();
        stageCtx.moveTo(mx, oy);
        stageCtx.lineTo(mx, oy + h);
        stageCtx.stroke();
      }
      if (state.view.symmetry.includes("y")) {
        const my = oy + (state.doc.height / 2) * z;
        stageCtx.beginPath();
        stageCtx.moveTo(ox, my);
        stageCtx.lineTo(ox + w, my);
        stageCtx.stroke();
      }
      stageCtx.restore();
    }

    // Hover brush reticle
    if (state.view.hover && state.view.hover.inside && !state.view.playing) {
      const hx = ox + state.view.hover.x * z;
      const hy = oy + state.view.hover.y * z;
      stageCtx.strokeStyle = "rgba(255, 255, 255, 0.72)";
      stageCtx.lineWidth = 1;
      stageCtx.strokeRect(hx + 0.5, hy + 0.5, z - 1, z - 1);
    }

    // HUD zoom readout
    $("hud-zoom").textContent = `${Math.round(z * 100)}%`;
    $("hud-dims").textContent = `${state.doc.width}×${state.doc.height}`;
  }

  function rasterPointsLine(x1, y1, x2, y2) {
    const pts = [];
    const dx = Math.abs(x2 - x1);
    const dy = Math.abs(y2 - y1);
    const sx = x1 < x2 ? 1 : -1;
    const sy = y1 < y2 ? 1 : -1;
    let err = dx - dy;
    let cx = x1;
    let cy = y1;
    while (true) {
      pts.push([cx, cy]);
      if (cx === x2 && cy === y2) break;
      const e2 = 2 * err;
      if (e2 > -dy) { err -= dy; cx += sx; }
      if (e2 < dx) { err += dx; cy += sy; }
    }
    return pts;
  }

  function reflectPreviewPoints(pts) {
    const w = state.doc.width;
    const h = state.doc.height;
    const sym = state.view.symmetry;
    if (sym === "off") return pts;
    const out = [...pts];
    for (const [x, y] of pts) {
      if (sym.includes("x")) out.push([w - 1 - x, y]);
      if (sym.includes("y")) out.push([x, h - 1 - y]);
      if (sym === "xy") out.push([w - 1 - x, h - 1 - y]);
    }
    return out;
  }

  function drawGesturePreview(ctx, ox, oy, z) {
    const g = state.gesture;
    if (!g) return;
    if (g.kind === "select") {
      const rx = Math.min(g.x0, g.x1);
      const ry = Math.min(g.y0, g.y1);
      const rw = Math.abs(g.x1 - g.x0) + 1;
      const rh = Math.abs(g.y1 - g.y0) + 1;
      ctx.save();
      ctx.fillStyle = "rgba(76, 139, 245, 0.14)";
      ctx.fillRect(ox + rx * z, oy + ry * z, rw * z, rh * z);
      ctx.strokeStyle = "#4c8bf5";
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(ox + rx * z + 0.5, oy + ry * z + 0.5, rw * z, rh * z);
      ctx.restore();
      return;
    }

    let pts = [];
    if (g.kind === "stroke") {
      pts = g.points;
    } else if (g.kind === "line") {
      pts = rasterPointsLine(g.x0, g.y0, g.x1, g.y1);
    } else if (g.kind === "rect" || g.kind === "ellipse") {
      const rx = Math.min(g.x0, g.x1);
      const ry = Math.min(g.y0, g.y1);
      const rw = Math.abs(g.x1 - g.x0) + 1;
      const rh = Math.abs(g.y1 - g.y0) + 1;
      ctx.save();
      ctx.strokeStyle = state.view.activeColor.endsWith("00")
        ? "rgba(255, 255, 255, 0.72)"
        : shortHex(state.view.activeColor);
      ctx.lineWidth = Math.max(1, z * 0.15);
      ctx.strokeRect(ox + rx * z, oy + ry * z, rw * z, rh * z);
      ctx.restore();
      return;
    }

    if (!pts.length) return;
    const isErase = g.erase;
    const allPts = reflectPreviewPoints(pts);
    const half = Math.floor((state.view.brushSize - 1) / 2);
    ctx.save();
    ctx.fillStyle = isErase ? "rgba(229, 83, 83, 0.5)" : shortHex(state.view.activeColor);
    for (const [px, py] of allPts) {
      for (let dy = 0; dy < state.view.brushSize; dy++) {
        for (let dx = 0; dx < state.view.brushSize; dx++) {
          const xx = px - half + dx;
          const yy = py - half + dy;
          if (xx >= 0 && yy >= 0 && xx < state.doc.width && yy < state.doc.height) {
            ctx.fillRect(ox + xx * z, oy + yy * z, z, z);
          }
        }
      }
    }
    ctx.restore();
  }

  function renderNavigator() {
    if (!state.doc) return;
    const frameIdx = currentDisplayFrame();
    const img = state.frameImages.get(frameIdx);
    const maxW = 216;
    const maxH = 94;
    const scale = Math.max(1, Math.min(4, Math.floor(Math.min(maxW / state.doc.width, maxH / state.doc.height))));
    const w = state.doc.width * scale;
    const h = state.doc.height * scale;
    navCanvas.width = w;
    navCanvas.height = h;
    navCtx.imageSmoothingEnabled = false;
    navCtx.clearRect(0, 0, w, h);
    if (img) navCtx.drawImage(img, 0, 0, w, h);
    $("nav-meta").textContent = `${state.doc.width}×${state.doc.height} · ${(state.doc.frames || []).length}f`;
  }

  // ---------- Eyedropper Direct Sampling ----------
  function samplePixelFromFrame(x, y) {
    const frameIdx = currentDisplayFrame();
    const img = state.frameImages.get(frameIdx);
    if (!img || !state.doc) return null;
    const key = `${state.imageRevisionKey}:${frameIdx}`;
    if (state.samplingKey !== key) {
      state.samplingCanvas.width = state.doc.width;
      state.samplingCanvas.height = state.doc.height;
      state.samplingCtx.clearRect(0, 0, state.doc.width, state.doc.height);
      state.samplingCtx.drawImage(img, 0, 0);
      state.samplingKey = key;
    }
    const px = state.samplingCtx.getImageData(x, y, 1, 1).data;
    if (px[3] === 0) return "#00000000";
    const hex = "#" + [px[0], px[1], px[2], px[3]].map((v) => v.toString(16).padStart(2, "0")).join("");
    return hex;
  }

  // ---------- UI Renderers ----------
  function renderAll() {
    if (!state.doc) return;
    renderHeader();
    syncColorHero();
    renderPalette();
    renderLayers();
    renderTimeline();
    renderNavigator();
    renderStage();
  }

  function renderHeader() {
    const d = state.doc;
    $("project-title").textContent = d.name || "Untitled";
    $("project-dirty-dot").classList.toggle("hidden", !d.unsaved_changes);
    $("btn-undo").disabled = !d.can_undo;
    $("btn-redo").disabled = !d.can_redo;
    $("mcp-text").textContent = `MCP · r${d.revision}`;

    const scoreChip = $("audit-score-chip");
    const sc = d.audit_score ?? 100;
    scoreChip.textContent = String(sc);
    scoreChip.classList.toggle("warn", sc < 90);

    // Populate popover project switcher
    const plist = $("popover-project-list");
    plist.innerHTML = "";
    const rawList = Array.isArray(d.projects) ? d.projects : (d.projects?.items || []);
    const activeWs = String(d.workspace || "").toLowerCase().replace(/[\\/]+$/, "");
    const items = rawList
      .filter((p) => p && p.available !== false && !p.deleted && p.status !== "deleted")
      .sort((a, b) => {
        const aInWs = activeWs && String(a.path || "").toLowerCase().startsWith(activeWs + "\\") ? 1 : 0;
        const bInWs = activeWs && String(b.path || "").toLowerCase().startsWith(activeWs + "\\") ? 1 : 0;
        if (aInWs !== bInWs) return bInWs - aInWs;
        return (b.number || 0) - (a.number || 0);
      });
    if (!items.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding:6px 8px;color:var(--text-muted);font-size:11.5px;";
      empty.textContent = "暂无已保存工程";
      plist.appendChild(empty);
    } else {
      for (const proj of items.slice(0, 16)) {
        const btn = document.createElement("button");
        btn.className = `menu-item${proj.active ? " active" : ""}`;
        const dims = proj.width && proj.height
          ? `${proj.width}×${proj.height}${proj.frames > 1 ? `·${proj.frames}f` : ""}`
          : (proj.size || "");
        btn.title = proj.path || proj.name || "";
        btn.innerHTML = `<span>${escapeHtml(proj.name || "Untitled")}</span><kbd>${escapeHtml(dims)}</kbd>`;
        btn.onclick = () => {
          $("project-popover").classList.add("hidden");
          state.view.fittedOnce = false;
          postAction("/api/projects", { action: "switch", project_id: proj.id });
        };
        plist.appendChild(btn);
      }
    }

    // Populate palette presets dropdowns once
    const presets = d.palettes_list || [];
    for (const selId of ["preset-select", "new-palette"]) {
      const sel = $(selId);
      if (sel.options.length !== presets.length) {
        const cur = sel.value || "sweetie16";
        sel.innerHTML = "";
        for (const p of presets) {
          const opt = document.createElement("option");
          opt.value = p;
          opt.textContent = p;
          sel.appendChild(opt);
        }
        if (presets.includes(cur)) sel.value = cur;
      }
    }
  }

  function syncColorHero() {
    const col = state.view.activeColor;
    const isTransparent = col.endsWith("00");
    $("active-swatch-box").style.background = isTransparent ? "#1c1c21" : shortHex(col);
    $("hex-input").value = isTransparent ? "TRANSPARENT" : shortHex(col);
    if (!isTransparent) {
      $("native-color-picker").value = shortHex(col).slice(0, 7);
    }
  }

  function renderPalette() {
    const pal = state.doc?.palette || [];
    $("palette-count").textContent = `${pal.length} 色`;
    const grid = $("swatch-grid");
    grid.innerHTML = "";
    pal.forEach((hex, idx) => {
      const btn = document.createElement("button");
      const isTransparent = normalizeHex(hex).endsWith("00");
      btn.className = `swatch${isTransparent ? " transparent-swatch" : ""}${idx === state.view.activeColorIdx ? " active" : ""}`;
      if (!isTransparent) btn.style.background = hex.slice(0, 7);
      btn.title = `#${idx} · ${isTransparent ? "透明橡皮" : hex.slice(0, 7).toUpperCase()}`;
      btn.onclick = () => pickColorValue(idx);
      grid.appendChild(btn);
    });
  }

  function renderLayers() {
    const layers = state.doc?.layers || [];
    const activeId = state.doc?.active_layer;
    $("layers-count").textContent = `(${layers.length})`;
    const list = $("layers-list");
    list.innerHTML = "";

    // Top-to-bottom stack order (reverse array)
    const ordered = [...layers].reverse();
    let activeLayerObj = layers[0];

    for (const layer of ordered) {
      if (layer.id === activeId) activeLayerObj = layer;
      const row = document.createElement("div");
      row.className = `layer-row${layer.id === activeId ? " active" : ""}${layer.visible ? "" : " hidden-layer"}`;

      const eye = document.createElement("button");
      eye.className = `layer-toggle${layer.visible ? "" : " off"}`;
      eye.title = layer.visible ? "隐藏图层" : "显示图层";
      eye.innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>`;
      eye.onclick = (e) => {
        e.stopPropagation();
        runOps([{ op: "layer_set", layer: layer.id, visible: !layer.visible }], layer.visible ? "隐藏图层" : "显示图层");
      };

      const lock = document.createElement("button");
      lock.className = `layer-toggle${layer.locked ? "" : " off"}`;
      lock.title = layer.locked ? "解锁图层" : "锁定图层";
      lock.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>`;
      lock.onclick = (e) => {
        e.stopPropagation();
        runOps([{ op: "layer_set", layer: layer.id, locked: !layer.locked }], layer.locked ? "解锁图层" : "锁定图层");
      };

      const nameEl = document.createElement("span");
      nameEl.className = "layer-name";
      nameEl.textContent = layer.name;
      nameEl.ondblclick = (e) => {
        e.stopPropagation();
        const next = prompt("重命名图层：", layer.name);
        if (next && next.trim() && next.trim() !== layer.name) {
          runOps([{ op: "layer_set", layer: layer.id, name: next.trim() }], "重命名图层");
        }
      };

      row.append(eye, lock, nameEl);

      if (layer.blend_mode && layer.blend_mode !== "normal") {
        const tag = document.createElement("span");
        tag.className = "layer-blend-tag";
        tag.textContent = layer.blend_mode;
        row.appendChild(tag);
      }

      row.onclick = () => {
        if (layer.id !== activeId) {
          runOps([{ op: "select", layer: layer.id }], "切换图层");
        }
      };
      list.appendChild(row);
    }

    if (activeLayerObj) {
      $("blend-mode-select").value = activeLayerObj.blend_mode || "normal";
      $("opacity-slider").value = activeLayerObj.opacity ?? 255;
      $("opacity-val").textContent = String(activeLayerObj.opacity ?? 255);
    }
    const activeIdx = layers.findIndex((l) => l.id === activeId);
    $("btn-layer-del").disabled = layers.length <= 1;
    $("btn-layer-up").disabled = activeIdx < 0 || activeIdx >= layers.length - 1;
    $("btn-layer-down").disabled = activeIdx <= 0;
  }

  function renderTimeline() {
    const frames = state.doc?.frames || [];
    $("btn-frame-del").disabled = frames.length <= 1;
    const activeFrame = state.doc?.active_frame ?? 0;
    const totalMs = frames.reduce((sum, f) => sum + (f.duration_ms || 100), 0);
    const fps = frames.length && totalMs ? ((frames.length * 1000) / totalMs).toFixed(1) : "0.0";
    const dispFrame = currentDisplayFrame();
    $("timeline-telemetry").textContent = `${(totalMs / 1000).toFixed(2)}s · ${fps} FPS · ${String(dispFrame + 1).padStart(2, "0")} / ${String(frames.length).padStart(2, "0")} 帧`;

    if (frames[activeFrame]) {
      $("frame-dur-input").value = frames[activeFrame].duration_ms;
    }

    const playBtn = $("btn-play");
    playBtn.classList.toggle("playing", state.view.playing);
    $("play-label").textContent = state.view.playing ? "暂停" : "播放";
    $("play-icon").innerHTML = state.view.playing
      ? '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>'
      : '<polygon points="6 4 20 12 6 20 6 4"/>';

    const body = $("timeline-body");
    body.innerHTML = "";

    if (state.view.timelineView === "filmstrip") {
      const strip = document.createElement("div");
      strip.className = "filmstrip-row";
      frames.forEach((f, idx) => {
        const card = document.createElement("div");
        card.className = `film-card${idx === dispFrame ? " active" : ""}`;
        const thumb = document.createElement("div");
        thumb.className = "film-thumb-box";
        const img = document.createElement("img");
        img.src = frameUrl(idx, 1, 0, state.imageRevisionKey);
        img.alt = `Frame ${idx + 1}`;
        thumb.appendChild(img);
        const meta = document.createElement("div");
        meta.className = "film-meta";
        meta.textContent = `${String(idx + 1).padStart(2, "0")} · ${f.duration_ms}ms`;
        card.append(thumb, meta);
        card.onclick = () => selectFrame(idx);
        strip.appendChild(card);
      });
      body.appendChild(strip);
      return;
    }

    // Aseprite Cel Matrix (Layers × Frames)
    const matrix = document.createElement("div");
    matrix.className = "cel-matrix";

    // Header row
    const headRow = document.createElement("div");
    headRow.className = "matrix-row matrix-header";
    const corner = document.createElement("div");
    corner.className = "matrix-layer-col";
    corner.textContent = "图层 \\ 帧";
    headRow.appendChild(corner);

    frames.forEach((f, idx) => {
      const col = document.createElement("div");
      col.className = `matrix-cell${idx === dispFrame ? " active-col" : ""}`;
      col.textContent = String(idx + 1).padStart(2, "0");
      col.title = `第 ${idx + 1} 帧 (${f.duration_ms}ms)`;
      col.onclick = () => selectFrame(idx);
      headRow.appendChild(col);
    });
    matrix.appendChild(headRow);

    const layers = [...(state.doc.layers || [])].reverse();
    const celMap = state.doc.cel_matrix || {};
    for (const layer of layers) {
      const row = document.createElement("div");
      row.className = "matrix-row";
      const lcol = document.createElement("div");
      lcol.className = `matrix-layer-col${layer.id === state.doc.active_layer ? " active-layer" : ""}`;
      lcol.textContent = layer.name;
      lcol.onclick = () => runOps([{ op: "select", layer: layer.id }], "选择图层");
      row.appendChild(lcol);

      const hasPixelsArr = celMap[layer.id] || [];
      frames.forEach((_, idx) => {
        const cell = document.createElement("div");
        const isSel = layer.id === state.doc.active_layer && idx === dispFrame;
        cell.className = `matrix-cell${idx === dispFrame ? " active-col" : ""}${isSel ? " selected-cel" : ""}`;
        const dot = document.createElement("span");
        dot.className = `cel-dot${hasPixelsArr[idx] ? " filled" : ""}`;
        cell.appendChild(dot);
        cell.onclick = () => {
          stopPlay();
          runOps([{ op: "select", layer: layer.id, frame: idx }], `定位 ${layer.name} · 帧${idx + 1}`);
        };
        row.appendChild(cell);
      });
      matrix.appendChild(row);
    }

    body.appendChild(matrix);
  }

  function selectFrame(idx) {
    stopPlay();
    if (!state.doc) return;
    runOps([{ op: "select", frame: idx }], `第 ${idx + 1} 帧`);
  }

  // ---------- Playback ----------
  function togglePlay() {
    if (!state.doc || (state.doc.frames || []).length < 2) {
      showToast("当前至少需要 2 帧才能播放动画");
      return;
    }
    if (state.view.playing) {
      stopPlay(false);
    } else {
      state.view.playing = true;
      state.view.playFrame = state.doc.active_frame;
      schedulePlayTick();
      renderTimeline();
    }
  }

  function stopPlay(resetToZero = true) {
    if (state.playTimer) {
      clearTimeout(state.playTimer);
      state.playTimer = null;
    }
    state.view.playing = false;
    if (resetToZero && state.doc && state.doc.active_frame !== 0) {
      state.view.playFrame = 0;
      runOps([{ op: "select", frame: 0 }], "回到第 1 帧");
      return;
    }
    renderStage();
    renderNavigator();
    renderTimeline();
  }

  function schedulePlayTick() {
    if (!state.view.playing || !state.doc) return;
    const frames = state.doc.frames || [];
    const ms = Math.max(16, Math.round((frames[state.view.playFrame]?.duration_ms || 100) / state.view.playSpeed));
    state.playTimer = setTimeout(() => {
      if (!state.view.playing || !state.doc) return;
      state.view.playFrame = (state.view.playFrame + 1) % frames.length;
      renderStage();
      renderNavigator();
      renderTimeline();
      schedulePlayTick();
    }, ms);
  }

  // ---------- Stage Pointer Events ----------
  stageCanvas.addEventListener("contextmenu", (e) => e.preventDefault());

  stageCanvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (!state.doc) return;
    const rect = stageCanvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const oldZ = state.view.zoom;
    const { ox, oy } = stageOrigin(rect);
    const canvasX = (mx - ox) / oldZ;
    const canvasY = (my - oy) / oldZ;

    const step = oldZ >= 12 ? 2 : 1;
    const nextZ = Math.max(1, Math.min(48, oldZ + (e.deltaY < 0 ? step : -step)));
    if (nextZ === oldZ) return;

    state.view.zoom = nextZ;
    const newW = state.doc.width * nextZ;
    const newH = state.doc.height * nextZ;
    const baseOx = (rect.width - newW) / 2;
    const baseOy = (rect.height - newH) / 2;
    state.view.panX = Math.round(mx - canvasX * nextZ - baseOx);
    state.view.panY = Math.round(my - canvasY * nextZ - baseOy);
    renderStage();
  }, { passive: false });

  stageCanvas.addEventListener("pointerdown", (e) => {
    if (!state.doc) return;
    stageCanvas.setPointerCapture(e.pointerId);

    // Middle click or Space+Left -> pan
    if (e.button === 1 || (e.button === 0 && state.view.spaceDown)) {
      state.gesture = { kind: "pan", startX: e.clientX, startY: e.clientY, panX: state.view.panX, panY: state.view.panY };
      return;
    }

    const pt = clientToPixel(e.clientX, e.clientY);
    if (!pt) return;

    // Right click or Eyedropper -> sample color
    if (e.button === 2 || state.view.tool === "eyedropper") {
      if (pt.inside) {
        const hex = samplePixelFromFrame(pt.x, pt.y);
        if (hex) {
          pickColorValue(hex);
          showToast(`取色 ${hex.endsWith("00") ? "透明" : shortHex(hex)}`);
        }
      }
      return;
    }

    if (e.button !== 0) return;
    stopPlay(false);

    const tool = state.view.tool;
    if (tool === "fill") {
      if (pt.inside) {
        runOps([{ op: "fill", x: pt.x, y: pt.y, color: activePaintColor() }], "填充");
      }
      return;
    }

    if (tool === "pen" || tool === "eraser") {
      state.gesture = {
        kind: "stroke",
        erase: tool === "eraser",
        points: [[pt.x, pt.y]],
      };
      renderStage();
      return;
    }

    if (tool === "move") {
      state.gesture = { kind: "move", x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y };
      return;
    }

    if (["line", "rect", "ellipse", "select"].includes(tool)) {
      state.gesture = { kind: tool, x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y };
      renderStage();
    }
  });

  stageCanvas.addEventListener("pointermove", (e) => {
    if (!state.doc) return;
    const pt = clientToPixel(e.clientX, e.clientY);
    if (pt) {
      state.view.hover = pt;
      $("hud-coords").textContent = pt.inside ? `X ${pt.x}  Y ${pt.y}` : "X --  Y --";
    }

    const g = state.gesture;
    if (!g) {
      renderStage();
      return;
    }

    if (g.kind === "pan") {
      state.view.panX = g.panX + (e.clientX - g.startX);
      state.view.panY = g.panY + (e.clientY - g.startY);
      renderStage();
      return;
    }

    if (!pt) return;
    if (g.kind === "stroke") {
      const last = g.points[g.points.length - 1];
      if (!last || last[0] !== pt.x || last[1] !== pt.y) {
        const seg = last ? rasterPointsLine(last[0], last[1], pt.x, pt.y).slice(1) : [[pt.x, pt.y]];
        g.points.push(...seg);
      }
    } else {
      g.x1 = pt.x;
      g.y1 = pt.y;
    }
    renderStage();
  });

  window.addEventListener("pointerup", () => {
    const g = state.gesture;
    if (!g) return;
    state.gesture = null;

    if (g.kind === "pan") return;

    if (g.kind === "stroke") {
      const color = g.erase ? 0 : activePaintColor();
      runOps([{ op: "stroke", points: g.points, color, size: state.view.brushSize }], g.erase ? "橡皮擦" : "画笔");
      return;
    }

    if (g.kind === "line") {
      runOps([{ op: "line", x1: g.x0, y1: g.y0, x2: g.x1, y2: g.y1, color: activePaintColor(), size: state.view.brushSize }], "像素直线");
      return;
    }

    if (g.kind === "rect" || g.kind === "ellipse") {
      const x = Math.min(g.x0, g.x1);
      const y = Math.min(g.y0, g.y1);
      const width = Math.abs(g.x1 - g.x0) + 1;
      const height = Math.abs(g.y1 - g.y0) + 1;
      runOps([{ op: g.kind, x, y, width, height, color: activePaintColor(), filled: state.view.filled }], g.kind === "rect" ? "矩形" : "椭圆");
      return;
    }

    if (g.kind === "select") {
      const x = Math.max(0, Math.min(g.x0, g.x1));
      const y = Math.max(0, Math.min(g.y0, g.y1));
      const width = Math.max(1, Math.min(state.doc.width - x, Math.abs(g.x1 - g.x0) + 1));
      const height = Math.max(1, Math.min(state.doc.height - y, Math.abs(g.y1 - g.y0) + 1));
      runOps([{ op: "selection_set", rect: [x, y, width, height] }], "创建选区");
      return;
    }

    if (g.kind === "move") {
      const dx = g.x1 - g.x0;
      const dy = g.y1 - g.y0;
      if (dx || dy) {
        runOps([{ op: "translate", dx, dy }], `移动图层 (${dx}, ${dy})`);
      }
    }
  });

  // ---------- Modals & Actions ----------
  function openModal(id) {
    $(id).classList.remove("hidden");
  }
  function closeModal(id) {
    $(id).classList.add("hidden");
  }
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.onclick = () => closeModal(btn.dataset.closeModal);
  });
  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) {
        backdrop.classList.add("hidden");
      }
    });
  });

  async function openAuditModal(isRecheck = false) {
    openModal("modal-audit");
    const recheckBtn = $("btn-audit-recheck");
    recheckBtn.disabled = true;
    recheckBtn.textContent = "体检中…";
    try {
      const report = await api("GET", "/api/audit");
      const score = report.score ?? 100;
      const pill = $("audit-modal-score");
      pill.textContent = `${score} 分`;
      pill.style.color = score >= 90 ? "var(--green)" : score >= 70 ? "var(--amber)" : "var(--danger)";
      pill.classList.remove("refreshed");
      void pill.offsetWidth;
      pill.classList.add("refreshed");
      setTimeout(() => pill.classList.remove("refreshed"), 220);

      const chip = $("audit-score-chip");
      if (chip) {
        chip.textContent = String(score);
        chip.classList.toggle("warn", score < 90);
      }

      const sub = $("audit-modal-sub");
      if (sub) {
        sub.textContent = `特效层 / 阴影层自动豁免误判 · 已更新 ${new Date().toLocaleTimeString("zh-CN", { hour12: false })}`;
      }

      $("audit-m-size").textContent = `${report.width}×${report.height} · ${report.frame_count}f`;
      $("audit-m-colors").textContent = String(report.unique_colors);
      $("audit-m-layers").textContent = `${Math.max(0, report.layer_count - (report.fx_layers || 0))} / ${report.fx_layers || 0}`;
      $("audit-m-orphans").textContent = String(report.orphan_pixels);
      $("audit-m-jaggies").textContent = String(report.jaggy_corners);
      $("audit-m-semi").textContent = String(report.semi_transparent_non_glow);

      const notes = $("audit-notes");
      if (!report.warnings?.length) {
        notes.textContent = "✓ 当前像素主体清晰干净：无孤立噪点，未见异常半透脏边，特效与阴影层已自动豁免。";
      } else {
        const translatedWarnings = report.warnings.map((w) =>
          w === "Canvas frame is completely empty."
            ? "当前帧画布为空，请先绘制像素或打开一个工程后再体检。"
            : w
        );
        let txt = translatedWarnings.map((w) => `• ${w}`).join("\n");
        if (report.suggestions?.length) {
          txt += "\n\n建议：\n" + report.suggestions.map((s) => `  → ${s}`).join("\n");
        }
        notes.textContent = txt;
      }
      $("btn-audit-clean").disabled = !report.orphan_pixels;
      if (isRecheck) {
        if (report.opaque_pixels === 0) {
          showToast("重新体检完成：当前画布为空（0 分），请先绘制或打开工程");
        } else {
          showToast(`重新体检完成：${score} 分（孤立噪点 ${report.orphan_pixels} · 锯齿 ${report.jaggy_corners}）`);
        }
      }
    } catch (err) {
      $("audit-notes").textContent = `体检失败：${err.message}`;
      showToast(err.message, true);
    } finally {
      recheckBtn.disabled = false;
      recheckBtn.textContent = "重新体检";
    }
  }

  $("btn-audit").onclick = () => openAuditModal(false);
  $("btn-audit-recheck").onclick = () => openAuditModal(true);
  $("btn-audit-clean").onclick = async () => {
    await runOps([{ op: "cleanup", despeckle: true, dejag: false }], "清理主体孤立噪点");
    await openAuditModal(true);
  };

  // Export Modal
  let exportKind = "png";
  function updateExportFilename() {
    const stem = (state.doc?.name || "pixel-art").replace(/[^a-zA-Z0-9\u4e00-\u9fa5_-]+/g, "-").replace(/^-+|-+$/g, "") || "pixel-art";
    const ext = { png: ".png", sheet: "-sheet.png", gif: ".gif", webp: ".webp", apng: ".png" }[exportKind] || ".png";
    $("export-filename").value = `${stem}${ext}`;
    $("export-sheet-row").classList.toggle("hidden", exportKind !== "sheet");
  }
  document.querySelectorAll("#export-kind-group .format-pill").forEach((pill) => {
    pill.onclick = () => {
      document.querySelectorAll("#export-kind-group .format-pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      exportKind = pill.dataset.kind;
      updateExportFilename();
    };
  });
  $("btn-export").onclick = async () => {
    $("export-result-banner").classList.add("hidden");
    exportKind = (state.doc?.frames?.length || 1) > 1 ? "webp" : "png";
    document.querySelectorAll("#export-kind-group .format-pill").forEach((p) => {
      p.classList.toggle("active", p.dataset.kind === exportKind);
    });
    updateExportFilename();
    openModal("modal-export");
    try {
      const ws = await api("GET", "/api/workspace");
      $("export-dir-hint").textContent = `当前默认导出目录：${ws.exports_directory}`;
    } catch (_) {}
  };
  $("btn-export-browse").onclick = async () => {
    try {
      const picked = await api("POST", "/api/dialog/pick", {
        kind: "save_export",
        export_kind: exportKind,
        filename: $("export-filename").value.trim(),
      });
      if (!picked.cancelled && picked.path) {
        $("export-filename").value = picked.path;
      }
    } catch (err) {
      showToast(err.message, true);
    }
  };
  $("btn-export-change-dir").onclick = () => {
    closeModal("modal-export");
    openWorkspaceModal();
  };
  $("btn-export-run").onclick = async () => {
    const btn = $("btn-export-run");
    btn.disabled = true;
    btn.textContent = "导出中…";
    try {
      const payload = {
        kind: exportKind,
        scale: parseInt($("export-scale").value, 10) || 4,
        path: $("export-filename").value.trim(),
        overwrite: true,
      };
      if (exportKind === "sheet") {
        payload.sheet_format = $("export-sheet-format").value;
      }
      const res = await api("POST", "/api/export", payload);
      const banner = $("export-result-banner");
      banner.innerHTML = `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">已导出：${escapeHtml(res.path)}</span>` +
        `<div class="banner-actions"><button id="btn-banner-reveal" class="inline-link-btn" type="button">打开所在文件夹</button>` +
        (res.download_url ? `<a href="${res.download_url}" download>下载副本</a>` : "") + `</div>`;
      $("btn-banner-reveal").onclick = () => revealTarget("last_export");
      banner.classList.remove("hidden");
      showToast("导出成功");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "导出并保存到目录";
    }
  };

  async function revealTarget(target) {
    try {
      await api("POST", "/api/workspace/reveal", { target });
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function confirmDiscardUnsaved(actionLabel) {
    if (!state.doc?.unsaved_changes) return true;
    return window.confirm(`当前作品「${state.doc.name || "未命名"}」有未保存修改，确定放弃并${actionLabel}吗？（系统恢复目录仍会自动保留备份）`);
  }

  async function openLocalProject() {
    if (!confirmDiscardUnsaved("打开其他工程")) return;
    try {
      const picked = await api("POST", "/api/dialog/pick", { kind: "open_project" });
      if (!picked.cancelled && picked.path) {
        const res = await postAction("/api/open", { path: picked.path }, "已打开工程");
        if (res) {
          state.view.fittedOnce = false;
          fitCanvas();
        }
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function saveAsProject() {
    try {
      const picked = await api("POST", "/api/dialog/pick", {
        kind: "save_project",
        filename: `${state.doc?.name || "artwork"}.pixloom`,
      });
      if (!picked.cancelled && picked.path) {
        await postAction("/api/save", { path: picked.path, overwrite: true }, "工程已另存");
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function openWorkspaceModal() {
    openModal("modal-workspace");
    try {
      const ws = await api("GET", "/api/workspace");
      renderWorkspaceInfo(ws);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderWorkspaceInfo(ws) {
    $("ws-current-path").textContent = ws.workspace || "-";
    $("ws-projects-path").textContent = ws.projects_directory || "-";
    $("ws-exports-path").textContent = ws.exports_directory || "-";
    $("ws-mode-tag").textContent = ws.is_custom_workspace ? "已自定义" : "系统默认";
    if ($("export-dir-hint")) {
      $("export-dir-hint").textContent = `当前默认导出目录：${ws.exports_directory || "-"}`;
    }
  }

  $("btn-ws-choose").onclick = async () => {
    try {
      const picked = await api("POST", "/api/dialog/pick", { kind: "directory" });
      if (!picked.cancelled && picked.path) {
        const res = await api("POST", "/api/workspace/set", { path: picked.path });
        renderWorkspaceInfo(res);
        applyServerState(res, { fromSelf: true });
        showToast(`默认保存目录已切换为：${res.workspace}`);
      }
    } catch (err) {
      showToast(err.message, true);
    }
  };
  $("btn-ws-reset").onclick = async () => {
    try {
      const res = await api("POST", "/api/workspace/set", { reset: true });
      renderWorkspaceInfo(res);
      applyServerState(res, { fromSelf: true });
      showToast("已恢复系统默认工作区");
    } catch (err) {
      showToast(err.message, true);
    }
  };
  $("btn-ws-open-projects").onclick = () => revealTarget("projects");
  $("btn-ws-open-exports").onclick = () => revealTarget("exports");

  // New Canvas Modal
  document.querySelectorAll("[data-newsize]").forEach((btn) => {
    btn.onclick = () => {
      $("new-width").value = btn.dataset.newsize;
      $("new-height").value = btn.dataset.newsize;
    };
  });
  $("btn-new-create").onclick = async () => {
    if (!confirmDiscardUnsaved("创建新画布")) return;
    const res = await postAction("/api/new", {
      name: $("new-name").value.trim() || "Untitled",
      width: parseInt($("new-width").value, 10) || 48,
      height: parseInt($("new-height").value, 10) || 48,
      palette: $("new-palette").value || "sweetie16",
    }, "已创建新画布");
    if (res) {
      state.view.fittedOnce = false;
      fitCanvas();
      closeModal("modal-new");
    }
  };

  // Pixelize Modal
  $("pixelize-file").onclick = (e) => {
    e.target.value = "";
  };
  $("pixelize-file").onchange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    state.pixelizeDataUrl = null;
    $("btn-pix-apply").disabled = true;
    $("pixelize-file-label").textContent = `正在准备图片：${file.name}…`;

    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error("读取图片失败"));
        reader.readAsDataURL(file);
      });

      const prepared = await new Promise((resolve) => {
        const img = new Image();
        img.onload = () => {
          const w = img.naturalWidth || img.width;
          const h = img.naturalHeight || img.height;
          if (w > 1024 || h > 1024 || file.size > 4_000_000) {
            const scale = Math.min(1, 1024 / Math.max(w, h));
            const tw = Math.max(1, Math.round(w * scale));
            const th = Math.max(1, Math.round(h * scale));
            const cv = document.createElement("canvas");
            cv.width = tw;
            cv.height = th;
            const ctx = cv.getContext("2d");
            ctx.drawImage(img, 0, 0, tw, th);
            resolve({ dataUrl: cv.toDataURL("image/png"), info: `${w}×${h}` });
          } else {
            resolve({ dataUrl, info: `${w}×${h}` });
          }
        };
        img.onerror = () => resolve({ dataUrl, info: "" });
        img.src = dataUrl;
      });

      state.pixelizeDataUrl = prepared.dataUrl;
      state.pixelizeFilename = file.name;
      $("pixelize-file-label").textContent = prepared.info
        ? `已载入：${file.name} (${prepared.info})`
        : `已载入：${file.name}`;
      $("btn-pix-apply").disabled = false;
    } catch (err) {
      $("pixelize-file-label").textContent = `载入失败：${err.message}`;
      showToast(err.message, true);
    }
  };
  $("btn-pix-apply").onclick = async () => {
    if (!state.pixelizeDataUrl) return;
    if (!confirmDiscardUnsaved("导入像素化新画布")) return;
    const btn = $("btn-pix-apply");
    btn.disabled = true;
    btn.textContent = "转换中…";
    try {
      const res = await postAction("/api/pixelize-upload", {
        filename: state.pixelizeFilename,
        data_url: state.pixelizeDataUrl,
        width: parseInt($("pix-width").value, 10) || 48,
        height: parseInt($("pix-height").value, 10) || 48,
        colors: parseInt($("pix-colors").value, 10) || 20,
        auto_cutout: $("pix-cutout").checked,
        apply: true,
      }, "图片已像素化并打开");
      if (res) {
        state.view.fittedOnce = false;
        fitCanvas();
        closeModal("modal-pixelize");
      }
    } finally {
      btn.textContent = "转换并打开为新画布";
      btn.disabled = !state.pixelizeDataUrl;
    }
  };

  // Command Palette (Ctrl+K)
  const COMMANDS = [
    { name: "工具 · 铅笔", key: "B", run: () => chooseTool("pen") },
    { name: "工具 · 橡皮擦", key: "E", run: () => chooseTool("eraser") },
    { name: "工具 · 油漆桶填充", key: "G", run: () => chooseTool("fill") },
    { name: "工具 · 吸管取色", key: "I", run: () => chooseTool("eyedropper") },
    { name: "工具 · 像素直线", key: "L", run: () => chooseTool("line") },
    { name: "工具 · 矩形", key: "R", run: () => chooseTool("rect") },
    { name: "工具 · 椭圆", key: "O", run: () => chooseTool("ellipse") },
    { name: "工具 · 选区", key: "M", run: () => chooseTool("select") },
    { name: "工具 · 移动图层", key: "V", run: () => chooseTool("move") },
    { name: "视图 · 适应画布", key: "F", run: () => { fitCanvas(); renderStage(); } },
    { name: "视图 · 重置工作区面板布局", key: "", run: () => resetLayout() },
    { name: "视图 · 切换 3×3 无缝平铺预览", key: "", run: () => $("btn-tile3x3").click() },
    { name: "视图 · 切换洋葱皮", key: "", run: () => $("btn-onion").click() },
    { name: "图层 · 自动按明度拆层 (split_layers)", key: "", run: () => $("btn-layer-split").click() },
    { name: "检查 · 像素质量体检 (Pixel Audit)", key: "", run: () => openAuditModal(false) },
    { name: "文件 · 新建画布", key: "Ctrl+N", run: () => openModal("modal-new") },
    { name: "文件 · 打开本地工程…", key: "Ctrl+O", run: openLocalProject },
    { name: "文件 · 另存为工程…", key: "Ctrl+Shift+S", run: saveAsProject },
    { name: "文件 · 设置默认保存目录", key: "", run: openWorkspaceModal },
    { name: "文件 · 打开导出文件夹", key: "", run: () => revealTarget("exports") },
    { name: "文件 · 图片转像素画 (Pixelize)", key: "", run: () => openModal("modal-pixelize") },
    { name: "文件 · 导出 PNG / 精灵表 / WebP / APNG", key: "", run: () => $("btn-export").click() },
    { name: "帮助 · 检查新版本更新", key: "", run: openUpdatesModal },
  ];

  function openCmdPalette() {
    openModal("modal-cmd");
    $("cmd-search").value = "";
    state.cmdIndex = 0;
    renderCmdResults();
    $("cmd-search").focus();
  }
  function renderCmdResults() {
    const q = $("cmd-search").value.trim().toLowerCase();
    state.cmdFiltered = COMMANDS.filter((c) => c.name.toLowerCase().includes(q) || c.key.toLowerCase().includes(q));
    state.cmdIndex = Math.max(0, Math.min(state.cmdIndex, state.cmdFiltered.length - 1));
    const list = $("cmd-results");
    list.innerHTML = "";
    state.cmdFiltered.forEach((c, idx) => {
      const btn = document.createElement("button");
      btn.className = `cmd-item${idx === state.cmdIndex ? " selected" : ""}`;
      btn.innerHTML = `<span>${escapeHtml(c.name)}</span><kbd>${escapeHtml(c.key)}</kbd>`;
      btn.onclick = () => {
        closeModal("modal-cmd");
        c.run();
      };
      list.appendChild(btn);
    });
  }
  $("btn-cmd").onclick = openCmdPalette;
  $("cmd-search").oninput = renderCmdResults;
  $("cmd-search").onkeydown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      state.cmdIndex = Math.min(state.cmdFiltered.length - 1, state.cmdIndex + 1);
      renderCmdResults();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      state.cmdIndex = Math.max(0, state.cmdIndex - 1);
      renderCmdResults();
    } else if (e.key === "Enter" && state.cmdFiltered[state.cmdIndex]) {
      e.preventDefault();
      const item = state.cmdFiltered[state.cmdIndex];
      closeModal("modal-cmd");
      item.run();
    } else if (e.key === "Escape") {
      closeModal("modal-cmd");
    }
  };

  // ---------- Wire Static Controls ----------
  function chooseTool(tool) {
    state.view.tool = tool;
    document.querySelectorAll("#tool-list .tool-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tool === tool);
    });
  }
  document.querySelectorAll("#tool-list .tool-btn").forEach((b) => {
    b.onclick = () => chooseTool(b.dataset.tool);
  });

  $("btn-toggle-palette").onclick = () => {
    const inLeft = layout.docks.left.includes("palette");
    if (inLeft) {
      layout.leftCollapsed = !layout.leftCollapsed;
    } else {
      removePanelEverywhere("palette");
      layout.docks.left.unshift("palette");
      layout.leftCollapsed = false;
    }
    saveLayout();
    applyLayout();
  };
  $("btn-reset-layout").onclick = () => resetLayout();

  // Top Project Popover
  $("btn-project-menu").onclick = (e) => {
    e.stopPropagation();
    $("project-popover").classList.toggle("hidden");
  };
  document.addEventListener("click", (e) => {
    if (!$("project-popover").contains(e.target) && !$("btn-project-menu").contains(e.target)) {
      $("project-popover").classList.add("hidden");
    }
  });
  document.querySelectorAll("#project-popover .menu-item[data-action]").forEach((btn) => {
    btn.onclick = async () => {
      $("project-popover").classList.add("hidden");
      const act = btn.dataset.action;
      if (act === "new-modal") openModal("modal-new");
      if (act === "open-local") openLocalProject();
      if (act === "save-project") postAction("/api/save", { overwrite: true }, "工程已保存");
      if (act === "save-as-project") saveAsProject();
      if (act === "open-pixelize") openModal("modal-pixelize");
      if (act === "workspace-settings") openWorkspaceModal();
      if (act === "reveal-projects") revealTarget("projects");
      if (act === "check-updates") openUpdatesModal();
      if (act === "reset-layout") resetLayout();
      if (act === "shutdown-server") {
        pollStopped = true;
        if (state.pollTimer) {
          clearTimeout(state.pollTimer);
          state.pollTimer = null;
        }
        try {
          await api("POST", "/api/shutdown", {});
          setConnectionStatus(true, "后台已关闭");
          showToast("后台工作室服务已关闭，可安全关闭此窗口");
        } catch (err) {
          showToast(err.message, true);
        }
      }
    };
  });

  $("btn-undo").onclick = () => postAction("/api/undo");
  $("btn-redo").onclick = () => postAction("/api/redo");

  $("btn-brush-dec").onclick = () => {
    state.view.brushSize = Math.max(1, state.view.brushSize - 1);
    $("brush-size-label").textContent = `${state.view.brushSize}px`;
  };
  $("btn-brush-inc").onclick = () => {
    state.view.brushSize = Math.min(16, state.view.brushSize + 1);
    $("brush-size-label").textContent = `${state.view.brushSize}px`;
  };

  document.querySelectorAll("#symmetry-group .seg-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#symmetry-group .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.view.symmetry = b.dataset.sym;
      renderStage();
    };
  });

  $("btn-filled").onclick = () => {
    state.view.filled = !state.view.filled;
    $("btn-filled").classList.toggle("active", state.view.filled);
  };
  $("btn-grid").onclick = () => {
    state.view.grid = !state.view.grid;
    $("btn-grid").classList.toggle("active", state.view.grid);
    renderStage();
  };
  $("btn-onion").onclick = () => {
    state.view.onion = !state.view.onion;
    $("btn-onion").classList.toggle("active", state.view.onion);
    renderStage();
  };
  $("btn-tile3x3").onclick = () => {
    state.view.tile3x3 = !state.view.tile3x3;
    $("btn-tile3x3").classList.toggle("active", state.view.tile3x3);
    renderStage();
  };
  if (state.view.tile3x3) $("btn-tile3x3").classList.add("active");

  document.querySelectorAll("#backdrop-group .seg-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#backdrop-group .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.view.backdrop = b.dataset.backdrop;
      renderStage();
    };
  });

  // Palette Hero Controls
  $("native-color-picker").oninput = (e) => pickColorValue(e.target.value);
  $("hex-input").onchange = (e) => {
    const val = e.target.value.trim();
    if (/^#?[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/.test(val)) pickColorValue(val);
    else syncColorHero();
  };
  $("btn-add-color").onclick = () => {
    if (!state.view.activeColor.endsWith("00")) {
      runOps([{ op: "palette_add", colors: [state.view.activeColor] }], "加入色板");
    }
  };
  $("btn-make-ramp").onclick = () => {
    const col = state.view.activeColor.endsWith("00") ? "#38bdf8ff" : state.view.activeColor;
    runOps([{ op: "palette_ramp", color: col, steps: 5 }], "生成 5 阶像素色阶");
  };
  $("btn-load-preset").onclick = () => {
    const name = $("preset-select").value;
    if (name) runOps([{ op: "palette_preset", name, remap: false }], `加载色板 · ${name}`);
  };

  // Zoom HUD
  $("btn-zoom-out").onclick = () => { state.view.zoom = Math.max(1, state.view.zoom - 1); renderStage(); };
  $("btn-zoom-in").onclick = () => { state.view.zoom = Math.min(48, state.view.zoom + 1); renderStage(); };
  $("btn-zoom-fit").onclick = () => { fitCanvas(); renderStage(); };

  // Layer Controls
  $("btn-layer-add").onclick = () => runOps([{ op: "layer_add", name: `图层 ${(state.doc?.layers?.length || 0) + 1}` }], "新建图层");
  $("btn-layer-split").onclick = () => runOps([{ op: "split_layers", mode: "by_luminance", max_layers: 4, keep_source: false }], "按明度拆层");
  $("btn-layer-up").onclick = () => {
    const layers = state.doc?.layers || [];
    const idx = layers.findIndex((l) => l.id === state.doc.active_layer);
    if (idx >= 0 && idx < layers.length - 1) {
      runOps([{ op: "layer_move", layer: state.doc.active_layer, index: idx + 1 }], "上移图层");
    }
  };
  $("btn-layer-down").onclick = () => {
    const layers = state.doc?.layers || [];
    const idx = layers.findIndex((l) => l.id === state.doc.active_layer);
    if (idx > 0) {
      runOps([{ op: "layer_move", layer: state.doc.active_layer, index: idx - 1 }], "下移图层");
    }
  };
  $("btn-layer-del").onclick = () => runOps([{ op: "layer_delete", layer: state.doc?.active_layer }], "删除图层");
  $("blend-mode-select").onchange = (e) => runOps([{ op: "layer_set", blend_mode: e.target.value }], "混合模式");
  $("opacity-slider").oninput = (e) => { $("opacity-val").textContent = e.target.value; };
  $("opacity-slider").onchange = (e) => runOps([{ op: "layer_set", opacity: parseInt(e.target.value, 10) }], "调整不透明度");

  // Quick FX Lab
  $("btn-apply-skin").onclick = async () => {
    const preset = SKIN_PRESETS[$("skin-select").value];
    if (!preset) return;
    const base = state.view.activeColor.endsWith("00") ? "#40b6ffff" : state.view.activeColor;
    try {
      const rampData = await api("GET", `/api/palettes?ramp_color=${encodeURIComponent(base)}&steps=4`);
      const source = rampData.ramp || [base];
      const res = await runOps([{ op: "ramp_swap", source, target: preset.target, tolerance: 0.24, update_palette: true }], preset.label);
      if (!res) return;
      const changed = res.last_change?.visible_pixels_changed ?? 0;
      if (changed === 0) {
        showToast("未匹配到当前画笔色附近的像素：请先用吸管 [I] 吸取画面主体色后再点换肤", true);
      } else {
        showToast(`已应用${preset.label}（替换 ${changed} 像素）`);
      }
    } catch (err) {
      showToast(err.message, true);
    }
  };

  $("btn-apply-fx").onclick = async () => {
    const effect = $("anim-fx-select").value;
    const frames = Math.max(2, Math.min(32, parseInt($("anim-fx-frames")?.value, 10) || 6));
    const duration_ms = Math.max(16, Math.min(2000, parseInt($("anim-fx-ms")?.value, 10) || 100));
    const col = state.view.activeColor.endsWith("00") ? "#74f3ffff" : state.view.activeColor;
    const btn = $("btn-apply-fx");
    btn.disabled = true;
    btn.textContent = "生成中…";
    try {
      const res = await runOps(
        [{ op: "animate_fx", effect, frames, duration_ms, color: col }],
        `生成动效 · ${effect}`
      );
      if (res) {
        showToast(`已生成动效（${frames} 帧 · ${duration_ms}ms）`);
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "生成";
    }
  };

  // Timeline Controls
  $("btn-play").onclick = togglePlay;
  $("btn-stop").onclick = () => stopPlay(true);
  $("speed-select").onchange = (e) => { state.view.playSpeed = parseFloat(e.target.value) || 1; };
  $("btn-frame-add").onclick = () => runOps([{ op: "frame_add", after: state.doc?.active_frame || 0, blank: true }], "新增空白帧");
  $("btn-frame-dup").onclick = () => runOps([{ op: "frame_add", after: state.doc?.active_frame || 0, copy_from: state.doc?.active_frame || 0 }], "复制当前帧");
  $("btn-frame-del").onclick = () => runOps([{ op: "frame_delete", frame: state.doc?.active_frame || 0 }], "删除帧");
  $("btn-frame-dur-apply").onclick = () => {
    const ms = Math.max(16, Math.min(60000, parseInt($("frame-dur-input").value, 10) || 100));
    runOps([{ op: "frame_set", frame: state.doc?.active_frame || 0, duration_ms: ms }], `帧时长 ${ms}ms`);
  };

  document.querySelectorAll("#timeline-view-group .seg-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#timeline-view-group .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.view.timelineView = b.dataset.tview;
      renderTimeline();
    };
  });
  if (state.view.timelineView === "filmstrip") {
    document.querySelectorAll("#timeline-view-group .seg-btn").forEach((x) => x.classList.toggle("active", x.dataset.tview === "filmstrip"));
  }

  // ---------- Keyboard Shortcuts ----------
  window.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCmdPalette();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      if (e.shiftKey) saveAsProject();
      else postAction("/api/save", { overwrite: true }, "工程已保存");
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "o") {
      e.preventDefault();
      openLocalProject();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n") {
      e.preventDefault();
      openModal("modal-new");
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !typing) {
      e.preventDefault();
      postAction(e.shiftKey ? "/api/redo" : "/api/undo");
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y" && !typing) {
      e.preventDefault();
      postAction("/api/redo");
      return;
    }

    if (e.key === "Escape") {
      ["modal-audit", "modal-export", "modal-new", "modal-pixelize", "modal-workspace", "modal-updates", "modal-cmd"].forEach(closeModal);
      $("project-popover").classList.add("hidden");
      return;
    }
    if (typing) return;

    if (e.code === "Space") {
      e.preventDefault();
      state.view.spaceDown = true;
      if (!e.repeat && !state.gesture) togglePlay();
      return;
    }
    const keyTool = { b: "pen", e: "eraser", g: "fill", i: "eyedropper", l: "line", r: "rect", o: "ellipse", m: "select", v: "move" }[e.key.toLowerCase()];
    if (keyTool) {
      chooseTool(keyTool);
      return;
    }
    if (e.key.toLowerCase() === "f") {
      fitCanvas();
      renderStage();
    } else if (e.key === "ArrowRight" && state.doc) {
      selectFrame((state.doc.active_frame + 1) % state.doc.frames.length);
    } else if (e.key === "ArrowLeft" && state.doc) {
      selectFrame((state.doc.active_frame - 1 + state.doc.frames.length) % state.doc.frames.length);
    } else if (e.key === "Delete" && state.doc?.selection) {
      runOps([{ op: "clear", clip: state.doc.selection }], "清除选区像素");
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.code === "Space") state.view.spaceDown = false;
  });

  window.addEventListener("resize", () => renderStage());

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  // ---------- Panel Drag, Float, Resize, Snap & Layout Persistence ----------
  const LAYOUT_KEY = "pixel-loom-studio-layout-v1";
  const ALL_PANELS = ["palette", "navigator", "layers", "fx", "timeline"];
  const HOME_DOCK = { palette: "left", navigator: "right", layers: "right", fx: "right", timeline: "bottom" };
  const FLOAT_DEFAULTS = {
    palette: { w: 230, h: 390 },
    navigator: { w: 244, h: 174 },
    layers: { w: 268, h: 340 },
    fx: { w: 260, h: 140 },
    timeline: { w: 720, h: 204 },
  };
  const DOCK_IDS = { left: "dock-left", right: "dock-right", bottom: "dock-bottom" };
  const DROPZONE_IDS = { left: "dropzone-left", right: "dropzone-right", bottom: "dropzone-bottom" };

  function defaultLayout() {
    return {
      dockSizes: { left: 204, right: 264, bottom: 176 },
      docks: {
        left: ["palette"],
        right: ["navigator", "layers", "fx"],
        bottom: ["timeline"],
      },
      floating: {},
      leftCollapsed: false,
      nextZ: 10,
    };
  }

  function sanitizeLayout(raw) {
    const base = defaultLayout();
    if (!raw || typeof raw !== "object") return base;
    if (raw.dockSizes) {
      base.dockSizes.left = clampNum(raw.dockSizes.left, 168, 360, 204);
      base.dockSizes.right = clampNum(raw.dockSizes.right, 216, 440, 264);
      base.dockSizes.bottom = clampNum(raw.dockSizes.bottom, 120, 380, 176);
    }
    base.leftCollapsed = Boolean(raw.leftCollapsed);
    base.nextZ = Math.max(10, Number(raw.nextZ) || 10);

    const seen = new Set();
    base.docks = { left: [], right: [], bottom: [] };
    for (const dock of ["left", "right", "bottom"]) {
      const list = Array.isArray(raw.docks?.[dock]) ? raw.docks[dock] : [];
      for (const pid of list) {
        if (ALL_PANELS.includes(pid) && !seen.has(pid)) {
          base.docks[dock].push(pid);
          seen.add(pid);
        }
      }
    }
    base.floating = {};
    if (raw.floating && typeof raw.floating === "object") {
      for (const [pid, geom] of Object.entries(raw.floating)) {
        if (ALL_PANELS.includes(pid) && !seen.has(pid) && geom && typeof geom === "object") {
          const def = FLOAT_DEFAULTS[pid];
          base.floating[pid] = {
            x: Number(geom.x) || 80,
            y: Number(geom.y) || 70,
            w: clampNum(geom.w, 190, 1200, def.w),
            h: clampNum(geom.h, 110, 900, def.h),
            z: Number(geom.z) || base.nextZ++,
          };
          seen.add(pid);
        }
      }
    }
    for (const pid of ALL_PANELS) {
      if (!seen.has(pid)) base.docks[HOME_DOCK[pid]].push(pid);
    }
    return base;
  }

  function clampNum(v, min, max, fallback) {
    const n = Number(v);
    if (!Number.isFinite(n)) return fallback;
    return Math.max(min, Math.min(max, Math.round(n)));
  }

  function loadLayout() {
    if (qs.get("demo")) return defaultLayout();
    try {
      const saved = JSON.parse(localStorage.getItem(LAYOUT_KEY) || "null");
      return sanitizeLayout(saved);
    } catch (_) {
      return defaultLayout();
    }
  }

  function saveLayout() {
    if (qs.get("demo")) return;
    try {
      localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
    } catch (_) {}
  }

  let layout = loadLayout();

  function removePanelEverywhere(panelId) {
    for (const dock of ["left", "right", "bottom"]) {
      layout.docks[dock] = layout.docks[dock].filter((id) => id !== panelId);
    }
    delete layout.floating[panelId];
  }

  function resetLayout() {
    layout = defaultLayout();
    saveLayout();
    applyLayout();
    showToast("已恢复默认工作区面板布局");
  }

  function applyLayout({ refit = false } = {}) {
    const shell = document.querySelector(".studio-shell");
    const floatingHost = $("floating-layer");

    // Mount docked panels in order
    for (const dockName of ["left", "right", "bottom"]) {
      const slot = $(DOCK_IDS[dockName]);
      const panelIds = layout.docks[dockName] || [];
      for (const pid of panelIds) {
        const el = document.querySelector(`.studio-panel[data-panel="${pid}"]`);
        if (!el) continue;
        el.classList.remove("is-floating", "is-dragging");
        el.style.left = el.style.top = el.style.width = el.style.height = el.style.zIndex = "";
        slot.appendChild(el);
        updateFloatBtnIcon(el, false);
      }
    }

    // Mount floating panels
    for (const [pid, geom] of Object.entries(layout.floating)) {
      const el = document.querySelector(`.studio-panel[data-panel="${pid}"]`);
      if (!el) continue;
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const w = Math.min(geom.w, vw - 70);
      const h = Math.min(geom.h, vh - 70);
      const x = Math.max(52, Math.min(vw - w - 8, geom.x));
      const y = Math.max(52, Math.min(vh - h - 8, geom.y));
      geom.x = x;
      geom.y = y;
      geom.w = w;
      geom.h = h;
      el.classList.add("is-floating");
      el.style.left = `${x}px`;
      el.style.top = `${y}px`;
      el.style.width = `${w}px`;
      el.style.height = `${h}px`;
      el.style.zIndex = String(geom.z || 10);
      floatingHost.appendChild(el);
      updateFloatBtnIcon(el, true);
    }

    // Toggle empty docks & CSS size variables
    const leftActive = layout.docks.left.length > 0 && !layout.leftCollapsed;
    const rightActive = layout.docks.right.length > 0;
    const bottomActive = layout.docks.bottom.length > 0;

    $("dock-left").classList.toggle("dock-empty", !leftActive);
    $("resizer-left").classList.toggle("hidden", !leftActive);
    $("dock-right").classList.toggle("dock-empty", !rightActive);
    $("resizer-right").classList.toggle("hidden", !rightActive);
    $("dock-bottom").classList.toggle("dock-empty", !bottomActive);
    $("resizer-bottom").classList.toggle("hidden", !bottomActive);

    shell.style.setProperty("--left-dock-w", leftActive ? `${layout.dockSizes.left}px` : "0px");
    shell.style.setProperty("--left-resizer-w", leftActive ? "5px" : "0px");
    shell.style.setProperty("--right-dock-w", rightActive ? `${layout.dockSizes.right}px` : "0px");
    shell.style.setProperty("--right-resizer-w", rightActive ? "5px" : "0px");
    shell.style.setProperty("--bottom-dock-h", bottomActive ? `${layout.dockSizes.bottom}px` : "0px");

    $("btn-toggle-palette").classList.toggle("active", !layout.leftCollapsed && layout.docks.left.includes("palette"));

    requestAnimationFrame(() => {
      if (refit) fitCanvas();
      renderStage();
      renderNavigator();
    });
  }

  function updateFloatBtnIcon(panelEl, isFloating) {
    const btn = panelEl.querySelector(".panel-float-btn");
    if (!btn) return;
    btn.title = isFloating ? "吸附回停靠栏" : "浮出为独立窗口";
    btn.innerHTML = isFloating
      ? '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 19H3v-6"/><path d="M3 19l9-9"/><path d="M5 11V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-6"/></svg>'
      : '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg>';
  }

  function floatPanel(panelId, coords = null) {
    const el = document.querySelector(`.studio-panel[data-panel="${panelId}"]`);
    const rect = el ? el.getBoundingClientRect() : null;
    const def = FLOAT_DEFAULTS[panelId];
    removePanelEverywhere(panelId);
    layout.nextZ += 1;
    layout.floating[panelId] = {
      x: coords ? coords.x : (rect && rect.left > 50 ? Math.round(rect.left) : Math.round((window.innerWidth - def.w) / 2)),
      y: coords ? coords.y : (rect && rect.top > 48 ? Math.round(rect.top) : Math.round((window.innerHeight - def.h) / 2)),
      w: coords?.w || def.w,
      h: coords?.h || def.h,
      z: layout.nextZ,
    };
    saveLayout();
    applyLayout();
  }

  function dockPanel(panelId, targetDock = null) {
    const dest = targetDock || HOME_DOCK[panelId];
    removePanelEverywhere(panelId);
    layout.docks[dest].push(panelId);
    if (dest === "left") layout.leftCollapsed = false;
    saveLayout();
    applyLayout();
  }

  function initSplitters() {
    const bindSplitter = (el, kind) => {
      el.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        el.classList.add("dragging");
        const startX = e.clientX;
        const startY = e.clientY;
        const origLeft = layout.dockSizes.left;
        const origRight = layout.dockSizes.right;
        const origBottom = layout.dockSizes.bottom;

        const onMove = (ev) => {
          if (kind === "left") {
            layout.dockSizes.left = clampNum(origLeft + (ev.clientX - startX), 168, 360, origLeft);
          } else if (kind === "right") {
            layout.dockSizes.right = clampNum(origRight - (ev.clientX - startX), 216, 440, origRight);
          } else if (kind === "bottom") {
            layout.dockSizes.bottom = clampNum(origBottom - (ev.clientY - startY), 120, 380, origBottom);
          }
          applyLayout();
        };
        const onUp = () => {
          el.classList.remove("dragging");
          window.removeEventListener("pointermove", onMove);
          window.removeEventListener("pointerup", onUp);
          saveLayout();
        };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
      });
    };
    bindSplitter($("resizer-left"), "left");
    bindSplitter($("resizer-right"), "right");
    bindSplitter($("resizer-bottom"), "bottom");
  }

  function initPanelDragging() {
    document.querySelectorAll(".panel-float-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const pid = btn.dataset.floatPanel;
        if (!pid) return;
        if (layout.floating[pid]) dockPanel(pid, HOME_DOCK[pid]);
        else floatPanel(pid);
      });
    });

    document.querySelectorAll(".studio-panel").forEach((panel) => {
      const pid = panel.dataset.panel;
      // Bring floating window to front on click
      panel.addEventListener("pointerdown", () => {
        if (layout.floating[pid]) {
          layout.nextZ += 1;
          layout.floating[pid].z = layout.nextZ;
          panel.style.zIndex = String(layout.nextZ);
        }
      });

      const handle = panel.querySelector(".panel-drag-handle");
      if (handle) {
        handle.addEventListener("pointerdown", (e) => {
          if (e.button !== 0) return;
          if (e.target.closest("button, input, select, option, a, label")) return;
          e.preventDefault();

          const startX = e.clientX;
          const startY = e.clientY;
          const rect = panel.getBoundingClientRect();
          const grabOffsetX = Math.min(180, Math.max(16, e.clientX - rect.left));
          const grabOffsetY = Math.min(28, Math.max(8, e.clientY - rect.top));
          let dragging = false;
          let activeDrop = null;

          const updateDropzones = (cx, cy) => {
            activeDrop = null;
            if (cx < 140) activeDrop = "left";
            else if (cx > window.innerWidth - 150) activeDrop = "right";
            else if (cy > window.innerHeight - 115) activeDrop = "bottom";
            for (const [zone, dzId] of Object.entries(DROPZONE_IDS)) {
              $(dzId).classList.toggle("active", zone === activeDrop);
            }
          };

          const onMove = (ev) => {
            if (!dragging) {
              if (Math.hypot(ev.clientX - startX, ev.clientY - startY) < 7) return;
              dragging = true;
              if (!layout.floating[pid]) {
                const def = FLOAT_DEFAULTS[pid];
                floatPanel(pid, {
                  x: ev.clientX - grabOffsetX,
                  y: ev.clientY - grabOffsetY,
                  w: def.w,
                  h: def.h,
                });
              }
              panel.classList.add("is-dragging");
            }
            const geom = layout.floating[pid];
            if (!geom) return;
            geom.x = Math.max(52, Math.min(window.innerWidth - geom.w - 8, Math.round(ev.clientX - grabOffsetX)));
            geom.y = Math.max(50, Math.min(window.innerHeight - 44, Math.round(ev.clientY - grabOffsetY)));
            panel.style.left = `${geom.x}px`;
            panel.style.top = `${geom.y}px`;
            updateDropzones(ev.clientX, ev.clientY);
          };

          const onUp = () => {
            window.removeEventListener("pointermove", onMove);
            window.removeEventListener("pointerup", onUp);
            for (const dzId of Object.values(DROPZONE_IDS)) {
              $(dzId).classList.remove("active");
            }
            panel.classList.remove("is-dragging");
            if (dragging) {
              if (activeDrop) dockPanel(pid, activeDrop);
              else saveLayout();
            }
          };

          window.addEventListener("pointermove", onMove);
          window.addEventListener("pointerup", onUp);
        });
      }

      const resizeHandle = panel.querySelector(".float-resize-handle");
      if (resizeHandle) {
        resizeHandle.addEventListener("pointerdown", (e) => {
          if (e.button !== 0 || !layout.floating[pid]) return;
          e.preventDefault();
          e.stopPropagation();
          const startX = e.clientX;
          const startY = e.clientY;
          const geom = layout.floating[pid];
          const origW = geom.w;
          const origH = geom.h;

          const onMove = (ev) => {
            geom.w = clampNum(origW + (ev.clientX - startX), 190, window.innerWidth - geom.x - 10, origW);
            geom.h = clampNum(origH + (ev.clientY - startY), 110, window.innerHeight - geom.y - 10, origH);
            panel.style.width = `${geom.w}px`;
            panel.style.height = `${geom.h}px`;
          };
          const onUp = () => {
            window.removeEventListener("pointermove", onMove);
            window.removeEventListener("pointerup", onUp);
            saveLayout();
          };
          window.addEventListener("pointermove", onMove);
          window.addEventListener("pointerup", onUp);
        });
      }
    });
  }

  initSplitters();
  initPanelDragging();

  // ---------- Live Sync Polling & Offline Detection ----------
  let disconnectCount = 0;
  let offlineNotified = false;
  let pollStopped = false;

  function setConnectionStatus(offline, customText = "") {
    const pill = $("mcp-pill");
    if (pill) pill.classList.toggle("offline", offline);
    const label = $("mcp-text");
    if (label) {
      if (customText) label.textContent = customText;
      else if (offline) label.textContent = "已断开 · 请重开";
      else if (state.doc) label.textContent = `MCP · r${state.doc.revision}`;
    }
  }

  async function pollLoop() {
    if (pollStopped) return;
    try {
      if (state.doc) {
        const data = await api(
          "GET",
          `/api/state?if_revision=${state.doc.revision}&document_id=${encodeURIComponent(state.doc.document_id)}`
        );
        disconnectCount = 0;
        if (offlineNotified) {
          offlineNotified = false;
          setConnectionStatus(false);
          showToast("后台工作室连接已恢复");
        }
        if (!data.unchanged) applyServerState(data, { fromSelf: false });
      }
    } catch (_) {
      disconnectCount += 1;
      if (disconnectCount >= 3 && !offlineNotified) {
        offlineNotified = true;
        setConnectionStatus(true, "已断开 · 请重开");
        showToast("与后台工作室的连接已断开（可能后台已重启），请关闭旧窗口后重新打开", true);
      }
    } finally {
      if (!pollStopped) {
        state.pollTimer = setTimeout(pollLoop, 500);
      }
    }
  }

  // ---------- Release Updates Check ----------
  let lastUpdateStatus = null;

  function renderUpdateState(data) {
    lastUpdateStatus = data;
    const badge = $("btn-update-badge");
    if (data?.has_update && data.latest) {
      $("update-badge-text").textContent = `新版 v${data.latest.number}`;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }

    $("updates-current-label").textContent = `当前版本：v${data?.current_version || state.doc?.app_version || APP_VERSION || "-"}`;
    $("updates-auto-check").checked = Boolean(data?.auto_check ?? true);
    const banner = $("updates-status-banner");
    banner.className = "updates-banner";

    if (data?.error) {
      banner.textContent = data.error;
      $("updates-notes").textContent = `发版页面：${data.releases_url || ""}`;
      $("btn-updates-skip").classList.add("hidden");
    } else if (data?.is_newer && data.latest) {
      banner.classList.add("has-new");
      banner.textContent = `发现新版本：v${data.latest.number}（${data.latest.name || data.latest.tag}）`;
      $("updates-notes").textContent = data.latest.notes || "请前往 GitHub Releases 查看完整更新日志。";
      const targetHref = data.latest.download_url || data.latest.page_url || data.releases_url;
      $("btn-updates-link").href = targetHref;
      $("btn-updates-link").textContent = data.latest.download_url ? "下载整合包" : "打开发布页";
      $("btn-updates-skip").classList.toggle("hidden", data.latest.number === data.skipped_version);
    } else if (data?.latest) {
      banner.classList.add("up-to-date");
      banner.textContent = `当前已是最新版本（线上最新：v${data.latest.number}）`;
      $("updates-notes").textContent = data.latest.notes || "当前版本已同步最新公开版本。";
      $("btn-updates-link").href = data.latest.page_url || data.releases_url;
      $("btn-updates-link").textContent = "打开发布页";
      $("btn-updates-skip").classList.add("hidden");
    } else {
      banner.textContent = "暂未检测到公开版本记录。";
      $("updates-notes").textContent = `发布页：${data?.releases_url || ""}`;
      $("btn-updates-skip").classList.add("hidden");
    }
  }

  async function checkUpdates(force = false) {
    try {
      const data = await api("GET", `/api/updates?force=${force ? 1 : 0}`);
      renderUpdateState(data);
      return data;
    } catch (_) {
      return null;
    }
  }

  async function openUpdatesModal() {
    openModal("modal-updates");
    const refreshBtn = $("btn-updates-refresh");
    refreshBtn.disabled = true;
    refreshBtn.textContent = "检查中…";
    $("updates-status-banner").className = "updates-banner";
    $("updates-status-banner").textContent = "正在检查 GitHub Releases 最新版本…";
    try {
      const data = await checkUpdates(true);
      if (!data) {
        $("updates-status-banner").textContent = "暂时无法获取更新信息，可点击右下角直接打开 GitHub 发布页。";
      }
    } finally {
      refreshBtn.disabled = false;
      refreshBtn.textContent = "重新检查";
    }
  }

  $("btn-update-badge").onclick = openUpdatesModal;
  $("btn-updates-refresh").onclick = () => openUpdatesModal();
  $("updates-auto-check").onchange = async (e) => {
    try {
      const data = await api("POST", "/api/updates/prefs", { auto_check: e.target.checked });
      renderUpdateState(data);
    } catch (err) {
      showToast(err.message, true);
    }
  };
  $("btn-updates-skip").onclick = async () => {
    const num = lastUpdateStatus?.latest?.number;
    if (!num) return;
    try {
      const data = await api("POST", "/api/updates/prefs", { skipped_version: num });
      renderUpdateState(data);
      showToast(`已忽略 v${num} 的顶栏提示`);
    } catch (err) {
      showToast(err.message, true);
    }
  };

  // ---------- Bootstrap ----------
  async function boot() {
    try {
      if (qs.get("demo") === "floating") {
        layout = sanitizeLayout({
          dockSizes: { left: 204, right: 264, bottom: 176 },
          docks: { left: [], right: ["layers", "fx"], bottom: ["timeline"] },
          floating: {
            palette: { x: 66, y: 64, w: 226, h: 374, z: 12 },
            navigator: { x: 904, y: 64, w: 244, h: 172, z: 13 },
          },
          leftCollapsed: false,
          nextZ: 15,
        });
      }
      applyLayout();
      const initial = await api("GET", "/api/state");
      applyServerState(initial, { fromSelf: true });
      const modalParam = qs.get("modal");
      if (modalParam === "audit") openAuditModal();
      else if (modalParam === "export") $("btn-export").click();
      else if (modalParam === "new") openModal("modal-new");
      else if (modalParam === "pixelize") openModal("modal-pixelize");
      else if (modalParam === "updates") openUpdatesModal();
      state.pollTimer = setTimeout(pollLoop, 500);
      if (!qs.get("demo") && !modalParam) {
        setTimeout(() => checkUpdates(false), 1800);
      }
    } catch (err) {
      showToast(`无法连接工作室服务：${err.message}`, true);
    }
  }

  boot();
})();
