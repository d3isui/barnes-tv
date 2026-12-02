/* Music visualizers for the TV page and the TV app (music channels).
   The browser listens to the channel's own sound (Web Audio) and draws over the (hidden) video, so each TV can switch
   on its own and the server does no extra work. Stand-alone: tv.js drives it through window.VIZ.

   Two engines:
   - "Showpieces" run on the graphics chip (WebGL fragment shaders): that's what a TV box's chip is good at, and it's
     how they stay smooth there. Some feed each frame back into the next (MilkDrop-style trails).
   - "Classics" draw with a plain 2D canvas, kept cheap (no blurred shadows or canvas filters, which are what made
     the old ones crawl on TV boxes).
   Both adjust their resolution on the fly to hold a smooth frame rate, and report how they're doing (onStats). */
(() => {
  const TAU = Math.PI * 2;
  let actx = null, srcNode = null, anM = null, anL = null, anR = null, audioOk = false;
  let canvas = null, g = null, glCanvas = null, W = 0, H = 0, raf = 0, cur = null, curId = "", t0 = 0, lastT = 0, cycleT = 0;
  let opts = { every: 30, cycle: false, onSwitch: null, onStats: null, low: false };
  const fbuf = new Uint8Array(1024), wbuf = new Uint8Array(2048), lbuf = new Uint8Array(2048), rbuf = new Uint8Array(2048);
  // what each visualizer gets every frame
  const A = { t: 0, dt: 0.016, freq: new Float32Array(1024), wave: new Float32Array(1024), L: new Float32Array(512),
    R: new Float32Array(512), bass: 0, mid: 0, treb: 0, level: 0, beat: false, beatAmt: 0, vuL: 0, vuR: 0,
    travel: 0, spin: 0 };       // travel / spin: distance and turn accumulated at a music-driven speed (smooth motion)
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
  function analyse(now) {
    A.dt = Math.min(0.1, (now - lastT) / 1000 || 0.016); lastT = now; A.t = (now - t0) / 1000;
    if (audioOk) {
      anM.getByteFrequencyData(fbuf); anM.getByteTimeDomainData(wbuf);
      anL.getByteTimeDomainData(lbuf); anR.getByteTimeDomainData(rbuf);
    } else {                       // no audio access yet: a gentle stand-in signal so the picture still moves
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
    A.beatAmt = A.beat ? 1 : A.beatAmt * Math.pow(0.0015, A.dt);
    A.travel += A.dt * (0.25 + A.level * 1.6 + A.beatAmt * 0.6);
    A.spin += A.dt * (0.15 + A.mid * 0.8);
  }
  // n bands spread like hearing (log scale), 0..1. The array is reused: use it before the next call with the same n.
  const bandCache = {}, bandOut = {};
  function bands(n, lo = 30, hi = 16000) {
    const key = n + ":" + lo + ":" + hi;
    let edges = bandCache[key];
    if (!edges) {
      const ny = (actx ? actx.sampleRate : 48000) / 2;
      edges = []; for (let i = 0; i <= n; i++) edges.push(Math.max(1, Math.round(lo * Math.pow(hi / lo, i / n) / ny * 1024)));
      bandCache[key] = edges;
    }
    const out = bandOut[key] || (bandOut[key] = new Float32Array(n));
    for (let i = 0; i < n; i++) {
      const a = edges[i], b = Math.max(a + 1, edges[i + 1]);
      let m = 0; for (let k = a; k < b && k < 1024; k++) m = Math.max(m, A.freq[k]);
      out[i] = Math.min(1, m * (0.85 + i / n * 0.5));      // lift the treble a little, like a real analyser
    }
    return out;
  }

  // ---------------------------------------------------------------- the GPU engine
  const GLX = (() => {
    let gl = null, quad = null, tex = null, blit = null, fbs = [], fw = 0, fh = 0, lost = false;
    const progs = {}, specS = new Float32Array(512), peaks = new Float32Array(512), bytes = new Uint8Array(512 * 4);
    const VERT = "attribute vec2 a;varying vec2 v;void main(){v=a*.5+.5;gl_Position=vec4(a,0.,1.);}";
    const HEAD = `#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
varying vec2 v;uniform vec2 R;uniform float T,B,M,H,L,K,D,Q;uniform sampler2D S,P;
#define PI 3.14159265
#define TAU 6.2831853
float spec(float x){return texture2D(S,vec2(clamp(x,0.,1.)*.996+.002,.125)).r;}
float wave(float x){return texture2D(S,vec2(fract(x),.375)).r*2.-1.;}
float peak(float x){return texture2D(S,vec2(clamp(x,0.,1.)*.996+.002,.625)).r;}
vec3 pal(float t,vec3 a,vec3 b,vec3 c,vec3 d){return a+b*cos(TAU*(c*t+d));}
vec3 hue(float h){return clamp(abs(fract(h+vec3(0.,2./3.,1./3.))*6.-3.)-1.,0.,1.);}
float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y);}
float fbm(vec2 p){float s=0.,a=.5;for(int i=0;i<4;i++){s+=a*noise(p);p=p*2.03+vec2(1.7,9.2);a*=.5;}return s;}
mat2 rot(float a){float c=cos(a),s=sin(a);return mat2(c,-s,s,c);}
vec3 prev(vec2 p){return texture2D(P,p/vec2(R.x/R.y,1.)*.5+.5).rgb;}
float stars(vec2 uv,float k){float s=hash(floor(uv*R/2.));return step(1.-k,s)*(.5+.5*sin(T*2.+s*80.));}
vec3 post(vec3 c){vec2 q=v-.5;c*=1.-dot(q,q)*.85;c=1.-exp(-max(c,0.)*1.35);return c+(hash(gl_FragCoord.xy+fract(T*7.)*61.)-.5)/160.;}
`;
    const MAIN = "void main(){vec2 p=(v-.5)*vec2(R.x/R.y,1.)*2.;gl_FragColor=vec4(post(viz(v,p)),1.);}";
    const MAIN_FB = "void main(){vec2 p=(v-.5)*vec2(R.x/R.y,1.)*2.;gl_FragColor=vec4(viz(v,p),1.);}";
    const BLIT = HEAD + "void main(){gl_FragColor=vec4(post(texture2D(P,v).rgb),1.);}";
    function shader(type, src) {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || "shader");
      return s;
    }
    function program(frag) {
      const p = gl.createProgram();
      gl.attachShader(p, shader(gl.VERTEX_SHADER, VERT)); gl.attachShader(p, shader(gl.FRAGMENT_SHADER, frag));
      gl.bindAttribLocation(p, 0, "a"); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || "link");
      const u = {};
      for (const n of ["R", "T", "B", "M", "H", "L", "K", "D", "Q", "S", "P"]) u[n] = gl.getUniformLocation(p, n);
      return { p, u };
    }
    function makeTex(w, h, fmt, data) {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D, 0, fmt, w, h, 0, fmt, gl.UNSIGNED_BYTE, data || null);
      return t;
    }
    function setup(cv) {
      const o = { alpha: false, antialias: false, depth: false, stencil: false, preserveDrawingBuffer: false, powerPreference: "high-performance" };
      gl = cv.getContext("webgl", o) || cv.getContext("experimental-webgl", o);
      if (!gl) return false;
      quad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, quad);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      tex = makeTex(512, 4, gl.LUMINANCE);
      blit = program(BLIT);
      for (const k in progs) delete progs[k];
      fbs = []; fw = fh = 0;
      cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); lost = true; }, false);
      cv.addEventListener("webglcontextrestored", () => { lost = false; setup(cv); }, false);
      return true;
    }
    function feedbackBuffers(w, h) {
      if (fw === w && fh === h && fbs.length) return;
      for (const f of fbs) { gl.deleteFramebuffer(f.fb); gl.deleteTexture(f.t); }
      fbs = [0, 1].map(() => {
        const t = makeTex(w, h, gl.RGBA), fb = gl.createFramebuffer();
        gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
        gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
        return { t, fb };
      });
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      fw = w; fh = h;
    }
    function upload() {
      const b = bands(512), decay = Math.pow(0.04, A.dt);
      for (let i = 0; i < 512; i++) {
        specS[i] = Math.max(b[i], specS[i] * decay);                 // fast up, smooth down
        peaks[i] = Math.max(peaks[i] - A.dt * 0.3, specS[i]);
        bytes[i] = specS[i] * 255;
        bytes[512 + i] = Math.max(0, Math.min(255, 128 + A.wave[i * 2] * 127));
        bytes[1024 + i] = peaks[i] * 255;
        bytes[1536 + i] = b[i] * 255;
      }
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 512, 4, gl.LUMINANCE, gl.UNSIGNED_BYTE, bytes);
    }
    function uniforms(u, w, h) {
      gl.uniform2f(u.R, w, h); gl.uniform1f(u.T, A.t % 3600); gl.uniform1f(u.B, A.bass); gl.uniform1f(u.M, A.mid);
      gl.uniform1f(u.H, A.treb); gl.uniform1f(u.L, A.level); gl.uniform1f(u.K, A.beatAmt);
      gl.uniform1f(u.D, A.travel % 1000); gl.uniform1f(u.Q, A.spin % 1000);
      gl.uniform1i(u.S, 0); gl.uniform1i(u.P, 1);
    }
    return {
      ok: () => !!gl && !lost,
      init(cv) { try { return setup(cv); } catch (e) { console.error(e); gl = null; return false; } },
      // compile a preset's shader (once); throws if this GPU can't
      prepare(preset) {
        if (!progs[preset.id]) progs[preset.id] = program(HEAD + preset.frag + (preset.fb ? MAIN_FB : MAIN));
        return progs[preset.id];
      },
      draw(preset, w, h) {
        if (!gl || lost) return;
        const pr = this.prepare(preset);
        upload();
        if (preset.fb) {
          feedbackBuffers(w, h);
          const [a, b] = fbs;
          gl.bindFramebuffer(gl.FRAMEBUFFER, a.fb); gl.viewport(0, 0, w, h);
          gl.useProgram(pr.p); uniforms(pr.u, w, h);
          gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, b.t);
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
          gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h);
          gl.useProgram(blit.p); uniforms(blit.u, w, h);
          gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, a.t);
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
          fbs = [b, a];
        } else {
          gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h);
          gl.useProgram(pr.p); uniforms(pr.u, w, h);
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        }
      },
      reset() { fw = fh = 0; specS.fill(0); peaks.fill(0); },
    };
  })();

  // ---------------------------------------------------------------- showpieces (GPU)
  // Each is a GLSL function vec3 viz(vec2 uv, vec2 p): uv is 0..1, p is centred with y from -1 to 1. Uniforms:
  // T time, B bass, M mid, H treble, L level, K beat (1 on a beat, fading), D travel, Q spin; spec(x) / peak(x) the
  // spectrum (x 0..1, low to high), wave(x) the waveform; with fb, prev(p) is the last frame.
  const GPU = [
    { id: "ambience", name: "Nebula", frag: `vec3 viz(vec2 uv,vec2 p){
      vec2 q=p*.9*rot(Q*.04);float t=T*.04;
      vec2 w=vec2(fbm(q*1.3+vec2(t,-t)),fbm(q*1.3+vec2(-t*1.3,t*.7)+3.1));
      float n=fbm(q*1.6+w*2.2+vec2(0.,D*.05)),n2=fbm(q*3.+w*3.-T*.03);
      vec3 a=pal(n+T*.015,vec3(.5),vec3(.5),vec3(1.),vec3(0.,.15,.35));
      vec3 c=a*pow(n,2.2)*(1.5+L*2.6)+vec3(.45,.2,.9)*pow(n2,3.)*(.6+H*2.2);
      float r=length(p);c+=vec3(1.,.6,.9)*(.06+B*.3+K*.25)/(r*r*6.+.5);
      return c+vec3(.8,.9,1.)*stars(uv,.004)*(.6+H);}` },
    { id: "aurora", name: "Aurora", frag: `vec3 viz(vec2 uv,vec2 p){
      vec3 c=mix(vec3(.01,.02,.06),vec3(.02,.05,.13),uv.y)+vec3(.8,.9,1.)*stars(uv,.005)*smoothstep(.3,.9,uv.y);
      for(int i=0;i<3;i++){float fi=float(i),x=uv.x*(1.1+fi*.3)+fi*.37;
        float base=.5+fi*.09+.1*sin(x*3.1+T*.22+fi)+.05*sin(x*7.3-T*.37);
        float e=spec(fract(x*.45+fi*.21))*.9+L*.3,d=uv.y-base;
        float cur=d>0.?exp(-d*(4.5-e*2.5)):exp(d*70.);
        cur*=.55+.45*noise(vec2(x*28.,T*.5+fi*7.));
        vec3 col=mix(vec3(.1,1.,.55),vec3(.6,.25,1.),clamp(d*2.5+fi*.3+H*.8,0.,1.));
        c+=col*cur*(.35+e*1.3);}
      float m=.2+.07*noise(vec2(uv.x*5.,1.))+.03*noise(vec2(uv.x*19.,2.));
      return uv.y<m?vec3(.004,.008,.016)+c*.06:c;}` },
    { id: "tunnel", name: "Hyperspace", frag: `vec3 viz(vec2 uv,vec2 p){
      p*=rot(Q*.12);float r=length(p),a=atan(p.y,p.x),u=a/TAU+.5;
      float z=.35/max(r,.02)+D*1.4,e=spec(abs(u*2.-1.));
      float ring=pow(.5+.5*cos(z*TAU),8.),lines=pow(.5+.5*cos(u*TAU*24.),40.)*.6;
      vec3 col=hue(fract(z*.04+T*.03))*.8+.2;
      vec3 c=col*(ring*(.35+e*1.9)+lines*(.25+e))*smoothstep(0.,.6,r)*1.25;
      return (c+vec3(.6,.8,1.)*(.12+B*.8+K*.6)*exp(-r*6.))*(.65+L*.8);}` },
    { id: "alchemy", name: "Kaleidoscope", fb: true, frag: `vec3 viz(vec2 uv,vec2 p){
      vec3 pr=prev(p*rot(.012+M*.02)*(.975-B*.02))*.93-.006;
      float a=atan(p.y,p.x),r=length(p),seg=TAU/8.;a=mod(a+Q*.2,seg);a=abs(a-seg*.5);
      vec2 f=vec2(cos(a),sin(a))*r;float d=abs(f.y-.15-wave(f.x*.6)*(.18+L*.25));
      return max(pr,0.)+hue(fract(T*.05+r*.3))*(.004/(d+.004))*(.4+L*1.5);}` },
    { id: "milkdrop", name: "Spiral Waves", fb: true, frag: `vec3 viz(vec2 uv,vec2 p){
      float r=length(p),a=atan(p.y,p.x);
      vec3 pr=prev(p*rot(.03+M*.04)*(.965-B*.03));pr=pr.gbr*.04+pr*.88-.008;
      float d=abs(r-(.25+B*.25+wave(a/TAU+.5)*.12*(.5+L)));
      return max(pr,0.)+hue(fract(T*.07+a/TAU))*(.0016/(d+.002))*(.4+L*1.4);}` },
    { id: "plasma", name: "Liquid Plasma", frag: `vec3 viz(vec2 uv,vec2 p){
      p*=1.2-B*.2;float t=T*.35+D*.2;
      vec2 q=p+.35*vec2(sin(p.y*2.+t),cos(p.x*2.3-t*1.1));
      float w=sin(q.x*3.+t)+sin(q.y*3.7-t*1.3)+sin((q.x+q.y)*2.6+t*.7)+sin(length(q*3.)-t*1.8);
      return pal(w*.12+T*.03,vec3(.5),vec3(.5),vec3(1.),vec3(0.,.33,.67))*(.55+L*1.25)+K*.15;}` },
    { id: "synthwave", name: "Synthwave", frag: `vec3 viz(vec2 uv,vec2 p){
      float hz=.42;vec3 c;
      if(uv.y>hz){float y=(uv.y-hz)/(1.-hz);c=mix(vec3(.55,.05,.4),vec3(.05,0.,.15),pow(y,.6));
        vec2 sp=vec2((uv.x-.5)*R.x/R.y,uv.y-hz-.18);float sr=.22+B*.03,sd=length(sp);
        if(sd<sr){float st=step(0.,sin((uv.y-hz)*90.-T*2.)+(uv.y-hz-.08)*18.);
          c=mix(c,mix(vec3(1.,.2,.55),vec3(1.,.85,.25),clamp((sp.y+sr)/(sr*2.),0.,1.)),st);}
        c+=vec3(1.,.3,.6)*.012/(abs(sd-sr)+.05);
        float mx=abs(uv.x-.5)*2.,mh=hz+.02+spec(fract(uv.x*1.7))*.12*(.3+mx)+.05*mx;
        if(uv.y<mh)c=mix(vec3(.08,0.,.18),vec3(.22,0.,.38),(uv.y-hz)/.2);
        c+=stars(uv,.003)*smoothstep(.6,1.,uv.y);}
      else{float y=(hz-uv.y)/hz,z=1./(y+.03),gx=(uv.x-.5)*z*.8,gz=z*.3+D*1.2;
        float g=max(smoothstep(.44,.5,abs(fract(gx)-.5)),smoothstep(.4,.5,abs(fract(gz)-.5)))*smoothstep(0.,.15,y);
        c=vec3(.03,0.,.08)+vec3(1.,.15,.6)*g*(.6+L*1.4)+vec3(1.,.2,.6)*.012/(y+.04);}
      return c;}` },
    { id: "radial", name: "Neon Circle", frag: `vec3 viz(vec2 uv,vec2 p){
      p*=rot(Q*.15);float r=length(p),a=atan(p.y,p.x),x=abs(a)/PI,n=64.,id=floor(x*n),fx=fract(x*n);
      float h=spec((id+.5)/n),r0=.4+B*.07+K*.03,top=r0+.04+h*.5,w=step(abs(fx-.5),.32);
      vec3 col=hue(fract(id/n*.6+T*.04));
      vec3 c=col*w*step(r0,r)*step(r,top)*(1.2+h)+col*.012/(abs(r-top)+.012)*h*step(abs(fx-.5),.45)*.8;
      c+=hue(fract(T*.05+.5))*.004/(abs(r-(r0*.78+wave(a/TAU+.5)*.05*(.5+L*2.)))+.004)*.8;
      return c+vec3(.5,.7,1.)*(.1+B*.6)*smoothstep(r0*.75,0.,r)*.6+vec3(.03,.02,.07)*(1.-r*.5);}` },
    { id: "mirror", name: "Neon Bars", frag: `vec3 viz(vec2 uv,vec2 p){
      float hz=.3,n=48.,x=uv.x*.92+.04;vec3 c=mix(vec3(.01,.01,.03),vec3(.05,.02,.11),uv.y);
      vec3 col=mix(vec3(0.,.9,1.),vec3(1.,.2,.8),clamp((uv.y-hz)/.6,0.,1.));
      if(uv.y>hz){float y=uv.y-hz,id=floor(x*n),fx=fract(x*n),h=spec((id+.5)/n)*.62,pk=peak((id+.5)/n)*.62;
        float b=step(abs(fx-.5),.36)*step(.04,uv.x)*step(uv.x,.96);
        c+=col*b*step(y,h)*(.9+h)+col*b*.004/(abs(y-h)+.006)*step(.005,h)*exp(-abs(y-h)*25.)+vec3(1.)*b*smoothstep(.006,0.,abs(y-pk-.012))*1.2;}
      else{float y=hz-uv.y,rx=x+.0012*sin(y*60.-T*3.),id=floor(rx*n),fx=fract(rx*n),h=spec((id+.5)/n)*.62;
        c+=col*step(abs(fx-.5),.36)*step(y,h)*.35*exp(-y*4.)*step(.04,uv.x)*step(uv.x,.96);}
      return c+vec3(.4,.6,1.)*.0012/(abs(uv.y-hz)+.003);}` },
    { id: "julia", name: "Fractal Bloom", frag: `vec3 viz(vec2 uv,vec2 p){
      vec2 z=p*(1.3-B*.15)*rot(Q*.05);float g=T*.07+M*.6;
      vec2 c0=vec2(-.745,.11)+.06*vec2(cos(g),sin(g*1.3));float it=0.,m=0.;
      for(int i=0;i<48;i++){z=vec2(z.x*z.x-z.y*z.y,2.*z.x*z.y)+c0;m=dot(z,z);if(m>16.)break;it+=1.;}
      float t=(it-log2(log2(max(m,1.0001)))+4.)/48.;
      return pal(t*2.+T*.05,vec3(.5),vec3(.5),vec3(1.),vec3(0.,.1,.2))*pow(clamp(t,0.,1.),.7)*(.8+L*1.6)*step(it,47.);}` },
    { id: "galaxy", name: "Galaxy", fb: true, frag: `vec3 viz(vec2 uv,vec2 p){
      float r=length(p),a=atan(p.y,p.x);
      vec3 pr=prev(p*rot(.02/(r+.25)*(1.+M))*.992)*.955-.003;
      float arm=pow(.5+.5*cos(a*3.+log(r+.001)*4.-T*.6),6.),e=spec(clamp(r*.8,0.,1.));
      vec3 col=mix(vec3(.4,.6,1.),vec3(1.,.5,.8),clamp(r,0.,1.));
      vec3 c=col*arm*(.07+e*.2)*(1.+L*2.)*smoothstep(1.2,.1,r)+col*noise(p*30.+T)*arm*.06;
      return max(pr,0.)+c+vec3(1.,.85,.6)*(.006+B*.012+K*.01)/(r*r*30.+.12);}` },
    { id: "lava", name: "Lava Lamp", frag: `vec3 viz(vec2 uv,vec2 p){
      float f=0.;
      for(int i=0;i<7;i++){float fi=float(i),e=spec(.05+fi*.12);
        vec2 c=vec2(sin(T*.21*(1.+fi*.17)+fi*2.1)*.55*R.x/R.y,sin(T*.17*(1.+fi*.13)+fi*1.3)*.75);
        float rad=.16+e*.2+B*.04;f+=rad*rad/(dot(p-c,p-c)+.0001);}
      float edge=smoothstep(.9,1.05,f);
      vec3 bg=mix(vec3(.18,0.,.28),vec3(.02,0.,.08),uv.y),blob=mix(vec3(1.,.38,.1),vec3(1.,.1,.5),clamp(uv.y+sin(T*.2)*.2,0.,1.));
      return mix(bg,blob*(.85+L),edge)+blob*.25*smoothstep(.4,1.,f)*(1.-edge)+vec3(1.,.9,.8)*.25*smoothstep(1.6,2.8,f)*edge;}` },
    { id: "cells", name: "Cell Pulse", frag: `vec3 viz(vec2 uv,vec2 p){
      vec2 q=p*3.+vec2(T*.05,D*.15),g=floor(q),f=fract(q);float d1=8.,d2=8.;vec2 id=vec2(0.);
      for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){vec2 o=vec2(float(x),float(y)),h=vec2(hash(g+o),hash(g+o+17.3));
        float d=length(o+.5+.4*sin(T*.6+6.28*h)-f);if(d<d1){d2=d1;d1=d;id=g+o;}else if(d<d2)d2=d;}
      float hh=hash(id),e=spec(hh);vec3 col=hue(fract(hh*.6+T*.03));
      return col*e*1.3*smoothstep(.9,0.,d1)+col*smoothstep(.05,0.,d2-d1)*(.4+L*1.5)+vec3(.02,.02,.05);}` },
    { id: "ocean", name: "Moonlit Sea", frag: `vec3 viz(vec2 uv,vec2 p){
      vec3 c=mix(vec3(.02,.05,.15),vec3(.15,.05,.3),uv.y)+stars(uv,.003)*smoothstep(.6,1.,uv.y)*.7;
      float md=length(vec2((uv.x-.72)*R.x/R.y,uv.y-.78));c+=vec3(1.,.95,.85)*smoothstep(.09,.085,md)+vec3(.6,.5,.8)*.006/(md+.02);
      for(int i=0;i<6;i++){float fi=float(i),e=spec(.05+fi*.14);
        float h=.55-fi*.08+(.03+e*.1)*sin(uv.x*(5.+fi*2.)+T*(.6+fi*.15)+fi)+.015*sin(uv.x*23.-T*2.+fi);
        c=mix(c,mix(vec3(.1,.6,1.),vec3(0.,.1,.35),fi/5.)*(.45+e),smoothstep(h+.004,h-.004,uv.y));
        c+=vec3(.6,.9,1.)*.0025/(abs(uv.y-h)+.0025)*(.3+e)*(1.-fi/7.);}
      return c;}` },
    { id: "helix", name: "Double Helix", frag: `vec3 viz(vec2 uv,vec2 p){
      vec3 c=vec3(.01,.02,.04)+vec3(0.,.05,.1)*(1.-abs(p.y));float sp=.1,sx=(floor(p.x/sp)+.5)*sp;
      for(int s=0;s<2;s++)for(int k=-1;k<=1;k++){float cx=sx+float(k)*sp,e=spec(fract(cx*.25+.5));
        float ang=cx*3.+D*2.+float(s)*PI,cy=sin(ang)*(.45+B*.15),dep=.5+.5*cos(ang),rad=.012+.02*dep+e*.03;
        float d=length(vec2(p.x-cx,p.y-cy));vec3 col=s==0?vec3(.2,.9,1.):vec3(1.,.3,.8);
        c+=col*(smoothstep(rad,rad*.6,d)*(.5+dep)+.004/(d+.01)*(.3+e))*(.5+L);}
      float cy1=sin(sx*3.+D*2.)*(.45+B*.15);
      return c+vec3(.5,.6,.9)*smoothstep(.004,0.,abs(p.x-sx))*step(abs(p.y),abs(cy1))*.5*spec(fract(sx*.25+.5));}` },
    { id: "blackhole", name: "Event Horizon", frag: `vec3 viz(vec2 uv,vec2 p){
      vec2 q=vec2(p.x,p.y*1.7);float r=length(q),a=atan(q.y,q.x),rh=.22+B*.03;
      float g=a+2.5/(r+.2)-T*.6;
      float disk=fbm(vec2(cos(g),sin(g))*2.2+vec2(r*5.-T*.4,r*3.))*smoothstep(rh,rh+.05,r)*smoothstep(1.4,.35,r);
      vec3 col=mix(vec3(1.,.3,.05),vec3(1.,.93,.8),clamp(smoothstep(.95,.25,r)*(.4+disk),0.,1.));
      vec3 c=col*pow(disk,1.3)*(2.2+L*2.6)*(.8+spec(clamp((r-rh)*.9,0.,1.))*1.2);
      c+=vec3(1.,.75,.45)*.012/(abs(r-rh*1.05)+.01)*(.8+B*1.5+K);c*=smoothstep(rh*.95,rh*1.02,r);
      return c+stars(uv,.004)*.6*smoothstep(.5,1.,r);}` },
    { id: "city", name: "Equalizer City", frag: `vec3 viz(vec2 uv,vec2 p){
      vec3 c=mix(vec3(.28,.05,.3),vec3(.02,.02,.08),uv.y)+stars(uv,.003)*smoothstep(.5,1.,uv.y);
      c+=vec3(1.,.9,.7)*smoothstep(.07,.065,length(vec2((uv.x-.2)*R.x/R.y,uv.y-.8)));
      for(int l=0;l<2;l++){float fl=1.-float(l),n=24.+fl*12.,x=uv.x+fl*.37+D*.01*(1.+fl),id=floor(x*n),fx=fract(x*n);
        float e=spec(hash(vec2(id,fl+3.))),h=.18+hash(vec2(id,fl))*.25*(1.-fl*.3)+e*.18*(1.-fl*.4);
        vec2 wg=vec2(fx*6.,uv.y*n*3.);float win=step(.35,fract(wg.x))*step(.35,fract(wg.y));
        float lit=step(hash(floor(wg)+id*7.+fl),.25+H*.8+e*.3);
        vec3 b=(fl<.5?vec3(.03,.02,.07):vec3(.08,.04,.15))+mix(vec3(1.,.8,.4),vec3(.4,.9,1.),hash(vec2(id,9.)))*win*lit*(.6+e)*(1.-fl*.5);
        b+=hue(fract(id*.13+T*.05))*smoothstep(.004,0.,abs(uv.y-h))*1.5*e;
        c=mix(c,b,step(uv.y,h)*step(.06,fx)*step(fx,.94));}
      return c;}` },
  ].map((v) => Object.assign(v, { gl: true }));

  // ---------------------------------------------------------------- classics (2D canvas)
  const hsl = (h, s, l, a = 1) => `hsla(${((h % 360) + 360) % 360},${s}%,${l}%,${a})`;
  function fade(a, color = "0,0,0") { g.fillStyle = `rgba(${color},${a})`; g.fillRect(0, 0, W, H); }
  function clear(c = "#000") { g.fillStyle = c; g.fillRect(0, 0, W, H); }
  // a glowing line without shadowBlur (which is what crawls on TV boxes): a wide faint pass under a thin bright one
  function glowStroke(color, width, path) {
    g.lineJoin = "round"; g.lineCap = "round";
    g.globalAlpha = 0.18; g.strokeStyle = color; g.lineWidth = width * 5; g.beginPath(); path(); g.stroke();
    g.globalAlpha = 0.35; g.lineWidth = width * 2.4; g.stroke();
    g.globalAlpha = 1; g.lineWidth = width; g.stroke();
  }
  function pixelBuffer(st, w, h) {
    if (!st.pb || st.pb.width !== w) {
      st.pb = document.createElement("canvas"); st.pb.width = w; st.pb.height = h;
      st.pbg = st.pb.getContext("2d"); st.img = st.pbg.createImageData(w, h);
    }
    return st.img;
  }
  function blitBuffer(st) { st.pbg.putImageData(st.img, 0, 0); g.imageSmoothingEnabled = true; g.drawImage(st.pb, 0, 0, W, H); }
  const rnd = (a, b) => a + Math.random() * (b - a);
  const gradCache = {};
  function vgrad(key, y0, y1, stops) {           // gradients are made once per size, not every frame
    const k = key + ":" + y0 + ":" + y1;
    if (!gradCache[k]) { const gr = g.createLinearGradient(0, y0, 0, y1); stops.forEach(([o, c]) => gr.addColorStop(o, c)); gradCache[k] = gr; }
    return gradCache[k];
  }

  const CLASSIC = [
    { id: "bars", name: "Spectrum Bars", draw(st) {       // the classic Winamp analyser, with falling peak caps
      g.fillStyle = vgrad("barsbg", 0, H, [[0, "#06060f"], [1, "#0d0b1e"]]); g.fillRect(0, 0, W, H);
      const n = 40, b = bands(n), bw = W / n, top = H * 0.86, peaks = st.peaks || (st.peaks = new Float32Array(n));
      g.fillStyle = vgrad("bars", H, H - top, [[0, "#00d26a"], [0.55, "#f5d300"], [1, "#ff3b30"]]);
      for (let i = 0; i < n; i++) g.fillRect(i * bw + 2, H - b[i] * top, bw - 4, b[i] * top);
      g.globalAlpha = 0.18;
      for (let i = 0; i < n; i++) g.fillRect(i * bw + 2, H - b[i] * top, bw - 4, Math.min(b[i] * top, bw * 0.6));
      g.globalAlpha = 1; g.fillStyle = "#fff";
      for (let i = 0; i < n; i++) { peaks[i] = Math.max(peaks[i] - A.dt * 0.35, b[i]); g.fillRect(i * bw + 2, H - peaks[i] * top - 4, bw - 4, 3); }
    } },
    { id: "led", name: "LED Equalizer", draw(st) {         // a hi-fi graphic equalizer: lit blocks, green to red
      clear("#070707");
      const n = 20, rows = 18, b = bands(n), cw = W / n, rh = H * 0.9 / rows, hold = st.hold || (st.hold = new Float32Array(n));
      const cols = [[40, 230, 90], [255, 200, 0], [255, 50, 40]];
      for (let i = 0; i < n; i++) {
        const lit = Math.round(b[i] * rows);
        hold[i] = Math.max(hold[i] - A.dt * 6, lit);
        for (let r = 0; r < rows; r++) {
          const on = r < lit || r === Math.floor(hold[i]), col = cols[r > rows * 0.8 ? 2 : r > rows * 0.55 ? 1 : 0];
          g.fillStyle = on ? `rgb(${col})` : `rgba(${col},0.08)`;
          g.fillRect(i * cw + cw * 0.12, H * 0.95 - (r + 1) * rh + rh * 0.15, cw * 0.76, rh * 0.7);
        }
      }
    } },
    { id: "scope", name: "Oscilloscope", draw() {          // a glowing scope trace
      fade(0.3, "0,8,4");
      g.strokeStyle = "rgba(57,255,136,0.12)"; g.lineWidth = 1; g.beginPath();
      for (let k = 1; k < 8; k++) { g.moveTo(0, k * H / 8); g.lineTo(W, k * H / 8); }
      for (let k = 1; k < 12; k++) { g.moveTo(k * W / 12, 0); g.lineTo(k * W / 12, H); }
      g.stroke();
      glowStroke("#39ff88", Math.max(1.5, H / 200), () => {
        for (let i = 0; i < 1024; i += 4) { const x = i / 1023 * W, y = H / 2 + A.wave[i] * H * 0.38; i ? g.lineTo(x, y) : g.moveTo(x, y); }
      });
    } },
    { id: "xy", name: "Vectorscope", draw() {              // left against right channel, like a studio goniometer
      fade(0.22, "2,4,10");
      g.strokeStyle = "rgba(120,200,255,0.18)"; g.lineWidth = 1; g.beginPath();
      g.moveTo(W / 2 - H * 0.42, H / 2); g.lineTo(W / 2 + H * 0.42, H / 2); g.moveTo(W / 2, H * 0.08); g.lineTo(W / 2, H * 0.92); g.stroke();
      glowStroke(hsl(190 + A.level * 120, 100, 65), Math.max(1.2, H / 320), () => {
        for (let i = 0; i < 512; i += 2) {
          const m = (A.L[i] + A.R[i]) * 0.5, s = (A.L[i] - A.R[i]) * 0.5;
          const x = W / 2 + s * H * 0.9, y = H / 2 - m * H * 0.9; i ? g.lineTo(x, y) : g.moveTo(x, y);
        }
      });
    } },
    { id: "stars", name: "Starfield", draw(st) {           // flying through space, faster with the beat
      const n = opts.low ? 240 : 400;
      if (!st.s || st.s.length !== n) st.s = Array.from({ length: n }, () => ({ x: rnd(-1, 1), y: rnd(-1, 1), z: rnd(0.1, 1) }));
      fade(0.5, "0,0,6");
      const sp = (0.12 + A.level * 1.3 + A.beatAmt * 0.8) * A.dt, cx = W / 2, cy = H / 2;
      g.strokeStyle = hsl(200 + A.treb * 160, 70, 75); g.lineCap = "round";
      for (let pass = 0; pass < 3; pass++) {          // three depth groups, one stroke each
        g.lineWidth = 0.6 + pass * 1.2; g.globalAlpha = 0.45 + pass * 0.27; g.beginPath();
        for (const s of st.s) {
          if (Math.min(2, Math.floor((1 - s.z) * 3)) !== pass) continue;
          const pz = s.z; s.z -= sp;
          if (s.z <= 0.02) { s.x = rnd(-1, 1); s.y = rnd(-1, 1); s.z = 1; continue; }
          const x = cx + s.x / s.z * W * 0.5, y = cy + s.y / s.z * H * 0.5;
          if (x < 0 || x > W || y < 0 || y > H) { s.z = 1; continue; }
          g.moveTo(cx + s.x / pz * W * 0.5, cy + s.y / pz * H * 0.5); g.lineTo(x, y);
        }
        g.stroke();
      }
      g.globalAlpha = 1;
    } },
    { id: "waterfall", name: "Spectrogram", draw(st) {     // a scrolling waterfall of every frequency
      if (!st.started) { clear(); st.started = 1; }
      const step = Math.max(2, Math.round(W / 320));
      g.drawImage(canvas, -step, 0);
      const n = 128, b = bands(n, 30, 18000), h = H / n;
      for (let i = 0; i < n; i++) {
        const v = b[i];
        g.fillStyle = `rgb(${Math.min(255, v * 400) | 0},${Math.max(0, v * 300 - 80) | 0},${Math.max(0, 120 - v * 120 + v * v * 255) | 0})`;
        g.fillRect(W - step, H - (i + 1) * h, step, h + 1);
      }
    } },
    { id: "fire", name: "Fire", draw(st) {                 // demoscene fire, fed by the spectrum
      const w = 160, h = 100, img = pixelBuffer(st, w, h), d = img.data;
      const heat = st.heat || (st.heat = new Float32Array(w * h));
      const b = bands(32);
      for (let x = 0; x < w; x++) heat[(h - 1) * w + x] = Math.min(1, b[Math.floor(x / w * 32)] * 1.4 + Math.random() * 0.25);
      for (let y = 0; y < h - 1; y++) for (let x = 0; x < w; x++) {
        const below = (y + 1) * w, x1 = (x + 1) % w, xm = (x - 1 + w) % w, b2 = Math.min(h - 1, y + 2) * w;
        heat[y * w + x] = (heat[below + xm] + heat[below + x] + heat[below + x1] + heat[b2 + x]) / 4.05 - 0.004;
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
        g.fillStyle = `rgb(${150 + b[i] * 105 | 0},255,${150 + b[i] * 105 | 0})`;
        g.fillText(chars[Math.floor(Math.random() * chars.length)], i * fs, st.y[i]);
        g.fillStyle = `rgba(0,${120 + b[i] * 135 | 0},40,0.9)`;
        g.fillText(chars[Math.floor(Math.random() * chars.length)], i * fs, st.y[i] - fs);
      }
    } },
    { id: "vu", name: "VU Meters", draw(st) {              // a pair of analogue needle meters
      clear("#1a1410");
      st.nl = (st.nl || 0) * 0.85 + A.vuL * 0.15; st.nr = (st.nr || 0) * 0.85 + A.vuR * 0.15;
      [[st.nl, W * 0.27, "LEFT"], [st.nr, W * 0.73, "RIGHT"]].forEach(([v, cx, lab]) => {
        const mw = W * 0.4, mh = H * 0.55, x = cx - mw / 2, y = H * 0.22;
        g.fillStyle = vgrad("vuface", y, y + mh, [[0, "#fbf0c8"], [1, "#e6d39b"]]); g.strokeStyle = "#6b5530"; g.lineWidth = 4;
        g.beginPath(); g.roundRect ? g.roundRect(x, y, mw, mh, 12) : g.rect(x, y, mw, mh); g.fill(); g.stroke();
        const px = cx, py = y + mh * 1.05, r = mh * 0.85;
        g.lineWidth = 2; g.strokeStyle = "#3a2a10";
        g.beginPath(); g.arc(px, py, r * 0.86, -Math.PI * 0.78, -Math.PI * 0.22); g.stroke();
        g.strokeStyle = "#c0392b"; g.lineWidth = 5;
        g.beginPath(); g.arc(px, py, r * 0.86, -Math.PI * 0.34, -Math.PI * 0.22); g.stroke();
        g.fillStyle = "#3a2a10"; g.font = `bold ${Math.round(mh * 0.1)}px sans-serif`; g.textAlign = "center";
        g.fillText("VU", px, y + mh * 0.62); g.font = `${Math.round(mh * 0.07)}px sans-serif`; g.fillText(lab, px, y + mh * 0.8);
        g.beginPath();
        for (let k = 0; k <= 10; k++) {
          const a = -Math.PI * 0.78 + k / 10 * Math.PI * 0.56;
          g.moveTo(px + Math.cos(a) * r * 0.86, py + Math.sin(a) * r * 0.86); g.lineTo(px + Math.cos(a) * r * 0.95, py + Math.sin(a) * r * 0.95);
        }
        g.strokeStyle = "#3a2a10"; g.lineWidth = 2; g.stroke();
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
        for (let i = 0; i <= 192; i++) {
          const a = i / 192 * TAU + k / 6 * TAU / 6 + A.t * 0.3, r = R + A.wave[(i * 5 + k * 37) % 1024] * H * 0.18 + A.bass * H * 0.08;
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
      if (st.acc > 0.06) { st.acc = 0; st.h.unshift(Float32Array.from(bands(64))); if (st.h.length > 36) st.h.pop(); }
      const rows = st.h.length, x0 = W * 0.18, x1 = W * 0.82;
      g.strokeStyle = "#f2f2f2"; g.lineWidth = 1.5; g.fillStyle = "#000";
      for (let r = rows - 1; r >= 0; r--) {
        const line = st.h[r], y = H * 0.2 + (35 - r) * (H * 0.72 / 36);
        g.beginPath(); g.moveTo(x0, H);
        for (let i = 0; i < 64; i++) { const mid = 1 - Math.abs(i - 31.5) / 32; g.lineTo(x0 + (x1 - x0) * i / 63, y - line[i] * H * 0.22 * mid * mid); }
        g.lineTo(x1, H); g.closePath(); g.fill();
        g.beginPath();
        for (let i = 0; i < 64; i++) { const mid = 1 - Math.abs(i - 31.5) / 32, xx = x0 + (x1 - x0) * i / 63, yy = y - line[i] * H * 0.22 * mid * mid; i ? g.lineTo(xx, yy) : g.moveTo(xx, yy); }
        g.stroke();
      }
    } },
    { id: "bubbles", name: "Bubbles", draw(st) {           // bubbles rising, bigger with the bass
      st.b = st.b || [];
      g.fillStyle = vgrad("bub", 0, H, [[0, "#021a2e"], [1, "#043b5c"]]); g.fillRect(0, 0, W, H);
      if (Math.random() < 0.15 + A.mid * 0.8) st.b.push({ x: rnd(0, W), y: H + 20, r: rnd(4, 10) + A.bass * H * 0.05, s: rnd(30, 90), w: rnd(0, TAU) });
      g.strokeStyle = "rgba(200,240,255,0.75)"; g.lineWidth = 1.5; g.fillStyle = "rgba(255,255,255,0.5)";
      st.b = st.b.filter((b) => {
        b.y -= (b.s + A.level * 120) * A.dt * (H / 360); b.w += A.dt * 2;
        const x = b.x + Math.sin(b.w) * 12;
        g.beginPath(); g.arc(x, b.y, b.r, 0, TAU); g.stroke();
        g.beginPath(); g.arc(x - b.r * 0.35, b.y - b.r * 0.35, b.r * 0.22, 0, TAU); g.fill();
        return b.y > -40;
      });
    } },
    { id: "dots", name: "Dot Matrix", draw() {             // a grid of dots that swell with their frequency
      clear("#06060c");
      const cols = opts.low ? 24 : 32, rows = opts.low ? 14 : 18, b = bands(cols), cw = W / cols, rh = H / rows;
      for (let c = 0; c < cols; c++) {
        g.fillStyle = hsl(c / cols * 300 + A.t * 20, 90, 30 + b[c] * 45); g.beginPath();
        for (let r = 0; r < rows; r++) {
          const v = Math.max(0, b[c] - Math.abs(r - rows / 2) / rows * 1.1), rad = Math.min(cw, rh) * (0.08 + v * 0.42);
          const x = c * cw + cw / 2, y = r * rh + rh / 2; g.moveTo(x + rad, y); g.arc(x, y, rad, 0, TAU);
        }
        g.fill();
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
  let glReady = null;           // null: not tried yet
  const glSupported = () => {
    if (glReady !== null) return glReady;
    try { const c = document.createElement("canvas"); glReady = !!(c.getContext("webgl") || c.getContext("experimental-webgl")); } catch { glReady = false; }
    return glReady;
  };
  const ALL = () => (glSupported() ? GPU : []).concat(CLASSIC);
  let scale = 1, ema = 16.7, lastAdj = 0, lockUntil = 0, prevNow = 0, adjFrom = 0;
  let statN = 0, statSum = 0, statAt = 0, statFirst = true;
  function baseSize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    let w = innerWidth * dpr, h = innerHeight * dpr;
    const cap = cur && cur.gl ? (opts.low ? 1280 : 1920) : (opts.low ? 960 : 1600);       // longest side
    const k = Math.min(1, cap / Math.max(w, h));
    return [w * k, h * k];
  }
  function size(keepState) {
    if (!canvas) return;
    const [bw, bh] = baseSize();
    const w = Math.max(240, Math.round(bw * scale)), h = Math.max(135, Math.round(bh * scale));
    const target = cur && cur.gl ? glCanvas : canvas;
    if (target && (target.width !== w || target.height !== h)) {
      target.width = w; target.height = h;
      if (target === canvas) { W = w; H = h; for (const k in gradCache) delete gradCache[k]; if (!keepState && cur) cur.st = {}; clear(); }
    }
  }
  // hold a smooth frame rate: lower the resolution when frames take too long, raise it again when there's room
  function adapt(now) {
    const dt = now - prevNow; prevNow = now;
    if (dt <= 0 || dt > 250) return;
    ema = ema * 0.92 + dt * 0.08;
    statN++; statSum += dt;
    if (now - lastAdj < 1500) return;
    if (ema > 24 && scale > 0.34 && now > lockUntil) {
      adjFrom = ema; scale = Math.max(0.34, scale * 0.82); lastAdj = now; size(true);
    } else if (adjFrom && ema > adjFrom * 0.92 && now - lastAdj < 3200) {
      // smaller didn't help (the screen itself runs slowly, or the cost is elsewhere): don't keep shrinking
      scale = Math.min(1, scale / 0.82); lockUntil = now + 20000; adjFrom = 0; lastAdj = now; size(true);
    } else if (ema < 15 && scale < 1) {
      adjFrom = 0; scale = Math.min(1, scale * 1.12); lastAdj = now; size(true);
    } else if (now - lastAdj > 3200) adjFrom = 0;
    if (opts.onStats && now - statAt > (statFirst ? 6000 : 60000) && statN > 10) {
      statFirst = false;
      const tc = cur && cur.gl ? glCanvas : canvas;
      opts.onStats({ id: curId, name: cur && cur.name, gpu: !!(cur && cur.gl), fps: Math.round(1000 / (statSum / statN)), w: tc.width, h: tc.height });
      statAt = now; statN = 0; statSum = 0;
    }
  }
  function frame(now) {
    raf = requestAnimationFrame(frame);
    analyse(now);
    adapt(now);
    if (opts.cycle && opts.every > 0 && A.t - cycleT > opts.every) next();
    try {
      if (cur.gl) GLX.draw(cur, glCanvas.width, glCanvas.height);
      else cur.draw(cur.st);
    } catch (e) { console.error(e); next(); }
  }
  function show(gpu) {
    if (glCanvas) glCanvas.style.display = gpu ? "block" : "none";
    if (canvas) canvas.style.visibility = gpu ? "hidden" : "";
  }
  function ensureGL() {
    if (glCanvas) return GLX.ok();
    glCanvas = document.createElement("canvas");
    glCanvas.id = "vizgl"; glCanvas.setAttribute("aria-hidden", "true");
    glCanvas.style.cssText = "position:fixed;inset:0;width:100%;height:100%;display:none;background:#000;";
    canvas.insertAdjacentElement("afterend", glCanvas);
    if (!GLX.init(glCanvas)) { glReady = false; return false; }
    return true;
  }
  function pick(id) {
    const list = ALL();
    let v = list.find((x) => x.id === id) || list[0];
    if (v.gl) {
      let ok = ensureGL();
      if (ok) { try { GLX.prepare(v); } catch (e) { console.error("visualizer shader", v.id, e); ok = false; } }
      if (!ok) v = CLASSIC[0];
    }
    cur = { gl: !!v.gl, id: v.id, name: v.name, draw: v.draw, frag: v.frag, fb: v.fb, st: {} }; curId = v.id; cycleT = A.t;
    if (cur.gl) GLX.reset();
    show(cur.gl);
    size();
    if (!cur.gl && g) { g.globalCompositeOperation = "source-over"; g.globalAlpha = 1; g.shadowBlur = 0; clear(); }
    if (opts.onSwitch) opts.onSwitch(v);
  }
  function next() {
    const list = ALL(), i = list.findIndex((x) => x.id === curId);
    pick(list[(i + 1) % list.length].id);
  }
  window.VIZ = {
    get list() { return ALL().map(({ id, name, gl }) => ({ id, name, gpu: !!gl })); },
    // start drawing on `cv` (a 2D canvas; the GPU ones get a canvas of their own next to it), listening to `video`.
    // which: a visualizer id or "cycle". Returns false if the sound can't be listened to yet (the browser wants a tap
    // first); it still draws, with a stand-in signal.
    start(cv, video, which, o = {}) {
      Object.assign(opts, o);
      canvas = cv; g = cv.getContext("2d", { alpha: false });
      const ok = connect(video);
      opts.cycle = which === "cycle";
      if (!raf) { t0 = lastT = prevNow = performance.now(); A.t = 0; scale = opts.low ? 0.7 : 1; ema = 16.7; statAt = performance.now(); statFirst = true; }
      if (opts.cycle ? !cur : curId !== which) pick(opts.cycle ? (curId || ALL()[0].id) : which);
      else { show(cur.gl); size(); }
      if (!raf) raf = requestAnimationFrame(frame);
      return ok;
    },
    stop() { cancelAnimationFrame(raf); raf = 0; if (glCanvas) glCanvas.style.display = "none"; if (canvas) canvas.style.visibility = ""; },
    running: () => !!raf,
    current: () => curId,
    next, resize: () => size(true),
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
  addEventListener("resize", () => size(true));
})();
