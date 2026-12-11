---
name: staad-peer-review
description: Peer review of a structural design by a structural engineer — a STAAD.Pro model (.std), its design report / design basis report and GA drawings. Finds errors in the model, report and drawings (IS 456, IS 800, IS 875, IS 1893, IS 13920), writes a corrected STAAD file and a peer review report listing each problem and its solution. Use when the user gives a .std file to review, check, audit, verify or correct, with or without a report and drawings.
---

# STAAD peer review

Scripts (Python 3, standard library; python-docx/pdfplumber optional) are in
`.claude/skills/staad-peer-review/scripts/`. Refer to them by that path from the repository root.

## Workflow

1. **Set up** a working folder, e.g. `structural-review/projects/<project>/` with `input/` (the
   user's files) and `review/` (outputs). Never modify the user's original files.

2. **Extract the documents** (design report, GA drawings, calc sheets):
   ```bash
   python3 .claude/skills/staad-peer-review/scripts/extract_docs.py input/*.pdf input/*.dxf --out review/docs_text
   ```
   Read the text files, grep them for loads, grades, sizes and levels. For drawing sheets and
   scanned pages, look at the pages with the Read tool (PDF `pages` parameter) — dimensions,
   grids, schedules and notes are often only visible on the image.

3. **Analyse the model**:
   ```bash
   python3 .claude/skills/staad-peer-review/scripts/review.py analyze input/model.std --out review [--anl input/model.anl]
   ```
   Produces `model_summary.md` (geometry, levels, grids, sections, loads, combinations, seismic
   definition, design parameters) and `auto_findings.json` (automated checks; ids like `G01-1`).
   Give the STAAD output file (`.anl`) when available: errors, instabilities and FAIL members are
   added as findings.

4. **Review like a peer reviewer** using `references/review_checklist.md`: compare report ↔
   drawings ↔ model. Recompute key numbers (seismic weight, base shear inputs, a floor load, a
   wall load, one beam/column). Judge each automated finding — drop or downgrade false positives
   by not acting on them and explaining in a manual finding if needed.

5. **Write** in `review/`:
   - `manual_findings.json` — your findings (see `references/edits_reference.md`)
   - `edits.json` — the model corrections you are confident about, each tied to an issue id
   - `review_notes.json` — scope, structure description, key points, limitations

6. **Finalize**:
   ```bash
   python3 .claude/skills/staad-peer-review/scripts/review.py finalize input/model.std --out review \
       --project "<name>" --docs "Design report.pdf;GA S-101.pdf" [--anl input/model.anl] [--skip G04-1]
   ```
   Auto-fixes the mechanical errors (duplicate joints, zero-length/duplicate/overlapping members,
   members not split at joints, missing foundation supports, self-weight, IS load combinations,
   LOAD COMB→REPEAT LOAD for P-Delta, LOAD LIST, analysis/FINISH), applies `edits.json`, then
   re-checks the revised model. Outputs:
   - `<model>_REVISED.std` — corrected model, every change marked `* PEER REVIEW <id>:`
   - `Peer_Review_Report.md` and `.docx` — issues, solutions, change log, verification, open items
   - `Issue_Log.csv`, `change_log.json`, `verification.json`
   Use `--skip <id or code>` for an auto-fix you judge wrong; `--no-autofix` to disable all.

7. **Check the result**: read the console (`!! ... FAILED` = an edit did nothing), diff original
   vs revised, run `review.py check review/<model>_REVISED.std`, and iterate.

## Rules

- The tool cannot run STAAD. Say clearly that the revised file must be run in STAAD.Pro and
  design ratios, drift and deflection re-checked.
- Change the model only when the report/drawings/codes make the right value unambiguous.
  Otherwise leave it as an open finding for the designer.
- Cite the document page/sheet and the code clause for every finding.
- The report is a draft to be verified and signed by a qualified structural engineer.
