#!/usr/bin/env python3
"""Download Camden Council 'Spend Over 500 GBP' transactions for one financial year.

Source : London Borough of Camden Open Data, dataset 3ixw-qvb8
         https://opendata.camden.gov.uk/Finance/Camden-Council-Spend-Over-500-GBP/3ixw-qvb8
Licence: UK Open Government Licence v3.0
         https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/

Writes data/raw/camden_spend_fy2025_26.csv.gz (the file the pipeline reads).
Usage:  python scripts/download_data.py [--fy 2025/2026]
"""
from __future__ import annotations

import argparse
import gzip
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://opendata.camden.gov.uk/resource/3ixw-qvb8.csv"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fy", default="2025/2026", help="Financial year label, e.g. 2025/2026")
    args = ap.parse_args()
    params = {
        "$where": f"financial_year='{args.fy}'",
        "$order": "unique_identifier",
        "$limit": "200000",
    }
    url = ENDPOINT + "?" + urllib.parse.urlencode(params)
    tag = f"{args.fy[:4]}_{args.fy[-2:]}"  # 2025/2026 -> 2025_26
    out = ROOT / "data" / "raw" / f"camden_spend_fy{tag}.csv.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"GET {url}")
    with urllib.request.urlopen(url, timeout=300) as resp:
        body = resp.read()
    with gzip.open(out, "wb") as fh:
        fh.write(body)
    rows = body.count(b"\n") - 1
    print(f"Wrote {out.relative_to(ROOT)} ({len(body):,} bytes uncompressed, ~{rows:,} lines)")


if __name__ == "__main__":
    main()
