// Eksplorator grafu: Cytoscape.js, dane z /api/graph (bez skryptów inline, zgodnie z CSP).
(function () {
  "use strict";
  var box = document.getElementById("graph");
  if (!box || typeof cytoscape === "undefined") return;
  var info = document.getElementById("graph-info");
  var status = document.getElementById("graph-status");
  var depth = box.dataset.depth || "1";
  var palette = ["#3355cc", "#1e7a3c", "#b26b00", "#8e3fb5", "#0f7f8a", "#b3261e", "#5a6b2a", "#9c4a6d", "#44546a"];
  var colors = {};
  function colorOf(type) {
    if (!(type in colors)) colors[type] = palette[Object.keys(colors).length % palette.length];
    return colors[type];
  }
  function esc(text) {
    var div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }
  function graphUrl(id) {
    return "/graph?focus=" + encodeURIComponent(id) + "&depth=" + encodeURIComponent(depth);
  }
  var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  var ink = dark ? "#ececef" : "#1d1d1f";
  var line = dark ? "#55555c" : "#b9b9b4";

  fetch(box.dataset.src, { credentials: "same-origin", headers: { "Accept": "application/json" } })
    .then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function (data) {
      data.nodes.forEach(function (n) { n.data.color = colorOf(n.data.type); });
      var cy = cytoscape({
        container: box,
        elements: data.nodes.concat(data.edges),
        style: [
          { selector: "node", style: {
            "background-color": "data(color)", "label": "data(label)", "color": ink,
            "font-size": 11, "text-valign": "bottom", "text-margin-y": 4,
            "width": 18, "height": 18, "text-wrap": "ellipsis", "text-max-width": 140 } },
          { selector: "node[?focus]", style: { "width": 30, "height": 30, "font-weight": "bold", "font-size": 13,
            "border-width": 3, "border-color": ink } },
          { selector: "node[sensitivity = 'restricted'], node[sensitivity = 'sensitive']",
            style: { "shape": "diamond" } },
          { selector: "edge", style: {
            "width": 1.5, "line-color": line, "target-arrow-color": line, "target-arrow-shape": "triangle",
            "curve-style": "bezier", "label": "data(label)", "font-size": 9, "color": dark ? "#9a9aa2" : "#6b6b70",
            "text-rotation": "autorotate", "text-background-color": dark ? "#1e1e21" : "#fff",
            "text-background-opacity": 0.8, "text-background-padding": 1 } },
          { selector: ":selected", style: { "border-width": 3, "border-color": "#ffb300", "line-color": "#ffb300",
            "target-arrow-color": "#ffb300" } }
        ],
        layout: { name: data.nodes.length > 60 ? "cose" : "concentric", animate: false,
          concentric: function (n) { return 10 - n.data("depth"); }, levelWidth: function () { return 1; },
          minNodeSpacing: 40, nodeRepulsion: function () { return 9000; }, idealEdgeLength: function () { return 90; } }
      });
      cy.on("tap", "node", function (evt) {
        var d = evt.target.data();
        info.innerHTML = "<h2>" + esc(d.label) + "</h2>" +
          '<p><span class="badge">' + esc(d.type) + '</span> <span class="muted">' + esc(d.scope) +
          " · " + esc(d.depth) + " krok(i) od środka</span></p>" +
          (d.summary ? "<p>" + esc(d.summary) + "</p>" : "") +
          '<p><a href="/entity/' + encodeURIComponent(d.id) + '">Szczegóły encji →</a><br>' +
          '<a href="' + graphUrl(d.id) + '">Skup graf na tej encji →</a></p>';
      });
      cy.on("dbltap", "node", function (evt) { window.location.href = graphUrl(evt.target.id()); });
      var legend = Object.keys(colors).map(function (t) {
        return '<span class="badge" style="background:' + colors[t] + ';color:#fff">' + esc(t) + "</span>";
      }).join(" ");
      status.innerHTML = esc(data.nodes.length + " encji, " + data.edges.length + " relacji" +
        (data.truncated ? " (przycięto)" : "")) + " · " + legend;
    })
    .catch(function (err) { status.textContent = "Nie udało się wczytać grafu: " + err.message; });
})();
