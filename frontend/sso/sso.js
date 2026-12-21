// SSO sign-in window (spec 016 FR-002). Opened as a popup by the website or the widget:
//   /sso/login.html?tenant=<slug>&origin=<opener's origin>
// 1. Start: fetch the tenant's public sign-in settings, make a PKCE verifier (S256), a state and a
//    nonce, keep them in this window's sessionStorage, and go to the identity provider.
// 2. Return (?code=&state=): check the state, trade the code (with the verifier) for an ID token,
//    trade the ID token (with the nonce) for the app token at /api/auth/oidc/exchange.
// 3. Hand ONLY the app token to the opener with postMessage, restricted to the opener's origin, and
//    only if that origin is this site or one the tenant allowed; then close.
// No token is ever written to storage or the URL; sessionStorage holds only the PKCE state.
(function () {
  "use strict";

  var KEY = "build-crew-sso";
  var API = "/api";
  var SLUG = /^[a-z0-9-]{2,40}$/;

  function el(id) { return document.getElementById(id); }

  function show(title, message, retry) {
    el("title").textContent = title;
    el("message").textContent = message;
    el("spinner").className = "spinner done";
    el("retry").hidden = !retry;
  }

  function fail(message) {
    try { sessionStorage.removeItem(KEY); } catch (e) { /* ignore */ }
    show("Sign-in failed", message || "Please close this window and try again.", true);
    post(null);
  }

  function b64url(bytes) {
    var s = "";
    for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function random(n) {
    var a = new Uint8Array(n);
    crypto.getRandomValues(a);
    return b64url(a);
  }

  function sha256(text) {
    return crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)).then(function (d) {
      return b64url(new Uint8Array(d));
    });
  }

  function normalOrigin(value) {
    try {
      var u = new URL(value);
      if (u.protocol !== "https:" && u.protocol !== "http:") return null;
      return u.origin;
    } catch (e) { return null; }
  }

  var pending = null; // {origin, message} once known

  function post(message) {
    var saved = pending;
    if (!saved || !window.opener) return;
    var payload = message || { type: "build-crew-sso-error" };
    window.opener.postMessage(payload, saved.origin);
  }

  function redirectUri() { return location.origin + location.pathname; }

  function start(params) {
    var tenant = (params.get("tenant") || "").trim().toLowerCase();
    var origin = normalOrigin(params.get("origin") || location.origin);
    if (!SLUG.test(tenant) || !origin) return fail("The company name is not valid.");
    if (!window.crypto || !crypto.subtle) {
      return fail("This page needs a secure (https) connection.");
    }
    var url = API + "/auth/sso/config?tenant=" + encodeURIComponent(tenant) +
      "&origin=" + encodeURIComponent(origin);
    fetch(url).then(function (r) {
      if (!r.ok) throw new Error("unknown company");
      return r.json();
    }).then(function (cfg) {
      if (origin !== location.origin && cfg.origin_allowed !== true) {
        throw new Error("This website may not use this company's sign-in.");
      }
      var verifier = random(48), state = random(24), nonce = random(24);
      return sha256(verifier).then(function (challenge) {
        sessionStorage.setItem(KEY, JSON.stringify({
          tenant: cfg.tenant, origin: origin, verifier: verifier, state: state, nonce: nonce,
          token_endpoint: cfg.token_endpoint, client_id: cfg.client_id
        }));
        var q = new URLSearchParams({
          response_type: "code", client_id: cfg.client_id, redirect_uri: redirectUri(),
          scope: "openid email profile", state: state, nonce: nonce,
          code_challenge: challenge, code_challenge_method: "S256"
        });
        location.assign(cfg.authorization_endpoint + "?" + q.toString());
      });
    }).catch(function (err) {
      fail(err && err.message === "unknown company"
        ? "We don't know that company. Check the name and try again."
        : (err && err.message) || "Sign-in is not available right now.");
    });
  }

  function finish(params) {
    var saved;
    try { saved = JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch (e) { saved = null; }
    sessionStorage.removeItem(KEY);
    history.replaceState(null, "", location.pathname); // drop the code from the address bar
    if (!saved) return fail("This sign-in has expired. Please try again.");
    pending = { origin: saved.origin };
    if (params.get("error")) return fail("Sign-in was cancelled.");
    if (params.get("state") !== saved.state) return fail();
    var form = new URLSearchParams({
      grant_type: "authorization_code", code: params.get("code") || "",
      redirect_uri: redirectUri(), client_id: saved.client_id, code_verifier: saved.verifier
    });
    fetch(saved.token_endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString()
    }).then(function (r) {
      if (!r.ok) throw new Error("token");
      return r.json();
    }).then(function (tokens) {
      return fetch(API + "/auth/oidc/exchange", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id_token: tokens.id_token, tenant: saved.tenant, nonce: saved.nonce })
      });
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status === 401 ? "refused" : "exchange");
      return r.json();
    }).then(function (data) {
      if (!window.opener) {
        return show("Signed in", "Return to the chat window and sign in from there.", false);
      }
      post({ type: "build-crew-sso", access_token: data.access_token, email: data.email,
             tenant: saved.tenant, expires_in: data.expires_in });
      show("Signed in", "You can close this window.", false);
      window.close();
    }).catch(function (err) {
      fail(err && err.message === "refused"
        ? "Your account has no access to this assistant. Ask your administrator."
        : "Sign-in failed. Please try again.");
    });
  }

  el("retry").addEventListener("click", function () { window.close(); });

  var params = new URLSearchParams(location.search);
  if (params.has("code") || params.has("error")) finish(params);
  else start(params);
})();
