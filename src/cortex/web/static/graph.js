// Graf pamięci jako nocne niebo, zachowanie jak w Obsidianie: gwiazdy na canvas, układ z d3-force, dane z /api/graph.
// Encje to jasne gwiazdy z poświatą w kolorze typu, fakty to małe blade. Najechanie podświetla
// sąsiadów, przeciąganie rusza węzłem, kliknięcie pokazuje szczegóły obok.
(function () {
  "use strict";
  var box = document.getElementById("graph");
  if (!box || typeof d3 === "undefined") return;
  var canvas = box.querySelector("canvas"), g = canvas.getContext("2d");
  var info = document.getElementById("graph-info"), body = info.querySelector("[data-body]");
  var status = document.getElementById("graph-status");
  var search = document.getElementById("graph-search");
  var filters = document.getElementById("graph-filters");
  var FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif";
  var TOKENS = { person: "--t-orange", project: "--t-blue", repository: "--t-blue",
    resource: "--t-yellow", document: "--t-yellow", environment: "--t-aqua", device: "--t-aqua",
    technology: "--t-violet", tool: "--t-violet", organization: "--t-magenta",
    topic: "--t-green" };
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var all = { nodes: [], links: [] }, nodes = [], links = [], byId = {};
  var hidden = { types: {}, relations: {} };
  var truncated = false, selected = null, hover = null, dragged = null, query = "";
  var view = { x: 0, y: 0, k: 1 }, auto = true, width = 0, height = 0, frame = 0;
  var colors = {};

  function theme() {
    var css = getComputedStyle(box);
    function get(name) { return css.getPropertyValue(name).trim(); }
    colors = { ink: get("--ink"), muted: get("--muted"), line: get("--g-line"), bg: get("--g-bg"),
      hot: get("--g-hot"), bad: get("--bad"), other: get("--node-other") };
    Object.keys(TOKENS).forEach(function (t) { colors["t:" + t] = get(TOKENS[t]); });
  }
  function colorOf(n) {
    if (n.type === "fact") return n.disputed ? colors.bad : colors.other;
    return colors["t:" + n.type] || colors.other;
  }
  function plural(n, one, few, many) {
    var t = n % 10, h = n % 100;
    return n + " " + (n === 1 ? one : t > 1 && t < 5 && (h < 12 || h > 14) ? few : many);
  }

  // ------------------------------------------------------------------ siły

  var charge = d3.forceManyBody().distanceMax(700);
  var spring = d3.forceLink().id(function (n) { return n.id; });
  var force = { charge: 140, distance: 60 };
  var sim = d3.forceSimulation().alphaDecay(0.025).velocityDecay(0.35)
    .force("charge", charge).force("link", spring)
    .force("x", d3.forceX().strength(0.05)).force("y", d3.forceY().strength(0.05))
    .force("collide", d3.forceCollide(function (n) { return n.r + 5; })).stop();

  function tune() {
    charge.strength(function (n) { return n.type === "fact" ? -force.charge * 0.35 : -force.charge * 2; });
    spring.distance(function (l) {
      return l.type === "fact" ? force.distance * 0.55 : force.distance * 1.5;
    });
  }

  // Węzły zachowują położenie przy filtrowaniu, bo to wciąż te same obiekty.
  function rebuild() {
    nodes = all.nodes.filter(function (n) { return !hidden.types[n.type]; });
    var on = {};
    nodes.forEach(function (n) { on[n.id] = true; n.near = {}; n.degree = 0; });
    links = all.links.filter(function (l) {
      return on[l.a] && on[l.b] && !hidden.relations[l.type];
    });
    links.forEach(function (l) {
      l.source = l.a;
      l.target = l.b;
      byId[l.a].near[l.b] = byId[l.b].near[l.a] = true;
      byId[l.a].degree += 1;
      byId[l.b].degree += 1;
    });
    nodes.forEach(function (n) {
      n.r = n.type === "fact" ? 2.6 : Math.min(18, 4.5 + 1.9 * Math.sqrt(n.degree)) + (n.focus ? 2 : 0);
    });
    if (selected && !on[selected.id]) close();
    hover = null;
    tune();
    sim.nodes(nodes);
    spring.links(links);
    var facts = nodes.filter(function (n) { return n.type === "fact"; }).length;
    status.textContent = nodes.length
      ? plural(nodes.length - facts, "encja", "encje", "encji") + ", " +
        plural(facts, "fakt", "fakty", "faktów") + (truncated ? " (pokazano część pamięci)" : "")
      : "Brak węzłów do pokazania.";
  }
  function reheat(alpha) {
    sim.alpha(Math.max(sim.alpha(), alpha));
    if (calm) sim.tick(200);
    if (calm) sim.alpha(0);
    wake();
  }

  // ------------------------------------------------------------------ rysowanie

  var clock = 0, idle = 0;
  function wake() {
    clearTimeout(idle);
    idle = 0;
    if (!frame) frame = requestAnimationFrame(step);
  }

  function step() {
    frame = 0;
    clock = performance.now() / 1000;
    var moving = sim.alpha() > sim.alphaMin() || dragged;
    if (moving) sim.tick();
    if (auto && moving) fit(calm ? 1 : 0.12);
    var fading = fade();
    draw();
    if (moving || fading) wake();
    else if (!calm && !idle) idle = setTimeout(wake, 60); // samo migotanie: kilkanaście klatek/s
  }

  function lit(n) {
    if (hover) return n === hover || hover.near[n.id];
    if (query) return n.label.toLocaleLowerCase("pl").indexOf(query) >= 0;
    if (selected) return n === selected || selected.near[n.id];
    return true;
  }
  // Przygaszanie dochodzi do celu płynnie, jak w Obsidianie.
  function fade() {
    var busy = false;
    nodes.forEach(function (n) {
      var goal = lit(n) ? 1 : 0.2;
      if (n.glow == null || calm) n.glow = goal;
      n.glow += (goal - n.glow) * 0.22;
      if (Math.abs(goal - n.glow) > 0.01) busy = true; else n.glow = goal;
    });
    return busy;
  }

  function clip(text, max) { return text.length > max ? text.slice(0, max - 1).trimEnd() + "…" : text; }

  // ------------------------------------------------------------------ niebo

  // Poświata jest rysowana raz na kolor, a potem tylko skalowana, żeby klatka była tania.
  var sprites = {};
  function sprite(color) {
    if (sprites[color]) return sprites[color];
    var c = document.createElement("canvas"), s = c.getContext("2d"), size = 128, m = size / 2;
    c.width = c.height = size;
    var halo = s.createRadialGradient(m, m, 0, m, m, m);
    halo.addColorStop(0, color);
    halo.addColorStop(0.12, color + "b0");
    halo.addColorStop(0.3, color + "3c");
    halo.addColorStop(0.6, color + "10");
    halo.addColorStop(1, color + "00");
    s.fillStyle = halo;
    s.fillRect(0, 0, size, size);
    var core = s.createRadialGradient(m, m, 0, m, m, m * 0.14);
    core.addColorStop(0, "#ffffff");
    core.addColorStop(0.45, "#ffffffe0");
    core.addColorStop(1, "#ffffff00");
    s.fillStyle = core;
    s.fillRect(0, 0, size, size);
    return (sprites[color] = c);
  }

  function star(n) {
    var fact = n.type === "fact", color = colorOf(n);
    var twinkle = calm ? 1 : 1 + (fact ? 0.3 : 0.1) * Math.sin(clock * (0.7 + n.seed * 1.6) + n.seed * 40);
    var size = n.r * (fact ? 3.6 : 5.2) * (n === hover ? 1.25 : 1) * (0.9 + 0.1 * twinkle);
    g.globalAlpha = Math.min(1, n.glow * (fact ? 0.7 : 0.95) * twinkle);
    g.drawImage(sprite(color), n.x - size, n.y - size, 2 * size, 2 * size);
    if (fact || (n.r < 6.5 && n !== hover && n !== selected)) return;
    // Promienie tylko przy najjaśniejszych gwiazdach.
    var ray = size * (0.85 + 0.12 * twinkle), w = Math.max(0.5, n.r * 0.13);
    g.globalAlpha = 0.75 * n.glow * twinkle;
    g.fillStyle = color;
    [[ray, w], [w, ray]].forEach(function (a) {
      g.beginPath();
      g.moveTo(n.x - a[0], n.y);
      g.quadraticCurveTo(n.x, n.y, n.x, n.y - a[1]);
      g.quadraticCurveTo(n.x, n.y, n.x + a[0], n.y);
      g.quadraticCurveTo(n.x, n.y, n.x, n.y + a[1]);
      g.quadraticCurveTo(n.x, n.y, n.x - a[0], n.y);
      g.fill();
    });
  }

  // Tło: drobne, nieklikalne gwiazdy, które przesuwają się wolniej niż graf (głębia).
  var dust = [];
  function scatter() {
    var seed = 7;
    function rnd() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
    dust = [];
    for (var i = Math.round(width * height / 2600); i > 0; i--) {
      var far = rnd();
      dust.push({ x: rnd() * width, y: rnd() * height, depth: 0.02 + far * 0.07,
        size: 0.5 + far * far * 0.9, light: 0.12 + rnd() * 0.38, seed: rnd(), warm: rnd() > 0.85 });
    }
  }
  function sky() {
    dust.forEach(function (d) {
      var x = (d.x + view.x * d.depth) % width, y = (d.y + view.y * d.depth) % height;
      var shine = calm || d.seed < 0.7 ? 1 : 0.65 + 0.35 * Math.sin(clock * (0.5 + d.seed) + d.seed * 60);
      g.globalAlpha = d.light * shine;
      g.fillStyle = d.warm ? "#ffe3c2" : "#d5deff";
      g.beginPath();
      g.arc(x < 0 ? x + width : x, y < 0 ? y + height : y, d.size, 0, 2 * Math.PI);
      g.fill();
    });
  }

  function draw() {
    var ratio = window.devicePixelRatio || 1, k = view.k, active = hover || selected;
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.clearRect(0, 0, width, height);
    sky();
    g.translate(view.x, view.y);
    g.scale(k, k);

    // Linie gwiazdozbiorów: cienkie, bledsze od gwiazd.
    links.forEach(function (l) {
      var on = active && (l.source === active || l.target === active);
      g.globalAlpha = on ? 0.95 : Math.min(l.source.glow, l.target.glow) * (l.type === "fact" ? 0.2 : 0.38);
      g.strokeStyle = on ? colors.hot : colors.line;
      g.lineWidth = (on ? 1.3 : l.type === "fact" ? 0.7 : 0.9) / Math.sqrt(k);
      g.beginPath();
      // Linia kończy się tuż przy gwieździe, żeby nie przecinać jej jasnego środka.
      var dx = l.target.x - l.source.x, dy = l.target.y - l.source.y, d = Math.hypot(dx, dy) || 1;
      if (d < l.source.r + l.target.r) return;
      g.moveTo(l.source.x + dx / d * l.source.r, l.source.y + dy / d * l.source.r);
      g.lineTo(l.target.x - dx / d * l.target.r, l.target.y - dy / d * l.target.r);
      g.stroke();
      if (l.type !== "fact" && (on || k > 1.1)) arrow(l, on);
    });

    g.globalCompositeOperation = "lighter";
    nodes.forEach(star);
    g.globalCompositeOperation = "source-over";
    nodes.forEach(function (n) {
      if (n !== selected && !n.focus) return;
      g.globalAlpha = 0.8;
      g.strokeStyle = n === selected ? colors.hot : colors.ink;
      g.lineWidth = 1.2 / k;
      g.beginPath();
      g.arc(n.x, n.y, n.r + 6 / k, 0, 2 * Math.PI);
      g.stroke();
    });
    drawText(active);
    g.globalAlpha = 1;
  }

  function arrow(l, on) {
    var dx = l.target.x - l.source.x, dy = l.target.y - l.source.y, d = Math.hypot(dx, dy);
    if (d < l.target.r + 8) return;
    var ux = dx / d, uy = dy / d, s = 5 / Math.sqrt(view.k);
    var x = l.target.x - ux * (l.target.r + 2), y = l.target.y - uy * (l.target.r + 2);
    g.fillStyle = on ? colors.hot : colors.line;
    g.beginPath();
    g.moveTo(x, y);
    g.lineTo(x - ux * s - uy * s * 0.55, y - uy * s + ux * s * 0.55);
    g.lineTo(x - ux * s + uy * s * 0.55, y - uy * s - ux * s * 0.55);
    g.fill();
  }

  // Podpisy mają stały rozmiar na ekranie i nie nachodzą na siebie: ważniejszy wygrywa.
  function drawText(active) {
    var ratio = window.devicePixelRatio || 1, k = view.k, taken = [];
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.lineJoin = "round";
    function put(text, x, y, size, weight, color, alpha, must) {
      if (x < -150 || y < -20 || x > width + 150 || y > height + 20) return;
      g.font = weight + " " + size + "px " + FONT;
      var w = g.measureText(text).width / 2 + 4, h = size / 2 + 2;
      if (!must && taken.some(function (t) {
        return Math.abs(t.x - x) < t.w + w && Math.abs(t.y - y) < t.h + h;
      })) return;
      taken.push({ x: x, y: y, w: w, h: h });
      g.globalAlpha = alpha;
      g.strokeStyle = colors.bg;
      g.lineWidth = 4;
      g.strokeText(text, x, y);
      g.fillStyle = color;
      g.fillText(text, x, y);
    }
    function rank(n) {
      return (n === hover ? 1e6 : 0) + (n === selected ? 1e5 : 0) +
        (active && active.near[n.id] ? 1e4 : 0) + (n.type === "fact" ? 0 : 1000) + n.degree;
    }
    nodes.slice().sort(function (a, b) { return rank(b) - rank(a); }).forEach(function (n) {
      var fact = n.type === "fact", main = n === hover || n === selected;
      var near = active && active.near[n.id];
      var zoomed = fact ? (k - 1.7) / 0.5 : (k - 0.55) / 0.3 + n.degree / 14;
      var match = query && lit(n);
      var alpha = main || near || match ? 1 : Math.max(0, Math.min(1, zoomed));
      if (alpha * n.glow < 0.05) return;
      var size = fact ? 11.5 : Math.max(12, Math.min(16, 11 + n.r * 0.25));
      put(clip(n.label, main ? 90 : fact ? 42 : 32), n.x * k + view.x,
        (n.y + n.r) * k + view.y + size * 0.5 + 5, size, main || n.focus ? 600 : 400,
        fact && !main ? colors.muted : colors.ink, alpha * n.glow, main);
    });
    if (active) links.forEach(function (l) {
      if (!l.label || (l.source !== active && l.target !== active)) return;
      put(l.label, (l.source.x + l.target.x) / 2 * k + view.x,
        (l.source.y + l.target.y) / 2 * k + view.y, 11, 400, colors.hot, 1, false);
    });
  }

  // ------------------------------------------------------------------ widok

  function resize() {
    var ratio = window.devicePixelRatio || 1;
    width = box.clientWidth;
    height = box.clientHeight;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    scatter();
    if (auto && nodes.length) fit(1);
    wake();
  }
  function fit(ease) {
    if (!nodes.length) return;
    var x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    nodes.forEach(function (n) {
      x0 = Math.min(x0, n.x); x1 = Math.max(x1, n.x);
      y0 = Math.min(y0, n.y); y1 = Math.max(y1, n.y);
    });
    // Na szerokim ekranie kadr omija filtry i otwarty panel szczegółów.
    var left = width > 900 ? 270 : 0, w = width - left - (width > 900 && !info.hidden ? 370 : 0);
    var k = Math.min((w - 140) / Math.max(x1 - x0, 1), (height - 130) / Math.max(y1 - y0, 1), 1.6);
    k = Math.max(k, 0.12);
    var goal = { k: k, x: left + w / 2 - k * (x0 + x1) / 2, y: height / 2 - k * (y0 + y1) / 2 };
    ["x", "y", "k"].forEach(function (p) { view[p] += (goal[p] - view[p]) * ease; });
  }
  function zoom(factor, cx, cy) {
    var k = Math.max(0.1, Math.min(6, view.k * factor)), f = k / view.k;
    auto = false;
    view = { k: k, x: cx - (cx - view.x) * f, y: cy - (cy - view.y) * f };
    wake();
  }
  function center(n) {
    auto = false;
    view.k = Math.max(view.k, 1.3);
    view.x = width / 2 - n.x * view.k;
    view.y = height / 2 - n.y * view.k;
    wake();
  }

  // ------------------------------------------------------------------ szczegóły

  function close() {
    selected = null;
    info.hidden = true;
    wake();
  }
  function select(n) {
    selected = n;
    wake();
    fetch((n.type === "fact" ? "/fact/" : "/entity/") + encodeURIComponent(n.id) + "/peek",
      { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok || r.redirected) throw new Error("HTTP " + r.status);
        return r.text();
      })
      .then(function (html) {
        if (selected !== n) return;
        body.innerHTML = html; // fragment z szablonu Jinja, treść jest już zabezpieczona
        info.hidden = false;
        info.scrollTop = 0;
      })
      .catch(function () {
        if (selected !== n) return;
        body.textContent = "Nie udało się wczytać szczegółów. Odśwież stronę.";
        info.hidden = false;
      });
  }
  info.addEventListener("click", function (e) {
    if (e.target.closest(".close")) { close(); return; }
    var a = e.target.closest("a[data-node]"), n = a && byId[a.dataset.node];
    if (!n || nodes.indexOf(n) < 0 || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    select(n);
    center(n);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });

  // ------------------------------------------------------------------ mysz i dotyk

  function local(e) {
    var r = canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function hit(p) {
    var x = (p.x - view.x) / view.k, y = (p.y - view.y) / view.k, best = null, dist = Infinity;
    nodes.forEach(function (n) {
      var d = Math.hypot(n.x - x, n.y - y) - n.r;
      if (d < 6 / view.k && d < dist) { best = n; dist = d; }
    });
    return best;
  }
  function setHover(n) {
    if (n === hover) return;
    hover = n;
    canvas.classList.toggle("hot", !!n);
    wake();
  }
  var press = null;
  canvas.addEventListener("pointerdown", function (e) {
    if (e.button || press) return;
    var p = local(e);
    press = { id: e.pointerId, x: p.x, y: p.y, vx: view.x, vy: view.y, node: hit(p), moved: false };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", function (e) {
    var p = local(e);
    if (!press) { if (e.pointerType !== "touch") setHover(hit(p)); return; }
    if (e.pointerId !== press.id) return;
    if (!press.moved && Math.hypot(p.x - press.x, p.y - press.y) < 4) return;
    press.moved = true;
    auto = false;
    canvas.classList.add("dragging");
    if (press.node) {
      dragged = press.node;
      hover = dragged;
      dragged.fx = (p.x - view.x) / view.k;
      dragged.fy = (p.y - view.y) / view.k;
      sim.alphaTarget(0.25);
      sim.alpha(Math.max(sim.alpha(), 0.25));
    } else {
      view.x = press.vx + p.x - press.x;
      view.y = press.vy + p.y - press.y;
    }
    wake();
  });
  function release(e) {
    if (!press || e.pointerId !== press.id) return;
    var done = press;
    press = null;
    canvas.classList.remove("dragging");
    if (dragged) {
      dragged.fx = dragged.fy = null;
      dragged = null;
      sim.alphaTarget(0);
      if (e.pointerType === "touch") hover = null;
    } else if (!done.moved && e.type === "pointerup") {
      if (done.node) select(done.node); else close();
    }
    wake();
  }
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("pointerleave", function () { if (!press) setHover(null); });
  canvas.addEventListener("dblclick", function (e) {
    var n = hit(local(e));
    if (n && n.type !== "fact") window.location.href = "/graph?focus=" + encodeURIComponent(n.id) + "&depth=2";
  });
  canvas.addEventListener("wheel", function (e) {
    e.preventDefault();
    var p = local(e), unit = e.deltaMode === 1 ? 20 : 1;
    zoom(Math.exp(-Math.max(-80, Math.min(80, e.deltaY * unit)) * (e.ctrlKey ? 0.01 : 0.0025)), p.x, p.y);
  }, { passive: false });
  box.querySelector(".graph-zoom").addEventListener("click", function (e) {
    var how = e.target.dataset.zoom;
    if (how === "fit") { auto = true; fit(1); wake(); }
    else if (how) zoom(how === "in" ? 1.35 : 0.74, width / 2, height / 2);
  });

  // ------------------------------------------------------------------ szukanie i filtry

  search.addEventListener("input", function () {
    query = search.value.trim().toLocaleLowerCase("pl");
    wake();
  });
  search.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || !query) return;
    var found = nodes.filter(function (n) { return n.label.toLocaleLowerCase("pl").indexOf(query) >= 0; });
    found.sort(function (a, b) {
      return (a.type === "fact") - (b.type === "fact") || a.label.length - b.label.length;
    });
    if (found[0]) { select(found[0]); center(found[0]); }
  });

  function row(target, group, key, text, count, dot) {
    var label = document.createElement("label"), input = document.createElement("input");
    label.className = "check";
    input.type = "checkbox";
    input.checked = true;
    input.addEventListener("change", function () {
      hidden[group][key] = !input.checked;
      rebuild();
      reheat(0.4);
    });
    label.appendChild(input);
    if (dot) {
      var mark = document.createElement("span");
      mark.className = "dot";
      mark.style.background = "var(" + (TOKENS[key] || "--node-other") + ")";
      label.appendChild(mark);
    }
    label.appendChild(document.createTextNode(text));
    var n = document.createElement("span");
    n.className = "n";
    n.textContent = count;
    label.appendChild(n);
    target.appendChild(label);
  }
  function listFilters() {
    [["types", all.nodes, "type_label"], ["relations", all.links, "label"]].forEach(function (spec) {
      var seen = {};
      spec[1].forEach(function (x) {
        if (spec[0] === "relations" && x.type === "fact") return;
        var s = seen[x.type] = seen[x.type] || { text: x.type === "fact" ? "fakty" : x[spec[2]], n: 0 };
        s.n += 1;
      });
      var target = filters.querySelector("[data-" + spec[0] + "]");
      Object.keys(seen).sort(function (a, b) { return seen[b].n - seen[a].n; }).forEach(function (key) {
        row(target, spec[0], key, seen[key].text, seen[key].n, spec[0] === "types");
      });
      if (!target.children.length) target.textContent = "brak";
    });
  }
  filters.addEventListener("input", function (e) {
    var name = e.target.dataset.force;
    if (!name) return;
    force[name] = Number(e.target.value);
    tune();
    reheat(0.4);
  });
  if (window.innerWidth <= 700) filters.open = false;

  // ------------------------------------------------------------------ start

  theme();
  new ResizeObserver(resize).observe(box);
  fetch(box.dataset.src, { credentials: "same-origin", headers: { "Accept": "application/json" } })
    .then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function (data) {
      truncated = data.truncated;
      all.nodes = data.nodes;
      all.nodes.forEach(function (n, i) { byId[n.id] = n; n.seed = (i * 0.618034) % 1; });
      all.links = data.edges.filter(function (e) { return e.source !== e.target; }).map(function (e) {
        return { a: e.source, b: e.target, type: e.type, label: e.label };
      });
      listFilters();
      rebuild();
      sim.tick(calm ? 400 : 40); // zaczynamy od wstępnie rozplątanego układu
      sim.alpha(calm ? 0 : 0.6);
      fit(1);
      wake();
    })
    .catch(function (err) { status.textContent = "Nie udało się wczytać grafu: " + err.message; });
})();
