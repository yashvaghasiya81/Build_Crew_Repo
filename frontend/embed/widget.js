/* Build_Crew embeddable chat widget (spec 018 FR-001).
 * Customer snippet: <script src="https://<host>/widget.js" data-key="<widget key>" async></script>
 * Asks /api/widget/config (refused unless this website is allowed), then adds a chat button that
 * opens the chat frame. The frame lives on our origin; no token ever touches this page. */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script || window.__buildCrewWidget) return;
  window.__buildCrewWidget = true;
  var key = script.getAttribute("data-key") || "";
  var base = new URL(script.src).origin;

  fetch(base + "/api/widget/config?key=" + encodeURIComponent(key))
    .then(function (r) {
      if (!r.ok) throw new Error("widget not available for this website");
      return r.json();
    })
    .then(function (cfg) { mount(cfg); })
    .catch(function (err) { if (window.console) console.warn("Chat widget:", err.message); });

  function style(node, rules) {
    for (var name in rules) node.style[name] = rules[name];
  }

  function icon(path) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
    var a = { width: "26", height: "26", viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
              "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" };
    for (var name in a) svg.setAttribute(name, a[name]);
    p.setAttribute("d", path);
    svg.appendChild(p);
    return svg;
  }

  /** A white icon would be hard to see on this colour. */
  function isPale(hex) {
    var n = parseInt(hex.slice(1), 16);
    return ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 > 160;
  }

  function mount(cfg) {
    var color = /^#[0-9a-fA-F]{6}$/.test(cfg.color) ? cfg.color : "#1f55c4";
    var button = document.createElement("button");
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    style(button, {
      position: "fixed", right: "20px", bottom: "20px", zIndex: "2147483646",
      width: "60px", height: "60px", padding: "0", border: "0", borderRadius: "50%",
      display: "grid", placeItems: "center", cursor: "pointer",
      background: color, color: isPale(color) ? "#10264a" : "#ffffff",
      boxShadow: "0 12px 40px rgba(16,38,74,.2), 0 2px 8px rgba(16,38,74,.08)"
    });

    var frame = null, open = false;
    var phone = window.matchMedia("(max-width: 480px)");

    // Phones: the panel fills the screen and its own close button replaces ours.
    function layout() {
      button.style.display = open && phone.matches ? "none" : "grid";
      if (!frame) return;
      frame.style.display = open ? "block" : "none";
      style(frame, phone.matches
        ? { right: "0", bottom: "0", width: "100%", height: "100%", border: "0", borderRadius: "0" }
        : { right: "20px", bottom: "92px", width: "392px", height: "min(640px, calc(100vh - 116px))",
            border: "1px solid rgba(115,135,165,.35)", borderRadius: "16px" });
    }

    function setOpen(next) {
      open = next;
      if (open && !frame) {
        frame = document.createElement("iframe");
        frame.title = cfg.title || "Chat";
        frame.allow = "clipboard-write"; // the Copy button under an answer
        frame.src = base + "/api/widget/frame?key=" + encodeURIComponent(key);
        style(frame, {
          position: "fixed", zIndex: "2147483647", boxSizing: "border-box", maxWidth: "100vw",
          boxShadow: "0 12px 40px rgba(16,38,74,.2), 0 2px 8px rgba(16,38,74,.08)"
        });
        document.body.appendChild(frame);
      }
      button.replaceChildren(icon(open ? "M6 6l12 12M18 6L6 18" : "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"));
      button.setAttribute("aria-expanded", String(open));
      button.setAttribute("aria-label", open ? "Close chat" : "Open " + (cfg.title || "chat"));
      layout();
      if (open) frame.focus();
    }

    button.addEventListener("click", function () { setOpen(!open); });
    phone.addEventListener("change", layout);
    // The close button (or Escape) inside the chat.
    window.addEventListener("message", function (e) {
      if (!frame || e.source !== frame.contentWindow || e.origin !== base) return;
      if (e.data && e.data.type === "build-crew-widget-close") { setOpen(false); button.focus(); }
    });
    setOpen(false);
    document.body.appendChild(button);
  }
})();
