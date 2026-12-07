// SVG boxes, curved arrows and path tracing adapted from patient-map-kit/templates/cascade.html.
const map = document.querySelector("#tumor .cascade-map");
const grid = map.querySelector(".cascade-grid");
const svg = map.querySelector(".cascade-lines");
const panel = map.querySelector(".cascade-panel");
const list = document.querySelector("#tumor .why-list");
const phone = matchMedia("(max-width: 639.98px)");

function shape(tag, attributes, parent) {
  const element = document.createElementNS(svg.namespaceURI, tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  parent.append(element);
  return element;
}

// Round the corners of a path routed through the gutters.
function route(points) {
  let path = `M ${points[0]}`;
  for (let i = 1; i < points.length - 1; i++) {
    const [x, y] = points[i];
    const toward = ([px, py]) => {
      const length = Math.hypot(px - x, py - y);
      const scale = length ? Math.min(10 / length, .45) : 0;
      return [x + (px - x) * scale, y + (py - y) * scale];
    };
    path += ` L ${toward(points[i - 1])} Q ${x},${y} ${toward(points[i + 1])}`;
  }
  return path + ` L ${points.at(-1)}`;
}

function render({literature, nodes, models}) {
  const model = models[0];
  const boxes = new Map();
  const defs = shape("defs", {}, svg);
  for (const [name, color] of [["base", "--w-line-strong"], ["active", "--w-accent"]]) {
    const marker = shape("marker", {
      id: "cascade-tip-" + name, viewBox: "0 0 8 8", refX: 7, refY: 4,
      markerWidth: 8, markerHeight: 8, markerUnits: "userSpaceOnUse", orient: "auto",
    }, defs);
    shape("path", {d: "M0 0 L8 4 L0 8 Z", fill: `var(${color})`}, marker);
  }
  const edges = model.edges.map(([from, to, strength]) => ({
    from, to, path: shape("path", {class: "cascade-edge " + strength, "marker-end": "url(#cascade-tip-base)"}, svg),
  }));
  let current;

  function trace(id) {
    const paths = new Set();
    const related = new Set([id]);
    function walk(key, start, end) {
      for (const edge of edges) {
        if (edge[start] !== key || paths.has(edge)) continue;
        paths.add(edge);
        related.add(edge[end]);
        walk(edge[end], start, end);
      }
    }
    walk(id, "from", "to");
    walk(id, "to", "from");
    map.classList.toggle("tracing", Boolean(id));
    for (const [key, box] of boxes) {
      box.classList.toggle("traced", related.has(key));
      box.classList.toggle("current", key === id);
    }
    for (const edge of edges) {
      const active = paths.has(edge);
      edge.path.classList.toggle("traced", active);
      edge.path.setAttribute("marker-end", active ? "url(#cascade-tip-active)" : "url(#cascade-tip-base)");
    }
  }

  function placePanel() {
    if (!current) return;
    const box = boxes.get(current);
    const width = panel.offsetWidth, height = panel.offsetHeight;
    const x = box.offsetLeft, y = box.offsetTop;
    const clampX = left => Math.max(6, Math.min(left, map.clientWidth - width - 6));
    const candidates = [[clampX(x), y - height - 4], [clampX(x), y + box.offsetHeight + 4]];
    if (!phone.matches) {
      candidates.push([x + box.offsetWidth + 4, y], [x - width - 4, y]);
    }
    // Prefer clear space next to the box so the reader can still follow its path.
    const mapTop = map.getBoundingClientRect().top;
    const navBottom = document.querySelector("nav.jump").getBoundingClientRect().bottom;
    function coveredArea([left, top]) {
      if (left < 0 || left + width > map.clientWidth) return Infinity;
      const offscreen = Math.max(0, navBottom - mapTop - top)
        + Math.max(0, mapTop + top + height - innerHeight);
      let area = offscreen * width * 2;
      for (const other of boxes.values()) {
        const w = Math.min(left + width, other.offsetLeft + other.offsetWidth) - Math.max(left, other.offsetLeft);
        const h = Math.min(top + height, other.offsetTop + other.offsetHeight) - Math.max(top, other.offsetTop);
        area += Math.max(0, w) * Math.max(0, h) * (other.classList.contains("traced") ? 2 : 1);
      }
      return area;
    }
    const [left, top] = candidates.sort((a, b) => coveredArea(a) - coveredArea(b))[0];
    panel.style.top = top + "px";
    panel.style.left = left + "px";
  }

  function inspect(id) {
    if (current === id) return;
    if (current) boxes.get(current).removeAttribute("aria-details");
    current = id;
    trace(id);
    panel.hidden = !id;
    if (!id) return;
    const node = nodes[id];
    const quote = document.createElement("blockquote");
    quote.textContent = "“" + node.quote + "”";
    panel.replaceChildren(quote);
    for (const key of node.lit) {
      const link = document.createElement("a");
      link.href = literature[key];
      link.textContent = key;
      panel.append(link);
    }
    // Keep each quote's links next in the keyboard reading order.
    boxes.get(id).after(panel);
    boxes.get(id).setAttribute("aria-details", panel.id);
    placePanel();
  }

  function reflectSelection() {
    for (const [id, box] of boxes) {
      const effect = nodes[id].effect;
      if (effect) box.setAttribute("aria-pressed", list.children[effect - 1].classList.contains("selected"));
    }
  }

  for (const [column, entries] of model.nodes.entries()) {
    const header = document.createElement("div");
    header.className = "cascade-column";
    header.style.gridArea = "col" + column;
    header.id = "cascade-col-" + column;
    header.textContent = model.cols[column];
    grid.append(header);
    for (const entry of entries) {
      const [id, kind = ""] = Array.isArray(entry) ? entry : [entry];
      const node = nodes[id];
      const box = document.createElement("button");
      box.type = "button";
      box.className = ("cascade-node " + kind).trim();
      box.style.gridArea = id;
      box.dataset.node = id;
      box.setAttribute("aria-describedby", header.id);
      const background = shape("svg", {"aria-hidden": "true"}, box);
      shape("rect", {width: "100%", height: "100%", rx: 8}, background);
      box.append(node.t);
      if (node.s) {
        const subtitle = document.createElement("small");
        subtitle.textContent = node.s;
        box.append(subtitle);
      }
      grid.append(box);
      boxes.set(id, box);
      box.addEventListener("pointerenter", event => { if (event.pointerType !== "touch") inspect(id); });
      box.addEventListener("focus", () => inspect(id));
      box.addEventListener("click", () => {
        inspect(id);
        if (node.effect) list.children[node.effect - 1].click();
      });
    }
  }

  function draw() {
    // offset coordinates stay in the map's own space when the page scrolls.
    const bounds = new Map();
    for (const [id, box] of boxes) {
      bounds.set(id, {
        left: box.offsetLeft, right: box.offsetLeft + box.offsetWidth,
        top: box.offsetTop, bottom: box.offsetTop + box.offsetHeight,
        x: box.offsetLeft + box.offsetWidth / 2, y: box.offsetTop + box.offsetHeight / 2,
      });
    }
    const lanes = [];
    for (const {from, to, path} of edges) {
      const a = bounds.get(from), b = bounds.get(to);
      let d;
      if (phone.matches) {
        // Root links share a trunk on the left. Other paths reuse right lanes
        // only when their vertical spans do not overlap.
        const root = from === "tumor";
        let side = a.left, lane = side - 17, end = b.left - 3;
        if (!root) {
          let i = lanes.findIndex(spans => spans.every(([lo, hi]) => b.y < lo || a.y > hi));
          if (i < 0) { i = lanes.length; lanes.push([]); }
          lanes[i].push([a.y, b.y]);
          side = a.right;
          lane = side + 10 + i * 6;
          end = b.right + 3;
        }
        const startY = a.y + (root ? 0 : 5);
        const endY = b.y - (root ? 0 : 5);
        d = route([[side, startY], [lane, startY], [lane, endY], [end, endY]]);
      } else if (from === "tumor" && to === "regrowth") {
        const bottom = map.clientHeight - 10;
        d = route([[a.x, a.bottom], [a.x, bottom], [b.x, bottom], [b.x, b.bottom + 3]]);
      } else if (a.x === b.x) {
        d = `M ${a.x} ${a.bottom} V ${b.top - 3}`;
      } else {
        const mid = (a.right + b.left) / 2;
        const y = b.y + (from === "lobe" && to === "seizures" ? -10 : 0);
        d = `M ${a.right} ${a.y} C ${mid} ${a.y}, ${mid} ${y}, ${b.left - 3} ${y}`;
      }
      path.setAttribute("d", d);
    }
    placePanel();
  }

  list.addEventListener("effectchange", reflectSelection);
  reflectSelection();
  map.addEventListener("pointerleave", () => {
    if (!panel.contains(document.activeElement)) inspect(document.activeElement.dataset.node);
  });
  map.addEventListener("focusout", event => {
    if (!map.contains(event.relatedTarget)) inspect();
  });
  map.addEventListener("keydown", event => {
    if (event.key === "Escape" && current) {
      if (panel.contains(document.activeElement)) boxes.get(current).focus();
      inspect();
    }
  });
  document.addEventListener("pointerdown", event => {
    if (current && !event.target.closest(".cascade-node, .cascade-panel")) inspect();
  });
  draw();
  const observer = new ResizeObserver(draw);
  observer.observe(grid);
  for (const box of boxes.values()) observer.observe(box);
}

async function load() {
  try {
    const response = await fetch("data/cascade.json");
    if (!response.ok) throw new Error("Map unavailable");
    render(await response.json());
  } catch {
    grid.textContent = "The map could not load. The list above explains each effect.";
  }
}

const observer = new IntersectionObserver(entries => {
  if (entries.some(entry => entry.isIntersecting)) {
    observer.disconnect();
    load();
  }
}, {rootMargin: "600px"});
observer.observe(map);
