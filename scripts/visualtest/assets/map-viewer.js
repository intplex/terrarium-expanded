/* Local, bounded raster and numeric-tile viewer. No fetch, services or workers. */
(() => {
  "use strict";
  const mount = document.getElementById("terrain-viewer");
  const source = document.getElementById("terrain-viewer-manifest");
  if (!mount || !source) return;
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  };
  // Assets stay beneath this report. Evidence may link to its verified parent.
  const localAsset = (path) => typeof path === "string" && path.length < 2048 &&
    !/^(?:[a-z][a-z0-9+.-]*:|\/|\\)/i.test(path) &&
    !path.split(/[\\/]/).some((part) => part === "..") && !/[\u0000-\u001f]/.test(path);
  const localEvidence = (path) => typeof path === "string" && path.length < 4096 &&
    !/[\u0000-\u001f]/.test(path) && !/^\/\//.test(path) &&
    (!/^[a-z][a-z0-9+.-]*:/i.test(path) || /^file:\/\//i.test(path));
  const finite = Number.isFinite;
  const positive = (value) => Number.isSafeInteger(value) && value > 0;
  let manifest;
  try {
    manifest = JSON.parse(source.textContent);
    if (manifest.schemaVersion !== 1 || manifest.kind !== "preview-map-viewer" ||
        !positive(manifest.grid.width) || !positive(manifest.grid.height) ||
        !positive(manifest.grid.blocksPerPixel) || !Array.isArray(manifest.layers) ||
        !Array.isArray(manifest.dataTiles) || manifest.layers.length > 32 || manifest.dataTiles.length > 65536) {
      throw Error("Unsupported viewer manifest");
    }
    for (const layer of manifest.layers) {
      if (!Array.isArray(layer.levels) || layer.levels.length > 32 ||
          !layer.levels.every((level) => localAsset(level.template) &&
            Number.isInteger(level.level) && level.level >= 0 && positive(level.width) &&
            positive(level.height) && positive(level.tileSize))) throw Error("Invalid local image inventory");
    }
    for (const tile of manifest.dataTiles) {
      if (!localAsset(tile.path) || typeof tile.id !== "string" || !Array.isArray(tile.window) ||
          tile.window.length !== 4 || !tile.window.every(Number.isSafeInteger) ||
          tile.window[0] < 0 || tile.window[1] < 0 || !positive(tile.window[2]) ||
          !positive(tile.window[3]) || tile.window[2] * tile.window[3] > 65536) {
        throw Error("Invalid numeric tile inventory");
      }
    }
  } catch (error) {
    mount.append(element("p", "The interactive map is unavailable. Use the static maps and evidence links below.", "tv-warning"));
    return;
  }
  const { grid, blockBounds: bounds } = manifest;
  const spacing = grid.blocksPerPixel;
  const width = grid.width;
  const height = grid.height;
  const imageLimit = Math.max(8, Math.min(64, manifest.limits?.imageCacheEntries || 64));
  const dataLimit = Math.max(1, Math.min(8, manifest.limits?.dataCacheEntries || 8));
  const maxZoom = Math.max(1, Math.min(64, manifest.limits?.maxZoom || 64));
  const minZoom = Math.max(0.000001, Math.min(1, manifest.limits?.minZoom || 0.000001));
  const images = new Map();
  const data = new Map();
  const errors = new Map();
  let activeScript = null;
  let nextData = null;
  let frame = null;
  let inspectTimer = null;
  let disposed = false;
  let selected = null;
  let hover = null;
  let inspectedKey = null;
  let scale = 1;
  let centre = [width / 2, height / 2];
  let initialized = false;
  let linked = false;
  let fullArea = false;
  let imageFailures = false;
  let overlayVisible = true;
  const layerById = new Map(manifest.layers.map((layer) => [layer.id, layer]));
  const tilesById = new Map(manifest.dataTiles.map((tile) => [tile.id, tile]));
  const heading = element("h2", "Explore retained terrain");
  const summary = element("p");
  const coverage = manifest.coverage || {};
  const valid = Number.isSafeInteger(coverage.validSamples) ? coverage.validSamples : 0;
  const planned = Number.isSafeInteger(coverage.plannedSamples) ? coverage.plannedSamples : width * height;
  summary.textContent = `${manifest.title || manifest.id} · Earth zoom ${manifest.zoom ?? "unavailable"} · ${spacing} block${spacing === 1 ? "" : "s"} per sample · ${valid.toLocaleString()} / ${planned.toLocaleString()} valid samples`;
  const toolbar = element("div", null, "tv-toolbar");
  const main = element("div", null, "tv-main");
  const maps = element("div", null, "tv-maps");
  const side = element("section", null, "tv-side");
  const legends = element("div", null, "tv-legends");
  const status = element("p", "", "tv-status");
  status.id = "tv-status";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  const help = element("p", "Drag to pan; scroll or use + / − to zoom. Focus a map and use arrow keys to pan, + / − to zoom, Home to reset, Enter to pin the centre, or Escape to unpin. North stays up. Coarse spacing leaves unsampled columns.", "tv-help");
  mount.append(heading, summary, toolbar, main, legends, status, help);
  main.append(maps, side);
  function button(label, id, handler) {
    const node = element("button", label);
    node.type = "button";
    node.id = id;
    node.addEventListener("click", handler);
    return node;
  }
  function checkbox(label, id, checked, handler) {
    const wrapper = element("label");
    const input = element("input");
    input.type = "checkbox";
    input.id = id;
    input.checked = checked;
    input.addEventListener("change", () => handler(input.checked));
    wrapper.append(input, document.createTextNode(label));
    return [wrapper, input];
  }
  const panes = [];
  function createPane(number) {
    const pane = element("section", null, "tv-pane");
    const title = element("span");
    const paneHeading = element("div", null, "tv-pane-heading");
    paneHeading.append(title, element("span", "N ↑", "tv-north"));
    const canvas = element("canvas", null, "tv-canvas");
    canvas.id = `tv-map-${number}`;
    canvas.tabIndex = 0;
    canvas.setAttribute("role", "img");
    const scaleLine = element("span", null, "tv-scale-line");
    const scaleText = element("span");
    const scaleWrapper = element("div", null, "tv-scale");
    scaleWrapper.append(scaleLine, scaleText);
    pane.append(paneHeading, canvas, scaleWrapper);
    const select = element("select");
    select.id = number ? "tv-layer-secondary" : "tv-layer-primary";
    for (const layer of manifest.layers) {
      const option = element("option", layer.title || layer.id);
      option.value = layer.id;
      select.append(option);
    }
    if (!manifest.layers.length) select.append(element("option", "No rendered layers"));
    select.disabled = !manifest.layers.length;
    if (number && manifest.layers.length > 1) select.selectedIndex = 1;
    const selectLabel = element("label");
    selectLabel.append(document.createTextNode(number ? "Second layer" : "Layer"), select);
    select.addEventListener("change", () => { renderLegends(); scheduleDraw(); });
    toolbar.append(selectLabel);
    maps.append(pane);
    const item = { pane, title, canvas, scaleLine, scaleText, select, selectLabel, width: 1, height: 1 };
    panes.push(item);
    addMapEvents(item);
    return item;
  }
  createPane(0);
  createPane(1);
  panes[1].pane.hidden = true;
  panes[1].selectLabel.hidden = true;
  const [linkedLabel] = checkbox("Linked second pane", "tv-linked", false, (checked) => {
    linked = checked;
    panes[1].pane.hidden = !checked;
    panes[1].selectLabel.hidden = !checked;
    maps.classList.toggle("tv-linked", checked);
    renderLegends(); scheduleDraw();
  });
  const [plannedLabel] = checkbox("Show entire planned area", "tv-planned", false, (checked) => {
    fullArea = checked; fit();
  });
  const [overlayLabel] = checkbox("Source uncertainty", "tv-uncertainty", true, (checked) => {
    overlayVisible = checked; scheduleDraw();
  });
  overlayLabel.hidden = !manifest.layers.some((layer) => layer.uncertaintyLevels?.length);
  toolbar.append(linkedLabel, button("+", "tv-zoom-in", () => zoom(scale * 2)),
    button("−", "tv-zoom-out", () => zoom(scale / 2)),
    button("Reset view", "tv-reset", () => fit()), plannedLabel, overlayLabel);
  toolbar.querySelector("#tv-zoom-in").setAttribute("aria-label", "Zoom in");
  toolbar.querySelector("#tv-zoom-out").setAttribute("aria-label", "Zoom out");
  side.append(element("h3", "Selected sample"));
  const form = element("form", null, "tv-navigation");
  form.id = "tv-navigation";
  const xInput = element("input");
  const zInput = element("input");
  for (const [input, axis] of [[xInput, "X"], [zInput, "Z"]]) {
    const label = element("label", `${axis} block coordinate`);
    input.type = "number"; input.step = "1"; input.required = true;
    input.id = `tv-${axis.toLowerCase()}`;
    label.append(input); form.append(label);
  }
  const go = element("button", "Go to X / Z");
  go.id = "tv-navigate"; go.type = "submit"; form.append(go);
  form.addEventListener("submit", (event) => {
    event.preventDefault(); navigate(xInput.valueAsNumber, zInput.valueAsNumber);
  });
  const cursorText = element("p", "Cursor: move over a map.", "tv-coordinates");
  cursorText.id = "tv-cursor";
  const sampleText = element("p", "Click a map or enter X / Z to pin a sample.", "tv-coordinates");
  sampleText.id = "tv-sample";
  const geographicText = element("p", "", "tv-coordinates");
  geographicText.id = "tv-geographic";
  const sampleStatus = element("p", "", "tv-status");
  sampleStatus.id = "tv-sample-status";
  const values = element("table", null, "tv-values");
  values.setAttribute("aria-label", "Retained numeric sample values");
  const evidence = element("div", null, "tv-evidence");
  const copyArea = element("textarea", null, "tv-copy");
  copyArea.id = "tv-copy-text"; copyArea.readOnly = true; copyArea.hidden = true;
  copyArea.setAttribute("aria-label", "Coordinates to copy");
  const copyButton = button("Copy coordinates", "tv-copy", () => copyCoordinates());
  copyButton.disabled = true;
  const queryButton = button("Copy inspect command (PowerShell)", "tv-copy-inspect", () => copyInspect());
  queryButton.disabled = true;
  queryButton.hidden = typeof manifest.inspectBundle?.path !== "string" ||
    /[\u0000-\u001f]/.test(manifest.inspectBundle.path);
  const shellQueryButton = button("Copy inspect command (sh)", "tv-copy-inspect-sh", () => copyInspect("sh"));
  shellQueryButton.disabled = true;
  shellQueryButton.hidden = queryButton.hidden;
  const unpinButton = button("Unpin", "tv-unpin", () => unpin());
  unpinButton.disabled = true;
  const sampleToolbar = element("div", null, "tv-toolbar");
  sampleToolbar.append(copyButton, queryButton, shellQueryButton, unpinButton);
  side.append(form, cursorText, sampleText, geographicText, sampleStatus, values, sampleToolbar, copyArea,
    element("p", "Water values describe mapped candidates and eligible bands, rather than measured Minecraft blocks.", "tv-help"), evidence);
  function sampleAt(column, row) {
    return [Math.min(bounds.maxXExclusive - 1, bounds.minX + column * spacing + Math.floor(spacing / 2)),
      Math.min(bounds.maxZExclusive - 1, bounds.minZ + row * spacing + Math.floor(spacing / 2))];
  }
  function geographic(x, z) {
    if (!Number.isInteger(manifest.zoom) || manifest.zoom < 8 || manifest.zoom > 12) return null;
    const span = 256 * 2 ** manifest.zoom;
    if (x < -span / 2 || x >= span / 2 || z < -span / 2 || z >= span / 2) return null;
    return [x / span * 360, Math.atan(Math.sinh(-z / span * 2 * Math.PI)) * 180 / Math.PI];
  }
  function cellAt(x, z) {
    if (!Number.isSafeInteger(x) || !Number.isSafeInteger(z) || x < bounds.minX || x >= bounds.maxXExclusive || z < bounds.minZ || z >= bounds.maxZExclusive) return null;
    return [Math.floor((x - bounds.minX) / spacing), Math.floor((z - bounds.minZ) / spacing)];
  }
  function pointAt(event, pane) {
    const rect = pane.canvas.getBoundingClientRect();
    const column = centre[0] + (event.clientX - rect.left - rect.width / 2) / scale;
    const row = centre[1] + (event.clientY - rect.top - rect.height / 2) / scale;
    if (column < 0 || column >= width || row < 0 || row >= height) return null;
    // The raster assigns a whole pixel to each clipped final cell. Its cursor
    // position spans only the actual remaining block interval.
    const cell = [Math.floor(column), Math.floor(row)];
    const cellMinX = bounds.minX + cell[0] * spacing;
    const cellMinZ = bounds.minZ + cell[1] * spacing;
    const cellWidth = Math.min(spacing, bounds.maxXExclusive - cellMinX);
    const cellHeight = Math.min(spacing, bounds.maxZExclusive - cellMinZ);
    return { cell, x: cellMinX + Math.floor((column - cell[0]) * cellWidth),
      z: cellMinZ + Math.floor((row - cell[1]) * cellHeight) };
  }
  function pinCell(column, row) {
    if (!Number.isInteger(column) || !Number.isInteger(row) || column < 0 || column >= width || row < 0 || row >= height) return false;
    selected = [column, row];
    const [x, z] = sampleAt(column, row);
    xInput.value = String(x); zInput.value = String(z);
    unpinButton.disabled = false; copyButton.disabled = false; queryButton.disabled = false; shellQueryButton.disabled = false;
    inspect(); scheduleDraw(); return true;
  }
  function navigate(x, z) {
    const cell = cellAt(x, z);
    if (!cell) {
      status.textContent = `Enter integer coordinates inside X [${bounds.minX}, ${bounds.maxXExclusive}) and Z [${bounds.minZ}, ${bounds.maxZExclusive}).`;
      return false;
    }
    centre = [cell[0] + 0.5, cell[1] + 0.5];
    pinCell(...cell);
    cursorText.textContent = `Requested coordinate: X ${x}, Z ${z}.`;
    status.textContent = "Coordinate pinned. Layer changes preserve the selected sample and map centre.";
    return true;
  }
  function unpin() {
    selected = null; unpinButton.disabled = true; copyButton.disabled = true; queryButton.disabled = true; shellQueryButton.disabled = true; copyArea.hidden = true;
    inspect(); scheduleDraw();
  }
  function clampCentre() {
    centre[0] = Math.max(0, Math.min(width, centre[0]));
    centre[1] = Math.max(0, Math.min(height, centre[1]));
  }
  function fit() {
    measure();
    const observed = manifest.observedSampleWindow;
    const window = !fullArea && Array.isArray(observed) && observed.length === 4 && observed[2] > 0 && observed[3] > 0 ? observed : [0, 0, width, height];
    centre = [window[0] + window[2] / 2, window[1] + window[3] / 2];
    scale = Math.max(minZoom, Math.min(maxZoom, (panes[0].width - 24) / window[2], (panes[0].height - 24) / window[3]));
    initialized = true; scheduleDraw();
  }
  function zoom(target, anchor = null, pane = panes[0]) {
    if (!finite(target)) return;
    const previous = scale;
    scale = Math.max(minZoom, Math.min(maxZoom, target));
    if (anchor) {
      const offsetX = anchor[0] - pane.width / 2;
      const offsetY = anchor[1] - pane.height / 2;
      centre[0] += offsetX / previous - offsetX / scale;
      centre[1] += offsetY / previous - offsetY / scale;
      clampCentre();
    }
    scheduleDraw();
  }
  function measure() {
    for (const pane of panes) {
      if (pane.pane.hidden) continue;
      const rect = pane.canvas.getBoundingClientRect();
      pane.width = Math.max(1, rect.width); pane.height = Math.max(1, rect.height);
      const ratio = Math.min(2, window.devicePixelRatio || 1, 4096 / Math.max(pane.width, pane.height));
      const w = Math.round(pane.width * ratio); const h = Math.round(pane.height * ratio);
      if (pane.canvas.width !== w || pane.canvas.height !== h) { pane.canvas.width = w; pane.canvas.height = h; }
      pane.ratio = ratio;
    }
  }
  function scheduleDraw() {
    if (frame !== null || disposed) return;
    frame = requestAnimationFrame(() => { frame = null; draw(); });
  }
  function touch(cache, key, value) { cache.delete(key); cache.set(key, value); }
  function evictImages() {
    while (images.size > imageLimit) {
      const key = images.keys().next().value; const item = images.get(key);
      item.image.onload = null; item.image.onerror = null;
      if (item.state === "loading") item.image.src = "";
      images.delete(key);
    }
  }
  function imageFor(path) {
    if (!localAsset(path)) return null;
    if (images.has(path)) {
      const item = images.get(path); touch(images, path, item);
      return item.state === "ready" ? item.image : null;
    }
    const image = new Image(); const item = { image, state: "loading" };
    image.onload = () => { item.state = "ready"; scheduleDraw(); };
    image.onerror = () => { item.state = "failed"; imageFailures = true; scheduleDraw(); };
    images.set(path, item); image.src = path; evictImages(); return null;
  }
  function drawInventory(context, levels, pane) {
    if (!levels?.length) return;
    let desired = Math.max(0, Math.floor(Math.log2(1 / scale)));
    // Reserve cache slots for both panes and optional overlays. A frame's
    // working set cannot evict itself while the local images are loading.
    const inventories = panes.filter((item) => !item.pane.hidden).reduce((count, item) => {
      const layer = layerById.get(item.select.value);
      return count + 1 + (overlayVisible && layer?.uncertaintyLevels?.length ? 1 : 0);
    }, 0);
    const tileBudget = Math.max(4, Math.floor(imageLimit / Math.max(1, inventories)));
    const lastLevel = Math.max(...levels.map((item) => item.level));
    while (desired < lastLevel) {
      const pixelsPerTile = levels[0].tileSize * 2 ** desired * scale;
      const count = (Math.ceil(pane.width / pixelsPerTile) + 1) * (Math.ceil(pane.height / pixelsPerTile) + 1);
      if (count <= tileBudget) break;
      desired += 1;
    }
    const level = levels.reduce((best, value) => Math.abs(value.level - desired) < Math.abs(best.level - desired) ? value : best, levels[0]);
    const factor = 2 ** level.level; const tileSize = level.tileSize;
    const left = centre[0] - pane.width / (2 * scale); const top = centre[1] - pane.height / (2 * scale);
    const minColumn = Math.max(0, Math.floor(left / factor / tileSize));
    const minRow = Math.max(0, Math.floor(top / factor / tileSize));
    const maxColumn = Math.min(Math.ceil(level.width / tileSize) - 1, Math.floor((left + pane.width / scale) / factor / tileSize));
    const maxRow = Math.min(Math.ceil(level.height / tileSize) - 1, Math.floor((top + pane.height / scale) / factor / tileSize));
    // The pyramid producer includes a single-tile final level, so every viewport fits its budget.
    context.save(); context.beginPath();
    context.rect(-left * scale, -top * scale, width * scale, height * scale); context.clip();
    for (let row = minRow; row <= maxRow; row += 1) {
      for (let column = minColumn; column <= maxColumn; column += 1) {
        const path = level.template.replaceAll("{level}", String(level.level)).replaceAll("{column}", String(column)).replaceAll("{row}", String(row));
        const image = imageFor(path); if (!image) continue;
        const x = (column * tileSize * factor - left) * scale; const y = (row * tileSize * factor - top) * scale;
        context.drawImage(image, x, y, image.naturalWidth * factor * scale, image.naturalHeight * factor * scale);
      }
    }
    context.restore();
  }
  function draw() {
    if (disposed) return; measure();
    if (!initialized) { fit(); return; }
    for (const pane of panes) {
      if (pane.pane.hidden) continue;
      const context = pane.canvas.getContext("2d");
      if (!context) { status.textContent = "Canvas rendering is unavailable. Use the static maps below."; return; }
      context.setTransform(pane.ratio, 0, 0, pane.ratio, 0, 0);
      context.clearRect(0, 0, pane.width, pane.height); context.imageSmoothingEnabled = false;
      const layer = layerById.get(pane.select.value);
      pane.title.textContent = layer?.title || "Unobserved region";
      pane.canvas.setAttribute("aria-label", `${pane.title.textContent}, north up. Arrow keys pan; plus and minus zoom; Enter pins the centre.`);
      if (layer) { drawInventory(context, layer.levels, pane); if (overlayVisible) drawInventory(context, layer.uncertaintyLevels, pane); }
      const point = selected || hover?.cell;
      if (point) {
        const x = (point[0] + 0.5 - centre[0]) * scale + pane.width / 2;
        const y = (point[1] + 0.5 - centre[1]) * scale + pane.height / 2;
        context.strokeStyle = "#111a22"; context.lineWidth = 4;
        context.beginPath(); context.moveTo(x - 11, y); context.lineTo(x + 11, y);
        context.moveTo(x, y - 11); context.lineTo(x, y + 11); context.stroke();
        context.strokeStyle = selected ? "#ffd87b" : "#ffffff"; context.lineWidth = 2; context.stroke();
        if (scale >= 5) { context.lineWidth = 1; context.strokeRect(x - scale / 2, y - scale / 2, scale, scale); }
      }
      const desiredBlocks = 90 * spacing / scale; const power = 10 ** Math.floor(Math.log10(desiredBlocks));
      const units = desiredBlocks / power; const blocks = (units >= 5 ? 5 : units >= 2 ? 2 : 1) * power;
      pane.scaleLine.style.width = `${blocks * scale / spacing}px`;
      pane.scaleText.textContent = `${Number(blocks.toPrecision(6))} blocks · ${Number(scale.toPrecision(4))} px/sample`;
    }
    if (imageFailures) status.textContent = "Some local image tiles could not be loaded. Hatched areas may include unavailable images; use the native image links below.";
    evictImages();
  }
  function addMapEvents(pane) {
    let drag = null;
    pane.canvas.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      pane.canvas.focus({ preventScroll: true }); pane.canvas.setPointerCapture(event.pointerId);
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY, start: centre.slice(), moved: false };
    });
    pane.canvas.addEventListener("pointermove", (event) => {
      if (drag?.id === event.pointerId) {
        const dx = event.clientX - drag.x; const dy = event.clientY - drag.y;
        if (Math.hypot(dx, dy) > 3) drag.moved = true;
        if (drag.moved) { centre = [drag.start[0] - dx / scale, drag.start[1] - dy / scale]; clampCentre(); }
      }
      hover = pointAt(event, pane); updateCursor();
      if (!selected) { clearTimeout(inspectTimer); inspectTimer = setTimeout(inspect, 100); }
      scheduleDraw();
    });
    pane.canvas.addEventListener("pointerup", (event) => {
      if (!drag || drag.id !== event.pointerId) return;
      const moved = drag.moved; drag = null;
      if (pane.canvas.hasPointerCapture(event.pointerId)) pane.canvas.releasePointerCapture(event.pointerId);
      if (!moved) { hover = pointAt(event, pane); updateCursor(); if (hover) pinCell(...hover.cell); }
    });
    const cancelDrag = () => { drag = null; };
    pane.canvas.addEventListener("pointercancel", cancelDrag);
    pane.canvas.addEventListener("lostpointercapture", cancelDrag);
    pane.canvas.addEventListener("pointerleave", () => {
      if (!drag) { hover = null; updateCursor(); if (!selected) inspect(); scheduleDraw(); }
    });
    pane.canvas.addEventListener("wheel", (event) => {
      event.preventDefault(); const rect = pane.canvas.getBoundingClientRect();
      zoom(scale * Math.exp(-Math.max(-120, Math.min(120, event.deltaY)) * 0.005),
        [event.clientX - rect.left, event.clientY - rect.top], pane);
      hover = pointAt(event, pane); updateCursor(); if (!selected) inspect();
    }, { passive: false });
    pane.canvas.addEventListener("keydown", (event) => {
      const pan = (event.shiftKey ? 180 : 60) / scale;
      if (event.key === "ArrowLeft") centre[0] -= pan;
      else if (event.key === "ArrowRight") centre[0] += pan;
      else if (event.key === "ArrowUp") centre[1] -= pan;
      else if (event.key === "ArrowDown") centre[1] += pan;
      else if (event.key === "+" || event.key === "=") zoom(scale * 2);
      else if (event.key === "-" || event.key === "_") zoom(scale / 2);
      else if (event.key === "Home") fit();
      else if (event.key === "Escape") unpin();
      else if (event.key === "Enter" || event.key === " ") pinCell(Math.min(width - 1, Math.floor(centre[0])), Math.min(height - 1, Math.floor(centre[1])));
      else return;
      event.preventDefault(); clampCentre(); scheduleDraw();
    });
  }
  function updateCursor() {
    cursorText.textContent = hover ? `Cursor: X ${hover.x}, Z ${hover.z} · cell ${hover.cell[0]}, ${hover.cell[1]}.` : "Cursor: outside the planned map.";
  }
  function findTile(column, row) {
    return manifest.dataTiles.find((tile) => column >= tile.window[0] && row >= tile.window[1] &&
      column < tile.window[0] + tile.window[2] && row < tile.window[1] + tile.window[3]);
  }
  const fieldLabels = manifest.fieldLabels || [
    ["terrainY", "Terrain Y (before mapped bed)"], ["effectiveSolidTopY", "Effective mapped bed Y"],
    ["mappedWaterType", "Mapped water type"], ["mappedWaterStatus", "Mapped candidate status"],
    ["mappedWaterSurfaceY", "Stored mapped head Y"], ["displayedWaterSurfaceY", "Eligible mapped head Y"],
    ["mappedDepth", "Mapped depth (blocks)"], ["biomeId", "Surface biome source ID"],
    ["sourceSupport", "Source support"], ["oceanMask", "Accepted ocean mask"],
    ["waterBodyKind", "Inland water kind"], ["inlandWaterY", "Resolved inland head Y"],
    ["inlandWaterInterior", "Inland water interior"], ["inlandWaterEnabled", "Inland water enabled"],
    ["waterDataComplete", "Water inputs complete"], ["sourceWaterDataAvailable", "Source water data available"],
    ["sourceWaterPixelKnown", "Source water pixel known"],
  ];
  function displayField(field, index) {
    if (!field) return "Not retained";
    const validity = field.validity?.[index];
    if (validity === 0) return "Unobserved";
    if (validity === 2) return "Inapplicable";
    if (validity !== 1) return "Unavailable";
    const value = field.values[index];
    if (field.dictionary) return String(field.dictionary[value] ?? "Unavailable dictionary entry");
    if (field.codes && Object.hasOwn(field.codes, String(value))) return String(field.codes[String(value)]);
    return String(value);
  }
  function renderValues(payload = null, index = 0) {
    values.replaceChildren();
    for (const [name, label] of fieldLabels) {
      const row = element("tr"); const title = element("th", label); title.scope = "row";
      const value = element("td", payload ? displayField(payload.fields[name], index) : "Unobserved");
      value.dataset.field = name; row.append(title, value); values.append(row);
    }
  }
  function showEvidence(tile) {
    evidence.replaceChildren(); if (!tile) return;
    evidence.append(element("h3", "Source evidence"));
    for (const item of (tile.evidence || [])) {
      if (!localEvidence(item.href)) continue;
      const link = element("a", item.label || "Verified receipt"); link.href = item.href; evidence.append(link);
    }
    if (tile.sourceSummary) {
      const details = element("details");
      details.append(element("summary", "Recorded source support"),
        element("pre", typeof tile.sourceSummary === "string" ? tile.sourceSummary : JSON.stringify(tile.sourceSummary, null, 2)));
      evidence.append(details);
    }
  }
  function inspect() {
    clearTimeout(inspectTimer); const point = selected || hover?.cell;
    if (!point) {
      sampleText.textContent = "Click a map or enter X / Z to pin a sample.";
      geographicText.textContent = ""; sampleStatus.textContent = "";
      values.replaceChildren(); evidence.replaceChildren(); inspectedKey = null; return;
    }
    const [column, row] = point; const [x, z] = sampleAt(column, row);
    sampleText.textContent = `${selected ? "Pinned" : "Hover"} sample: X ${x}, Z ${z} · global cell ${column}, ${row}.`;
    const geo = geographic(x, z);
    geographicText.textContent = geo ? `Sample longitude ${geo[0].toFixed(7)}°, latitude ${geo[1].toFixed(7)}°.` : "Sample longitude / latitude: unavailable.";
    const tile = findTile(column, row); showEvidence(tile);
    if (!tile) {
      inspectedKey = null;
      sampleStatus.textContent = "Unobserved: no verified numeric tile covers this sample. Missing coverage does not establish ocean or dry land.";
      renderValues(); return;
    }
    inspectedKey = `${tile.id}:${column}:${row}`;
    if (data.has(tile.id)) {
      const payload = data.get(tile.id); touch(data, tile.id, payload);
      const index = (row - tile.window[1]) * tile.window[2] + column - tile.window[0];
      renderValues(payload, index); sampleStatus.textContent = `Verified retained values · ${tile.id}.`; return;
    }
    renderValues();
    if (errors.has(tile.id)) {
      sampleStatus.textContent = "Numeric data could not be loaded. Use the linked verified receipt; unavailable values remain unobserved."; return;
    }
    sampleStatus.textContent = "Loading local numeric tile…"; requestData(tile);
  }
  function requestData(tile) {
    if (disposed || data.has(tile.id)) return;
    if (activeScript) { if (activeScript.id !== tile.id) nextData = tile; return; }
    const script = element("script"); activeScript = { id: tile.id, script, received: false };
    script.async = true; script.src = tile.path;
    const finish = (failed) => {
      if (!activeScript || activeScript.script !== script) return;
      if (failed || !activeScript.received) {
        touch(errors, tile.id, true);
        while (errors.size > dataLimit) errors.delete(errors.keys().next().value);
      }
      script.onload = null; script.onerror = null; script.remove(); activeScript = null;
      const next = nextData; nextData = null;
      inspect();
      if (next && !activeScript && !data.has(next.id) && !errors.has(next.id)) requestData(next);
    };
    script.onload = () => finish(false); script.onerror = () => finish(true); mount.append(script);
  }
  function validPayload(id, payload) {
    const tile = tilesById.get(id);
    if (!tile || !payload || payload.id !== id || !payload.fields || !Array.isArray(payload.window) ||
        payload.window.some((value, i) => value !== tile.window[i]) || payload.window.length !== 4) return false;
    const length = tile.window[2] * tile.window[3]; const fields = Object.values(payload.fields);
    if (fields.length > 64) return false;
    return fields.every((field) => field && Array.isArray(field.values) && Array.isArray(field.validity) &&
      field.values.length === length && field.validity.length === length && field.values.every(finite) &&
      field.validity.every((code) => code === 0 || code === 1 || code === 2) &&
      (!field.dictionary || (Array.isArray(field.dictionary) && field.dictionary.length <= 65536 &&
        field.dictionary.every((value) => typeof value === "string" && value.length <= 2048))));
  }
  window.TerrainViewerData = (id, payload) => {
    if (disposed || !activeScript || activeScript.id !== id || !validPayload(id, payload)) return;
    activeScript.received = true; touch(data, id, payload);
    while (data.size > dataLimit) data.delete(data.keys().next().value);
  };
  function swatchGroup(container, title, stops, unit = "") {
    if (!Array.isArray(stops) || !stops.length) return;
    container.append(element("p", title)); const swatches = element("div", null, "tv-swatches");
    for (const stop of stops) {
      if (!/^#[0-9a-f]{6}$/i.test(stop.color || "")) continue;
      const swatch = element("span", null, "tv-swatch"); swatch.style.backgroundColor = stop.color;
      const name = stop.label ?? stop.id ?? stop.category ?? stop.type ?? stop.y ?? stop.depth ?? "";
      const label = element("span", `${name}${unit} (${stop.color})`);
      const item = element("span", null, "tv-swatch-item"); item.append(swatch, label); swatches.append(item);
    }
    container.append(swatches);
  }
  function renderLegends() {
    legends.replaceChildren();
    for (const pane of panes) {
      if (pane.pane.hidden) continue;
      const layer = layerById.get(pane.select.value); if (!layer) continue;
      const legend = layer.legend || {}; const box = element("section", null, "tv-legend");
      box.append(element("h3", layer.title || layer.id));
      if (layer.id === "topography") {
        swatchGroup(box, "Base elevation (block Y; land may be shaded)", legend.elevationStops);
        swatchGroup(box, "Mapped water depth", legend.waterDepthStops, " blocks");
      } else if (layer.id === "height" || layer.id === "water-height") {
        swatchGroup(box, "Fixed elevation (block Y)", legend.heightScale?.stops);
      } else if (layer.id === "hillshade") {
        swatchGroup(box, "Illumination grayscale", [{ label: "0 illumination", color: "#202020" }, { label: "1 illumination", color: "#ffffff" }]);
      } else if (layer.id === "slope") {
        swatchGroup(box, "Slope", [{ label: `${legend.slopeScale?.minDegrees ?? 0}°`, color: "#000000" }, { label: `${legend.slopeScale?.maxDegrees ?? 90}°`, color: "#ffffff" }]);
      } else if (layer.id === "water") swatchGroup(box, "Mapped water type", legend.waterTypeSwatches);
      else if (layer.id === "coastline") {
        swatchGroup(box, "Accepted classification", legend.coastlineSwatches);
        if (legend.boundaryOverlay) swatchGroup(box, "Observed-neighbour coastline", [{ label: "Coastline", color: legend.boundaryOverlay.color }]);
      } else if (layer.id === "bathymetry") swatchGroup(box, "Ocean depth", legend.waterDepthStops, " blocks");
      else if (layer.id === "biomes") swatchGroup(box, "Surface biome source", legend.swatches);
      else if (layer.id === "quality") swatchGroup(box, "Original source support", legend.coverageSwatches);
      else swatchGroup(box, "Layer colours", legend.swatches || legend.elevationStops);
      const missing = element("span", null, "tv-swatch tv-missing"); const missingText = element("p");
      missingText.append(missing, document.createTextNode(" Hatched: missing, pending or inapplicable layer value; never inferred water."));
      box.append(missingText);
      if (layer.uncertaintyLevels?.length && legend.uncertaintyOverlay) {
        swatchGroup(box, "Source uncertainty overlay", [{ label: "Uncertain observed source support", color: legend.uncertaintyOverlay.color }]);
      }
      if (layer.coverage) box.append(element("p", `${layer.coverage.validSamples ?? 0} / ${layer.coverage.plannedSamples ?? planned} valid retained samples.`));
      const details = element("details");
      details.append(element("summary", "Exact legend and conventions"), element("pre", JSON.stringify(legend, null, 2))); box.append(details);
      for (const [path, label] of [[layer.image, "Native PNG"], [layer.metadata, "Map metadata and legend"]]) {
        if (!localAsset(path)) continue;
        const link = element("a", label); link.href = path; const paragraph = element("p"); paragraph.append(link); box.append(paragraph);
      }
      legends.append(box);
    }
  }
  async function copyText(text, copied, fallback) {
    copyArea.value = text;
    try {
      if (!navigator.clipboard?.writeText) throw Error("Clipboard unavailable");
      await navigator.clipboard.writeText(text); if (!disposed) status.textContent = copied;
    } catch (error) {
      if (disposed) return;
      copyArea.hidden = false; copyArea.focus(); copyArea.select();
      status.textContent = fallback;
    }
  }
  async function copyCoordinates() {
    if (!selected) return;
    const [x, z] = sampleAt(...selected);
    await copyText(`Preview ${manifest.id}\nX ${x} Z ${z}\nGlobal cell ${selected[0]} ${selected[1]}\nRetained spacing ${spacing} blocks per sample`,
      "Sample coordinates copied.", "Coordinates are selected below. Use your browser’s Copy command.");
  }
  function inspectArguments() {
    if (!selected || queryButton.hidden) return null;
    const [x, z] = sampleAt(...selected);
    return ["python", "scripts/visualtest/cli.py", "inspect", manifest.inspectBundle.path, "--at", String(x), String(z)];
  }
  async function copyInspect(shell = "powershell") {
    const arguments_ = inspectArguments(); if (!arguments_) return;
    if (shell === "sh") {
      const command = arguments_.map((value) => "'" + value.replace(/'/g, "'\"'\"'") + "'").join(" ");
      await copyText(command, "Offline inspect command copied. Run it from the repository root in a POSIX shell.",
        "POSIX shell inspect command selected below. Copy it and run from the repository root.");
      return;
    }
    const command = "& " + arguments_.map((value) => `'${value.replace(/'/g, "''")}'`).join(" ");
    await copyText(command, "Offline inspect command copied. Run it from the repository root in PowerShell.",
      "PowerShell inspect command selected below. Copy it and run from the repository root.");
  }
  const observer = typeof ResizeObserver === "function" ? new ResizeObserver(() => scheduleDraw()) : null;
  if (observer) observer.observe(maps);
  const resized = () => scheduleDraw(); window.addEventListener("resize", resized);
  renderLegends(); scheduleDraw();
  window.TerrainMapViewer = Object.freeze({
    getState: () => ({ centre: centre.slice(), scale, selected: selected?.slice() || null,
      sampledPosition: selected ? sampleAt(...selected) : null,
      cursor: hover ? { x: hover.x, z: hover.z, cell: hover.cell.slice() } : null,
      layers: panes.filter((pane) => !pane.pane.hidden).map((pane) => pane.select.value), linked, fullArea,
      dataCacheEntries: data.size, imageCacheEntries: images.size, activeDataScripts: activeScript ? 1 : 0,
      queuedDataScripts: nextData ? 1 : 0, inspectedKey,
      limits: { imageCacheEntries: imageLimit, dataCacheEntries: dataLimit, minZoom, maxZoom } }),
    navigate, pinCell, sampleAt, geographic, inspectArguments,
    setLayer: (id, pane = 0) => {
      if (!layerById.has(id) || !panes[pane]) return false;
      panes[pane].select.value = id; renderLegends(); scheduleDraw(); return true;
    },
    setZoom: (value) => zoom(value), reset: fit,
    destroy: () => {
      disposed = true; if (frame !== null) cancelAnimationFrame(frame);
      clearTimeout(inspectTimer); observer?.disconnect(); window.removeEventListener("resize", resized);
      for (const item of images.values()) { item.image.onload = null; item.image.onerror = null; item.image.src = ""; }
      images.clear(); data.clear(); errors.clear();
      if (activeScript) { activeScript.script.onload = null; activeScript.script.onerror = null; activeScript.script.remove(); }
      activeScript = null; nextData = null; mount.replaceChildren();
    },
  });
})();
