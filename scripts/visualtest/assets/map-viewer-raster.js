/* Deterministic raster levels with bounded local image loads and viewport surfaces. */
(() => {
  "use strict";
  const levelWeights = (levels, scale, continuous) => {
    const desired = Math.max(0, Math.log2(1 / scale));
    const choose = (number) => levels.reduce((best, item) =>
      Math.abs(item.level - number) < Math.abs(best.level - number) ? item : best, levels[0]);
    if (!continuous || desired === 0) return [[choose(Math.ceil(desired)), 1]];
    const lower = choose(Math.floor(desired));
    const upper = choose(Math.ceil(desired));
    if (lower.level === upper.level) return [[lower, 1]];
    const fraction = Math.max(0, Math.min(1, (desired - lower.level) / (upper.level - lower.level)));
    return [[lower, 1 - fraction], [upper, fraction]].filter(([, weight]) => weight > 0);
  };

  function create({ limit = 64, concurrency = 8, localAsset, changed }) {
    const images = new Map();
    const surfaces = new Map();
    const availability = new WeakMap();
    const wanted = new Map();
    const used = new Set();
    let active = 0;
    let failed = false;
    let disposed = false;
    const touch = (path, item) => { images.delete(path); images.set(path, item); };
    const release = (surface) => { surface.canvas.width = 0; surface.canvas.height = 0; };

    function evict() {
      for (const [path, item] of images) {
        if (images.size < limit) break;
        if (item.state === "loading") continue;
        item.image.onload = null; item.image.onerror = null;
        images.delete(path);
      }
    }

    function load() {
      for (const [path] of [...wanted].sort((a, b) => a[1] - b[1])) {
        if (disposed || active >= concurrency) break;
        if (images.has(path)) continue;
        evict();
        if (images.size >= limit) break;
        const image = new Image();
        const item = { image, state: "loading" };
        const finish = (state) => {
          if (disposed || item.state !== "loading") return;
          active -= 1; item.state = state;
          failed ||= state === "failed";
          image.onload = null; image.onerror = null;
          changed();
        };
        image.onload = () => finish("ready");
        image.onerror = () => finish("failed");
        images.set(path, item); active += 1; image.src = path;
      }
    }

    function surfaceFor(level, pane, view) {
      const ratio = Math.min(1, 2048 / Math.max(pane.width, pane.height));
      const key = JSON.stringify([level.template, level.level, pane.canvas.id, pane.width, pane.height,
        view.centre, view.scale, ratio]);
      used.add(key);
      if (!surfaces.has(key)) {
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(pane.width * ratio));
        canvas.height = Math.max(1, Math.round(pane.height * ratio));
        const context = canvas.getContext("2d");
        context.setTransform(ratio, 0, 0, ratio, 0, 0);
        context.imageSmoothingEnabled = false;
        surfaces.set(key, { canvas, context, painted: new Set(), ratio });
      }
      return surfaces.get(key);
    }

    function paint(level, pane, view) {
      const surface = surfaceFor(level, pane, view);
      const factor = 2 ** level.level;
      const tileSize = level.tileSize;
      const left = view.centre[0] - pane.width / (2 * view.scale);
      const top = view.centre[1] - pane.height / (2 * view.scale);
      const minColumn = Math.max(0, Math.floor(left / factor / tileSize));
      const minRow = Math.max(0, Math.floor(top / factor / tileSize));
      const maxColumn = Math.min(Math.ceil(level.width / tileSize) - 1,
        Math.floor((left + pane.width / view.scale) / factor / tileSize));
      const maxRow = Math.min(Math.ceil(level.height / tileSize) - 1,
        Math.floor((top + pane.height / view.scale) / factor / tileSize));
      const context = surface.context;
      if (level.presentTiles && !availability.has(level)) {
        availability.set(level, new Set(level.presentTiles.map(([column, row]) => `${column},${row}`)));
      }
      const present = availability.get(level);
      const edge = (value) => Math.round(value * surface.ratio) / surface.ratio;
      context.save(); context.beginPath();
      context.rect(-left * view.scale, -top * view.scale, view.width * view.scale, view.height * view.scale);
      context.clip();
      for (let row = minRow; row <= maxRow; row += 1) {
        for (let column = minColumn; column <= maxColumn; column += 1) {
          if (present && !present.has(`${column},${row}`)) continue;
          const path = level.template.replaceAll("{level}", String(level.level))
            .replaceAll("{column}", String(column)).replaceAll("{row}", String(row));
          if (!localAsset(path) || surface.painted.has(path)) continue;
          const item = images.get(path);
          if (item?.state === "ready") {
            touch(path, item);
            const x = edge((column * tileSize * factor - left) * view.scale);
            const y = edge((row * tileSize * factor - top) * view.scale);
            // A magnified image export repeats each logical cell in both axes.
            const pixels = level.pixelScale ?? 1;
            const right = edge(((column * tileSize + item.image.naturalWidth / pixels) * factor - left) * view.scale);
            const bottom = edge(((row * tileSize + item.image.naturalHeight / pixels) * factor - top) * view.scale);
            context.drawImage(item.image, x, y, right - x, bottom - y);
            surface.painted.add(path);
          } else if (item?.state === "failed") surface.painted.add(path);
          else {
            const distance = (column * tileSize * factor - view.centre[0]) ** 2 +
              (row * tileSize * factor - view.centre[1]) ** 2;
            wanted.set(path, Math.min(wanted.get(path) ?? Infinity, distance));
          }
        }
      }
      context.restore();
      return surface.canvas;
    }

    return {
      beginFrame() { used.clear(); wanted.clear(); },
      draw(context, levels, pane, view, continuous = false) {
        if (!levels?.length) return [];
        const selected = levelWeights(levels, view.scale, continuous);
        context.save();
        // Add weighted premultiplied colors, rather than source-over fading
        // which would darken opaque pixels during the transition.
        if (selected.length > 1) context.globalCompositeOperation = "lighter";
        context.imageSmoothingEnabled = false;
        for (const [level, weight] of selected) {
          context.globalAlpha = weight;
          context.drawImage(paint(level, pane, view), 0, 0, pane.width, pane.height);
        }
        context.restore();
        return selected.map(([level, weight]) => ({ level: level.level, weight }));
      },
      endFrame() {
        for (const [key, surface] of surfaces) {
          if (!used.has(key)) { release(surface); surfaces.delete(key); }
        }
        load();
      },
      state() {
        return { imageCacheEntries: images.size, activeImageLoads: active,
          pendingImageLoads: [...wanted.keys()].filter((path) => !images.has(path)).length,
          viewportSurfaces: surfaces.size,
          viewportSurfacePixels: [...surfaces.values()].reduce((sum, item) => sum + item.canvas.width * item.canvas.height, 0),
          imageFailures: failed };
      },
      destroy() {
        disposed = true;
        for (const item of images.values()) {
          item.image.onload = null; item.image.onerror = null; item.image.src = "";
        }
        for (const surface of surfaces.values()) release(surface);
        images.clear(); surfaces.clear(); wanted.clear(); used.clear(); active = 0;
      },
    };
  }
  window.TerrainRasterView = Object.freeze({ create, levelWeights });
})();
