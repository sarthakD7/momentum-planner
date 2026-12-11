# Structural peer-review agent (STAAD.Pro)

A Claude Code **subagent** that acts as an independent structural peer reviewer. Give it:

- a STAAD.Pro input file (`.std`) — and, if you have it, the output file (`.anl`)
- the design report / design basis report (PDF or DOCX)
- the GA drawings (PDF; DXF also works — export DWG to PDF/DXF first)

It will:

1. read the report and drawings and check the model against them and against IS codes
   (IS 456, IS 800, IS 875 Parts 1–5, IS 1893 Part 1, IS 13920),
2. highlight the problems in the design report, drawings and model,
3. write a **revised STAAD file** with the errors resolved (every change is marked
   `* PEER REVIEW <issue-id>:` inside the file),
4. write a **peer review report** (Markdown + Word) and an issue log (CSV) listing each problem,
   its code reference, the solution provided and what is still open for the designer.

## How to use

1. Put the files of a project in `structural-review/projects/<project-name>/input/`
   (this folder is git-ignored so client files are never committed).
2. In Claude Code, ask, for example:

   > Use the structural-peer-reviewer agent to review the project in
   > structural-review/projects/tower-a/input (model, design report and GA drawings).

3. The results appear in `structural-review/projects/<project-name>/review/`:

   | File | Contents |
   |---|---|
   | `<model>_REVISED.std` | corrected STAAD model — open it in STAAD.Pro and run it |
   | `Peer_Review_Report.docx` / `.md` | problems found, code references, solutions, change log, open items |
   | `Issue_Log.csv` | issue register for tracking with the designer |
   | `model_summary.md` | what the model contains (grids, levels, sections, loads, combinations) |

## What is checked automatically

| Area | Checks (auto-fixed ones marked ✔) |
|---|---|
| Geometry | duplicate joints ✔, zero-length ✔ / duplicate ✔ / overlapping ✔ members, members passing through joints without being split ✔, orphan joints ✔, disconnected parts, very short members |
| Properties | members without section or material, undefined member references, unusual E for concrete/steel |
| Supports | none defined, foundation-level joints without support ✔, supports above base, all-pinned without bracing |
| Stability | torsion released at both ends, joints where every member is moment-released |
| Loads | self-weight missing ✔ / upwards ✔ / double counted, upward gravity loads, no live/lateral load, lateral load in one direction only, seismic case without DEFINE 1893, undefined/duplicate load cases, missing IS ultimate combinations ✔ |
| Analysis & design | no analysis ✔, no FINISH ✔, LOAD COMB with P-Delta ✔ (converted to REPEAT LOAD), no design commands, missing FC/FYMAIN/FYLD, no LOAD LIST before design ✔ |
| RC proportioning | IS 13920 beam width ≥ 200 & b/D ≥ 0.3, column ≥ 300 & b/D ≥ 0.4, IS 456 span/depth, slender columns, beams modelled wider than deep |
| Output file (.anl) | errors, instability warnings, members that FAIL the code check |

The agent adds the engineering judgement on top: report ↔ drawings ↔ model consistency
(sizes, grids, levels, grades, loads, seismic and wind parameters, support conditions,
releases), hand checks of key numbers, and code-edition compliance — see
`.claude/skills/staad-peer-review/references/review_checklist.md`.

## Example

`examples/sample_frame/` has a small G+1 RC frame with deliberately planted errors, the
reviewer files the agent writes (`manual_findings.json`, `edits.json`, `review_notes.json`)
and the generated output in `review/`. To regenerate it:

```bash
python3 .claude/skills/staad-peer-review/scripts/review.py finalize \
  structural-review/examples/sample_frame/G+1_RC_frame.std \
  --out structural-review/examples/sample_frame/review \
  --manual structural-review/examples/sample_frame/manual_findings.json \
  --edits structural-review/examples/sample_frame/edits.json \
  --notes structural-review/examples/sample_frame/review_notes.json \
  --project "Sample G+1 RC frame" --docs "Design_Report.pdf;S-101 GA.pdf"
```

## Limits

- The tool does not run STAAD.Pro. Run the revised file in STAAD.Pro and re-check the
  results (errors/warnings, design ratios, drift, deflection) before issue.
- Joint `REPEAT`/`REPEAT ALL` generation and some rare commands are not expanded; the agent
  is told when that happens and checks those parts by hand.
- The review is a draft prepared with an AI assistant. It must be verified and signed by
  a qualified structural engineer.
