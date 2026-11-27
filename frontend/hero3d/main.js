/*
 * Kelhonic home-page hero: a 3D installation wall.
 *
 * One supply route comes in from the left, then splits: armoured cable rises into a distribution board, the copper
 * water main runs on through a gate valve, a sight glass, a water meter and a pressure gauge. When the scene appears
 * the valve wheel turns, water starts moving in the sight glass, the meter spins, the gauge needle rises, and the
 * breakers switch on one by one before current pulses run along the cables. Then it settles to a quiet idle.
 *
 * Everything is modelled in code (no model files to download) and lit with physically based materials.
 *
 * Built by frontend/build.mjs into static/js/kp-hero3d.js. Loaded only by static/js/kp-hero3d-loader.js, which first
 * checks the device can run it. This file still protects itself: it gives up on software-only graphics, lowers its
 * resolution when frames get slow, pauses when the hero is off screen or the tab is hidden, and freezes on a still
 * frame if the device still can't keep up. If anything fails, the normal hero photo simply stays.
 */
import {
  ACESFilmicToneMapping, AdditiveBlending, BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, Color,
  CurvePath, CylinderGeometry, DirectionalLight, DoubleSide, ExtrudeGeometry, Group, HemisphereLight, LineCurve3,
  MathUtils, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, MeshStandardMaterial, PCFShadowMap, PerspectiveCamera,
  PlaneGeometry, PMREMGenerator, Points, PointsMaterial, QuadraticBezierCurve3, RepeatWrapping, Scene, ShaderMaterial,
  Shape, SpotLight, SRGBColorSpace, TorusGeometry, TubeGeometry, Vector2, Vector3, WebGLRenderer, WebGLRenderTarget,
  HalfFloatType, UnsignedByteType, CircleGeometry,
} from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";

const FORCE = /[?&]hero3d=force\b/.test(location.search);   // for testing on machines without a real GPU
const DEBUG = /[?&]hero3d=debug\b/.test(location.search);
const HQ = /[?&]hero3d=hq\b/.test(location.search);       // testing: never lower the quality
const log = (...a) => { if (DEBUG || FORCE) console.info("[hero3d]", ...a); };

const ease = {
  outCubic: (t) => 1 - Math.pow(1 - t, 3),
  inOutCubic: (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  outBack: (t) => { const c1 = 1.4, c3 = c1 + 1; return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2); },
};
const clamp01 = (x) => Math.min(1, Math.max(0, x));
const phase = (t, start, dur) => clamp01((t - start) / dur);

/* ------------------------------------------------------------------ textures drawn on a canvas */

function canvasTexture(w, h, draw, { srgb = true, repeat = null } = {}) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  draw(c.getContext("2d"), w, h);
  const t = new CanvasTexture(c);
  if (srgb) t.colorSpace = SRGBColorSpace;
  if (repeat) { t.wrapS = t.wrapT = RepeatWrapping; t.repeat.set(repeat[0], repeat[1]); }
  t.anisotropy = 4;
  return t;
}

function rand(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }

// Rendered plaster/concrete: soft blotches plus fine grain.
function wallTextures() {
  const r = rand(7);
  const paint = (ctx, w, h, base, spread) => {
    ctx.fillStyle = base; ctx.fillRect(0, 0, w, h);
    for (let i = 0; i < 260; i++) {
      const x = r() * w, y = r() * h, rad = 20 + r() * 120, a = r() * spread;
      const g = ctx.createRadialGradient(x, y, 0, x, y, rad);
      const v = r() > 0.5 ? 255 : 0;
      g.addColorStop(0, `rgba(${v},${v},${v},${a})`); g.addColorStop(1, `rgba(${v},${v},${v},0)`);
      ctx.fillStyle = g; ctx.fillRect(x - rad, y - rad, rad * 2, rad * 2);
    }
    const img = ctx.getImageData(0, 0, w, h);
    for (let i = 0; i < img.data.length; i += 4) {
      const n = (r() - 0.5) * 26;
      img.data[i] += n; img.data[i + 1] += n; img.data[i + 2] += n;
    }
    ctx.putImageData(img, 0, 0);
  };
  const map = canvasTexture(512, 512, (ctx, w, h) => paint(ctx, w, h, "#7d8794", 0.05), { repeat: [6, 3] });
  const rough = canvasTexture(512, 512, (ctx, w, h) => paint(ctx, w, h, "#d8d8d8", 0.08), { srgb: false, repeat: [6, 3] });
  return { map, rough };
}

// Fine lengthwise polishing lines for copper and brass (tube UVs run along the pipe).
function brushedRoughness(base = 0.3) {
  const r = rand(11);
  return canvasTexture(1024, 64, (ctx, w, h) => {
    const v = Math.round(base * 255);
    ctx.fillStyle = `rgb(${v},${v},${v})`; ctx.fillRect(0, 0, w, h);
    for (let i = 0; i < 900; i++) {
      const y = r() * h, len = 40 + r() * 400, x = r() * w, d = (r() - 0.5) * 70;
      ctx.strokeStyle = `rgba(${v + d},${v + d},${v + d},0.55)`; ctx.lineWidth = 0.6 + r();
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + len, y); ctx.stroke();
    }
  }, { srgb: false, repeat: [8, 1] });
}

// Steel-wire armour: a tight helix of wires, as a bump map.
function armourBump() {
  return canvasTexture(256, 64, (ctx, w, h) => {
    ctx.fillStyle = "#808080"; ctx.fillRect(0, 0, w, h);
    for (let x = -h; x < w + h; x += 8) {
      const g = ctx.createLinearGradient(x, 0, x + 8, 0);
      g.addColorStop(0, "#202020"); g.addColorStop(0.5, "#ffffff"); g.addColorStop(1, "#202020");
      ctx.strokeStyle = g; ctx.lineWidth = 7;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x + h * 0.6, h); ctx.stroke();
    }
  }, { srgb: false, repeat: [60, 1] });
}

function gaugeFace() {
  return canvasTexture(512, 512, (ctx, w) => {
    const c = w / 2;
    ctx.fillStyle = "#f4f2ec"; ctx.beginPath(); ctx.arc(c, c, c, 0, Math.PI * 2); ctx.fill();
    const a0 = MathUtils.degToRad(225), span = MathUtils.degToRad(270);
    const ang = (v) => a0 - (v / 10) * span;
    ctx.lineWidth = 22; ctx.strokeStyle = "#c62f25";
    ctx.beginPath(); ctx.arc(c, c, c * 0.78, -ang(8), -ang(10)); ctx.stroke();
    ctx.lineWidth = 10; ctx.strokeStyle = "#2f8a4e";
    ctx.beginPath(); ctx.arc(c, c, c * 0.78, -ang(2), -ang(5)); ctx.stroke();
    for (let i = 0; i <= 50; i++) {
      const a = ang(i / 5), major = i % 5 === 0, r1 = c * 0.86, r2 = c * (major ? 0.7 : 0.77);
      ctx.strokeStyle = "#1d2228"; ctx.lineWidth = major ? 6 : 2.5;
      ctx.beginPath();
      ctx.moveTo(c + Math.cos(a) * r1, c - Math.sin(a) * r1);
      ctx.lineTo(c + Math.cos(a) * r2, c - Math.sin(a) * r2); ctx.stroke();
      if (major) {
        ctx.fillStyle = "#1d2228"; ctx.font = "600 44px 'Barlow Condensed', 'Arial Narrow', sans-serif";
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(String(i / 5), c + Math.cos(a) * c * 0.55, c - Math.sin(a) * c * 0.55);
      }
    }
    ctx.fillStyle = "#1d2228"; ctx.font = "600 38px 'Barlow Condensed', 'Arial Narrow', sans-serif";
    ctx.textAlign = "center"; ctx.fillText("bar", c, c + c * 0.42);
    ctx.font = "500 22px 'Barlow', sans-serif"; ctx.fillStyle = "#6a717b"; ctx.fillText("KELHONIC", c, c + c * 0.6);
  });
}

function meterFace() {
  return canvasTexture(512, 512, (ctx, w) => {
    const c = w / 2;
    ctx.fillStyle = "#0f2a4a"; ctx.beginPath(); ctx.arc(c, c, c, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,.25)"; ctx.lineWidth = 4; ctx.beginPath(); ctx.arc(c, c, c * 0.9, 0, Math.PI * 2); ctx.stroke();
    const digits = "00472", bw = 54, bh = 78, x0 = c - (bw * 5 + 6 * 4) / 2, y0 = c - 130;
    for (let i = 0; i < 5; i++) {
      ctx.fillStyle = i < 4 ? "#f1f3f5" : "#c62f25";
      ctx.fillRect(x0 + i * (bw + 6), y0, bw, bh);
      ctx.fillStyle = i < 4 ? "#111" : "#fff"; ctx.font = "600 64px 'Barlow Condensed', 'Arial Narrow', sans-serif";
      ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(digits[i], x0 + i * (bw + 6) + bw / 2, y0 + bh / 2 + 3);
    }
    ctx.fillStyle = "#dfe5ec"; ctx.font = "600 40px 'Barlow Condensed', sans-serif"; ctx.textAlign = "center";
    ctx.fillText("m³", c, y0 + bh + 44);
    ctx.font = "500 22px 'Barlow', sans-serif"; ctx.fillStyle = "rgba(223,229,236,.7)"; ctx.fillText("Q3 2.5  R160", c, c + 150);
  });
}

function plateTexture(lines, { bg = "#c9ced4", fg = "#20262d", w = 512, h = 160 } = {}) {
  return canvasTexture(w, h, (ctx) => {
    ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);
    const r = rand(3);
    for (let i = 0; i < 400; i++) { ctx.fillStyle = `rgba(255,255,255,${r() * 0.08})`; ctx.fillRect(0, r() * h, w, 1); }
    ctx.fillStyle = fg; ctx.textAlign = "left"; ctx.textBaseline = "middle";
    lines.forEach(([text, size, weight], i) => {
      ctx.font = `${weight} ${size}px 'Barlow Condensed', 'Arial Narrow', sans-serif`;
      ctx.fillText(text, 26, (h / (lines.length + 1)) * (i + 1));
    });
  });
}

function warningSticker() {
  return canvasTexture(256, 256, (ctx, w) => {
    ctx.fillStyle = "#f2c230"; ctx.strokeStyle = "#111"; ctx.lineWidth = 14; ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(w / 2, 18); ctx.lineTo(w - 16, w - 30); ctx.lineTo(16, w - 30); ctx.closePath();
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#111"; ctx.beginPath();
    ctx.moveTo(140, 70); ctx.lineTo(98, 150); ctx.lineTo(130, 150); ctx.lineTo(112, 210); ctx.lineTo(162, 122);
    ctx.lineTo(130, 122); ctx.lineTo(150, 70); ctx.closePath(); ctx.fill();
  });
}

/* ------------------------------------------------------------------ geometry helpers */

// A run of pipe through points with bent (not mitred) corners, like real bent copper or cable.
function bentPath(points, bend = 0.28) {
  const path = new CurvePath();
  const P = points.map((p) => new Vector3(...p));
  let start = P[0].clone();
  for (let i = 1; i < P.length; i++) {
    const cur = P[i];
    if (i === P.length - 1) { path.add(new LineCurve3(start, cur.clone())); break; }
    const next = P[i + 1];
    const dIn = cur.clone().sub(P[i - 1]).normalize(), dOut = next.clone().sub(cur).normalize();
    const r = Math.min(bend, cur.distanceTo(P[i - 1]) / 2, next.distanceTo(cur) / 2);
    const a = cur.clone().addScaledVector(dIn, -r), b = cur.clone().addScaledVector(dOut, r);
    path.add(new LineCurve3(start, a));
    path.add(new QuadraticBezierCurve3(a, cur.clone(), b));
    start = b;
  }
  return path;
}

function tube(path, radius, material, segPerUnit = 10, radial = 24) {
  const len = path.getLength();
  const g = new TubeGeometry(path, Math.max(8, Math.ceil(len * segPerUnit)), radius, radial, false);
  const m = new Mesh(g, material);
  m.castShadow = true; m.receiveShadow = true;
  m.userData.length = len;
  return m;
}

function cyl(r, h, mat, seg = 32, axis = "y") {
  const m = new Mesh(new CylinderGeometry(r, r, h, seg), mat);
  if (axis === "x") m.rotation.z = Math.PI / 2;
  if (axis === "z") m.rotation.x = Math.PI / 2;
  m.castShadow = true; m.receiveShadow = true;
  return m;
}

function box(w, h, d, mat) {
  const m = new Mesh(new BoxGeometry(w, h, d), mat);
  m.castShadow = true; m.receiveShadow = true;
  return m;
}

/* ------------------------------------------------------------------ shaders */

// Pulses of current travelling along a cable: a thin additive sleeve over the armour.
function currentMaterial(length, speed = 1.6, spacing = 1.5) {
  return new ShaderMaterial({
    transparent: true, depthWrite: false, blending: AdditiveBlending,
    uniforms: { uTime: { value: 0 }, uOn: { value: 0 }, uLen: { value: length }, uSpeed: { value: speed }, uGap: { value: spacing },
                uColor: { value: new Color("#ffb347") } },
    vertexShader: `varying vec2 vUv; varying vec3 vN; varying vec3 vV;
      void main(){ vUv = uv; vec4 mv = modelViewMatrix * vec4(position,1.0); vN = normalize(normalMatrix*normal); vV = normalize(-mv.xyz);
      gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform float uTime, uOn, uLen, uSpeed, uGap; uniform vec3 uColor; varying vec2 vUv; varying vec3 vN; varying vec3 vV;
      void main(){
        float s = vUv.x * uLen - uTime * uSpeed;
        float b = fract(s / uGap);
        float head = smoothstep(0.0, 0.04, b) * (1.0 - smoothstep(0.04, 0.42, b));
        float rim = pow(1.0 - abs(dot(vN, vV)), 1.5);
        float a = head * uOn * (0.35 + 0.9 * rim);
        gl_FragColor = vec4(uColor * a * 2.6, a);
      }`,
  });
}

// Water moving through the sight glass: streaks, drifting bubbles and a bright edge.
function waterMaterial() {
  return new ShaderMaterial({
    transparent: true, depthWrite: false,
    uniforms: { uTime: { value: 0 }, uFlow: { value: 0 } },
    vertexShader: `varying vec3 vP; varying vec3 vN; varying vec3 vV;
      void main(){ vP = position; vec4 mv = modelViewMatrix * vec4(position,1.0); vN = normalize(normalMatrix*normal); vV = normalize(-mv.xyz);
      gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform float uTime, uFlow; varying vec3 vP; varying vec3 vN; varying vec3 vV;
      float h(vec2 p){ return fract(sin(dot(p, vec2(127.1,311.7))) * 43758.5453); }
      float n(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
        return mix(mix(h(i),h(i+vec2(1,0)),f.x), mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x), f.y); }
      void main(){
        float ang = atan(vP.z, vP.x);
        float along = vP.y;                          // cylinder axis
        float t = uTime * uFlow;
        float streak = n(vec2(along * 3.0 - t * 4.0, ang * 2.0)) * n(vec2(along * 7.0 - t * 6.5, ang * 5.0));
        vec2 bc = vec2(along * 9.0 - t * 7.0, ang * 3.0);
        float bub = smoothstep(0.93, 0.99, h(floor(bc))) * smoothstep(0.5, 0.15, length(fract(bc) - 0.5));
        float fres = pow(1.0 - abs(dot(vN, vV)), 2.0);
        vec3 deep = vec3(0.03, 0.22, 0.42), light = vec3(0.35, 0.72, 0.95);
        vec3 col = mix(deep, light, streak * 0.9 * uFlow + fres * 0.6) + bub * uFlow * 0.9;
        gl_FragColor = vec4(col, 0.78);
      }`,
  });
}

/* ------------------------------------------------------------------ the scene */

function buildScene(scene) {
  const anim = {};
  const rig = new Group();
  scene.add(rig);

  const roughBrush = brushedRoughness(0.32);
  const copper = new MeshPhysicalMaterial({ color: "#e09a6f", metalness: 1, roughness: 0.32, roughnessMap: roughBrush,
                                            clearcoat: 0.25, clearcoatRoughness: 0.35 });
  const copperDark = new MeshPhysicalMaterial({ color: "#b8754f", metalness: 1, roughness: 0.42 });
  const brass = new MeshPhysicalMaterial({ color: "#d9b36a", metalness: 1, roughness: 0.3, roughnessMap: roughBrush });
  const chrome = new MeshStandardMaterial({ color: "#e8ecf0", metalness: 1, roughness: 0.12 });
  const steelPaint = new MeshStandardMaterial({ color: "#878e97", metalness: 0.3, roughness: 0.5 });
  const steelDark = new MeshStandardMaterial({ color: "#4a525c", metalness: 0.6, roughness: 0.4 });
  const galv = new MeshStandardMaterial({ color: "#a9b0b8", metalness: 0.85, roughness: 0.45 });
  const armour = new MeshStandardMaterial({ color: "#2c3239", metalness: 0.35, roughness: 0.55, bumpMap: armourBump(), bumpScale: 1.4 });
  const sheath = new MeshStandardMaterial({ color: "#1d2127", metalness: 0, roughness: 0.62 });
  const red = new MeshPhysicalMaterial({ color: "#b3261e", metalness: 0.1, roughness: 0.38, clearcoat: 0.6, clearcoatRoughness: 0.25 });
  const breakerBody = new MeshStandardMaterial({ color: "#eceae4", roughness: 0.55 });
  const glass = new MeshPhysicalMaterial({ color: "#ffffff", metalness: 0, roughness: 0.04, transparent: true, opacity: 0.16,
                                           clearcoat: 1, clearcoatRoughness: 0.02, depthWrite: false });

  /* Wall */
  const wt = wallTextures();
  const wall = new Mesh(new PlaneGeometry(80, 40), new MeshStandardMaterial({ color: "#556a8a", map: wt.map, roughnessMap: wt.rough, roughness: 0.95, envMapIntensity: 0.04 }));
  wall.position.set(0, 0, -0.32);
  wall.receiveShadow = true;
  scene.add(wall);
  scene.userData.wall = wall;

  /* Layout (rig units ~ metres). Wall at z=-0.32; pipes stand off it on clips.
     Water main along y=0: valve, sight glass, meter, tee with gauge, then down to the building.
     Armoured supply cable along y=1.55 into the side of the distribution board; two circuits leave its top. */
  const Zp = 0, Zc = 0.02;
  const BX = 5.95, BY = 0.95, W = 1.4, H = 1.8, D = 0.34;
  const waterPts = [[-40, 0, Zp], [4.45, 0, Zp], [4.45, -14, Zp]];
  const cablePts = [[-40, 1.55, Zc], [BX - W / 2 - 0.06, 1.55, Zc]];
  const waterPath = bentPath(waterPts, 0.32), cablePath = bentPath(cablePts, 0.3);
  const water = tube(waterPath, 0.11, copper, 6, 28);
  const cable = tube(cablePath, 0.072, armour, 6, 20);
  rig.add(water, cable);
  const outA = bentPath([[BX - 0.3, BY + H / 2, Zc - 0.1], [BX - 0.3, 14, Zc - 0.1]]);
  const outB = bentPath([[BX + 0.3, BY + H / 2, Zc - 0.1], [BX + 0.3, 2.45, Zc - 0.1], [8.5, 2.45, Zc - 0.1], [8.5, 14, Zc - 0.1]], 0.25);
  const cOutA = tube(outA, 0.05, sheath, 6, 16), cOutB = tube(outB, 0.05, sheath, 6, 16);
  rig.add(cOutA, cOutB);

  // Current pulses on every cable
  anim.current = [];
  [[cable, cablePath, 0.081, 1.6], [cOutA, outA, 0.058, 1.2], [cOutB, outB, 0.058, 1.3]].forEach(([mesh, path, r, gap]) => {
    const mat = currentMaterial(mesh.userData.length, 1.7, gap);
    const sleeve = new Mesh(new TubeGeometry(path, Math.ceil(mesh.userData.length * 8), r, 16, false), mat);
    sleeve.renderOrder = 2;
    rig.add(sleeve); anim.current.push(mat);
  });

  /* Clips: a galvanised saddle round the pipe and a stand-off foot to the wall */
  const addClip = (x, y, z, r, vertical = false) => {
    const g = new Group();
    const ring = new Mesh(new TorusGeometry(r + 0.018, 0.016, 10, 32), galv);
    ring.castShadow = true;
    ring.rotation.set(vertical ? Math.PI / 2 : 0, vertical ? 0 : Math.PI / 2, 0);
    const len = 0.32 + z - r;
    const foot = box(0.07, 0.07, len, galv); foot.position.z = -r - len / 2;
    g.add(ring, foot);
    g.position.set(x, y, z);
    rig.add(g);
  };
  for (let x = -14.6; x < 0; x += 1.55) addClip(x, 0, Zp, 0.11);
  [3.15, 4.05].forEach((x) => addClip(x, 0, Zp, 0.11));
  [-1.3, -2.8].forEach((y) => addClip(4.45, y, Zp, 0.11, true));
  for (let x = -14.2; x < 5; x += 1.55) addClip(x, 1.55, Zc, 0.072);

  /* Solder joints (couplings) on the copper */
  [-9.9, -4.7, -0.15].forEach((x) => { const j = cyl(0.128, 0.13, copperDark, 32, "x"); j.position.set(x, 0, Zp); rig.add(j); });
  const jv = cyl(0.128, 0.13, copperDark, 32); jv.position.set(4.45, -2.05, Zp); rig.add(jv);

  /* Gate valve with a red handwheel (stem points at the viewer) */
  const valve = new Group();
  valve.position.set(0.55, 0, Zp);
  const vBody = new Mesh(new CylinderGeometry(0.2, 0.2, 0.42, 6), brass); vBody.rotation.z = Math.PI / 2; vBody.castShadow = true;
  const vNutL = cyl(0.15, 0.1, brass, 6, "x"); vNutL.position.x = -0.27;
  const vNutR = vNutL.clone(); vNutR.position.x = 0.27;
  const bonnet = cyl(0.12, 0.3, brass, 24, "z"); bonnet.position.z = 0.28;
  const stem = cyl(0.025, 0.24, chrome, 12, "z"); stem.position.z = 0.5;
  const wheel = new Group(); wheel.position.z = 0.6;
  const rim = new Mesh(new TorusGeometry(0.2, 0.032, 14, 48), red); rim.castShadow = true;
  const hub = cyl(0.05, 0.07, red, 20, "z");
  wheel.add(rim, hub);
  for (let i = 0; i < 4; i++) { const sp = box(0.4, 0.035, 0.035, red); sp.rotation.z = (i * Math.PI) / 4; wheel.add(sp); }
  valve.add(vBody, vNutL, vNutR, bonnet, stem, wheel);
  rig.add(valve);
  anim.wheel = wheel;

  /* Sight glass: water visible inside a glass section between brass end caps */
  const sight = new Group(); sight.position.set(1.45, 0, Zp);
  const wMat = waterMaterial();
  const waterCore = new Mesh(new CylinderGeometry(0.1, 0.1, 0.62, 32, 1, true), wMat); waterCore.rotation.z = Math.PI / 2;
  const glassTube = new Mesh(new CylinderGeometry(0.135, 0.135, 0.62, 40, 1, true), glass); glassTube.rotation.z = Math.PI / 2;
  glassTube.renderOrder = 3;
  const capL = cyl(0.165, 0.11, brass, 6, "x"); capL.position.x = -0.36;
  const capR = capL.clone(); capR.position.x = 0.36;
  sight.add(waterCore, glassTube, capL, capR);
  for (let i = 0; i < 3; i++) {
    const a = (i / 3) * Math.PI * 2 + 0.5, rod = cyl(0.012, 0.72, chrome, 8, "x");
    rod.position.set(0, Math.cos(a) * 0.16, Math.sin(a) * 0.16); sight.add(rod);
  }
  rig.add(sight);
  anim.water = wMat;
  // the copper main stops either side of the sight glass so the water shows through
  water.geometry.dispose();
  water.geometry = new TubeGeometry(bentPath([[-40, 0, Zp], [1.04, 0, Zp]]), 260, 0.11, 28, false);
  const water2 = tube(bentPath([[1.86, 0, Zp], [4.45, 0, Zp], [4.45, -14, Zp]], 0.32), 0.11, copper, 6, 28);
  rig.add(water2);

  /* Water meter: brass body on the pipe, dial facing the viewer, red star wheel that spins with the flow */
  const meter = new Group(); meter.position.set(2.55, 0, Zp);
  const mBody = cyl(0.19, 0.5, brass, 40, "x");
  const mNeck = cyl(0.2, 0.16, brass, 40, "z"); mNeck.position.z = 0.16;
  const mBezel = new Mesh(new TorusGeometry(0.2, 0.025, 12, 48), brass); mBezel.position.z = 0.245;
  const mFace = new Mesh(new CircleGeometry(0.19, 48), new MeshStandardMaterial({ map: meterFace(), roughness: 0.5 }));
  mFace.position.z = 0.241;
  const mGlass = new Mesh(new CircleGeometry(0.195, 48), glass); mGlass.position.z = 0.252;
  const star = new Shape();
  for (let i = 0; i < 12; i++) { const r = i % 2 ? 0.018 : 0.042, a = (i / 12) * Math.PI * 2; i ? star.lineTo(Math.cos(a) * r, Math.sin(a) * r) : star.moveTo(r, 0); }
  const starMesh = new Mesh(new ExtrudeGeometry(star, { depth: 0.004, bevelEnabled: false }), new MeshStandardMaterial({ color: "#d1302a", roughness: 0.4 }));
  starMesh.position.set(0.075, -0.065, 0.243);
  const mNutL = cyl(0.14, 0.1, brass, 6, "x"); mNutL.position.x = -0.32;
  const mNutR = mNutL.clone(); mNutR.position.x = 0.32;
  meter.add(mBody, mNeck, mBezel, mFace, mGlass, starMesh, mNutL, mNutR);
  rig.add(meter);
  anim.star = starMesh;

  /* Tee with a short riser to a pressure gauge */
  const tee = cyl(0.135, 0.3, copperDark, 32, "x"); tee.position.set(3.6, 0, Zp); rig.add(tee);
  const teeUp = cyl(0.1, 0.14, copperDark, 24); teeUp.position.set(3.6, 0.14, Zp); rig.add(teeUp);
  const riser = tube(bentPath([[3.6, 0, Zp], [3.6, 0.62, Zp]]), 0.055, copper, 10, 20); rig.add(riser);
  const gauge = new Group(); gauge.position.set(3.6, 0.88, Zp);
  const gCase = cyl(0.25, 0.12, chrome, 48, "z");
  const gSocket = cyl(0.07, 0.1, brass, 6); gSocket.position.y = -0.27;
  const gFace = new Mesh(new CircleGeometry(0.235, 64), new MeshStandardMaterial({ map: gaugeFace(), roughness: 0.6 }));
  gFace.position.z = 0.061;
  const needle = new Group(); needle.position.z = 0.068;
  const nBar = box(0.19, 0.012, 0.004, new MeshStandardMaterial({ color: "#c62f25", roughness: 0.4 })); nBar.position.x = 0.07;
  const nCap = cyl(0.018, 0.01, steelDark, 16, "z");
  needle.add(nBar, nCap);
  const gGlass = new Mesh(new CircleGeometry(0.24, 64), glass); gGlass.position.z = 0.078;
  gauge.add(gCase, gSocket, gFace, needle, gGlass);
  rig.add(gauge);
  anim.needle = needle;

  /* Distribution board */
  const board = new Group(); board.position.set(BX, BY, -0.12);
  const t = 0.05;
  const back = box(W, H, 0.02, steelPaint); back.position.z = -D / 2;
  [[t, H, D, -W / 2 + t / 2, 0], [t, H, D, W / 2 - t / 2, 0], [W, t, D, 0, H / 2 - t / 2], [W, t, D, 0, -H / 2 + t / 2]]
    .forEach(([w, h, d, x, y]) => { const sd = box(w, h, d, steelPaint); sd.position.set(x, y, 0); board.add(sd); });
  board.add(back);
  // front cover, with a window over the breakers
  const fz = D / 2 + 0.01, winY = 0.1, winH = 0.6, winW = W - 0.26;
  const topH = H / 2 - (winY + winH / 2), botH = (winY - winH / 2) + H / 2, sideW = (W - winW) / 2;
  [[W, topH, 0, H / 2 - topH / 2], [W, botH, 0, -H / 2 + botH / 2], [sideW, winH, -W / 2 + sideW / 2, winY], [sideW, winH, W / 2 - sideW / 2, winY]]
    .forEach(([w, h, x, y]) => { const b = box(w, h, 0.025, steelPaint); b.position.set(x, y, fz); board.add(b); });
  const coverGlass = new Mesh(new PlaneGeometry(winW, winH), glass); coverGlass.position.set(0, winY, fz + 0.016); coverGlass.renderOrder = 3;
  board.add(coverGlass);
  const seam = box(W - 0.04, 0.006, 0.006, steelDark); seam.position.set(0, -H / 2 + 0.06, fz + 0.014); board.add(seam);
  // DIN rail and breakers: the first is the red-handled main switch
  const rail = box(winW - 0.06, 0.05, 0.02, galv); rail.position.set(0, winY, -D / 2 + 0.07); board.add(rail);
  anim.toggles = []; anim.leds = [];
  const n = 6, bw = 0.15, gap = 0.012, x0 = -((n * bw + (n - 1) * gap) / 2) + bw / 2;
  for (let i = 0; i < n; i++) {
    const g = new Group(); g.position.set(x0 + i * (bw + gap), winY, -D / 2 + 0.17);
    const body = box(bw, 0.44, 0.2, i === 0 ? new MeshStandardMaterial({ color: "#3c4148", roughness: 0.5 }) : breakerBody);
    const pivot = new Group(); pivot.position.set(0, 0.02, 0.1);
    const lever = box(0.06, 0.13, 0.05, new MeshStandardMaterial({ color: i === 0 ? "#c62f25" : "#2b3036", roughness: 0.45 }));
    lever.position.y = 0.05; pivot.add(lever); pivot.rotation.x = 0.55;   // tilted down = off
    const ledMat = new MeshBasicMaterial({ color: "#1f2a22" });
    const led = new Mesh(new BoxGeometry(0.03, 0.03, 0.01), ledMat); led.position.set(0, -0.15, 0.101);
    g.add(body, pivot, led);
    board.add(g);
    anim.toggles.push(pivot); anim.leds.push(ledMat);
  }
  const plate = new Mesh(new PlaneGeometry(0.82, 0.25), new MeshStandardMaterial({ map: plateTexture([["KELHONIC  DB-1", 64, 700], ["230/400 V  63 A  IP54", 40, 500]]), metalness: 0.6, roughness: 0.35 }));
  plate.position.set(-0.2, 0.66, fz + 0.016); board.add(plate);
  const sticker = new Mesh(new PlaneGeometry(0.24, 0.24), new MeshStandardMaterial({ map: warningSticker(), transparent: true, roughness: 0.5 }));
  sticker.position.set(0.44, 0.66, fz + 0.016); board.add(sticker);
  const handle = box(0.05, 0.2, 0.05, steelDark); handle.position.set(W / 2 - 0.12, -0.45, fz + 0.04); board.add(handle);
  // cable glands: supply into the left side, circuits out of the top
  const glandL = cyl(0.085, 0.12, steelDark, 6, "x"); glandL.position.set(-W / 2 - 0.05, 1.55 - BY, 0.12); board.add(glandL);
  [-0.3, 0.3].forEach((x) => { const gl = cyl(0.07, 0.12, steelDark, 6); gl.position.set(x, H / 2 + 0.05, 0.02); board.add(gl); });
  rig.add(board);

  /* Fine dust in the air, catching the light */
  const count = 140, pos = new Float32Array(count * 3), r = rand(5);
  for (let i = 0; i < count; i++) { pos[i * 3] = -2 + r() * 11; pos[i * 3 + 1] = -1.5 + r() * 5; pos[i * 3 + 2] = 0.2 + r() * 3.5; }
  const dg = new BufferGeometry(); dg.setAttribute("position", new BufferAttribute(pos, 3));
  const dust = new Points(dg, new PointsMaterial({ color: "#ffe3c2", size: 0.014, transparent: true, opacity: 0.28, depthWrite: false, blending: AdditiveBlending }));
  rig.add(dust);
  anim.dust = dust;

  // Bounding box of the hardware the viewer should see (rig coordinates)
  anim.focus = { min: new Vector2(-0.45, -0.42), max: new Vector2(6.75, 2.0) };
  return { rig, anim };
}

/* ------------------------------------------------------------------ main */

export function start(hero) {
  const wrap = document.createElement("div");
  wrap.className = "kp-hero__3d";
  wrap.setAttribute("aria-hidden", "true");
  const canvas = document.createElement("canvas");
  wrap.appendChild(canvas);
  hero.insertBefore(wrap, hero.querySelector(".kp-hero__grid"));

  let renderer;
  try {
    renderer = new WebGLRenderer({ canvas, antialias: false, powerPreference: "high-performance", stencil: false });
  } catch (e) { wrap.remove(); log("no WebGL", e); return null; }
  const gl = renderer.getContext();
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  const gpu = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : "";
  if (!FORCE && /swiftshader|llvmpipe|software|basic render/i.test(gpu)) {
    log("software graphics, keeping the photo:", gpu);
    renderer.dispose(); wrap.remove(); return null;
  }

  const maxDpr = Math.min(window.devicePixelRatio || 1, 1.75);
  let dpr = maxDpr;
  renderer.setPixelRatio(dpr);
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.72;
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;

  const scene = new Scene();
  scene.background = new Color("#1b2a3f");
  const pmrem = new PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.55;
  pmrem.dispose();

  const camera = new PerspectiveCamera(30, 1, 0.1, 200);

  scene.add(new HemisphereLight("#9fb6d6", "#0e1826", 0.1));
  const key = new DirectionalLight("#ffd8b0", 7);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.bias = -0.0004; key.shadow.normalBias = 0.02; key.shadow.radius = 4;
  scene.add(key, key.target);
  const rimLight = new SpotLight("#7fb2ff", 5, 30, 0.5, 0.8, 1.6);
  scene.add(rimLight, rimLight.target);

  const { rig, anim } = buildScene(scene);

  // Post-processing: multisampled render, gentle bloom on the hot parts only (LEDs and current), then tone mapping
  const floatOK = renderer.extensions.has("EXT_color_buffer_float") || renderer.extensions.has("EXT_color_buffer_half_float");
  const rt = new WebGLRenderTarget(1, 1, { type: floatOK ? HalfFloatType : UnsignedByteType, samples: 4 });
  const composer = new EffectComposer(renderer, rt);
  composer.addPass(new RenderPass(scene, camera));
  const bloom = new UnrealBloomPass(new Vector2(1, 1), 0.55, 0.5, 0.92);
  let useComposer = true;   // switched off if this GPU draws nothing through it (checked on the first frame)
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  /* Layout: measure the empty part of the hero (right of the headline, above the service list) and fit the hardware
     into it. The camera looks straight at the hardware and a lens shift (setViewOffset) moves it to that spot, so
     turning the camera later never slides it out of place. */
  const look = new Vector3();
  const DIST = 16;
  let wallZ = -0.32;
  function freeArea(w, h) {
    const hr = hero.getBoundingClientRect();
    const rel = (el) => { const r = el.getBoundingClientRect(); return { l: r.left - hr.left, r: r.right - hr.left, t: r.top - hr.top, b: r.bottom - hr.top, w: r.width }; };
    const board = hero.querySelector(".kp-board");
    const b = board && board.offsetParent && board.getBoundingClientRect().width > 0 ? rel(board) : null;
    const top = 28, bottom = b ? b.t - 18 : h * 0.55;
    let left = w * 0.36;
    hero.querySelectorAll(".kp-hero__parent, h1, .lead, .kp-hero__inner .btn").forEach((el) => {
      const r = rel(el);
      if (r.w && r.b > top && r.t < bottom) left = Math.max(left, r.r + 56);
    });
    const right = w - Math.max(32, w * 0.03);
    return { left, right, top, bottom: Math.max(bottom, top + 160) };
  }
  function layout() {
    const w = hero.clientWidth, h = hero.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    composer.setPixelRatio(dpr); composer.setSize(w, h);
    camera.aspect = w / h;
    const k = (2 * Math.tan(MathUtils.degToRad(camera.fov / 2)) * DIST) / h;   // world units per pixel on the wall
    const a = freeArea(w, h);
    const fw = anim.focus.max.x - anim.focus.min.x, fh = anim.focus.max.y - anim.focus.min.y;
    const scale = Math.min(((a.right - a.left) * k) / fw, ((a.bottom - a.top) * k) / fh);
    rig.scale.setScalar(scale);
    const cx = (anim.focus.min.x + anim.focus.max.x) / 2, cy = (anim.focus.min.y + anim.focus.max.y) / 2;
    rig.position.set(-cx * scale, -cy * scale, 0);
    wallZ = -0.32 * scale;
    scene.userData.wall.position.z = wallZ;
    // centre of the hardware on screen: middle of the free area, pushed right so it sits against the edge
    const usedW = (fw * scale) / k, usedH = (fh * scale) / k;
    const tx = a.right - usedW / 2 - Math.max(0, (a.right - a.left - usedW) * 0.25);
    const ty = a.top + (a.bottom - a.top) / 2 + Math.max(0, (a.bottom - a.top - usedH) * 0.15);
    camera.setViewOffset(w, h, w / 2 - tx, h / 2 - ty, w, h);
    camera.updateProjectionMatrix();
    look.set(0, 0, 0);
    // the shadow area covers the whole visible wall (a smaller one leaves a hard-edged bright patch)
    const vc = new Vector3((w / 2 - tx) * k, -(h / 2 - ty) * k, 0);
    key.position.set(vc.x - 6, vc.y + 8, 9); key.target.position.copy(vc);
    const sh = Math.max(w, h) * k * 0.62;
    Object.assign(key.shadow.camera, { left: -sh, right: sh, top: sh, bottom: -sh, near: 1, far: 40 });
    key.shadow.camera.updateProjectionMatrix();
    rimLight.position.set(7, 2, 6); rimLight.target.position.set(0, 0, 0);
    renderer.shadowMap.needsUpdate = true;
  }

  /* Input: pointer on desktops, nothing on touch (no permission prompts) */
  const pointer = new Vector2(), smooth = new Vector2();
  const finePointer = matchMedia("(pointer: fine)").matches;
  function onMove(e) {
    const r = hero.getBoundingClientRect();
    pointer.set(MathUtils.clamp(((e.clientX - r.left) / r.width) * 2 - 1, -1, 1), MathUtils.clamp(((e.clientY - r.top) / r.height) * 2 - 1, -1, 1));
  }
  if (finePointer) window.addEventListener("pointermove", onMove, { passive: true });

  /* Running state */
  let last = 0;   // time of the previous frame; 0 after a pause, so the scene doesn't jump ahead
  let t = 0, visible = true, pageShown = !document.hidden, running = false, frozen = false, shown = false;
  let bloomOn = true, frames = 0, slowAcc = 0, slowN = 0, introEnd = 4.2;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");

  function setRunning() {
    const want = visible && pageShown && !frozen && !reduced.matches;
    if (want === running) return;
    running = want;
    if (running) { last = 0; renderer.setAnimationLoop(tick); } else { renderer.setAnimationLoop(null); }
  }

  // The page background shows through if the GPU couldn't draw into the post-processing buffers.
  function composerWorks() {
    const px = new Uint8Array(4);
    gl.readPixels(1, 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    return px[3] > 0;
  }

  function degrade(reason) {
    if (HQ) return;
    if (dpr > 1.01) { dpr = Math.max(1, dpr - 0.25); renderer.setPixelRatio(dpr); layout(); log("lower resolution", dpr, reason); return; }
    if (bloomOn) { bloomOn = false; bloom.enabled = false; useComposer = false; log("bloom off", reason); return; }
    if (renderer.shadowMap.enabled) { renderer.shadowMap.enabled = false; scene.traverse((o) => { if (o.material) o.material.needsUpdate = true; }); log("shadows off"); return; }
    frozen = true; log("freezing on a still frame"); setRunning();
  }

  function tick() {
    const now = performance.now(), dt = last ? Math.min((now - last) / 1000, 0.1) : 1 / 60;
    last = now;
    t += dt; frames++;

    // Opening sequence
    const cam = ease.outCubic(phase(t, 0, 2.8));
    const vOpen = ease.inOutCubic(phase(t, 0.5, 1.5));
    anim.wheel.rotation.z = -vOpen * Math.PI * 3;
    const flow = ease.outCubic(phase(t, 1.0, 1.6));
    anim.water.uniforms.uFlow.value = flow;
    anim.water.uniforms.uTime.value = t;
    anim.star.rotation.z -= dt * 9 * flow;
    const p = 3.2 * ease.outBack(phase(t, 1.2, 1.4)) + (t > 2.6 ? Math.sin(t * 7.3) * 0.03 + Math.sin(t * 2.1) * 0.05 : 0);
    anim.needle.rotation.z = MathUtils.degToRad(225) - (p / 10) * MathUtils.degToRad(270);
    anim.toggles.forEach((tg, i) => {
      const k = ease.outBack(phase(t, 1.7 + i * 0.12, 0.22));
      tg.rotation.x = MathUtils.lerp(0.55, -0.55, k);
      anim.leds[i].color.set(k > 0.6 ? "#4dff88" : "#1f2a22");
    });
    const power = ease.outCubic(phase(t, 2.6, 1.0));
    anim.current.forEach((m) => { m.uniforms.uTime.value = t; m.uniforms.uOn.value = power; });

    // moving parts cast shadows: refresh the shadow map only while they move
    if (t < introEnd) renderer.shadowMap.needsUpdate = true;

    // camera: swings in from the left at the start, then turns a few degrees with the pointer (orbiting the hardware)
    smooth.lerp(pointer, 1 - Math.pow(0.002, dt));
    const yaw = MathUtils.degToRad(-16 * (1 - cam) + smooth.x * 9 + Math.sin(t * 0.21) * 0.8);
    const pitch = MathUtils.degToRad(7 * (1 - cam) - smooth.y * 4 + Math.sin(t * 0.17) * 0.5);
    const dist = DIST + (1 - cam) * 4;
    camera.position.set(Math.sin(yaw) * Math.cos(pitch) * dist, Math.sin(pitch) * dist, Math.cos(yaw) * Math.cos(pitch) * dist);
    camera.lookAt(look);
    anim.dust.rotation.y = Math.sin(t * 0.05) * 0.05;
    anim.dust.position.y = (t * 0.02) % 0.5;

    if (useComposer) composer.render(dt); else renderer.render(scene, camera);

    if (frames === 1 && useComposer && !composerWorks()) {
      useComposer = false; bloomOn = false; renderer.render(scene, camera);
      log("post-processing not supported here, drawing directly");
    }
    if (!shown) { shown = true; requestAnimationFrame(() => wrap.classList.add("is-ready")); hero.classList.add("has-3d"); }

    // keep an eye on speed after the opening (ignore the first frames, which include shader compiling)
    if (frames > 30) {
      slowAcc += dt; slowN++;
      if (slowN >= 90) { const avg = slowAcc / slowN; slowAcc = 0; slowN = 0; if (avg > 1 / 40) degrade(`${(avg * 1000).toFixed(1)} ms`); }
    }
  }

  const io = new IntersectionObserver((es) => { visible = es[0].isIntersecting; setRunning(); }, { threshold: 0.01 });
  io.observe(hero);
  document.addEventListener("visibilitychange", () => { pageShown = !document.hidden; setRunning(); });
  reduced.addEventListener?.("change", setRunning);
  new ResizeObserver(() => { layout(); if (!running) (useComposer ? composer.render(0) : renderer.render(scene, camera)); }).observe(hero);
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); frozen = true; setRunning(); wrap.remove(); hero.classList.remove("has-3d"); });

  layout();
  // compile everything before the first visible frame, so the opening doesn't stutter
  renderer.compile(scene, camera);
  setRunning();
  log("running on", gpu || "unknown GPU");
  if (DEBUG) { window.__hero3d = { renderer, scene, camera, composer, rig, anim, bloom }; window.__hero3dSeek = (tt) => { t = tt - 1 / 60; last = 0; tick(); }; }
  return { stop() { frozen = true; setRunning(); } };
}

function boot() {
  const hero = document.querySelector(".kp-hero[data-hero3d]");
  if (!hero || hero.dataset.hero3dStarted) return;
  hero.dataset.hero3dStarted = "1";
  const go = () => { try { start(hero); } catch (e) { log("failed, keeping the photo", e); } };
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(go, go); else go();
}
boot();
