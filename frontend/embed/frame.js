/* Chat frame of the embeddable widget (spec 018 FR-004). Served inside /api/widget/frame, on our
 * origin, under a CSP that allows only this script. Sign-in: the spec 016 SSO window; the app
 * token stays in this closure (never in storage or the URL). Answers are rendered as text. */
(function () {
  "use strict";
  var body = document.body;
  var tenant = body.getAttribute("data-tenant") || "";
  var title = body.getAttribute("data-title") || "Chat";
  var color = body.getAttribute("data-color") || "#4f46e5";
  document.documentElement.style.setProperty("--brand", color);
  var token = null;
  var sessionId = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now());
  var app = document.getElementById("app");

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  var header = el("header", "bar", title);
  var main = el("main", "body");
  var footer = el("footer", "legal");
  [["Terms", "/legal/terms-of-service.md"], ["Privacy", "/legal/privacy-policy.md"]].forEach(function (l, i) {
    if (i) footer.appendChild(document.createTextNode(" · "));
    var a = el("a", "", l[0]); a.href = l[1]; a.target = "_blank"; a.rel = "noopener"; footer.appendChild(a);
  });
  app.appendChild(header); app.appendChild(main); app.appendChild(footer);

  function signInView(note) {
    main.textContent = "";
    var box = el("div", "signin");
    box.appendChild(el("p", "", note || "Sign in with your company account to ask questions."));
    var btn = el("button", "primary", "Sign in with SSO");
    var msg = el("p", "note");
    btn.addEventListener("click", function () {
      var popup = window.open("/sso/login.html?tenant=" + encodeURIComponent(tenant) +
        "&origin=" + encodeURIComponent(location.origin), "build-crew-sso", "width=480,height=640");
      if (!popup) { msg.textContent = "Your browser blocked the sign-in window. Allow pop-ups and try again."; return; }
      btn.disabled = true; msg.textContent = "Finish signing in in the window that opened…";
      function onMessage(e) {
        if (e.origin !== location.origin || e.source !== popup) return;
        var d = e.data || {};
        if (d.type === "build-crew-sso" && typeof d.access_token === "string") {
          window.removeEventListener("message", onMessage);
          token = d.access_token; chatView();
        } else if (d.type === "build-crew-sso-error") {
          window.removeEventListener("message", onMessage);
          btn.disabled = false; msg.textContent = "Sign-in didn't complete. Try again.";
        }
      }
      window.addEventListener("message", onMessage);
      var timer = setInterval(function () {
        if (popup.closed) { clearInterval(timer); if (!token) { btn.disabled = false; msg.textContent = ""; } }
      }, 500);
    });
    box.appendChild(btn); box.appendChild(msg); main.appendChild(box);
  }

  function chatView() {
    main.textContent = "";
    var log = el("div", "log");
    log.setAttribute("aria-live", "polite");
    var form = el("form", "ask");
    var input = el("input"); input.placeholder = "Ask a question…"; input.maxLength = 1000;
    input.setAttribute("aria-label", "Your question");
    var send = el("button", "primary", "Send"); send.type = "submit";
    form.appendChild(input); form.appendChild(send);
    main.appendChild(log); main.appendChild(form);
    input.focus();

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var q = input.value.trim();
      if (!q || send.disabled) return;
      log.appendChild(el("div", "msg me", q));
      var wait = el("div", "msg bot pending", "…"); log.appendChild(wait);
      input.value = ""; send.disabled = true; log.scrollTop = log.scrollHeight;
      fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + token },
        body: JSON.stringify({ question: q, session_id: sessionId })
      }).then(function (r) {
        if (r.status === 401) { token = null; signInView("Your session ended. Sign in again."); throw null; }
        if (!r.ok) throw new Error("unavailable");
        return r.json();
      }).then(function (data) {
        wait.className = "msg bot"; wait.textContent = data.answer || "";
        (data.citations || []).forEach(function (c) {
          wait.appendChild(el("div", "cite", "Source: " + (c.document_title || "")));
        });
      }).catch(function (err) {
        if (err) { wait.className = "msg bot"; wait.textContent = "The assistant can't be reached right now. Try again."; }
      }).finally(function () { send.disabled = false; log.scrollTop = log.scrollHeight; });
    });
  }

  signInView();
})();
