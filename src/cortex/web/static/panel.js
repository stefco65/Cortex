// Drobiazgi panelu: menu na telefonie, kopiowanie tokenu, zamykanie okienek i skrót „/” do szukania.
(function () {
  "use strict";
  var menu = document.querySelector("button.menu");
  if (menu) menu.addEventListener("click", function () {
    menu.setAttribute("aria-expanded", String(menu.getAttribute("aria-expanded") !== "true"));
  });
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.more[open]").forEach(function (d) {
      if (!d.contains(e.target)) d.open = false;
    });
    var copy = e.target.closest("[data-copy]");
    if (!copy) return;
    var field = document.getElementById(copy.dataset.copy);
    field.select();
    // Poza localhost bez HTTPS schowek jest niedostępny: zostaje zaznaczony tekst.
    if (!navigator.clipboard) { copy.textContent = "Zaznaczono, skopiuj"; return; }
    navigator.clipboard.writeText(field.value).then(function () { copy.textContent = "Skopiowano"; },
      function () { copy.textContent = "Zaznaczono, skopiuj"; });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      document.querySelectorAll("details.more[open]").forEach(function (d) { d.open = false; });
      if (menu) menu.setAttribute("aria-expanded", "false");
    }
    if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target.closest("input, textarea, select")) return;
    var field = document.querySelector("input[type=search]");
    if (!field) return;
    e.preventDefault();
    field.focus();
    field.select();
  });
})();
