#!/usr/bin/env python3
"""
Rolling 3-month revenue analysis per client, sourced from a Metabase public query.

Usage
-----
  # Fetch live from Metabase:
  python analyze_facilities.py --metabase-url https://your-metabase.com

  # Use a local JSON export (Metabase > Download > JSON):
  python analyze_facilities.py --input-json path/to/export.json

  # Override auto-detected column names:
  python analyze_facilities.py --metabase-url ... \\
      --facility-col "Facility ID" --date-col "Month" --revenue-col "Revenue"

Output: console table + data/facility_revenue_rolling.csv
"""

import argparse
import csv
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv

load_dotenv()

# ── Client → Facility ID mapping ──────────────────────────────────────────────
CLIENTS: Dict[str, List[int]] = {
    "Clínica Diagonal":                          [160],
    "Consorci Sanitari del Maresme":             [106, 231],
    "Corporació de Salut Maresme i la Selva":    [69, 99, 247, 294, 295, 296, 297],
    "Hospitalàries Martorell":                   [164],
    "Institut Català de la Retina":              [171],
    "Hospitalàries Barcelona":                   [163],
    "Cerba Internacional":                       [259],
    "Colisée":                                   [236, 235, 200, 199, 198, 197, 196,
                                                  194, 193, 192, 174, 170, 162, 161],
    "Mutuam":                                    [53, 54, 55, 70, 74, 77, 186,
                                                  207, 242, 298, 332],
}

FACILITY_TO_CLIENT: Dict[int, str] = {
    fid: client for client, fids in CLIENTS.items() for fid in fids
}

METABASE_PUBLIC_UUID = "gFgtXUG7U5el64yU9-41w"

# ── Rolling window config ──────────────────────────────────────────────────────
# One column per month Apr 2025 → May 2026 (14 windows).
# Each value = average of that month + the 2 preceding months.
# We therefore need raw data from Feb 2025 onwards.
_YM = Tuple[int, int]


def _months_range(start: _YM, end: _YM) -> List[_YM]:
    result, (y, m) = [], start
    while (y, m) <= end:
        result.append((y, m))
        m = m % 12 + 1
        if m == 1:
            y += 1
    return result


WINDOW_LABELS = _months_range((2025, 4), (2026, 5))   # 14 column headers
DATA_NEEDED_FROM: _YM = (2025, 2)                       # earliest month required


# ── Metabase fetch ─────────────────────────────────────────────────────────────

def fetch_public_card(base_url: str, uuid: str) -> List[dict]:
    """Call the Metabase public card JSON endpoint; return list of row dicts."""
    url = f"{base_url.rstrip('/')}/api/public/card/{uuid}/query/json"
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list):
        return data
    # Some Metabase versions wrap rows under data.rows + data.cols
    if isinstance(data, dict) and "data" in data:
        inner = data["data"]
        cols = [c["name"] for c in inner.get("cols", [])]
        return [dict(zip(cols, row)) for row in inner.get("rows", [])]
    raise ValueError(f"Unrecognised Metabase response shape: {list(data.keys())}")


# ── Column auto-detection ──────────────────────────────────────────────────────

_FACILITY_HINTS = ["facility_id", "facility id", "facilityid", "id_facility", "facility"]
_DATE_HINTS     = ["month", "date", "mes", "fecha", "periodo", "period"]
_REVENUE_HINTS  = ["revenue", "importe", "amount", "total", "ingreso", "net", "billing"]


def _first_match(keys: List[str], hints: List[str]) -> Optional[str]:
    lower = {k.lower(): k for k in keys}
    for h in hints:
        if h in lower:
            return lower[h]
    # partial match fallback
    for h in hints:
        for lk, k in lower.items():
            if h in lk:
                return k
    return None


def detect_columns(rows: List[dict]) -> Tuple[str, str, str]:
    if not rows:
        raise ValueError("Empty result — cannot detect column names")
    keys = list(rows[0].keys())
    print(f"Columns in query result: {keys}")
    fc = _first_match(keys, _FACILITY_HINTS)
    dc = _first_match(keys, _DATE_HINTS)
    rc = _first_match(keys, _REVENUE_HINTS)
    missing = [name for name, val in [("facility", fc), ("date", dc), ("revenue", rc)] if not val]
    if missing:
        print(f"\nCould not auto-detect columns: {missing}")
        print("Re-run with --facility-col / --date-col / --revenue-col")
        sys.exit(1)
    print(f"Auto-detected  facility={fc!r}  date={dc!r}  revenue={rc!r}")
    return fc, dc, rc  # type: ignore[return-value]


# ── Date parsing ───────────────────────────────────────────────────────────────

def parse_ym(val) -> Optional[_YM]:
    if val is None:
        return None
    if isinstance(val, (date, datetime)):
        return val.year, val.month
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d", "%d/%m/%Y", "%Y-%m"):
        try:
            d = datetime.strptime(s[:len(fmt)], fmt)
            return d.year, d.month
        except ValueError:
            continue
    # bare "2025-04" that didn't match "%Y-%m" due to length issues
    if len(s) >= 7 and s[4] in "-/":
        try:
            return int(s[:4]), int(s[5:7])
        except ValueError:
            pass
    return None


# ── Revenue aggregation ────────────────────────────────────────────────────────

def build_monthly_revenue(
    rows: List[dict], facility_col: str, date_col: str, revenue_col: str
) -> Dict[str, Dict[_YM, float]]:
    """Sum revenue per (client, year-month) for months we need."""
    totals: Dict[str, Dict[_YM, float]] = {c: defaultdict(float) for c in CLIENTS}
    bad_fid = bad_date = 0

    for row in rows:
        try:
            fid = int(row[facility_col])
        except (TypeError, ValueError, KeyError):
            bad_fid += 1
            continue

        client = FACILITY_TO_CLIENT.get(fid)
        if client is None:
            continue

        ym = parse_ym(row.get(date_col))
        if ym is None or ym < DATA_NEEDED_FROM or ym > WINDOW_LABELS[-1]:
            bad_date += 1 if ym is not None and fid in FACILITY_TO_CLIENT else 0
            continue

        try:
            amount = float(row.get(revenue_col) or 0)
        except (TypeError, ValueError):
            amount = 0.0

        totals[client][ym] += amount

    if bad_fid:
        print(f"  Skipped {bad_fid} rows with unparseable facility ID")
    if bad_date:
        print(f"  Skipped {bad_date} relevant rows with out-of-range dates")
    return totals


def rolling_avg(monthly: Dict[_YM, float], window_end: _YM) -> Optional[float]:
    """3-month average ending at window_end. Returns None if all three months are zero."""
    ye, me = window_end
    window: List[_YM] = []
    for offset in (2, 1, 0):
        m = me - offset
        y = ye
        while m <= 0:
            m += 12
            y -= 1
        window.append((y, m))
    values = [monthly.get(ym, 0.0) for ym in window]
    return None if all(v == 0.0 for v in values) else sum(values) / 3


# ── Output ─────────────────────────────────────────────────────────────────────

def _fmt_month(ym: _YM) -> str:
    return date(ym[0], ym[1], 1).strftime("%b %Y")


def print_table(results: Dict[str, List[Optional[float]]]):
    col_headers = [_fmt_month(ym) for ym in WINDOW_LABELS]
    client_width = max(len(c) for c in list(results) + ["Client"])
    num_width = 12

    header = f"{'Client':<{client_width}}" + "".join(f"  {h:>{num_width}}" for h in col_headers)
    print("\n" + header)
    print("─" * len(header))
    for client, avgs in results.items():
        cells = "".join(
            f"  {f'{v:,.0f}':>{num_width}}" if v is not None else f"  {'—':>{num_width}}"
            for v in avgs
        )
        print(f"{client:<{client_width}}{cells}")


def save_csv(results: Dict[str, List[Optional[float]]], path: str):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Client"] + [_fmt_month(ym) for ym in WINDOW_LABELS])
        for client, avgs in results.items():
            w.writerow([client] + [f"{v:.2f}" if v is not None else "" for v in avgs])
    print(f"\nSaved → {path}")


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Rolling 3-month revenue per client from Metabase",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--metabase-url", default=os.getenv("METABASE_URL", ""),
                        help="Metabase base URL (or set METABASE_URL env var)")
    parser.add_argument("--input-json", default=None,
                        help="Local JSON file to use instead of fetching from Metabase")
    parser.add_argument("--facility-col", default=None, help="Column name for facility ID")
    parser.add_argument("--date-col", default=None, help="Column name for month/date")
    parser.add_argument("--revenue-col", default=None, help="Column name for revenue amount")
    parser.add_argument("--output", default="data/facility_revenue_rolling.csv",
                        help="Output CSV path (default: data/facility_revenue_rolling.csv)")
    args = parser.parse_args()

    # Load rows
    if args.input_json:
        with open(args.input_json) as f:
            raw = json.load(f)
        rows: List[dict] = raw if isinstance(raw, list) else raw.get("rows", raw)
        print(f"Loaded {len(rows)} rows from {args.input_json}")
    else:
        if not args.metabase_url:
            print("Error: provide --metabase-url or set METABASE_URL in .env")
            sys.exit(1)
        print(f"Fetching query {METABASE_PUBLIC_UUID} …")
        rows = fetch_public_card(args.metabase_url, METABASE_PUBLIC_UUID)
        print(f"Fetched {len(rows)} rows")

    # Resolve columns
    fc = args.facility_col
    dc = args.date_col
    rc = args.revenue_col
    if not all([fc, dc, rc]):
        fc, dc, rc = detect_columns(rows)

    # Compute
    monthly = build_monthly_revenue(rows, fc, dc, rc)
    results = {
        client: [rolling_avg(monthly[client], ym) for ym in WINDOW_LABELS]
        for client in CLIENTS
    }

    print_table(results)
    save_csv(results, args.output)


if __name__ == "__main__":
    main()
