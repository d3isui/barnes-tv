/* Music visualizers for the TV page and the TV app (music channels), in the spirit of Winamp and Windows Media Player.
   The browser listens to the channel's own sound (Web Audio) and draws on a canvas over the (hidden) video, so each
   TV can switch on its own and the server does no extra work. Stand-alone: tv.js drives it through window.VIZ. */
(() => {
  const TAU = Math.PI * 2;
  let actx = null, srcNode = null, anM = null, anL = null, anR = null, audioOk = false;
  let canvas = null, g = null, W = 0, H = 0, raf = 0, cur = null, curId = "", t0 = 0, lastT = 0, cycleT = 0;
  let opts = { every: 30, cycle: false, onSwitch: null, low: false };
  const fbuf = new Uint8Array(1024), wbuf = new Uint8Array(2048), lbuf = new Uint8Array(2048), rbuf = new Uint8Array(2048);
  // what each visualizer gets every frame
  const A = { t: 0, dt: 0.016, freq: new Float32Array(1024), wave: new Float32Array(1024), L: new Float32Array(512),
    R: new Float32Array(512), bass: 0, mid: 0, treb: 0, level: 0, beat: false, beatAmt: 0, vuL: 0, vuR: 0 };
  let avgBass = 0, beatCool = 0;

  // ---------------------------------------------------------------- audio
  function connect(video) {
    if (srcNode) return audioOk;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return false;
    if (!actx) actx = new AC();
    if (actx.state !== "running") { try { actx.resume(); } catch { } }
    // never route the sound into a context that isn't playing: that would silence the channel
    if (actx.state !== "running") return false;
    try {
      srcNode = actx.createMediaElementSource(video);
      anM = actx.createAnalyser(); anM.fftSize = 2048; anM.smoothingTimeConstant = 0.72;
      anL = actx.createAnalyser(); anL.fftSize = 1024; anL.smoothingTimeConstant = 0.5;
      anR = actx.createAnalyser(); anR.fftSize = 1024; anR.smoothingTimeConstant = 0.5;
      const split = actx.createChannelSplitter(2);
      srcNode.connect(actx.destination);
      srcNode.connect(anM);
      srcNode.connect(split); split.connect(anL, 0); split.connect(anR, 1);
      audioOk = true;
    } catch (e) { audioOk = false; }
    return audioOk;
  }
  function resume() { if (actx && actx.state === "suspended") { try { actx.resume(); } catch { } } }
  function analyse(now) {
    A.dt = Math.min(0.1, (now - lastT) / 1000 || 0.016); lastT = now; A.t = (now - t0) / 1000;
    if (audioOk) {
      anM.getByteFrequencyData(fbuf); anM.getByteTimeDomainData(wbuf);
      anL.getByteTimeDomainData(lbuf); anR.getByteTimeDomainData(rbuf);
    } else {                       // no audio access: a gentle synthetic signal so the picture still moves
      for (let i = 0; i < 1024; i++) fbuf[i] = Math.max(0, 140 - i * 0.25 + 60 * Math.sin(A.t * 3 + i * 0.05)) * (0.6 + 0.4 * Math.sin(A.t * 1.7));
      for (let i = 0; i < 2048; i++) wbuf[i] = lbuf[i] = rbuf[i] = 128 + 60 * Math.sin(i * 0.03 + A.t * 6) * Math.sin(A.t);
    }
    for (let i = 0; i < 1024; i++) { A.freq[i] = fbuf[i] / 255; A.wave[i] = (wbuf[i * 2] - 128) / 128; }
    let sl = 0, sr = 0;
    for (let i = 0; i < 512; i++) {
      A.L[i] = (lbuf[i * 2] - 128) / 128; A.R[i] = (rbuf[i * 2] - 128) / 128;
      sl += A.L[i] * A.L[i]; sr += A.R[i] * A.R[i];
    }
    A.vuL = A.vuL * 0.8 + Math.min(1, Math.sqrt(sl / 512) * 2.2) * 0.2;
    A.vuR = A.vuR * 0.8 + Math.min(1, Math.sqrt(sr / 512) * 2.2) * 0.2;
    const avg = (a, b) => { let s = 0; for (let i = a; i < b; i++) s += A.freq[i]; return s / (b - a); };
    A.bass = avg(1, 10); A.mid = avg(10, 120); A.treb = avg(120, 480); A.level = (A.bass + A.mid + A.treb) / 3;
    avgBass = avgBass * 0.94 + A.bass * 0.06;
    beatCool -= A.dt;
    A.beat = A.bass > avgBass * 1.25 + 0.04 && A.bass > 0.3 && beatCool <= 0;
    if (A.beat) beatCool = 0.22;
    A.beatAmt = A.beat ? 1 : A.beatAmt * 0.9;
  }
  // n bands spread like hearing (log scale), 0..1
  const bandCache = {};
  function bands(n, lo = 30, hi = 16000) {
    let edges = bandCache[n + ":" + lo + ":" + hi];
    if (!edges) {
      const ny = (actx ? actx.sampleRate : 48000) / 2;
      edges = []; for (let i = 0; i <= n; i++) edges.push(Math.max(1, Math.round(lo * Math.pow(hi / lo, i / n) / ny * 1024)));
      bandCache[n + ":" + lo + ":" + hi] = edges;
    }
    const out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const a = edges[i], b = Math.max(a + 1, edges[i + 1]);
      let m = 0; for (let k = a; k < b && k < 1024; k++) m = Math.max(m, A.freq[k]);
      out[i] = Math.min(1, m * (0.85 + i / n * 0.5));      // lift the treble a little, like a real analyser
    }
    return out;
  }
  // ---------------------------------------------------------------- drawing helpers
  const hsl = (h, s, l, a = 1) => `hsla(${((h % 360) + 360) % 360},${s}%,${l}%,${a})`;
  function fade(a, color = "0,0,0") { g.fillStyle = `rgba(${color},${a})`; g.fillRect(0, 0, W, H); }
  function clear(c = "#000") { g.fillStyle = c; g.fillRect(0, 0, W, H); }
  // the last frame drawn back over itself, zoomed / turned / hue-shifted: the "MilkDrop" trail look
  function feedback(zoom, rot, alpha, hue = 0, dx = 0, dy = 0) {
    g.save();
    g.globalAlpha = alpha;
    if (hue && "filter" in g) g.filter = `hue-rotate(${hue}deg)`;
    g.translate(W / 2 + dx, H / 2 + dy); g.rotate(rot); g.scale(zoom, zoom);
    g.drawImage(canvas, -W / 2, -H / 2, W, H);
    g.restore();
    if ("filter" in g) g.filter = "none";
  }
  // a small pixel buffer drawn scaled up (plasma, fire)
  function pixelBuffer(st, w, h) {
    if (!st.pb || st.pb.width !== w) {
      st.pb = document.createElement("canvas"); st.pb.width = w; st.pb.height = h;
      st.pbg = st.pb.getContext("2d"); st.img = st.pbg.createImageData(w, h);
    }
    return st.img;
  }
  function blitBuffer(st) {
    st.pbg.putImageData(st.img, 0, 0);
    g.imageSmoothingEnabled = true; g.drawImage(st.pb, 0, 0, W, H);
  }
  const rnd = (a, b) => a + Math.random() * (b - a);

  // ---------------------------------------------------------------- the visualizers
  const LIST = [
    { id: "bars", name: "Spectrum Bars", draw(st) {       // the classic Winamp analyser, with falling peak caps
      clear("#050508");
      const n = 36, b = bands(n), bw = W / n, peaks = st.peaks || (st.peaks = new Float32Array(n));
      for (let i = 0; i < n; i++) {
        const h = b[i] * H * 0.86;
        const grd = g.createLinearGradient(0, H, 0, H - H * 0.86);
        grd.addColorStop(0, "#00d26a"); grd.addColorStop(0.6, "#f5d300"); grd.addColorStop(1, "#ff3b30");
        g.fillStyle = grd; g.fillRect(i * bw + 2, H - h, bw - 4, h);
        peaks[i] = Math.max(peaks[i] - A.dt * 0.35, b[i]);
        g.fillStyle = "#fff"; g.fillRect(i * bw + 2, H - peaks[i] * H * 0.86 - 4, bw - 4, 3);
      }
    } },
    { id: "led", name: "LED Equalizer", draw(st) {         // a hi-fi graphic equalizer: lit blocks, green to red
      clear("#070707");
      const n = 20, rows = 18, b = bands(n), cw = W / n, rh = H * 0.9 / rows, hold = st.hold || (st.hold = new Float32Array(n));
      for (let i = 0; i < n; i++) {
        const lit = Math.round(b[i] * rows);
        hold[i] = Math.max(hold[i] - A.dt * 6, lit);
        for (let r = 0; r < rows; r++) {
          const on = r < lit || r === Math.floor(hold[i]);
          const col = r > rows * 0.8 ? [255, 50, 40] : r > rows * 0.55 ? [255, 200, 0] : [40, 230, 90];
          g.fillStyle = on ? `rgb(${col})` : `rgba(${col},0.08)`;
          g.fillRect(i * cw + cw * 0.12, H * 0.95 - (r + 1) * rh + rh * 0.15, cw * 0.76, rh * 0.7);
        }
      }
    } },
    { id: "mirror", name: "Mirror Bars", draw() {          // bars out from the middle, reflected below
      fade(0.35, "4,4,12");
      const n = 48, b = bands(n), bw = W / 2 / n, mid = H * 0.55;
      for (let i = 0; i < n; i++) {
        const h = b[i] * H * 0.48, hue = 200 + i * 3 + A.t * 20;
        for (const s of [-1, 1]) {
          const x = W / 2 + s * (i * bw) - (s < 0 ? bw : 0);
          g.fillStyle = hsl(hue, 90, 60); g.fillRect(x + 1, mid - h, bw - 2, h);
          g.fillStyle = hsl(hue, 90, 50, 0.25); g.fillRect(x + 1, mid + 2, bw - 2, h * 0.5);
        }
      }
    } },
    { id: "scope", name: "Oscilloscope", draw() {          // a glowing scope trace
      fade(0.28, "0,8,4");
      g.strokeStyle = "#39ff88"; g.lineWidth = Math.max(2, H / 180); g.shadowColor = "#39ff88"; g.shadowBlur = 14;
      g.beginPath();
      for (let i = 0; i < 1024; i += 2) { const x = i / 1023 * W, y = H / 2 + A.wave[i] * H * 0.38; i ? g.lineTo(x, y) : g.moveTo(x, y); }
      g.stroke(); g.shadowBlur = 0;
      g.strokeStyle = "rgba(57,255,136,0.12)"; g.lineWidth = 1;
      for (let k = 1; k < 8; k++) { g.beginPath(); g.moveTo(0, k * H / 8); g.lineTo(W, k * H / 8); g.stroke(); }
    } },
    { id: "radial", name: "Radial", draw(st) {             // bars around a circle that thumps with the bass
      fade(0.25);
      st.rot = (st.rot || 0) + A.dt * (0.2 + A.level);
      const n = 96, b = bands(n), r0 = H * (0.16 + A.bass * 0.08), cx = W / 2, cy = H / 2;
      g.lineWidth = Math.max(2, W / 300); g.lineCap = "round";
      for (let i = 0; i < n; i++) {
        const a = st.rot + i / n * TAU, len = b[i] * H * 0.3 + 2;
        g.strokeStyle = hsl(i / n * 360 + A.t * 30, 90, 60);
        g.beginPath(); g.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0);
        g.lineTo(cx + Math.cos(a) * (r0 + len), cy + Math.sin(a) * (r0 + len)); g.stroke();
      }
      g.fillStyle = hsl(A.t * 30, 80, 15 + A.beatAmt * 30); g.beginPath(); g.arc(cx, cy, r0 * 0.9, 0, TAU); g.fill();
    } },
    { id: "ambience", name: "Ambience", draw(st) {         // soft swirling colour (Windows Media Player style)
      feedback(1.012 + A.bass * 0.02, 0.004 + A.mid * 0.01, 0.86, 2);
      fade(0.07);
      const b = bands(6);
      g.globalCompositeOperation = "lighter";
      for (let i = 0; i < 6; i++) {
        const a = A.t * (0.3 + i * 0.13) + i, r = H * (0.05 + b[i] * 0.12);
        const x = W / 2 + Math.cos(a) * W * 0.28 * Math.sin(A.t * 0.2 + i), y = H / 2 + Math.sin(a * 1.3) * H * 0.3;
        const grd = g.createRadialGradient(x, y, 0, x, y, r);
        grd.addColorStop(0, hsl(i * 60 + A.t * 25, 100, 60, 0.45)); grd.addColorStop(1, hsl(i * 60 + A.t * 25, 100, 45, 0));
        g.fillStyle = grd; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
      }
      g.globalCompositeOperation = "source-over";
    } },
    { id: "alchemy", name: "Alchemy", draw() {             // a kaleidoscope of the waveform (Windows Media Player style)
      feedback(0.985, 0.01, 0.85, 3);
      const slices = 8, cx = W / 2, cy = H / 2;
      g.lineWidth = Math.max(1.5, H / 300); g.globalCompositeOperation = "lighter";
      for (let s = 0; s < slices; s++) {
        g.save(); g.translate(cx, cy); g.rotate(s / slices * TAU + A.t * 0.2); if (s % 2) g.scale(1, -1);
        g.strokeStyle = hsl(A.t * 40 + s * 20, 100, 60, 0.7); g.beginPath();
        for (let i = 0; i < 256; i++) {
          const x = i / 255 * H * 0.5, y = A.wave[i * 4] * H * 0.15 * (1 - i / 300);
          i ? g.lineTo(x, y) : g.moveTo(x, y);
        }
        g.stroke(); g.restore();
      }
      g.globalCompositeOperation = "source-over";
    } },
    { id: "stars", name: "Starfield", draw(st) {           // flying through space, faster with the beat
      if (!st.s) st.s = Array.from({ length: 420 }, () => ({ x: rnd(-1, 1), y: rnd(-1, 1), z: rnd(0.1, 1) }));
      fade(0.45, "0,0,6");
      const sp = (0.12 + A.level * 1.3 + A.beatAmt * 0.8) * A.dt, cx = W / 2, cy = H / 2;
      for (const s of st.s) {
        const pz = s.z; s.z -= sp;
        if (s.z <= 0.02) { s.x = rnd(-1, 1); s.y = rnd(-1, 1); s.z = 1; continue; }
        const x = cx + s.x / s.z * W * 0.5, y = cy + s.y / s.z * H * 0.5, px = cx + s.x / pz * W * 0.5, py = cy + s.y / pz * H * 0.5;
        if (x < 0 || x > W || y < 0 || y > H) { s.z = 1; continue; }
        g.strokeStyle = hsl(200 + A.treb * 160, 60, 55 + (1 - s.z) * 45, 1 - s.z * 0.6);
        g.lineWidth = (1 - s.z) * 3 + 0.5; g.beginPath(); g.moveTo(px, py); g.lineTo(x, y); g.stroke();
      }
    } },
    { id: "tunnel", name: "Tunnel", draw() {               // rings pouring out of the middle
      feedback(1.05 + A.bass * 0.04, 0.01, 0.9, 1.5);
      fade(0.05);
      const n = 128, b = bands(n), cx = W / 2, cy = H / 2, r = H * 0.08;
      g.strokeStyle = hsl(A.t * 50, 100, 60); g.lineWidth = 2 + A.beatAmt * 4; g.beginPath();
      for (let i = 0; i <= n; i++) {
        const a = i / n * TAU, rr = r + b[i % n] * H * 0.08;
        const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr; i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke();
    } },
    { id: "waterfall", name: "Spectrogram", draw(st) {     // a scrolling waterfall of every frequency
      if (!st.started) { clear(); st.started = 1; }
      const step = Math.max(2, Math.round(W / 320));
      g.drawImage(canvas, -step, 0);
      const n = 160, b = bands(n, 30, 18000), h = H / n;
      for (let i = 0; i < n; i++) {
        const v = b[i];
        g.fillStyle = `rgb(${Math.min(255, v * 400)},${Math.max(0, v * 300 - 80)},${Math.max(0, 120 - v * 120 + v * v * 255)})`;
        g.fillRect(W - step, H - (i + 1) * h, step, h + 1);
      }
    } },
    { id: "milkdrop", name: "Spiral", draw() {             // a spinning, colour-shifting trail (MilkDrop-like)
      feedback(1.03, 0.035 + A.mid * 0.03, 0.94, 6);
      fade(0.03);
      const cx = W / 2, cy = H / 2, r = H * (0.1 + A.bass * 0.12);
      g.strokeStyle = hsl(A.t * 70, 100, 65); g.lineWidth = 2 + A.beatAmt * 3; g.beginPath();
      for (let i = 0; i <= 256; i++) {
        const a = i / 256 * TAU, rr = r * (1 + A.wave[i * 3 % 1024] * 0.5);
        const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr; i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke();
    } },
    { id: "xy", name: "Vectorscope", draw() {              // left against right channel, like a studio goniometer
      fade(0.2, "2,4,10");
      g.strokeStyle = "rgba(120,200,255,0.18)"; g.lineWidth = 1;
      g.beginPath(); g.moveTo(W / 2 - H * 0.42, H / 2); g.lineTo(W / 2 + H * 0.42, H / 2); g.moveTo(W / 2, H * 0.08); g.lineTo(W / 2, H * 0.92); g.stroke();
      g.strokeStyle = hsl(190 + A.level * 120, 100, 65); g.lineWidth = Math.max(1.5, H / 300); g.shadowColor = g.strokeStyle; g.shadowBlur = 10;
      g.beginPath();
      for (let i = 0; i < 512; i++) {
        const m = (A.L[i] + A.R[i]) * 0.5, s = (A.L[i] - A.R[i]) * 0.5;
        const x = W / 2 + s * H * 0.9, y = H / 2 - m * H * 0.9; i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke(); g.shadowBlur = 0;
    } },
    { id: "plasma", name: "Plasma", draw(st) {             // old-school demo plasma, brighter with the music
      const w = 160, h = 90, img = pixelBuffer(st, w, h), d = img.data, t = A.t * (0.6 + A.level), shift = A.t * 40 + A.bass * 120;
      for (let y = 0, p = 0; y < h; y++) for (let x = 0; x < w; x++, p += 4) {
        const v = Math.sin(x * 0.06 + t) + Math.sin(y * 0.08 - t * 1.3) + Math.sin((x + y) * 0.045 + t * 0.7) +
          Math.sin(Math.sqrt((x - 80) * (x - 80) + (y - 45) * (y - 45)) * 0.09 - t * 2);
        const hue = (v * 45 + shift) * Math.PI / 180, br = 0.45 + A.level * 0.9;
        d[p] = (128 + 127 * Math.sin(hue)) * br; d[p + 1] = (128 + 127 * Math.sin(hue + 2.1)) * br;
        d[p + 2] = (128 + 127 * Math.sin(hue + 4.2)) * br; d[p + 3] = 255;
      }
      blitBuffer(st);
    } },
    { id: "fire", name: "Fire", draw(st) {                 // demoscene fire, fed by the spectrum
      const w = 160, h = 100, img = pixelBuffer(st, w, h), d = img.data;
      const heat = st.heat || (st.heat = new Float32Array(w * h));
      const b = bands(32);
      for (let x = 0; x < w; x++) heat[(h - 1) * w + x] = Math.min(1, b[Math.floor(x / w * 32)] * 1.4 + Math.random() * 0.25);
      for (let y = 0; y < h - 1; y++) for (let x = 0; x < w; x++) {
        const below = (y + 1) * w, x0 = x, x1 = (x + 1) % w, xm = (x - 1 + w) % w, b2 = Math.min(h - 1, y + 2) * w;
        heat[y * w + x] = (heat[below + xm] + heat[below + x0] + heat[below + x1] + heat[b2 + x0]) / 4.05 - 0.004;
      }
      for (let i = 0, p = 0; i < w * h; i++, p += 4) {
        const v = Math.max(0, heat[i]);
        d[p] = Math.min(255, v * 3 * 255); d[p + 1] = Math.min(255, Math.max(0, v * 3 - 1) * 255); d[p + 2] = Math.min(255, Math.max(0, v * 3 - 2) * 255); d[p + 3] = 255;
      }
      blitBuffer(st);
    } },
    { id: "matrix", name: "Digital Rain", draw(st) {       // falling characters, faster when it's loud
      const fs = Math.round(H / 32), cols = Math.floor(W / fs);
      if (!st.y || st.y.length !== cols) st.y = Array.from({ length: cols }, () => rnd(-H, 0));
      fade(0.12, "0,0,0");
      g.font = `bold ${fs}px monospace`;
      const b = bands(cols), chars = "01アイウエオカキクケコサシスセソ<>[]{}=+*#$%ABCDEFXYZ";
      for (let i = 0; i < cols; i++) {
        st.y[i] += (fs * 0.25 + b[i] * fs * 1.6 + A.beatAmt * fs * 0.5) * A.dt * 30;
        if (st.y[i] > H + fs * 4) st.y[i] = rnd(-H * 0.3, 0);
        g.fillStyle = `rgba(${150 + b[i] * 105},255,${150 + b[i] * 105},1)`;
        g.fillText(chars[Math.floor(Math.random() * chars.length)], i * fs, st.y[i]);
        g.fillStyle = `rgba(0,${120 + b[i] * 135},40,0.9)`;
        g.fillText(chars[Math.floor(Math.random() * chars.length)], i * fs, st.y[i] - fs);
      }
    } },
    { id: "vu", name: "VU Meters", draw(st) {              // a pair of analogue needle meters
      clear("#1a1410");
      st.nl = (st.nl || 0) * 0.85 + A.vuL * 0.15; st.nr = (st.nr || 0) * 0.85 + A.vuR * 0.15;
      [[st.nl, W * 0.27, "LEFT"], [st.nr, W * 0.73, "RIGHT"]].forEach(([v, cx, lab]) => {
        const mw = W * 0.4, mh = H * 0.55, x = cx - mw / 2, y = H * 0.22;
        g.fillStyle = "#f1e3b5"; g.strokeStyle = "#6b5530"; g.lineWidth = 4;
        g.beginPath(); g.roundRect ? g.roundRect(x, y, mw, mh, 12) : g.rect(x, y, mw, mh); g.fill(); g.stroke();
        const px = cx, py = y + mh * 1.05, r = mh * 0.85;
        g.lineWidth = 2; g.strokeStyle = "#3a2a10";
        g.beginPath(); g.arc(px, py, r * 0.86, -Math.PI * 0.78, -Math.PI * 0.22); g.stroke();
        g.strokeStyle = "#c0392b"; g.lineWidth = 5;
        g.beginPath(); g.arc(px, py, r * 0.86, -Math.PI * 0.34, -Math.PI * 0.22); g.stroke();
        g.fillStyle = "#3a2a10"; g.font = `bold ${Math.round(mh * 0.1)}px sans-serif`; g.textAlign = "center";
        g.fillText("VU", px, y + mh * 0.62); g.font = `${Math.round(mh * 0.07)}px sans-serif`; g.fillText(lab, px, y + mh * 0.8);
        for (let k = 0; k <= 10; k++) {
          const a = -Math.PI * 0.78 + k / 10 * Math.PI * 0.56;
          g.strokeStyle = k > 7 ? "#c0392b" : "#3a2a10"; g.lineWidth = 2; g.beginPath();
          g.moveTo(px + Math.cos(a) * r * 0.86, py + Math.sin(a) * r * 0.86); g.lineTo(px + Math.cos(a) * r * 0.95, py + Math.sin(a) * r * 0.95); g.stroke();
        }
        const a = -Math.PI * 0.78 + Math.min(1.05, v * 1.4) * Math.PI * 0.56;
        g.strokeStyle = "#111"; g.lineWidth = 3; g.beginPath(); g.moveTo(px, py); g.lineTo(px + Math.cos(a) * r, py + Math.sin(a) * r); g.stroke();
        g.fillStyle = v > 0.62 ? "#ff3b30" : "#4a1010"; g.beginPath(); g.arc(x + mw - 22, y + 22, 8, 0, TAU); g.fill();
      });
      g.textAlign = "left";
    } },
    { id: "ripples", name: "Ripples", draw(st) {           // drops on water, one on every beat
      st.r = st.r || [];
      fade(0.18, "0,10,25");
      if (A.beat || Math.random() < A.mid * 0.15) st.r.push({ x: rnd(0.15, 0.85) * W, y: rnd(0.2, 0.8) * H, r: 2, a: 1, h: 180 + rnd(-30, 50) });
      g.lineWidth = 2;
      st.r = st.r.filter((c) => {
        c.r += (60 + A.level * 200) * A.dt * (H / 360); c.a -= A.dt * 0.6;
        g.strokeStyle = hsl(c.h, 90, 65, Math.max(0, c.a)); g.beginPath(); g.arc(c.x, c.y, c.r, 0, TAU); g.stroke();
        g.strokeStyle = hsl(c.h, 90, 65, Math.max(0, c.a * 0.5)); g.beginPath(); g.arc(c.x, c.y, c.r * 0.7, 0, TAU); g.stroke();
        return c.a > 0;
      });
    } },
    { id: "flower", name: "Flower", draw() {               // the waveform drawn round a circle, six petals
      fade(0.22);
      const cx = W / 2, cy = H / 2, R = H * 0.34;
      g.globalCompositeOperation = "lighter"; g.lineWidth = 2;
      for (let k = 0; k < 6; k++) {
        g.strokeStyle = hsl(A.t * 30 + k * 60, 100, 55, 0.6); g.beginPath();
        for (let i = 0; i <= 256; i++) {
          const a = i / 256 * TAU + k / 6 * TAU / 6 + A.t * 0.3, r = R + A.wave[(i * 4 + k * 37) % 1024] * H * 0.18 + A.bass * H * 0.08;
          const x = cx + Math.cos(a * 3) * r * Math.cos(a), y = cy + Math.cos(a * 3) * r * Math.sin(a);
          i ? g.lineTo(x, y) : g.moveTo(x, y);
        }
        g.stroke();
      }
      g.globalCompositeOperation = "source-over";
    } },
    { id: "terrain", name: "Pulsar Ridges", draw(st) {     // stacked spectrum lines, like the famous album cover
      clear("#000");
      st.h = st.h || [];
      st.acc = (st.acc || 0) + A.dt;
      if (st.acc > 0.06) { st.acc = 0; st.h.unshift(bands(64)); if (st.h.length > 36) st.h.pop(); }
      const rows = st.h.length, x0 = W * 0.18, x1 = W * 0.82;
      for (let r = rows - 1; r >= 0; r--) {
        const line = st.h[r], y = H * 0.2 + (35 - r) * (H * 0.72 / 36), pts = [];     // newest at the front
        for (let i = 0; i < 64; i++) {
          const mid = 1 - Math.abs(i - 31.5) / 32, x = x0 + (x1 - x0) * i / 63;
          pts.push([x, y - line[i] * H * 0.22 * mid * mid]);
        }
        g.beginPath(); g.moveTo(x0, H); pts.forEach(([x, yy]) => g.lineTo(x, yy)); g.lineTo(x1, H); g.closePath();
        g.fillStyle = "#000"; g.fill();                 // hides the ridges behind it
        g.beginPath(); pts.forEach(([x, yy], i) => (i ? g.lineTo(x, yy) : g.moveTo(x, yy)));
        g.strokeStyle = "#f2f2f2"; g.lineWidth = 1.5; g.stroke();
      }
    } },
    { id: "bubbles", name: "Bubbles", draw(st) {           // bubbles rising, bigger with the bass
      st.b = st.b || [];
      const grd = g.createLinearGradient(0, 0, 0, H); grd.addColorStop(0, "#021a2e"); grd.addColorStop(1, "#043b5c");
      g.fillStyle = grd; g.fillRect(0, 0, W, H);
      if (Math.random() < 0.15 + A.mid * 0.8) st.b.push({ x: rnd(0, W), y: H + 20, r: rnd(4, 10) + A.bass * H * 0.05, s: rnd(30, 90), w: rnd(0, TAU) });
      st.b = st.b.filter((b) => {
        b.y -= (b.s + A.level * 120) * A.dt * (H / 360); b.w += A.dt * 2;
        const x = b.x + Math.sin(b.w) * 12;
        g.strokeStyle = "rgba(200,240,255,0.75)"; g.lineWidth = 1.5; g.beginPath(); g.arc(x, b.y, b.r, 0, TAU); g.stroke();
        g.fillStyle = "rgba(255,255,255,0.5)"; g.beginPath(); g.arc(x - b.r * 0.35, b.y - b.r * 0.35, b.r * 0.22, 0, TAU); g.fill();
        return b.y > -40;
      });
    } },
    { id: "synthwave", name: "Synthwave", draw(st) {       // a neon sunset and a racing grid
      const hz = H * 0.58;
      const sky = g.createLinearGradient(0, 0, 0, hz); sky.addColorStop(0, "#12002b"); sky.addColorStop(1, "#5b0a5e");
      g.fillStyle = sky; g.fillRect(0, 0, W, hz);
      const sr = H * (0.2 + A.bass * 0.05), sx = W / 2, sy = hz - sr * 0.35;
      const sun = g.createLinearGradient(0, sy - sr, 0, sy + sr); sun.addColorStop(0, "#ffd23f"); sun.addColorStop(1, "#ff2e88");
      g.save(); g.beginPath(); g.arc(sx, sy, sr, 0, TAU); g.clip(); g.fillStyle = sun; g.fillRect(sx - sr, sy - sr, sr * 2, sr * 2);
      g.fillStyle = "#5b0a5e"; for (let k = 0; k < 6; k++) g.fillRect(sx - sr, sy + k * sr * 0.16, sr * 2, sr * 0.02 + k * sr * 0.012); g.restore();
      const b = bands(48);
      g.fillStyle = "#1a0333"; g.beginPath(); g.moveTo(0, hz);
      for (let i = 0; i < 48; i++) g.lineTo(i / 47 * W, hz - b[(i * 7) % 48] * H * 0.16 - (Math.abs(i - 23.5) / 24) * H * 0.08);
      g.lineTo(W, hz); g.closePath(); g.fill();
      g.fillStyle = "#0a0016"; g.fillRect(0, hz, W, H - hz);
      st.off = ((st.off || 0) + A.dt * (0.6 + A.level * 2.5)) % 1;
      g.strokeStyle = "#ff2e88"; g.lineWidth = 2; g.shadowColor = "#ff2e88"; g.shadowBlur = 8;
      for (let k = 0; k < 14; k++) {
        const z = (k + st.off) / 14, y = hz + (H - hz) * z * z;
        g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke();
      }
      for (let k = -12; k <= 12; k++) { g.beginPath(); g.moveTo(W / 2 + k * W * 0.02, hz); g.lineTo(W / 2 + k * W * 0.16, H); g.stroke(); }
      g.shadowBlur = 0;
    } },
    { id: "dots", name: "Dot Matrix", draw() {             // a grid of dots that swell with their frequency
      clear("#06060c");
      const cols = 32, rows = 18, b = bands(cols), cw = W / cols, rh = H / rows;
      for (let c = 0; c < cols; c++) for (let r = 0; r < rows; r++) {
        const v = Math.max(0, b[c] - Math.abs(r - rows / 2) / rows * 1.1);
        const rad = Math.min(cw, rh) * (0.08 + v * 0.42);
        g.fillStyle = hsl(c / cols * 300 + A.t * 20, 90, 30 + v * 45); g.beginPath();
        g.arc(c * cw + cw / 2, r * rh + rh / 2, rad, 0, TAU); g.fill();
      }
    } },
    { id: "laser", name: "Laser Show", draw(st) {          // sweeping beams from the bottom corners
      fade(0.3, "0,0,8");
      st.a = (st.a || 0) + A.dt * (0.5 + A.mid * 2);
      const b = bands(12);
      g.globalCompositeOperation = "lighter"; g.lineWidth = Math.max(2, H / 200);
      for (let i = 0; i < 12; i++) {
        const side = i % 2 ? W : 0, ang = -Math.PI / 2 + Math.sin(st.a + i * 0.7) * 0.9 * (side ? -1 : 1);
        g.strokeStyle = hsl(i * 30 + A.t * 40, 100, 55, 0.35 + b[i] * 0.65);
        g.beginPath(); g.moveTo(side, H); g.lineTo(side + Math.cos(ang) * W * 1.4, H + Math.sin(ang) * W * 1.4); g.stroke();
      }
      g.globalCompositeOperation = "source-over";
      if (A.beat) { g.fillStyle = "rgba(255,255,255,0.08)"; g.fillRect(0, 0, W, H); }
    } },
    { id: "circles", name: "Rings", draw() {               // one ring per band, pulsing in and out
      fade(0.3);
      const n = 16, b = bands(n), cx = W / 2, cy = H / 2;
      for (let i = 0; i < n; i++) {
        g.strokeStyle = hsl(i / n * 300 + A.t * 25, 90, 45 + b[i] * 30, 0.9);
        g.lineWidth = 2 + b[i] * 8; g.beginPath(); g.arc(cx, cy, H * 0.04 + i * H * 0.028 + b[i] * H * 0.03, 0, TAU); g.stroke();
      }
    } },
  ];

  // ---------------------------------------------------------------- running
  function size() {
    if (!canvas) return;
    const scale = opts.low ? 0.5 : 0.75;            // drawn smaller, scaled up: smooth on TV boxes too
    const w = Math.max(320, Math.round(innerWidth * scale)), h = Math.max(180, Math.round(innerHeight * scale));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = W = w; canvas.height = H = h; if (cur) cur.st = {}; clear(); }
  }
  let skip = false;
  function frame(now) {
    raf = requestAnimationFrame(frame);
    if (opts.low && (skip = !skip)) return;          // 30 fps on the TV app
    analyse(now);
    if (opts.cycle && opts.every > 0 && A.t - cycleT > opts.every) next();
    try { cur.draw(cur.st); } catch (e) { console.error(e); next(); }
  }
  function pick(id) {
    const v = LIST.find((x) => x.id === id) || LIST[0];
    cur = { draw: v.draw, st: {} }; curId = v.id; cycleT = A.t;
    if (g) { g.globalCompositeOperation = "source-over"; g.globalAlpha = 1; g.shadowBlur = 0; clear(); }
    if (opts.onSwitch) opts.onSwitch(v);
  }
  function next() {
    const i = LIST.findIndex((x) => x.id === curId);
    pick(LIST[(i + 1) % LIST.length].id);
  }
  window.VIZ = {
    list: LIST.map(({ id, name }) => ({ id, name })),
    // start drawing on `cv`, listening to `video`. which: a visualizer id or "cycle". Returns false if the sound
    // can't be listened to yet (the browser wants a tap first); it still draws, with a stand-in signal.
    start(cv, video, which, o = {}) {
      Object.assign(opts, o);
      canvas = cv; g = cv.getContext("2d", { alpha: false });
      size();
      const ok = connect(video);
      opts.cycle = which === "cycle";
      if (!raf) { t0 = lastT = performance.now(); A.t = 0; }
      if (opts.cycle ? !cur : curId !== which) pick(opts.cycle ? (curId || LIST[0].id) : which);
      if (!raf) raf = requestAnimationFrame(frame);
      return ok;
    },
    stop() { cancelAnimationFrame(raf); raf = 0; },
    running: () => !!raf,
    current: () => curId,
    next, resize: size,
    listening: () => audioOk,
    // after a tap / key press: wake the sound up and start listening
    async tryAudio(video) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return false;
      if (!actx) { try { actx = new AC(); } catch { return false; } }
      try { await actx.resume(); } catch { }
      return connect(video);
    },
  };
  addEventListener("resize", () => size());
})();
