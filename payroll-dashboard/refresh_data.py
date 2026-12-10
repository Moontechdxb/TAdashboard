#!/usr/bin/env python3
"""Refresh data.js from the Google Sheet (READ-ONLY).

Usage:
  pip install google-api-python-client google-auth
  # credentials: a service account (share the sheet with it as Viewer) or user ADC
  export GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json
  python3 refresh_data.py                  # fetch live, rewrite data.js
  python3 refresh_data.py --from-json f    # parse a saved Sheets API values response (for testing)

Only the scope https://www.googleapis.com/auth/spreadsheets.readonly is requested.
The script aborts (leaving the old data.js untouched, so the dashboard keeps showing the
previous refresh time) if headers are missing, a non-AED amount appears, or counts look wrong.
"""
import argparse, datetime, json, re, sys, pathlib

SHEET_ID = "1UzjMNlFuJqDSUbr5oMfGYx8Z3vEnFVLJQ8Fg5qUskCM"
TAB = "Payroll Sheet Consolidated"
HEADERS = ["Employee ID", "Name", "Title", "Legal Contract Entity", "Hire Category", "Cost Centre",
           "Moon Departments", "Department", "Contract Type", "Status", "Joining Date", "Last working Date", "Branch"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
OUT = pathlib.Path(__file__).with_name("data.js")


def amount(cell):
    s = (cell or "").strip()
    if not s:
        return 0
    m = re.match(r"^(-?)\s*([A-Za-z]*)\s*(-?)\s*([\d,]+(?:\.\d+)?)$", s)
    if not m:
        raise ValueError(f"unparseable amount {cell!r}")
    cur = m.group(2).upper()
    if cur != "AED":
        raise ValueError(f"non-AED / unmarked amount {cell!r}: refusing to add mixed currencies")
    v = float(m.group(4).replace(",", ""))
    return int(round(-v if (m.group(1) or m.group(3)) else v))


def parse(values):
    hdr_i = next(i for i, r in enumerate(values) if r and r[0].strip() == "Employee ID")
    hdr = [h.replace("\n", " ").strip() for h in values[hdr_i]]
    col = {h: i for i, h in enumerate(hdr)}
    need = HEADERS + [f"{m} 2026" for m in MONTHS] + ["Office Location"]
    missing = [h for h in need if h not in col]
    if missing:
        raise SystemExit(f"Header(s) missing, aborting: {missing}")
    rows = []
    for n, r in enumerate(values[hdr_i + 1:], start=hdr_i + 2):
        r = list(r) + [""] * (len(hdr) - len(r))
        if len(r) and not r[col["Employee ID"]].strip() and not r[col["Name"]].strip():
            continue                        # blank / helper rows
        if r[col["Employee ID"]].strip() in ("#N/A",) or not r[col["Status"]].strip():
            continue                        # '#N/A' helper formulas, stray notes
        rows.append([n] + [r[col[h]].strip() for h in HEADERS[:-1]] + [r[col["Branch"]].strip()]
                    + [amount(r[col[f"{m} 2026"]]) for m in MONTHS] + [r[col["Office Location"]].strip()])
    return rows


def fetch():
    from googleapiclient.discovery import build
    import google.auth
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    vals = svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB}'!A1:Z2000",
                                           valueRenderOption="FORMATTED_VALUE").execute().get("values", [])
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    mod = drive.files().get(fileId=SHEET_ID, fields="modifiedTime").execute()["modifiedTime"]
    return vals, mod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-json")
    a = ap.parse_args()
    if a.from_json:
        vals = json.load(open(a.from_json))["values"]
        mod = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        vals, mod = fetch()
    rows = parse(vals)
    if len(rows) < 50:
        raise SystemExit(f"Only {len(rows)} rows parsed - aborting without overwriting data.js")
    total = sum(sum(r[14:26]) for r in rows)
    meta = dict(sheetId=SHEET_ID, sheetTitle="FIN Payroll Report 2026", tab=TAB,
                range=f"A3:Z{rows[-1][0]}", fetchedAt=datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                sourceModifiedAt=mod, sourceModifiedBy="sheet metadata (Drive)", currencyInSource="AED",
                control=dict(rows=len(rows), activeRows=sum(1 for r in rows if r[10] == "Active"), totalAED=total),
                excludedSourceRows="Title/header rows and blank, '#N/A' helper and stray-note rows below the data")
    body = "window.PAYROLL_DATA = {\nmeta: " + json.dumps(meta) + ",\nrows: [\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]};\n"
    OUT.write_text(body, encoding="utf-8")
    print(f"data.js rewritten: {len(rows)} rows, AED {total:,}, active {meta['control']['activeRows']}")


if __name__ == "__main__":
    main()
