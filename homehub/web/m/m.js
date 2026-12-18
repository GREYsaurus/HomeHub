/* HomeHub phone app */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const enc = encodeURIComponent;
const S = { tab: "home", lights: [], open: null, cams: [], systems: [], blink: {}, clips: [], tv: { tvs: [], apps: [] }, tvSel: null, router: {}, weather: null, camSeg: "live" };

async function api(path, body, method) {
  let res;
  try {
    res = await fetch(path, {
      method: method || (body !== undefined ? "POST" : "GET"),
      headers: { "Content-Type": "application/json", "X-HomeHub": "1" },
      credentials: "same-origin",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (e) { setConn(false); throw new Error("Can't reach HomeHub. Is your PC on and Tailscale connected?"); }
  setConn(true);
  if (res.status === 401) { showLogin(); throw new Error("Please sign in"); }
  let data = null; try { data = await res.json(); } catch { /* not json */ }
  if (!res.ok) throw new Error((data && data.error) || `Something went wrong (${res.status})`);
  return data;
}
function setConn(ok) { $("#conn").classList.toggle("bad", !ok); }
function toast(msg, bad) { const t = $("#toast"); t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 3200); }
function ask(msg, ok = "OK", danger = false) {
  return new Promise(res => {
    $("#dlgMsg").textContent = msg; const y = $("#dlgYes"); y.textContent = ok; y.className = "btn " + (danger ? "danger" : "primary");
    $("#dlg").hidden = $("#dlgBg").hidden = false;
    const done = v => { $("#dlg").hidden = $("#dlgBg").hidden = true; res(v); };
    y.onclick = () => done(true); $("#dlgNo").onclick = $("#dlgBg").onclick = () => done(false);
  });
}

/* ---------- sign in ---------- */
function showLogin() { $("#app").hidden = true; $("#login").hidden = false; setTimeout(() => $("#pw").focus(), 100); }
async function doLogin() {
  $("#pwErr").textContent = ""; $("#pwGo").disabled = true; $("#pwGo").innerHTML = '<span class="spin"></span>';
  try {
    const r = await fetch("/m/login", { method: "POST", headers: { "Content-Type": "application/json", "X-HomeHub": "1" }, body: JSON.stringify({ password: $("#pw").value }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "Couldn't sign in");
    $("#pw").value = ""; start();
  } catch (e) { $("#pwErr").textContent = e.message; }
  $("#pwGo").disabled = false; $("#pwGo").textContent = "Sign in";
}
$("#pwGo").onclick = doLogin;
$("#pw").addEventListener("keydown", e => e.key === "Enter" && doLogin());

/* ---------- tabs ---------- */
const TITLES = { home: "Home", lights: "Lights", cams: "Cameras", tvs: "TVs", net: "Network" };
$$("#tabs [data-tab]").forEach(b => b.onclick = () => go(b.dataset.tab));
function go(tab) {
  S.tab = tab;
  $$("#tabs [data-tab]").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  $$(".tab").forEach(t => t.classList.toggle("on", t.id === "t-" + tab));
  $("#title").textContent = tab === "home" ? greeting() : TITLES[tab];
  window.scrollTo(0, 0);
  refresh();
}
function greeting() { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; }
$("#refresh").onclick = () => { $("#refresh").innerHTML = '<span class="spin"></span>'; refresh(true).finally(() => $("#refresh").textContent = "↻"); };
$("#menu").onclick = async () => {
  if (await ask("Sign out of HomeHub on this phone?", "Sign out", true)) { await fetch("/m/logout", { method: "POST", headers: { "X-HomeHub": "1" } }); showLogin(); }
};

async function refresh(force) {
  const t = S.tab, jobs = [];
  if (t === "home") jobs.push(loadWeather(), loadLights(), loadCams(), loadRouter(), loadTvs(), loadClips());
  if (t === "lights") jobs.push(loadLights());
  if (t === "cams") jobs.push(loadCams(force), S.camSeg === "clips" ? loadClips(force) : null);
  if (t === "tvs") jobs.push(loadTvs());
  if (t === "net") jobs.push(loadRouter(force));
  await Promise.allSettled(jobs);
}

/* ---------- colors ---------- */
function hexToHsv(hex) { const n = parseInt(hex.slice(1), 16), r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255; const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn; let h = 0; if (d) h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4; return { h: Math.round((h * 60 + 360) % 360), s: Math.round(mx ? d / mx * 100 : 0), v: Math.round(mx * 100) }; }
function kelvinToHex(k) { const t = k / 100; const r = t <= 66 ? 255 : 329.7 * Math.pow(t - 60, -0.1332), g = t <= 66 ? 99.47 * Math.log(t) - 161.1 : 288.1 * Math.pow(t - 60, -0.0755), b = t >= 66 ? 255 : t <= 19 ? 0 : 138.5 * Math.log(t - 10) - 305; const c = x => Math.max(0, Math.min(255, Math.round(x))).toString(16).padStart(2, "0"); return "#" + c(r) + c(g) + c(b); }
const glow = l => l.color && l.color.s > 5 ? l.color.hex : l.color_temp ? kelvinToHex(l.color_temp) : "#f5b041";
const SW = ["#ff9a3c", "#ffd27a", "#ffffff", "#ff4d4d", "#4d7cff", "#9b4dff", "#3cff8a"];

/* ---------- weather ---------- */
async function loadWeather() { try { S.weather = await api("/api/weather"); renderWeather(); } catch { /* ignore */ } }
function renderWeather() {
  const w = S.weather, el = $("#wx");
  if (!w || !w.configured || w.temp == null) { el.innerHTML = `<span class="wx-icon">🌤️</span><div class="muted">Set your weather location in HomeHub on your PC.</div>`; return; }
  const dn = (iso, i) => i === 0 ? "Today" : new Date(iso + "T12:00").toLocaleDateString(undefined, { weekday: "short" });
  el.innerHTML = `<span class="wx-icon">${w.icon}</span><div><div class="wx-temp">${w.temp}°</div><div class="muted">${esc(w.condition)} · ${esc(w.location)}</div></div>
    <div class="wx-days">${w.days.slice(0, 5).map((d, i) => `<div class="wx-day">${dn(d.date, i)}<i>${d.icon}</i><b>${d.hi}°</b>${d.lo}°</div>`).join("")}</div>`;
}

/* ---------- lights ---------- */
async function loadLights() { try { S.lights = (await api("/api/lights")).lights; renderLights(); renderHome(); } catch { /* ignore */ } }
function renderLights() {
  if (document.activeElement && document.activeElement.type === "range") return;
  const rooms = {}; S.lights.forEach(l => (rooms[l.room || "Other"] ||= []).push(l));
  $("#lightList").innerHTML = S.lights.length ? Object.entries(rooms).map(([room, ls]) => `<h2>${esc(room)}</h2><div class="light-room-grid">${ls.map(lightCard).join("")}</div>`).join("") : '<div class="empty">No lights found.</div>';
}
function lightCard(l) {
  const open = S.open === l.id, more = [];
  if (open && l.brightness != null) more.push(`<input type="range" min="1" max="100" value="${l.brightness}" data-bri>`);
  if (open && l.color) more.push(`<div class="swatches">${SW.map(c => `<button class="sw" style="background:${c}" data-sw="${c}"></button>`).join("")}</div>`);
  if (open && l.color_temp_range) more.push(`<input type="range" min="${l.color_temp_range[0]}" max="${l.color_temp_range[1]}" step="100" value="${l.color_temp || l.color_temp_range[0]}" data-ct>`);
  const sub = l.on ? (l.brightness != null ? `${l.brightness}%` : "On") : "Off";
  return `<div class="light ${l.on ? "on" : ""}" style="--glow:${glow(l)}" data-id="${esc(l.id)}">
    <div class="light-row" data-expand><div class="bulb">💡</div><div class="lname"><b>${esc(l.name)}</b><span>${sub}${(l.brightness != null || l.color) ? (open ? " · tap to close" : " · tap for more") : ""}</span></div><button class="toggle ${l.on ? "on" : ""}" data-toggle></button></div>
    ${more.length ? `<div class="light-more">${more.join("")}</div>` : ""}</div>`;
}
async function setLight(id, body) {
  try { const u = await api(`/api/lights/${enc(id)}`, body); const i = S.lights.findIndex(x => x.id === id); if (i >= 0) S.lights[i] = u; renderLights(); renderHome(); }
  catch (e) { toast(e.message, true); }
}
$("#lightList").addEventListener("click", e => {
  const c = e.target.closest(".light"); if (!c) return; const id = c.dataset.id, l = S.lights.find(x => x.id === id);
  if (e.target.closest("[data-toggle]")) return setLight(id, { on: !l.on });
  if (e.target.dataset.sw) return setLight(id, { on: true, color: hexToHsv(e.target.dataset.sw) });
  if (e.target.closest("[data-expand]") && (l.brightness != null || l.color)) { S.open = S.open === id ? null : id; renderLights(); }
});
$("#lightList").addEventListener("change", e => {
  const id = e.target.closest(".light")?.dataset.id; if (!id) return;
  if (e.target.matches("[data-bri]")) setLight(id, { on: true, brightness: +e.target.value });
  if (e.target.matches("[data-ct]")) setLight(id, { on: true, color_temp: +e.target.value });
});
$$("#t-lights [data-all]").forEach(b => b.onclick = async () => { try { S.lights = (await api("/api/lights/all", { on: b.dataset.all === "1" })).lights; renderLights(); } catch (e) { toast(e.message, true); } });

/* ---------- cameras ---------- */
let snapV = Date.now();
async function loadCams(force) {
  try { const d = await api("/api/cameras" + (force ? "?refresh=1" : "")); S.cams = d.cameras; S.systems = d.systems; S.blink = d.status; if (force) snapV = Date.now(); renderCams(); renderHome(); } catch { /* ignore */ }
}
function renderCams() {
  const ready = S.blink.state === "ready";
  $("#camSys").innerHTML = ready ? S.systems.map(s => `<div class="sys"><div><b>${esc(s.name)}</b><div class="muted">${s.armed ? "Armed: motion alerts on" : "Disarmed"}</div></div><button class="toggle ${s.armed ? "on" : ""}" data-sys="${esc(s.name)}"></button></div>`).join("") : "";
  $("#camGrid").innerHTML = !ready ? '<div class="empty">Sign in to Blink in HomeHub on your PC first.</div>' :
    S.cams.map(c => `<div class="cam" data-cam="${esc(c.name)}"><div class="cam-img">${c.has_image ? `<img src="/api/cameras/${enc(c.name)}/snapshot.jpg?v=${snapV}" alt="" loading="lazy">` : "No snapshot"}<div class="play">▶</div>${c.motion ? '<span class="badge">Motion</span>' : ""}</div>
      <div class="cam-info"><b>${esc(c.name)}</b><span class="chip ${c.armed ? "good" : ""}">${c.armed ? "Motion on" : "Motion off"}</span></div></div>`).join("");
}
$("#camSys").addEventListener("click", async e => {
  const b = e.target.closest("[data-sys]"); if (!b) return; const s = S.systems.find(x => x.name === b.dataset.sys);
  b.classList.toggle("on");
  try { await api(`/api/systems/${enc(s.name)}/arm`, { armed: !s.armed }); toast(!s.armed ? "Armed" : "Disarmed"); } catch (err) { toast(err.message, true); }
  loadCams();
});
$("#camGrid").addEventListener("click", e => { const c = e.target.closest(".cam"); if (c) openCam(S.cams.find(x => x.name === c.dataset.cam)); });
$$("#camSeg button").forEach(b => b.onclick = () => {
  S.camSeg = b.dataset.seg; $$("#camSeg button").forEach(x => x.classList.toggle("on", x === b));
  $("#camGrid").hidden = $("#camSys").hidden = S.camSeg !== "live"; $("#clipWrap").hidden = S.camSeg !== "clips";
  if (S.camSeg === "clips") loadClips();
});

/* bottom sheet */
let onSheetClose = null;
function openSheet(title, meta, html, closeFn, wide) {
  $("#sheetTitle").textContent = title; $("#sheetMeta").textContent = meta || ""; $("#sheetBody").innerHTML = html;
  $("#sheet").classList.toggle("wide", !!wide);
  $("#sheet").hidden = $("#sheetBg").hidden = false; onSheetClose = closeFn || null;
}
function closeSheet() {
  const v = $("#sheetBody video"); if (v) { v.pause(); v.removeAttribute("src"); v.load(); }
  const i = $("#liveImg"); if (i) i.src = "";
  if (onSheetClose) onSheetClose(); onSheetClose = null;
  $("#sheet").hidden = $("#sheetBg").hidden = true; $("#sheetBody").innerHTML = "";
}
$("#sheetClose").onclick = closeSheet; $("#sheetBg").onclick = closeSheet;

function openCam(c) {
  const wide = window.innerWidth >= 700;
  openSheet(c.name, c.battery ? `Battery ${c.battery}${c.temperature != null ? " · " + c.temperature + "°F" : ""}` : "",
    `<div class="live-box"><img id="liveImg" alt=""><div class="live-msg" id="liveMsg">${c.has_image ? `<img src="/api/cameras/${enc(c.name)}/snapshot.jpg?v=${snapV}" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.35">` : ""}<button class="btn primary" id="goLive" style="position:relative">▶ Watch live</button></div></div>
     <p class="muted" style="margin:8px 2px 0">Live view uses mobile data. Blink ends it after a few minutes.</p>
     <div class="sheet-actions"><button class="btn" id="cSnap">New snapshot</button><button class="btn" id="cArm">${c.armed ? "Turn motion off" : "Turn motion on"}</button><button class="btn" id="cClips" style="grid-column:1/-1">See ${esc(c.name)} clips</button></div>`,
    () => api(`/api/cameras/${enc(c.name)}/live/stop`, {}).catch(() => {}), wide);
  $("#goLive").onclick = () => {
    $("#liveMsg").innerHTML = '<div><span class="spin"></span><br><br>Waking up the camera…</div>';
    const img = $("#liveImg"); img.onload = () => $("#liveMsg") && $("#liveMsg").remove();
    img.src = `/api/cameras/${enc(c.name)}/live?fps=10&w=${wide ? 960 : 640}&x=${Date.now()}`;
  };
  $("#cSnap").onclick = async () => { $("#cSnap").innerHTML = '<span class="spin"></span>'; try { await api(`/api/cameras/${enc(c.name)}/snap`, {}); snapV = Date.now(); toast("New snapshot taken"); } catch (e) { toast(e.message, true); } closeSheet(); loadCams(); };
  $("#cArm").onclick = async () => { try { await api(`/api/cameras/${enc(c.name)}/arm`, { armed: !c.armed }); toast(!c.armed ? "Motion on" : "Motion off"); } catch (e) { toast(e.message, true); } closeSheet(); loadCams(); };
  $("#cClips").onclick = () => { closeSheet(); $("#clipCam").value = c.name; $$("#camSeg button")[1].click(); };
}

/* clips */
async function loadClips(force) {
  if (S.blink.state && S.blink.state !== "ready") return;
  try { S.clips = (await api("/api/clips" + (force ? "?force=1" : ""))).clips; renderClips(); renderHome(); } catch { /* ignore */ }
}
function clipCard(c) {
  const usb = c.source === "usb" && !c.cached;
  return `<div class="clip" data-clip="${esc(c.id)}"><div class="clip-thumb">${usb ? "USB clip" : `<img src="/api/clips/${enc(c.id)}/thumb" loading="lazy" alt="" onerror="this.replaceWith(document.createTextNode('▶'))">`}${c.source === "usb" ? '<span class="tag">USB</span>' : ""}</div>
    <div class="clip-info"><b>${esc(c.camera)}</b><span>${fmtTime(c.created_at)}</span></div></div>`;
}
function renderClips() {
  const sel = $("#clipCam"), cur = sel.value, cams = [...new Set(S.clips.map(c => c.camera))].sort();
  sel.innerHTML = '<option value="">All cameras</option>' + cams.map(c => `<option>${esc(c)}</option>`).join(""); sel.value = cams.includes(cur) ? cur : "";
  const list = S.clips.filter(c => !sel.value || c.camera === sel.value);
  let html = "", last = "";
  for (const c of list) { const d = new Date(c.created_at).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" }); if (d !== last) { html += `<div class="day">${d}</div>`; last = d; } html += clipCard(c); }
  $("#clipGrid").innerHTML = html || '<div class="empty">No clips.</div>';
}
$("#clipCam").onchange = renderClips;
function openClip(c) {
  const usb = c.source === "usb" && !c.cached;
  openSheet(c.camera, fmtTime(c.created_at), `<div class="live-box"><div class="live-msg" id="clipMsg"><div><span class="spin"></span><br><br>${usb ? "Getting the clip from the USB drive… (10–30 s)" : "Loading clip…"}</div></div><video id="clipVid" controls playsinline autoplay style="visibility:hidden"></video></div>`, null, window.innerWidth >= 700);
  const v = $("#clipVid"); v.oncanplay = () => { v.style.visibility = "visible"; $("#clipMsg")?.remove(); c.cached = true; };
  v.onerror = () => { const m = $("#clipMsg"); if (m) m.textContent = "Couldn't play this clip."; };
  v.src = `/api/clips/${enc(c.id)}/video`;
}
document.addEventListener("click", e => { const c = e.target.closest("[data-clip]"); if (c) openClip(S.clips.find(x => x.id === c.dataset.clip)); });

/* ---------- TVs ---------- */
async function loadTvs() { try { S.tv = await api("/api/tvs"); renderTvs(); renderHome(); } catch { /* ignore */ } }
function renderTvs() {
  const tvs = S.tv.tvs;
  if (!tvs.length) { $("#tvSeg").innerHTML = ""; $("#tvPane").innerHTML = '<div class="empty">No TVs paired yet. Pair them in HomeHub on your PC.</div>'; return; }
  if (!tvs.find(t => t.id === S.tvSel)) S.tvSel = tvs[0].id;
  $("#tvSeg").innerHTML = tvs.length > 1 ? tvs.map(t => `<button class="${t.id === S.tvSel ? "on" : ""}" data-tvsel="${esc(t.id)}">${esc(t.name)}${t.on ? " •" : ""}</button>`).join("") : "";
  $("#tvSeg").hidden = tvs.length < 2;
  if (document.activeElement && document.activeElement.matches("#tvType")) return;
  const t = tvs.find(x => x.id === S.tvSel), app = S.tv.apps.find(a => a.name === t.app_name), color = app ? app.color : "#5aa9f5";
  const status = !t.available ? (t.needs_pairing ? "Needs pairing on PC" : "Not connected") : t.on ? (t.app_name || "On") : "Off";
  const vol = t.volume != null ? `<div class="vol">${t.muted ? "🔇" : "🔊"}<div class="vol-bar"><div style="width:${Math.round(100 * t.volume / (t.volume_max || 100))}%"></div></div>${t.volume}</div>` : "";
  $("#tvPane").innerHTML = `<div class="tv-head ${t.on ? "on" : ""}" style="--app:${color}"><div class="tv-screen">${t.on ? esc((t.app_name || "On").slice(0, 12)) : "off"}</div><div><b>${esc(t.name)}</b><div class="muted">${esc(status)}</div></div><button class="power" data-key="POWER">⏻</button></div>
    ${t.available ? `<div class="tv-layout"><div class="remote">
      <div class="dpad"><span></span><button data-key="DPAD_UP">▲</button><span></span><button data-key="DPAD_LEFT">◀</button><button class="ok" data-key="DPAD_CENTER">OK</button><button data-key="DPAD_RIGHT">▶</button><button data-key="BACK">↩</button><button data-key="DPAD_DOWN">▼</button><button data-key="HOME">⌂</button></div>
      ${vol}
      <div class="rrow"><button data-key="VOLUME_DOWN">Vol −</button><button data-key="VOLUME_MUTE">Mute</button><button data-key="VOLUME_UP">Vol +</button></div>
      <div class="rrow"><button data-key="MEDIA_PREVIOUS">⏮</button><button data-key="MEDIA_PLAY_PAUSE">⏯</button><button data-key="MEDIA_NEXT">⏭</button></div></div>
      <div><div class="apps">${S.tv.apps.map(a => `<button class="app" style="--app:${a.color}" data-app="${a.id}">${esc(a.name)}</button>`).join("")}</div>
      <div class="typebox"><input id="tvType" placeholder="Type on the TV"><button class="btn" id="tvSend">Send</button></div></div></div>` : `<div class="empty">${esc(t.error || "This TV isn't connected.")}</div>`}`;
}
async function tvSend(body) { try { S.tv = await api(`/api/tvs/${enc(S.tvSel)}`, body); renderTvs(); } catch (e) { toast(e.message, true); } }
$("#tvSeg").addEventListener("click", e => { const b = e.target.closest("[data-tvsel]"); if (b) { S.tvSel = b.dataset.tvsel; renderTvs(); } });
$("#tvPane").addEventListener("click", e => {
  const k = e.target.closest("[data-key]"), a = e.target.closest("[data-app]");
  if (k) tvSend({ key: k.dataset.key }); else if (a) tvSend({ app: a.dataset.app });
  else if (e.target.id === "tvSend" && $("#tvType").value) { tvSend({ text: $("#tvType").value }); $("#tvType").value = ""; }
});

/* ---------- network ---------- */
async function loadRouter(force) {
  try { S.router = await api("/api/router" + (force ? "?refresh=1" : "")); renderNet(); renderHome(); } catch { /* ignore */ }
  if (S.tab === "net" && S.router.data && !S.fw) { try { S.fw = await api("/api/router/firmware"); renderNet(); } catch { S.fw = {}; } }
}
const fmtRate = b => b == null ? "–" : b >= 1e6 ? (b / 1e6).toFixed(1) + " MB/s" : b >= 1e3 ? Math.round(b / 1e3) + " KB/s" : b + " B/s";
const fmtDur = s => { if (s == null) return "–"; const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`; };
const sig = d => { if (d == null) return ""; const n = d > -50 ? 4 : d > -60 ? 3 : d > -70 ? 2 : 1; return `<span class="sig">${[4, 6, 9, 12].map((h, i) => `<i class="${i < n ? "on" : ""}" style="height:${h}px"></i>`).join("")}</span>`; };
function renderNet() {
  const R = S.router, d = R.data;
  if (!R.configured) { $("#netTiles").innerHTML = '<div class="empty">Set up your router in HomeHub on your PC.</div>'; $("#devList").innerHTML = $("#netActions").innerHTML = $("#fwLine").innerHTML = ""; return; }
  if (!d) { $("#netTiles").innerHTML = `<div class="empty">${esc(R.error || "Reading your router…")}</div>`; return; }
  $("#netTiles").innerHTML = [[d.internet === "connected" ? "Online" : (d.internet || "–"), "Internet"], [d.clients_total, "Devices"], [fmtRate(d.down), "Download now"], [fmtDur(d.uptime), "Uptime"]]
    .map(([b, s]) => `<div class="tile"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("");
  $("#netActions").innerHTML = (d.guest_on !== null ? `<button class="pill-btn ${d.guest_on ? "on" : ""}" id="nGuest">Guest Wi-Fi: ${d.guest_on ? "On" : "Off"}</button>` : "") + `<button class="pill-btn danger" id="nReboot">Restart router</button>`;
  const f = S.fw || {};
  $("#fwLine").innerHTML = f.installed ? (f.update_available ? `Firmware update available: <b>${esc(f.latest)}</b>. Install it from HomeHub on your PC.` : `Firmware ${esc((f.installed || "").split(" ")[0])}${f.update_available === false ? " · up to date" : ""}`) : "";
  const g = $("#nGuest"); if (g) g.onclick = async () => { g.innerHTML = '<span class="spin"></span>'; try { S.router = await api("/api/router/guest", { enable: !d.guest_on }); toast(`Guest Wi-Fi ${!d.guest_on ? "on" : "off"}`); } catch (e) { toast(e.message, true); } renderNet(); renderHome(); };
  $("#nReboot").onclick = async () => { if (!await ask("Restart the router? The house loses internet for about 2 minutes, and HomeHub will be unreachable until it's back.", "Restart", true)) return; try { await api("/api/router/reboot", {}); toast("Router restarting…"); } catch (e) { toast(e.message, true); } };
  renderDevices();
}
function renderDevices() {
  const d = S.router.data; if (!d) return;
  const q = $("#devSearch").value.toLowerCase();
  const list = d.devices.filter(x => !q || [x.name, x.ip, x.mac].join(" ").toLowerCase().includes(q));
  $("#devList").innerHTML = `<div class="dev-grid">${list.map(x => `<div class="dev ${x.blocked ? "blocked" : ""}" data-mac="${esc(x.mac)}"><div class="dev-main"><b>${esc(x.name)}${x.new ? '<span class="tag">NEW</span>' : ""}${x.guest ? '<span class="tag blue">GUEST</span>' : ""}${x.blocked ? '<span class="tag red">BLOCKED</span>' : ""}</b><span>${sig(x.signal)}${esc(x.band_label)} · ${esc(x.ip)}</span></div>
    <button class="pill-btn ${x.blocked ? "" : "danger"}" data-block="${x.blocked ? 0 : 1}">${x.blocked ? "Unblock" : "Block"}</button></div>`).join("")}</div>` || '<div class="empty">No devices.</div>';
}
$("#devSearch").addEventListener("input", renderDevices);
$("#devList").addEventListener("click", async e => {
  const b = e.target.closest("[data-block]"); if (!b) return;
  const dev = S.router.data.devices.find(x => x.mac === b.closest(".dev").dataset.mac), block = b.dataset.block === "1";
  if (block && !await ask(`Block ${dev.name}? It loses internet until you unblock it.`, "Block", true)) return;
  b.innerHTML = '<span class="spin"></span>';
  try { S.router = await api("/api/router/block", { mac: dev.mac, block, name: dev.name }); toast(block ? "Blocked" : "Unblocked"); } catch (err) { toast(err.message, true); }
  renderNet();
});

/* ---------- home ---------- */
function renderHome() {
  const L = S.lights, on = L.filter(l => l.on).length, ready = S.blink.state === "ready";
  const armed = ready && S.systems.length && S.systems.every(s => s.armed);
  $("#qArmTxt").textContent = !ready ? "Blink" : armed ? "Disarm Blink" : "Arm Blink"; $("#qArm").classList.toggle("active", !!armed);
  const d = S.router.data;
  $("#qGuestTxt").textContent = d && d.guest_on !== null ? `Guest Wi-Fi ${d.guest_on ? "on" : "off"}` : "Guest Wi-Fi"; $("#qGuest").classList.toggle("active", !!(d && d.guest_on));
  const tvOn = S.tv.tvs.filter(t => t.on);
  $("#tiles").innerHTML = [
    [L.length ? `${on}/${L.length}` : "–", "lights on", "lights"],
    [ready ? `${S.cams.filter(c => c.online).length}/${S.cams.length}` : "–", ready ? (armed ? "cameras · armed" : "cameras · disarmed") : "cameras", "cams"],
    [S.tv.tvs.length ? `${tvOn.length}/${S.tv.tvs.length}` : "–", tvOn.length ? "TV on: " + tvOn.map(t => t.app_name || t.name).join(", ") : "TVs on", "tvs"],
    [d ? (d.internet === "connected" ? "Online" : d.internet || "–") : "–", d ? `internet · ${d.clients_total} devices` : "internet", "net"],
  ].map(([b, s, tab]) => `<button class="tile" data-go="${tab}" style="text-align:left"><b>${esc(b)}</b><span>${esc(s)}</span></button>`).join("");
  $("#homeClips").innerHTML = ready ? (S.clips.slice(0, 10).map(clipCard).join("") || '<div class="muted" style="padding:6px">No recent clips.</div>') : '<div class="muted" style="padding:6px">Blink not signed in.</div>';
}
$("#tiles").addEventListener("click", e => { const t = e.target.closest("[data-go]"); if (t) go(t.dataset.go); });
$("#qOff").onclick = async () => { if (!await ask("Turn off all lights and TVs?", "Turn off")) return; try { await api("/api/everything-off", {}); toast("Everything's off"); } catch (e) { toast(e.message, true); } setTimeout(refresh, 800); };
$("#qLightsOn").onclick = async () => { try { S.lights = (await api("/api/lights/all", { on: true })).lights; renderHome(); toast("Lights on"); } catch (e) { toast(e.message, true); } };
$("#qArm").onclick = async () => {
  if (S.blink.state !== "ready" || !S.systems.length) return toast("Blink isn't signed in on your PC.", true);
  const arm = !S.systems.every(s => s.armed);
  try { for (const s of S.systems) await api(`/api/systems/${enc(s.name)}/arm`, { armed: arm }); toast(arm ? "Blink armed" : "Blink disarmed"); } catch (e) { toast(e.message, true); }
  loadCams();
};
$("#qGuest").onclick = async () => {
  const d = S.router.data; if (!d || d.guest_on === null) return toast("Router isn't set up on your PC.", true);
  try { S.router = await api("/api/router/guest", { enable: !d.guest_on }); toast(`Guest Wi-Fi ${!d.guest_on ? "on" : "off"}`); } catch (e) { toast(e.message, true); }
  renderHome();
};

function fmtTime(iso) { return iso ? new Date(iso).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" }) : ""; }

/* ---------- boot ---------- */
let poll = null;
async function start() {
  let s; try { s = await (await fetch("/m/session", { credentials: "same-origin" })).json(); } catch { s = { signed_in: false }; }
  if (!s.signed_in) return showLogin();
  $("#login").hidden = true; $("#app").hidden = false;
  go(S.tab);
  clearInterval(poll);
  poll = setInterval(() => { if (!document.hidden && $("#sheet").hidden) refresh(); }, 6000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("#app").hidden) refresh(); });
start();
