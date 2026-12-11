# Structural peer review checklist (Indian Standards)

Use this checklist when you read the **design report** and **GA drawings** and compare them
with the STAAD model (`model_summary.md`). Each item that fails becomes a finding in
`manual_findings.json`. Quote the page/clause/drawing number you read in `source`.

Codes: IS 456:2000 (RC), IS 800:2007 (steel), IS 875 Parts 1–5 (loads and combinations),
IS 1893 (Part 1):2016 (seismic), IS 13920:2016 (ductile detailing), IS 16700:2017 (tall buildings),
SP 16, SP 34. Check the edition the report claims to follow; flag a superseded edition (e.g.
IS 1893:2002 or IS 13920:1993 on a new project) as a Major finding.

## A. Design basis report (DBR)

| # | Check | Typical issue |
|---|---|---|
| A1 | Codes listed and current | IS 1893:2002 used instead of 2016 |
| A2 | Materials: concrete grade per element, rebar grade, steel grade, bolt grade | Report says M25, drawing says M20 |
| A3 | Minimum grade for exposure (IS 456 Table 3/5) and cover (Table 16) | M20 in "severe" exposure |
| A4 | Unit weights (IS 875 Pt 1): RCC 25, brick 20, AAC ~6–8 kN/m³ | RCC taken as 24 |
| A5 | Floor finish, partitions (IS 875 Pt 2 cl. 3.1.2: min 1 kN/m² where partitions not defined), wall loads, waterproofing, services | Partition allowance missing |
| A6 | Imposed loads per occupancy (IS 875 Pt 2 Table 1); roof LL (Table 2) | Office 2.5 used instead of 3.0 kN/m² where specified |
| A7 | Wind: Vb (Appendix A), k1, k2 (terrain category), k3, k4, Kd, Ka, Kc, Cpe/Cpi | k2 for wrong terrain category |
| A8 | Seismic: zone factor Z (Annex E), I (Table 8), R (Table 9), soil type, damping, Sa/g, period formula | R = 5 (SMRF) but detailing not to IS 13920 |
| A9 | Seismic weight: DL + 25% LL (≤3 kN/m²) or 50% LL (>3 kN/m²), roof LL excluded (IS 1893 cl. 7.3.1, Table 10) | 100% LL taken in mass |
| A10 | Base shear check: dynamic (response spectrum) base shear scaled up to static VB (IS 1893 cl. 7.7.3) | Scale factor not applied |
| A11 | Load combinations (IS 875 Pt 5, IS 456 Table 18, IS 1893 cl. 6.3.1.2, IS 800 Table 4) | 0.9DL ± 1.5EQ missing |
| A12 | Storey drift ≤ 0.004 h under unfactored EQ (IS 1893 cl. 7.11.1); wind drift H/500 | Drift checked with factored loads, or not at all |
| A13 | Irregularities (IS 1893 Tables 5 & 6): torsion, re-entrant corners, soft storey, mass, floating columns | Floating column not identified |
| A14 | Deflection limits: L/250 total, L/350 or 20 mm after finishes (IS 456 cl. 23.2); IS 800 Table 6 | Not checked |
| A15 | Foundation: SBC, settlement, soil report reference, water table, uplift/overturning factors | SBC not referenced |
| A16 | Analysis assumptions: support fixity vs foundation type, diaphragm, cracked sections (IS 1893 cl. 6.4.3.1: 0.7 Ig columns, 0.35 Ig beams) | Uncracked sections for drift |
| A17 | Hand checks: a sample beam, column, slab, footing — recompute one of each | Ast short of SP 16 value |
| A18 | Design summaries: utilisation ≤ 1.0, all members reported, failed members addressed | Report omits failing members |

## B. GA drawings vs STAAD model

| # | Check | What to compare |
|---|---|---|
| B1 | Grid spacings and plan dimensions | `column_grid_m` in model_summary vs grid dimensions on GA |
| B2 | Floor levels, storey heights, plinth/footing level | `levels_m`, `storey_heights_m` |
| B3 | Column positions, sizes and orientation | sections table (columns), BETA angle; YD = depth along local y |
| B4 | Beam sizes, positions, secondary beams, cantilevers | sections table (beams); missing members |
| B5 | Slab thickness and openings / cut-outs (lift, stairs, shafts) | floor load YRANGE/XRANGE limits; floor loads applied over openings |
| B6 | Walls on beams (thickness × height × unit weight) | member UNI loads in DL case |
| B7 | Staircase / lift / water tank / machine room loads | joint or member loads present |
| B8 | Support type vs foundation (isolated footing designed for moment ⇒ FIXED; pile with pinned head ⇒ PINNED) | SUPPORTS |
| B9 | Steel connections shown as pinned/moment vs MEMBER RELEASE | releases table |
| B10 | Bracing present on GA but missing in model, or vice versa | inclined members |
| B11 | Material notes (grade of concrete/steel, cover) vs model/design parameters | CONSTANTS, FC/FYMAIN/FYLD |
| B12 | Expansion joints: separate models or gap provided (IS 1893 cl. 7.11.3) | G05 result |

## C. STAAD model (beyond the automated checks)

- Load magnitudes: recompute one floor load and one wall load from the DBR values.
- Floor load YRANGE brackets the floor level, and the area is closed by beams (otherwise STAAD
  silently skips the panel). Check that roof and typical floors both receive loads.
- Seismic definition: `DEFINE 1893 LOAD` parameters match DBR (Z, RF, I, SS, ST, DM); weights
  use the correct LL fraction; direction cases exist for ±X and ±Z.
- Wind: `DEFINE WIND LOAD` intensities vs height match the DBR calculation.
- Design parameters: effective lengths (ELY/ELZ, LY/LZ, KY/KZ, UNL/UNB), FC, FYMAIN, CLEAR,
  TRACK; steel `CODE IS800 LSD`, FYLD, BEAM 1.
- Cracked-section modifiers when drift/displacements are reported.
- Do not "fix" values that you cannot confirm from a document — raise a finding instead.

## Severity guide

- **Critical** – results are invalid or unsafe (instability, missing members/supports, missing
  self-weight, no factored combinations, members failing, wrong units).
- **Major** – code non-compliance or a significant discrepancy between report, drawings and model.
- **Minor** – should be corrected but unlikely to change the design materially.
- **Observation** – good practice, clarification needed, or something to confirm.
