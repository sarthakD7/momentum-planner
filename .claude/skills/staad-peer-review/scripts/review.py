#!/usr/bin/env python3
"""
STAAD peer-review tool.

  analyze   python3 review.py analyze  MODEL.std --out DIR [--anl MODEL.anl]
            -> DIR/model_summary.md, DIR/model_summary.json, DIR/auto_findings.json

  finalize  python3 review.py finalize MODEL.std --out DIR [--anl ...]
                 [--manual DIR/manual_findings.json] [--edits DIR/edits.json]
                 [--project "Name"] [--docs "report.pdf;GA-01.pdf"] [--no-autofix] [--skip G04,L07]
            -> DIR/<model>_REVISED.std, DIR/Peer_Review_Report.md/.docx,
               DIR/Issue_Log.csv, DIR/change_log.json, DIR/verification.json

  check     python3 review.py check MODEL.std      (quick console listing)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from staad import Doc, classify_load_type, compress_list, lateral_direction  # noqa: E402
import checks  # noqa: E402
from fixes import Fixer  # noqa: E402

SEV = ["Critical", "Major", "Minor", "Observation"]


def read(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def detect_code_family(M):
    codes = " ".join(M.codes).upper()
    if not codes or "IS" in codes or "INDIA" in codes:
        return "IS"
    return "OTHER"


# --------------------------------------------------------------------------- #
def summary(M):
    v = M.vidx()
    lat = [i for i in range(3) if i != v]
    axn = "XYZ"
    conn = M.connectivity()
    used = [j for j in M.joints if j in conn]
    s = {"structure": M.struct, "vertical_axis": M.vertical,
         "counts": {"joints": len(M.joints), "members": len(M.members), "plates": len(M.elements),
                    "supports": len(M.supports), "load_cases": len(M.loads), "combinations": len(M.combs)}}
    if used:
        levels = sorted({round(M.joints[j][v], 3) for j in used})
        s["levels_m"] = levels
        s["storey_heights_m"] = [round(b - a, 3) for a, b in zip(levels, levels[1:])]
        cols = [m for m in M.members if M.orientation(m) == "column"]
        grid = {}
        for i in lat:
            pts = sorted({round(M.joints[j][i], 3) for m in cols for j in M.members[m]}) if cols else \
                sorted({round(M.joints[j][i], 3) for j in used})
            grid[axn[i]] = pts
            grid[axn[i] + "_spacings"] = [round(b - a, 3) for a, b in zip(pts, pts[1:])]
        s["column_grid_m"] = grid
        s["plan_extent_m"] = {axn[i]: round(max(M.joints[j][i] for j in used) - min(M.joints[j][i] for j in used), 3) for i in lat}
        s["height_m"] = round(levels[-1] - levels[0], 3)
    by = defaultdict(lambda: defaultdict(list))
    for m in M.members:
        p = M.member_prop.get(m, {})
        spec = p.get("spec", "(none)")
        by[M.orientation(m) or "?"][spec].append(m)
    s["sections"] = {o: {spec: {"count": len(ms), "members": compress_list(ms)} for spec, ms in d.items()} for o, d in by.items()}
    mats = Counter((M.member_mat.get(m) or ("E=%.3g" % M.member_E[m] if m in M.member_E else "(none)")) for m in M.members)
    s["materials"] = {k: {"members": c, **{kk: vv for kk, vv in M.materials.get(k, {}).items() if vv is not None}} for k, c in mats.items()}
    st = defaultdict(list)
    for j, spec in M.supports.items():
        st[spec].append(j)
    s["supports"] = {spec: compress_list(js) for spec, js in st.items()}
    rel = defaultdict(list)
    for m, r in M.releases.items():
        key = f"START {' '.join(sorted(r['START']))} | END {' '.join(sorted(r['END']))}"
        rel[key].append(m)
    s["releases"] = {k: compress_list(v) for k, v in rel.items()}
    if M.truss:
        s["truss_members"] = compress_list(M.truss)
    s["load_cases"] = []
    for n, lc in M.loads.items():
        if lc["repeat"]:
            continue
        cat = classify_load_type(lc)
        d = lateral_direction(lc, M.vertical) if cat in ("EQ", "WL") else (None, None)
        items = []
        for it in lc["items"]:
            if it[0] == "SW":
                items.append(f"SELFWEIGHT {it[1]} {it[2]:g}")
            elif it[0] in ("EQ", "WL"):
                items.append(f"{'1893' if it[0]=='EQ' else 'WIND'} LOAD {it[1]} {it[2]:g}")
            elif it[0] == "FL":
                items.append(f"FLOOR {it[4]}")
            elif it[0] == "ML":
                items.append(f"MEMBER {compress_list(it[1])[:40]} {it[2]} {it[3]} {' '.join('%g' % w for w in it[4].get('w', []))}")
            elif it[0] == "JL":
                items.append(f"JOINT {compress_list(it[1])[:40]} " + " ".join(f"{k} {v:g}" for k, v in it[4].items()))
            elif it[0] == "EL":
                items.append(f"ELEMENT {compress_list(it[1])[:40]} {it[2]} {it[3]} {' '.join('%g' % w for w in it[4].get('w', []))}")
        s["load_cases"].append({"n": n, "type": lc["type"], "title": lc["title"], "category": cat,
                                "direction": d[0], "items": items[:25], "n_items": len(items)})
    s["combinations"] = [{"n": n, "title": c["title"], "kind": c["kind"], "factors": {str(k): v for k, v in c["factors"].items()}} for n, c in M.combs.items()]
    s["combinations"] += [{"n": n, "title": lc["title"], "kind": "REPEAT", "factors": {str(k): v for k, v in lc["repeat"].items()}} for n, lc in M.loads.items() if lc["repeat"]]
    s["define_blocks"] = [t for _, t in M.define_blocks]
    s["analysis"] = [t for _, t, _ in M.analysis]
    s["load_lists"] = [compress_list(ids) if not a else "ALL" for _, ids, a in M.load_lists]
    s["design_codes"] = sorted(M.codes)
    s["design_parameters"] = [t for _, t, _ in M.params]
    s["design_commands"] = [t for _, t, _ in M.design_cmds]
    s["parser_warnings"] = M.warnings
    return s


def summary_md(s, name):
    L = [f"# Model summary — {name}", ""]
    c = s["counts"]
    L.append(f"STAAD {s['structure']} · vertical axis {s['vertical_axis']} · {c['joints']} joints · {c['members']} members · "
             f"{c['plates']} plates · {c['supports']} supports · {c['load_cases']} load cases · {c['combinations']} combinations")
    L.append("")
    if "levels_m" in s:
        L += ["## Geometry (compare with GA drawings)", "",
              f"- Height: {s['height_m']} m; plan extent: " + ", ".join(f"{k} {v} m" for k, v in s["plan_extent_m"].items()),
              f"- Levels (m): {s['levels_m']}", f"- Storey heights (m): {s['storey_heights_m']}"]
        for k, v in s["column_grid_m"].items():
            L.append(f"- Column grid {k}: {v}")
        L.append("")
    L += ["## Sections by member orientation", "", "| Orientation | Section | No. | Members |", "|---|---|---|---|"]
    for o, d in s["sections"].items():
        for spec, info in d.items():
            L.append(f"| {o} | {spec} | {info['count']} | {info['members'][:80]} |")
    L += ["", "## Materials", ""]
    for k, v in s["materials"].items():
        L.append(f"- {k}: {v}")
    L += ["", "## Supports", ""] + [f"- {k}: joints {v}" for k, v in s["supports"].items()]
    if s["releases"]:
        L += ["", "## Releases", ""] + [f"- {k}: members {v}" for k, v in s["releases"].items()]
    if s.get("truss_members"):
        L.append(f"- MEMBER TRUSS: {s['truss_members']}")
    L += ["", "## Primary load cases", "", "| No. | Type | Title | Category | Dir | Content |", "|---|---|---|---|---|---|"]
    for lc in s["load_cases"]:
        L.append(f"| {lc['n']} | {lc['type'] or ''} | {lc['title']} | {lc['category']} | {lc['direction'] or ''} | {'; '.join(lc['items'])[:300]} |")
    L += ["", "## Combinations", "", "| No. | Title | Kind | Factors |", "|---|---|---|---|"]
    for cb in s["combinations"]:
        L.append(f"| {cb['n']} | {cb['title']} | {cb['kind']} | {' '.join(f'{k}:{v:g}' for k, v in cb['factors'].items())} |")
    if s["define_blocks"]:
        L += ["", "## DEFINE blocks (seismic / wind parameters)", "", "```"] + s["define_blocks"] + ["```"]
    L += ["", "## Analysis & design", "", f"- Analysis: {s['analysis']}", f"- Load lists: {s['load_lists']}",
          f"- Codes: {s['design_codes']}", "- Parameters:"] + [f"  - {p}" for p in s["design_parameters"]] + \
         ["- Design commands:"] + [f"  - {p}" for p in s["design_commands"]]
    if s["parser_warnings"]:
        L += ["", "## Parser warnings", ""] + [f"- {w}" for w in s["parser_warnings"]]
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------- #
def analyze_text(text, anl=None):
    doc = Doc(text)
    M = doc.model
    fam = detect_code_family(M)
    found = checks.run_all(M, fam)
    out_hits = None
    if anl:
        of, hits, counts = checks.output_findings(anl)
        found += of
        out_hits = {"hits": hits, "counts": counts}
    return doc, M, found, out_hits


def cmd_analyze(a):
    os.makedirs(a.out, exist_ok=True)
    text = read(a.model)
    doc, M, found, oh = analyze_text(text, a.anl)
    s = summary(M)
    name = os.path.basename(a.model)
    with open(os.path.join(a.out, "model_summary.json"), "w") as fh:
        json.dump(s, fh, indent=1)
    with open(os.path.join(a.out, "model_summary.md"), "w") as fh:
        fh.write(summary_md(s, name))
    with open(os.path.join(a.out, "auto_findings.json"), "w") as fh:
        json.dump(found, fh, indent=1)
    if oh:
        with open(os.path.join(a.out, "output_scan.json"), "w") as fh:
            json.dump(oh, fh, indent=1)
    print_findings(found)
    print(f"\nWrote {a.out}/model_summary.md, model_summary.json, auto_findings.json")


def print_findings(found):
    cnt = Counter(f["severity"] for f in found)
    print("Automated findings: " + ", ".join(f"{k} {cnt.get(k, 0)}" for k in SEV))
    for f in found:
        fix = " [auto-fix]" if f.get("autofix") else ""
        print(f"  {f['id']:7s} {f['severity']:11s} {f['title']}{fix}" + (f"  — {f['location'][:70]}" if f["location"] else ""))


def cmd_check(a):
    _, _, found, _ = analyze_text(read(a.model), a.anl)
    print_findings(found)


# --------------------------------------------------------------------------- #
def load_json(path, default):
    if path and os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    return default


def cmd_finalize(a):
    os.makedirs(a.out, exist_ok=True)
    text = read(a.model)
    base = os.path.splitext(os.path.basename(a.model))[0]
    manual = load_json(a.manual or os.path.join(a.out, "manual_findings.json"), [])
    edits = load_json(a.edits or os.path.join(a.out, "edits.json"), [])
    _, M0, auto, oh = analyze_text(text, a.anl)
    for f in auto:
        f.setdefault("status", "Open — designer action required" if not f.get("autofix") else "")
    skip = set(x.strip() for x in (a.skip or "").split(",") if x.strip())
    fx = Fixer(text)
    if not a.no_autofix:
        fx.apply_auto(auto, skip)
    for f in auto:
        if not f.get("status"):
            f["status"] = "Open — designer action required"
    fx.apply_edits(edits)
    # mark manual findings resolved by edits
    edited = {e.get("issue") for e in edits}
    failed = {l["issue"] for l in fx.log if "FAILED" in l["action"]}
    for m in manual:
        m.setdefault("source", "Reviewer")
        m.setdefault("autofix", False)
        if not m.get("status"):
            if m.get("id") in edited and m.get("id") not in failed:
                m["status"] = "Resolved in revised model"
            else:
                m["status"] = "Open — designer action required"
    project = a.project or base
    cnt = Counter(f["severity"] for f in auto + manual)
    fx.stamp(project, [f"Date: {dt.date.today().isoformat()}",
                       "Issues: " + ", ".join(f"{k} {cnt.get(k, 0)}" for k in SEV),
                       f"Changes made: {len(fx.log)}"])
    revised = fx.text()
    rev_path = os.path.join(a.out, f"{base}_REVISED.std")
    with open(rev_path, "w") as fh:
        fh.write(revised)
    # verification: re-run checks on the revised model
    _, M1, after, _ = analyze_text(revised)
    before_codes = Counter(f["code"] for f in auto if f["code"][0] != "O")
    after_codes = Counter(f["code"] for f in after)
    verification = []
    for code in sorted(set(before_codes) | set(after_codes)):
        verification.append({"code": code, "before": before_codes.get(code, 0), "after": after_codes.get(code, 0),
                             "title": next((f["title"] for f in auto + after if f["code"] == code), "")})
    for f in auto:
        if f["code"][0] == "O":
            continue  # output-file findings can only be closed by re-running STAAD
        if f["status"] == "Resolved in revised model" and after_codes.get(f["code"], 0) >= before_codes.get(f["code"], 0) and f["code"] not in ("L07",):
            f["status"] = "Partly resolved — see verification"
        elif not f["status"].startswith("Resolved") and (f["id"] in edited and f["id"] not in failed or after_codes.get(f["code"], 0) == 0):
            f["status"] = "Resolved in revised model"
        if f.get("status_note"):
            f["status"] += f" ({f['status_note']})"
    with open(os.path.join(a.out, "change_log.json"), "w") as fh:
        json.dump(fx.log, fh, indent=1)
    with open(os.path.join(a.out, "verification.json"), "w") as fh:
        json.dump({"remaining_findings": after, "by_code": verification}, fh, indent=1)
    allf = sorted(manual + auto, key=lambda f: (checks.SEV_ORDER.get(f["severity"], 9), f["id"]))
    meta = {"project": project, "model": os.path.basename(a.model), "revised": os.path.basename(rev_path),
            "docs": [d.strip() for d in (a.docs or "").split(";") if d.strip()], "date": dt.date.today().isoformat(),
            "reviewer": a.reviewer, "summary": load_json(a.notes or os.path.join(a.out, "review_notes.json"), {}),
            "counts0": summary(M0)["counts"], "counts1": summary(M1)["counts"], "output_scan": oh}
    md = report_md(meta, allf, fx.log, verification, after)
    with open(os.path.join(a.out, "Peer_Review_Report.md"), "w") as fh:
        fh.write(md)
    write_csv(os.path.join(a.out, "Issue_Log.csv"), allf)
    try:
        write_docx(os.path.join(a.out, "Peer_Review_Report.docx"), meta, allf, fx.log, verification)
        docx_ok = True
    except Exception as e:  # python-docx missing or failure
        docx_ok = False
        print(f"(docx not written: {e})")
    print_findings(allf)
    print(f"\nRevised model : {rev_path}")
    print(f"Report        : {os.path.join(a.out, 'Peer_Review_Report.md')}" + (" (+ .docx)" if docx_ok else ""))
    print(f"Issue log     : {os.path.join(a.out, 'Issue_Log.csv')}")
    print(f"Changes made  : {len(fx.log)}; remaining automated findings after fixes: {len(after)}")
    for l in fx.log:
        if "FAILED" in l["action"] or "failed" in l["action"]:
            print(f"  !! {l['issue']}: {l['action']} — {l['detail']}")


# --------------------------------------------------------------------------- #
def verdict(allf):
    open_crit = [f for f in allf if f["severity"] == "Critical" and not f["status"].startswith("Resolved")]
    open_major = [f for f in allf if f["severity"] == "Major" and not f["status"].startswith("Resolved")]
    if open_crit:
        return "NOT ACCEPTED — critical issues remain open; resubmit after the designer resolves them."
    if open_major:
        return "ACCEPTED SUBJECT TO COMMENTS — major comments must be closed by the designer."
    if any(f["severity"] in ("Critical", "Major") for f in allf):
        return "ACCEPTABLE AFTER REVISIONS — all critical/major issues are resolved in the revised model; re-run analysis and design to confirm."
    return "ACCEPTED — minor comments / observations only."


def report_md(meta, allf, log, verification, after):
    cnt = Counter(f["severity"] for f in allf)
    L = [f"# Structural Peer Review Report — {meta['project']}", "",
         "| | |", "|---|---|",
         f"| Date | {meta['date']} |",
         f"| Reviewer | {meta['reviewer']} |",
         f"| STAAD model reviewed | {meta['model']} |",
         f"| Revised STAAD model | {meta['revised']} |"]
    for d in meta["docs"]:
        L.append(f"| Document reviewed | {d} |")
    L += ["", "## 1. Summary", ""]
    s = meta.get("summary") or {}
    if s.get("scope"):
        L += [s["scope"], ""]
    if s.get("structure"):
        L += [f"**Structure:** {s['structure']}", ""]
    L += [f"**Verdict:** {verdict(allf)}", "",
          "| Severity | Count | Resolved in revised model | Open |", "|---|---|---|---|"]
    for k in SEV:
        tot = cnt.get(k, 0)
        res = sum(1 for f in allf if f["severity"] == k and f["status"].startswith("Resolved"))
        L.append(f"| {k} | {tot} | {res} | {tot - res} |")
    L += ["", "Severity: **Critical** — results unsafe/invalid; **Major** — non-compliance with code or significant "
          "error; **Minor** — should be corrected; **Observation** — for designer's attention.", ""]
    if s.get("key_points"):
        L += ["**Key points**", ""] + [f"- {p}" for p in s["key_points"]] + [""]
    L += ["## 2. Issue register", "", "| ID | Severity | Category | Issue | Location | Status |", "|---|---|---|---|---|---|"]
    for f in allf:
        L.append(f"| {f['id']} | {f['severity']} | {f['category']} | {f['title']} | {str(f.get('location',''))[:60]} | {f['status']} |")
    L += ["", "## 3. Detailed findings and resolutions", ""]
    for f in allf:
        L += [f"### {f['id']} — {f['title']}  ({f['severity']})", "",
              f"- **Source:** {f.get('source', '')}",
              f"- **Location:** {f.get('location') or '—'}",
              f"- **Observation:** {f['detail']}",
              f"- **Code reference:** {f.get('reference') or '—'}",
              f"- **Recommendation / solution:** {f['recommendation']}",
              f"- **Status:** {f['status']}"]
        rel = [l for l in log if l["issue"] == f["id"]]
        for l in rel:
            L.append(f"- **Change made:** {l['action']} — {l['detail']}")
        L.append("")
    L += ["## 4. Changes made in the revised STAAD file", "",
          f"Revised file: `{meta['revised']}`. Every change is marked in the file with a `* PEER REVIEW <issue>:` comment.", "",
          "| # | Issue | Change | Detail |", "|---|---|---|---|"]
    for i, l in enumerate(log, 1):
        L.append(f"| {i} | {l['issue']} | {l['action']} | {l['detail'][:400]} |")
    c0, c1 = meta["counts0"], meta["counts1"]
    L += ["", "Model size before → after: " + ", ".join(f"{k} {c0[k]}→{c1[k]}" for k in c0), "",
          "## 5. Verification of the revised model (automated re-check)", "",
          "| Check | Title | Before | After |", "|---|---|---|---|"]
    for v in verification:
        L.append(f"| {v['code']} | {v['title']} | {v['before']} | {v['after']} |")
    L += ["", "## 6. Open items for the designer", ""]
    opens = [f for f in allf if not f["status"].startswith("Resolved")]
    if opens:
        for f in opens:
            L.append(f"- **{f['id']}** ({f['severity']}): {f['title']} — {f['recommendation']}")
    else:
        L.append("- None.")
    L += ["", "## 7. Basis and limitations", "",
          "- Codes: IS 456:2000, IS 800:2007, IS 875 (Parts 1–5), IS 1893 (Part 1):2016, IS 13920:2016 unless noted otherwise.",
          "- The revised STAAD file has **not been analysed** by the reviewer tool. Run it in STAAD.Pro, check for "
          "errors/warnings, and re-check the design ratios, drifts and deflections before issue.",
          "- Automated checks cover modelling integrity, loading and combinations, and member proportioning; "
          "detailed member design, connection design and foundation design require separate verification.",
          "- This review was prepared with an AI assistant and must be verified and signed by a qualified structural engineer."]
    if s.get("limitations"):
        L += [f"- {x}" for x in s["limitations"]]
    return "\n".join(L) + "\n"


def write_csv(path, allf):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ID", "Severity", "Category", "Title", "Location", "Source", "Observation", "Code reference",
                    "Recommendation / solution", "Status"])
        for f in allf:
            w.writerow([f["id"], f["severity"], f["category"], f["title"], f.get("location", ""), f.get("source", ""),
                        f["detail"], f.get("reference", ""), f["recommendation"], f["status"]])


def write_docx(path, meta, allf, log, verification):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    colors = {"Critical": "C00000", "Major": "E46C0A", "Minor": "BF9000", "Observation": "2F5597"}

    def shade(cell, hexcolor):
        tcPr = cell._tc.get_or_add_tcPr()
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear")
        sh.set(qn("w:color"), "auto")
        sh.set(qn("w:fill"), hexcolor)
        tcPr.append(sh)

    def table(rows, header, widths=None):
        t = d.add_table(rows=1, cols=len(header))
        t.style = "Table Grid"
        for i, h in enumerate(header):
            c = t.rows[0].cells[i]
            c.text = ""
            r = c.paragraphs[0].add_run(h)
            r.bold = True
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            shade(c, "1F3864")
        for row in rows:
            cells = t.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = str(v)
                for p in cells[i].paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(8.5)
        return t

    d = Document()
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10)
    h = d.add_heading(f"Structural Peer Review Report", 0)
    d.add_paragraph(meta["project"]).runs[0].bold = True
    info = [("Date", meta["date"]), ("Reviewer", meta["reviewer"]), ("STAAD model reviewed", meta["model"]),
            ("Revised STAAD model", meta["revised"])] + [("Document reviewed", x) for x in meta["docs"]]
    table(info, ["Item", "Detail"])
    d.add_heading("1. Summary", 1)
    s = meta.get("summary") or {}
    if s.get("scope"):
        d.add_paragraph(s["scope"])
    if s.get("structure"):
        d.add_paragraph(f"Structure: {s['structure']}")
    p = d.add_paragraph()
    p.add_run("Verdict: ").bold = True
    p.add_run(verdict(allf))
    cnt = Counter(f["severity"] for f in allf)
    rows = []
    for k in SEV:
        tot = cnt.get(k, 0)
        res = sum(1 for f in allf if f["severity"] == k and f["status"].startswith("Resolved"))
        rows.append((k, tot, res, tot - res))
    table(rows, ["Severity", "Count", "Resolved", "Open"])
    for kp in s.get("key_points", []):
        d.add_paragraph(kp, style="List Bullet")
    d.add_heading("2. Issue register", 1)
    t = table([(f["id"], f["severity"], f["category"], f["title"], str(f.get("location", ""))[:60], f["status"]) for f in allf],
              ["ID", "Severity", "Category", "Issue", "Location", "Status"])
    for i, f in enumerate(allf, 1):
        shade(t.rows[i].cells[1], {"Critical": "F4CCCC", "Major": "FCE4D6", "Minor": "FFF2CC", "Observation": "DDEBF7"}[f["severity"]])
    d.add_heading("3. Detailed findings and resolutions", 1)
    for f in allf:
        hp = d.add_heading(f"{f['id']} — {f['title']}", 2)
        r = d.add_paragraph().add_run(f["severity"])
        r.bold = True
        r.font.color.rgb = RGBColor.from_string(colors[f["severity"]])
        for k, v in (("Source", f.get("source", "")), ("Location", f.get("location") or "—"), ("Observation", f["detail"]),
                     ("Code reference", f.get("reference") or "—"), ("Recommendation / solution", f["recommendation"]),
                     ("Status", f["status"])):
            pp = d.add_paragraph()
            pp.add_run(f"{k}: ").bold = True
            pp.add_run(str(v))
        for l in [l for l in log if l["issue"] == f["id"]]:
            pp = d.add_paragraph()
            pp.add_run("Change made: ").bold = True
            pp.add_run(f"{l['action']} — {l['detail']}")
    d.add_heading("4. Changes made in the revised STAAD file", 1)
    d.add_paragraph(f"Revised file: {meta['revised']}. Each change is marked with a '* PEER REVIEW <issue>:' comment.")
    table([(i, l["issue"], l["action"], l["detail"][:500]) for i, l in enumerate(log, 1)], ["#", "Issue", "Change", "Detail"])
    d.add_heading("5. Verification of the revised model", 1)
    table([(v["code"], v["title"], v["before"], v["after"]) for v in verification], ["Check", "Title", "Before", "After"])
    d.add_heading("6. Open items for the designer", 1)
    opens = [f for f in allf if not f["status"].startswith("Resolved")]
    for f in opens or []:
        d.add_paragraph(f"{f['id']} ({f['severity']}): {f['title']} — {f['recommendation']}", style="List Bullet")
    if not opens:
        d.add_paragraph("None.")
    d.add_heading("7. Basis and limitations", 1)
    for x in ["Codes: IS 456:2000, IS 800:2007, IS 875 (Parts 1–5), IS 1893 (Part 1):2016, IS 13920:2016 unless noted otherwise.",
              "The revised STAAD file has not been analysed by the reviewer tool. Run it in STAAD.Pro, check errors/warnings, "
              "and re-check design ratios, drifts and deflections before issue.",
              "Automated checks cover modelling integrity, loading/combinations and member proportioning; connection and "
              "foundation design require separate verification.",
              "Prepared with an AI assistant; must be verified and signed by a qualified structural engineer."] + s.get("limitations", []):
        d.add_paragraph(x, style="List Bullet")
    d.save(path)


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("analyze", "finalize", "check"):
        p = sub.add_parser(name)
        p.add_argument("model")
        p.add_argument("--anl", help="STAAD output file (.anl) to scan for errors and failures")
        if name != "check":
            p.add_argument("--out", required=True)
        if name == "finalize":
            p.add_argument("--manual")
            p.add_argument("--edits")
            p.add_argument("--notes", help="review_notes.json (default: <out>/review_notes.json)")
            p.add_argument("--project")
            p.add_argument("--docs", help="';'-separated list of documents reviewed")
            p.add_argument("--reviewer", default="AI peer reviewer (draft for verification by a qualified structural engineer)")
            p.add_argument("--no-autofix", action="store_true")
            p.add_argument("--skip", help="comma-separated finding ids/codes not to auto-fix")
    a = ap.parse_args()
    {"analyze": cmd_analyze, "finalize": cmd_finalize, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    main()
