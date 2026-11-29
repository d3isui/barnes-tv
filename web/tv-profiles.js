/* Viewer profiles on the TV page and the TV app: "Who's watching?", PIN / password sign-in, adding and editing a
   profile. Loaded before tv.js and only run from it (it uses tv.js's helpers: $, $$, esc, store, APP, channels...).
   The server decides what each profile may watch; this page only sends its profile sign-in along. */
let profCfg = null, prof = null, profState = null, profStale = "", whoScreen = null, whoResolve = null, codeFor = null, codeBuf = "", whoExpiring = false;
const LOCK_IC = '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>';
const PLUS_IC = '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';

const profTok = () => (prof && prof.token) || "";
const lastKey = () => "jfb-last" + (prof ? "-" + prof.id : "");
function saveProf() {
  store.set("jfb-profile", prof ? JSON.stringify({ token: prof.token, id: prof.id, kind: prof.kind, exit: !!prof.exit_locked }) : "");
}
function savedProf() { try { return JSON.parse(store.get("jfb-profile") || "null"); } catch { return null; } }
async function papi(method, path, body, raw, token) {
  const opt = { method, headers: {} };
  const tok = token ?? profTok();
  if (tok) opt.headers["X-Profile"] = tok;
  if (raw) { opt.body = raw; opt.headers["Content-Type"] = raw.type || "application/octet-stream"; }
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch("/api/tvprofiles/" + path, opt);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(d.error || r.statusText); e.status = r.status; e.expired = !!d.profile_expired; throw e; }
  return d;
}
const kindLabel = (p) => p.kind === "kids" ? "Kids" : p.kind === "guest" ? "No sign-in needed" : "";
const codeName = (p) => p.lock === "pin" ? "PIN" : "password";

// ---------------------------------------------------------------- start-up
// Works out how this device starts: "off" (no profiles), "auto" (already signed in: a Kids TV, or the admin turned
// off asking every time) or "ask" (show Who's watching?).
async function profilesCheck() {
  profStale = "";
  try { profCfg = await papi("GET", "list", undefined, undefined, ""); } catch { profCfg = null; }
  if (!profCfg || !profCfg.enabled) { prof = null; drawProfButtons(); return (profState = "off"); }
  const saved = savedProf();
  if (saved && saved.token) {
    try {
      const me = await papi("GET", "me", undefined, undefined, saved.token);
      prof = Object.assign(me, { token: saved.token });
      saveProf();
      // a Kids TV stays in its Kids profile; otherwise ask, unless the admin turned the question off
      if (me.exit_locked || !profCfg.ask_each_time) { drawProfButtons(); return (profState = "auto"); }
      profStale = saved.token; prof = null;      // asking again: a locked profile needs its code again
    } catch (e) {
      prof = null;
      if (saved.exit && saved.id) {      // a Kids TV lost its sign-in: straight back into the Kids profile
        const p = profCfg.profiles.find((x) => x.id === saved.id && x.kind === "kids");
        if (p) { try { await signIn(p, ""); return (profState = "auto"); } catch { } }
      }
    }
  }
  return (profState = "ask");
}
// Resolves once this device is signed in to a profile (or straight away when profiles are off).
async function profilesStart() {
  if (!profState) await profilesCheck();
  if (profState === "ask") {
    await openWho("pick");
    if (profStale && profStale !== profTok()) papi("POST", "logout", {}, undefined, profStale).catch(() => { });
    profStale = "";
  }
  profState = null;         // next time (e.g. signed out from the admin page) look again
}
async function signIn(p, code) {
  const old = profTok();
  const d = await papi("POST", "login", { id: p.id, code }, undefined, "");
  if (old && old !== d.token) papi("POST", "logout", {}, undefined, old).catch(() => { });
  prof = Object.assign(d.profile, { token: d.token });
  saveProf(); drawProfButtons();
}
// the server says this sign-in is gone (profile deleted, signed out from the admin page)
async function profileExpired() {
  if (whoExpiring) return;
  whoExpiring = true;
  try {
    stopLocal();
    await profilesStart();
    await afterProfileChange("switched");
  } finally { whoExpiring = false; }
}
// after a switch: this profile's channels, on the channel it watched last. After an edit: stay put if possible.
async function afterProfileChange(how) {
  const cur = channels[idx] && channels[idx].id;
  try { await loadChannels(); } catch { }
  if (!channels.length) { stopLocal(); return noChannels(); }
  $("#msg").style.display = "none";
  if (typeof loadSkip === "function") loadSkip();       // each profile can have its own skips
  if (how === "edited") {
    const i = channels.findIndex((c) => c.id === cur);
    if (i >= 0) { if (i !== idx || !player) tune(i); else idx = i; return; }
  }
  const want = store.get(lastKey());
  const i0 = channels.findIndex((c) => String(c.number) === String(want));
  idx = i0 >= 0 ? i0 : 0; prevIdx = null;
  tune(idx);
}
function noChannels() {
  $("#msg").innerHTML = prof ? `There's nothing to watch on ${esc(prof.name)}'s profile yet.<br><small>${APP ? "Press OK" : "Press G or tap here"} to open the guide and switch profiles.</small>`
    : "No channels are on the air yet.";
  $("#msg").style.display = "block";
  $("#msg").onclick = prof ? () => toggleGuide(true) : null;
}

// ---------------------------------------------------------------- the profile buttons (guide header, remote)
function drawProfButtons() {
  const html = prof ? `<img src="${esc(prof.avatar_url)}" alt=""><span>${esc(prof.name)}</span>` : "";
  const bar = $("#profbar");
  if (bar) { bar.innerHTML = prof ? `<i><img src="${esc(prof.avatar_url)}" alt=""></i><span>${esc(prof.name)}</span>` : ""; bar.style.display = prof ? "" : "none"; }
  for (const id of ["#gprof", "#rprof"]) {
    const b = $(id); if (!b) continue;
    b.innerHTML = html; b.style.display = prof ? "" : "none";
  }
}
async function profileMenu() {
  if (!prof) return;
  toggleGuide(false);
  const how = await openWho("menu");
  if (how) await afterProfileChange(how);
}

// ---------------------------------------------------------------- the "Who's watching?" overlay
function openWho(screen) {
  $("#who").classList.add("on");
  $("#banner").classList.remove("on");
  document.body.classList.remove("ui");
  return new Promise((resolve) => {
    whoResolve = resolve;
    if (screen === "menu") whoMenu(); else whoPick();
  });
}
function whoFinish(how) {
  $("#who").classList.remove("on");
  whoScreen = null;
  const r = whoResolve; whoResolve = null;
  if (r) r(how || null);
}
const whoBox = () => $("#who .wbox");
function whoFocus(sel) {
  const el = typeof sel === "string" ? $(sel) : sel;
  if (el) { el.focus({ preventScroll: true }); el.scrollIntoView({ block: "nearest" }); }
}
function avatarImg(url, cls = "av") { return `<span class="${cls}"><img src="${esc(url)}" alt=""></span>`; }

function whoPick() {
  whoScreen = "pick";
  const list = (profCfg && profCfg.profiles) || [];
  const last = (savedProf() || {}).id;
  const canAdd = profCfg && profCfg.allow_create;
  whoBox().innerHTML = `<h1>Who's watching?</h1>
    <div class="tiles">${list.map((p) => `<button class="ptile" data-id="${esc(p.id)}">${avatarImg(p.avatar_url)}
        <b>${esc(p.name)}</b><small>${p.lock !== "none" && p.kind !== "kids" ? LOCK_IC + (p.kind === "regular" ? (p.lock === "pin" ? " PIN" : " Password") : "") : ""}${esc(kindLabel(p))}</small></button>`).join("")}
      ${canAdd ? `<button class="ptile add" data-w="add"><span class="av">${PLUS_IC}</span><b>Add profile</b><small></small></button>` : ""}</div>
    ${!list.length && !canAdd ? `<p class="sub">No profiles are set up yet. Add them in the admin page under <b>Profiles</b>.</p>` : ""}
    ${prof ? `<button class="wbtn" data-w="close">Back to TV</button>` : ""}`;
  wireWho();
  whoFocus($(`#who .ptile[data-id="${CSS.escape(last || "")}"]`) || $("#who .ptile"));
}
function whoMenu() {
  whoScreen = "menu";
  whoBox().innerHTML = `${avatarImg(prof.avatar_url, "av big")}<h1>${esc(prof.name)}</h1>
    ${prof.kind === "kids" ? `<p class="sub">Kids profile: only Kids channels.${prof.exit_locked ? " Switching profiles needs the code." : ""}</p>` : ""}
    <div class="wrow center">
      <button class="wbtn primary" data-w="switch">Switch profile</button>
      ${prof.kind !== "guest" ? `<button class="wbtn" data-w="edit">Edit profile</button>` : ""}
      <button class="wbtn" data-w="close">Back to TV</button></div>`;
  wireWho();
  whoFocus("#who [data-w=switch]");
}
function whoCode(p, purpose) {
  codeFor = { p, purpose }; codeBuf = "";
  whoScreen = p.lock === "pin" ? "pin" : "pw";
  const title = purpose === "leave" ? `Enter the ${codeName(p)} to leave ${esc(p.name)}` : `Enter ${esc(p.name)}'s ${codeName(p)}`;
  whoBox().innerHTML = `${avatarImg(p.avatar_url, "av big")}<h2>${title}</h2>
    ${whoScreen === "pin" ? `<div id="wpin"></div><div class="keys wkeys">
      ${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => `<button data-c="${n}">${n}</button>`).join("")}
      <button data-c="back" aria-label="Delete"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 5h11v14H9l-6-7z"/><path d="M12.5 9.5l5 5M17.5 9.5l-5 5"/></svg></button>
      <button data-c="0">0</button><button data-c="go">✓</button></div>`
      : `<div class="wrow center"><input type="password" id="wpw" autocomplete="off" placeholder="Password"><button class="wbtn primary" data-w="pwgo">OK</button></div>`}
    <div class="wmsg" id="wmsg"></div>
    <button class="wbtn" data-w="${purpose === "leave" ? "menu" : "pick"}">Cancel</button>`;
  wireWho();
  whoFocus(whoScreen === "pin" ? '#who [data-c="5"]' : "#wpw");
}
function codeKey(k) {
  haptic();
  if (k === "back") codeBuf = codeBuf.slice(0, -1);
  else if (k === "go") return codeSubmit(codeBuf);
  else if (codeBuf.length < 8) codeBuf += k;
  $("#wpin").textContent = "•".repeat(codeBuf.length);
  $("#wmsg").textContent = "";
}
async function codeSubmit(code) {
  if (!code || !codeFor) return;
  const { p, purpose } = codeFor;
  try {
    if (purpose === "leave") {
      await papi("POST", "logout", { code });
      prof = null; saveProf(); drawProfButtons();
      profCfg = await papi("GET", "list", undefined, undefined, "").catch(() => profCfg);
      return whoPick();
    }
    await signIn(p, code);
    whoFinish("switched");
  } catch (e) {
    codeBuf = "";
    if ($("#wpin")) $("#wpin").textContent = "";
    if ($("#wpw")) $("#wpw").value = "";
    $("#wmsg").textContent = e.message;
    const b = whoBox(); b.classList.remove("shake"); void b.offsetWidth; b.classList.add("shake");
  }
}
async function choose(p) {
  if (prof && prof.id === p.id && whoResolve) return whoFinish(null);    // already this profile
  if (p.kind !== "kids" && p.lock !== "none") return whoCode(p, "in");
  try { await signIn(p, ""); whoFinish("switched"); }
  catch (e) { toast(e.message); }
}
async function switchProfile() {
  if (prof && prof.exit_locked) return whoCode(prof, "leave");
  profCfg = await papi("GET", "list", undefined, undefined, "").catch(() => profCfg);
  whoPick();
}

// ---------------------------------------------------------------- add / edit a profile
let editState = null;
async function whoEdit(mode) {
  whoScreen = "edit";
  const me = mode === "me" ? prof : null;
  editState = { mode, avatar: me ? me.avatar : "a:" + (1 + Math.floor(Math.random() * 15)), file: null, kind: "regular",
    lock: me ? me.lock : "none", hidden: new Set(me ? me.hidden || [] : []), del: false };
  let all = [];
  if (me) { try { all = (await (await fetch("/api/channels")).json()).filter((c) => c.enabled); all.sort((a, b) => a.number - b.number); } catch { } }
  const gallery = ((profCfg && profCfg.gallery) || []).slice();
  if (me && me.avatar.startsWith("u:") && !gallery.some((g) => g.ref === me.avatar)) gallery.unshift({ ref: me.avatar, url: me.avatar_url });
  whoBox().innerHTML = `<h1>${me ? "Edit profile" : "Add a profile"}</h1>
    <div class="wform">
      <label class="t">Name<input type="text" id="wname" maxlength="24" value="${esc(me ? me.name : "")}" placeholder="Who's this?" autocomplete="off"></label>
      <div class="t">Picture<div class="avgrid">${gallery.map((g) => `<button class="avpick ${g.ref === editState.avatar ? "on" : ""}" data-av="${esc(g.ref)}"><img src="${esc(g.url)}" alt=""></button>`).join("")}
        ${APP ? "" : `<label class="avpick upload" title="Use your own picture">${PLUS_IC}<input type="file" id="wfile" accept="image/*" hidden></label>`}</div></div>
      ${me ? "" : `<div class="t">Type<div class="seg"><button class="wbtn on" data-kind="regular">Everyone</button><button class="wbtn" data-kind="kids">Kids — only Kids channels</button></div></div>`}
      <div class="t"><span id="wlocklabel"></span><div class="seg">
        <button class="wbtn" data-lock="none">No lock</button><button class="wbtn" data-lock="pin">PIN</button><button class="wbtn" data-lock="password">Password</button></div>
        <input type="password" id="wcode" autocomplete="new-password" style="display:none">
        ${me && me.has_code ? `<input type="password" id="wcur" autocomplete="off" placeholder="Current ${codeName(me)} (only to change or remove it)">` : ""}</div>
      ${me ? (me.kind === "kids" ? `<p class="sub">Kids profiles only show Kids channels.</p>` : "") +
        `<div class="t"><span>Channels on this profile <small>· choose one to hide or show it</small></span><div class="chlist">${all.map((c) => {
          const kidsOff = me.kind === "kids" && !c.kids;
          return `<button class="chk ${kidsOff || editState.hidden.has(c.id) ? "off" : ""}" data-ch="${esc(c.id)}" ${kidsOff ? "disabled" : ""}>
            <img src="${esc(c.logo_url)}" alt=""><span><b>${esc(c.number)}</b> ${esc(c.name)}</span><span class="tick">${kidsOff ? "" : editState.hidden.has(c.id) ? "Hidden" : "✓"}</span></button>`;
        }).join("")}</div></div>` : `<p class="sub">You can hide channels from this profile once it's made.</p>`}
      <div class="wmsg" id="wmsg"></div>
      <div class="wrow">
        ${me && me.by !== "admin" ? `<button class="wbtn danger" data-w="delete" style="margin-right:auto">Delete profile</button>` : ""}
        <button class="wbtn" data-w="${me ? "menu" : "pick"}">Cancel</button><button class="wbtn primary" data-w="save">Save</button></div>
    </div>`;
  drawLock();
  wireWho();
  whoFocus("#wname");
}
function drawLock() {
  const s = editState, me = s.mode === "me" ? prof : null, kids = me ? me.kind === "kids" : s.kind === "kids";
  $$("#who [data-lock]").forEach((b) => b.classList.toggle("on", b.dataset.lock === s.lock));
  $("#wlocklabel").textContent = kids ? "Code to leave this profile (so it stays on Kids channels)" : "Lock";
  const code = $("#wcode");
  code.style.display = s.lock === "none" ? "none" : "";
  code.inputMode = s.lock === "pin" ? "numeric" : "text";
  const keeping = me && me.has_code && me.lock === s.lock;
  const cur = $("#wcur");     // the current code is only needed to change or remove it
  if (cur) cur.style.display = me.lock !== s.lock || code.value ? "" : "none";
  code.placeholder = s.lock === "pin" ? `${keeping ? "New PIN (leave empty to keep it)" : "Choose a PIN (4–8 digits)"}` : `${keeping ? "New password (leave empty to keep it)" : "Choose a password"}`;
}
async function whoSave() {
  const s = editState, me = s.mode === "me";
  const body = { name: $("#wname").value.trim(), lock: s.lock };
  if (!s.file) body.avatar = s.avatar;
  const code = $("#wcode").value;
  if (s.lock !== "none" && code) body.code = code;
  if (s.lock === "pin" && code && !/^\d{4,8}$/.test(code)) return ($("#wmsg").textContent = "A PIN is 4 to 8 digits");
  try {
    if (me) {
      body.hidden = [...s.hidden];
      if ($("#wcur")) body.current = $("#wcur").value;
      const d = await papi("PUT", "me", body);
      prof = Object.assign(d, { token: prof.token });
    } else {
      body.kind = s.kind;
      const d = await papi("POST", "create", body, undefined, "");
      const old = profTok();
      if (old) papi("POST", "logout", {}, undefined, old).catch(() => { });
      prof = Object.assign(d.profile, { token: d.token });
    }
    if (s.file) {
      try { prof = Object.assign(await papi("POST", "me/avatar", undefined, s.file), { token: prof.token }); }
      catch (e) { toast("The picture didn't upload: " + e.message); }
    }
    saveProf(); drawProfButtons();
    profCfg = await papi("GET", "list", undefined, undefined, "").catch(() => profCfg);
    whoFinish(me ? "edited" : "switched");
  } catch (e) { $("#wmsg").textContent = e.message; }
}
async function whoDelete(btn) {
  const s = editState;
  if (!s.del) { s.del = true; btn.textContent = "Press again to delete"; return; }
  try {
    await papi("DELETE", "me", { current: $("#wcur") ? $("#wcur").value : "" });
    prof = null; saveProf(); drawProfButtons();
    profCfg = await papi("GET", "list", undefined, undefined, "").catch(() => profCfg);
    whoPick();
  } catch (e) { $("#wmsg").textContent = e.message; s.del = false; btn.textContent = "Delete profile"; }
}

// ---------------------------------------------------------------- clicks, keys and the TV remote
function wireWho() {
  $("#who").dataset.s = whoScreen;
  $$("#who [data-id]").forEach((b) => (b.onclick = () => { haptic(); choose(profCfg.profiles.find((p) => p.id === b.dataset.id)); }));
  $$("#who [data-c]").forEach((b) => (b.onclick = () => codeKey(b.dataset.c)));
  $$("#who [data-av]").forEach((b) => (b.onclick = () => {
    editState.avatar = b.dataset.av; editState.file = null;
    $$("#who .avpick").forEach((x) => x.classList.toggle("on", x === b));
  }));
  if ($("#wcode")) $("#wcode").oninput = drawLock;
  const file = $("#wfile");
  if (file) file.onchange = () => {
    const f = file.files[0]; if (!f) return;
    editState.file = f;
    const lab = file.closest("label");
    lab.style.backgroundImage = `url(${URL.createObjectURL(f)})`; lab.classList.add("on", "has");
    $$("#who .avpick[data-av]").forEach((x) => x.classList.remove("on"));
  };
  $$("#who [data-kind]").forEach((b) => (b.onclick = () => {
    editState.kind = b.dataset.kind;
    $$("#who [data-kind]").forEach((x) => x.classList.toggle("on", x === b)); drawLock();
  }));
  $$("#who [data-lock]").forEach((b) => (b.onclick = () => { editState.lock = b.dataset.lock; drawLock(); if (editState.lock !== "none") whoFocus("#wcode"); }));
  $$("#who [data-ch]").forEach((b) => (b.onclick = () => {
    const id = b.dataset.ch, h = editState.hidden;
    h.has(id) ? h.delete(id) : h.add(id);
    b.classList.toggle("off", h.has(id)); b.querySelector(".tick").textContent = h.has(id) ? "Hidden" : "✓";
  }));
  $$("#who [data-w]").forEach((b) => (b.onclick = () => {
    haptic();
    const w = b.dataset.w;
    if (w === "add") whoEdit("new");
    else if (w === "close") whoFinish(null);
    else if (w === "pick") whoPick();
    else if (w === "menu") prof ? whoMenu() : whoPick();
    else if (w === "switch") switchProfile();
    else if (w === "edit") whoEdit("me");
    else if (w === "save") whoSave();
    else if (w === "delete") whoDelete(b);
    else if (w === "pwgo") codeSubmit($("#wpw").value);
  }));
}
const whoOpen = () => $("#who").classList.contains("on");
// arrow keys move between the buttons on screen (TV remotes have no mouse): pick the nearest one in that direction
function whoNav(key) {
  const els = $$("#who button, #who input:not([type=file])").filter((el) => !el.disabled && el.offsetParent !== null);
  const cur = els.includes(document.activeElement) ? document.activeElement : null;
  if (!cur) return whoFocus(els[0]);
  const r = cur.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[key];
  let best = null, bestScore = Infinity;
  for (const el of els) {
    if (el === cur) continue;
    const q = el.getBoundingClientRect(), x = q.left + q.width / 2, y = q.top + q.height / 2;
    const along = (x - cx) * dx + (y - cy) * dy, across = Math.abs((x - cx) * dy) + Math.abs((y - cy) * dx);
    if (along <= 4) continue;
    const score = along + across * 2.5;
    if (score < bestScore) { bestScore = score; best = el; }
  }
  if (best) whoFocus(best);
}
function whoKey(e) {
  const k = e.key, t = e.target;
  const typing = t && t.tagName === "INPUT" && t.type !== "file";
  if (k === "Escape") { e.preventDefault(); return whoBack(); }
  if (whoScreen === "pin" && !typing) {
    if (/^[0-9]$/.test(k)) { e.preventDefault(); whoFocus('#who [data-c="go"]'); return codeKey(k); }   // then Enter = ✓
    if (k === "Backspace") { e.preventDefault(); return codeKey("back"); }
    if (k === "Enter" && !(t && t.dataset && t.dataset.c)) { e.preventDefault(); return codeKey("go"); }
  }
  if (k === "ArrowUp" || k === "ArrowDown" || (!typing && (k === "ArrowLeft" || k === "ArrowRight"))) { e.preventDefault(); return whoNav(k); }
  if (k === "Enter") {
    if (typing) { e.preventDefault(); return whoScreen === "pw" ? codeSubmit($("#wpw").value) : whoScreen === "edit" ? whoNav("ArrowDown") : null; }
    if (t && t.tagName === "BUTTON" && $("#who").contains(t)) { e.preventDefault(); t.click(); }
  }
}
// Back on the TV remote / Escape: one step back. False = nothing left to close (the app may close).
function whoBack() {
  if (whoScreen === "pin" || whoScreen === "pw") { codeFor && codeFor.purpose === "leave" ? whoMenu() : whoPick(); return true; }
  if (whoScreen === "edit") { editState && editState.mode === "me" ? whoMenu() : whoPick(); return true; }
  if (whoScreen === "menu" || (whoScreen === "pick" && prof)) { whoFinish(null); return true; }
  return false;
}
