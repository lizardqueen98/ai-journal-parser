import argparse, concurrent.futures as cf, csv, json, re, time, sys, warnings
from typing import Dict, Any, Tuple, Optional, List
from urllib.parse import parse_qs, urlparse, unquote, quote_plus

import requests, pandas as pd
from utd_html_parser import parse_article_html, to_dict
from tqdm import tqdm
try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except Exception:
    pass


DOI_RE = re.compile(r'10\.\d{4,9}/[-._;()/:A-Za-z0-9]+')

# ---------- helpers ----------

def canonicalize_url(raw_url: str) -> str:
    try:
        url = raw_url.strip()
        m = DOI_RE.search(url)
        if m:
            return f"https://doi.org/{m.group(0)}"
        qs = parse_qs(urlparse(url).query)
        if 'doi' in qs and qs['doi']:
            doi = unquote(qs['doi'][0])
            if DOI_RE.search(doi):
                return f"https://doi.org/{doi}"
        return url
    except Exception:
        return raw_url

def fetch_html(url: str, timeout: float = 25.0):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://doi.org/",
        "Cache-Control": "no-cache",
    }
    resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True, proxies={})
    resp.raise_for_status()
    return (resp.url, resp.text)

# ---------- Crossref fallback ----------

def jats_to_text(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    s = re.sub(r'</?jats:[^>]+>', ' ', s, flags=re.I)
    s = re.sub(r'</?[^>]+>', ' ', s)
    s = ' '.join(s.split())
    return s or None

def fetch_crossref_for_doi(doi: str, mailto: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    url = f"https://api.crossref.org/works/{quote_plus(doi)}"
    ua = f"ai-journal-parser/1.2 (mailto:{mailto})" if mailto else "ai-journal-parser/1.2"
    r = requests.get(url, headers={"User-Agent": ua}, timeout=40, proxies={})
    r.raise_for_status()
    m = r.json().get("message", {})

    # authors
    authors = []
    for a in m.get("author", []) or []:
        name = a.get("name") or " ".join([x for x in [a.get("given"), a.get("family")] if x])
        if name:
            authors.append(name)

    # year
    year = None
    try:
        year = int(m.get("issued", {}).get("date-parts", [[None]])[0][0])
    except Exception:
        pass

    rec = {
        "author": "; ".join(dict.fromkeys(authors)) if authors else None,
        "title": (m.get("title") or [None])[0],
        "year": year,
        "publication": (m.get("container-title") or [None])[0],
        "volume": m.get("volume"),
        "issue": m.get("issue"),
        "DOI": m.get("DOI") or doi,
        "link": m.get("URL") or f"https://doi.org/{doi}",
        "abstract": jats_to_text(m.get("abstract")),
        "keyword": "; ".join(m.get("subject") or []) or None,
        "open_access": "Closed/Unknown",
    }
    ev = {"source": "crossref"}
    return rec, ev

def enrich_open_access_with_unpaywall(rec: Dict[str, Any], email: Optional[str]) -> None:
    if not email:
        return
    doi = rec.get("DOI")
    if not doi:
        return
    u = f"https://api.unpaywall.org/v2/{quote_plus(doi)}"
    try:
        r = requests.get(u, params={"email": email}, timeout=40, proxies={})
        if r.status_code != 200:
            return
        data = r.json()
        labels: List[str] = []
        if data.get("is_oa"):
            labels.append("All Open Access")
        status = (data.get("oa_status") or "").lower()
        if status == "green":
            labels.append("Green Open Access")
        rec["open_access"] = "; ".join(labels) if labels else "Closed/Unknown"
    except Exception:
        pass

def get_unpaywall_best_oa_url(doi: str, email: Optional[str]) -> Optional[str]:
    if not email or not doi:
        return None
    u = f"https://api.unpaywall.org/v2/{quote_plus(doi)}"
    try:
        r = requests.get(u, params={"email": email}, timeout=40, proxies={})
        if r.status_code != 200:
            return None
        j = r.json()
        loc = j.get("best_oa_location") or {}
        return loc.get("url_for_landing_page") or loc.get("url")
    except Exception:
        return None

# ---------- per-row processing ----------

def process_one(row: Dict[str, Any], timeout: float, mailto: Optional[str], unpaywall_email: Optional[str],
                force_crossref_domains: List[str]) -> Tuple[Dict[str, Any], Dict[str, Any], Optional[str]]:
    raw_url = str(row["url"]).strip()
    url = canonicalize_url(raw_url)
    doi_match = DOI_RE.search(url)
    doi = doi_match.group(0) if doi_match else None

    host = urlparse(url).hostname or ""
    if any(host.endswith(d) for d in force_crossref_domains) and doi:
        try:
            rec, ev = fetch_crossref_for_doi(doi, mailto=mailto)
            enrich_open_access_with_unpaywall(rec, unpaywall_email)
            for k, v in row.items():
                if k != "url" and k not in rec:
                    rec[k] = v
            return rec, {"fallback": "crossref", **ev}, None
        except Exception as e:
            return {"link": url, "DOI": doi}, {}, f"{type(e).__name__}: {e}"

    try:
        final_url, html = fetch_html(url, timeout=timeout)
        rec_obj, ev = parse_article_html(html, url=final_url)
        rec = to_dict(rec_obj)
        for k, v in row.items():
            if k != "url" and k not in rec:
                rec[k] = v
        return rec, ev, None
    except Exception as e:
        if doi and unpaywall_email:
            try:
                oa_url = get_unpaywall_best_oa_url(doi, unpaywall_email)
                if oa_url:
                    final_url, html = fetch_html(oa_url, timeout=timeout)
                    rec_obj, ev = parse_article_html(html, url=final_url)
                    rec = to_dict(rec_obj)
                    for k, v in row.items():
                        if k != "url" and k not in rec:
                            rec[k] = v
                    if isinstance(ev, dict):
                        ev["link"] = (ev.get("link") + "; unpaywall_oa") if ev.get("link") else "unpaywall_oa"
                    enrich_open_access_with_unpaywall(rec, unpaywall_email)
                    return rec, ev, None
            except Exception:
                pass

        if doi:
            try:
                rec, ev = fetch_crossref_for_doi(doi, mailto=mailto)
                enrich_open_access_with_unpaywall(rec, unpaywall_email)
                for k, v in row.items():
                    if k != "url" and k not in rec:
                        rec[k] = v
                return rec, {"fallback": "crossref", **ev}, None
            except Exception as e2:
                return {"link": url, "DOI": doi}, {}, f"{type(e2).__name__}: {e2}"

        return {"link": url}, {}, f"{type(e).__name__}: {e}"

# ---------- Excel writer ----------

def write_xlsx(df: pd.DataFrame, path: str, evidence_rows: Optional[List[Dict[str, Any]]] = None,
               sheet_name: str = "parsed"):
    from openpyxl.utils import get_column_letter
    from openpyxl.styles import Alignment

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)
        ws = writer.sheets[sheet_name]
        ws.freeze_panes = "A2"

        width_hint = {
            "author": 30, "title": 60, "year": 8, "publication": 28,
            "volume": 8, "issue": 8, "DOI": 28, "link": 50,
            "abstract": 100, "keyword": 40, "open_access": 28
        }
        cols = list(df.columns)
        for idx, col in enumerate(cols, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width_hint.get(col, 24)

        wrap_cols = {"title", "abstract", "keyword"}
        wrap = Alignment(wrap_text=True, vertical="top")
        for c in wrap_cols.intersection(df.columns):
            ci = cols.index(c) + 1
            for row in ws.iter_rows(min_row=2, min_col=ci, max_col=ci, max_row=ws.max_row):
                for cell in row:
                    cell.alignment = wrap

        if evidence_rows:
            evdf = pd.json_normalize(evidence_rows)
            evdf.to_excel(writer, index=False, sheet_name="evidence")

# ---------- main ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="in_csv", required=True, help="Input CSV with a 'url' column.")
    ap.add_argument("--out", dest="out_csv", required=True, help="Output CSV path.")
    ap.add_argument("--out-xlsx", dest="out_xlsx", default=None, help="Optional Excel .xlsx output path.")
    ap.add_argument("--xlsx-sheet", default="parsed", help="Sheet name for Excel output.")
    ap.add_argument("--xlsx-include-evidence", action="store_true", help="Also write evidence to a second sheet.")

    ap.add_argument("--evidence", dest="evidence_path", default=None, help="Optional JSONL path (always written if provided).")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--timeout", type=float, default=40.0)
    ap.add_argument("--sleep", type=float, default=0.4)
    ap.add_argument("--mailto", default=None, help="Include an email in Crossref User-Agent (recommended).")
    ap.add_argument("--unpaywall-email", default=None, help="Email for Unpaywall OA lookups (optional).")
    ap.add_argument("--force-crossref-domains", default="misq.umn.edu",
                    help="Comma-separated host suffixes to skip HTML and use Crossref directly.")
    args = ap.parse_args()

    df = pd.read_csv(args.in_csv)
    if "url" not in df.columns:
        raise SystemExit("ERROR: input CSV must contain a 'url' column.")
    rows = df.to_dict(orient="records")

    force_domains = [d.strip() for d in (args.force_crossref_domains or "").split(",") if d.strip()]

    out_rows: List[Dict[str, Any]] = []
    evidences: List[Dict[str, Any]] = []

    # -------- progress-enabled worker loop --------

    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = []
        for row in rows:
            futures.append(ex.submit(
                process_one, row, args.timeout, args.mailto, args.unpaywall_email, force_domains
            ))
            time.sleep(args.sleep)

        bar = tqdm(total=len(futures), desc="Parsing", unit="art",
                   dynamic_ncols=True, mininterval=0.5, file=sys.stdout)
        for fut in cf.as_completed(futures):
            try:
                rec, ev, err = fut.result()
            except Exception as e:
                rec, ev, err = {}, {}, f"{type(e).__name__}: {e}"
            if err:
                rec["error"] = err
            out_rows.append(rec)
            if args.evidence_path or args.xlsx_include_evidence:
                evidences.append({"link": rec.get("link"), "evidence": ev, "error": err})
            bar.update(1)
        bar.close()

    # ---------------------------------------------

    canonical_cols = ["author","title","year","publication","volume","issue","DOI","link","abstract","keyword","open_access"]
    out_df = pd.DataFrame(out_rows)
    for c in canonical_cols:
        if c not in out_df.columns:
            out_df[c] = None
    extra_cols = [c for c in out_df.columns if c not in canonical_cols]
    out_df = out_df[canonical_cols + extra_cols]
    out_df.to_csv(args.out_csv, index=False, quoting=csv.QUOTE_MINIMAL)

    if args.evidence_path:
        with open(args.evidence_path, "w", encoding="utf-8") as f:
            for ev in evidences:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    if args.out_xlsx:
        write_xlsx(
            out_df,
            path=args.out_xlsx,
            evidence_rows=evidences if args.xlsx_include_evidence else None,
            sheet_name=args.xlsx_sheet
        )

    print(f"Wrote {len(out_df)} rows to {args.out_csv}")
    if args.out_xlsx:
        print(f"Wrote Excel to {args.out_xlsx}")
    if args.evidence_path:
        print(f"Wrote evidence to {args.evidence_path}")

if __name__ == "__main__":
    main()
