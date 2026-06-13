"""
discover_crossref_urls_enhanced.py
----------------------------------
Discover article DOIs/URLs for a journal within a date range using the Crossref API,
and export a CSV with richer metadata for downstream filtering.

Outputs columns:
  doi, url, title, container_title, year, issued_date, type, volume, issue, publisher, subjects

Examples:
  # MISQ by ISSN (preferred) with has-abstract filter
  python discover_crossref_urls_enhanced.py \
    --issn 2162-9730 --issn 0276-7783 \
    --from 2015-01-01 --until 2025-08-22 \
    --out urls_misq_2015_2025_meta.csv \
    --has-abstract \
    --mailto you@yourorg.com

  # By exact container-title (journal name)
  python discover_crossref_urls_enhanced.py \
    --journal "MIS Quarterly" \
    --from 2015-01-01 --until 2025-08-22 \
    --out urls_misq_2015_2025_meta.csv
"""

import argparse
import csv
import re
import time
from typing import Dict, Any, Iterable, Optional, List, Tuple

import requests

API = "https://api.crossref.org/works"

def build_headers(mailer: Optional[str]) -> Dict[str, str]:
    ua = f"ai-journal-parser/1.1 (mailto:{mailer})" if mailer else "ai-journal-parser/1.1"
    return {"User-Agent": ua}

def fetch_chunk(params: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
    r = requests.get(API, params=params, headers=headers, timeout=40)
    r.raise_for_status()
    return r.json()

def issued_to_year_and_date(issued: Any) -> Tuple[Optional[int], Optional[str]]:
    try:
        parts = issued.get("date-parts", [[]])[0]
        y = int(parts[0])
        if len(parts) >= 3:
            return y, f"{parts[0]:04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
        if len(parts) == 2:
            return y, f"{parts[0]:04d}-{int(parts[1]):02d}-01"
        return y, f"{parts[0]:04d}-01-01"
    except Exception:
        return None, None

def clean_list(val: Any) -> str:
    if not val:
        return ""
    if isinstance(val, list):
        flat: List[str] = []
        for x in val:
            if isinstance(x, list):
                flat.extend([str(y) for y in x])
            else:
                flat.append(str(x))
        # dedupe preserving order
        seen = set()
        out = []
        for x in flat:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return "; ".join(out)
    return str(val)

def iter_items(journal: Optional[str], issns: List[str], date_from: str, date_until: str, rows: int, headers: Dict[str, str], add_has_abstract: bool) -> Iterable[Dict[str, Any]]:
    cursor = "*"
    filters = [
        f"from-pub-date:{date_from}",
        f"until-pub-date:{date_until}",
        "type:journal-article"
    ]
    for issn in issns:
        filters.append(f"issn:{issn}")
    if add_has_abstract:
        filters.append("has-abstract:true")

    seen_dois = set()
    while True:
        params: Dict[str, Any] = {
            "filter": ",".join(filters),
            "cursor": cursor,
            "rows": rows,
            "select": "DOI,URL,container-title,title,issued,type,volume,issue,publisher,subject",
            "sort": "issued",
            "order": "asc"
        }
        if journal:
            params["query.container-title"] = journal

        data = fetch_chunk(params, headers)
        msg = data.get("message", {})
        items = msg.get("items", [])
        if not items:
            break
        for it in items:
            doi = it.get("DOI")
            if not doi or doi in seen_dois:
                continue
            seen_dois.add(doi)
            yield it
        cursor = msg.get("next-cursor")
        if not cursor:
            break
        time.sleep(0.1)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", help='Journal name, e.g., "MIS Quarterly"')
    ap.add_argument("--issn", action="append", default=[], help="ISSN filter (repeatable). Example: --issn 2162-9730 --issn 0276-7783")
    ap.add_argument("--from", dest="date_from", required=True, help="Start date YYYY-MM-DD")
    ap.add_argument("--until", dest="date_until", required=True, help="End date YYYY-MM-DD")
    ap.add_argument("--out", required=True, help="Output CSV path")
    ap.add_argument("--rows", type=int, default=200, help="Rows per page (max 2000; 200 is safe)")
    ap.add_argument("--mailto", default=None, help="Email for Crossref User-Agent (recommended)")
    ap.add_argument("--limit", type=int, default=None, help="Stop after N records (testing)")
    ap.add_argument("--has-abstract", action="store_true", help="Apply Crossref filter has-abstract:true")
    ap.add_argument("--title-exclude-regex", default=None, help='Regex to exclude by title, e.g., "(Editor|Editorial|Introduction to the Special Issue|Book Review|Retraction|Erratum|Correction|Commentary|Response|Reply|Letter to the Editor)"')
    args = ap.parse_args()

    if not args.journal and not args.issn:
        ap.error("Provide --journal and/or at least one --issn")

    headers = build_headers(args.mailto)
    compiled_excl = re.compile(args.title_exclude_regex, re.IGNORECASE) if args.title_exclude_regex else None

    cols = ["doi","url","title","container_title","year","issued_date","type","volume","issue","publisher","subjects"]
    count = 0
    skipped = 0

    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for it in iter_items(args.journal, args.issn, args.date_from, args.date_until, args.rows, headers, args.has_abstract):
            doi = it.get("DOI", "")
            url = it.get("URL") or (f"https://doi.org/{doi}" if doi else "")
            title_field = it.get("title") or []
            title = title_field[0] if isinstance(title_field, list) and title_field else (title_field if isinstance(title_field, str) else "")
            ctitle_field = it.get("container-title") or []
            container_title = ctitle_field[0] if isinstance(ctitle_field, list) and ctitle_field else (ctitle_field if isinstance(ctitle_field, str) else "")
            year, issued_date = issued_to_year_and_date(it.get("issued", {}))
            typ = it.get("type", "")
            volume = it.get("volume", "")
            issue = it.get("issue", "")
            publisher = it.get("publisher", "")
            subjects = clean_list(it.get("subject", []))

            if compiled_excl and title and compiled_excl.search(title):
                skipped += 1
                continue

            w.writerow([doi, url, title, container_title, year, issued_date, typ, volume, issue, publisher, subjects])
            count += 1
            if args.limit and count >= args.limit:
                break

    print(f"Wrote {count} rows to {args.out}" + (f" (skipped {skipped} by title regex)" if skipped else ""))

if __name__ == "__main__":
    main()
