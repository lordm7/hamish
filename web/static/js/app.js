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

/*
 * Show/hide password: every password field on every page (sign up, sign in, reset and
 * change password) gets an eye button inside the field, so the seller can check what
 * they typed (a wrong keyboard language is easy to miss). Plain JavaScript, no library.
 *
 * - The button labels come from <body data-show-password / data-hide-password>
 *   (translated in base.html); aria-pressed tells screen readers the state.
 * - Without JavaScript the fields work as normal password fields.
 */
(function () {
  "use strict";

  var body = document.body;
  var SHOW = body.getAttribute("data-show-password") || "Show password";
  var HIDE = body.getAttribute("data-hide-password") || "Hide password";
  // Eye (show) and eye with a slash (hide), same style as partials/icon.html.
  var SVG_START = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">';
  var EYE = SVG_START + '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/>' +
    '<circle cx="12" cy="12" r="3"/></svg>';
  var EYE_OFF = SVG_START + '<path d="M9.9 4.2A10 10 0 0 1 12 4c6.5 0 10 8 10 8a17 17 0 0 1-2.2 3.2"/>' +
    '<path d="M6.6 6.6A17 17 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/>' +
    '<path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/><path d="m2 2 20 20"/></svg>';

  function addToggle(input) {
    if (input.closest(".password-wrap")) return; // already done (e.g. after an HTMX swap)
    var wrap = document.createElement("span");
    wrap.className = "password-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    var button = document.createElement("button");
    button.type = "button"; // never submits the form
    button.className = "password-toggle";
    wrap.appendChild(button);

    function render(shown) {
      button.innerHTML = shown ? EYE_OFF : EYE;
      button.setAttribute("aria-label", shown ? HIDE : SHOW);
      button.setAttribute("aria-pressed", shown ? "true" : "false");
      button.title = shown ? HIDE : SHOW;
    }
    button.addEventListener("click", function () {
      var shown = input.type === "password";
      input.type = shown ? "text" : "password";
      render(shown);
      input.focus();
    });
    // Hide the password again before the form is sent, so the browser never keeps it
    // as plain text (for example in "save form data").
    if (input.form) {
      input.form.addEventListener("submit", function () {
        input.type = "password";
        render(false);
      });
    }
    render(false);
  }

  function scan(root) {
    root.querySelectorAll('input[type="password"]').forEach(addToggle);
  }

  scan(document);
  body.addEventListener("htmx:afterSettle", function (event) { scan(event.target); });
})();
