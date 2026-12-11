# Reviewer files: `manual_findings.json`, `edits.json`, `review_notes.json`

All three live in the review output folder (`--out DIR`). `finalize` reads them automatically.

## manual_findings.json — issues you found in the report / drawings / model

```json
[
  {
    "id": "DR-01",                      // DR-nn design report, GA-nn drawings, MD-nn model judgement
    "severity": "Major",                // Critical | Major | Minor | Observation
    "category": "Design report vs model",
    "title": "Column size in model differs from GA",
    "location": "Members 1 TO 12",
    "source": "Design report §4.2 p.7; GA S-101 column schedule",
    "detail": "What is wrong and why it matters (numbers!).",
    "reference": "IS 13920:2016 cl. 7.1.1",
    "recommendation": "What the designer must do / what was changed.",
    "status": ""                        // leave empty: set automatically (resolved if an edit has this issue id)
  }
]
```

Set `"status": "Open — designer action required"` explicitly for issues you deliberately did not
fix in the model (e.g. needs a new calculation, a drawing revision, or information you do not have).

## edits.json — changes to make in the revised STAAD file

Each edit has `issue` (the finding id it resolves — manual or automated, e.g. `"D03-1"`),
`op`, and `reason` (written as a comment into the .std file). Lists use STAAD syntax
(`"1 TO 12 15"`) or JSON arrays. Units are the file's current units at that point.

| op | fields | effect |
|---|---|---|
| `set_member_property` | members, spec (`"PRIS YD 0.45 ZD 0.3"`, `"TABLE ST ISMB400"`) | removes members from old property lines, adds a new line |
| `set_material` | members, material | `MATERIAL <m> MEMB ...` added under CONSTANTS |
| `set_beta` | members, angle | `BETA <angle> MEMB ...` |
| `set_support` | joints, spec (`"FIXED"`, `"PINNED"`, `"FIXED BUT MY MZ"`) | replaces support of those joints |
| `remove_support` | joints | |
| `add_release` | members, spec (`"START MZ"`, `"BOTH MY MZ"`) | |
| `remove_release` | members | removes from MEMBER RELEASE / TRUSS lists |
| `add_joint` | coords [x,y,z], id (opt), units `"file"`/`"m"` | |
| `add_member` | joints [a,b], id (opt), spec (opt), material (opt) | |
| `delete_members` | members | also removed from all lists |
| `add_load_case` | text (full STAAD text, `\n` separated) | inserted before first LOAD COMB |
| `add_load_combination` | number, title, factors {"case": factor} | inserted before analysis |
| `replace_text` | find (regex), replace, section (opt: `load`, `mprop`, `constants`, `define`, `params`, `cdesign`…), count (opt) | regex on each command's text |
| `insert_before` / `insert_after` | anchor (regex on a command), text, last (opt) | |
| `delete_command` | match (regex), all (opt) | |
| `add_design_block` | text | inserted before FINISH |

Tips
- Use `replace_text` with `section` to stay precise (e.g. change one FLOAD in the live case only).
- `find` is a Python regex, case-insensitive, matched against single logical commands
  (continuation lines already joined). Escape `(`, `+`, `.` when literal.
- After `finalize`, read the console: any `!! ... FAILED` line means that edit did nothing — fix and re-run.
- Only edit what a document supports or what is unambiguous; everything else stays an open finding.

## review_notes.json — text for the report summary (optional)

```json
{
  "scope": "Peer review of the STAAD model, design basis report (Rev 2) and GA drawings S-101..S-104 for ...",
  "structure": "G+4 RC moment frame, 18 m x 24 m, Zone III, medium soil, isolated footings",
  "key_points": ["Columns modelled smaller than GA", "EQ-Z missing", "..."],
  "limitations": ["Foundation drawings not provided", "Slab design not reviewed"]
}
```
