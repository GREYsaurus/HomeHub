/* HomeHub front end */
const T = window.HH.token;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const enc = encodeURIComponent;
const withT = url => url + (url.includes("?") ? "&" : "?") + "t=" + enc(T);

async function api(path, body, method) {
  const res = await fetch(path, {
    method: method || (body !== undefined ? "POST" : "GET"),
    headers: { "X-HomeHub-Token": T, "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch { /* not json */ }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), 3500);
}

const state = { view: "overview", lights: [], cameras: [], systems: [], clips: [], blink: {}, status: {}, tv: { tvs: [], discovered: [], apps: [] }, router: {} };

/* ---------------- navigation ---------------- */
$$(".nav-item").forEach(b => b.addEventListener("click", () => show(b.dataset.view)));
function show(view) {
  state.view = view;
  $$(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + view));
  if (view === "clips") loadClips();
  if (view === "settings") fillSettings();
  if (view === "cameras" || view === "overview") loadCameras();
  if (view === "tvs" || view === "overview") loadTvs();
  if (view === "network" || view === "overview") loadRouter();
}

/* ---------------- clock ---------------- */
function tick() {
  const d = new Date();
  const h = d.getHours();
  $("#greeting").textContent = h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  $("#clock").textContent = d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }) + " · " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}
tick(); setInterval(tick, 15000);

/* ---------------- color helpers ---------------- */
function hexToHsv(hex) {
  const n = parseInt(hex.slice(1), 16), r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h = 0;
  if (d) h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return { h: Math.round((h * 60 + 360) % 360), s: Math.round(mx ? d / mx * 100 : 0), v: Math.round(mx * 100) };
}
function kelvinToHex(k) {
  const t = k / 100; let r, g, b;
  r = t <= 66 ? 255 : 329.7 * Math.pow(t - 60, -0.1332);
  g = t <= 66 ? 99.47 * Math.log(t) - 161.1 : 288.1 * Math.pow(t - 60, -0.0755);
  b = t >= 66 ? 255 : t <= 19 ? 0 : 138.5 * Math.log(t - 10) - 305.0;
  const c = x => Math.max(0, Math.min(255, Math.round(x))).toString(16).padStart(2, "0");
  return "#" + c(r) + c(g) + c(b);
}
const glowOf = l => l.color && l.color.s > 5 ? l.color.hex : l.color_temp ? kelvinToHex(l.color_temp) : "#f5b041";
const SWATCHES = ["#ff9a3c", "#ffd27a", "#ffffff", "#ff4d4d", "#4d7cff", "#9b4dff", "#3cff8a"];

/* ---------------- lights ---------------- */
async function loadLights() {
  try {
    const d = await api("/api/lights");
    state.lights = d.lights;
    state.kasaError = d.error; state.discovering = d.discovering;
    renderLights(); renderOverview();
  } catch (e) { /* server restarting */ }
}

function renderLights() {
  const L = state.lights;
  const on = L.filter(l => l.on).length;
  $("#lightsSub").innerHTML = state.discovering ? '<span class="spin"></span> Searching your network…' : `${L.length} devices · ${on} on`;
  $("#lightsNotice").innerHTML = state.kasaError && !L.length ? `<div class="notice bad">${esc(state.kasaError)}</div>` : "";
  if (document.activeElement && document.activeElement.closest("#lightRooms") && document.activeElement.type === "range") return; // don't redraw mid-drag
  const rooms = {};
  L.forEach(l => (rooms[l.room || "Unassigned"] ||= []).push(l));
  const wrap = $("#lightRooms");
  if (!L.length) { wrap.innerHTML = state.discovering ? "" : '<div class="empty">No lights yet. Use <b>Rescan network</b>, or add your TP-Link account or device IPs in Settings.</div>'; return; }
  wrap.innerHTML = Object.entries(rooms).map(([room, ls]) => `
    <div class="room"><h2>${esc(room)} <span class="room-count">${ls.filter(l => l.on).length}/${ls.length} on</span></h2>
    <div class="light-grid">${ls.map(lightCard).join("")}</div></div>`).join("");
}

function lightCard(l) {
  const glow = glowOf(l);
  const ctl = [];
  if (l.brightness != null) ctl.push(`<div class="ctl"><span>Bright</span><input type="range" min="1" max="100" value="${l.brightness}" data-act="bri"><b>${l.brightness}%</b></div>`);
  if (l.color) ctl.push(`<div class="ctl"><span>Color</span><input type="color" value="${l.color.hex}" data-act="color"><div class="swatches">${SWATCHES.map(s => `<div class="sw" style="background:${s}" data-sw="${s}"></div>`).join("")}</div></div>`);
  if (l.color_temp_range) ctl.push(`<div class="ctl"><span>Warmth</span><input type="range" min="${l.color_temp_range[0]}" max="${l.color_temp_range[1]}" step="100" value="${l.color_temp || l.color_temp_range[0]}" data-act="ct"><b>${l.color_temp || "–"}K</b></div>`);
  return `<div class="light ${l.on ? "on" : ""}" style="--glow:${glow}" data-id="${esc(l.id)}">
    <button class="icon-btn room-edit" data-act="room" title="Set room">✎</button>
    <div class="light-top"><div class="bulb">💡</div>
      <div style="flex:1;min-width:0"><div class="light-name">${esc(l.name)}</div><div class="light-type">${esc(l.type)}${l.online === false ? " · offline" : ""}</div></div>
      <button class="toggle ${l.on ? "on" : ""}" data-act="toggle"></button></div>
    ${ctl.length ? `<div class="light-ctl">${ctl.join("")}</div>` : ""}</div>`;
}

async function setLight(id, body) {
  try {
    const upd = await api(`/api/lights/${enc(id)}`, body);
    const i = state.lights.findIndex(l => l.id === id);
    if (i >= 0) state.lights[i] = upd;
    renderLights(); renderOverview();
  } catch (e) { toast(e.message, true); }
}

$("#lightRooms").addEventListener("click", e => {
  const card = e.target.closest(".light"); if (!card) return;
  const id = card.dataset.id, l = state.lights.find(x => x.id === id);
  if (e.target.dataset.act === "toggle") setLight(id, { on: !l.on });
  if (e.target.dataset.sw) setLight(id, { on: true, color: hexToHsv(e.target.dataset.sw) });
  if (e.target.dataset.act === "room") editRoom(l);
});
$("#lightRooms").addEventListener("input", e => {
  const b = e.target.nextElementSibling;
  if (e.target.dataset.act === "bri" && b) b.textContent = e.target.value + "%";
  if (e.target.dataset.act === "ct" && b) b.textContent = e.target.value + "K";
});
$("#lightRooms").addEventListener("change", e => {
  const id = e.target.closest(".light")?.dataset.id; if (!id) return;
  const a = e.target.dataset.act;
  if (a === "bri") setLight(id, { on: true, brightness: +e.target.value });
  if (a === "ct") setLight(id, { on: true, color_temp: +e.target.value });
  if (a === "color") setLight(id, { on: true, color: hexToHsv(e.target.value) });
});

function editRoom(l) {
  const card = $(`.light[data-id="${CSS.escape(l.id)}"] .light-name`);
  const inp = document.createElement("input");
  inp.value = l.room || ""; inp.placeholder = "Room name"; inp.style.width = "100%";
  card.replaceWith(inp); inp.focus();
  const done = async () => {
    await api("/api/settings", { device_id: l.id, room: inp.value });
    l.room = inp.value.trim(); renderLights();
  };
  inp.addEventListener("keydown", e => { if (e.key === "Enter") done(); if (e.key === "Escape") renderLights(); });
  inp.addEventListener("blur", done);
}

async function allLights(on) {
  try { const d = await api("/api/lights/all", { on }); state.lights = d.lights; renderLights(); renderOverview(); }
  catch (e) { toast(e.message, true); }
}
$("#allOn").onclick = () => allLights(true);
$("#allOff").onclick = () => allLights(false);
$("#ovAllOn").onclick = () => allLights(true);
$("#ovAllOff").onclick = () => allLights(false);
$("#rescan").onclick = async () => { await api("/api/lights/discover", {}); state.discovering = true; renderLights(); setTimeout(loadLights, 6500); };

/* ---------------- cameras ---------------- */
let snapVersion = Date.now();
async function loadCameras(refresh = false) {
  try {
    const d = await api("/api/cameras" + (refresh ? "?refresh=1" : ""));
    state.cameras = d.cameras; state.systems = d.systems; state.blink = d.status;
    renderCameras(); renderOverview();
  } catch (e) { /* ignore */ }
}

function renderBlinkLogin() {
  const b = state.blink, box = $("#blinkLogin");
  if (b.state === "ready") { box.innerHTML = ""; return; }
  if (box.dataset.mode === b.state && box.innerHTML) return; // keep typed input
  box.dataset.mode = b.state;
  if (b.state === "needs_2fa") {
    box.innerHTML = `<div class="panel login"><h3>Enter your Blink code</h3><p class="hint">${esc(b.message)}</p>
      <label>Verification code<input id="bCode" inputmode="numeric" autocomplete="one-time-code"></label>
      <div class="row"><button class="btn primary" id="bVerify">Verify</button><button class="btn ghost" id="bBack">Start over</button></div></div>`;
    $("#bVerify").onclick = async () => { state.blink = await api("/api/blink/2fa", { code: $("#bCode").value }); box.innerHTML = ""; afterBlinkAuth(); };
    $("#bCode").addEventListener("keydown", e => { if (e.key === "Enter") $("#bVerify").click(); });
    $("#bBack").onclick = async () => { state.blink = await api("/api/blink/logout", {}); box.innerHTML = ""; renderCameras(); };
  } else {
    box.innerHTML = `<div class="panel login"><h3>Sign in to Blink</h3>
      <p class="hint">${esc(b.message || "Use the same email and password as the Blink app. HomeHub keeps only a login token on this PC, never your password.")}</p>
      <label>Email<input id="bUser" type="email"></label><label>Password<input id="bPass" type="password"></label>
      <div class="row"><button class="btn primary" id="bLogin">Sign in</button></div></div>`;
    $("#bLogin").onclick = async () => {
      $("#bLogin").disabled = true; $("#bLogin").innerHTML = '<span class="spin"></span> Signing in…';
      try { state.blink = await api("/api/blink/login", { username: $("#bUser").value, password: $("#bPass").value }); }
      catch (e) { toast(e.message, true); }
      box.innerHTML = ""; afterBlinkAuth();
    };
    $("#bPass").addEventListener("keydown", e => { if (e.key === "Enter") $("#bLogin").click(); });
  }
}
function afterBlinkAuth() { renderCameras(); if (state.blink.state === "ready") { loadCameras(true); toast("Connected to Blink"); } }

function camCard(c, compact) {
  const img = c.has_image ? `<img src="${withT(`/api/cameras/${enc(c.name)}/snapshot.jpg?v=${snapVersion}`)}" alt="" loading="lazy">` : "No snapshot yet";
  const bat = c.battery ? `<span class="pill ${c.battery === "ok" ? "good" : "bad"}">Battery ${esc(c.battery)}</span>` : "";
  return `<div class="cam" data-name="${esc(c.name)}">
    <div class="cam-img" data-act="live">${img}<div class="play">▶</div>
      ${c.live ? '<span class="badge live">● LIVE</span>' : ""}${c.motion ? '<span class="badge motion">Motion</span>' : ""}</div>
    <div class="cam-info"><div class="cam-name">${esc(c.name)}</div>
      ${compact ? "" : `<span class="pill ${c.armed ? "good" : ""}">${c.armed ? "Motion on" : "Motion off"}</span>`}</div>
    ${compact ? "" : `<div class="cam-meta">${bat}${c.temperature != null ? `<span>${c.temperature}°F</span>` : ""}${c.wifi != null ? `<span>Wi-Fi ${esc(c.wifi)}</span>` : ""}${c.last_record ? `<span>Last clip ${timeAgo(c.last_record)}</span>` : ""}</div>
    <div class="cam-actions"><button class="btn sm primary" data-act="live">▶ Live</button><button class="btn sm" data-act="snap">Snapshot</button>
      <button class="btn sm" data-act="arm">${c.armed ? "Disable motion" : "Enable motion"}</button><button class="btn sm ghost" data-act="clips">Clips</button></div>`}</div>`;
}

function renderCameras() {
  renderBlinkLogin();
  const ready = state.blink.state === "ready";
  const usbSys = state.systems.filter(s => s.usb);
  $("#camSub").textContent = ready ? `${state.cameras.length} cameras · ${state.cameras.filter(c => c.online).length} online` +
    (usbSys.length ? ` · USB storage active${usbSys.some(s => s.usb_full) ? " (drive full!)" : ""}` : "") : "";
  $("#systemArm").innerHTML = ready ? state.systems.map(s => `<button class="btn ${s.armed ? "primary" : ""}" data-sys="${esc(s.name)}" data-armed="${s.armed}">${esc(s.name)}: ${s.armed ? "Armed" : "Disarmed"}</button>`).join("") + '<button class="btn" id="camRefresh">Refresh</button>' : "";
  $("#camGrid").innerHTML = ready ? (state.cameras.length ? state.cameras.map(c => camCard(c, false)).join("") : '<div class="empty">No cameras found on this Blink account.</div>') : "";
  const rb = $("#camRefresh"); if (rb) rb.onclick = () => { snapVersion = Date.now(); loadCameras(true); };
}

$("#systemArm").addEventListener("click", async e => {
  const b = e.target.closest("[data-sys]"); if (!b) return;
  const armed = b.dataset.armed !== "true";
  b.disabled = true; b.innerHTML = '<span class="spin"></span>';
  try { await api(`/api/systems/${enc(b.dataset.sys)}/arm`, { armed }); toast(armed ? "System armed" : "System disarmed"); }
  catch (err) { toast(err.message, true); }
  loadCameras();
});

async function camAction(e) {
  const card = e.target.closest(".cam"); if (!card) return;
  const act = e.target.closest("[data-act]")?.dataset.act; if (!act) return;
  const c = state.cameras.find(x => x.name === card.dataset.name);
  if (act === "live") openLive(c);
  if (act === "snap") {
    e.target.disabled = true; e.target.innerHTML = '<span class="spin"></span>';
    try { await api(`/api/cameras/${enc(c.name)}/snap`, {}); snapVersion = Date.now(); toast("New snapshot taken"); } catch (err) { toast(err.message, true); }
    loadCameras();
  }
  if (act === "arm") {
    e.target.disabled = true;
    try { await api(`/api/cameras/${enc(c.name)}/arm`, { armed: !c.armed }); } catch (err) { toast(err.message, true); }
    loadCameras();
  }
  if (act === "clips") { $("#clipFilter").value = c.name; show("clips"); }
}
$("#camGrid").addEventListener("click", camAction);
$("#ovCams").addEventListener("click", camAction);

/* live view modal */
let liveTimer = null, liveCam = null;
function openLive(c) {
  liveCam = c.name;
  const started = Date.now();
  openModal(c.name, "Connecting…",
    `<img id="liveImg" alt=""><div class="overlay-msg" id="liveMsg"><div><span class="spin"></span><br><br>Waking up the camera… this can take 5–10 seconds.</div></div>`,
    `<span class="grow">Battery cameras end live view after a few minutes, which is a Blink limit.</span><button class="btn" id="liveRestart">Restart</button><button class="btn primary" id="liveStop">Stop</button>`,
    stopLive);
  const img = $("#liveImg");
  img.onload = () => { const m = $("#liveMsg"); if (m) m.remove(); };
  img.src = withT(`/api/cameras/${enc(c.name)}/live?x=${Date.now()}`);
  liveTimer = setInterval(async () => {
    const s = Math.round((Date.now() - started) / 1000);
    $("#modalMeta").textContent = `Live · ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    if (s > 15 && s % 5 === 0) {
      const d = await api("/api/cameras").catch(() => null);
      const cam = d && d.cameras.find(x => x.name === liveCam);
      if (cam && !cam.live && !$("#liveEnded")) {
        $("#modalBody").insertAdjacentHTML("beforeend", '<div class="overlay-msg" id="liveEnded" style="background:rgba(0,0,0,.6)"><div>Live view ended.<br><br><button class="btn primary" onclick="document.getElementById(\'liveRestart\').click()">Watch again</button></div></div>');
        clearInterval(liveTimer);
      }
    }
  }, 1000);
  $("#liveStop").onclick = closeModal;
  $("#liveRestart").onclick = () => { stopLive(); openLive(c); };
}
function stopLive() {
  clearInterval(liveTimer);
  const img = $("#liveImg"); if (img) img.src = "";
  if (liveCam) api(`/api/cameras/${enc(liveCam)}/live/stop`, {}).catch(() => {});
  liveCam = null;
  setTimeout(() => loadCameras(), 1500);
}

/* ---------------- clips ---------------- */
async function loadClips(force = false) {
  if (state.blink.state !== "ready") {
    $("#clipGrid").innerHTML = '<div class="empty">Sign in to Blink on the Cameras page to see clips.</div>'; return;
  }
  if (!state.clips.length || force) $("#clipGrid").innerHTML = '<div class="empty"><span class="spin"></span> Loading clips…</div>';
  try {
    const d = await api("/api/clips" + (force ? "?force=1" : ""));
    state.clips = d.clips; renderClips(); renderOverview();
  } catch (e) { $("#clipGrid").innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function clipCard(c) {
  const usb = c.source === "usb";
  const thumb = usb && !c.cached ? '<span class="usb-ph">USB clip<br><small>click to load</small></span>'
    : `<img src="${withT(`/api/clips/${enc(c.id)}/thumb?c=${c.cached ? 1 : 0}`)}" loading="lazy" alt="" onerror="this.replaceWith(document.createTextNode('▶'))">`;
  return `<div class="clip" data-id="${esc(c.id)}"><div class="clip-thumb">${thumb}
      ${usb ? '<span class="new usb">USB</span>' : c.watched ? "" : '<span class="new">NEW</span>'}</div>
    <div class="clip-info"><div class="clip-cam">${esc(c.camera)}</div><div class="clip-time">${fmtTime(c.created_at)}</div></div></div>`;
}

function renderClips() {
  const cams = [...new Set(state.clips.map(c => c.camera))].sort();
  const sel = $("#clipFilter"), cur = sel.value;
  sel.innerHTML = '<option value="">All cameras</option>' + cams.map(c => `<option>${esc(c)}</option>`).join("");
  sel.value = cams.includes(cur) ? cur : "";
  const src = $("#clipSource").value;
  const list = state.clips.filter(c => (!sel.value || c.camera === sel.value) &&
    (!src || (src === "usb" ? c.source === "usb" : c.source !== "usb")));
  const nUsb = list.filter(c => c.source === "usb").length;
  $("#clipSub").textContent = `${list.length} clips from the last ${state.status.settings?.clip_days || 7} days` + (nUsb ? ` · ${nUsb} on USB` : "");
  if (!list.length) { $("#clipGrid").innerHTML = '<div class="empty">No clips in this range.</div>'; return; }
  let html = "", lastDay = "";
  for (const c of list) {
    const day = new Date(c.created_at).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
    if (day !== lastDay) { html += `<div class="day-head">${day}</div>`; lastDay = day; }
    html += clipCard(c);
  }
  $("#clipGrid").innerHTML = html;
}
$("#clipFilter").onchange = renderClips;
$("#clipSource").onchange = renderClips;
$("#clipRefresh").onclick = () => loadClips(true);
$("#openFolder").onclick = () => api("/api/clips/open-folder", {}).catch(e => toast(e.message, true));

function openClip(c) {
  const usb = c.source === "usb" && !c.cached;
  const msg = usb ? "Getting this clip from the Sync Module's USB drive…<br><small>The Sync Module uploads it first, so this can take 10–30 seconds.</small>" : "Downloading clip…";
  openModal(c.camera, fmtTime(c.created_at) + (c.source === "usb" ? " · USB" : ""),
    `<div class="overlay-msg" id="clipMsg"><div><span class="spin"></span><br><br>${msg}</div></div><video id="clipVid" controls autoplay playsinline style="visibility:hidden"></video>`,
    `<span class="grow"></span><button class="btn" id="clipSave">Save to my PC</button><button class="btn primary" id="clipClose">Close</button>`);
  const v = $("#clipVid");
  v.oncanplay = () => { v.style.visibility = "visible"; $("#clipMsg")?.remove(); if (c.source === "usb" && !c.cached) { c.cached = true; renderClips(); } };
  v.onerror = async () => {
    const m = $("#clipMsg"); if (!m) return;
    let why = "Couldn't play this clip.";
    try { const r = await fetch(withT(`/api/clips/${enc(c.id)}/video`), { method: "HEAD" }); if (!r.ok) { const j = await fetch(withT(`/api/clips/${enc(c.id)}/video`)).then(x => x.json()).catch(() => null); if (j && j.error) why = j.error; } } catch { /* ignore */ }
    m.innerHTML = esc(why);
  };
  v.src = withT(`/api/clips/${enc(c.id)}/video`);
  $("#clipClose").onclick = closeModal;
  $("#clipSave").onclick = async () => {
    try { const d = await api(`/api/clips/${enc(c.id)}/save`, {}); toast("Saved to " + d.path); } catch (e) { toast(e.message, true); }
  };
}
function clipClick(e) { const el = e.target.closest(".clip"); if (el) openClip(state.clips.find(c => c.id === el.dataset.id)); }
$("#clipGrid").addEventListener("click", clipClick);
$("#ovClips").addEventListener("click", clipClick);

/* ---------------- overview ---------------- */
function renderOverview() {
  const L = state.lights;
  $("#stLights").textContent = L.length ? `${L.filter(l => l.on).length}/${L.length}` : "–";
  const ready = state.blink.state === "ready";
  $("#stCams").textContent = ready ? `${state.cameras.filter(c => c.online).length}/${state.cameras.length}` : "–";
  $("#stArmed").textContent = ready && state.systems.length ? (state.systems.every(s => s.armed) ? "Armed" : state.systems.some(s => s.armed) ? "Partly" : "Disarmed") : "–";
  const today = new Date().toDateString();
  $("#stClips").textContent = ready ? state.clips.filter(c => new Date(c.created_at).toDateString() === today).length : "–";
  $("#ovCams").innerHTML = ready ? state.cameras.map(c => camCard(c, true)).join("") || '<div class="empty">No cameras</div>' : '<div class="empty">Sign in to Blink on the <a href="#" onclick="show(\'cameras\');return false">Cameras</a> page.</div>';
  $("#ovLights").innerHTML = L.length ? L.map(l => `<button class="chip ${l.on ? "on" : ""}" style="--glow:${glowOf(l)}" data-id="${esc(l.id)}"><span class="dot"></span>${esc(l.name)}</button>`).join("") : '<div class="empty">No lights found yet.</div>';
  const rd = state.router.data;
  $("#stNet").textContent = rd ? (rd.internet === "connected" ? "Online" : (rd.internet || "–")) : "–";
  $("#stNetLabel").textContent = rd ? `internet · ${rd.clients_total} devices` : "internet";
  $("#ovTvs").innerHTML = state.tv.tvs.length ? state.tv.tvs.map(t => `<button class="chip ${t.on ? "on" : ""}" style="--glow:#5aa9f5" data-tv="${esc(t.id)}"><span class="dot"></span>${esc(t.name)}${t.on && t.app_name ? ` · ${esc(t.app_name)}` : ""}</button>`).join("") : '<div class="empty">No TVs paired yet. Add them on the <a href="#" onclick="show(\'tvs\');return false">TVs</a> page.</div>';
  $("#ovClips").innerHTML = ready ? state.clips.slice(0, 6).map(clipCard).join("") || '<div class="empty">No recent clips</div>' : "";
}
$("#ovTvs").addEventListener("click", e => { const c = e.target.closest("[data-tv]"); if (c) tvSend(c.dataset.tv, { key: "POWER" }); });
$("#ovEverythingOff").onclick = async () => { await api("/api/everything-off", {}); toast("Lights and TVs turned off"); loadLights(); setTimeout(loadTvs, 800); };
$("#ovLights").addEventListener("click", e => { const c = e.target.closest(".chip"); if (c) { const l = state.lights.find(x => x.id === c.dataset.id); setLight(l.id, { on: !l.on }); } });

/* ---------------- locks ---------------- */
function renderLocks() {
  $("#lockList").innerHTML = (state.status.locks || []).map(l => `<div class="panel lock"><div class="lock-ico">🔒</div>
    <div><h3>${esc(l.name)} <span class="pill">${l.supported ? "Connected" : "Not supported yet"}</span></h3><p class="hint" style="margin:0">${esc(l.note)}</p></div></div>`).join("");
}

/* ---------------- settings ---------------- */
async function loadPhone() {
  try { state.phone = await api("/api/phone"); } catch { return; }
  const p = state.phone;
  $("#phPwState").textContent = p.password_set ? "(set)" : "(not set)";
  $("#phToggle").textContent = p.enabled ? "Turn off phone access" : "Turn on phone access";
  $("#phToggle").className = "btn" + (p.enabled ? " danger" : "");
  $("#phToggle").disabled = !p.password_set && !p.enabled;
  $("#phSignOut").hidden = !p.sessions;
  if (!p.enabled) { $("#phInfo").innerHTML = p.password_set ? '<p class="hint" style="margin:0">Phone access is off.</p>' : '<p class="hint" style="margin:0">Set a phone password first.</p>'; return; }
  const tail = p.tailscale_urls.length;
  $("#phInfo").innerHTML = `<div class="ph-wrap">${p.qr_svg ? `<div class="ph-qr">${p.qr_svg}</div>` : ""}
    <div class="ph-urls">${p.running ? "✅ Phone access is on." : "⚠️ Phone access is on but couldn't start. Check the log."} ${p.sessions ? `${p.sessions} phone(s) signed in.` : ""}<br>
      ${tail ? `Away from home (Tailscale): <code>${esc(p.tailscale_urls[0])}</code><br>or <code>${esc(p.magicdns_url)}</code><br>` : `<b>Tailscale isn't running on this PC</b>, so these addresses only work on your home Wi-Fi.<br>`}
      ${p.lan_urls.length ? `On home Wi-Fi: <code>${esc(p.lan_urls[0])}</code>` : ""}
      <ol><li>Scan the code with your iPhone camera (Tailscale on, if you're away).</li><li>Sign in with your phone password.</li><li>In Safari, tap Share → <b>Add to Home Screen</b> to get a HomeHub icon.</li></ol></div></div>`;
}
$("#phSave").onclick = async () => {
  const pw = $("#phPass").value; if (pw.length < 8) return toast("Use at least 8 characters.", true);
  try { await api("/api/phone", { password: pw }); $("#phPass").value = ""; toast("Phone password saved. Phones must sign in again."); } catch (e) { toast(e.message, true); }
  loadPhone();
};
$("#phToggle").onclick = async () => {
  try { await api("/api/phone", { enabled: !state.phone.enabled }); } catch (e) { toast(e.message, true); }
  loadPhone();
};
$("#phSignOut").onclick = async () => { await api("/api/phone", { sign_out_all: true }); toast("All phones signed out"); loadPhone(); };

function fillSettings() {
  loadPhone();
  const s = state.status.settings || {};
  $("#setUser").value = s.tplink_username || "";
  $("#setPass").value = "";
  $("#pwState").textContent = s.tplink_password_set ? "(saved)" : "(not set)";
  $("#setHosts").value = (s.kasa_hosts || []).join("\n");
  $("#setDays").value = s.clip_days || 7;
  $("#setKasaPoll").value = s.kasa_poll_seconds || 5;
  $("#setBlinkPoll").value = s.blink_refresh_seconds || 30;
  $("#setRouterHost").value = s.router_host || "";
  $("#setRouterPass").value = "";
  $("#routerPwState").textContent = s.router_password_set ? "(saved)" : "(not set)";
  $("#blinkSetState").textContent = state.blink.state === "ready" ? "Signed in to Blink." : "Not signed in. Sign in from the Cameras page.";
}
async function saveSettings(body, msg) {
  try { state.status.settings = await api("/api/settings", body); fillSettings(); toast(msg || "Saved"); }
  catch (e) { toast(e.message, true); }
}
$("#saveKasa").onclick = () => { saveSettings({ tplink_username: $("#setUser").value.trim(), tplink_password: $("#setPass").value, kasa_hosts: $("#setHosts").value }, "Saved. Rescanning for lights…"); state.discovering = true; setTimeout(loadLights, 7000); };
$("#saveRouter").onclick = async () => {
  $("#saveRouter").disabled = true; $("#saveRouter").innerHTML = '<span class="spin"></span> Connecting…';
  await saveSettings({ router_host: $("#setRouterHost").value.trim() || "192.168.0.1", router_password: $("#setRouterPass").value }, "Saved");
  $("#saveRouter").disabled = false; $("#saveRouter").textContent = "Save and connect";
  await loadRouter(); if (state.router.error) toast(state.router.error, true); else if (state.router.data) toast("Connected to your router");
};
$("#clearPass").onclick = () => saveSettings({ clear_tplink_password: true }, "Password removed");
$("#saveBlink").onclick = () => { saveSettings({ clip_days: +$("#setDays").value || 7 }); state.clips = []; };
$("#saveRates").onclick = () => saveSettings({ kasa_poll_seconds: +$("#setKasaPoll").value || 5, blink_refresh_seconds: +$("#setBlinkPoll").value || 30 });
$("#blinkLogout").onclick = async () => { state.blink = await api("/api/blink/logout", {}); state.cameras = []; state.clips = []; fillSettings(); renderCameras(); renderOverview(); toast("Signed out of Blink"); };

/* ---------------- small dialogs (in place of window.confirm/prompt) ---------------- */
function ask(msg, { input = null, ok = "OK", danger = false } = {}) {
  return new Promise(resolve => {
    $("#dlgMsg").textContent = msg;
    const inp = $("#dlgInput"); inp.hidden = input === null; inp.value = input ?? "";
    const yes = $("#dlgYes"); yes.textContent = ok; yes.className = "btn " + (danger ? "danger" : "primary");
    $("#dlg").hidden = false; (input !== null ? inp : yes).focus();
    const done = v => { $("#dlg").hidden = true; yes.onclick = $("#dlgNo").onclick = inp.onkeydown = null; resolve(v); };
    yes.onclick = () => done(input !== null ? inp.value : true);
    $("#dlgNo").onclick = () => done(input !== null ? null : false);
    inp.onkeydown = e => { if (e.key === "Enter") yes.click(); if (e.key === "Escape") $("#dlgNo").click(); };
  });
}

/* ---------------- TVs ---------------- */
let tvSelected = null;
async function loadTvs() {
  try { state.tv = await api("/api/tvs"); renderTvs(); renderOverview(); } catch { /* ignore */ }
}
function renderTvs() {
  const T2 = state.tv;
  $("#tvSub").textContent = T2.tvs.length ? `${T2.tvs.length} TVs · ${T2.tvs.filter(t => t.on).length} on` : "";
  renderTvPair();
  if (document.activeElement && document.activeElement.matches(".tv-type input")) return;
  $("#tvGrid").innerHTML = T2.tvs.length ? T2.tvs.map(tvCard).join("") : (T2.pairing ? "" : '<div class="empty">No TVs yet. Click <b>Add a TV</b> to pair one. Both Google TVs should show up automatically.</div>');
}
function tvCard(t) {
  const app = state.tv.apps.find(a => a.name === t.app_name);
  const color = app ? app.color : "#5aa9f5";
  const status = !t.available ? (t.needs_pairing ? "Needs pairing" : "Not connected") : t.on ? (t.app_name || "On") : "Off";
  const vol = t.volume != null ? `<div class="vol"><span>${t.muted ? "🔇" : "🔊"}</span><div class="vol-bar"><div style="width:${Math.round(100 * t.volume / (t.volume_max || 100))}%"></div></div><span>${t.volume}</span></div>` : "";
  return `<div class="tv ${t.on ? "on" : "off"}" data-tv="${esc(t.id)}" tabindex="0" style="--app:${color}">
    <div class="tv-top"><div class="tv-screen">${t.on ? esc((t.app_name || "On").slice(0, 14)) : "off"}</div>
      <div class="tv-title"><div class="tv-name">${esc(t.name)}</div><div class="tv-now">${esc(status)}${t.model ? " · " + esc(t.model) : ""}</div></div>
      <button class="power" data-key="POWER" title="Power">⏻</button></div>
    ${t.available ? `<div class="tv-body">
      <div class="dpad"><span></span><button data-key="DPAD_UP">▲</button><span></span>
        <button data-key="DPAD_LEFT">◀</button><button class="ok" data-key="DPAD_CENTER">OK</button><button data-key="DPAD_RIGHT">▶</button>
        <button data-key="BACK" title="Back">↩</button><button data-key="DPAD_DOWN">▼</button><button data-key="HOME" title="Home">⌂</button></div>
      <div>
        ${vol}
        <div class="tv-row"><button class="btn" data-key="VOLUME_DOWN">Vol −</button><button class="btn" data-key="VOLUME_UP">Vol +</button><button class="btn" data-key="VOLUME_MUTE">Mute</button></div>
        <div class="tv-row"><button class="btn" data-key="MEDIA_PREVIOUS">⏮</button><button class="btn" data-key="MEDIA_PLAY_PAUSE">⏯</button><button class="btn" data-key="MEDIA_NEXT">⏭</button><button class="btn" data-key="TV_INPUT">Input</button><button class="btn" data-key="SETTINGS">⚙</button></div>
        <div class="apps">${state.tv.apps.map(a => `<button class="app" style="--app:${a.color}" data-app="${a.id}">${esc(a.name)}</button>`).join("")}</div>
      </div></div>
      <div class="tv-type"><input placeholder="Type on the TV (search boxes)" data-type><button class="btn" data-send>Send</button></div>` : `<p class="hint" style="margin:14px 0 0">${esc(t.error || "")}</p>${t.needs_pairing ? `<button class="btn primary" data-repair="${esc(t.host)}">Pair again</button>` : ""}`}
    <div class="tv-foot"><span class="kbd-hint">${t.available ? "Tip: click this card, then use the arrow keys, Enter and Backspace." : ""}</span>
      <span><button class="icon-btn" data-rename title="Rename">✎</button><button class="icon-btn" data-remove title="Remove">🗑</button></span></div></div>`;
}
async function tvSend(id, body) {
  try { state.tv = await api(`/api/tvs/${enc(id)}`, body); renderTvs(); renderOverview(); }
  catch (e) { toast(e.message, true); }
}
$("#tvGrid").addEventListener("click", async e => {
  const card = e.target.closest(".tv"); if (!card) return;
  const id = card.dataset.tv; tvSelected = id;
  const k = e.target.closest("[data-key]"), a = e.target.closest("[data-app]");
  if (k) tvSend(id, { key: k.dataset.key });
  else if (a) tvSend(id, { app: a.dataset.app });
  else if (e.target.closest("[data-send]")) { const i = $("[data-type]", card); if (i.value) { tvSend(id, { text: i.value }); i.value = ""; } }
  else if (e.target.closest("[data-rename]")) { const t = state.tv.tvs.find(x => x.id === id); const n = await ask("Name for this TV", { input: t.name, ok: "Save" }); if (n) tvSend(id, { rename: n }); }
  else if (e.target.closest("[data-remove]")) { if (await ask("Remove this TV from HomeHub? You can pair it again later.", { ok: "Remove", danger: true })) tvSend(id, { remove: true }); }
  else if (e.target.closest("[data-repair]")) startPair(e.target.closest("[data-repair]").dataset.repair);
});
$("#tvGrid").addEventListener("keydown", e => {
  const card = e.target.closest(".tv"); if (!card || e.target.matches("input")) return;
  const map = { ArrowUp: "DPAD_UP", ArrowDown: "DPAD_DOWN", ArrowLeft: "DPAD_LEFT", ArrowRight: "DPAD_RIGHT", Enter: "DPAD_CENTER", Backspace: "BACK", Escape: "BACK", " ": "MEDIA_PLAY_PAUSE", "+": "VOLUME_UP", "=": "VOLUME_UP", "-": "VOLUME_DOWN", m: "VOLUME_MUTE", h: "HOME" };
  if (map[e.key] && !e.target.closest("button")) { e.preventDefault(); tvSend(card.dataset.tv, { key: map[e.key] }); }
});
$("#tvGrid").addEventListener("keydown", e => { if (e.target.matches("[data-type]") && e.key === "Enter") $("[data-send]", e.target.closest(".tv")).click(); });

let pairOpen = false;
$("#tvAdd").onclick = () => { pairOpen = !pairOpen; renderTvPair(); };
function renderTvPair() {
  const box = $("#tvPair"), T2 = state.tv;
  if (T2.pairing) {
    if (box.dataset.mode === "code") return;
    box.dataset.mode = "code";
    box.innerHTML = `<div class="panel login"><h3>Enter the code on your TV</h3><p class="hint">Your TV is showing a 6-character code now.</p>
      <label>Code<input id="tvCode" maxlength="6" style="text-transform:uppercase;letter-spacing:.3em;font-size:18px"></label>
      <div class="row"><button class="btn primary" id="tvCodeGo">Pair</button><button class="btn ghost" id="tvCodeCancel">Cancel</button></div></div>`;
    $("#tvCode").focus();
    $("#tvCode").addEventListener("keydown", e => { if (e.key === "Enter") $("#tvCodeGo").click(); });
    $("#tvCodeGo").onclick = async () => {
      $("#tvCodeGo").disabled = true;
      try { await api("/api/tvs/pair/finish", { code: $("#tvCode").value }); toast("TV paired!"); pairOpen = false; }
      catch (e) { toast(e.message, true); $("#tvCodeGo").disabled = false; return; }
      box.dataset.mode = ""; loadTvs();
    };
    $("#tvCodeCancel").onclick = async () => { await api("/api/tvs/pair/cancel", {}); box.dataset.mode = ""; pairOpen = false; loadTvs(); };
    return;
  }
  if (!pairOpen && T2.tvs.length) { box.innerHTML = ""; box.dataset.mode = ""; return; }
  if (box.dataset.mode === "list" && box.dataset.n === String(T2.discovered.length)) return;
  box.dataset.mode = "list"; box.dataset.n = String(T2.discovered.length);
  box.innerHTML = `<div class="panel"><h3>Add a TV</h3>
    <p class="hint">Turn the TV on first. ${T2.discovered.length ? "These Google TVs were found on your network:" : "Searching your network… If your TV doesn't appear, enter its IP address. You'll find it on the TV under Settings → Network & Internet."}</p>
    <div class="row" style="margin-bottom:12px">${T2.discovered.map(d => `<button class="btn" data-pair="${esc(d.host)}">📺 ${esc(d.name)} <span class="muted">${esc(d.host)}</span></button>`).join("")}</div>
    <div class="row"><input id="tvIp" placeholder="TV IP address, e.g. 192.168.0.112" style="width:280px"><button class="btn primary" id="tvIpGo">Pair</button></div></div>`;
  $$("[data-pair]", box).forEach(b => b.onclick = () => startPair(b.dataset.pair));
  $("#tvIpGo").onclick = () => $("#tvIp").value.trim() && startPair($("#tvIp").value.trim());
}
async function startPair(host) {
  try { await api("/api/tvs/pair/start", { host }); show("tvs"); await loadTvs(); }
  catch (e) { toast(e.message, true); }
}

/* ---------------- network ---------------- */
async function loadRouter(refresh) {
  try { state.router = await api("/api/router" + (refresh ? "?refresh=1" : "")); renderRouter(); renderOverview(); } catch { /* ignore */ }
}
const fmtRate = b => b == null ? "–" : b >= 1e6 ? (b / 1e6).toFixed(1) + " MB/s" : b >= 1e3 ? Math.round(b / 1e3) + " KB/s" : b + " B/s";
function fmtDur(sec) { if (sec == null) return "–"; const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60); return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`; }
const pct = v => v == null ? "–" : Math.round((v <= 1 ? v * 100 : v)) + "%";
function sigBars(dbm) {
  if (dbm == null) return "";
  const n = dbm > -50 ? 4 : dbm > -60 ? 3 : dbm > -70 ? 2 : 1;
  return `<span class="sig" title="${dbm} dBm">${[4, 7, 10, 14].map((h, i) => `<i class="${i < n ? "on" : ""}" style="height:${h}px"></i>`).join("")}</span>`;
}
function renderRouter() {
  const R = state.router, d = R.data;
  if (!R.configured) {
    $("#netSetup").innerHTML = `<div class="panel"><h3>Connect your router</h3><p class="hint">Add your router's address and local admin password in <a href="#" onclick="show('settings');return false">Settings → Router</a>.</p></div>`;
    $("#netStats").innerHTML = ""; $("#netDevices").innerHTML = ""; $("#netToolbar").hidden = true; $("#netActions").innerHTML = ""; $("#netSub").textContent = "";
    return;
  }
  $("#netSetup").innerHTML = R.error ? `<div class="notice bad">${esc(R.error)}</div>` : "";
  if (!d) { $("#netStats").innerHTML = ""; $("#netDevices").innerHTML = R.error ? "" : '<div class="empty"><span class="spin"></span> Reading your router…</div>'; return; }
  $("#netSub").textContent = `${d.clients_total} devices connected · WAN ${d.wan_ip || "–"}` + (R.updated_at ? ` · updated ${timeAgo(new Date(R.updated_at * 1000).toISOString())}` : "");
  const g = d.guest_on;
  $("#netActions").innerHTML = (g !== null ? `<button class="btn ${g ? "primary" : ""}" id="guestBtn">Guest Wi-Fi: ${g ? "On" : "Off"}</button>` : "") +
    `<button class="btn" id="netRefresh">Refresh</button><button class="btn danger" id="netReboot">Restart router</button>`;
  $("#netStats").innerHTML = [
    [d.internet === "connected" ? "Online" : (d.internet || "–"), "internet"],
    [`${fmtRate(d.down)} ↓`, `${fmtRate(d.up)} ↑ right now`],
    [d.clients_total, `${d.wifi_total} Wi-Fi · ${d.wired_total} wired · ${d.guest_total} guest`],
    [fmtDur(d.uptime), "connection uptime"],
    [`${pct(d.cpu)} / ${pct(d.mem)}`, "router CPU / memory"],
  ].map(([n, l]) => `<div class="stat"><div class="stat-num" style="font-size:22px">${esc(n)}</div><div class="stat-label">${esc(l)}</div></div>`).join("");
  $("#netToolbar").hidden = false;
  if (!state.fw) { state.fw = { loading: true }; loadFirmware(); } else if (!state.fw.loading) renderFirmware();
  const gb = $("#guestBtn"); if (gb) gb.onclick = async () => { gb.disabled = true; gb.innerHTML = '<span class="spin"></span>'; try { state.router = await api("/api/router/guest", { enable: !g }); toast(`Guest Wi-Fi ${!g ? "on" : "off"}`); } catch (e) { toast(e.message, true); } renderRouter(); };
  $("#netRefresh").onclick = () => loadRouter(true);
  $("#netReboot").onclick = async () => { if (!await ask("Restart the router? Everything in the house loses internet for about 2 minutes, including this PC if it's on Wi-Fi.", { ok: "Restart", danger: true })) return; try { state.router = await api("/api/router/reboot", {}); toast("Router restarting…"); } catch (e) { toast(e.message, true); } renderRouter(); };
  renderDevices();
}
function renderDevices() {
  const d = state.router.data; if (!d) return;
  if (document.activeElement && document.activeElement.matches("#netDevices input")) return;
  const q = $("#netSearch").value.toLowerCase(), f = $("#netFilter").value;
  const list = d.devices.filter(x => (!q || [x.name, x.ip, x.mac, x.hostname].join(" ").toLowerCase().includes(q)) &&
    (!f || (f === "online" && x.active) || (f === "wifi" && !x.wired && !x.guest) || (f === "wired" && x.wired) || (f === "guest" && x.guest) || (f === "new" && x.new) || (f === "blocked" && x.blocked)));
  $("#netDevices").innerHTML = list.length ? `<table class="dev-table"><thead><tr><th>Device</th><th>Connection</th><th>IP / MAC</th><th>Traffic</th><th>Connected</th><th></th></tr></thead><tbody>
    ${list.map(x => `<tr class="${x.blocked ? "blocked" : ""}" data-mac="${esc(x.mac)}">
      <td><div class="dev-name">${esc(x.name)}${x.new ? '<span class="tag">NEW</span>' : ""}${x.guest ? '<span class="tag blue">GUEST</span>' : ""}${x.blocked ? '<span class="tag red">BLOCKED</span>' : ""}<button class="icon-btn" data-rn title="Rename">✎</button></div>${x.hostname && x.hostname !== x.name ? `<div class="dev-sub">${esc(x.hostname)}</div>` : ""}</td>
      <td>${sigBars(x.signal)}${esc(x.band_label)}</td>
      <td><div>${esc(x.ip)}</div><div class="dev-sub">${esc(x.mac)}</div></td>
      <td class="dev-sub">${fmtRate(x.down)} ↓<br>${fmtRate(x.up)} ↑</td>
      <td class="dev-sub">${fmtDur(x.online_time)}</td>
      <td><button class="btn sm ${x.blocked ? "" : "danger"}" data-block="${x.blocked ? 0 : 1}">${x.blocked ? "Unblock" : "Block"}</button></td></tr>`).join("")}</tbody></table>`
    : '<div class="empty">No devices match.</div>';
}
$("#netSearch").addEventListener("input", renderDevices);
$("#netFilter").addEventListener("change", renderDevices);
$("#netDevices").addEventListener("click", async e => {
  const row = e.target.closest("tr[data-mac]"); if (!row) return;
  const dev = state.router.data.devices.find(x => x.mac === row.dataset.mac);
  const b = e.target.closest("[data-block]");
  if (b) {
    const block = b.dataset.block === "1";
    if (block && !await ask(`Block ${dev.name} from your network? It loses internet until you unblock it.`, { ok: "Block", danger: true })) return;
    b.disabled = true; b.innerHTML = '<span class="spin"></span>';
    try { state.router = await api("/api/router/block", { mac: dev.mac, block, name: dev.name }); toast(block ? `${dev.name} blocked` : `${dev.name} unblocked`); }
    catch (err) { toast(err.message, true); }
    renderRouter();
  }
  if (e.target.closest("[data-rn]")) {
    const n = await ask("Name for this device", { input: dev.name, ok: "Save" });
    if (n != null) { state.router = await api("/api/router/rename", { mac: dev.mac, name: n }); renderRouter(); }
  }
});

/* ---------------- weather ---------------- */
async function loadWeather(force) {
  try { state.weather = await api("/api/weather" + (force ? "?force=1" : "")); renderWeather(); } catch { /* ignore */ }
}
function renderWeather() {
  const w = state.weather, box = $("#weather");
  if (!w) return;
  if (!w.configured) { box.innerHTML = '<button class="wx-empty" id="wxSet">☀️ Add your weather: set your city or ZIP</button>'; $("#wxSet").onclick = pickWeather; return; }
  if (w.error && w.temp == null) { box.innerHTML = `<button class="wx-empty" id="wxSet">${esc(w.error)} (${esc(w.location)})</button>`; $("#wxSet").onclick = pickWeather; return; }
  const dayName = (iso, i) => i === 0 ? "Today" : new Date(iso + "T12:00").toLocaleDateString(undefined, { weekday: "short" });
  box.innerHTML = `<div class="wx" id="wxBox" title="${esc(w.label || w.location)}. Click to change">
    <div class="wx-now"><span class="wx-icon">${w.icon}</span><span class="wx-temp">${w.temp}°</span>
      <div><div class="wx-cond">${esc(w.condition)}</div><div class="wx-meta">${esc(w.location)} · Feels ${w.feels}° · ${w.wind} mph</div></div></div>
    <div class="wx-days">${w.days.slice(0, 5).map((d, i) => `<div class="wx-day" title="${esc(d.label)}${d.rain >= 20 ? ` · ${d.rain}% chance of rain` : ""}">${dayName(d.date, i)}<span class="i">${d.icon}</span><b>${d.hi}° <span class="muted">${d.lo}°</span></b></div>`).join("")}</div></div>`;
  $("#wxBox").onclick = pickWeather;
}
async function pickWeather() {
  const q = await ask("Your city or ZIP code for weather:", { input: state.weather?.location || "", ok: "Search" });
  if (!q) return;
  let res;
  try { res = (await api("/api/weather/search", { q })).results; } catch (e) { toast(e.message, true); return; }
  if (!res.length) { toast("Couldn't find that place. Try your city name.", true); return; }
  const choose = async loc => { state.weather = await api("/api/weather/location", loc); renderWeather(); $("#modal").hidden = true; };
  if (res.length === 1) return choose(res[0]);
  openModal("Which one?", "", `<div class="panel" style="margin:0;width:100%;max-width:none"><div class="wx-pick">${res.map((r, i) => `<button class="btn" data-i="${i}">${esc(r.label)}</button>`).join("")}</div></div>`, "");
  $("#modalBody").style.background = "var(--panel)";
  $$("[data-i]", $("#modalBody")).forEach(b => b.onclick = () => { $("#modalBody").style.background = ""; choose(res[+b.dataset.i]); });
}

/* ---------------- router firmware ---------------- */
async function loadFirmware(force) {
  if (!state.router.configured || !state.router.data) return;
  try { state.fw = await api("/api/router/firmware" + (force ? "?force=1" : "")); } catch (e) { state.fw = { error: e.message }; }
  renderFirmware();
}
function renderFirmware() {
  const box = $("#netFw"), f = state.fw;
  if (!f || !state.router.data) { box.hidden = true; return; }
  box.hidden = false;
  if (f.error) { box.className = "fw"; box.innerHTML = `<span class="fw-ico">🧩</span><div class="fw-text"><div class="fw-title">Firmware</div><div class="fw-sub">${esc(f.error)}</div></div><button class="btn" id="fwOpen">Open router update page</button>`; }
  else {
    const inst = (f.installed || "").replace(/\s*rel\..*$/, "");
    const up = f.update_available;
    box.className = "fw" + (up ? " update" : "");
    const status = up ? `Update available: <b>${esc(f.latest)}</b> (released ${esc(f.latest_build)})` : up === false ? "Your firmware is up to date ✓" : esc(f.check_error || "Couldn't check for updates");
    box.innerHTML = `<span class="fw-ico">${up ? "⬆️" : "🧩"}</span>
      <div class="fw-text"><div class="fw-title">${esc(f.model || "Router")} firmware ${esc(inst)}</div><div class="fw-sub">${status}</div></div>
      <button class="btn ghost" id="fwCheck">Check again</button>
      <button class="btn ${up ? "primary" : ""}" id="fwOpen">${up ? "Update firmware" : "Router update page"}</button>`;
    $("#fwCheck").onclick = async () => { $("#fwCheck").innerHTML = '<span class="spin"></span>'; await loadFirmware(true); toast(state.fw.update_available ? "An update is available" : "Checked"); };
  }
  $("#fwOpen").onclick = async () => {
    const ok = await ask("HomeHub will open your router's admin page in your browser. Sign in, go to Advanced → System → Firmware Update, and click the online update button. The router downloads and installs the update itself. It takes about 3–5 minutes, and the internet drops while it restarts. Don't unplug the router during the update.", { ok: "Open router page" });
    if (ok) { await api("/api/router/firmware/open", {}); toast("Opened your router's admin page"); }
  };
}

/* ---------------- modal ---------------- */
let onModalClose = null;
function openModal(title, meta, body, foot, onClose) {
  $("#modalTitle").textContent = title; $("#modalMeta").textContent = meta;
  $("#modalBody").innerHTML = body; $("#modalFoot").innerHTML = foot;
  onModalClose = onClose || null; $("#modal").hidden = false;
}
function closeModal() {
  const v = $("#clipVid"); if (v) { v.pause(); v.removeAttribute("src"); v.load(); }
  if (onModalClose) onModalClose();
  onModalClose = null; $("#modal").hidden = true; $("#modalBody").innerHTML = "";
}
$("#modalClose").onclick = closeModal;
$("#modal").addEventListener("click", e => { if (e.target.id === "modal") closeModal(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#modal").hidden) closeModal(); });

/* ---------------- time formatting ---------------- */
function fmtTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit", month: "short", day: "numeric" });
}
function timeAgo(iso) {
  const s = (Date.now() - new Date(iso)) / 1000;
  if (isNaN(s)) return "";
  if (s < 60) return "just now"; if (s < 3600) return Math.round(s / 60) + "m ago";
  if (s < 86400) return Math.round(s / 3600) + "h ago"; return Math.round(s / 86400) + "d ago";
}

/* ---------------- boot & polling ---------------- */
async function loadStatus() {
  try {
    state.status = await api("/api/status");
    const prev = state.blink.state;
    state.blink = state.status.blink;
    $("#demoBadge").hidden = !state.status.demo;
    renderLocks();
    if (prev !== state.blink.state) { renderCameras(); if (state.blink.state === "ready") { loadCameras(); loadClips(); } }
  } catch (e) { /* ignore */ }
}
(async () => {
  await loadStatus();
  loadLights(); loadCameras();
  if (state.blink.state === "ready") loadClips();
  loadTvs(); loadRouter(); loadWeather();
  setInterval(() => loadWeather(), 15 * 60000);
  setInterval(loadLights, 4000);
  setInterval(() => { if (state.view === "tvs" || state.view === "overview") loadTvs(); }, 3000);
  setInterval(() => loadRouter(), 30000);
  setInterval(loadStatus, 10000);
  setInterval(() => { if (state.blink.state === "ready") { snapVersion = Date.now(); loadCameras(); } }, 60000);
  setInterval(() => { if (state.blink.state === "ready") loadClips(); }, 120000);
})();
