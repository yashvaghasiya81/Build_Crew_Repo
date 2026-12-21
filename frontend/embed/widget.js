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

  function mount(cfg) {
    var color = /^#[0-9a-fA-F]{6}$/.test(cfg.color) ? cfg.color : "#4f46e5";
    var button = document.createElement("button");
    button.type = "button";
    button.textContent = "\uD83D\uDCAC " + (cfg.title || "Chat");
    button.setAttribute("aria-expanded", "false");
    var s = button.style;
    s.position = "fixed"; s.right = "20px"; s.bottom = "20px"; s.zIndex = "2147483646";
    s.background = color; s.color = "#fff"; s.border = "none"; s.borderRadius = "999px";
    s.padding = "12px 18px"; s.font = "600 15px system-ui, sans-serif"; s.cursor = "pointer";
    s.boxShadow = "0 6px 20px rgba(0,0,0,.2)";

    var frame = null;
    button.addEventListener("click", function () {
      if (!frame) {
        frame = document.createElement("iframe");
        frame.title = cfg.title || "Chat";
        frame.src = base + "/api/widget/frame?key=" + encodeURIComponent(key);
        var f = frame.style;
        f.position = "fixed"; f.right = "20px"; f.bottom = "80px"; f.zIndex = "2147483647";
        f.width = "380px"; f.height = "560px"; f.maxWidth = "calc(100vw - 40px)";
        f.maxHeight = "calc(100vh - 110px)"; f.border = "none"; f.borderRadius = "14px";
        f.boxShadow = "0 12px 40px rgba(0,0,0,.25)"; f.background = "#fff";
        document.body.appendChild(frame);
      } else {
        frame.style.display = frame.style.display === "none" ? "block" : "none";
      }
      button.setAttribute("aria-expanded", frame.style.display === "none" ? "false" : "true");
    });
    document.body.appendChild(button);
  }
})();
