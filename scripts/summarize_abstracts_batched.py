from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import hashlib
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
from pydantic import BaseModel, Field, ValidationError

# Config / Schema

OPENAI_MODEL_DEFAULT = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

class Summary(BaseModel):
    bg: Optional[str] = None
    rq: Optional[str] = None
    data_methods: Optional[str] = None
    results: Optional[str] = None
    implications: Optional[str] = None
    ai_related: bool
    ai_evidence_terms: List[str] = Field(default_factory=list, min_length=0)
    llm_related: bool
    confidence: float = Field(default=0.7, ge=0, le=1)
    flags: List[str] = Field(default_factory=list, min_length=0)

PROMPT_HEADER = """You are a precise research assistant.

Your job: For EACH item below, extract a structured summary strictly following the SCHEMA.
- Return a single VALID JSON ARRAY of length N (one object per item) and nothing else.
- Each object MUST include the original "row_id".
- Be concise; each text field ≤ 500 chars.
- If information is missing in the abstract, use null. Do NOT invent data.
- HOWEVER, if the abstract contains a sentence that implicitly states the aim (e.g., starts with "we investigate", "we examine", "this study tests", or is phrased as a question), USE THAT as rq instead of null. You may lightly trim but do not invent new details.
- Set ai_related/llm_related = true only if clearly indicated in the text.
- Put exact phrases that justify AI tags into ai_evidence_terms (list of strings).

Field definitions (per object):
- bg (background): 1–2 sentences of context/motivation.
- rq (research question): the main question/aim (1 sentence). Prefer an explicit or implied question/aim if present.
- data_methods: data (source, sample, period) + main methods/design.
- results: key findings (1–3 points in one short paragraph).
- implications: managerial/policy/theory implications (1–2 sentences).
- ai_related: true if AI/ML/LLM is a substantive topic or core method.
- ai_evidence_terms: exact phrases from the input that justify ai_related.
- llm_related: true only if LLM/transformers (GPT, BERT, ChatGPT, LLaMA, etc.) are mentioned.
- confidence: your overall confidence 0–1.
- flags: problems like "too_short", "no_results_found".

SCHEMA (JSON object per item):
{{"row_id": integer, "bg": string|null, "rq": string|null, "data_methods": string|null, "results": string|null,
  "implications": string|null, "ai_related": boolean, "ai_evidence_terms": string[],
  "llm_related": boolean, "confidence": number, "flags": string[]}}

Return a JSON ARRAY of these objects and nothing else.

ITEMS:
"""

SELF_CHECK_PROMPT = """You are validating JSON extractions. Return a JSON ARRAY with SAME length and SAME row_ids.
Fix issues conservatively; do not add facts that aren't in the abstract.

Rules:
- If ai_related=true, ensure ai_evidence_terms is non-empty and uses phrases from input text.
- If llm_related=true, abstract must include LLM/transformer cues (GPT, BERT, ChatGPT, LLaMA, transformer, etc.).
- Keep fields concise; if clearly missing, set null; add flags when appropriate.

SCHEMA (per object):
{{"row_id": integer, "bg": string|null, "rq": string|null, "data_methods": string|null, "results": string|null,
  "implications": string|null, "ai_related": boolean, "ai_evidence_terms": string[],
  "llm_related": boolean, "confidence": number, "flags": string[]}}

INPUT JSON ARRAY:
{json_payload}

ABSTRACTS (row_id → abstract text):
{abstract_map}
"""

AI_TERMS = re.compile(
    r'\b(artificial intelligence|machine learning|deep learning|neural (?:net|network)s?|'
    r'transformer|bert|gpt|chatgpt|llama|foundation model|large language model|llm)s?\b',
    re.I
)
LLM_TERMS = re.compile(
    r'\b(transformer|bert|gpt(?:-\d+)?|chatgpt|llama|roberta|t5|mistral|llm|large language model)\b',
    re.I
)

# Utilities 

def detect_ai_terms(text: str) -> List[str]:
    return sorted({m.group(0) for m in AI_TERMS.finditer(text or "")})

def detect_llm_terms(text: str) -> bool:
    return bool(LLM_TERMS.search(text or ""))

def candidate_rq_from_text(text: str) -> Optional[str]:
    for sent in re.split(r'(?<=[.!?])\s+', text or ""):
        s = sent.strip()
        if not s:
            continue
        if s.endswith('?') or re.search(r'\b(we|this study|this paper)\s+(examine|investigate|study|ask|test)\b', s, re.I):
            return s[:300]
    return None

def extract_json(text: str) -> str:
    if not text:
        return "[]"
    m = re.search(r'\[.*\]', text, flags=re.S)
    if m:
        return m.group(0)
    m2 = re.search(r'\{.*\}', text, flags=re.S)
    if m2:
        return "[" + m2.group(0) + "]"
    return "[]"

def chunked(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i+n]

def batch_cache_key(items: List[Dict[str,Any]]) -> str:
    # hash on concatenated DOI + abstract to reuse cache if re-run
    m = hashlib.sha1()
    for it in items:
        m.update((it.get("doi","") + "||" + (it.get("abstract","") or "")).encode("utf-8"))
    return m.hexdigest()

def log_openai_usage(model: str, usage: Dict[str,int]):
    os.makedirs("data", exist_ok=True)
    p = "data/openai_usage_log.csv"
    new = not os.path.exists(p)
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["ts","model","prompt_tokens","completion_tokens","total_tokens"])
        w.writerow([int(time.time()), model, usage.get("prompt_tokens",0),
                    usage.get("completion_tokens",0), usage.get("total_tokens",0)])

def load_table(path: str) -> pd.DataFrame:
    ext = os.path.splitext(path)[1].lower()
    if ext in [".xlsx", ".xls"]:
        return pd.read_excel(path)
    return pd.read_csv(path)

# OpenAI Calls 

def call_openai(prompt: str, model: str, max_tokens: int = 800) -> Tuple[str, Dict[str,int]]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type":"application/json"}
    payload = {
        "model": model or OPENAI_MODEL_DEFAULT,
        "temperature": 0.1,
        "max_tokens": max_tokens,  # keep outputs short
        # Avoid forcing json_object
        "messages": [
            {"role":"system","content":"You are a careful research assistant. Reply with VALID JSON ONLY."},
            {"role":"user","content": prompt}
        ]
    }
    r = requests.post(url, headers=headers, json=payload, timeout=60)
    r.raise_for_status()
    j = r.json()
    usage = j.get("usage", {})
    log_openai_usage(payload["model"], usage)
    return j["choices"][0]["message"]["content"].strip(), usage

# Core Batch Logic 

def build_batch_prompt(items: List[Dict[str,Any]]) -> str:
    lines = [PROMPT_HEADER]
    for i, it in enumerate(items, start=1):
        text_for_rules = " ".join([it.get("title",""), it.get("abstract",""), it.get("keywords","")])
        matched_terms = detect_ai_terms(text_for_rules)
        rq_cand = candidate_rq_from_text(it.get("abstract",""))
        lines.append(
            f"""{i}) row_id: {it["row_id"]}
Title: {json.dumps((it.get("title") or "")[:800], ensure_ascii=False)}
Abstract: {json.dumps((it.get("abstract") or "")[:5000], ensure_ascii=False)}
Keywords: {json.dumps((it.get("keywords") or "")[:800], ensure_ascii=False)}
Hints: pre_ai_hint={(bool(matched_terms))}, matched_terms={json.dumps(matched_terms, ensure_ascii=False)}, candidate_rq={json.dumps(rq_cand, ensure_ascii=False) if rq_cand else "null"}"""
        )
    return "\n\n".join(lines)

def validate_and_fix(records: List[Dict[str,Any]], raw_items: List[Dict[str,Any]]) -> List[Dict[str,Any]]:
    out: List[Dict[str,Any]] = []
    for src, raw in zip(records, raw_items):
        try:
            s = Summary(**raw)
        except (ValidationError, TypeError, ValueError, json.JSONDecodeError):
            t, a, k = src["title"], src["abstract"], src.get("keywords","")
            terms = detect_ai_terms(" ".join([t,a,k]))
            s = Summary(
                bg=None, rq=candidate_rq_from_text(a), data_methods=None, results=None, implications=None,
                ai_related=bool(terms), ai_evidence_terms=terms,
                llm_related=detect_llm_terms(" ".join([t,a,k])),
                confidence=0.4, flags=["json_parse_error"]
            )

        flags = list(s.flags)
        # Heuristics / consistency
        if s.ai_related and not s.ai_evidence_terms:
            s.ai_evidence_terms = detect_ai_terms(" ".join([src["title"], src["abstract"], src.get("keywords","")]))
        if not src["abstract"] or len(str(src["abstract"]).split()) < 40:
            flags.append("too_short")
        if s.rq and len(s.rq) > 300:
            flags.append("rq_long")
        if s.llm_related is False and detect_llm_terms(" ".join([src["title"], src["abstract"], src.get("keywords","")])):
            s.llm_related = True

        out.append({
            "row_id": src["row_id"],
            "bg": s.bg, "rq": s.rq, "data_methods": s.data_methods,
            "results": s.results, "implications": s.implications,
            "ai_related": s.ai_related,
            "ai_evidence_terms": "; ".join(s.ai_evidence_terms),
            "llm_related": s.llm_related,
            "confidence": s.confidence,
            "flags": "; ".join(sorted(set(flags))),
            # passthrough
            "title": src["title"], "abstract": src["abstract"], "keyword": src.get("keywords",""), "DOI": src.get("doi","")
        })
    return out

def risky_rows_mask(row_dicts: List[Dict[str,Any]]) -> List[bool]:
    mask = []
    for r in row_dicts:
        flags = r.get("flags","")
        ai_rel = bool(r.get("ai_related", False))
        ai_ev = r.get("ai_evidence_terms","").strip()
        llm_rel = bool(r.get("llm_related", False))
        has_llm_cue = detect_llm_terms(" ".join([r.get("title",""), r.get("abstract",""), r.get("keyword","")]))
        risky = ("json_parse_error" in flags) or (ai_rel and not ai_ev) or (llm_rel and not has_llm_cue)
        mask.append(risky)
    return mask

def self_check_batch(model: str, items: List[Dict[str,Any]], originals: Dict[int,str]) -> List[Dict[str,Any]]:
    payload = json.dumps(items, ensure_ascii=False)
    abstract_map = {it["row_id"]: originals.get(it["row_id"], "") for it in items}
    prompt = SELF_CHECK_PROMPT.format(json_payload=payload, abstract_map=json.dumps(abstract_map, ensure_ascii=False))
    raw, _ = call_openai(prompt, model=model, max_tokens=600)
    try:
        arr = json.loads(extract_json(raw))
        if isinstance(arr, list):
            return arr
    except Exception:
        pass
    return items  # fallback unchanged

def process_batch(batch: List[Dict[str,Any]], model: str, cache_dir: str, self_check_mode: str, sleep: float) -> Tuple[List[Dict[str,Any]], Dict[str,Any]]:
    ck = batch_cache_key(batch)
    cache_path = os.path.join(cache_dir, f"{ck}.json")
    attempts = 0
    from_cache = False

    if os.path.exists(cache_path):
        txt = open(cache_path, "r", encoding="utf-8").read()
        raw = json.loads(txt)["raw"]
        from_cache = True
        usage = {}
    else:
        prompt = build_batch_prompt(batch)
        # rough output cap: ~220 tokens per item
        max_tokens = min(1000 + 220*len(batch), 6000)
        for j in range(3):
            attempts += 1
            try:
                raw, usage = call_openai(prompt, model=model, max_tokens=max_tokens)
                break
            except Exception:
                if j == 2:
                    raise
                time.sleep(1.0 * (j+1))
        os.makedirs(cache_dir, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"raw": raw}, ensure_ascii=False))

    data = json.loads(extract_json(raw))
    if not isinstance(data, list):
        data = [data]
    by_id = {int(it.get("row_id", -1)): it for it in data if isinstance(it, dict)}
    ordered_raw = [by_id.get(r["row_id"], {}) for r in batch]
    records = validate_and_fix(batch, ordered_raw)

    # self-check: "risky" rows only (default) to keep costs low
    if self_check_mode != "none":
        originals = {r["row_id"]: r["abstract"] for r in batch}
        if self_check_mode == "all":
            to_fix_idx = list(range(len(records)))
        else:  # risky only
            mask = risky_rows_mask(records)
            to_fix_idx = [i for i, m in enumerate(mask) if m]
        if to_fix_idx:
            subset = [{"row_id": records[i]["row_id"], **{k:v for k,v in records[i].items() if k in
                      ["bg","rq","data_methods","results","implications","ai_related","ai_evidence_terms","llm_related","confidence","flags"]}} for i in to_fix_idx]
            corrected = self_check_batch(model, subset, originals)
            fixed_by_id = {int(x.get("row_id",-1)): x for x in corrected if isinstance(x, dict)}
            for i in to_fix_idx:
                rid = records[i]["row_id"]
                fix = fixed_by_id.get(rid)
                if fix:
                    try:
                        s = Summary(**{k: fix.get(k, records[i].get(k)) for k in Summary.model_fields.keys()})
                        records[i].update({
                            "bg": s.bg, "rq": s.rq, "data_methods": s.data_methods, "results": s.results,
                            "implications": s.implications, "ai_related": s.ai_related,
                            "ai_evidence_terms": "; ".join(s.ai_evidence_terms),
                            "llm_related": s.llm_related, "confidence": s.confidence,
                            "flags": "; ".join(sorted(set(s.flags)))
                        })
                    except Exception:
                        pass

    time.sleep(sleep)
    ev = {"attempts": attempts, "cache": from_cache, "batch_size": len(batch), "model": model}
    return records, ev

# Main 

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="in_csv", required=True, help="Input CSV/XLSX with at least title, abstract (keywords optional)")
    ap.add_argument("--out", dest="out_csv", required=True, help="Output CSV (all original cols + appended fields)")
    ap.add_argument("--out-xlsx", dest="out_xlsx", default=None, help="Optional XLSX output")
    ap.add_argument("--evidence", dest="evidence_jsonl", default=None, help="Optional run metadata jsonl")
    ap.add_argument("--model", default=OPENAI_MODEL_DEFAULT)
    ap.add_argument("--batch-size", type=int, default=8, help="items per request")
    ap.add_argument("--workers", type=int, default=8, help="concurrent batches")
    ap.add_argument("--sleep", type=float, default=0.05)
    ap.add_argument("--self-check", choices=["none","risky","all"], default="risky")
    args = ap.parse_args()

    df = load_table(args.in_csv)
    cols = {c.lower(): c for c in df.columns}
    need = {"title","abstract"}
    if not need.issubset(cols.keys()):
        raise SystemExit(f"Input must contain at least: {need}. Got {list(df.columns)}")

    # keep full original; attach stable row_id for merging
    orig = df.copy()
    orig["row_id"] = range(len(orig))

    rows = []
    for i, r in enumerate(df.to_dict(orient="records")):
        title = str(r.get(cols.get("title"), "") or "")
        abstract = str(r.get(cols.get("abstract"), "") or "")
        keywords = str(r.get(cols.get("keyword",""), "") or "")
        doi = str(r.get(cols.get("doi",""), "") or "")
        rows.append({"row_id": i, "title": title, "abstract": abstract, "keywords": keywords, "doi": doi})

    cache_dir = ".cache/summaries_openai"
    os.makedirs(cache_dir, exist_ok=True)

    all_records: List[Dict[str,Any]] = []
    ev_list: List[Dict[str,Any]] = []

    batches = list(chunked(rows, args.batch_size))
    print(f"Total rows: {len(rows)} | batches: {len(batches)} | batch_size={args.batch_size} | workers={args.workers}")

    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(process_batch, b, args.model, cache_dir, args.self_check, args.sleep) for b in batches]
        done = 0
        for fut in cf.as_completed(futs):
            recs, ev = fut.result()
            all_records.extend(recs)
            ev_list.append(ev)
            done += 1
            if done % 5 == 0 or done == len(batches):
                print(f"Progress: {done}/{len(batches)} batches done...", flush=True)

    # Merge back onto original columns
    all_records.sort(key=lambda x: x["row_id"])
    new_cols = ["row_id","bg","rq","data_methods","results","implications",
                "ai_related","ai_evidence_terms","llm_related","confidence","flags"]
    enriched = pd.DataFrame(all_records)[new_cols]
    final_df = orig.merge(enriched, on="row_id", how="left")
    final_df.drop(columns=["row_id"], inplace=True, errors="ignore")

    # Write outputs
    final_df.to_csv(args.out_csv, index=False, quoting=csv.QUOTE_MINIMAL)
    if args.out_xlsx:
        with pd.ExcelWriter(args.out_xlsx, engine="openpyxl") as w:
            final_df.to_excel(w, index=False, sheet_name="summary")
    if args.evidence_jsonl:
        with open(args.evidence_jsonl, "w", encoding="utf-8") as f:
            for ev in ev_list:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    print(f"Wrote {len(final_df)} rows → {args.out_csv}")
    if args.out_xlsx: print(f"Excel → {args.out_xlsx}")
    if args.evidence_jsonl: print(f"Run evidence → {args.evidence_jsonl}")

if __name__ == "__main__":
    main()
