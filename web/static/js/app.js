/*
 * The app sidebar as a drawer on phones and tablets (partials/sidebar.html,
 * partials/app_topbar.html). Plain JavaScript, no library.
 *
 * - The menu button ([data-drawer-open]) opens it; the close button, the dark scrim
 *   and the Escape key ([data-drawer-close]) close it.
 * - Focus moves into the drawer when it opens and back to the menu button when it
 *   closes, and aria-expanded on the menu button follows the state.
 * - From 1024px the sidebar is always visible, so this script has no effect there.
 */
(function () {
  "use strict";

  var sidebar = document.getElementById("app-sidebar");
  var opener = document.querySelector("[data-drawer-open]");
  var scrim = document.querySelector(".app-scrim");
  if (!sidebar || !opener || !scrim) return; // not a signed-in app page

  function open() {
    sidebar.classList.add("is-open");
    scrim.hidden = false;
    opener.setAttribute("aria-expanded", "true");
    var first = sidebar.querySelector("a, button");
    if (first) first.focus();
  }

  function close() {
    if (!sidebar.classList.contains("is-open")) return;
    sidebar.classList.remove("is-open");
    scrim.hidden = true;
    opener.setAttribute("aria-expanded", "false");
    opener.focus();
  }

  opener.addEventListener("click", open);
  document.querySelectorAll("[data-drawer-close]").forEach(function (el) {
    el.addEventListener("click", close);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") close();
  });
})();

/*
 * Dialogs opened by a link or button with data-dialog-open="<dialog id>" (the Market
 * page's Review buttons). The native <dialog> gives the focus trap, Escape and the
 * backdrop; a click on the backdrop closes it too. Closing from inside is a
 * <form method="dialog"> button. Without <dialog> support the link is simply followed.
 */
(function () {
  "use strict";

  document.addEventListener("click", function (event) {
    var target = event.target;
    var opener = target && target.closest ? target.closest("[data-dialog-open]") : null;
    if (opener) {
      var dialog = document.getElementById(opener.getAttribute("data-dialog-open"));
      if (dialog && typeof dialog.showModal === "function") {
        event.preventDefault();
        dialog.showModal();
      }
      return;
    }
    // A click on the dialog element itself (not on its content) is a click on the backdrop.
    if (target && target.tagName === "DIALOG" && target.open) target.close();
  });
})();

/*
 * Settings tabs (web/templates/settings.html). Without this script every section shows,
 * one after another. With it, one section shows at a time, picked by the tab links or by
 * the URL hash (the setup checklist and the profit cards link to "#fee-overrides" etc.).
 * HTMX replaces the fee-rates section after a change, so the chosen tab is re-applied
 * after each swap.
 */
(function () {
  "use strict";

  var DEFAULT_TAB = "business";

  function setup(root) {
    root.classList.add("is-js");
    var links = root.querySelectorAll("[data-tab]");

    // Show the panel called `name` (unknown names show the first tab). Returns the name used.
    function show(name) {
      var names = [];
      root.querySelectorAll("[data-tab-panel]").forEach(function (panel) {
        names.push(panel.getAttribute("data-tab-panel"));
      });
      if (names.indexOf(name) === -1) name = DEFAULT_TAB;
      root.querySelectorAll("[data-tab-panel]").forEach(function (panel) {
        panel.classList.toggle("is-active", panel.getAttribute("data-tab-panel") === name);
      });
      links.forEach(function (link) {
        link.setAttribute("aria-current", link.getAttribute("data-tab") === name ? "true" : "false");
      });
      return name;
    }

    function fromHash() {
      var name = window.location.hash.replace("#", "");
      // The panels use the tab names as their ids; the stores panel's id is "stores", the
      // fee rates panel's is "fee-overrides", the privacy panel's is "your-data".
      return show(name || DEFAULT_TAB);
    }

    links.forEach(function (link) {
      link.addEventListener("click", function (event) {
        event.preventDefault();
        var name = show(link.getAttribute("data-tab"));
        history.replaceState(null, "", "#" + name);
        // Keep the top of the chosen panel in view, not the tab row.
        var panel = root.querySelector('[data-tab-panel="' + name + '"]');
        if (panel && panel.scrollIntoView) panel.scrollIntoView({ block: "start" });
      });
    });

    window.addEventListener("hashchange", fromHash);
    // Re-apply the active tab after HTMX replaces the fee rates section.
    document.body.addEventListener("htmx:afterSettle", function () {
      var current = (window.location.hash || "#" + DEFAULT_TAB).replace("#", "");
      show(current);
    });
    fromHash();
  }

  var root = document.querySelector("[data-settings-tabs]");
  if (root) setup(root);
})();
