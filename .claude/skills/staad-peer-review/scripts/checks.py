"""
Automated peer-review checks on a parsed STAAD model.

Every check returns Finding dicts:
    id, code, severity (Critical | Major | Minor | Observation), category,
    title, location, detail, recommendation, reference, autofix (bool), data
Codes of practice referenced are Indian Standards by default (IS 456, IS 800,
IS 875, IS 1893, IS 13920); the agent adds judgement-based findings on top.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from staad import (classify_load_type, compress_list, lateral_direction,
                   material_type_from_E)

SEV_ORDER = {"Critical": 0, "Major": 1, "Minor": 2, "Observation": 3}
TOL_DUP = 0.001       # m – coincident joints
TOL_ON_LINE = 0.005   # m – joint lying on a member


class F:
    def __init__(self):
        self.items = []
        self.count = defaultdict(int)

    def add(self, code, severity, category, title, detail, recommendation,
            location="", reference="", autofix=False, data=None):
        self.count[code] += 1
        self.items.append({
            "id": f"{code}-{self.count[code]}",
            "code": code, "severity": severity, "category": category,
            "title": title, "location": location, "detail": detail,
            "recommendation": recommendation, "reference": reference,
            "autofix": autofix, "data": data or {}, "source": "STAAD model (automated check)",
        })


def short(ids, n=40):
    s = compress_list(ids)
    return s if len(s) <= 200 else s[:200] + " ..."


# --------------------------------------------------------------------------- #
def run_all(M, code_family="IS"):
    f = F()
    for w in M.warnings:
        if "more than once" in w:
            continue
        f.add("X01", "Observation", "Parser", "Syntax not fully interpreted by review tool", w,
              "Verify this part of the model manually in STAAD.Pro.")
    check_units(M, f)
    check_geometry(M, f)
    check_properties(M, f)
    check_supports(M, f)
    check_releases(M, f)
    check_loads(M, f, code_family)
    check_analysis_design(M, f)
    check_rc_detailing(M, f)
    f.items.sort(key=lambda x: (SEV_ORDER[x["severity"]], x["code"], x["id"]))
    return f.items


# --------------------------------------------------------------------------- #
def check_units(M, f):
    if not M.units_seen:
        f.add("U01", "Minor", "General", "No UNIT command",
              "The file has no UNIT command, so STAAD uses default units (kip/inch for American installations). "
              "All coordinates, properties and loads may be interpreted in unintended units.",
              "Add an explicit UNIT command (e.g. UNIT METER KN) before the geometry and before each block of loads.")


def check_geometry(M, f):
    J = M.joints
    if not J or not M.members and not M.elements:
        f.add("G00", "Critical", "Geometry", "No geometry found",
              "No joints or members were read from the file.", "Check that the file is a valid STAAD input file.")
        return
    # G01 coincident joints
    buckets = defaultdict(list)
    for j, p in J.items():
        key = tuple(round(v / TOL_DUP) for v in p)
        buckets[key].append(j)
    merges = {}
    for key, js in buckets.items():
        if len(js) > 1:
            keep = min(js)
            for o in js:
                if o != keep:
                    merges[o] = keep
    if merges:
        pairs = ", ".join(f"{o}->{k}" for o, k in list(merges.items())[:30])
        f.add("G01", "Critical", "Geometry", "Coincident (duplicate) joints",
              f"{len(merges)} joint(s) occupy the same location as another joint (tolerance {TOL_DUP*1000:.0f} mm). "
              f"Members framing into duplicate joints are NOT connected to each other, which creates "
              f"unintended hinges/discontinuities or instability. Duplicates (duplicate->kept): {pairs}",
              "Merge the duplicate joints and renumber member incidences, supports and joint loads to the kept joint.",
              location="Joints " + short(merges.keys()), reference="Model integrity", autofix=True,
              data={"merges": {str(k): v for k, v in merges.items()}})

    # G02 zero length, G03 duplicate members
    zero, seen, dups, missing = [], {}, {}, []
    for m, (a, b) in M.members.items():
        if a not in J or b not in J:
            missing.append(m)
            continue
        ka, kb = merges.get(a, a), merges.get(b, b)
        if ka == kb:
            zero.append(m)
            continue
        key = tuple(sorted((ka, kb)))
        if key in seen:
            dups[m] = seen[key]
        else:
            seen[key] = m
    if missing:
        f.add("G06", "Critical", "Geometry", "Members connected to undefined joints",
              f"Members {short(missing)} reference joint numbers that are not defined.",
              "Define the missing joints or correct the member incidences.",
              location="Members " + short(missing))
    if zero:
        f.add("G02", "Critical", "Geometry", "Zero-length members",
              f"{len(zero)} member(s) start and end at the same location. STAAD cannot form a stiffness "
              f"matrix for these and they cause instability/singularity errors.",
              "Delete the zero-length members (and their property/load references).",
              location="Members " + short(zero), autofix=True, data={"members": zero})
    if dups:
        f.add("G03", "Major", "Geometry", "Duplicate (overlapping) members",
              f"{len(dups)} member(s) connect the same two joints as another member, doubling stiffness and "
              f"self-weight. Pairs (duplicate->original): " + ", ".join(f"{d}->{o}" for d, o in list(dups.items())[:30]),
              "Delete the duplicate members unless they are intentional (e.g. a deliberate parallel member).",
              location="Members " + short(dups.keys()), autofix=True, data={"members": sorted(dups)})

    conn = M.connectivity()
    # G04 orphan joints
    orphan = [j for j in J if j not in conn and j not in merges]
    if orphan:
        f.add("G04", "Minor", "Geometry", "Orphan (unconnected) joints",
              f"{len(orphan)} joint(s) are not connected to any member or plate. Supported orphans make the "
              f"stiffness matrix singular; unsupported ones are model clutter.",
              "Delete the orphan joints (and any supports/loads on them).",
              location="Joints " + short(orphan), autofix=True, data={"joints": orphan})

    # G05 disconnected sub-structures
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for m, (a, b) in M.members.items():
        union(merges.get(a, a), merges.get(b, b))
    for e, nodes in M.elements.items():
        for n in nodes[1:]:
            union(merges.get(nodes[0], nodes[0]), merges.get(n, n))
    comps = defaultdict(set)
    for j in conn:
        if j in merges:
            continue
        comps[find(j)].add(j)
    if len(comps) > 1:
        unsupported = [c for c in comps.values() if not (c & set(M.supports))]
        if unsupported:
            sizes = sorted((len(c) for c in unsupported), reverse=True)
            ex = sorted(unsupported, key=len)[0]
            f.add("G05", "Critical", "Stability", "Disconnected part of structure without supports",
                  f"The model contains {len(comps)} separate pieces; {len(unsupported)} have no support "
                  f"(sizes in joints: {sizes[:10]}). These pieces are free bodies and the analysis will "
                  f"report instability. Example joints: {short(ex)}",
                  "Connect the piece to the main structure (check for missing members, duplicate joints or "
                  "members passing through joints without being split) or support it.",
                  location="Joints " + short(ex))
        else:
            f.add("G05", "Observation", "Geometry", "Structure consists of several independent parts",
                  f"{len(comps)} independently supported parts were found.",
                  "Confirm this is intentional (e.g. separate blocks with expansion joints).")

    # G07 joints lying on a member span without being connected
    if len(M.members) * len(J) <= 6e7:
        jl = [(j, p) for j, p in J.items() if j not in merges]
        hits = defaultdict(list)
        for m, (a, b) in M.members.items():
            if a not in J or b not in J:
                continue
            pa, pb = J[a], J[b]
            d = [pb[i] - pa[i] for i in range(3)]
            L2 = sum(x * x for x in d)
            if L2 < 1e-9:
                continue
            lo = [min(pa[i], pb[i]) - TOL_ON_LINE for i in range(3)]
            hi = [max(pa[i], pb[i]) + TOL_ON_LINE for i in range(3)]
            for j, p in jl:
                if j in (a, b) or merges.get(j) in (a, b):
                    continue
                if not (lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1] and lo[2] <= p[2] <= hi[2]):
                    continue
                t = sum((p[i] - pa[i]) * d[i] for i in range(3)) / L2
                if t <= 1e-4 or t >= 1 - 1e-4:
                    continue
                q = [pa[i] + t * d[i] for i in range(3)]
                if math.dist(p, q) < TOL_ON_LINE and j in conn:
                    hits[m].append((t, j))
        # members whose every split segment duplicates an existing member are overlaps, not missing splits
        overlap = []
        for m in list(hits):
            a, b = M.members[m]
            chain = [merges.get(a, a)] + [j for _, j in sorted(hits[m])] + [merges.get(b, b)]
            segs = [tuple(sorted(p)) for p in zip(chain, chain[1:])]
            others = {k for k, mm in seen.items() if mm != m}
            if all(s in others for s in segs):
                overlap.append(m)
                del hits[m]
        if overlap:
            f.add("G09", "Critical", "Geometry", "Members overlapping other members",
                  f"{len(overlap)} member(s) run along existing members over their full length (e.g. a column drawn "
                  f"again from base to roof over the storey columns). Stiffness and self-weight are double counted "
                  f"and the overlapping member is not connected at intermediate floors.",
                  "Delete the overlapping members.", location="Members " + short(overlap), autofix=True,
                  data={"members": overlap})
        if hits:
            desc ="; ".join(f"member {m}: joints {' '.join(str(j) for _, j in sorted(v))}" for m, v in list(hits.items())[:20])
            f.add("G07", "Critical", "Geometry", "Members pass through joints without being connected",
                  f"{len(hits)} member(s) pass through intermediate joints that other members frame into, but are "
                  f"not split at those joints. Load and stiffness are not transferred there (e.g. beams "
                  f"not actually supported by the column/beam they cross). {desc}",
                  "Split each member at the intermediate joints (STAAD: Geometry > Intersect Selected Members / "
                  "Break Beams at Selected Nodes).",
                  location="Members " + short(hits.keys()), autofix=True,
                  data={"splits": {str(m): [j for _, j in sorted(v)] for m, v in hits.items()}})

    # G08 very short members
    short_m = [m for m in M.members if (M.length(m) or 1) < 0.05 and m not in zero]
    if short_m:
        f.add("G08", "Minor", "Geometry", "Very short members (< 50 mm)",
              f"{len(short_m)} member(s) are shorter than 50 mm; they usually come from snapping/drafting "
              f"errors and can cause ill-conditioning.",
              "Check whether these are intentional rigid links; otherwise merge the end joints.",
              location="Members " + short(short_m))


def check_properties(M, f):
    no_prop = [m for m in M.members if m not in M.member_prop]
    if no_prop:
        f.add("P01", "Critical", "Properties", "Members without section property",
              f"{len(no_prop)} member(s) have no MEMBER PROPERTY. STAAD stops with an error or treats them "
              f"as having no stiffness.",
              "Assign the sections shown on the GA drawings / design report.",
              location="Members " + short(no_prop))
    no_mat = [m for m in M.members if m not in M.member_mat and m not in M.member_E]
    if no_mat:
        f.add("P02", "Critical", "Properties", "Members without material / elastic modulus",
              f"{len(no_mat)} member(s) have no MATERIAL or E assigned under CONSTANTS.",
              "Assign the material (e.g. MATERIAL CONCRETE / MATERIAL STEEL) consistent with the design report.",
              location="Members " + short(no_mat))
    for kind, label in (("property", "MEMBER PROPERTY"), ("constants", "CONSTANTS"), ("release", "MEMBER RELEASE"),
                        ("truss", "MEMBER TRUSS"), ("member_load", "MEMBER LOAD")):
        bad = M.bad_refs.get(kind)
        if bad:
            f.add("P03", "Minor", "Properties", f"{label} refers to undefined members",
                  f"{label} lists member numbers that do not exist: {short(bad)}. These assignments have no "
                  f"effect, which often means the intended members did not receive them.",
                  "Correct the member numbers.", location="Members " + short(bad))
    bad_pris = [m for m, p in M.member_prop.items() if p.get("kind") == "PRIS" and not p.get("YD") and not p.get("AX")]
    if bad_pris:
        f.add("P04", "Major", "Properties", "Prismatic section without depth",
              "PRISMATIC properties without YD (or AX) were found.", "Specify YD and ZD.",
              location="Members " + short(bad_pris))
    # Material E sanity
    for name, mat in M.materials.items():
        E = mat.get("E")
        if E and mat.get("type") == "CONCRETE" and not (1.5e7 <= E <= 4.0e7):
            f.add("P05", "Major", "Properties", f"Unusual elastic modulus for concrete material {name}",
                  f"E = {E/1e6:.2f} x 10^6 kN/m2. IS 456 cl. 6.2.3.1 gives Ec = 5000 sqrt(fck) "
                  f"(e.g. 22.4 GPa for M20, 25 GPa for M25, 27.4 GPa for M30).",
                  "Use Ec = 5000 sqrt(fck) N/mm2 for the specified grade.", reference="IS 456:2000 cl. 6.2.3.1")
        if E and mat.get("type") == "STEEL" and not (1.9e8 <= E <= 2.15e8):
            f.add("P05", "Major", "Properties", f"Unusual elastic modulus for steel material {name}",
                  f"E = {E/1e6:.1f} x 10^6 kN/m2; IS 800 uses E = 2.0 x 10^5 N/mm2.",
                  "Use E = 2.0e8 kN/m2.", reference="IS 800:2007 cl. 2.2.4.1")


def check_supports(M, f):
    if not M.supports:
        f.add("S01", "Critical", "Supports", "No supports defined",
              "The model has no SUPPORTS; it is a mechanism and cannot be analysed.",
              "Add supports at foundation level as per the foundation design / GA drawings.")
        return
    bad = M.bad_refs.get("support")
    if bad:
        f.add("S02", "Minor", "Supports", "Supports at undefined joints",
              f"Supports are assigned to joints that do not exist: {short(bad)}.", "Correct the joint numbers.",
              location="Joints " + short(bad))
    v = M.vidx()
    conn = M.connectivity()
    used = [j for j in M.joints if j in conn]
    if not used:
        return
    base = min(M.joints[j][v] for j in used)
    base_j = [j for j in used if abs(M.joints[j][v] - base) < 0.01]
    unsup = [j for j in base_j if j not in M.supports]
    if unsup and len(unsup) < len(base_j):
        f.add("S03", "Major", "Supports", "Joints at foundation level without support",
              f"{len(unsup)} joint(s) at the lowest level (elev. {base:.3f} m) carry members but have no support, "
              f"while other joints at this level are supported. Columns may be 'hanging'.",
              "Add the missing supports (same type as the other foundation joints) or confirm the intent.",
              location="Joints " + short(unsup), autofix=True,
              data={"joints": unsup, "spec": _common_support(M, base_j)})
    above = [j for j in M.supports if j in M.joints and M.joints[j][v] - base > 0.5]
    if above:
        f.add("S04", "Observation", "Supports", "Supports above foundation level",
              f"{len(above)} support(s) are more than 0.5 m above the lowest level "
              f"(e.g. stepped footings, retaining wall, or modelling error).",
              "Confirm against the foundation layout / GA drawings.", location="Joints " + short(above))
    types = defaultdict(list)
    for j, s in M.supports.items():
        types[s.split()[0] if s else "?"].append(j)
    if set(types) == {"PINNED"} and not M.elements:
        cols = [m for m in M.members if M.orientation(m) == "column"]
        incl = [m for m in M.members if M.orientation(m) == "inclined"]
        if cols and not incl:
            f.add("S05", "Major", "Stability", "All supports pinned with no bracing",
                  "All supports are PINNED and no inclined (bracing) members exist. Lateral stability then relies "
                  "entirely on beam-column moment connections; check sway and that releases do not create a mechanism.",
                  "Confirm the support fixity with the foundation design; use FIXED for isolated footings designed for moment.")


def _common_support(M, joints):
    specs = defaultdict(int)
    for j in joints:
        if j in M.supports:
            specs[M.supports[j]] += 1
    return max(specs, key=specs.get) if specs else "FIXED"


def check_releases(M, f):
    conn = M.connectivity()
    tors = [m for m, r in M.releases.items() if "MX" in r["START"] and "MX" in r["END"]]
    if tors:
        f.add("R01", "Critical", "Stability", "Torsion released at both ends",
              "MX is released at both ends of these members: the member is free to spin about its own axis "
              "(torsional instability).", "Release MX at one end only.", location="Members " + short(tors))
    # joints where every framing member is moment-released about the same axis
    unstable = []
    for j, items in conn.items():
        if j in M.supports and "FIXED" in M.supports[j] and "BUT" not in M.supports[j]:
            continue
        mems = [m for k, m in items if k == "M"]
        if len(mems) < 1 or any(k == "E" for k, _ in items):
            continue
        for dof in ("MZ", "MY"):
            all_rel = True
            for m in mems:
                a, b = M.members[m]
                end = "START" if a == j else "END"
                rel = M.releases.get(m, {"START": set(), "END": set()})[end]
                if m in M.truss:
                    continue
                if dof not in rel:
                    all_rel = False
                    break
            if all_rel and not all(m in M.truss for m in mems):
                unstable.append(j)
                break
    if unstable:
        f.add("R02", "Major", "Stability", "Joints where all members are moment-released",
              f"At {len(unstable)} joint(s) every connected member is released for the same moment, leaving the "
              f"joint rotation without stiffness. STAAD reports these as instabilities and may 'fix' them "
              f"silently, hiding a real mechanism.",
              "Keep at least one member continuous through each joint (or check the intended hinge layout).",
              location="Joints " + short(unstable))


# --------------------------------------------------------------------------- #
IS_COMBOS = [
    # (label, {cat: factor}, lateral_factor, lateral_sign_both, needs LL)
    ("1.5(DL+LL)", {"DL": 1.5, "LL": 1.5}, None),
    ("1.2(DL+LL{s}{L})", {"DL": 1.2, "LL": 1.2}, 1.2),
    ("1.5(DL{s}{L})", {"DL": 1.5}, 1.5),
    ("0.9DL{s}1.5{L}", {"DL": 0.9}, 1.5),
]


def categorize_cases(M):
    cats = {}
    for n, lc in M.loads.items():
        if lc["repeat"]:
            continue
        cats[n] = classify_load_type(lc)
    return cats


def required_is_combos(M, cats):
    """List of required ultimate combinations (IS 875 Pt5 / IS 456 Table 18 / IS 1893 / IS 800 Table 4)."""
    dl = [n for n, c in cats.items() if c == "DL"]
    ll = [n for n, c in cats.items() if c == "LL"]
    lat = defaultdict(list)  # (cat, dir) -> [(case, sign)]
    for n, c in cats.items():
        if c in ("EQ", "WL"):
            d, s = lateral_direction(M.loads[n], M.vertical)
            lat[(c, d)].append((n, s))
    req = []
    if not dl:
        return req, dl, ll, lat
    base = {"DL": dl, "LL": ll}
    req.append({"label": "1.5(DL+LL)" if ll else "1.5DL", "factors": {**{n: 1.5 for n in dl}, **{n: 1.5 for n in ll}}})
    for (c, d), cases in sorted(lat.items(), key=lambda x: (x[0][0], str(x[0][1]))):
        name = f"{c}{d or ''}"
        for sign in (+1, -1):
            # choose a case whose own sign matches, otherwise reverse the +ve case
            case = next((n for n, s in cases if s == sign), None)
            fs = 1
            if case is None:
                case = cases[0][0]
                fs = sign * cases[0][1]
            sg = "+" if sign > 0 else "-"
            if ll:
                req.append({"label": f"1.2(DL+LL{sg}{name})",
                            "factors": {**{n: 1.2 for n in dl}, **{n: 1.2 for n in ll}, case: 1.2 * fs}})
            req.append({"label": f"1.5(DL{sg}{name})", "factors": {**{n: 1.5 for n in dl}, case: 1.5 * fs}})
            req.append({"label": f"0.9DL{sg}1.5{name}", "factors": {**{n: 0.9 for n in dl}, case: 1.5 * fs}})
    return req, dl, ll, lat


def _comb_factors(M):
    out = {}
    for n, c in M.combs.items():
        if c["kind"] == "COMB":
            out[n] = dict(c["factors"])
    for n, lc in M.loads.items():
        if lc["repeat"]:
            out[n] = dict(lc["repeat"])
    return out


def _expand_nested(factors, allf, depth=0):
    """Expand combinations that reference other combinations."""
    res = defaultdict(float)
    for k, v in factors.items():
        if k in allf and depth < 5:
            for kk, vv in _expand_nested(allf[k], allf, depth + 1).items():
                res[kk] += v * vv
        else:
            res[k] += v
    return dict(res)


def combo_present(req, combos, relevant):
    for n, fac in combos.items():
        fac = {k: v for k, v in fac.items() if k in relevant and abs(v) > 1e-9}
        if set(fac) != set(req):
            continue
        if all(abs(fac[k] - req[k]) <= 0.051 for k in req):
            return n
    return None


def check_loads(M, f, code_family):
    if not M.loads:
        f.add("L01", "Critical", "Loads", "No load cases", "No primary load cases were found.",
              "Define dead, live and lateral load cases.")
        return
    dup = M.bad_refs.get("duplicate_load")
    if dup:
        f.add("L10", "Critical", "Loads", "Load case numbers used more than once",
              f"Load case number(s) {short(dup)} are defined twice; STAAD rejects or overwrites them.",
              "Renumber the duplicate load cases and update combinations.")
    cats = categorize_cases(M)
    vax = M.vertical
    # self-weight
    sw_cases = [(n, it) for n, lc in M.loads.items() for it in lc["items"] if it[0] == "SW"]
    dl_cases = [n for n, c in cats.items() if c == "DL"]
    if not sw_cases:
        f.add("L02", "Critical", "Loads", "Self-weight not applied",
              "No load case contains SELFWEIGHT, so the weight of the modelled members is ignored "
              "(unless included manually in member loads — verify against the design report load calculation).",
              f"Add 'SELFWEIGHT {vax} -1' to the dead load case.",
              reference="IS 875 (Part 1)", autofix=bool(dl_cases), data={"case": dl_cases[0] if dl_cases else None})
    for n, it in sw_cases:
        if it[1] == vax and it[2] > 0:
            f.add("L03", "Critical", "Loads", f"Self-weight acting upwards in load case {n}",
                  f"SELFWEIGHT {it[1]} {it[2]:g} acts in +{vax} (upwards) for a {vax}-up model.",
                  f"Use SELFWEIGHT {vax} -1.", location=f"Load {n}", autofix=True, data={"case": n, "cmd": it[3]})
        if len([1 for m, i in sw_cases if m == n]) > 1:
            pass
    sw_count = defaultdict(int)
    for n, _ in sw_cases:
        sw_count[n] += 1
    for n, k in sw_count.items():
        if k > 1:
            f.add("L03", "Major", "Loads", f"Self-weight applied {k} times in load case {n}",
                  "SELFWEIGHT appears more than once in the same case, doubling member weight.",
                  "Keep a single SELFWEIGHT command.", location=f"Load {n}")
    if len(sw_count) > 1:
        f.add("L03", "Minor", "Loads", "Self-weight in more than one primary load case",
              f"SELFWEIGHT appears in load cases {sorted(sw_count)}. If these cases are combined together the "
              f"self-weight is double counted.",
              "Check that the combinations never add two cases that both contain self-weight.")
    # gravity loads with upward sign in DL/LL cases
    up = []
    for n, lc in M.loads.items():
        if cats.get(n) not in ("DL", "LL"):
            continue
        for it in lc["items"]:
            if it[0] == "ML" and it[3] in ("G" + vax, vax) and it[4].get("w") and it[4]["w"][0] > 0 and it[3] == "G" + vax:
                up.append((n, "member load", it[1]))
            if it[0] == "FL" and it[2] is not None and it[2] > 0:
                up.append((n, "floor load", []))
            if it[0] == "JL" and it[4].get("F" + vax, 0) > 0:
                up.append((n, "joint load", it[1]))
    if up:
        det = "; ".join(f"load {n}: {k}" + (f" on {short(ids)}" if ids else "") for n, k, ids in up[:15])
        f.add("L11", "Major", "Loads", "Upward (positive) gravity loads in dead/live cases",
              f"Loads acting in +{vax} were found in gravity load cases: {det}. Gravity loads in global "
              f"axes should be negative for a {vax}-up model.",
              "Correct the sign unless the load is genuinely uplift.", location="Load cases")
    empty = [n for n, lc in M.loads.items() if not lc["items"] and not lc["repeat"]]
    if empty:
        f.add("L13", "Minor", "Loads", "Empty load cases", f"Load cases {short(empty)} contain no loads.",
              "Remove them or add the intended loads.")
    if not any(c == "LL" for c in cats.values()):
        f.add("L04", "Major", "Loads", "No live (imposed) load case identified",
              "No load case was recognised as live/imposed load (by LOADTYPE or title).",
              "Add imposed loads per IS 875 (Part 2) for the occupancy stated in the design report, or label the case LOADTYPE Live.",
              reference="IS 875 (Part 2):1987")
    lat_dirs = defaultdict(set)
    for n, c in cats.items():
        if c in ("EQ", "WL"):
            d, s = lateral_direction(M.loads[n], vax)
            lat_dirs[c].add(d)
    if not lat_dirs:
        f.add("L05", "Major", "Loads", "No lateral (seismic / wind) load case",
              "No earthquake or wind load case was identified. IS 1893 requires seismic design in all zones "
              "and IS 875 (Part 3) wind load must be considered.",
              "Add seismic (IS 1893 Part 1) and/or wind (IS 875 Part 3) cases in both principal directions.",
              reference="IS 1893 (Part 1):2016 cl. 6.3; IS 875 (Part 3):2015")
    lat_axes = [d for d in "XYZ" if d != vax]
    for c, dirs in lat_dirs.items():
        missing = [d for d in lat_axes if d not in dirs]
        if missing and None not in dirs:
            f.add("L06", "Major", "Loads", f"{'Seismic' if c == 'EQ' else 'Wind'} load in one direction only",
                  f"{c} load cases exist for direction(s) {sorted(d for d in dirs if d)} but not {missing}.",
                  f"Add {c} load cases along {', '.join(missing)}.",
                  reference="IS 1893 (Part 1):2016 cl. 6.3.2" if c == "EQ" else "IS 875 (Part 3):2015")
    if "EQ" in lat_dirs and not any("1893" in t.upper() or "SEISMIC" in t.upper() or "IS1893" in t.upper() for _, t in M.define_blocks):
        has_eq_items = any(it[0] == "EQ" for lc in M.loads.values() for it in lc["items"])
        if has_eq_items:
            f.add("L14", "Critical", "Loads", "Seismic load cases without seismic definition",
                  "1893 LOAD is used but no DEFINE 1893 LOAD (zone, RF, I, soil, seismic weights) block was found.",
                  "Add DEFINE 1893 LOAD with the parameters from the design report.", reference="IS 1893 (Part 1):2016")
    # combinations
    allf = _comb_factors(M)
    for n, fac in allf.items():
        bad = [k for k in fac if k not in M.loads and k not in M.combs]
        if bad:
            f.add("L08", "Critical", "Loads", f"Combination {n} refers to undefined load cases",
                  f"Load combination {n} uses case(s) {bad} which are not defined.", "Correct the combination.",
                  location=f"Load {n}")
    if code_family == "IS":
        req, dl, ll, lat = required_is_combos(M, cats)
        if not allf and req:
            f.add("L07", "Critical", "Loads", "No load combinations",
                  "There are no load combinations, so design is done for unfactored primary loads only.",
                  "Add the ultimate limit state combinations of IS 875 (Part 5) / IS 456 Table 18 / IS 1893 cl. 6.3.",
                  reference="IS 456:2000 Table 18; IS 875 (Part 5):1987; IS 1893 (Part 1):2016 cl. 6.3.1.2; IS 800:2007 Table 4",
                  autofix=True, data={"missing": req})
        elif req:
            relevant = set(cats)
            expanded = {n: _expand_nested(fac, allf) for n, fac in allf.items()}
            missing = [r for r in req if combo_present(r["factors"], expanded, relevant) is None]
            if missing:
                f.add("L07", "Major", "Loads", "Required ultimate load combinations missing",
                      f"{len(missing)} of {len(req)} required combinations were not found: "
                      + ", ".join(r["label"] for r in missing),
                      "Add the missing combinations (load factors per IS 875 Pt 5 / IS 456 Table 18 / IS 1893 cl. 6.3.1.2).",
                      reference="IS 456:2000 Table 18; IS 875 (Part 5):1987 cl. 8; IS 1893 (Part 1):2016 cl. 6.3.1.2; IS 800:2007 Table 4",
                      autofix=True, data={"missing": missing})
        if lat.get(("EQ", "X")) and lat.get(("EQ", "Z" if vax == "Y" else "Y")):
            f.add("L15", "Observation", "Loads", "Orthogonal seismic effects (100% + 30%)",
                  "IS 1893 (Part 1):2016 cl. 6.3.4 requires 100% + 30% orthogonal combination for buildings with "
                  "plan irregularities or where lateral load resisting elements are not oriented along orthogonal axes.",
                  "Confirm whether the building is plan-irregular (Table 5) and add ±EQx ±0.3EQz combinations if so.",
                  reference="IS 1893 (Part 1):2016 cl. 6.3.4")
    # PDELTA with algebraic combinations
    if any(k == "PDELTA" or k == "NONLINEAR" for _, _, k in M.analysis) and any(c["kind"] == "COMB" for c in M.combs.values()):
        f.add("A03", "Major", "Analysis", "LOAD COMB used with P-Delta / non-linear analysis",
              "Results of non-linear (P-Delta) analyses cannot be superposed; LOAD COMB adds the results of the "
              "primary cases algebraically and so ignores the P-Delta effect of the combined load.",
              "Use REPEAT LOAD cases for the combinations instead of LOAD COMB.", autofix=True,
              data={"combs": [n for n, c in M.combs.items() if c["kind"] == "COMB"]})


def check_analysis_design(M, f):
    if not M.analysis:
        f.add("A01", "Critical", "Analysis", "No analysis command",
              "PERFORM ANALYSIS (or PDELTA ANALYSIS) was not found; no results will be produced.",
              "Add PERFORM ANALYSIS after the load definitions.", autofix=True)
    if M.finish is None:
        f.add("A04", "Minor", "Analysis", "FINISH command missing", "The file does not end with FINISH.",
              "Add FINISH at the end of the file.", autofix=True)
    types = defaultdict(list)
    for m in M.members:
        types[M.member_material_type(m)].append(m)
    steel = types.get("STEEL", [])
    conc = types.get("CONCRETE", [])
    has_steel_design = any(s == "steel" for _, _, s in M.design_cmds)
    has_conc_design = any(s.startswith("concrete") for _, _, s in M.design_cmds)
    if steel and not has_steel_design:
        f.add("A02", "Major", "Design", "Steel members not code-checked",
              f"{len(steel)} steel member(s) exist but there is no CHECK CODE / SELECT command.",
              "Add steel design parameters (CODE IS800 LSD, FYLD, LY/LZ/KY/KZ, UNL) and CHECK CODE.",
              reference="IS 800:2007", location="Members " + short(steel))
    if conc and not has_conc_design:
        f.add("A02", "Major", "Design", "Concrete members not designed in STAAD",
              f"{len(conc)} concrete member(s) exist but there is no START CONCRETE DESIGN block.",
              "Confirm that RC design was done elsewhere (e.g. RCDC) and that the design report gives it; "
              "otherwise add a concrete design block (CODE INDIAN, FC, FYMAIN, FYSEC, CLEAR, DESIGN BEAM/COLUMN).",
              reference="IS 456:2000", location="Members " + short(conc))
    ptxt = " ".join(t.upper() for _, t, _ in M.params)
    if has_steel_design and "FYLD" not in ptxt:
        f.add("A06", "Minor", "Design", "Steel yield strength not specified",
              "FYLD is not given; STAAD uses its default yield stress.",
              "Specify FYLD for the steel grade stated in the design report (e.g. E250 = 250000 kN/m2).",
              reference="IS 2062; IS 800:2007")
    if has_conc_design and ("FC" not in ptxt.split() or "FYMAIN" not in ptxt):
        f.add("A06", "Major", "Design", "Concrete / rebar grade not specified for concrete design",
              "FC and/or FYMAIN are not given in the concrete design block; STAAD defaults are used, which may not "
              "match the grades in the design report.",
              "Specify FC (fck) and FYMAIN/FYSEC (fy) as per the design report.", reference="IS 456:2000")
    # LOAD LIST before design
    first_design = min([i for i, _, _ in M.design_cmds], default=None)
    if first_design is not None and M.combs:
        ll_before = [i for i, ids, a in M.load_lists if i < first_design]
        if not ll_before:
            f.add("A07", "Minor", "Design", "No LOAD LIST before design",
                  "Design is carried out for all load cases including unfactored primary cases.",
                  "Add a LOAD LIST of the ultimate combinations before the design commands.", autofix=True)
    for _, t, s in M.design_cmds:
        pass
    codes = " ".join(M.codes).upper()
    if codes and not any(k in codes for k in ("IS", "INDIA")):
        f.add("A05", "Observation", "Design", "Design code is not an Indian Standard",
              f"Design code(s) used: {', '.join(sorted(M.codes))}.",
              "Confirm the design code with the design basis report.")


def check_rc_detailing(M, f):
    """IS 456 / IS 13920 proportioning checks for prismatic concrete members."""
    seismic = any(classify_load_type(lc) == "EQ" for lc in M.loads.values())
    conn = M.connectivity()
    small_b, ratio_b, small_c, ratio_c, deep, sl_c, wide = [], [], [], [], [], [], []
    for m, p in M.member_prop.items():
        if m not in M.members or p.get("kind") != "PRIS" or not p.get("YD"):
            continue
        if M.member_material_type(m) != "CONCRETE":
            continue
        D = p["YD"]
        b = p.get("ZD") or D
        o = M.orientation(m)
        L = M.length(m) or 0
        if o == "beam":
            if b < 0.2 - 1e-6:
                small_b.append(m)
            if b / D < 0.3 - 1e-6:
                ratio_b.append(m)
            if b > D * 1.001:
                wide.append(m)
            d = max(D - 0.05, 0.05)
            a, bb = M.members[m]
            ends_free = [j for j in (a, bb) if len(conn[j]) == 1 and j not in M.supports]
            limit = 7 if ends_free else 26
            if L / d > limit:
                deep.append((m, L, D, limit))
        elif o == "column":
            if min(b, D) < 0.3 - 1e-6:
                small_c.append(m)
            if min(b, D) / max(b, D) < 0.4 - 1e-6:
                ratio_c.append(m)
            if L / min(b, D) > 12:
                sl_c.append(m)
    sev = "Major" if seismic else "Minor"
    if small_b:
        f.add("D01", sev, "RC proportioning", "Beam width less than 200 mm",
              f"{len(small_b)} RC beam(s) are narrower than 200 mm.",
              "Increase beam width to at least 200 mm.", location="Members " + short(small_b),
              reference="IS 13920:2016 cl. 6.1.2")
    if ratio_b:
        f.add("D02", sev, "RC proportioning", "Beam width/depth ratio below 0.3",
              f"{len(ratio_b)} RC beam(s) have b/D < 0.3.", "Revise beam proportions.",
              location="Members " + short(ratio_b), reference="IS 13920:2016 cl. 6.1.1")
    if small_c:
        f.add("D03", sev, "RC proportioning", "Column minimum dimension less than 300 mm",
              f"{len(small_c)} RC column(s) have a least dimension below 300 mm.",
              "Increase column size to at least 300 mm (IS 13920) for seismic frames.",
              location="Members " + short(small_c), reference="IS 13920:2016 cl. 7.1.1")
    if ratio_c:
        f.add("D04", "Minor", "RC proportioning", "Column aspect ratio below 0.4",
              f"{len(ratio_c)} column(s) have b/D < 0.4 (behave like walls).", "Review column proportions.",
              location="Members " + short(ratio_c), reference="IS 13920:2016 cl. 7.1.2")
    if deep:
        det = ", ".join(f"{m} (L={L:.2f} m, D={D*1000:.0f} mm, L/d>{lim})" for m, L, D, lim in deep[:15])
        f.add("D05", "Minor", "RC proportioning", "Beam span/effective depth exceeds IS 456 basic ratio",
              f"{len(deep)} beam member(s) exceed the basic span/effective-depth ratio (26 continuous / 7 cantilever, "
              f"before modification factors): {det}. Member length is used as span, so beams split at "
              f"intermediate nodes may be under-estimated.",
              "Verify deflection (modification factors for tension steel) or increase depth.",
              location="Members " + short([d[0] for d in deep]), reference="IS 456:2000 cl. 23.2.1")
    if sl_c:
        f.add("D06", "Observation", "RC proportioning", "Slender columns (Lex/D > 12)",
              f"{len(sl_c)} column(s) have unsupported length / least dimension > 12, i.e. they are slender columns "
              f"and need additional moments.",
              "Confirm effective length factors (ELY/ELZ) in design and that additional moments per IS 456 cl. 39.7 are included.",
              location="Members " + short(sl_c), reference="IS 456:2000 cl. 25.1.2, 39.7")
    if wide:
        f.add("D07", "Minor", "RC proportioning", "Beams modelled wider than deep",
              f"{len(wide)} beam(s) have ZD > YD. This is usually an orientation error (YD is depth).",
              "Check YD/ZD against the beam schedule (YD = depth, ZD = width).", location="Members " + short(wide))


# --------------------------------------------------------------------------- #
def parse_output_file(path, limit=60):
    """Scan a STAAD output (.anl) file for errors, warnings, instabilities and failed members."""
    hits = {"errors": [], "warnings": [], "instability": [], "fail": []}
    last_member = None
    try:
        with open(path, errors="replace") as fh:
            for ln, line in enumerate(fh, 1):
                u = line.upper()
                m = re.match(r"^\s*(\d+)\s+(ST|D|LD|T|TC|BC|TB)?\s+[A-Z]", u)
                if m and ("(" in u or "ST " in u):
                    last_member = m.group(1)
                if "ERROR" in u and "NO ERROR" not in u and "0 ERROR" not in u:
                    hits["errors"].append((ln, line.strip()))
                elif "INSTABILITY" in u or "ZERO STIFFNESS" in u or "SINGULAR" in u:
                    hits["instability"].append((ln, line.strip()))
                elif "WARNING" in u:
                    hits["warnings"].append((ln, line.strip()))
                if re.search(r"\bFAIL\b", u):
                    hits["fail"].append((ln, (f"member {last_member}: " if last_member else "") + line.strip()))
    except OSError as e:
        hits["errors"].append((0, f"could not read output file: {e}"))
    return {k: v[:limit] for k, v in hits.items()}, {k: len(v) for k, v in hits.items()}


def output_findings(path):
    f = F()
    hits, counts = parse_output_file(path)
    if counts["errors"]:
        f.add("O01", "Critical", "Analysis output", "Errors in STAAD output",
              f"{counts['errors']} error line(s) in the output file. First: " + " | ".join(t for _, t in hits["errors"][:5]),
              "Resolve all errors before using the results.")
    if counts["instability"]:
        f.add("O02", "Critical", "Stability", "Instability / zero stiffness reported by STAAD",
              f"{counts['instability']} instability warning(s). First: " + " | ".join(t for _, t in hits["instability"][:5]),
              "Fix the cause (releases, missing members, duplicate joints). Do not rely on STAAD's automatic fixing.")
    if counts["fail"]:
        f.add("O03", "Critical", "Design", "Members failing design check",
              f"{counts['fail']} 'FAIL' line(s) in the design output. First: " + " | ".join(t for _, t in hits["fail"][:8]),
              "Revise the failing member sizes and re-run the design.")
    if counts["warnings"]:
        f.add("O04", "Minor", "Analysis output", "Warnings in STAAD output",
              f"{counts['warnings']} warning line(s). First: " + " | ".join(t for _, t in hits["warnings"][:5]),
              "Review each warning.")
    return f.items, hits, counts
