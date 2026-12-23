// Momentum Planner: "the climb" — focus time shown as distance walked up a trail to a summit.
//   Focus page  [data-climb="session"]: each focus session walks from the trailhead to the summit;
//                                       a break rests at the summit (or wherever the session stopped).
//   Dashboard   [data-climb="day"]:     today's focus minutes climb toward the daily focus target (the summit).
// Five environments, each with its own weather (switch with the arrows or a sideways swipe; the choice syncs):
//   Alpine · clear, Highlands · snowfall, Western Ghats · monsoon, Red desert · dust wind, Autumn valley · falling leaves.
// The app calls window.mpClimb.tick(info) four times a second (from its own timer tick). This module finds the
// containers on the page, paints the scene into them, and moves the light along the trail.
// All scenery is drawn here as original vector art; its light follows the time of day.

const W = 1600, H = 1000;
const LS = "mp.climb.v1";

// ---------- one trail for every environment (so progress always reads the same) ----------
const TRAIL = "M 500 995 C 540 960, 440 940, 500 905 S 600 880, 560 845 S 640 800, 700 790 C 760 780, 700 700, 742 652 S 830 602, 812 562 S 744 500, 772 452 C 822 420, 902 402, 932 352 S 1000 282, 1040 216";
const WP_AT = [[500, 995], [560, 845], [700, 790], [812, 562], [772, 452], [1040, 216]];   // points the trail passes near
const RIGHT = [true, true, true, false, true, true];                                        // label side per waypoint

// ---------- the five environments ----------
const ENVS = [
  { id: "alpine", name: "Alpine", wx: "Clear", summit: 2960, clear: true,
    names: ["Trailhead", "Pine forest", "Lower lake", "Falls", "West ridge", "Summit"] },
  { id: "snow", name: "Highlands", wx: "Snowfall", summit: 4120, clear: false,
    names: ["Trailhead", "Snowy pines", "Frozen lake", "Ice falls", "Wind ridge", "Summit"],
    day: { sky: ["#7f8fa6", "#b9c4d1", "#e3e9ef"], far: ["#b3bfcd", "#9eadbf"], rock: "#8e96a8", rockD: "#5d6579", snow: "#ffffff", forest: ["#2c4743", "#36544c", "#22393a"], meadow: "#eef3f7", lake: ["#d9e8f2", "#a7c3d8"], fg: "#e4ebf1", fgTree: "#2a403f", glow: "#ffbf3f", orb: ["#ffffff", .45] } },
  { id: "monsoon", name: "Western Ghats", wx: "Monsoon", summit: 1640, clear: false,
    names: ["Trailhead", "Rainforest", "Lotus lake", "Cascades", "Misty ridge", "Peak"],
    day: { sky: ["#56636f", "#84939d", "#b3bec4"], far: ["#6c8782", "#58766f"], rock: "#4f6553", rockD: "#344638", snow: "#eef5f4", forest: ["#1d5636", "#276a42", "#16462d"], meadow: "#3e8748", lake: ["#90b1b4", "#527983"], fg: "#123522", fgTree: "#0f2c1c", glow: "#ffd65e", orb: ["#ffffff", .2] } },
  { id: "desert", name: "Red desert", wx: "Dust wind", summit: 2180, clear: true,
    names: ["Oasis", "Dune sea", "Salt flat", "Red canyon", "Mesa rim", "Summit"],
    day: { sky: ["#3f84c9", "#8fc0e4", "#f4e3c6"], far: ["#d6a47a", "#c48a60"], rock: "#c0623a", rockD: "#853c25", snow: "#f0b986", forest: ["#6f6d3b", "#5f5f35", "#807b48"], meadow: "#e6b575", lake: ["#f6ead5", "#e5d2b2"], fg: "#c98a50", fgTree: "#a96d3b", glow: "#fff3c4", orb: ["#fffbe6", 1] } },
  { id: "autumn", name: "Autumn valley", wx: "Falling leaves", summit: 2350, clear: true,
    names: ["Trailhead", "Maple woods", "Mirror lake", "Falls", "Golden ridge", "Summit"],
    day: { sky: ["#5a8bc3", "#a8c7e1", "#f2e2cc"], far: ["#98a5bf", "#7e8cab"], rock: "#8a8395", rockD: "#595367", snow: "#ffffff", forest: ["#d8602a", "#e7a033", "#b6412a", "#c97a29"], meadow: "#b38a3d", lake: ["#84aed5", "#4a7ead"], fg: "#4a2b1b", fgTree: "#3a2014", glow: "#ffe27a", orb: ["#fff7d6", 1] } },
];

// Alpine keeps its hand-mixed palette for each time of day
const ALPINE = {
  night: { sky: ["#0b1330", "#1d2a5c", "#33406f"], far: ["#27315a", "#1f2a4c"], rock: "#4c4a6e", rockD: "#2b2c4a", snow: "#c9cdef", forest: ["#14261f", "#1b3328", "#0f1f1a"], meadow: "#1d3529", lake: ["#2d3d78", "#16204a"], fg: "#0a1512", glow: "#ffd479", star: 1, orb: ["#f4f1de", 0.9] },
  dawn:  { sky: ["#2c3770", "#c8798a", "#f6c79a"], far: ["#7a6f97", "#5c5885"], rock: "#8a7aa0", rockD: "#4c4470", snow: "#fde6e4", forest: ["#203a30", "#2b4a3a", "#18302a"], meadow: "#3d5a44", lake: ["#d29aa8", "#4a4f86"], fg: "#121f1a", glow: "#ffcf6b", star: 0.25, orb: ["#ffe3b0", 1] },
  day:   { sky: ["#4f86c6", "#8fbbe3", "#d9ecf7"], far: ["#8eaed0", "#7194b8"], rock: "#8f8fa6", rockD: "#5b5d78", snow: "#ffffff", forest: ["#2d5a3d", "#3a6d48", "#244a33"], meadow: "#5d8a52", lake: ["#7fb6dd", "#3f7fb6"], fg: "#1d3a28", glow: "#ffb52e", star: 0, orb: ["#fff7d6", 1] },
  dusk:  { sky: ["#1f2350", "#6a4a7a", "#e59a6a"], far: ["#5e4e78", "#463d66"], rock: "#7a6688", rockD: "#3d3459", snow: "#f6d8d0", forest: ["#1b3029", "#233c31", "#142520"], meadow: "#304a39", lake: ["#b77a7e", "#3a3a6e"], fg: "#0e1915", glow: "#ffcc66", star: 0.45, orb: ["#ffd9a0", 1] },
};
function paletteName(h = new Date().getHours()) { return h >= 20 || h < 5 ? "night" : h < 8 ? "dawn" : h < 17 ? "day" : "dusk"; }

// ---------- colour helpers ----------
const hex2 = h => { const n = parseInt(h.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; };
const rgb2 = a => "#" + ((1 << 24) | (Math.round(a[0]) << 16) | (Math.round(a[1]) << 8) | Math.round(a[2])).toString(16).slice(1);
const mix = (a, b, t) => { const x = hex2(a), y = hex2(b); return rgb2(x.map((v, i) => v + (y[i] - v) * t)); };
const shade = (h, f) => mix(h, f < 0 ? "#000000" : "#ffffff", Math.abs(f));
// the other environments: one daytime palette, tinted for dawn, dusk and night
function palette(env, pn) {
  if (env.id === "alpine") return ALPINE[pn];
  const base = env.day; if (pn === "day") return { ...base, star: 0 };
  const T = { night: ["#0e1430", .62], dawn: ["#a8697a", .2], dusk: ["#4a3460", .32] }[pn], m = c => mix(c, T[0], T[1]);
  const out = {}; for (const [k, v] of Object.entries(base)) out[k] = Array.isArray(v) ? v.map(x => typeof x === "string" ? m(x) : x) : typeof v === "string" ? m(v) : v;
  out.sky = env.clear ? ALPINE[pn].sky : base.sky.map((c, i) => mix(c, ALPINE[pn].sky[i], .6));
  out.glow = base.glow; out.star = env.clear ? ALPINE[pn].star : 0;
  out.orb = pn === "night" ? ["#f4f1de", env.clear ? .9 : .25] : [ALPINE[pn].orb[0], env.clear ? 1 : .3];
  return out;
}

// ---------- drawing helpers ----------
function rng(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const pts = a => a.map(p => p.map(v => v.toFixed(1)).join(",")).join(" ");
function jag(points, r, amp, steps = 5) {
  const out = [];
  for (let i = 0; i < points.length - 1; i++) {
    const [x0, y0] = points[i], [x1, y1] = points[i + 1];
    for (let s = 0; s < steps; s++) { const t = s / steps; out.push([x0 + (x1 - x0) * t + (s ? (r() - .5) * amp : 0), y0 + (y1 - y0) * t + (s ? (r() - .5) * amp : 0)]); }
  }
  out.push(points[points.length - 1]); return out;
}
function ridgeLine(r, base, amps, y0, flat) {
  const ph = amps.map(() => r() * 6.28), out = [];
  for (let x = 0; x <= W; x += 20) { let y = y0 - amps.reduce((s, [a, f], i) => s + a * Math.sin(x * f + ph[i]), 0) - base * Math.abs(Math.sin(x * .0021 + ph[0])); if (flat) y = Math.max(y, y0 - flat) ; out.push([x, y]); }
  return [...out, [W, H], [0, H]];
}
const pine = (x, y, h, f) => { const w = h * .42; return `<path d="M${x.toFixed(1)} ${(y - h).toFixed(1)}L${(x + w).toFixed(1)} ${y.toFixed(1)}L${(x - w).toFixed(1)} ${y.toFixed(1)}Z" fill="${f}"/>`; };
const snowPine = (x, y, h, f, s) => pine(x, y, h, f) + `<path d="M${x.toFixed(1)} ${(y - h).toFixed(1)}L${(x + h * .17).toFixed(1)} ${(y - h * .6).toFixed(1)}L${(x - h * .17).toFixed(1)} ${(y - h * .6).toFixed(1)}Z" fill="${s}"/>`;
const leafTree = (x, y, h, f, trunk) => `<rect x="${(x - h * .05).toFixed(1)}" y="${(y - h * .35).toFixed(1)}" width="${(h * .1).toFixed(1)}" height="${(h * .35).toFixed(1)}" fill="${trunk}"/><circle cx="${x.toFixed(1)}" cy="${(y - h * .58).toFixed(1)}" r="${(h * .34).toFixed(1)}" fill="${f}"/>`;
const blob = (x, y, h, f) => `<ellipse cx="${x.toFixed(1)}" cy="${(y - h * .4).toFixed(1)}" rx="${(h * .42).toFixed(1)}" ry="${(h * .45).toFixed(1)}" fill="${f}"/>`;

function forest(r, P, kind, n = 900, extra = 140) {
  const trees = [];
  for (let i = 0; i < n; i++) {
    const x = r() * W, y = 690 + Math.pow(r(), .8) * 330;
    if (((x - 800) / 150) ** 2 + ((y - 818) / 40) ** 2 < 1) continue;
    if (((x - 1250) / 90) ** 2 + ((y - 800) / 26) ** 2 < 1) continue;
    if (y < 720 && x < 600) continue;
    trees.push([x, y]);
  }
  for (let i = 0; i < extra; i++) trees.push([640 + r() * 520, 560 + r() * 170]);
  let s = "";
  trees.sort((a, b) => a[1] - b[1]).forEach(([x, y]) => {
    const h = 10 + (y - 540) * .075 + r() * 6, f = P.forest[(r() * P.forest.length) | 0];
    s += kind === "snowpine" ? snowPine(x, y, h, f, P.snow) : kind === "leaf" ? leafTree(x, y, h * 1.05, f, P.rockD) : kind === "blob" ? blob(x, y, h * 1.1, f) : pine(x, y, h, f);
  });
  return s;
}

// ---------- the terrain of each environment ----------
function mountain(P, r, o = {}) {
  let s = "";
  const west = jag([[380, 900], [560, 640], [690, 520], [772, 446], [850, 500], [940, 610], [1000, 900]], r, 26);
  s += `<polygon points="${pts(west)}" fill="${shade(P.rock, -.12)}"/>`;
  s += `<polygon points="${pts(jag([[720, 500], [772, 446], [826, 484], [800, 500], [772, 488], [748, 506]], r, 8, 3))}" fill="${P.snow}" opacity=".9"/>`;
  const left = jag([[520, 1000], [640, 820], [760, 690], [860, 560], [920, 430], [975, 330], [1040, 212]], r, 30);
  const right = jag([[1040, 212], [1105, 285], [1170, 340], [1250, 430], [1350, 520], [1470, 610], [1600, 660]], r, 30);
  s += `<polygon points="${pts([...left, ...right.slice(1), [1600, 1000]])}" fill="${P.rock}"/>`;
  for (let i = 0; i < 18; i++) { const x = 860 + r() * 520, y = 330 + r() * 360, l = 40 + r() * 90; s += `<path d="M${x.toFixed(0)} ${y.toFixed(0)} l${(l * .7).toFixed(0)} ${(l * .5).toFixed(0)}" stroke="${P.rockD}" stroke-width="${(2 + r() * 3).toFixed(1)}" opacity=".45" fill="none" stroke-linecap="round"/>`; }
  const line = o.snowLine || 470, snowL = left.filter(p => p[1] < line), snowR = right.filter(p => p[1] < line), lower = [];
  for (let x = snowR[snowR.length - 1][0]; x >= snowL[0][0]; x -= 24) lower.push([x, line - 70 + r() * 90 + Math.abs(x - 1040) * .08]);
  s += `<polygon points="${pts([...snowL, ...snowR.slice(1), ...lower])}" fill="${P.snow}"/>`;
  for (let i = 0; i < (o.patches || 9); i++) { const x = 900 + r() * 380, y = 470 + r() * (o.patchSpread || 120); s += `<polygon points="${pts([[x, y], [x + 18 + r() * 30, y + 40 + r() * 60], [x - 10 - r() * 20, y + 30 + r() * 40]])}" fill="${P.snow}" opacity=".75"/>`; }
  const ridge = jag([[1040, 212], [1030, 320], [1068, 430], [1046, 560], [1092, 700], [1070, 1000]], r, 18, 4);
  s += `<polygon points="${pts([...ridge, [1600, 1000], ...right.slice().reverse()])}" fill="${P.rockD}" opacity=".55"/>`;
  s += falls(P, o.frozen);
  s += `<polygon points="${pts(jag([[360, 1000], [430, 900], [560, 820], [700, 760], [860, 740], [1000, 770], [1200, 760], [1400, 740], [1600, 760], [1600, 1000]], r, 24))}" fill="${P.meadow}"/>`;
  s += lakes(P, o.frozen);
  s += forest(r, P, o.trees || "pine");
  s += foreground(P, r, o.fgKind || "pine");
  return s;
}
const falls = (P, frozen) => `<path d="M836 520 C 832 560, 842 600, 830 640 S 836 700, 828 740" stroke="${P.snow}" stroke-width="${frozen ? 9 : 5}" fill="none" opacity="${frozen ? .9 : .7}" stroke-linecap="round"/><path d="M836 520 C 832 560, 842 600, 830 640 S 836 700, 828 740" stroke="#fff" stroke-width="1.6" fill="none" opacity=".8"/>`;
function lakes(P, frozen) {
  let s = `<ellipse cx="800" cy="818" rx="128" ry="26" fill="url(#clLake-K)"/><ellipse cx="800" cy="812" rx="110" ry="6" fill="#fff" opacity="${frozen ? .45 : .12}"/>`;
  if (frozen) s += `<path d="M720 815 l40 6 l30 -8 l44 10 M790 805 l12 14 l-8 12" stroke="#fff" stroke-width="1.5" opacity=".7" fill="none"/>`;
  return s + `<ellipse cx="1250" cy="800" rx="70" ry="14" fill="url(#clLake-K)" opacity=".9"/>`;
}
function foreground(P, r, kind) {
  let s = `<polygon points="${pts(jag([[0, 940], [200, 900], [420, 950], [620, 935], [900, 975], [1200, 940], [1600, 960], [1600, 1000], [0, 1000]], r, 18))}" fill="${P.fg}"/>`;
  const t = P.fgTree || P.fg;
  for (let i = 0; i < 70; i++) { const x = r() * W, y = 960 + r() * 50, h = 26 + r() * 30; s += kind === "leaf" ? leafTree(x, y, h, t, t) : kind === "blob" ? blob(x, y, h, t) : kind === "snowpine" ? snowPine(x, y, h, t, P.snow) : pine(x, y, h, t); }
  return s;
}
function monsoonHills(P, r) {
  let s = "";
  // the main hill: soft and green, with a rocky crown
  s += `<path d="M 360 1000 C 500 800, 640 690, 760 560 C 840 470, 900 380, 960 300 C 990 262, 1016 236, 1040 214 C 1066 236, 1100 262, 1140 320 C 1200 410, 1290 500, 1400 570 C 1480 620, 1540 640, 1600 650 L 1600 1000 Z" fill="${P.rock}"/>`;
  s += `<path d="M 960 300 C 990 262, 1016 236, 1040 214 C 1066 236, 1100 262, 1140 320 C 1100 340, 1060 330, 1030 345 C 1000 330, 980 330, 960 300 Z" fill="${shade(P.rockD, .1)}"/>`;
  s += `<path d="M 1040 214 C 1066 236, 1100 262, 1140 320 C 1200 410, 1290 500, 1400 570 C 1480 620, 1540 640, 1600 650 L 1600 1000 L 1080 1000 C 1100 800, 1050 600, 1060 420 C 1062 330, 1050 260, 1040 214 Z" fill="${P.rockD}" opacity=".5"/>`;
  // tea terraces on the lower slopes
  for (let i = 0; i < 14; i++) { const y = 640 + i * 22, x0 = 560 + i * 6; s += `<path d="M ${x0} ${y} q 220 -26 460 0" stroke="${shade(P.meadow, .18)}" stroke-width="5" fill="none" opacity=".55" stroke-linecap="round"/>`; }
  // cascades
  [[836, 520, 740], [930, 420, 600], [1150, 380, 560], [1240, 470, 640]].forEach(([x, y0, y1]) => { s += `<path d="M${x} ${y0} C ${x - 6} ${y0 + 60}, ${x + 6} ${(y0 + y1) / 2}, ${x - 4} ${y1}" stroke="${P.snow}" stroke-width="5" opacity=".75" fill="none" stroke-linecap="round"/>`; });
  s += `<polygon points="${pts(jag([[360, 1000], [430, 900], [560, 820], [700, 760], [860, 740], [1000, 770], [1200, 760], [1400, 740], [1600, 760], [1600, 1000]], r, 24))}" fill="${P.meadow}"/>`;
  s += lakes(P, false);
  s += forest(r, P, "blob", 1000, 220);
  // low cloud drifting through the valley
  s += `<g filter="url(#clSoft-K)" opacity=".55"><ellipse cx="600" cy="560" rx="380" ry="34" fill="#fff"/><ellipse cx="1250" cy="430" rx="320" ry="28" fill="#fff"/><ellipse cx="980" cy="700" rx="420" ry="30" fill="#fff" opacity=".7"/></g>`;
  s += foreground(P, r, "blob");
  return s;
}
function desert(P, r) {
  let s = "";
  // distant mesas
  s += `<polygon points="${pts(ridgeLine(r, 30, [[30, .003], [12, .012]], 640, 70))}" fill="${P.far[1]}"/>`;
  // the butte, with its spire as the summit, and its rock bands
  const butte = jag([[380, 1000], [520, 860], [640, 760], [700, 600], [760, 470], [860, 420], [940, 300], [1000, 262], [1028, 236], [1040, 210], [1054, 238], [1100, 262], [1180, 282], [1240, 420], [1300, 560], [1420, 640], [1600, 700], [1600, 1000]], r, 14, 3);
  s += `<clipPath id="clButte-K"><polygon points="${pts(butte)}"/></clipPath><polygon points="${pts(butte)}" fill="${P.rock}"/>`;
  s += `<g clip-path="url(#clButte-K)">`;
  for (let y = 300; y < 900; y += 34 + r() * 20) s += `<rect x="0" y="${y.toFixed(0)}" width="${W}" height="${(6 + r() * 10).toFixed(0)}" fill="${P.rockD}" opacity="${(.25 + r() * .25).toFixed(2)}"/><rect x="0" y="${(y + 14).toFixed(0)}" width="${W}" height="3" fill="${P.snow}" opacity=".25"/>`;
  s += `<polygon points="1040,210 1600,640 1600,1000 1080,1000 1060,600" fill="${P.rockD}" opacity=".45"/></g>`;
  // sand: salt flat, dunes with lit and shaded faces, scrub
  s += `<path d="M 360 1000 C 480 840, 620 780, 800 770 C 980 760, 1200 740, 1600 760 L 1600 1000 Z" fill="${P.meadow}"/>`;
  s += `<ellipse cx="800" cy="818" rx="150" ry="28" fill="url(#clLake-K)"/>`;
  for (let i = 0; i < 160; i++) { const x = r() * W, y = 760 + r() * 200; if (((x - 800) / 160) ** 2 + ((y - 818) / 34) ** 2 < 1) continue; s += blob(x, y, 6 + r() * 8, P.forest[(r() * 3) | 0]); }
  [[0, 930, 520, 880], [420, 960, 900, 900], [880, 950, 1400, 890], [1250, 940, 1600, 900]].forEach(([x0, y0, x1, y1]) => {
    const cx = (x0 + x1) / 2;
    s += `<path d="M ${x0} 1000 L ${x0} ${y0} Q ${cx} ${y1 - 60}, ${x1} ${y0} L ${x1} 1000 Z" fill="${P.fg}"/><path d="M ${cx} ${y1 - 30} Q ${cx + (x1 - x0) * .25} ${y0 - 10}, ${x1} ${y0} L ${x1} 1000 L ${cx + 40} 1000 Z" fill="${P.fgTree}" opacity=".55"/>`;
  });
  return s;
}

// ---------- the painting (memoised per environment and time of day) ----------
const cache = new Map();
function sceneSVG(env, pn) {
  const key = env.id + "-" + pn; if (cache.has(key)) return cache.get(key);
  const P = palette(env, pn), r = rng(7 + env.id.length);
  let s = `<svg class="clsvg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs>
    <linearGradient id="clSky-K" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${P.sky[0]}"/><stop offset=".55" stop-color="${P.sky[1]}"/><stop offset="1" stop-color="${P.sky[2]}"/></linearGradient>
    <linearGradient id="clLake-K" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${P.lake[0]}"/><stop offset="1" stop-color="${P.lake[1]}"/></linearGradient>
    <linearGradient id="clHaze-K" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${P.sky[2]}" stop-opacity="0"/><stop offset="1" stop-color="${P.sky[2]}" stop-opacity=".55"/></linearGradient>
    <radialGradient id="clOrb-K"><stop offset="0" stop-color="${P.orb[0]}" stop-opacity="${P.orb[1]}"/><stop offset=".25" stop-color="${P.orb[0]}" stop-opacity="${(P.orb[1] * .35).toFixed(2)}"/><stop offset="1" stop-color="${P.orb[0]}" stop-opacity="0"/></radialGradient>
    <filter id="clGlow-K" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="clGlowBig-K" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="14"/></filter>
    <filter id="clSoft-K" x="-20%" y="-200%" width="140%" height="500%"><feGaussianBlur stdDeviation="22"/></filter>
  </defs>
  <rect width="${W}" height="${H}" fill="url(#clSky-K)"/>`;
  if (P.star) for (let i = 0; i < 140; i++) s += `<circle cx="${(r() * W).toFixed(0)}" cy="${(r() * 420).toFixed(0)}" r="${(r() * 1.6 + .4).toFixed(1)}" fill="#fff" opacity="${(P.star * (r() * .7 + .2)).toFixed(2)}"/>`;
  const orb = pn === "day" ? [1330, 150] : pn === "dawn" ? [1420, 470] : pn === "dusk" ? [1480, 430] : [1350, 130];
  s += `<circle cx="${orb[0]}" cy="${orb[1]}" r="140" fill="url(#clOrb-K)"/><circle cx="${orb[0]}" cy="${orb[1]}" r="${pn === "night" ? 26 : 32}" fill="${P.orb[0]}" opacity="${(Math.min(.95, P.orb[1] + .1)).toFixed(2)}"/>`;
  if (!env.clear) s += `<g filter="url(#clSoft-K)" opacity=".5"><ellipse cx="300" cy="150" rx="420" ry="60" fill="${shade(P.sky[1], .2)}"/><ellipse cx="1100" cy="90" rx="520" ry="70" fill="${shade(P.sky[1], .15)}"/><ellipse cx="800" cy="260" rx="600" ry="50" fill="${shade(P.sky[2], .1)}"/></g>`;
  if (env.id !== "desert") {
    s += `<polygon points="${pts(ridgeLine(r, 60, [[40, .004], [22, .011], [9, .03]], 560))}" fill="${P.far[0]}" opacity=".85"/>`;
    s += `<polygon points="${pts(ridgeLine(r, 40, [[50, .0035], [18, .013], [8, .04]], 640))}" fill="${P.far[1]}"/>`;
  }
  s += `<rect y="380" width="${W}" height="320" fill="url(#clHaze-K)"/>`;
  s += env.id === "snow" ? mountain(P, r, { snowLine: 640, patches: 22, patchSpread: 220, trees: "snowpine", fgKind: "snowpine", frozen: true })
     : env.id === "autumn" ? mountain(P, r, { trees: "leaf", fgKind: "leaf" })
     : env.id === "monsoon" ? monsoonHills(P, r)
     : env.id === "desert" ? desert(P, r)
     : mountain(P, r);
  s += `<path class="cltrail" d="${TRAIL}" fill="none" stroke="#fff" stroke-opacity=".38" stroke-width="2.6" stroke-dasharray="2 9" stroke-linecap="round"/>
  <path class="cllit" d="${TRAIL}" fill="none" stroke="${P.glow}" stroke-width="5" stroke-linecap="round" filter="url(#clGlow-K)"/>
  <g class="clwps"></g>
  <g class="clme"><circle r="34" fill="${P.glow}" opacity=".35" filter="url(#clGlowBig-K)"/><circle class="clpulse" r="12" fill="none" stroke="${P.glow}" stroke-width="2"/><circle r="8.5" fill="#fff7dd"/></g>
  </svg>`;
  s = s.replace(/-K\b/g, "-" + key);   // ids unique per scene, so two scenes on one page never borrow each other's gradients
  cache.set(key, s); return s;
}

// weather: an animated layer over the scene (CSS only, cheap)
function weatherHTML(env) {
  if (env.id === "autumn") return `<div class="clwx wx-leaves">${Array.from({ length: 12 }, (_, i) => `<i style="left:${(i * 8.3 + 3) % 100}%;animation-delay:${(-i * 1.37).toFixed(2)}s,${(-i * .9).toFixed(2)}s;animation-duration:${(9 + (i % 4) * 2.2).toFixed(1)}s,${(2.6 + (i % 3)).toFixed(1)}s;--c:${["#e86f2c", "#f2b134", "#c8432b", "#d98a2b"][i % 4]}"></i>`).join("")}</div>`;
  return `<div class="clwx wx-${env.id}"></div>`;
}

// ---------- the chosen environment (synced) ----------
let envIdx = (() => { try { const v = JSON.parse(localStorage.getItem(LS) || "{}"); const i = ENVS.findIndex(e => e.id === v.env); return i < 0 ? 0 : i; } catch { return 0; } })();
let db = null;
const env = () => ENVS[envIdx];
function setEnv(i, from) {
  i = (i + ENVS.length) % ENVS.length; if (i === envIdx) return;
  envIdx = i;
  try { localStorage.setItem(LS, JSON.stringify({ env: ENVS[i].id })); } catch {}
  if (from !== "sync" && db) db.doc("ui/climb").set({ env: ENVS[i].id, at: Date.now() }).catch(() => {});
  document.querySelectorAll("[data-climb]").forEach(el => {
    if (!el._cl) return;
    el.classList.add("swapping");
    setTimeout(() => { if (el.isConnected && el.getClientRects().length) { build(el, el.dataset.climb, paletteName(), true); } requestAnimationFrame(() => requestAnimationFrame(() => el.classList.remove("swapping"))); }, 230);
  });
}
(async () => {
  try {
    db = window.claude && (await window.claude.use("db")); if (!db) return;
    db.doc("ui/climb").onSnapshot(s => { if (!s.exists) return; const i = ENVS.findIndex(e => e.id === (s.data() || {}).env); if (i >= 0 && i !== envIdx) setEnv(i, "sync"); }, () => {});
  } catch {}
})();

// ---------- building and updating one container ----------
function closestFrac(path, len, [tx, ty]) {
  let best = 0, bd = Infinity;
  for (let i = 0; i <= 200; i++) { const p = path.getPointAtLength(len * i / 200), d = (p.x - tx) ** 2 + (p.y - ty) ** 2; if (d < bd) { bd = d; best = i / 200; } }
  return best;
}
const navHTML = () => `<div class="clnav"><button type="button" class="clprev" aria-label="Previous scenery">‹</button><span class="clname"></span><span class="cldots">${ENVS.map((_, i) => `<i data-i="${i}"></i>`).join("")}</span><button type="button" class="clnext" aria-label="Next scenery">›</button></div>`;
const hudHTML = () => `<div class="clhud"><div class="clmode"></div><div class="cltime"></div><div class="clsegs"></div><div class="clalt"></div><div class="clstat"></div></div>`;

function build(el, kind, pn, force) {
  if (ro) ro.observe(el);
  wire(el);
  const E = env(), sig = E.id + "-" + pn;
  // a fresh box for a kind already painted elsewhere (the app re-rendered the dashboard): move the painting over
  const old = built.get(kind);
  if (!force && old && old !== el && !old.isConnected && old._cl && old.dataset.sig === sig) {
    while (old.firstChild) el.appendChild(old.firstChild);
    el._cl = old._cl; el._cl.fitKey = null; el.dataset.sig = sig; el.classList.add("ready"); built.set(kind, el); fit(el);
    if (lastInfo && lastInfo[kind]) { el._cl.last = {}; update(el, lastInfo[kind]); }
    return;
  }
  built.set(kind, el);
  el.innerHTML = sceneSVG(E, pn) + weatherHTML(E) + hudHTML() + navHTML();
  el.dataset.sig = sig; el.dataset.env = E.id;
  const svg = el.querySelector("svg"), lit = svg.querySelector(".cllit"), len = lit.getTotalLength();
  lit.style.strokeDasharray = `${len} ${len}`; lit.style.strokeDashoffset = String(len);
  const fr = WP_AT.map(w => closestFrac(lit, len, w));
  const g = svg.querySelector(".clwps");
  g.innerHTML = E.names.map((n, i) => { const p = lit.getPointAtLength(len * fr[i]), right = RIGHT[i];
    const tx = p.x + (right ? 22 : -22), anchor = right ? "start" : "end";
    return `<g class="clwp" data-i="${i}"><circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="5"/><text x="${tx.toFixed(1)}" y="${(p.y - 6).toFixed(1)}" text-anchor="${anchor}">${n.toUpperCase()}</text><text class="m" x="${tx.toFixed(1)}" y="${(p.y + 22).toFixed(1)}" text-anchor="${anchor}">${(Math.round(fr[i] * E.summit / 10) * 10).toLocaleString()} M</text></g>`; }).join("");
  el._cl = { svg, lit, len, fr, env: E, me: svg.querySelector(".clme"), wps: [...g.querySelectorAll(".clwp")],
    mode: el.querySelector(".clmode"), time: el.querySelector(".cltime"), segs: el.querySelector(".clsegs"), alt: el.querySelector(".clalt"), stat: el.querySelector(".clstat"), last: {} };
  el.querySelector(".clname").textContent = `${E.name} · ${E.wx}`;
  el.querySelectorAll(".cldots i").forEach((d, i) => d.classList.toggle("on", i === envIdx));
  el.classList.add("ready");
  fit(el);
  // place the walker and the light at once (no slide in from the corner), then let later moves glide
  el.classList.add("noanim");
  if (lastInfo && lastInfo[kind]) update(el, lastInfo[kind]);
  el.getBoundingClientRect();
  requestAnimationFrame(() => requestAnimationFrame(() => el.classList.remove("noanim")));
}

// arrows, dots and a sideways swipe change the scenery (wired once per box)
function wire(el) {
  if (el._wired) return; el._wired = true;
  el.addEventListener("click", e => {
    const b = e.target.closest(".clprev,.clnext,.cldots i"); if (!b) return;
    e.preventDefault(); e.stopPropagation();
    if (b.matches(".clprev")) setEnv(envIdx - 1); else if (b.matches(".clnext")) setEnv(envIdx + 1); else setEnv(+b.dataset.i);
  });
  let sx = null, sy = 0, st = 0;
  el.addEventListener("pointerdown", e => { if (e.pointerType === "mouse" || e.target.closest(".clnav")) return; sx = e.clientX; sy = e.clientY; st = Date.now(); });
  el.addEventListener("pointerup", e => {
    if (sx == null) return; const dx = e.clientX - sx, dy = e.clientY - sy; sx = null;
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.6 && Date.now() - st < 800) setEnv(envIdx + (dx < 0 ? 1 : -1));
  });
  el.addEventListener("pointercancel", () => { sx = null; });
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
  setText(c, "alt", c.alt, `ALTITUDE&nbsp;&nbsp;${(Math.round(p * c.env.summit / 10) * 10).toLocaleString()} M`);
  setText(c, "stat", c.stat, d.stat || statusFor(c, p, d));
  const segs = (d.segs || []).map(s => `<i style="flex:${Math.max(1, s.w)}"><b style="width:${(Math.max(0, Math.min(1, s.fill)) * 100).toFixed(1)}%"></b></i>`).join("");
  setText(c, "segs", c.segs, segs);
}

// "CLIMBING TOWARD THE WEST RIDGE", "RESTING AT THE LOWER LAKE", …
function statusFor(c, p, d) {
  const N = c.env.names, the = n => ("the " + n).toUpperCase();
  let at = 0; c.fr.forEach((f, i) => { if (f <= p + 1e-6) at = i; });
  const nx = Math.min(at + 1, N.length - 1);
  if (p >= 1) return d.brk ? `RESTING AT ${the(N[N.length - 1])}` : `${N[N.length - 1].toUpperCase()} REACHED`;
  if (d.brk) return `RESTING AT ${the(N[at])}`;
  if (d.paused) return `PAUSED BELOW ${the(N[nx])}`;
  if (p <= 0) return d.idleText || `AT ${the(N[0])}`;
  if (d.target && !d.moving) { const m = Math.max(1, Math.ceil((c.fr[nx] - p) * d.target)); return `NEXT: ${N[nx].toUpperCase()} · ${m} MIN`; }
  return `CLIMBING TOWARD ${the(N[nx])}`;
}

// ---------- public ----------
const built = new Map();   // kind -> the box that holds its painting
let lastInfo = null;
function tick(info) {
  if (info) lastInfo = info;
  const pn = paletteName(), sig = env().id + "-" + pn;
  document.querySelectorAll("[data-climb]").forEach(el => {
    if (!el.getClientRects().length || el.classList.contains("swapping")) return;
    if (!el._cl || el.dataset.sig !== sig || !el.contains(el._cl.svg)) build(el, el.dataset.climb, pn);
    const d = lastInfo && lastInfo[el.dataset.climb]; if (d) update(el, d);
  });
}
window.mpClimb = { tick, setEnv: i => setEnv(i), envs: ENVS.map(e => e.id) };
// paint a box the moment the app puts it on the page (before it is drawn), so redraws never flash an empty box
new MutationObserver(ms => {
  for (const m of ms) for (const n of m.addedNodes) {
    if (n.nodeType !== 1) continue;
    if ((n.matches && n.matches("[data-climb]")) || (n.querySelector && n.querySelector("[data-climb]"))) { tick(null); return; }
  }
}).observe(document.documentElement, { childList: true, subtree: true });

// ---------- styles (appended after the app's own, which live in <body>) ----------
const css = document.createElement("style");
css.id = "climb-css";
css.textContent = `
.climb{position:relative;overflow:hidden;border-radius:22px;isolation:isolate;background:#0b1330;color:#fff;contain:paint;container-type:inline-size;touch-action:pan-y}
.climb .clsvg{position:absolute;inset:0;width:100%;height:100%;display:block;transition:opacity .25s ease}
.climb.swapping .clsvg,.climb.swapping .clwx{opacity:0}
.climb .clwp circle{fill:#fff;opacity:.55}
.climb .clwp text{fill:#fff;opacity:.75;font:600 19px var(--f-body,system-ui);letter-spacing:.18em;paint-order:stroke;stroke:rgba(0,0,0,.25);stroke-width:3px}
.climb .clwp text.m{font-size:16px;opacity:.6;letter-spacing:.14em}
.climb .clwp.past circle{fill:#ffd479;opacity:1}
.climb .clwp.past text{opacity:.92}
.climb .clpulse{opacity:0;transform-box:fill-box;transform-origin:center}
.climb.moving .clpulse{animation:clPulse 2.2s ease-out infinite}
@keyframes clPulse{0%{opacity:.9;transform:scale(.6)}100%{opacity:0;transform:scale(3.2)}}
.climb .cllit{transition:stroke-dashoffset .6s linear}
.climb .clme{transition:transform .6s linear}
.climb.noanim .cllit,.climb.noanim .clme,.climb.noanim .clsegs b{transition:none}
.climb::before{content:"";position:absolute;inset:0;z-index:2;pointer-events:none;background:radial-gradient(120% 90% at 0% 0%,rgba(6,10,26,.62) 0%,rgba(6,10,26,.25) 45%,rgba(6,10,26,0) 70%)}
.clhud{position:absolute;z-index:3;left:clamp(14px,4.5cqw,56px);top:clamp(12px,4.5cqw,52px);right:16px;display:flex;flex-direction:column;gap:clamp(5px,1.2cqw,12px);pointer-events:none;text-shadow:0 1px 12px rgba(0,0,0,.35)}
.clmode{font:800 clamp(10px,1.5cqw,15px) var(--f-body,system-ui);letter-spacing:.42em;color:#f4c56b}
.climb.brk .clmode{color:#9fd3c7}
.cltime{font:200 clamp(38px,11cqw,116px)/.95 var(--f-body,system-ui);letter-spacing:.01em;font-variant-numeric:tabular-nums;color:#fff}
.cltime small{font-size:.24em;font-weight:500;letter-spacing:.2em;margin-left:.6em;opacity:.75;vertical-align:.9em}
.clsegs{display:flex;gap:clamp(3px,.6cqw,6px);width:min(420px,48cqw);min-width:150px;margin-top:2px}
.clsegs:empty{display:none}
.clsegs i{height:5px;border-radius:3px;background:rgba(255,255,255,.3);overflow:hidden;display:block}
.clsegs b{display:block;height:100%;background:#f4c56b;border-radius:3px;transition:width .6s linear}
.clalt,.clstat{font:600 clamp(9.5px,1.4cqw,13px) var(--f-mono,ui-monospace,monospace);letter-spacing:.24em;color:rgba(255,255,255,.88)}
.clstat{color:rgba(255,255,255,.74)}
/* scenery switcher */
.clnav{position:absolute;z-index:4;right:clamp(10px,2.4cqw,22px);bottom:clamp(10px,2.4cqw,20px);display:flex;align-items:center;gap:8px;padding:4px;border-radius:999px;background:rgba(8,12,24,.38);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);border:1px solid rgba(255,255,255,.14)}
.clnav button{width:32px;height:32px;border-radius:50%;border:0;background:rgba(255,255,255,.12);color:#fff;font:400 22px/1 system-ui;display:grid;place-items:center;cursor:pointer;padding:0 0 3px}
.clnav button:hover{background:rgba(255,255,255,.24)}
.clname{font:700 11px var(--f-body,system-ui);letter-spacing:.16em;text-transform:uppercase;color:rgba(255,255,255,.9);white-space:nowrap;padding:0 2px}
.cldots{display:flex;gap:5px}.cldots i{width:6px;height:6px;border-radius:50%;background:rgba(255,255,255,.35);cursor:pointer}.cldots i.on{background:#f4c56b}
@container (max-width:520px){.clname{display:none}.clnav button{width:28px;height:28px;font-size:19px}}
/* weather */
.clwx{position:absolute;inset:0;z-index:1;pointer-events:none;transition:opacity .25s ease}
.wx-snow{background-image:radial-gradient(2.5px 2.5px at 20px 30px,#fff 60%,transparent 61%),radial-gradient(2px 2px at 90px 120px,#fff 60%,transparent 61%),radial-gradient(3px 3px at 150px 60px,#fff 60%,transparent 61%),radial-gradient(1.6px 1.6px at 60px 170px,#fff 60%,transparent 61%),radial-gradient(2px 2px at 180px 190px,#fff 60%,transparent 61%);background-size:200px 200px;animation:wxSnow 9s linear infinite;opacity:.85}
.wx-snow::after{content:"";position:absolute;inset:0;background-image:radial-gradient(3.5px 3.5px at 40px 80px,#fff 60%,transparent 61%),radial-gradient(4px 4px at 210px 30px,#fff 60%,transparent 61%),radial-gradient(3px 3px at 130px 200px,#fff 60%,transparent 61%);background-size:280px 280px;animation:wxSnow2 6s linear infinite;opacity:.9}
@keyframes wxSnow{to{background-position:40px 200px,40px 200px,40px 200px,40px 200px,40px 200px}}
@keyframes wxSnow2{to{background-position:-60px 280px,-60px 280px,-60px 280px}}
.wx-monsoon{background-image:repeating-linear-gradient(103deg,rgba(220,235,240,.42) 0 1.2px,transparent 1.2px 15px),repeating-linear-gradient(100deg,rgba(220,235,240,.25) 0 1px,transparent 1px 23px);background-size:300px 300px,240px 240px;animation:wxRain .55s linear infinite;mix-blend-mode:screen}
.wx-monsoon::after{content:"";position:absolute;inset:0;background:linear-gradient(rgba(70,90,100,.18),rgba(70,90,100,.08))}
@keyframes wxRain{to{background-position:-70px 300px,-50px 240px}}
.wx-desert{background-image:repeating-linear-gradient(178deg,rgba(255,226,180,0) 0 38px,rgba(255,226,180,.22) 39px 40px,rgba(255,226,180,0) 41px 90px),linear-gradient(90deg,rgba(255,210,150,.0),rgba(255,210,150,.12),rgba(255,210,150,0));background-size:900px 120px,100% 100%;animation:wxDust 3.2s linear infinite}
@keyframes wxDust{to{background-position:900px 6px,0 0}}
.wx-leaves i{position:absolute;top:-6%;width:12px;height:8px;border-radius:0 80% 0 80%;background:var(--c);opacity:.9;animation-name:wxFall,wxSway;animation-timing-function:linear,ease-in-out;animation-iteration-count:infinite,infinite;animation-direction:normal,alternate}
@keyframes wxFall{to{top:106%}}
@keyframes wxSway{from{transform:translateX(-26px) rotate(-40deg)}to{transform:translateX(30px) rotate(160deg)}}
/* Focus page: a wide hero */
.climb-session{width:min(100%,calc(68vh * 16 / 9));aspect-ratio:16/9;min-height:280px;margin:0 auto 4px}
/* Dashboard: the day's climb inside the Focus tile */
.climb-day{width:100%;aspect-ratio:16/9;min-height:190px;border-radius:16px}
.climb-day .cltime{font-size:clamp(34px,12cqw,64px)}
.climb-day .clhud{gap:clamp(4px,1.2cqw,9px)}
.climb-day .clwp text{font-size:26px}.climb-day .clwp text.m{font-size:22px}
@container (max-width:560px){.climb-day .clwp text{display:none}.climb-day .clwp circle{r:7px}.climb-day .wx-snow,.climb-day .wx-monsoon{background-size:120px 120px,100px 100px}}
@media (max-width:760px){
  .climb-session{aspect-ratio:4/5;max-height:72vh;border-radius:24px}
  .climb-session .clwp text{font-size:30px}.climb-session .clwp text.m{font-size:25px}
  .climb-day{aspect-ratio:4/3.2}
  .climb-session .cltime{font-size:clamp(56px,19cqw,96px)}
}
/* the climb replaces the ring on the Focus page */
.focv:has(.climb.ready) .ring,.focv:has(.climb.ready) #fMode{display:none}
@media (prefers-reduced-motion:reduce){.climb .cllit,.climb .clme,.clsegs b{transition:none}.climb.moving .clpulse,.clwx,.clwx::after,.wx-leaves i{animation:none!important}.wx-leaves{display:none}}
`;
const place = () => document.body.appendChild(css);
if (document.body) place(); else document.addEventListener("DOMContentLoaded", place);
