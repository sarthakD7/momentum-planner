#!/usr/bin/env python3
"""
Extract searchable text from design reports and drawings.

  python3 extract_docs.py FILE [FILE ...] --out DIR

PDF  -> DIR/<name>.txt (text per page, with '=== page N ===' markers) and
        DIR/<name>_tables.txt (tables found by pdfplumber). Scanned (image-only)
        pages are listed so they can be viewed with the Read tool instead.
DXF  -> DIR/<name>.txt (all TEXT/MTEXT/DIMENSION values with layer and x,y) – needs ezdxf
        (pip install ezdxf). DWG must be exported to DXF or PDF first.
DOCX -> DIR/<name>.txt (paragraphs and tables)
XLSX -> DIR/<name>.txt (every sheet as tab-separated rows)
"""
import argparse
import os
import sys


def pdf(path, out):
    import pdfplumber
    name = os.path.splitext(os.path.basename(path))[0]
    scanned = []
    with pdfplumber.open(path) as doc, open(os.path.join(out, name + ".txt"), "w") as ft, \
            open(os.path.join(out, name + "_tables.txt"), "w") as fb:
        for i, page in enumerate(doc.pages, 1):
            text = page.extract_text() or ""
            if len(text.strip()) < 20:
                scanned.append(i)
            ft.write(f"\n=== page {i} ===\n{text}\n")
            try:
                for k, tb in enumerate(page.extract_tables(), 1):
                    fb.write(f"\n=== page {i} table {k} ===\n")
                    for row in tb:
                        fb.write(" | ".join("" if c is None else str(c).replace("\n", " ") for c in row) + "\n")
            except Exception as e:  # noqa: BLE001
                fb.write(f"\n=== page {i}: table extraction failed: {e}\n")
        n = len(doc.pages)
    msg = f"{path}: {n} pages -> {name}.txt, {name}_tables.txt"
    if scanned:
        msg += f"\n  pages with little/no text (scanned or drawing-only; view them with the Read tool): {scanned[:60]}"
    return msg


def dxf(path, out):
    try:
        import ezdxf
    except ImportError:
        return f"{path}: ezdxf not installed — run 'pip install ezdxf' or export the drawing to PDF."
    name = os.path.splitext(os.path.basename(path))[0]
    doc = ezdxf.readfile(path)
    rows = []
    for e in doc.modelspace():
        t = e.dxftype()
        try:
            if t == "TEXT":
                rows.append((e.dxf.layer, e.dxf.insert.x, e.dxf.insert.y, e.dxf.text))
            elif t == "MTEXT":
                rows.append((e.dxf.layer, e.dxf.insert.x, e.dxf.insert.y, e.plain_text()))
            elif t == "DIMENSION":
                rows.append((e.dxf.layer, e.dxf.defpoint.x, e.dxf.defpoint.y, f"DIM {e.get_measurement():.1f} {e.dxf.get('text', '')}"))
            elif t == "INSERT":
                for a in e.attribs:
                    rows.append((e.dxf.layer, e.dxf.insert.x, e.dxf.insert.y, f"{e.dxf.name}:{a.dxf.tag}={a.dxf.text}"))
        except Exception:  # noqa: BLE001
            pass
    rows.sort(key=lambda r: (-round(r[2], -2), r[1]))
    with open(os.path.join(out, name + ".txt"), "w") as fh:
        for layer, x, y, txt in rows:
            fh.write(f"[{layer}] ({x:.0f},{y:.0f}) {txt}\n")
    return f"{path}: {len(rows)} text/dimension entities -> {name}.txt"


def docx(path, out):
    import docx as d
    name = os.path.splitext(os.path.basename(path))[0]
    doc = d.Document(path)
    with open(os.path.join(out, name + ".txt"), "w") as fh:
        for p in doc.paragraphs:
            if p.text.strip():
                fh.write(p.text + "\n")
        for k, t in enumerate(doc.tables, 1):
            fh.write(f"\n=== table {k} ===\n")
            for r in t.rows:
                fh.write(" | ".join(c.text.replace("\n", " ") for c in r.cells) + "\n")
    return f"{path} -> {name}.txt"


def xlsx(path, out):
    import openpyxl
    name = os.path.splitext(os.path.basename(path))[0]
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    with open(os.path.join(out, name + ".txt"), "w") as fh:
        for ws in wb.worksheets:
            fh.write(f"\n=== sheet {ws.title} ===\n")
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    fh.write("\t".join("" if v is None else str(v) for v in row) + "\n")
    return f"{path} -> {name}.txt"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for f in a.files:
        ext = os.path.splitext(f)[1].lower()
        try:
            fn = {".pdf": pdf, ".dxf": dxf, ".docx": docx, ".xlsx": xlsx, ".xlsm": xlsx}.get(ext)
            if fn is None:
                print(f"{f}: unsupported type {ext} (DWG: export to PDF or DXF; images: view with the Read tool)")
                continue
            print(fn(f, a.out))
        except Exception as e:  # noqa: BLE001
            print(f"{f}: extraction failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
