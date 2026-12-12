import os
import time
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from tools import compute_priority_and_dispatch_plan

XLSX_PATH = os.path.join(
    os.path.dirname(__file__),
    "data",
    "Flood Emergency Synthetic Dataset (200 Global Guidelines).xlsx",
)


def read_xlsx_rows(path: str):
    ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path, "r") as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("main:si", ns):
                shared.append("".join(t.text or "" for t in si.findall(".//main:t", ns)))
        sheet_xml = next(n for n in z.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        sroot = ET.fromstring(z.read(sheet_xml))
        rows = []
        for row in sroot.findall(".//main:sheetData/main:row", ns):
            vals = []
            for c in row.findall("main:c", ns):
                t = c.attrib.get("t")
                v = c.find("main:v", ns)
                if v is None or v.text is None:
                    vals.append("")
                elif t == "s":
                    vals.append(shared[int(v.text)])
                else:
                    vals.append(v.text)
            if any(x.strip() for x in vals):
                rows.append(vals)
        return rows


def score_row_text(row_text: str):
    txt = row_text.lower()
    h = 85 if any(k in txt for k in ["flash", "deep", "submerged", "tunnel", "rapid", "غمر", "جارف", "نفق"]) else (60 if any(k in txt for k in ["flood", "rising", "water", "سيل"]) else 30)
    c = 95 if any(k in txt for k in ["trapped", "drowning", "unconscious", "child", "injured", "victim", "غرق", "محاصر", "طفل"]) else (50 if any(k in txt for k in ["evacuat", "stranded", "عالق"]) else 15)
    e = 95 if any(k in txt for k in ["electric", "power line", "wire", "shock", "transformer", "كهرب", "صعق", "سلك"]) else 20
    w = 80 if any(k in txt for k in ["storm", "heavy", "severe", "عاصفة", "غزير"]) else 45
    d = 80 if any(k in txt for k in ["swift", "current", "blocked", "drift", "تيار", "مغلق"]) else 40
    return compute_priority_and_dispatch_plan(h, c, e, w, d, lat=31.9539, lon=35.9106)


if __name__ == "__main__":
    if not os.path.exists(XLSX_PATH):
        print("Excel file not found at:", XLSX_PATH)
        raise SystemExit(1)

    t0 = time.perf_counter()
    rows = read_xlsx_rows(XLSX_PATH)
    headers, data_rows = rows[0], rows[1:]
    levels = Counter()
    drone_needed = 0

    for r in data_rows:
        res = score_row_text(" ".join(r))
        levels[res["priority_level"]] += 1
        if res["drone_required"]:
            drone_needed += 1

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print("=== AERQON JO — Quantitative Evaluation on Wissam's Synthetic Dataset ===")
    print(f"Columns ({len(headers)}): {headers}")
    print(f"Total Scenarios Evaluated: {len(data_rows)}")
    print(f"Total Runtime: {elapsed_ms:.1f} ms ({elapsed_ms/max(1,len(data_rows)):.2f} ms/scenario)")
    print(f"Drone Survey Triggered (Score >= 60): {drone_needed}/{len(data_rows)} ({100*drone_needed/max(1,len(data_rows)):.1f}%)")
    print("Priority Distribution:")
    for lvl, cnt in levels.most_common():
        print(f"  - {lvl}: {cnt} ({100*cnt/max(1,len(data_rows)):.1f}%)")