(function () {
  "use strict";

  var TOKEN = new URLSearchParams(location.search).get("t") || "";
  var $ = function (sel) { return document.querySelector(sel); };
  var bridge = function () { return window.pywebview && window.pywebview.api; };

  var st = null, settings = null, options = null;
  var lastEvent = null, clipSig = null, fresh = null;
  var listEl = $("#list"), tpl = $("#tpl-clip");

  // window buttons only make sense inside the Lite Clip window, not a browser tab
  document.body.classList.add("browser");
  function windowReady() { document.body.classList.remove("browser"); }
  if (window.pywebview) windowReady();
  window.addEventListener("pywebviewready", windowReady);

  function api(path, body) {
    var opt = { headers: { "X-Token": TOKEN } };
    if (body !== undefined) {
      opt.method = "POST";
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
    return fetch(path, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) throw new Error(data.error || "Chyba " + r.status);
        return data;
      });
    });
  }

  // ── formatting ────────────────────────────────────────────────────────
  function ago(ts) {
    var s = Date.now() / 1000 - ts;
    if (s < 60) return "právě teď";
    if (s < 3600) return "před " + Math.floor(s / 60) + " min";
    var d = new Date(ts * 1000), now = new Date();
    var hm = d.toLocaleTimeString("cs-CZ", { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === now.toDateString()) return "dnes " + hm;
    var y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return "včera " + hm;
    return d.getDate() + ". " + (d.getMonth() + 1) + ". " + hm;
  }
  function size(b) {
    if (b >= 1e9) return (b / 1e9).toFixed(1).replace(".", ",") + " GB";
    if (b >= 1e6) return (b / 1e6).toFixed(b >= 1e8 ? 0 : 1).replace(".", ",") + " MB";
    return Math.max(1, Math.round(b / 1e3)) + " kB";
  }
  function shortPath(p) {
    var parts = (p || "").split("\\").filter(Boolean);
    return parts.slice(-2).join("\\");
  }

  // ── toast ─────────────────────────────────────────────────────────────
  var toastTimer;
  function toast(text, kind) {
    var t = $("#toast");
    t.textContent = text;
    t.className = "toast show" + (kind ? " " + kind : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.className = "toast"; }, kind === "error" ? 6000 : 3800);
  }

  // ── status ────────────────────────────────────────────────────────────
  function renderState(s) {
    st = s;
    var shown = s.saving ? "saving" : s.state;
    $("#dot").dataset.state = shown;
    var text = {
      recording: "nahrává posledních " + s.clip_seconds + " s",
      paused: "pozastaveno, nic se nenahrává",
      starting: "spouštím nahrávání…",
      saving: "ukládám clip…",
      error: s.error || "nahrávání spadlo"
    }[shown] || shown;
    $("#status-text").textContent = text;
    var kbd = $("#hotkey");
    kbd.textContent = s.hotkey;
    kbd.classList.toggle("taken", !!s.hotkey_error);
    kbd.title = s.hotkey_error || "Klávesa pro uložení clipu";
    $("#btn-pause").textContent = s.state === "paused" ? "pokračovat" : "pauza";
    $("#btn-pause").disabled = s.state === "starting" || (s.state === "error" && !s.encoder);
    $("#btn-save").disabled = s.state !== "recording" || s.saving;
    $("#btn-folder").textContent = shortPath(s.folder);
    $("#btn-folder").title = "Otevřít " + s.folder;
    var core = s.memory.core, ff = s.memory.ffmpeg;
    $("#ram").textContent = "RAM " + Math.round(core + ff) + " MB";
    $("#ram").title = "jádro " + Math.round(core) + " MB, nahrávání " + Math.round(ff) + " MB (okno se nepočítá, po zavření zmizí)";

    var ev = s.event;
    if (lastEvent !== null && ev.id !== lastEvent) {
      if (ev.text) toast(ev.text, ev.kind);
      if (ev.kind === "saved") { fresh = ev.name; loadClips(); }
      if (ev.kind === "compacted") loadClips();          // new size, new thumbnail
    }
    lastEvent = ev.id;
    var busy = s.compacting || [];
    listEl.querySelectorAll(".clip").forEach(function (el) {
      el.classList.toggle("compacting", busy.indexOf(el.dataset.name) !== -1);
    });
    if (!listEl.children.length || listEl.querySelector(".empty")) renderEmpty();
  }

  function pollState() {
    if (document.hidden) return;                 // minimised: don't burn anything
    api("/api/state").then(renderState).catch(function () {
      $("#dot").dataset.state = "error";
      $("#status-text").textContent = "Lite Clip neběží";
    });
  }

  // ── clips ─────────────────────────────────────────────────────────────
  function renderEmpty() {
    if (!st || clipSig !== "") return;
    var key = st.hotkey + "/" + st.clip_seconds, shown = listEl.querySelector(".empty");
    if (shown && shown.dataset.key === key) return;
    listEl.innerHTML = "";
    var box = document.createElement("div");
    box.className = "empty";
    box.dataset.key = key;
    box.innerHTML = "<h2>Zatím tu nic není.</h2><p>Ve hře zmáčkni <kbd></kbd> a uloží se posledních " +
      st.clip_seconds + " s.</p>";
    box.querySelector("kbd").textContent = st.hotkey;
    listEl.appendChild(box);
  }

  function renderClips(clips) {
    var sig = clips.map(function (c) { return c.name + ":" + c.size; }).join("|");
    if (sig === clipSig) {                       // only refresh the "před 2 min" labels
      listEl.querySelectorAll(".clip").forEach(function (el, i) {
        el.querySelector(".info").textContent = ago(clips[i].time) + " · " + size(clips[i].size);
      });
      return;
    }
    clipSig = sig;
    if (!clips.length) { listEl.innerHTML = ""; renderEmpty(); return; }
    var frag = document.createDocumentFragment();
    clips.forEach(function (c) {
      var el = tpl.content.firstElementChild.cloneNode(true);
      el.dataset.name = c.name;
      el.querySelector(".game").textContent = c.game;
      el.querySelector(".game").title = c.name;
      el.querySelector(".info").textContent = ago(c.time) + " · " + size(c.size);
      el.querySelector(".thumb").setAttribute("aria-label", "Přehrát " + c.game);
      var img = el.querySelector("img"), tries = 0;
      var src = "/thumb/" + encodeURIComponent(c.name) + "?t=" + encodeURIComponent(TOKEN) + "&s=" + c.size;
      img.src = src;
      img.onload = function () { img.classList.remove("missing"); };
      img.onerror = function () {            // right after start ffmpeg may not be found yet
        img.classList.add("missing");
        if (++tries <= 6) setTimeout(function () { img.src = src + "&r=" + tries; }, 1500 * tries);
      };
      if (c.name === fresh) el.classList.add("fresh");
      frag.appendChild(el);
    });
    listEl.innerHTML = "";
    listEl.appendChild(frag);
    if (fresh) { listEl.scrollTop = 0; fresh = null; }
  }

  function loadClips() {
    return api("/api/clips").then(renderClips).catch(function () {});
  }

  listEl.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-act]");
    if (!btn) return;
    var card = btn.closest(".clip"), name = card.dataset.name, act = btn.dataset.act;
    if (act === "open") api("/api/open", { name: name }).catch(fail);
    if (act === "reveal") api("/api/reveal", { name: name }).catch(fail);
    if (act === "delete") deleteClip(btn, card, name);
    if (act === "discord") sendToDiscord(btn, name);
  });

  function deleteClip(btn, card, name) {
    if (!btn.classList.contains("confirm")) {
      btn.classList.add("confirm");
      btn.textContent = "opravdu smazat?";
      setTimeout(function () { btn.classList.remove("confirm"); btn.textContent = "smazat"; }, 3000);
      return;
    }
    api("/api/delete", { name: name }).then(function () {
      toast("Clip je v koši");
      card.remove();
      loadClips();
    }).catch(fail);
  }

  function sendToDiscord(btn, name) {
    if (btn.classList.contains("busy")) return;
    btn.classList.add("busy");
    btn.textContent = "připravuji…";
    api("/api/discord", { name: name }).then(function (r) {
      btn.classList.remove("busy");
      btn.classList.add("done");
      btn.textContent = "✓ zkopírováno";
      toast(r.compressed
        ? "Zmenšeno na " + size(r.size) + " a zkopírováno. V Discordu dej Ctrl+V."
        : "Zkopírováno. V Discordu dej Ctrl+V.", "saved");
      setTimeout(function () { btn.classList.remove("done"); btn.textContent = "→ Discord"; }, 4000);
    }).catch(function (err) {
      btn.classList.remove("busy");
      btn.textContent = "→ Discord";
      fail(err);
    });
  }

  function fail(err) { toast(err.message || String(err), "error"); }

  // ── top controls ──────────────────────────────────────────────────────
  $("#btn-save").addEventListener("click", function () { api("/api/save", {}).then(pollState).catch(fail); });
  $("#btn-pause").addEventListener("click", function () {
    api("/api/pause", { paused: st && st.state !== "paused" }).then(pollState).catch(fail);
  });
  $("#btn-folder").addEventListener("click", function () { api("/api/folder", {}).catch(fail); });
  $("#btn-min").addEventListener("click", function () { if (bridge()) bridge().minimize(); });
  $("#btn-close").addEventListener("click", function () { if (bridge()) bridge().close(); else window.close(); });

  // ── settings ──────────────────────────────────────────────────────────
  var panel = $("#settings"), body = $("#settings-body"), gear = $("#btn-settings");
  var capturing = null;

  gear.addEventListener("click", function () { panel.hidden ? openSettings() : closeSettings(); });
  document.addEventListener("keydown", function (e) {
    if (capturing) return captureKey(e);
    if (e.key === "Escape" && !panel.hidden) closeSettings();
  });

  function openSettings() {
    Promise.all([api("/api/settings"), api("/api/options")]).then(function (r) {
      settings = r[0]; options = r[1];
      renderSettings();
      panel.hidden = false;
      gear.setAttribute("aria-expanded", "true");
    }).catch(fail);
  }
  function closeSettings() {
    stopCapture();
    panel.hidden = true;
    gear.setAttribute("aria-expanded", "false");
  }

  function save(patch) {                         // resolves true when the change stuck
    return api("/api/settings", patch).then(function (s) {
      settings = s;
      renderSettings();
      pollState();
      return true;
    }).catch(function (err) { fail(err); renderSettings(); return false; });
  }

  function el(tag, attrs, text) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (text != null) n.textContent = text;
    return n;
  }

  function row(name, hint, control, headControl) {
    var r = el("div", { class: "row" });
    var head = el("div", { class: "row__head" });
    head.appendChild(el("span", { class: "row__name" }, name));
    if (headControl) head.appendChild(headControl);
    r.appendChild(head);
    if (hint) r.appendChild(el("p", { class: "row__hint" }, hint));
    if (control) { var c = el("div", { class: "row__ctl" }); c.appendChild(control); r.appendChild(c); }
    return r;
  }

  function seg(key, choices) {
    var box = el("div", { class: "seg", role: "group" });
    choices.forEach(function (ch) {
      var b = el("button", { type: "button", "aria-pressed": String(settings[key] === ch[0]) }, ch[1]);
      b.addEventListener("click", function () {
        if (settings[key] !== ch[0]) { var p = {}; p[key] = ch[0]; save(p); }
      });
      box.appendChild(b);
    });
    return box;
  }

  function sw(key, label) {
    var b = el("button", { type: "button", class: "switch", role: "switch", "aria-label": label,
      "aria-checked": String(!!settings[key]) });
    b.addEventListener("click", function () { var p = {}; p[key] = !settings[key]; save(p); });
    return b;
  }

  var ENCODERS = { h264_nvenc: "grafika NVIDIA (NVENC)", h264_amf: "grafika AMD (AMF)",
    h264_qsv: "Intel Quick Sync", libx264: "procesor (pomalejší, žere víc)" };

  function renderSettings() {
    body.innerHTML = "";

    var keyBtn = el("button", { type: "button", class: "ghost", id: "key-btn" }, settings.hotkey);
    keyBtn.addEventListener("click", startCapture);
    body.appendChild(row("Klávesa pro clip", "Klikni a zmáčkni novou kombinaci. Esc zruší.", null, keyBtn));

    body.appendChild(row("Délka clipu", "Kolik sekund před zmáčknutím se uloží.",
      seg("clip_seconds", [[15, "15 s"], [30, "30 s"], [60, "1 min"], [120, "2 min"]])));
    body.appendChild(row("Kvalita", "Vyšší kvalita = větší soubory. Paměť to skoro neovlivní.",
      seg("quality", [["eco", "úsporná"], ["normal", "normální"], ["high", "vysoká"]])));
    body.appendChild(row("Rozlišení", "Zmenšuje grafika, ne procesor. Nativní na 4K monitoru bere víc RAM.",
      seg("resolution", [["720", "720p"], ["1080", "1080p"], ["native", "nativní"]])));
    body.appendChild(row("Snímky za sekundu", null, seg("fps", [[30, "30 fps"], [60, "60 fps"]])));

    var mon = el("select", { "aria-label": "Monitor" });
    (options.monitors || []).forEach(function (m) {
      var o = el("option", { value: m.index }, "Monitor " + (m.index + 1) + " (" + m.width + "×" + m.height + ")");
      if (m.index === settings.monitor) o.selected = true;
      mon.appendChild(o);
    });
    mon.addEventListener("change", function () { save({ monitor: Number(mon.value) }); });
    body.appendChild(row("Monitor", "Nahrává se ten, kde běží hra.", mon));

    var mic = el("select", { "aria-label": "Mikrofon" });
    mic.appendChild(el("option", { value: "" }, "výchozí mikrofon Windows"));
    (options.mics || []).forEach(function (name) {
      var o = el("option", { value: name }, name);
      if (name === settings.mic_device) o.selected = true;
      mic.appendChild(o);
    });
    mic.disabled = !settings.mic;
    mic.addEventListener("change", function () { save({ mic_device: mic.value }); });
    body.appendChild(row("Mikrofon v clipu", "Zvuk ze hry se nahrává vždy.", mic, sw("mic", "Nahrávat mikrofon")));

    body.appendChild(row("Limit Discordu", "Větší clip se před zkopírováním sám zmenší.",
      seg("discord_mb", [[10, "10 MB zdarma"], [50, "50 MB Basic"], [500, "500 MB Nitro"]])));

    body.appendChild(row("Úsporné ukládání",
      "Nový clip se hned po uložení zmenší na nejvýš 10 MB, stejně jako pro Discord. Originál se nenechává.",
      null, sw("compact", "Úsporné ukládání")));

    body.appendChild(row("Automatické clipy",
      "Po zabití v League of Legends nebo CS2 se clip uloží sám (pár sekund po killu, víc killů za sebou = jeden clip). CS2 po zapnutí jednou restartuj.",
      null, sw("auto_clip", "Automatické clipy")));

    var path = el("div", { class: "path" });
    path.appendChild(el("code", { title: settings.folder }, settings.folder));
    var pick = el("button", { type: "button", class: "ghost" }, "vybrat…");
    pick.addEventListener("click", function () {
      if (!bridge()) return toast("Složku jde vybrat jen v okně Lite Clip", "error");
      bridge().pick_folder(settings.folder).then(function (p) { if (p) save({ folder: p }); });
    });
    path.appendChild(pick);
    body.appendChild(row("Složka s clipy", null, path));

    body.appendChild(row("Spouštět s Windows", "Po startu jen tiše nahrává v liště.", null,
      sw("autostart", "Spouštět s Windows")));

    var about = el("div", { class: "about" });
    about.appendChild(el("p", {}, "Obraz kóduje " + (ENCODERS[options.encoder] || "–") + "."));
    about.appendChild(el("p", {}, "ffmpeg: " + (options.ffmpeg || "nenalezen")));
    about.appendChild(el("p", {}, "Změna délky, kvality, rozlišení, fps, monitoru nebo mikrofonu začne nahrávat od nuly."));
    var quit = el("button", { type: "button", class: "ghost quit" }, "Ukončit Lite Clip");
    quit.addEventListener("click", function () {
      api("/api/quit", {}).catch(function () {});
    });
    about.appendChild(quit);
    body.appendChild(about);
  }

  // hotkey capture: build "Ctrl+Alt+F9" from the next real key
  var CODE_NAMES = { PageUp: "PageUp", PageDown: "PageDown", Home: "Home", End: "End", Insert: "Insert",
    Delete: "Delete", Pause: "Pause", ScrollLock: "ScrollLock" };
  function keyName(code) {
    if (/^F\d{1,2}$/.test(code)) return code;
    if (/^Key[A-Z]$/.test(code)) return code.slice(3);
    if (/^Digit\d$/.test(code)) return code.slice(5);
    if (/^Numpad\d$/.test(code)) return "Num" + code.slice(6);
    return CODE_NAMES[code] || null;
  }
  function startCapture() {
    var b = $("#key-btn");
    capturing = b;
    b.classList.add("capturing");
    b.textContent = "zmáčkni klávesy…";
  }
  function stopCapture() {
    if (!capturing) return;
    capturing.classList.remove("capturing");
    capturing.textContent = settings.hotkey;
    capturing = null;
  }
  function captureKey(e) {
    e.preventDefault();
    if (e.key === "Escape") return stopCapture();
    var key = keyName(e.code);
    if (!key) return;                            // modifier alone: keep waiting
    var parts = [];
    if (e.ctrlKey) parts.push("Ctrl");
    if (e.altKey) parts.push("Alt");
    if (e.shiftKey) parts.push("Shift");
    if (e.metaKey) parts.push("Win");
    parts.push(key);
    capturing = null;
    save({ hotkey: parts.join("+") }).then(function (ok) {
      if (ok) toast("Klávesa je teď " + settings.hotkey, "saved");
    });
  }

  // ── go ────────────────────────────────────────────────────────────────
  pollState();
  loadClips();
  if (location.hash === "#nastaveni") openSettings();
  setInterval(pollState, 1000);
  setInterval(function () { if (!document.hidden) loadClips(); }, 5000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { pollState(); loadClips(); } });
})();
