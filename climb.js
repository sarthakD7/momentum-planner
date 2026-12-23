// Momentum Planner: "the climb" — focus time shown as distance walked up a mountain trail.
//   Focus page  [data-climb="session"]: each focus session walks from the trailhead to the summit;
//                                       a break rests at the summit (or wherever the session stopped).
//   Dashboard   [data-climb="day"]:     today's focus minutes climb toward the daily focus target (the summit).
// The app calls window.mpClimb.tick(info) four times a second (from its own timer tick). This module finds the
// containers on the page, paints the scene into any that are empty, and moves the light along the trail.
// The scene is drawn here as vector art (original, procedurally generated), and its light follows the time of day.

const SUMMIT_M = 2960;
const W = 1600, H = 1000;
const NS = "http://www.w3.org/2000/svg";

// ---------- trail and waypoints ----------
const TRAIL = "M 500 995 C 540 960, 440 940, 500 905 S 600 880, 560 845 S 640 800, 700 790 C 760 780, 700 700, 742 652 S 830 602, 812 562 S 744 500, 772 452 C 822 420, 902 402, 932 352 S 1000 282, 1040 216";
const WAYPOINTS = [   // [name, "at the …" phrase, a point the trail passes near]
  ["Trailhead", "the trailhead", [500, 995]],
  ["Pine forest", "the pine forest", [560, 845]],
  ["Lower lake", "the lower lake", [700, 790]],
  ["Falls", "the falls", [812, 562]],
  ["West ridge", "the west ridge", [772, 452]],
  ["Summit", "the summit", [1040, 216]],
];

// ---------- palettes by time of day ----------
const PAL = {
  night: { sky: ["#0b1330", "#1d2a5c", "#33406f"], far: ["#27315a", "#1f2a4c"], rock: "#4c4a6e", rockD: "#2b2c4a", snow: "#c9cdef", forest: ["#14261f", "#1b3328", "#0f1f1a"], meadow: "#1d3529", lake: ["#2d3d78", "#16204a"], fg: "#0a1512", glow: "#ffd479", star: 1, orb: ["#f4f1de", 0.9] },
  dawn:  { sky: ["#2c3770", "#c8798a", "#f6c79a"], far: ["#7a6f97", "#5c5885"], rock: "#8a7aa0", rockD: "#4c4470", snow: "#fde6e4", forest: ["#203a30", "#2b4a3a", "#18302a"], meadow: "#3d5a44", lake: ["#d29aa8", "#4a4f86"], fg: "#121f1a", glow: "#ffcf6b", star: 0.25, orb: ["#ffe3b0", 1] },
  day:   { sky: ["#4f86c6", "#8fbbe3", "#d9ecf7"], far: ["#8eaed0", "#7194b8"], rock: "#8f8fa6", rockD: "#5b5d78", snow: "#ffffff", forest: ["#2d5a3d", "#3a6d48", "#244a33"], meadow: "#5d8a52", lake: ["#7fb6dd", "#3f7fb6"], fg: "#1d3a28", glow: "#ffb52e", star: 0, orb: ["#fff7d6", 1] },
  dusk:  { sky: ["#1f2350", "#6a4a7a", "#e59a6a"], far: ["#5e4e78", "#463d66"], rock: "#7a6688", rockD: "#3d3459", snow: "#f6d8d0", forest: ["#1b3029", "#233c31", "#142520"], meadow: "#304a39", lake: ["#b77a7e", "#3a3a6e"], fg: "#0e1915", glow: "#ffcc66", star: 0.45, orb: ["#ffd9a0", 1] },
};
function paletteName(h = new Date().getHours()) { return h >= 20 || h < 5 ? "night" : h < 8 ? "dawn" : h < 17 ? "day" : "dusk"; }

// ---------- helpers ----------
function rng(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const shade = (hex, f) => { const n = parseInt(hex.slice(1), 16); let r = n >> 16, g = n >> 8 & 255, b = n & 255;
  const k = f < 0 ? 0 : 255, a = Math.abs(f); r = Math.round(r + (k - r) * a); g = Math.round(g + (k - g) * a); b = Math.round(b + (k - b) * a);
  return "#" + ((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1); };
const pts = a => a.map(p => p.map(v => v.toFixed(1)).join(",")).join(" ");
// jagged line between points: subdivide and nudge
function jag(points, r, amp, steps = 5) {
  const out = [];
  for (let i = 0; i < points.length - 1; i++) {
    const [x0, y0] = points[i], [x1, y1] = points[i + 1];
    for (let s = 0; s < steps; s++) { const t = s / steps; out.push([x0 + (x1 - x0) * t + (s ? (r() - .5) * amp : 0), y0 + (y1 - y0) * t + (s ? (r() - .5) * amp : 0)]); }
  }
  out.push(points[points.length - 1]); return out;
}
function ridgeLine(r, base, amps, y0) {   // far mountain silhouettes
  const ph = amps.map(() => r() * 6.28), out = [];
  for (let x = 0; x <= W; x += 20) out.push([x, y0 - amps.reduce((s, [a, f], i) => s + a * Math.sin(x * f + ph[i]), 0) - base * Math.abs(Math.sin(x * .0021 + ph[0]))]);
  return [...out, [W, H], [0, H]];
}
function tree(x, y, h, fill) { const w = h * .42; return `<path d="M${x.toFixed(1)} ${(y - h).toFixed(1)}L${(x + w).toFixed(1)} ${y.toFixed(1)}L${(x - w).toFixed(1)} ${y.toFixed(1)}Z" fill="${fill}"/>`; }

// ---------- the painting (memoised per palette) ----------
const cache = new Map();
function sceneSVG(pn) {
  if (cache.has(pn)) return cache.get(pn);
  const P = PAL[pn], r = rng(7);
  let s = `<svg class="clsvg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs>
    <linearGradient id="clSky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${P.sky[0]}"/><stop offset=".55" stop-color="${P.sky[1]}"/><stop offset="1" stop-color="${P.sky[2]}"/></linearGradient>
    <linearGradient id="clLake" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${P.lake[0]}"/><stop offset="1" stop-color="${P.lake[1]}"/></linearGradient>
    <linearGradient id="clHaze" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${P.sky[2]}" stop-opacity="0"/><stop offset="1" stop-color="${P.sky[2]}" stop-opacity=".55"/></linearGradient>
    <radialGradient id="clOrb"><stop offset="0" stop-color="${P.orb[0]}" stop-opacity="${P.orb[1]}"/><stop offset=".25" stop-color="${P.orb[0]}" stop-opacity=".35"/><stop offset="1" stop-color="${P.orb[0]}" stop-opacity="0"/></radialGradient>
    <filter id="clGlow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="clGlowBig" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="14"/></filter>
  </defs>
  <rect width="${W}" height="${H}" fill="url(#clSky)"/>`;
  // stars and sun / moon
  if (P.star) for (let i = 0; i < 140; i++) s += `<circle cx="${(r() * W).toFixed(0)}" cy="${(r() * 420).toFixed(0)}" r="${(r() * 1.6 + .4).toFixed(1)}" fill="#fff" opacity="${(P.star * (r() * .7 + .2)).toFixed(2)}"/>`;
  const orb = pn === "day" ? [1330, 150] : pn === "dawn" ? [1420, 470] : pn === "dusk" ? [240, 440] : [1350, 130];
  s += `<circle cx="${orb[0]}" cy="${orb[1]}" r="140" fill="url(#clOrb)"/><circle cx="${orb[0]}" cy="${orb[1]}" r="${pn === "night" ? 26 : 32}" fill="${P.orb[0]}" opacity="${pn === "night" ? .9 : .95}"/>`;
  // far ranges
  s += `<polygon points="${pts(ridgeLine(r, 60, [[40, .004], [22, .011], [9, .03]], 560))}" fill="${P.far[0]}" opacity=".85"/>`;
  s += `<polygon points="${pts(ridgeLine(r, 40, [[50, .0035], [18, .013], [8, .04]], 640))}" fill="${P.far[1]}"/>`;
  s += `<rect y="380" width="${W}" height="320" fill="url(#clHaze)"/>`;
  // west shoulder (behind the main peak)
  const west = jag([[380, 900], [560, 640], [690, 520], [772, 446], [850, 500], [940, 610], [1000, 900]], r, 26);
  s += `<polygon points="${pts(west)}" fill="${shade(P.rock, -.12)}"/>`;
  s += `<polygon points="${pts(jag([[720, 500], [772, 446], [826, 484], [800, 500], [772, 488], [748, 506]], r, 8, 3))}" fill="${P.snow}" opacity=".9"/>`;
  // main mountain
  const left = jag([[520, 1000], [640, 820], [760, 690], [860, 560], [920, 430], [975, 330], [1040, 212]], r, 30);
  const right = jag([[1040, 212], [1105, 285], [1170, 340], [1250, 430], [1350, 520], [1470, 610], [1600, 660]], r, 30);
  const peak = [...left, ...right.slice(1), [1600, 1000]];
  s += `<polygon points="${pts(peak)}" fill="${P.rock}"/>`;
  // rock strata
  for (let i = 0; i < 18; i++) { const x = 860 + r() * 520, y = 330 + r() * 360, l = 40 + r() * 90; s += `<path d="M${x.toFixed(0)} ${y.toFixed(0)} l${(l * .7).toFixed(0)} ${(l * .5).toFixed(0)}" stroke="${P.rockD}" stroke-width="${(2 + r() * 3).toFixed(1)}" opacity=".45" fill="none" stroke-linecap="round"/>`; }
  // snow cap with a jagged lower edge
  const snowL = left.filter(p => p[1] < 470), snowR = right.filter(p => p[1] < 470);
  const lower = []; for (let x = snowR[snowR.length - 1][0]; x >= snowL[0][0]; x -= 24) lower.push([x, 400 + r() * 90 + Math.abs(x - 1040) * .08]);
  s += `<polygon points="${pts([...snowL, ...snowR.slice(1), ...lower])}" fill="${P.snow}"/>`;
  for (let i = 0; i < 9; i++) { const x = 940 + r() * 300, y = 470 + r() * 120; s += `<polygon points="${pts([[x, y], [x + 18 + r() * 30, y + 40 + r() * 60], [x - 10 - r() * 20, y + 30 + r() * 40]])}" fill="${P.snow}" opacity=".75"/>`; }
  // shadow face (right of the summit ridge)
  const ridge = jag([[1040, 212], [1030, 320], [1068, 430], [1046, 560], [1092, 700], [1070, 1000]], r, 18, 4);
  s += `<polygon points="${pts([...ridge, [1600, 1000], ...right.slice().reverse()])}" fill="${P.rockD}" opacity=".55"/>`;
  // falls
  s += `<path d="M836 520 C 832 560, 842 600, 830 640 S 836 700, 828 740" stroke="${P.snow}" stroke-width="5" fill="none" opacity=".7" stroke-linecap="round"/><path d="M836 520 C 832 560, 842 600, 830 640 S 836 700, 828 740" stroke="#fff" stroke-width="1.6" fill="none" opacity=".8"/>`;
  // meadows on the lower slopes
  s += `<polygon points="${pts(jag([[360, 1000], [430, 900], [560, 820], [700, 760], [860, 740], [1000, 770], [1200, 760], [1400, 740], [1600, 760], [1600, 1000]], r, 24))}" fill="${P.meadow}"/>`;
  // lakes
  s += `<ellipse cx="800" cy="818" rx="128" ry="26" fill="url(#clLake)"/><ellipse cx="800" cy="812" rx="110" ry="6" fill="#fff" opacity=".12"/>`;
  s += `<ellipse cx="1250" cy="800" rx="70" ry="14" fill="url(#clLake)" opacity=".9"/>`;
  // forest: many small trees, sized by depth, avoiding the lakes
  const trees = [];
  for (let i = 0; i < 900; i++) {
    const x = r() * W, y = 690 + Math.pow(r(), .8) * 330;
    if (((x - 800) / 150) ** 2 + ((y - 818) / 40) ** 2 < 1) continue;
    if (((x - 1250) / 90) ** 2 + ((y - 800) / 26) ** 2 < 1) continue;
    if (y < 720 && x < 600) continue;
    trees.push([x, y]);
  }
  for (let i = 0; i < 140; i++) { const x = 640 + r() * 520, y = 560 + r() * 170; trees.push([x, y]); }   // up the mountain
  trees.sort((a, b) => a[1] - b[1]).forEach(([x, y]) => { const h = 10 + (y - 540) * .075 + r() * 6; s += tree(x, y, h, P.forest[(r() * 3) | 0]); });
  // foreground
  s += `<polygon points="${pts(jag([[0, 940], [200, 900], [420, 950], [620, 935], [900, 975], [1200, 940], [1600, 960], [1600, 1000], [0, 1000]], r, 18))}" fill="${P.fg}"/>`;
  for (let i = 0; i < 70; i++) { const x = r() * W, y = 960 + r() * 50; s += tree(x, y, 26 + r() * 30, P.fg); }
  // trail: faint dotted route, the lit part, the walker
  s += `<path class="cltrail" d="${TRAIL}" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="2.6" stroke-dasharray="2 9" stroke-linecap="round"/>
  <path class="cllit" d="${TRAIL}" fill="none" stroke="${P.glow}" stroke-width="5" stroke-linecap="round" filter="url(#clGlow)"/>
  <g class="clwps"></g>
  <g class="clme"><circle r="34" fill="${P.glow}" opacity=".35" filter="url(#clGlowBig)"/><circle class="clpulse" r="12" fill="none" stroke="${P.glow}" stroke-width="2"/><circle r="8.5" fill="#fff7dd"/></g>
  </svg>`;
  cache.set(pn, s); return s;
}

// ---------- building and updating one container ----------
function closestFrac(path, len, [tx, ty]) {
  let best = 0, bd = Infinity;
  for (let i = 0; i <= 200; i++) { const p = path.getPointAtLength(len * i / 200), d = (p.x - tx) ** 2 + (p.y - ty) ** 2; if (d < bd) { bd = d; best = i / 200; } }
  return best;
}
const hudHTML = kind => `<div class="clhud"><div class="clmode"></div><div class="cltime"></div><div class="clsegs"></div><div class="clalt"></div><div class="clstat"></div></div>`;

function build(el, kind, pn) {
  if (ro) ro.observe(el);
  // a fresh box for a kind already painted elsewhere (the app re-rendered the dashboard): move the painting over
  const old = built.get(kind);
  if (old && old !== el && !old.isConnected && old._cl && old.dataset.pal === pn) {
    while (old.firstChild) el.appendChild(old.firstChild);
    el._cl = old._cl; el._cl.fitKey = null; el.dataset.pal = pn; el.classList.add("ready"); built.set(kind, el); fit(el);
    if (lastInfo && lastInfo[kind]) { el._cl.last = {}; update(el, lastInfo[kind]); }
    return;
  }
  built.set(kind, el);
  el.innerHTML = sceneSVG(pn) + hudHTML(kind);
  el.dataset.pal = pn;
  const svg = el.querySelector("svg"), lit = svg.querySelector(".cllit"), len = lit.getTotalLength();
  lit.style.strokeDasharray = `${len} ${len}`; lit.style.strokeDashoffset = String(len);
  const fr = WAYPOINTS.map(w => closestFrac(lit, len, w[2]));
  // waypoint markers and labels (name + altitude)
  const g = svg.querySelector(".clwps");
  const RIGHT = [true, true, true, false, false, true];   // trailhead, forest, lake, falls, ridge, summit
  g.innerHTML = WAYPOINTS.map((w, i) => { const p = lit.getPointAtLength(len * fr[i]), right = RIGHT[i];
    const tx = p.x + (right ? 22 : -22), anchor = right ? "start" : "end";
    return `<g class="clwp" data-i="${i}"><circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="5"/><text x="${tx.toFixed(1)}" y="${(p.y - 6).toFixed(1)}" text-anchor="${anchor}">${w[0].toUpperCase()}</text><text class="m" x="${tx.toFixed(1)}" y="${(p.y + 22).toFixed(1)}" text-anchor="${anchor}">${Math.round(fr[i] * SUMMIT_M / 10) * 10} M</text></g>`; }).join("");
  el._cl = { svg, lit, len, fr, me: svg.querySelector(".clme"), wps: [...g.querySelectorAll(".clwp")],
    mode: el.querySelector(".clmode"), time: el.querySelector(".cltime"), segs: el.querySelector(".clsegs"), alt: el.querySelector(".clalt"), stat: el.querySelector(".clstat"), last: {} };
  el.classList.add("ready");
  fit(el);
}
// Narrow boxes (phones) show the middle of the scene where the trail is; wide ones crop the sky, never the trail.
function fit(el) {
  const c = el._cl; if (!c) return;
  const w = el.clientWidth, h = el.clientHeight; if (!w || !h) return;
  const a = w / h, key = a.toFixed(3); if (c.fitKey === key) return; c.fitKey = key;
  let vb;
  if (a < W / H) { const vw = H * a, x0 = Math.max(0, Math.min(W - vw, 900 - vw / 2)); vb = `${x0.toFixed(1)} 0 ${vw.toFixed(1)} ${H}`; }
  else { const vh = W / a, y0 = Math.max(0, Math.min(H - vh, 130)); vb = `0 ${y0.toFixed(1)} ${W} ${vh.toFixed(1)}`; }
  c.svg.setAttribute("viewBox", vb); c.svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
}
const ro = typeof ResizeObserver === "function" ? new ResizeObserver(es => es.forEach(e => fit(e.target))) : null;

function setText(c, key, node, v) { if (c.last[key] !== v) { c.last[key] = v; node.innerHTML = v; } }

function update(el, d) {
  const c = el._cl, p = Math.max(0, Math.min(1, d.p || 0));
  if (c.last.p !== p) {
    c.last.p = p;
    c.lit.style.strokeDashoffset = String(c.len * (1 - p));
    const pt = c.lit.getPointAtLength(c.len * p); c.me.setAttribute("transform", `translate(${pt.x.toFixed(1)} ${pt.y.toFixed(1)})`);
    c.wps.forEach((w, i) => w.classList.toggle("past", c.fr[i] <= p + 1e-6));
  }
  el.classList.toggle("moving", !!d.moving);
  el.classList.toggle("brk", !!d.brk);
  setText(c, "mode", c.mode, d.mode);
  setText(c, "time", c.time, d.time);
  setText(c, "alt", c.alt, `ALTITUDE&nbsp;&nbsp;${(Math.round(p * SUMMIT_M / 10) * 10).toLocaleString()} M`);
  setText(c, "stat", c.stat, d.stat || statusFor(c, p, d));
  const segs = (d.segs || []).map(s => `<i style="flex:${Math.max(1, s.w)}"><b style="width:${(Math.max(0, Math.min(1, s.fill)) * 100).toFixed(1)}%"></b></i>`).join("");
  setText(c, "segs", c.segs, segs);
}

// "CLIMBING TOWARD THE WEST RIDGE", "RESTING AT THE LOWER LAKE", …
function statusFor(c, p, d) {
  let at = 0; c.fr.forEach((f, i) => { if (f <= p + 1e-6) at = i; });
  const next = WAYPOINTS[Math.min(at + 1, WAYPOINTS.length - 1)][1], here = WAYPOINTS[at][1];
  if (p >= 1) return d.brk ? "RESTING AT THE SUMMIT" : "SUMMIT REACHED";
  if (d.brk) return `RESTING AT ${here.toUpperCase()}`;
  if (d.paused) return `PAUSED BELOW ${next.toUpperCase()}`;
  if (p <= 0) return d.idleText || "AT THE TRAILHEAD";
  if (d.target && !d.moving) { const m = Math.max(1, Math.ceil((c.fr[Math.min(at + 1, c.fr.length - 1)] - p) * d.target)); return `NEXT: ${WAYPOINTS[Math.min(at + 1, WAYPOINTS.length - 1)][0].toUpperCase()} · ${m} MIN`; }
  return `CLIMBING TOWARD ${next.toUpperCase()}`;
}

// ---------- public ----------
const built = new Map();   // kind -> the box that holds its painting
let lastInfo = null;
function tick(info) {
  if (info) lastInfo = info;
  const pn = paletteName();
  document.querySelectorAll("[data-climb]").forEach(el => {
    if (!el.getClientRects().length) return;                    // hidden view: skip
    if (!el._cl || el.dataset.pal !== pn || !el.contains(el._cl.svg)) build(el, el.dataset.climb, pn);
    const d = lastInfo && lastInfo[el.dataset.climb]; if (d) update(el, d);
  });
}
window.mpClimb = { tick, SUMMIT_M };
// paint a box the moment the app puts it on the page (before it is drawn), so redraws never flash an empty box
new MutationObserver(ms => {
  for (const m of ms) for (const n of m.addedNodes) {
    if (n.nodeType !== 1) continue;
    if ((n.matches && n.matches("[data-climb]")) || (n.querySelector && n.querySelector("[data-climb]"))) { tick(null); return; }
  }
}).observe(document.documentElement, { childList: true, subtree: true });

// styles (appended after the app's own, which live in <body>)
const css = document.createElement("style");
css.id = "climb-css";
css.textContent = `
.climb{position:relative;overflow:hidden;border-radius:22px;isolation:isolate;background:#0b1330;color:#fff;contain:paint;container-type:inline-size}
.climb .clsvg{position:absolute;inset:0;width:100%;height:100%;display:block}
.climb .clwp circle{fill:#fff;opacity:.55}
.climb .clwp text{fill:#fff;opacity:.72;font:600 19px var(--f-body,system-ui);letter-spacing:.18em}
.climb .clwp text.m{font-size:16px;opacity:.55;letter-spacing:.14em}
.climb .clwp.past circle{fill:#ffd479;opacity:1}
.climb .clwp.past text{opacity:.9}
.climb .clpulse{opacity:0;transform-box:fill-box;transform-origin:center}
.climb.moving .clpulse{animation:clPulse 2.2s ease-out infinite}
@keyframes clPulse{0%{opacity:.9;transform:scale(.6)}100%{opacity:0;transform:scale(3.2)}}
.climb .cllit{transition:stroke-dashoffset .6s linear}
.climb .clme{transition:transform .6s linear}
.climb::before{content:"";position:absolute;inset:0;z-index:1;pointer-events:none;background:radial-gradient(120% 90% at 0% 0%,rgba(6,10,26,.62) 0%,rgba(6,10,26,.25) 45%,rgba(6,10,26,0) 70%)}
.clhud{position:absolute;z-index:2;left:clamp(14px,4.5cqw,56px);top:clamp(12px,4.5cqw,52px);right:16px;display:flex;flex-direction:column;gap:clamp(5px,1.2cqw,12px);pointer-events:none;text-shadow:0 1px 12px rgba(0,0,0,.35)}
.clmode{font:800 clamp(10px,1.5cqw,15px) var(--f-body,system-ui);letter-spacing:.42em;color:#f4c56b}
.climb.brk .clmode{color:#9fd3c7}
.cltime{font:200 clamp(38px,11cqw,116px)/.95 var(--f-body,system-ui);letter-spacing:.01em;font-variant-numeric:tabular-nums;color:#fff}
.cltime small{font-size:.24em;font-weight:500;letter-spacing:.2em;margin-left:.6em;opacity:.75;vertical-align:.9em}
.clsegs{display:flex;gap:clamp(3px,.6cqw,6px);width:min(420px,48cqw);min-width:150px;margin-top:2px}
.clsegs:empty{display:none}
.clsegs i{height:5px;border-radius:3px;background:rgba(255,255,255,.28);overflow:hidden;display:block}
.clsegs b{display:block;height:100%;background:#f4c56b;border-radius:3px;transition:width .6s linear}
.clalt,.clstat{font:600 clamp(9.5px,1.4cqw,13px) var(--f-mono,ui-monospace,monospace);letter-spacing:.24em;color:rgba(255,255,255,.86)}
.clstat{color:rgba(255,255,255,.7)}
/* Focus page: a wide hero */
.climb-session{width:min(100%,calc(68vh * 16 / 9));aspect-ratio:16/9;min-height:280px;margin:0 auto 4px}
/* Dashboard: the day's climb inside the Focus tile */
.climb-day{width:100%;aspect-ratio:16/9;min-height:190px;border-radius:16px}
.climb-day .cltime{font-size:clamp(34px,12cqw,64px)}
.climb-day .clhud{gap:clamp(4px,1.2cqw,9px)}
.climb-day .clwp text{font-size:26px}.climb-day .clwp text.m{font-size:22px}
/* small boxes: waypoint dots only, the HUD says where you are */
@container (max-width:560px){.climb-day .clwp text{display:none}.climb-day .clwp circle{r:7px}}
@media (max-width:760px){
  .climb-session{aspect-ratio:4/5;max-height:72vh;border-radius:24px}
  .climb-session .clwp text{font-size:30px}.climb-session .clwp text.m{font-size:25px}
  .climb-day{aspect-ratio:4/3.2}
  .climb-session .cltime{font-size:clamp(56px,19cqw,96px)}
}
/* the climb replaces the ring on the Focus page */
.focv:has(.climb.ready) .ring,.focv:has(.climb.ready) #fMode{display:none}
@media (prefers-reduced-motion:reduce){.climb .cllit,.climb .clme,.clsegs b{transition:none}.climb.moving .clpulse{animation:none}}
`;
const place = () => document.body.appendChild(css);
if (document.body) place(); else document.addEventListener("DOMContentLoaded", place);
