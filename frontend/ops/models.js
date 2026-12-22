// Model gateway status page (spec 021 FR-008): asks for the counts every 2 seconds.
(function () {
  "use strict";
  function el(tag, text, cls) {
    var e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  }
  function use(count, limit) {
    var td = el("td", limit ? count + " of " + limit : String(count));
    if (limit) {
      var m = el("meter");
      m.max = limit; m.value = Math.min(count, limit); m.low = limit * 0.7; m.high = limit * 0.9; m.optimum = 0;
      td.appendChild(m);
    }
    return td;
  }
  function state(l) {
    if (l.resting_seconds) return el("td", "Resting " + l.resting_seconds + " s (" + l.resting_reason + ")", "bad");
    if (l.day_limit && l.day_calls >= l.day_limit) return el("td", "Used up for today", "bad");
    if (l.minute_limit && l.minute_calls >= l.minute_limit) return el("td", "Full this minute", "bad");
    return el("td", "Ready", "good");
  }
  function show(s) {
    var rows = document.getElementById("limits"), tasks = document.getElementById("tasks");
    rows.textContent = ""; tasks.textContent = "";
    (s.limits || []).forEach(function (l) {
      var tr = el("tr");
      [el("td", l.name), use(l.minute_calls, l.minute_limit), use(l.day_calls, l.day_limit),
       el("td", String(l.answered)), el("td", String(l.failed)), state(l)].forEach(function (c) { tr.appendChild(c); });
      rows.appendChild(tr);
    });
    Object.keys(s.tasks || {}).forEach(function (name) {
      var p = el("p"); p.appendChild(el("b", name + ": "));
      s.tasks[name].forEach(function (m, i) {
        if (i) p.appendChild(document.createTextNode(" → "));
        p.appendChild(el("span", m.model + (m.ready ? "" : " (no key)"), m.ready ? "" : "off"));
      });
      tasks.appendChild(p);
    });
    document.getElementById("summary").textContent =
      s.waiting ? s.waiting + " question(s) waiting for a free model." : "No question is waiting.";
  }
  function load() {
    fetch("status.json").then(function (r) {
      if (!r.ok) throw new Error();
      return r.json();
    }).then(show).catch(function () {
      document.getElementById("summary").textContent = "The API isn't answering. It may be restarting.";
    }).finally(function () { setTimeout(load, 2000); });
  }
  load();
})();
