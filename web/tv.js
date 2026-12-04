/* Browser TV + phone remote.
   /tv     : watch channels here (mpegts.js), or cast them and use this page as the remote.
   /remote : remote control only - never plays video on the phone, just drives a Chromecast. */
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const REMOTE_ONLY = document.body.classList.contains("mode-remote");
// running inside the Bumperline app on a Google TV / Android TV box: driven by the TV remote, no mouse or touch
const APP = new URLSearchParams(location.search).has("app");
// the TV app's bridge (apps installed before the project's rename call it by their old name)
const NATIVE = window.BumperlineApp || window.BarnesApp || null;
if (APP) document.body.classList.add("app");
// one icon set everywhere: fill the menu-bar icons and swap the page's remaining emoji for icons
if (window.ic) {
  $$("[data-ic]").forEach((el) => (el.innerHTML = ic(el.dataset.ic)));
  $("#muteicon").innerHTML = ic("volume"); $("#volicon").innerHTML = ic("volume");
  iconify(document.body);
} else window.ic = () => "";
const video = $("#v");
let castDev = null;
let channels = [], idx = 0, player = null, on = false, digits = "", digitTimer, osdTimer, bannerTimer, uiTimer, retryTimer, gsel = 0;

const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { } },
};
// ---------------------------------------------------------------- channel lock (enforced by the server)
let lockInfo = { enabled: false };
function unlockTok() {
  try { const u = JSON.parse(store.get("jfb-unlock") || "null"); return u && u.until * 1000 > Date.now() ? u.token : ""; } catch { return ""; }
}
const authHeaders = (h = {}) => { const t = unlockTok(); if (t) h["X-Unlock"] = t; if (profTok()) h["X-Profile"] = profTok(); return h; };
const isBlocked = (ch) => ch && ch.locked && !unlockTok();
async function refreshLock() {
  try { lockInfo = await (await fetch("/api/lock/status", { headers: authHeaders() })).json(); } catch { }
  const show = lockInfo.enabled && !!unlockTok();
  $("#grelock").style.display = show ? "" : "none";
  $("#rrelock").style.display = show ? "" : "none";
}
let pinCode = "", pinFor = null;
function showLock(ch) {
  pinFor = ch; pinCode = "";
  stopLocal();
  $("#locktitle").textContent = `${ch.number} · ${ch.name} is locked`;
  $("#locklogo").src = ch.logo_url;
  $("#pin").textContent = ""; $("#pinmsg").textContent = "";
  $("#lock").classList.add("on");
  $("#banner").classList.remove("on");
  if (APP) { pinFocus = 4; pinFocusDraw(); }
}
function hideLock() { $("#lock").classList.remove("on"); pinFor = null; pinCode = ""; }
function pinKey(k) {
  haptic();
  if (k === "back") pinCode = pinCode.slice(0, -1);
  else if (k === "go") return submitPin();
  else if (pinCode.length < 8) pinCode += k;
  $("#pin").textContent = "•".repeat(pinCode.length);
  $("#pinmsg").textContent = "";
}
async function submitPin() {
  if (!pinCode) return;
  try {
    const r = await fetch("/api/lock/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: pinCode }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Wrong code");
    store.set("jfb-unlock", JSON.stringify({ token: d.token, until: d.until }));
    const ch = pinFor; hideLock(); refreshLock();
    showOSD("🔓");
    const i = ch ? channels.findIndex((c) => c.id === ch.id) : -1;
    tune(i >= 0 ? i : idx);
  } catch (e) {
    pinCode = ""; $("#pin").textContent = ""; $("#pinmsg").textContent = e.message;
    $("#lock .box").classList.remove("shake"); void $("#lock .box").offsetWidth; $("#lock .box").classList.add("shake");
  }
}
$$("#lock [data-p]").forEach((b) => (b.onclick = () => pinKey(b.dataset.p)));
$("#lockkids").onclick = () => {
  const n = channels.length;
  for (let k = 1; k <= n; k++) { const j = (idx + k) % n; if (!channels[j].locked) { hideLock(); return tune(j); } }
  $("#pinmsg").textContent = "No kids channels are set up yet.";
};
async function relock() {
  try { await fetch("/api/lock/lock", { method: "POST", headers: authHeaders() }); } catch { }
  store.set("jfb-unlock", "");
  await refreshLock();
  showOSD("🔒");
  if (isBlocked(channels[idx])) tune(idx);
}
$("#grelock").onclick = () => { toggleGuide(false); relock(); };
$("#gprof").onclick = (e) => { e.stopPropagation(); profileMenu(); };
$("#rprof").onclick = (e) => { e.preventDefault(); profileMenu(); };
$("#rrelock").onclick = (e) => { e.preventDefault(); relock(); };
setInterval(() => {   // an unlock ran out while watching a locked channel
  if (on && !$("#lock").classList.contains("on") && isBlocked(channels[idx])) { refreshLock(); tune(idx); }
}, 20000);

const haptic = () => { try { navigator.vibrate && navigator.vibrate(8); } catch { } };

let channelsAt = 0;
async function loadChannels() {
  const r = await fetch("/api/channels", { headers: profTok() ? { "X-Profile": profTok() } : {} });
  if (r.status === 401 && prof) { profileExpired(); throw new Error("signed out of the profile"); }
  const list = (await r.json()).filter((c) => c.enabled);
  list.sort((a, b) => a.number - b.number);
  const keep = channels[idx] && channels[idx].id;      // read after the wait: the viewer may have changed channel
  channels = list;
  channelsAt = Date.now();
  if (keep) { const i = channels.findIndex((c) => c.id === keep); if (i >= 0) idx = i; }   // stay on the same channel
}
// what's-on data is old: fetched a while ago, or the show it says is on has already ended
function nowInfoStale(ch) {
  return Date.now() - channelsAt > 20000 || !!(ch && ch.now && ch.now.end * 1000 <= Date.now());
}

// notes for the server log (broadcast.log), so odd behaviour on a TV can be traced afterwards
function clog(detail, info) {
  try {
    fetch("/api/client-log", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ app: APP, type: "note", channel: channels[idx] ? channels[idx].number : "?", detail, info: info || "" }) });
  } catch { }
}
// ---------------------------------------------------------------- static noise between channels
const nc = $("#noise"), nctx = nc.getContext("2d");
let noiseOn = false;
function noise(show) {
  noiseOn = show; nc.classList.toggle("on", show);
  if (show) requestAnimationFrame(drawNoise);
}
function drawNoise() {
  if (!noiseOn) return;
  const img = nctx.createImageData(nc.width, nc.height), d = img.data;
  for (let i = 0; i < d.length; i += 4) { const v = Math.random() * 255 | 0; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; }
  nctx.putImageData(img, 0, 0);
  requestAnimationFrame(drawNoise);
}

// ---------------------------------------------------------------- tuning
let prevIdx = null;
function tune(i, retry) {
  if (!channels.length) return;
  if (!retry) retryCount = 0;
  const next = (i + channels.length) % channels.length;
  if (next !== idx) prevIdx = idx;
  idx = next;
  const ch = channels[idx];
  if (!REMOTE_ONLY) location.replace("#" + encodeURIComponent(ch.number));
  store.set(lastKey(), ch.number);
  vizApply();
  if (!retry) showOSD(String(ch.number));
  armSleep();
  if (isBlocked(ch)) return showLock(ch);
  hideLock();
  if (castDev) return castTune(ch);
  if (REMOTE_ONLY) return openCastPicker();
  if (!retry) { showBanner(); $("#msg").style.display = "none"; }
  noise(true);
  clearTimeout(retryTimer); retryPending = false;
  if (player) { try { player.destroy(); } catch { } player = null; }
  if (!window.mpegts || !mpegts.getFeatureList().mseLivePlayback) {
    noise(false);
    $("#msg").textContent = "This browser can't play live streams. Tap Cast to watch on a TV (this page becomes the remote), or use the Jellyfin app's Live TV.";
    $("#msg").style.display = "block";
    return;
  }
  const tok = unlockTok();
  player = mpegts.createPlayer({ type: "mpegts", isLive: true, url: `${location.origin}/stream/${ch.id}.ts?via=${APP ? "app" : "tv"}${tok ? "&unlock=" + encodeURIComponent(tok) : ""}${profTok() ? "&profile=" + encodeURIComponent(profTok()) : ""}` },
    { enableWorker: true, lazyLoad: false, liveBufferLatencyChasing: true, liveBufferLatencyMaxLatency: 16, liveBufferLatencyMinRemain: 3, enableStashBuffer: false });
  player.attachMediaElement(video);
  player.on(mpegts.Events.ERROR, (type, detail, info) => {
    try {
      fetch("/api/client-log", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel: ch.number, type, detail, info: info && (info.msg || JSON.stringify(info)) }) });
    } catch { }
    reconnect("player error: " + detail);
  });
  // a live channel never "finishes": the stream ending means the server went away (restart, update, network)
  player.on(mpegts.Events.LOADING_COMPLETE, () => reconnect("stream ended"));
  progressAt = Date.now(); progressT = -1;
  player.load();
  const p = player.play();
  if (p && p.catch) p.catch(() => { });
}
video.addEventListener("playing", () => {
  noise(false); watchPicture();
  if (retryCount) { clog("reconnected", `after ${retryCount} tries`); retryCount = 0; $("#msg").style.display = "none"; }
});
// ---- reconnecting: when the server restarts or the network drops, keep trying (2, 4, 8, then every 15 seconds)
let retryCount = 0, progressAt = 0, progressT = -1, retryPending = false;
function reconnect(why) {
  if (castDev || REMOTE_ONLY || !on || !player) return;
  clearTimeout(retryTimer);
  const ch = channels[idx], id = ch && ch.id;
  if (!retryCount) clog("reconnecting", why);
  const delay = Math.min(15000, 2000 * 2 ** Math.min(retryCount, 3));
  retryCount++;
  noise(true);
  if (retryCount >= 2) { $("#msg").textContent = "Reconnecting to the server…"; $("#msg").style.display = "block"; }
  retryPending = true;
  retryTimer = setTimeout(() => {
    retryPending = false;
    if (channels[idx] && channels[idx].id === id && !castDev) {
      loadChannels().catch(() => { }).finally(() => tune(idx, true));
    }
  }, delay);
}
// the picture stopped moving for a while (server gone without a clean goodbye, or a stuck connection): reconnect
setInterval(() => {
  if (!on || castDev || REMOTE_ONLY || !player || document.hidden || retryPending) return;
  const t = video.currentTime;
  if (t !== progressT) { progressT = t; progressAt = Date.now(); return; }
  if (Date.now() - progressAt > 12000) { progressAt = Date.now(); reconnect("picture stalled"); }
}, 2000);
// Android TV's WebView sometimes plays the sound but leaves the picture black until something redraws the screen
// (opening and closing the guide "fixed" it). Check that frames really reach the screen; if not, force a redraw,
// and if that doesn't help, tune in again.
let picWatch = null, picTry = 0, picTuneId = null;
function frameCount() {
  try { const q = video.getVideoPlaybackQuality && video.getVideoPlaybackQuality(); if (q) return q.totalVideoFrames; } catch { }
  return video.webkitDecodedFrameCount ?? null;
}
function repaint() {
  video.style.visibility = "hidden"; void video.offsetHeight;
  requestAnimationFrame(() => { video.style.visibility = ""; video.style.transform = video.style.transform ? "" : "translateZ(0)"; });
}
// In the app, give the video a nudge to redraw whenever something that sat over it goes away (the info bar, the guide,
// the volume, a picker): the web view has left a black picture behind after an overlay before, while the video kept
// decoding, so no watchdog can see it. The nudge is invisible.
function nudgeVideo() { video.style.transform = video.style.transform ? "" : "translateZ(0)"; }
if (APP) {
  const seen = new WeakMap();
  const mo = new MutationObserver((muts) => {
    for (const m of muts) {
      const el = m.target, wasOn = seen.get(el), isOn = el.classList.contains("on");
      seen.set(el, isOn);
      if (wasOn && !isOn && !dark) { setTimeout(nudgeVideo, 420); setTimeout(nudgeVideo, 1200); }
    }
  });
  ["#banner", "#guide", "#vol", "#castpick", "#subpick", "#vizpick", "#numpad", "#who", "#lock"].forEach((q) => {
    const el = $(q);
    if (el) { seen.set(el, el.classList.contains("on")); mo.observe(el, { attributes: true, attributeFilter: ["class"] }); }
  });
}
function watchPicture() {
  clearTimeout(picWatch);
  const ch = channels[idx];
  if (!ch) return;
  if (picTuneId !== ch.id) { picTuneId = ch.id; picTry = 0; }
  if (APP) repaint();                       // cheap insurance on the TV app: one redraw as the picture starts
  const t0 = video.currentTime, f0 = frameCount();
  picWatch = setTimeout(() => {
    // (not while a visualizer covers the picture: the video is hidden then, so it may not draw frames at all)
    if (!channels[idx] || channels[idx].id !== ch.id || dark || video.paused || document.body.classList.contains("viz")) return;
    const moved = video.currentTime - t0, f1 = frameCount();
    const noPicture = video.videoWidth === 0 || (f1 !== null && f0 !== null && f1 - f0 < 5 && moved > 2);
    if (!noPicture) return;
    picTry++;
    clog("no picture", `size ${video.videoWidth}x${video.videoHeight}, frames ${f0}->${f1}, ${moved.toFixed(1)}s played, try ${picTry}`);
    if (picTry === 1) { repaint(); watchPicture(); }
    else if (picTry === 2) tune(idx);
  }, 4000);
}
video.addEventListener("waiting", () => { if (video.currentTime < 1) noise(true); });
function stopLocal() {
  clearTimeout(retryTimer); retryPending = false;
  if (player) { try { player.destroy(); } catch { } player = null; }
  noise(false);
}

// ---------------------------------------------------------------- volume (this device, or the TV when casting)
let localVol = parseFloat(store.get("jfb-vol") ?? "1");
if (isNaN(localVol)) localVol = 1;
video.volume = localVol;
video.muted = store.get("jfb-muted") === "1";
const castVolume = { level: 0.5, muted: false };
let volTimer;
function showVol() {
  const level = castDev ? castVolume.level : localVol, muted = castDev ? castVolume.muted : video.muted;
  const pct = Math.round(level * 100);
  $("#volbar").style.width = (muted ? 0 : pct) + "%";
  $("#volnum").textContent = muted ? "MUTE" : pct;
  $("#volicon").innerHTML = ic(muted || pct === 0 ? "mute" : pct < 50 ? "volumelow" : "volume");
  $("#vol").classList.add("on");
  clearTimeout(volTimer);
  volTimer = setTimeout(() => $("#vol").classList.remove("on"), 1800);
  updateMuteIcons();
  if (castDev) $("#castvol").value = pct; else $("#localvol").value = pct;
}
function updateMuteIcons() {
  $("#muteicon").innerHTML = ic(video.muted ? "mute" : "volume");
  $("#castmute").classList.toggle("on", castVolume.muted);
}
function setLocalVolume(v) {
  localVol = Math.round(Math.min(1, Math.max(0, v)) * 100) / 100;
  video.volume = localVol;
  if (video.muted && localVol > 0) video.muted = false;
  store.set("jfb-vol", String(localVol)); store.set("jfb-muted", video.muted ? "1" : "");
  showVol();
}
$("#localvol").value = Math.round(localVol * 100);
$("#localvol").oninput = (e) => setLocalVolume(e.target.value / 100);
document.addEventListener("wheel", (e) => {
  if ($("#guide").classList.contains("on") || $("#castpick").classList.contains("on") || castDev) return;
  action(e.deltaY < 0 ? "volup" : "voldown");
}, { passive: true });

// ---------------------------------------------------------------- casting (the server talks to the Chromecast)
let castPoll = null, castVolTimer = null, lastChannelRefresh = 0;
async function capi(act, body) {
  const r = await fetch("/api/cast/" + act, body ? { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) } : { headers: authHeaders() });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const err = new Error(d.error || r.statusText); err.locked = !!d.locked; throw err; }
  return d;
}
function setStatus(cls, text) {
  $("#caststatus").className = cls; $("#caststatus").textContent = text;
  $("#castdot").className = "dot " + (cls === "ok" ? "ok" : cls === "error" ? "err" : "wait");
}
async function pollCast() {
  if (!castDev) return;
  try {
    if (Date.now() - lastChannelRefresh > 30000) { lastChannelRefresh = Date.now(); await loadChannels(); renderRemote(); }
    const d = await capi("devices");
    const dev = (d.devices || []).find((x) => x.id === castDev.id);
    if (!dev) return setStatus("error", "The TV is no longer on the network.");
    if (typeof dev.volume === "number" && !castVolTimer) {
      castVolume.level = dev.volume; castVolume.muted = dev.muted;
      $("#castvol").value = Math.round(dev.volume * 100); updateMuteIcons();
    }
    if (dev.channel && channels[idx] && dev.channel !== channels[idx].id && !$("#lock").classList.contains("on")
        && Date.now() - lastTuneAt > 8000) {   // changed elsewhere (not by a switch from here that's still on its way)
      const i = channels.findIndex((c) => c.id === dev.channel);
      if (i >= 0) { idx = i; renderRemote(); }
    }
    if (dev.status === "playing") setStatus("ok", "● Playing on the TV");
    else setStatus(dev.status === "error" || dev.status === "unreachable" ? "error" : "", dev.message || "");
  } catch { }
}
function castVolumeSet(body) {
  capi("volume", Object.assign({ device: castDev.id }, body)).then((r) => {
    castVolume.level = r.volume ?? castVolume.level; castVolume.muted = !!r.muted; showVol();
  }).catch((e) => setStatus("error", e.message));
}
$("#castvol").oninput = (e) => {
  castVolume.level = e.target.value / 100; showVol();
  clearTimeout(castVolTimer);
  castVolTimer = setTimeout(() => { castVolTimer = null; castVolumeSet({ level: castVolume.level }); }, 150);
};
function renderRemote() {
  const ch = channels[idx];
  if (!castDev || !ch) return;
  document.body.classList.remove("ui");
  $("#remote").classList.add("on");
  if (!castPoll) castPoll = setInterval(pollCast, 3000);
  $("#castname").textContent = castDev.name;
  $("#castlogo").src = ch.logo_url;
  $("#castnow").textContent = `${ch.number} · ${ch.name}`;
  const n = ch.now, nx = ch.next, now = Date.now() / 1000;
  $("#casttitle").textContent = ch.type === "guide" ? "Program Guide" : n ? n.title : "";
  $("#castsub").textContent = n && n.subtitle ? n.subtitle : "";
  $("#castprog").style.width = n ? Math.min(100, Math.max(0, ((now - n.start) / (n.end - n.start)) * 100)) + "%" : "0%";
  $("#casttimes").textContent = n ? `${fmt(n.start)} – ${fmt(n.end)}` : "";
  $("#castnext").textContent = nx ? `Next: ${nx.title}` : "";
  $("#stopbtn").textContent = REMOTE_ONLY ? "Turn off TV playback" : "Stop casting · watch here";
}
let castTuneTimer = null, lastTuneAt = 0;
function castTune(ch) {
  // flipping through channels: the remote follows every press, the TV only gets the one you stop on
  stopLocal();
  lastTuneAt = Date.now();
  setStatus("", "Changing channel on the TV…");
  renderRemote();
  clearTimeout(castTuneTimer);
  castTuneTimer = setTimeout(async () => {
    lastTuneAt = Date.now();
    try { await capi("play", { device: castDev.id, channel: ch.id }); }
    catch (e) {
      if (e.locked) { store.set("jfb-unlock", ""); refreshLock(); return showLock(ch); }
      setStatus("error", "Couldn't cast: " + e.message);
    }
  }, 450);
}
async function castReload() {
  if (!castDev) return;
  setStatus("", "Restarting the stream on the TV…");
  lastTuneAt = Date.now();
  try { await capi("reload", { device: castDev.id }); }
  catch (e) {   // the server lost track of what's on (e.g. it restarted): just tune the channel again
    if (channels[idx]) castTune(channels[idx]); else setStatus("error", e.message);
  }
}
function attach(dev, channelId) {
  castDev = { id: dev.id, name: dev.name };
  store.set("jfb-cast", JSON.stringify(castDev));
  stopLocal();
  const i = channels.findIndex((c) => c.id === channelId);
  if (i >= 0) idx = i;
  setStatus("", "Connected");
  renderRemote(); pollCast();
}
async function openCastPicker() {
  $("#castpick").classList.add("on");
  $("#castlist").innerHTML = "";
  $("#casthint").textContent = "Looking for Chromecasts…";
  $("#castclose").textContent = REMOTE_ONLY && !castDev ? "Search again" : "Close";
  let d;
  for (let tries = 0; tries < 3; tries++) {
    try { d = await capi("devices"); } catch (e) { $("#casthint").textContent = e.message; return; }
    if (!d.available || d.devices.length) break;
    await new Promise((r) => setTimeout(r, 1500));
  }
  if (!d.available) { $("#casthint").textContent = d.error || "Casting isn't available on this server."; return; }
  const chName = (id) => { const c = channels.find((x) => x.id === id); return c ? `${c.number} ${c.name}` : "a channel"; };
  $("#casthint").textContent = d.devices.length ? (REMOTE_ONLY ? "Pick the TV to control." : "Pick a TV. This page becomes the remote.") :
    "No Chromecasts found. Make sure the TV is on and on the same network, or add its IP address under Settings → Chromecast in the admin page.";
  $("#castlist").innerHTML = (castDev && !REMOTE_ONLY ? `<button class="dev" data-stop="1">${ic("phone")} Watch on this device<small>Stops casting to ${esc(castDev.name)}</small></button>` : "") +
    d.devices.map((x) => `<button class="dev ${castDev && castDev.id === x.id ? "on" : ""}" data-id="${esc(x.id)}" data-name="${esc(x.name)}" data-ch="${esc(x.channel || "")}">${ic("cast")} ${esc(x.name)}
      <small>${x.channel ? `Showing ${esc(chName(x.channel))} — tap to control it` : `${esc(x.model || "")} · tap to start ${esc(channels[idx] ? channels[idx].number + " " + channels[idx].name : "watching")}`}</small></button>`).join("");
  $$("#castlist .dev").forEach((b) => (b.onclick = async () => {
    haptic();
    $("#castpick").classList.remove("on");
    if (b.dataset.stop) return stopCasting();
    if (b.dataset.ch) return attach({ id: b.dataset.id, name: b.dataset.name }, b.dataset.ch);
    castDev = { id: b.dataset.id, name: b.dataset.name };
    store.set("jfb-cast", JSON.stringify(castDev));
    tune(idx);
  }));
}
$("#castclose").onclick = () => {
  if (REMOTE_ONLY && !castDev) return openCastPicker();
  $("#castpick").classList.remove("on");
};
async function stopCasting() {
  const dev = castDev; castDev = null; store.set("jfb-cast", "");
  $("#remote").classList.remove("on");
  clearInterval(castPoll); castPoll = null;
  if (dev) { try { await capi("stop", { device: dev.id }); } catch { } }
  if (REMOTE_ONLY) openCastPicker(); else tune(idx);
}

// ---------------------------------------------------------------- number pad (remote) and number keys
function numberKey(d) {
  digits = (digits + d).slice(-4);
  showOSD(digits + "-");
  $("#numdisp").textContent = digits;
  clearTimeout(digitTimer);
  digitTimer = setTimeout(goDigits, 1600);
}
function goDigits() {
  clearTimeout(digitTimer);
  if (!digits) return;
  const i = channels.findIndex((c) => String(c.number) === digits || Math.floor(c.number) === +digits);
  digits = ""; $("#numdisp").textContent = "";
  if (i >= 0) { tune(i); $("#numpad").classList.remove("on"); $("#numbtn").classList.remove("on"); }
  else { showOSD("--"); $("#numdisp").textContent = "no such channel"; setTimeout(() => ($("#numdisp").textContent = ""), 1200); }
}
$$("#numpad .keys button").forEach((b) => (b.onclick = () => {
  haptic();
  const k = b.dataset.k;
  if (k === "back") { digits = digits.slice(0, -1); $("#numdisp").textContent = digits; clearTimeout(digitTimer); }
  else if (k === "go") goDigits();
  else numberKey(k);
}));

// ---------------------------------------------------------------- OSD + banner
function showOSD(text) {
  $("#osd").textContent = text;
  $("#osd").classList.add("on");
  clearTimeout(osdTimer);
  osdTimer = setTimeout(() => $("#osd").classList.remove("on"), 2500);
}
async function showBanner(refresh) {
  if (castDev) {
    if (refresh || nowInfoStale(channels[idx])) { try { await loadChannels(); } catch { } }
    return renderRemote();
  }
  const ch = channels[idx]; if (!ch) return;
  drawBanner(ch);
  if (refresh || nowInfoStale(ch)) {    // show what we have straight away, then correct it with fresh listings
    try { await loadChannels(); } catch { return; }
    const fresh = channels[idx];
    if (fresh && fresh.id === ch.id && $("#banner").classList.contains("on")) drawBanner(fresh, true);
  }
}
function drawBanner(ch, keepTimer) {
  const n = ch.now, nx = ch.next, now = Date.now() / 1000;
  const pct = n ? Math.min(100, Math.max(0, ((now - n.start) / (n.end - n.start)) * 100)) : 0;
  const guideCh = ch.type === "guide";
  $("#banner").innerHTML = `<div class="bl"><div class="num">${esc(ch.number)}</div><div class="logo">${ch.logo_url ? `<img src="${ch.logo_url}" alt="${esc(ch.name)} logo" onerror="this.parentNode.remove()">` : ""}</div></div>
    <div style="min-width:0">
      <div class="ch">${n || guideCh ? '<span class="tag">NOW</span>' : ""}<span style="overflow:hidden;text-overflow:ellipsis">${esc(ch.name)}</span></div>
      <div class="t">${esc(guideCh ? "Program Guide" : n ? n.title : "Off the air")}</div>
      ${n && n.subtitle ? `<div class="s">${esc(n.subtitle)}</div>` : ""}
      ${n && !guideCh ? `<div class="pr"><span>${fmt(n.start)}</span><div class="bar"><div style="width:${pct}%"></div></div><span>${fmt(n.end)}</span></div>` : ""}
    </div>
    <div class="br"><div class="clock">${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</div>
      ${nx && !guideCh ? `<div class="up"><small>UP NEXT</small><b>${esc(nx.title)}</b><span>${fmt(nx.start)}</span></div>` : ""}</div>`;
  $("#banner").classList.add("on");
  if (keepTimer) return;
  clearTimeout(bannerTimer);
  bannerTimer = setTimeout(() => $("#banner").classList.remove("on"), 5000);
}

// ---------------------------------------------------------------- guide overlay
async function toggleGuide(force) {
  const g = $("#guide"), show = force ?? !g.classList.contains("on");
  g.classList.toggle("on", show);
  if (!show) return;
  gsel = idx;                // before the refresh: an OK pressed meanwhile must not land on an old selection
  await loadChannels();
  gsel = idx;
  renderGuide();
}
// new listings while the guide is open (every 30 s): keep the row that's selected and where the list is scrolled to,
// instead of jumping back to the channel being watched
async function refreshGuide() {
  const old = channels;
  try { await loadChannels(); } catch { return; }
  if (!$("#guide").classList.contains("on")) return;
  if (channels !== old) {
    if (gsel < old.length) {
      const i = channels.findIndex((c) => c.id === (old[gsel] || {}).id);
      gsel = i >= 0 ? i : Math.min(gsel, channels.length - 1);
    } else gsel = Math.min(channels.length + (gsel - old.length), guideRows() - 1);   // a row under the channels
  }
  const list = $("#glist"), top = list.scrollTop;
  renderGuide(false);
  list.scrollTop = top;
}
// extra rows at the bottom of the guide
const guideExtras = () => [APP && prof ? "profile" : null, !castDev && !REMOTE_ONLY ? "screen" : null, APP && NATIVE ? "server" : null].filter(Boolean);
const guideRows = () => channels.length + guideExtras().length;
function guideExtra(key) {
  if (key === "server") return NATIVE && NATIVE.changeServer();
  if (key === "profile") return profileMenu();
  if (key === "screen") { toggleGuide(false); screenOff(true, "guide row"); }
}
function renderGuide(follow = true) {
  $("#gclock").textContent = new Date().toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
  const tnow = Date.now() / 1000;
  const gpct = (n) => n && n.end > n.start ? Math.min(100, Math.max(0, (tnow - n.start) / (n.end - n.start) * 100)) : 0;
  $("#glist").innerHTML = channels.map((c, i) => `<div class="gi ${i === gsel ? "sel" : ""} ${i === idx ? "cur" : ""}" data-i="${i}">
    <div class="n">${esc(c.number)}</div><img src="${c.logo_url}" alt="">
    <div class="now"><b>${i === idx ? '<i class="tag">WATCHING</i>' : ""}${isBlocked(c) ? ic("lock") : ""}<span>${esc(c.type === "guide" ? "Program Guide" : c.now ? c.now.title : "—")}</span></b>
      ${c.now && c.type !== "guide" ? `<div class="gbar"><i style="width:${gpct(c.now).toFixed(1)}%"></i></div>` : ""}<small>${esc(c.name)}${c.now ? " · until " + fmt(c.now.end) : ""}</small></div>
    <div class="nx">${c.next ? `<small>NEXT </small><b>${esc(c.next.title)}</b><small> ${fmt(c.next.start)}</small>` : ""}</div></div>`).join("") +
    guideExtras().map((key, k) => `<div class="gi ${gsel === channels.length + k ? "sel" : ""}" data-x="${key}">` + (key === "profile"
      ? `<div class="n"><img class="pav" src="${esc(prof.avatar_url)}" alt=""></div><div></div><div><b>${esc(prof.name)}</b><small>Switch profile or edit this one</small></div><div></div></div>`
      : key === "screen"
      ? `<div class="n">${ic("moon")}</div><div></div><div><b>Turn the screen off</b><small>The picture goes black, the sound keeps playing. Any button brings it back.</small></div><div></div></div>`
      : `<div class="n">${ic("settings")}</div><div></div><div><b>Switch server</b><small>Connect this TV to a different ${esc((window.BRAND && window.BRAND.short) || "Bumperline")} server</small></div><div></div></div>`)).join("");
  $$(".gi").forEach((el) => (el.onclick = () => {
    haptic();
    if (el.dataset.x) return guideExtra(el.dataset.x);
    toggleGuide(false); tune(+el.dataset.i);
  }));
  const sel = $(".gi.sel"); if (sel && follow) sel.scrollIntoView({ block: "nearest" });
}
$("#gclose").onclick = () => toggleGuide(false);

// ---------------------------------------------------------------- input
function action(a) {
  if (a === "up") tune(idx + 1);
  else if (a === "down") tune(idx - 1);
  else if (a === "guide") toggleGuide();
  else if (a === "info") showBanner(true);
  else if (a === "cast") openCastPicker();
  else if (a === "stopcast") stopCasting();
  else if (a === "reload") castReload();
  else if (a === "numpad") { const o = $("#numpad").classList.toggle("on"); $("#numbtn").classList.toggle("on", o); if (o) $("#numpad").scrollIntoView({ behavior: "smooth", block: "nearest" }); }
  else if (castDev && (a === "mute" || a === "volup" || a === "voldown")) {
    if (a === "mute") castVolumeSet({ mute: !castVolume.muted });
    else castVolumeSet({ level: Math.min(1, Math.max(0, castVolume.level + (a === "volup" ? 0.05 : -0.05))) });
  }
  else if (a === "volup" || a === "voldown") setLocalVolume(localVol + (a === "volup" ? 0.05 : -0.05));
  else if (a === "mute") { video.muted = !video.muted; store.set("jfb-muted", video.muted ? "1" : ""); showVol(); }
  else if (a === "screen") screenOff(true, "screen-off button");
  else if (a === "subs") openSubs();
  else if (a === "viz") openViz();
  else if (a === "skip") doSkip();
  else if (a === "profile") profileMenu();
  else if (a === "full") { document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.(); }
}
// ---- TV remote (the Android TV app): D-pad ▲▼ = channel, OK = guide, ◀ = last channel, ▶ = info, Back = close
let pinFocus = 4;
function pinFocusDraw() {
  const keys = [...$$("#lock .keys button"), $("#lockkids")];
  keys.forEach((k, i) => k.classList.toggle("focus", i === pinFocus));
}
function appKey(e) {
  const k = e.key;
  if (auOpen()) {
    const btns = [$("#aunow"), $("#aulater")].filter((b) => b.offsetParent !== null);
    if (k === "ArrowLeft" || k === "ArrowRight" || k === "ArrowUp" || k === "ArrowDown") {
      const i = btns.indexOf(document.activeElement);
      btns[(i + (k === "ArrowLeft" || k === "ArrowUp" ? btns.length - 1 : 1)) % btns.length].focus();
    } else if (k === "Enter") { const f = document.activeElement; if (f && $("#appupd").contains(f)) f.click(); }
    return true;
  }
  if ($("#lock").classList.contains("on")) {
    const keys = [...$$("#lock .keys button"), $("#lockkids")];
    if (k === "ArrowLeft" || k === "ArrowRight") {
      if (pinFocus < 12) pinFocus = Math.floor(pinFocus / 3) * 3 + ((pinFocus % 3) + (k === "ArrowRight" ? 1 : 2)) % 3;
    } else if (k === "ArrowUp") pinFocus = pinFocus === 12 ? 10 : pinFocus >= 3 ? pinFocus - 3 : pinFocus;
    else if (k === "ArrowDown") pinFocus = pinFocus >= 9 ? 12 : pinFocus + 3;
    else if (k === "Enter") { keys[pinFocus].click(); return true; }
    else return false;
    pinFocusDraw(); return true;
  }
  for (const pick of ["#subpick", "#vizpick"]) {
    if (!$(pick).classList.contains("on")) continue;
    if (k === "ArrowUp" || k === "ArrowDown") { navList(pick, k === "ArrowUp" ? -1 : 1); return true; }
    if (k === "ArrowLeft" || k === "ArrowRight") { if (pick === "#vizpick") navList(pick, k === "ArrowLeft" ? -1 : 1); return true; }
    if (k === "Enter") { const f = document.activeElement; if (f && $(pick).contains(f)) f.click(); return true; }
    return false;
  }
  if ($("#guide").classList.contains("on") || $("#castpick").classList.contains("on")) return k === "ArrowLeft" || k === "ArrowRight";
  // OK opens the menu bar (guide, info, subtitles, skip, screen off...); ◀ ▶ move along it, OK presses a button
  if (barOpen() && $("#controls").contains(document.activeElement)) {
    if (k === "ArrowLeft" || k === "ArrowRight") { navBar(k === "ArrowLeft" ? -1 : 1); return true; }
    if (k === "Enter") { document.activeElement.click(); return true; }
    if (k === "ArrowUp" || k === "ArrowDown") hideUI();      // and change channel as usual
  }
  if (k === "Enter") { openBar(); return true; }
  if (k === "ArrowLeft") { if (prevIdx !== null) tune(prevIdx); return true; }
  if (k === "ArrowRight") { showBanner(true); return true; }
  return false;
}
window.tvKey = (k) => {        // keys the app forwards from the remote (CH+/CH-, Guide, Info, Last)
  if (!on) return powerOn();
  if (whoOpen()) return;
  if (dark) return screenOff(false);
  if (k === "chup") action("up");
  else if (k === "chdown") action("down");
  else if (k === "guide") action("guide");
  else if (k === "info") showBanner(true);
  else if (k === "last" && prevIdx !== null) tune(prevIdx);
  else if (k === "menu") barOpen() ? hideUI() : openBar();
  else if (k === "subs") action("subs");
};
window.tvBack = () => {        // true = handled; false = let the app close
  if (auOpen()) { $("#aulater").click(); return true; }
  if (whoOpen()) return whoBack();
  if ($("#subpick").classList.contains("on")) { closeSubs(); return true; }
  if ($("#vizpick").classList.contains("on")) { closeViz(); return true; }
  if (barOpen() && APP) { hideUI(); return true; }
  if (dark) { screenOff(false); return true; }
  if ($("#castpick").classList.contains("on")) { $("#castpick").classList.remove("on"); return true; }
  if ($("#guide").classList.contains("on")) { toggleGuide(false); return true; }
  if ($("#lock").classList.contains("on")) { $("#lockkids").click(); return true; }
  if ($("#banner").classList.contains("on")) { $("#banner").classList.remove("on"); return true; }
  return false;
};
window.tvSuspend = () => { stopLocal(); };
window.tvResume = () => { if (on && !castDev) tune(idx); };

document.addEventListener("keydown", (e) => {
  if (!on) { if ($("#power").classList.contains("on")) powerOn(); return; }
  if (whoOpen()) return whoKey(e);
  if (dark) {     // volume still works in the dark; anything else just brings the picture back
    const vol = { "+": "volup", "=": "volup", "]": "volup", "-": "voldown", "_": "voldown", "[": "voldown", m: "mute", M: "mute",
      AudioVolumeUp: "volup", AudioVolumeDown: "voldown", AudioVolumeMute: "mute" }[e.key];
    e.preventDefault();
    if (vol) return action(vol);
    return screenOff(false);
  }
  if (APP && appKey(e)) { e.preventDefault(); return; }
  if ($("#lock").classList.contains("on")) {
    if (/^[0-9]$/.test(e.key)) return pinKey(e.key);
    if (e.key === "Backspace") return pinKey("back");
    if (e.key === "Enter") return pinKey("go");
    if (!["ArrowUp", "ArrowDown", "PageUp", "PageDown", "g", "G", "c", "C"].includes(e.key)) return;
  }
  const g = $("#guide").classList.contains("on");
  if (g && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
    gsel = (gsel + (e.key === "ArrowUp" ? -1 : 1) + guideRows()) % guideRows(); renderGuide(); e.preventDefault(); return;
  }
  if (g && e.key === "Enter") {
    e.preventDefault();      // the guide may open a screen that takes the focus: this Enter mustn't press its button
    if (gsel >= channels.length) return guideExtra(guideExtras()[gsel - channels.length]);
    toggleGuide(false); tune(gsel); return;
  }
  if ($("#subpick").classList.contains("on")) {
    if (e.key.startsWith("Arrow")) { e.preventDefault(); return navList("#subpick", e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 1); }
    if (e.key === "Escape") return closeSubs();
    if (e.key === "Enter") return;            // presses the focused choice
  }
  if ($("#vizpick").classList.contains("on")) {
    if (e.key.startsWith("Arrow")) { e.preventDefault(); return navList("#vizpick", e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 1); }
    if (e.key === "Escape" || e.key === "v" || e.key === "V") return closeViz();
    if (e.key === "Enter") return;
  }
  if (e.key === "Escape") { $("#castpick").classList.remove("on"); return toggleGuide(false); }
  const map = { ArrowUp: "up", PageUp: "up", ArrowDown: "down", PageDown: "down", g: "guide", G: "guide",
    "+": "volup", "=": "volup", "]": "volup", "-": "voldown", "_": "voldown", "[": "voldown",
    AudioVolumeUp: "volup", AudioVolumeDown: "voldown", AudioVolumeMute: "mute",
    i: "info", I: "info", m: "mute", M: "mute", f: "full", F: "full", c: "cast", C: "cast", s: "subs", S: "subs", v: "viz", V: "viz", Enter: "info" };
  if (/^[0-9]$/.test(e.key)) return numberKey(e.key);
  if (map[e.key]) { e.preventDefault(); action(map[e.key]); }
});
$$("#controls button, #remote button[data-a]").forEach((b) => (b.onclick = (e) => {
  e.stopPropagation(); haptic();
  const a = b.dataset.a;
  // on the TV app, buttons that open something else put the menu bar away
  if (APP && ["guide", "info", "subs", "viz", "profile", "screen"].includes(a)) hideUI();
  else if (b.closest("#controls")) showUI();
  action(a);
}));
if (!document.fullscreenEnabled) $("#fullbtn").style.display = "none";    // e.g. iPhone Safari

function showUI() {
  document.body.classList.add("ui");
  clearTimeout(uiTimer);
  uiTimer = setTimeout(hideUI, APP ? 8000 : 4000);
}
function hideUI() {
  clearTimeout(uiTimer);
  const was = document.body.classList.contains("ui");
  document.body.classList.remove("ui");
  if (APP && was && player && !dark) setTimeout(repaint, 60);     // make sure the picture is drawn again (see tv.html)
  if ($("#controls").contains(document.activeElement)) document.activeElement.blur();
}
const barOpen = () => document.body.classList.contains("ui");
const barButtons = () => $$("#controls button").filter((b) => b.offsetParent !== null);
function openBar() {
  showUI();
  loadSkip();
  const f = $("#controls [data-a=guide]");
  if (f) f.focus();
}
function navBar(dir) {
  const list = barButtons(), i = list.indexOf(document.activeElement);
  const next = list[i < 0 ? 0 : Math.max(0, Math.min(list.length - 1, i + dir))];
  if (next) next.focus();
  showUI();
}
function navList(root, dir) {
  const list = $$(`${root} button`).filter((b) => b.offsetParent !== null);
  const i = list.indexOf(document.activeElement);
  const next = list[i < 0 ? 0 : Math.max(0, Math.min(list.length - 1, i + dir))];
  if (next) { next.focus(); next.scrollIntoView({ block: "nearest" }); }
}

// ---------------------------------------------------------------- music visualizers (this TV only)
const vizCfg = (() => { try { return Object.assign({ on: false, id: "cycle", every: 30 }, JSON.parse(store.get("jfb-viz") || "{}")); } catch { return { on: false, id: "cycle", every: 30 }; } })();
const VIZ_EVERY = [10, 15, 30, 60, 120, 300];
const isMusicCh = (ch) => !!(ch && ch.music && ch.music.enabled && ch.music.visualizer !== false);
const vizName = (id) => id === "cycle" ? "Cycle through all" : ((window.VIZ && VIZ.list.find((v) => v.id === id)) || {}).name || id;
const fmtEvery = (s) => s < 60 ? `${s} seconds` : `${s / 60} minute${s === 60 ? "" : "s"}`;
let vizSong = "", vizHudTimer = null;
function vizHud(title, sub, ms = 7000) {
  $("#vizt").textContent = title || ""; $("#vizs").textContent = sub || "";
  $("#vizhud").classList.add("on");
  clearTimeout(vizHudTimer); vizHudTimer = setTimeout(() => $("#vizhud").classList.remove("on"), ms);
}
function vizSongCheck() {           // a new song: say what it is
  const ch = channels[idx], n = ch && ch.now;
  const key = n ? n.title + "|" + n.start : "";
  if (document.body.classList.contains("viz") && key && key !== vizSong) { vizSong = key; vizHud(n.title, n.subtitle); }
}
function vizApply() {
  const ch = channels[idx];
  const music = isMusicCh(ch) && !castDev && !REMOTE_ONLY;
  $("#vizbtn").style.display = music ? "" : "none";
  const show = !!(music && vizCfg.on && on && !dark && window.VIZ);
  const was = document.body.classList.contains("viz");
  document.body.classList.toggle("viz", show);
  if (show) {
    VIZ.start($("#viz"), video, vizCfg.id, { every: vizCfg.every, low: APP,
      onSwitch: (v) => { if (vizCfg.id === "cycle") note(v.name, 2000); },
      // how smoothly it runs on this screen, in the TV's log on the server (handy when a TV box struggles)
      onStats: (s) => clog("visualizer", `${s.name}: ${s.fps} fps at ${s.w}x${s.h} (${s.gpu ? "graphics chip" : `2D, ${s.work} ms of drawing a frame`}); ` +
        (!s.listening ? "NOT listening to the sound yet (needs a key press)" : !s.hearing ? "listening, but no sound is coming through (muted?)"
          : s.tap ? `following the music sample by sample (sound arrives every ${s.burst} ms, showing what the speaker plays ${s.lag} ms after it arrives)`
          : `only getting snapshots of the sound every ${s.chunk} ms (the sample-by-sample mode didn't start)`)) });
    if (!was) { vizSong = ""; vizSongCheck(); setTimeout(vizEarCheck, 4000); }
  } else if (window.VIZ && VIZ.running()) {
    VIZ.stop();
    if (APP) { setTimeout(nudgeVideo, 300); setTimeout(repaint, 900); }     // the picture is back: make sure it's drawn
  }
}
// say so when the visualizer can't hear the music (it would only be making shapes up)
function vizEarCheck() {
  if (!document.body.classList.contains("viz") || !window.VIZ) return;
  if (!VIZ.listening()) vizHud("Press OK so the visualizer can hear the music", "Until then it's only guessing", 6000);
  else if (video.muted) vizHud("Sound is muted", "The visualizer moves with the sound: unmute to bring it to life", 6000);
}
// the browser only lets a page listen to its sound after a tap or a key press
["keydown", "click", "touchend"].forEach((ev) => document.addEventListener(ev, () => {
  if (window.VIZ && VIZ.running() && !VIZ.listening()) VIZ.tryAudio(video);
}, true));
setInterval(() => {                 // while the visualizer is up, notice when the song changes
  if (!document.body.classList.contains("viz")) return;
  const n = channels[idx] && channels[idx].now;
  if (!n || n.end * 1000 <= Date.now()) loadChannels().then(vizSongCheck).catch(() => { });
}, 5000);
// song progress over the visualizer (the video's own bar is hidden with the video)
const mmss = (s) => { s = Math.max(0, Math.round(s)); return s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
setInterval(() => {
  const el = $("#vizprog");
  const ch = channels[idx], n = ch && ch.now, pg = ch && ch.music && ch.music.progress;
  const show = document.body.classList.contains("viz") && n && n.kind === "program" && (!pg || pg.enabled !== false) && n.end > n.start;
  el.classList.toggle("on", !!show);
  document.body.classList.toggle("vizprog", !!show);
  if (!show) return;
  const len = n.end - n.start, pos = Math.min(len, Math.max(0, Date.now() / 1000 - n.start));
  const fmt = (pg && pg.time_format) || "elapsed_total";
  const [l, r] = { elapsed_total: [mmss(pos), mmss(len)], elapsed_remaining: [mmss(pos), "-" + mmss(len - pos)],
    remaining: ["", "-" + mmss(len - pos)], elapsed: [mmss(pos), ""] }[fmt] || [mmss(pos), mmss(len)];
  $("#vpl").textContent = l; $("#vpr").textContent = r;
  const f = $("#vpf"); f.style.width = (pos / len * 100).toFixed(2) + "%";
  if (pg && pg.color) f.style.background = pg.color;
  el.querySelector(".track").style.display = pg && pg.style === "time" ? "none" : "";
  el.querySelector(".times").style.display = pg && pg.style === "bar" ? "none" : "";
}, 500);
function openViz() {
  const ch = channels[idx];
  if (!isMusicCh(ch)) return note("The visualizer is for music channels");
  if (castDev || REMOTE_ONLY) return note("The visualizer works when the channel plays on this screen");
  const cur = vizCfg.on ? vizCfg.id : "off";
  const item = (id, label, sub, cls = "") => `<button class="dev ${cls} ${cur === id ? "on" : ""}" data-viz="${esc(id)}">${cur === id ? "✓ " : ""}${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ""}</button>`;
  $("#vizlist").innerHTML = item("off", "Off", "Show the music video", "wide") +
    item("cycle", "Cycle through all", `A new one every ${fmtEvery(vizCfg.every)}`, "wide") +
    `<button class="dev wide" data-every="1">Change every: <b>${fmtEvery(vizCfg.every)}</b><small>Press to change how long each one stays when cycling</small></button>` +
    `<div class="grp">SHOWPIECES<small>drawn by the graphics chip</small></div>` +
    VIZ.list.filter((v) => v.gpu).map((v) => item(v.id, v.name)).join("") +
    `<div class="grp">CLASSICS</div>` +
    VIZ.list.filter((v) => !v.gpu).map((v) => item(v.id, v.name)).join("");
  $$("#vizlist [data-viz]").forEach((b) => (b.onclick = async () => {
    haptic();
    const id = b.dataset.viz;
    vizCfg.on = id !== "off";
    if (vizCfg.on) vizCfg.id = id;
    store.set("jfb-viz", JSON.stringify(vizCfg));
    closeViz();
    if (vizCfg.on && window.VIZ) await VIZ.tryAudio(video);     // this press lets the page listen to the sound
    vizApply();
    note(vizCfg.on ? `Visualizer: ${vizName(id)}` : "Visualizer off", 2200);
  }));
  $("#vizlist [data-every]").onclick = () => {
    vizCfg.every = VIZ_EVERY[(VIZ_EVERY.indexOf(+vizCfg.every) + 1) % VIZ_EVERY.length] || 30;
    store.set("jfb-viz", JSON.stringify(vizCfg));
    if (document.body.classList.contains("viz")) vizApply();
    openViz(); $("#vizlist [data-every]").focus();
  };
  $("#vizpick").classList.add("on");
  const f = $("#vizlist .dev.on") || $("#vizlist .dev");
  if (f) { f.focus(); f.scrollIntoView({ block: "nearest" }); }
}
function closeViz() { $("#vizpick").classList.remove("on"); if (document.activeElement) document.activeElement.blur(); }
$("#vizclose").onclick = closeViz;

// ---------------------------------------------------------------- viewer actions: subtitles and skip
function note(text, ms = 3500) {
  const n = $("#note"); n.textContent = text; n.classList.add("on");
  clearTimeout(note.t); note.t = setTimeout(() => n.classList.remove("on"), ms);
}
async function tvapi(method, path, body) {
  const r = await fetch("/api/tv/" + path, { method, headers: authHeaders(body ? { "Content-Type": "application/json" } : {}),
    body: body ? JSON.stringify(body) : undefined });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(d.error || r.statusText); e.data = d; if (r.status === 401 && d.profile_expired) profileExpired(); throw e; }
  return d;
}
const tvChannel = () => channels[idx];
async function openSubs() {
  const ch = tvChannel(); if (!ch) return;
  if (ch.type === "guide" || ch.type === "weather") return note("This channel has no subtitles");
  $("#subpick").classList.add("on");
  $("#sublist").innerHTML = ""; $("#subhint").textContent = "Looking for subtitles…";
  $("#subclose").focus();
  try { drawSubs(await tvapi("GET", "subtitles/" + ch.id), ch); }
  catch (e) { $("#subhint").textContent = e.message; }
}
function closeSubs() { $("#subpick").classList.remove("on"); if (document.activeElement) document.activeElement.blur(); }
function drawSubs(d, ch) {
  $("#subhint").innerHTML = `${esc(d.title || "")}${d.shared ? "<br>Other TVs watching this channel see the change too." : ""}`;
  const opts = [{ id: "auto", label: "Automatic (channel setting)", sub: d.auto }, { id: "off", label: "Off" }, ...d.options];
  const showing = d.current !== "off" && (d.current !== "auto" || d.auto_on);
  $("#sublist").innerHTML = opts.map((o) => `<button class="dev ${d.current === o.id ? "on" : ""}" data-sid="${esc(o.id)}">${d.current === o.id ? "✓ " : ""}${esc(o.label)}${o.sub ? `<small>${esc(o.sub)}</small>` : ""}</button>`).join("") +
    (d.options.length ? "" : `<p class="hint">This show has no subtitle tracks to choose from.</p>`) +
    (showing ? `<div class="subtime"><div class="lbl">Subtitle timing <b id="subdelay"></b></div>
      <div class="row">${[-5, -1, 1, 5].map((s) => `<button class="tb" data-dt="${s}">${s > 0 ? "+" : "−"}${Math.abs(s)} s</button>`).join("")}<button class="tb" data-dt="0">Reset</button></div>
      <p class="hint">Words come before they're said? Press +. After? Press −.</p></div>` : "");
  // move the subtitles: the change is sent once the buttons have been left alone for a moment (each one restarts
  // the picture at the point it's at)
  let delay = +d.delay || 0, sendT = 0;
  const showDelay = () => { const el = $("#subdelay"); if (el) el.textContent = delay ? `${delay > 0 ? "+" : "−"}${Math.abs(delay)} s ${delay > 0 ? "later" : "earlier"}` : "as in the file"; };
  showDelay();
  $$("#sublist [data-dt]").forEach((b) => (b.onclick = () => {
    haptic();
    const dt = +b.dataset.dt;
    delay = dt ? Math.max(-600, Math.min(600, Math.round((delay + dt) * 10) / 10)) : 0;
    showDelay();
    clearTimeout(sendT);
    sendT = setTimeout(async () => {
      try { await tvapi("POST", "subtitles/" + ch.id, { delay }); note(delay ? `Subtitles ${Math.abs(delay)} s ${delay > 0 ? "later" : "earlier"}` : "Subtitle timing reset"); }
      catch (e) { $("#subhint").textContent = e.message; }
    }, 1400);
  }));
  $$("#sublist [data-sid]").forEach((b) => (b.onclick = async () => {
    haptic();
    const o = opts.find((x) => x.id === b.dataset.sid);
    $("#subhint").textContent = "Switching…";
    try {
      await tvapi("POST", "subtitles/" + ch.id, { id: o.id });
      closeSubs();
      note(o.id === "auto" ? "Subtitles: automatic" : o.id === "off" ? "Subtitles off" : `Subtitles: ${o.label}`);
    } catch (e) { $("#subhint").textContent = e.message; }
  }));
  const cur = $("#sublist .dev.on") || $("#sublist .dev");
  if (cur) cur.focus();
}
let skipInfo = null, skipArmed = 0;
async function loadSkip() {
  try { skipInfo = (await tvapi("GET", "remote")).skip; } catch { }
  drawSkip();
}
function drawSkip() {
  const off = !skipInfo || skipInfo.mode === "off";
  $("#skipbtn").style.display = off ? "none" : "";
  $("#rskip").style.display = off ? "none" : "";
  const lbl = skipInfo && skipInfo.mode === "limited" ? `Skip · ${skipInfo.left}` : "Skip";
  $("#skiplbl").textContent = lbl; $("#rskip span").textContent = lbl;
}
const fmtClock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
async function doSkip() {
  const ch = tvChannel(); if (!ch) return;
  if (ch.type === "guide" || ch.type === "weather") return note("There's nothing to skip on this channel");
  if (skipInfo && skipInfo.mode === "limited" && skipInfo.left <= 0)
    return note(`No skips left${skipInfo.next_at ? ` · the next one frees up at ${fmtClock(skipInfo.next_at)}` : ""}`);
  if (Date.now() - skipArmed > 4000) {      // two presses, so one stray click can't use up a skip
    skipArmed = Date.now();
    const what = ch.now && ch.now.kind === "program" ? ch.now.title : "what's on";
    return note(`Press Skip again to skip ${what}` + (skipInfo && skipInfo.mode === "limited" ? ` (${skipInfo.left} left)` : ""));
  }
  skipArmed = 0;
  try {
    const d = await tvapi("POST", "skip/" + ch.id);
    skipInfo = d.skip; drawSkip();
    showOSD("⏭");
    const s = d.skip;
    note(`Skipped ${d.skipped}` + (s.mode === "limited" ? ` · ${s.left} skip${s.left === 1 ? "" : "s"} left` +
      (s.left === 0 && s.next_at ? ` until ${fmtClock(s.next_at)}` : "") : ""));
    setTimeout(() => showBanner(true), 2500);
  } catch (e) {
    if (e.data && e.data.skip) { skipInfo = e.data.skip; drawSkip(); }
    note(e.message, 5000);
  }
}
document.addEventListener("mousemove", (e) => { if (!APP && (e.movementX || e.movementY)) showUI(); });
// touch: tap shows the controls, swipe up/down changes channel (only while watching here)
let touchStart = null;
const overlayOpen = () => castDev || REMOTE_ONLY || whoOpen() || $("#guide").classList.contains("on") || $("#castpick").classList.contains("on") || $("#subpick").classList.contains("on") || $("#vizpick").classList.contains("on");
document.addEventListener("touchstart", (e) => { touchStart = e.target.closest("#controls, #guide, #castpick, #subpick, #vizpick, #remote, #power, #lock, #who, #msg") ? null : e.touches[0].clientY; }, { passive: true });
document.addEventListener("touchend", (e) => {
  if (touchStart === null || overlayOpen()) return;
  const dy = e.changedTouches[0].clientY - touchStart; touchStart = null;
  if (Math.abs(dy) > 60) action(dy < 0 ? "up" : "down");
  else if (document.body.classList.contains("ui")) document.body.classList.remove("ui");
  else { showUI(); showBanner(); }
});

// ---------------------------------------------------------------- start
function toast(text) {
  const m = $("#msg"); m.textContent = text; m.style.display = "block";
  setTimeout(() => { if (m.textContent === text) m.style.display = "none"; }, 3500);
}
// ---------------------------------------------------------------- screen off (sleep): black picture, sound keeps going
let dark = false, darkHintTimer = null, sleepTimer = null;
function screenOff(off, why) {
  if (off && (castDev || REMOTE_ONLY)) { toast("Screen off works when the channel is playing on this screen"); return; }
  if (!!off !== dark) clog(off ? "screen off" : "screen on", why || (off ? "button" : "key"));
  dark = !!off;
  const b = $("#blackout");
  b.classList.toggle("on", dark);
  vizApply();
  clearTimeout(darkHintTimer);
  if (dark) {
    toggleGuide(false);
    $("#banner").classList.remove("on");
    document.body.classList.remove("ui");
    $("#wakehint").textContent = APP ? "Press any button on the remote to turn the picture back on" : "Press any key or tap the screen to turn the picture back on";
    b.querySelector(".hint").classList.remove("gone");
    darkHintTimer = setTimeout(() => b.querySelector(".hint").classList.add("gone"), 4000);   // then truly black
  } else {
    armSleep();          // on a sleep channel the screen goes dark again after its delay
  }
}
$("#blackout").addEventListener("click", (e) => { e.stopPropagation(); screenOff(false); });
$("#blackout").addEventListener("touchend", (e) => { e.preventDefault(); e.stopPropagation(); screenOff(false); });
// sleep channels: the screen turns itself off a few minutes after you tune in or last touch anything
function armSleep() {
  clearTimeout(sleepTimer);
  const ch = channels[idx], mins = ch && +ch.screen_off_minutes;
  if (!mins || castDev || REMOTE_ONLY || dark) return;
  sleepTimer = setTimeout(() => {
    const cur = channels[idx];
    if (cur && cur.id === ch.id && !$("#guide").classList.contains("on") && !$("#lock").classList.contains("on"))
      screenOff(true, `sleep channel ${ch.number} after ${mins} min`);
    else armSleep();
  }, mins * 60000);
}
["keydown", "click", "touchstart"].forEach((ev) => document.addEventListener(ev, () => { if (!dark && sleepTimer) armSleep(); }, true));

async function powerOn() {
  if (on) return;
  on = true;
  $("#power").remove();
  stopPowerWait();
  await profilesStart();
  await Promise.all([loadChannels().catch(() => { }), refreshLock()]);
  if (!channels.length) {
    noChannels();
    setInterval(() => { if ($("#guide").classList.contains("on")) refreshGuide(); }, 30000);
    return;
  }
  let want = decodeURIComponent(location.hash.slice(1)) || store.get(lastKey()) || store.get("jfb-last");
  const i0 = channels.findIndex((c) => String(c.number) === String(want));
  idx = i0 >= 0 ? i0 : 0;
  try {   // were we the remote for a Chromecast last time? pick up where we left off if it's still showing our channel
    const saved = JSON.parse(store.get("jfb-cast") || "null");
    if (saved) {
      const d = await capi("devices");
      const dev = (d.devices || []).find((x) => x.id === saved.id);
      if (dev && dev.channel) return attach(dev, dev.channel);
    }
  } catch { }
  loadSkip();
  setInterval(() => { if (!document.hidden) loadSkip(); }, 60000);
  if (REMOTE_ONLY) return openCastPicker();
  tune(idx);
  if (!APP) showUI();          // the TV app opens its menu bar with OK
  setInterval(() => { if ($("#guide").classList.contains("on")) refreshGuide(); }, 30000);
  setInterval(() => { if (!document.hidden && nowInfoStale(channels[idx])) loadChannels().catch(() => { }); }, 30000);
}
if (APP) $("#guide .hint").textContent = "▲▼ choose · OK watch · Back close";

// ---------------------------------------------------------------- TV app updates
// The server keeps the newest Bumperline.apk; when it's newer than this app, offer to install it. Apps from 1.5 on
// download and install it themselves (Android asks to confirm); older ones are told where to get it.
const auOpen = () => $("#appupd").classList.contains("on");
let auLatest = null;
function auClose(snooze) {
  $("#appupd").classList.remove("on", "working");
  if (snooze && auLatest) store.set("jfb-appupd", JSON.stringify({ v: auLatest.versionCode, until: Date.now() + snooze }));
  if (document.activeElement) document.activeElement.blur();
}
async function checkAppUpdate() {
  if (!APP || !NATIVE) return;
  if (!on || dark || whoOpen()) { setTimeout(checkAppUpdate, 15000); return; }     // once someone is watching
  const mine = typeof NATIVE.appVersion === "function" ? Number(NATIVE.appVersion()) || 0 : 0;
  let d;
  try { d = await (await fetch("/api/tvapp/latest", { cache: "no-store" })).json(); } catch { return; }
  // apps before 1.5 (build 6) can't say their version; they're at most build 5, so only a newer build is news to them
  if (!d || !d.available || !d.prompt || !d.versionCode || d.versionCode <= (mine || 5)) return;
  try { const s = JSON.parse(store.get("jfb-appupd") || "null"); if (s && s.v === d.versionCode && s.until > Date.now()) return; } catch { }
  if (whoOpen() || auOpen()) return;
  auLatest = d;
  const self = mine > 0;
  $("#aumsg").textContent = self
    ? `Version ${d.versionName || d.versionCode} of the TV app is ready on your server. It takes a few seconds; you'll be asked to confirm.`
    : `Version ${d.versionName || d.versionCode} of the TV app is ready. This version can't update itself: install it once from ${location.host}/app.apk (with the Downloader app, as before), and later updates install from here.`;
  $("#aunow").style.display = self ? "" : "none";
  $("#aulater").textContent = self ? "Later" : "OK";
  $("#appupd").classList.add("on");
  (self ? $("#aunow") : $("#aulater")).focus();
}
$("#aunow").onclick = () => {
  $("#appupd").classList.add("working");
  $("#aumsg").textContent = "Starting the download…";
  try { NATIVE.installUpdate(auLatest.url); } catch (e) { $("#aumsg").textContent = "This app can't update itself: " + e.message; }
};
$("#aulater").onclick = () => auClose(auLatest && $("#aunow").style.display === "none" ? 3650 * 864e5 : 3 * 864e5);
window.tvAppUpdate = (state, msg) => {      // progress from the app's installer
  $("#appupd").classList.add("on");
  $("#aumsg").textContent = msg;
  $("#appupd").classList.toggle("working", state === "downloading" || state === "installing");
  if (state === "downloading" || state === "installing") $("#aulater").focus();
  if (state === "allow" || state === "error" || state === "cancelled") {
    $("#aunow").style.display = ""; $("#aunow").textContent = "Try again"; $("#aunow").focus();
  }
  if (state === "done") setTimeout(() => auClose(0), 2500);
};
if (APP) { setTimeout(checkAppUpdate, 8000); setInterval(() => { if (!document.hidden) checkAppUpdate(); }, 6 * 3600 * 1000); }
// Browsers only play sound after a tap or a key press. With profiles on, the TV page lands straight on Who's
// watching?: choosing a profile is that tap. Without a picker to tap (profiles off, or this TV remembers its
// profile), the "Turn on the TV" screen asks for one instead.
let powerWait = null;
function stopPowerWait() { clearTimeout(powerWait); }
if (REMOTE_ONLY || APP) {
  // no video on the phone / the TV app may autoplay: no need to wait for a tap before starting
  powerOn();
} else {
  $("#power").onclick = powerOn;
  powerWait = setTimeout(() => $("#power").classList.add("on"), 1500);     // server slow to answer: show it anyway
  profilesCheck().then((st) => { if (on) return; if (st === "ask") powerOn(); else $("#power").classList.add("on"); })
    .catch(() => $("#power").classList.add("on"));
}
updateMuteIcons();
