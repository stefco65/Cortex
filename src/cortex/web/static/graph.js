// Graf encji jako mapa: encja w środku, po lewej to, co na nią wskazuje, po prawej to,
// na co wskazuje ona. Karty to HTML, linie to SVG; dane z /api/graph. Bez bibliotek.
//
// Układ jest liczony, nie losowany: każdy krok od środka to osobna kolumna, a linie biegną
// wyłącznie w przerwach między kolumnami, więc nigdy nie przechodzą pod kartą ani podpisem.
(function () {
  "use strict";
  var box = document.getElementById("graph");
  if (!box) return;
  var stage = box.querySelector(".graph-stage");
  var info = document.getElementById("graph-info");
  var status = document.getElementById("graph-status");

  var W = 180, H = 62, ROW = 18, GAP = 118, FLAT = 84, LIMIT = 8;
  var KNOWN = ["person", "project", "repository", "resource", "environment", "device", "tool",
    "technology", "organization", "document", "topic"];
  var SVG = "http://www.w3.org/2000/svg";

  var nodes = {}, links = [], focusId = null, selected = null, truncated = false;
  var expanded = {};
  var bounds = null;
  var view = { x: 0, y: 0, k: 1 };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function svg(tag, attrs) {
    var e = document.createElementNS(SVG, tag);
    Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    return e;
  }
  function icon(name, cls) {
    var s = svg("svg", { "class": cls || "icon", "aria-hidden": "true" });
    s.appendChild(svg("use", { href: "/static/icons.svg#" + name }));
    return s;
  }
  function plural(n, one, few, many) {
    var t = n % 10, h = n % 100;
    return n + " " + (n === 1 ? one : t > 1 && t < 5 && (h < 12 || h > 14) ? few : many);
  }
  function other(link, id) { return link.a === id ? link.b : link.a; }

  // ------------------------------------------------------------------ dane

  // Kilka relacji między tą samą parą to jedna linia ze wspólnym podpisem.
  function load(data) {
    focusId = data.focus;
    truncated = data.truncated;
    data.nodes.forEach(function (n) { nodes[n.data.id] = Object.assign({ links: [] }, n.data); });
    var pairs = {};
    data.edges.forEach(function (e) {
      var d = e.data;
      if (d.source === d.target) return;
      var key = [d.source, d.target].sort().join("|");
      var link = pairs[key];
      if (!link) {
        link = pairs[key] = { a: d.source, b: d.target, labels: [], toA: false, toB: false };
        links.push(link);
        nodes[d.source].links.push(link);
        nodes[d.target].links.push(link);
      }
      if (link.labels.indexOf(d.label) < 0) link.labels.push(d.label);
      if (d.target === link.b) link.toB = true; else link.toA = true;
    });
  }

  // ------------------------------------------------------------------ układ

  function byTypeAndName(x, y) {
    return nodes[x].type_label.localeCompare(nodes[y].type_label, "pl") ||
      nodes[x].label.localeCompare(nodes[y].label, "pl", { numeric: true });
  }

  // Drzewo najkrótszych ścieżek od środka; strona wynika z kierunku pierwszej relacji.
  function buildTree() {
    var tree = {}, queue = [focusId];
    tree[focusId] = { id: focusId, side: 0, col: 0, children: [], link: null };
    while (queue.length) {
      var id = queue.shift(), t = tree[id];
      var next = nodes[id].links.filter(function (l) { return !tree[other(l, id)]; });
      next.sort(function (l, m) { return byTypeAndName(other(l, id), other(m, id)); });
      next.forEach(function (l) {
        var kid = other(l, id);
        var points = l.b === kid ? l.toB : l.toA;
        var side = t.side || (points ? 1 : -1);
        tree[kid] = { id: kid, side: side, col: t.col + side, children: [], link: l, parent: id };
        t.children.push(tree[kid]);
        queue.push(kid);
      });
    }
    return tree;
  }

  function size(t) {
    return t.children.reduce(function (sum, c) { return sum + size(c); }, 1);
  }

  function layout(tree) {
    var placed = [];
    function place(t, kids, top) {
      var all = kids, hidden = 0;
      if (all.length > LIMIT + 1 && !expanded[t.id]) {
        hidden = all.slice(LIMIT).reduce(function (sum, c) { return sum + size(c); }, 0);
        kids = all.slice(0, LIMIT);
      }
      var y = top, centers = [];
      kids.forEach(function (c) {
        y = place(c, c.children, y);
        centers.push(c.y);
      });
      if (hidden) {
        var side = all[0].side;
        var more = { more: t.id, count: hidden, side: side, col: t.col + side, y: y + H / 2,
          parent: t.id };
        placed.push(more);
        centers.push(more.y);
        y += H + ROW;
      }
      if (t.side) {
        t.y = centers.length ? (centers[0] + centers[centers.length - 1]) / 2 : top + H / 2;
        placed.push(t);
      }
      return Math.max(y, top + H + ROW);
    }
    var root = tree[focusId];
    [-1, 1].forEach(function (side) {
      var kids = root.children.filter(function (c) { return c.side === side; });
      if (!kids.length) return;
      var from = placed.length;
      place(root, kids, 0);
      var tops = kids.slice(0, expanded[focusId] || kids.length <= LIMIT + 1 ? kids.length : LIMIT);
      var mid = (tops[0].y + tops[tops.length - 1].y) / 2;
      placed.slice(from).forEach(function (t) { t.y -= mid; });
    });
    root.y = 0;
    placed.push(root);
    placed.forEach(function (t) { t.x = t.col * (W + GAP); });
    return placed;
  }

  // ------------------------------------------------------------------ rysowanie

  function treePath(from, to) {
    var s = to.side;
    var x0 = from.x + s * W / 2, x1 = to.x - s * W / 2, bend = x1 - s * FLAT;
    var mid = (x0 + bend) / 2;
    return "M" + x0 + " " + from.y + "C" + mid + " " + from.y + " " + mid + " " + to.y + " " +
      bend + " " + to.y + "L" + x1 + " " + to.y;
  }

  // Linie poza drzewem: łuk w sąsiedniej przerwie, łącznik między kolumnami albo obejście dołem.
  function crossPath(p, q, lane) {
    var s = p.side;
    if (p.side === q.side && p.col === q.col) {
      var x = p.x + s * W / 2, out = x + s * Math.min(46, 20 + Math.abs(p.y - q.y) / 5);
      return { d: "M" + x + " " + p.y + "C" + out + " " + p.y + " " + out + " " + q.y + " " + x +
        " " + q.y, reach: out + s * 24, x: x + s * 26, y: (p.y + q.y) / 2 };
    }
    if (p.side === q.side) {
      var near = Math.abs(p.col) < Math.abs(q.col) ? p : q, far = near === p ? q : p;
      var a = near.x + s * W / 2, b = far.x - s * W / 2, m = (a + b) / 2;
      var c = near === p ? [a, p.y, b, q.y] : [b, p.y, a, q.y];
      return { d: "M" + c[0] + " " + c[1] + "C" + m + " " + c[1] + " " + m + " " + c[3] + " " +
        c[2] + " " + c[3], x: m, y: (p.y + q.y) / 2 };
    }
    var bottom = bounds.bottom + 26 + lane * 12, r = 10;
    var px = p.x - p.side * (W / 2), qx = q.x - q.side * (W / 2);
    var pg = px - p.side * (16 + lane * 5), qg = qx - q.side * (16 + lane * 5);
    var dir = qg > pg ? 1 : -1;
    return { d: "M" + px + " " + p.y + "L" + (pg + p.side * r) + " " + p.y +
      "Q" + pg + " " + p.y + " " + pg + " " + (p.y + r) + "L" + pg + " " + (bottom - r) +
      "Q" + pg + " " + bottom + " " + (pg + dir * r) + " " + bottom +
      "L" + (qg - dir * r) + " " + bottom + "Q" + qg + " " + bottom + " " + qg + " " + (bottom - r) +
      "L" + qg + " " + (q.y + r) + "Q" + qg + " " + q.y + " " + (qg + q.side * r) + " " + q.y +
      "L" + qx + " " + q.y, x: (pg + qg) / 2, y: bottom };
  }

  function drawLink(layer, link, d, fromId, cls) {
    var path = svg("path", { d: d, "class": "link " + cls });
    var toEnd = link.b === fromId ? link.toA : link.toB;
    var toStart = link.b === fromId ? link.toB : link.toA;
    if (toEnd) path.setAttribute("marker-end", "url(#arrow)");
    if (toStart) path.setAttribute("marker-start", "url(#arrow)");
    path.dataset.a = link.a;
    path.dataset.b = link.b;
    layer.appendChild(path);
  }

  function drawLabel(link, x, y, cls) {
    var text = link.labels[0] + (link.labels.length > 1 ? " +" + (link.labels.length - 1) : "");
    var tag = el("span", "link-label " + cls, text);
    tag.title = link.labels.join(", ");
    tag.style.left = x + "px";
    tag.style.top = y + "px";
    tag.dataset.a = link.a;
    tag.dataset.b = link.b;
    stage.appendChild(tag);
  }

  function card(t) {
    var n = nodes[t.id];
    var type = KNOWN.indexOf(n.type) < 0 ? "other" : n.type;
    var b = el("button", "node" + (t.id === focusId ? " focus" : ""));
    b.type = "button";
    b.dataset.id = t.id;
    b.title = n.label;
    var chip = el("span", "ticon t-" + type);
    chip.appendChild(icon(type));
    var text = el("span", "node-text");
    text.appendChild(el("span", "node-name", n.label));
    text.appendChild(el("span", "node-meta", n.facts ? n.facts + " · " + n.type_label : n.type_label));
    b.appendChild(chip);
    b.appendChild(text);
    if (n.sensitivity === "sensitive" || n.sensitivity === "restricted") {
      b.appendChild(icon("lock", "icon node-lock"));
      b.title += n.sensitivity === "restricted" ? " (zastrzeżone)" : " (wrażliwe)";
    }
    return b;
  }

  function draw() {
    var tree = buildTree(), placed = layout(tree), at = {};
    bounds = { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity };
    placed.forEach(function (t) {
      if (t.id) at[t.id] = t;
      bounds.left = Math.min(bounds.left, t.x - W / 2);
      bounds.right = Math.max(bounds.right, t.x + W / 2);
      bounds.top = Math.min(bounds.top, t.y - H / 2);
      bounds.bottom = Math.max(bounds.bottom, t.y + H / 2);
    });

    stage.textContent = "";
    var layer = svg("svg", { "class": "links", "aria-hidden": "true", width: 1, height: 1 });
    var defs = svg("defs", {});
    var arrow = svg("marker", { id: "arrow", viewBox: "0 0 8 8", refX: 7, refY: 4,
      markerWidth: 8, markerHeight: 8, markerUnits: "userSpaceOnUse",
      orient: "auto-start-reverse" });
    arrow.appendChild(svg("path", { d: "M1 1 7 4 1 7", "class": "arrow" }));
    defs.appendChild(arrow);
    layer.appendChild(defs);
    stage.appendChild(layer);

    var used = [], lanes = 0, reach = { left: bounds.left, right: bounds.right };
    placed.forEach(function (t) {
      if (t.more) {
        layer.appendChild(svg("path", { d: treePath(at[t.parent], t), "class": "link" }));
        return;
      }
      if (!t.link) return;
      used.push(t.link);
      drawLink(layer, t.link, treePath(at[t.parent], t), t.parent, "");
      drawLabel(t.link, t.x - t.side * (W / 2 + FLAT / 2), t.y, "");
    });
    links.forEach(function (l) {
      var p = at[l.a], q = at[l.b];
      if (!p || !q || used.indexOf(l) >= 0) return;
      var c = crossPath(p, q, lanes);
      if (p.side !== q.side) lanes += 1;
      if (c.reach) { // łuk za skrajną kolumną też ma się zmieścić w kadrze
        reach.left = Math.min(reach.left, c.reach);
        reach.right = Math.max(reach.right, c.reach);
      }
      drawLink(layer, l, c.d, l.a, "cross");
      drawLabel(l, c.x, c.y, "cross");
    });
    bounds.left = reach.left;
    bounds.right = reach.right;
    if (lanes) bounds.bottom += 26 + lanes * 12;

    placed.sort(function (p, q) { return p.x - q.x || p.y - q.y; });
    placed.forEach(function (t) {
      var b;
      if (t.more) {
        b = el("button", "node more", "Pokaż jeszcze " + t.count);
        b.type = "button";
        b.dataset.more = t.more;
      } else {
        b = card(t);
      }
      b.style.left = t.x - W / 2 + "px";
      b.style.top = t.y - H / 2 + "px";
      stage.appendChild(b);
    });

    var shown = Object.keys(at).length, total = Object.keys(nodes).length;
    status.textContent = plural(total, "encja", "encje", "encji") + ", " +
      plural(links.length, "powiązanie", "powiązania", "powiązań") +
      (shown < total ? " · widać " + shown : "") +
      (truncated ? " · graf jest większy, zmniejsz zasięg" : "");
    mark();
  }

  // ------------------------------------------------------------------ wybór

  function mark() {
    var near = {};
    near[selected] = true;
    nodes[selected].links.forEach(function (l) { near[other(l, selected)] = true; });
    var dim = selected !== focusId;
    stage.querySelectorAll(".node[data-id]").forEach(function (b) {
      var on = b.dataset.id === selected;
      b.classList.toggle("on", on);
      b.classList.toggle("dim", dim && !near[b.dataset.id]);
      b.setAttribute("aria-pressed", String(on));
    });
    stage.querySelectorAll("[data-a]").forEach(function (e) {
      var on = e.dataset.a === selected || e.dataset.b === selected;
      e.classList.toggle("on", on);
      e.classList.toggle("dim", dim && !on);
    });
  }

  function refocusUrl(id) {
    var q = new URLSearchParams(window.location.search);
    q.set("focus", id);
    return "/graph?" + q.toString();
  }

  function select(id) {
    if (id === selected) return;
    selected = id;
    mark();
    fetch("/entity/" + encodeURIComponent(id) + "/peek", { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok || r.redirected) throw new Error("HTTP " + r.status);
        return r.text();
      })
      .then(function (html) {
        if (selected !== id) return;
        info.innerHTML = html; // fragment z szablonu Jinja, treść jest już zabezpieczona
        info.scrollTop = 0;
        keepFilters();
      })
      .catch(function () {
        if (selected === id) info.textContent = "Nie udało się wczytać faktów. Odśwież stronę.";
      });
  }

  // „Ustaw w środku” ma zachować wybrany zasięg i filtr relacji.
  function keepFilters() {
    var a = info.querySelector("a[data-refocus]");
    if (!a) return;
    if (selected === focusId) a.remove(); else a.href = refocusUrl(selected);
  }

  // ------------------------------------------------------------------ przesuwanie i skala

  function apply() {
    stage.style.transform = "translate(" + view.x + "px," + view.y + "px) scale(" + view.k + ")";
  }
  function fit() {
    var w = box.clientWidth, h = box.clientHeight;
    var bw = bounds.right - bounds.left, bh = bounds.bottom - bounds.top;
    var k = Math.min((w - 40) / bw, (h - 112) / bh, 1.15);
    if (k < 0.55) { // za duży na jeden ekran: czytelnie, od środka
      view = { k: 0.8, x: w / 2, y: h / 2 };
    } else {
      view = { k: k, x: w / 2 - k * (bounds.left + bounds.right) / 2,
        y: h / 2 - k * (bounds.top + bounds.bottom) / 2 };
    }
    apply();
  }
  function zoom(factor, cx, cy) {
    var k = Math.max(0.2, Math.min(2, view.k * factor)), f = k / view.k;
    view = { k: k, x: cx - (cx - view.x) * f, y: cy - (cy - view.y) * f };
    apply();
  }

  box.addEventListener("click", function (e) {
    var z = e.target.closest("[data-zoom]");
    if (z && bounds) {
      if (z.dataset.zoom === "fit") fit();
      else zoom(z.dataset.zoom === "in" ? 1.25 : 0.8, box.clientWidth / 2, box.clientHeight / 2);
      return;
    }
    var b = e.target.closest(".node");
    if (!b) return;
    if (b.dataset.more) { expanded[b.dataset.more] = true; draw(); return; }
    select(b.dataset.id);
  });
  box.addEventListener("dblclick", function (e) {
    var b = e.target.closest(".node[data-id]");
    if (b && b.dataset.id !== focusId) window.location.href = refocusUrl(b.dataset.id);
  });
  box.addEventListener("wheel", function (e) {
    e.preventDefault();
    var r = box.getBoundingClientRect();
    if (e.ctrlKey || e.metaKey) {
      zoom(Math.exp(-e.deltaY * 0.01), e.clientX - r.left, e.clientY - r.top);
    } else {
      view.x -= e.deltaX;
      view.y -= e.deltaY;
      apply();
    }
  }, { passive: false });

  var drag = null;
  box.addEventListener("pointerdown", function (e) {
    if (e.button || e.target.closest("button")) return;
    drag = { x: e.clientX - view.x, y: e.clientY - view.y };
    box.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
  });
  box.addEventListener("pointermove", function (e) {
    if (!drag) return;
    view.x = e.clientX - drag.x;
    view.y = e.clientY - drag.y;
    apply();
  });
  ["pointerup", "pointercancel"].forEach(function (name) {
    box.addEventListener(name, function () { drag = null; box.classList.remove("dragging"); });
  });
  // Przejście klawiszem Tab do karty poza kadrem przewija pole; zamień to na przesunięcie widoku.
  box.addEventListener("scroll", function () {
    if (!box.scrollLeft && !box.scrollTop) return;
    view.x -= box.scrollLeft;
    view.y -= box.scrollTop;
    box.scrollLeft = box.scrollTop = 0;
    apply();
  });
  window.addEventListener("resize", function () { if (bounds) fit(); });

  fetch(box.dataset.src, { credentials: "same-origin", headers: { "Accept": "application/json" } })
    .then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function (data) {
      load(data);
      selected = focusId;
      draw();
      fit();
      keepFilters();
    })
    .catch(function (err) { status.textContent = "Nie udało się wczytać grafu: " + err.message; });
})();
