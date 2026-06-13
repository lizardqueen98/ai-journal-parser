import os, re, argparse
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

MILESTONES = {
    "BERT":    pd.Timestamp("2018-10-31"),
    "GPT-3":   pd.Timestamp("2020-06-11"),
    "ChatGPT": pd.Timestamp("2022-11-30"),
    "GPT-4":   pd.Timestamp("2023-03-14"),
    "Llama2":  pd.Timestamp("2023-07-18"),
}

DEFAULT_FILES = [
    "data/summaries/sum_isr.xlsx",
    "data/summaries/sum_misq.xlsx",
    "data/summaries/sum_mksc.xlsx",
    "data/summaries/sum_joc.xlsx",
    "data/summaries/sum_or.xlsx",
    "data/summaries/sum_msom.xlsx",
    "data/summaries/sum_orgsci.xlsx",
    "data/summaries/sum_ms.xlsx",
]

JOURNAL_MAP = {
    "isr": "ISR",
    "misq": "MISQ",
    "mksc": "MKSC",
    "joc": "JOC",
    "or": "OR",
    "msom": "MSOM",
    "orgsci": "ORGSCI",
    "ms": "MS",
}

def file_slug(p):  # e.g., sum_misq.xlsx -> "misq"
    return re.sub(r'^sum_', '', os.path.splitext(os.path.basename(p))[0], flags=re.I)

def to_bool(x):
    if isinstance(x, str):
        return x.strip().lower() in ("true","1","yes","y","t")
    return bool(x)

def parse_bound(freq: str, val: str):
    if val is None:
        return None
    if freq == "M":
        d = pd.to_datetime(val, format="%Y-%m", errors="coerce")
        if pd.isna(d): raise SystemExit("Invalid month bound. Use YYYY-MM.")
        return d.to_period("M").to_timestamp()
    if freq == "Q":
        # allow YYYY or YYYY-Qn
        try:
            return pd.Period(val, freq="Q").to_timestamp()
        except Exception:
            d = pd.to_datetime(str(val), format="%Y", errors="coerce")
            if pd.isna(d): raise SystemExit("Invalid quarter bound. Use YYYY-Q1..Q4 or YYYY.")
            return d.to_period("Q").to_timestamp()
    # yearly
    d = pd.to_datetime(str(val), format="%Y", errors="coerce")
    if pd.isna(d): raise SystemExit("Invalid year bound. Use YYYY.")
    return d.to_period("Y").to_timestamp()

def load_one(path: str, freq: str, conf_thresh: float) -> pd.DataFrame:
    """Return journal×date rows with counts and shares."""
    if not os.path.exists(path):
        print(f"[warn] missing: {path}")
        return pd.DataFrame()

    jslug = file_slug(path).lower()
    journal = JOURNAL_MAP.get(jslug, jslug.upper())

    df = pd.read_excel(path)
    low = {c.lower(): c for c in df.columns}
    df["journal"] = journal

    # flags
    df["ai_related"]  = df[low["ai_related"]].map(to_bool) if "ai_related" in low else False
    df["llm_related"] = df[low["llm_related"]].map(to_bool) if "llm_related" in low else False

    # confidence filter
    conf_col = low.get("confidence")
    conf = pd.to_numeric(df[conf_col], errors="coerce").fillna(0.0) if conf_col else 1.0
    df = df[conf >= conf_thresh].copy()

    # date
    date_col = None
    for cand in ("issued_date","pub_date","publication_date","date"):
        if cand in low: date_col = low[cand]; break
    year_col = low.get("year") or low.get("publication_year")

    if freq == "M":
        if date_col:
            d = pd.to_datetime(df[date_col], errors="coerce")
            df["date"] = d.dt.to_period("M").dt.to_timestamp()
        else:
            df["date"] = pd.NaT
    elif freq == "Q":
        if date_col:
            d = pd.to_datetime(df[date_col], errors="coerce")
            df["date"] = d.dt.to_period("Q").dt.to_timestamp()
        else:
            df["date"] = pd.NaT
    else:  # Y
        if date_col:
            d = pd.to_datetime(df[date_col], errors="coerce")
            df["date"] = d.dt.to_period("Y").dt.to_timestamp()
        elif year_col:
            y = pd.to_numeric(df[year_col], errors="coerce")
            df["date"] = pd.to_datetime(dict(year=y.astype("float").round().astype("Int64"),
                                             month=1, day=1), errors="coerce")
            df["date"] = df["date"].dt.to_period("Y").dt.to_timestamp()
        else:
            df["date"] = pd.NaT

    df = df.dropna(subset=["date"]).copy()
    # per-journal×date counts
    g = (df.groupby(["journal","date"])
           .agg(n=("journal","size"),
                ai_n=("ai_related","sum"),
                llm_n=("llm_related","sum"))
           .reset_index())
    g["ai_share"]  = (g["ai_n"]  / g["n"]).fillna(0.0)
    g["llm_share"] = (g["llm_n"] / g["n"]).fillna(0.0)
    return g

def build_panel(paths, freq, conf_thresh):
    frames = [load_one(p, freq, conf_thresh) for p in paths]
    frames = [f for f in frames if not f.empty]
    if not frames:
        raise SystemExit("No data loaded.")
    panel = pd.concat(frames, ignore_index=True)
    return panel.sort_values(["journal","date"]).reset_index(drop=True)

def group_series(panel: pd.DataFrame, treated_set, avg_mode: str = "mean"):
    panel = panel.copy()
    panel["group"] = np.where(panel["journal"].isin(treated_set), "Treated", "Control")

    if avg_mode == "pooled":
        # pooled shares: sum counts then divide
        agg = (panel.groupby(["group","date"])
                    .agg(n=("n","sum"), ai_n=("ai_n","sum"), llm_n=("llm_n","sum"))
                    .reset_index())
        agg["ai_share"]  = agg["ai_n"]  / agg["n"]
        agg["llm_share"] = agg["llm_n"] / agg["n"]
    else:
        # group-mean of journal shares (like DID trend)
        agg = (panel.groupby(["group","date"])
                    .agg(ai_share=("ai_share","mean"),
                         llm_share=("llm_share","mean"))
                    .reset_index())
        # keep pooled counts for reference
        counts = (panel.groupby(["group","date"])
                        .agg(n=("n","sum"), ai_n=("ai_n","sum"), llm_n=("llm_n","sum"))
                        .reset_index())
        agg = agg.merge(counts, on=["group","date"], how="left")

    return agg.sort_values(["group","date"]).reset_index(drop=True)

def plot_groups(df: pd.DataFrame, outcome: str, freq: str, outpath: Path):
    plt.figure(figsize=(10.5,5))
    for g, sub in df.groupby("group"):
        plt.plot(sub["date"], sub[outcome], label=g)
    # milestones
    for name, d in MILESTONES.items():
        plt.axvline(d, linestyle="--", linewidth=1)
        ymax = plt.ylim()[1]
        plt.text(d, ymax*0.95, name, rotation=90, va="top", ha="right")
    label = "AI share" if outcome=="ai_share" else "LLM share"
    axis = {"M":"Monthly","Q":"Quarterly","Y":"Yearly"}[freq]
    plt.title(f"{label} — Treated vs Control ({axis})")
    plt.ylabel(label)
    plt.xlabel("Date")
    plt.legend()
    plt.tight_layout()
    outpath.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(outpath, dpi=200)
    plt.close()

def parse_args():
    ap = argparse.ArgumentParser("Plot Treated vs Control shares")
    ap.add_argument("--freq", choices=["M","Q","Y","ALL"], default="ALL",
                    help="Frequency (ALL runs M,Q,Y).")
    ap.add_argument("--treated", default="ISR,MISQ",
                    help="Comma-separated journal codes that are treated (e.g., ISR,MISQ)")
    ap.add_argument("--paths", nargs="*", help="Override XLSX list (defaults include MS)")
    ap.add_argument("--conf", type=float, default=0.7, help="Confidence threshold")
    ap.add_argument("--avg-mode", choices=["mean","pooled"], default="mean",
                    help="mean = group-mean of journal shares; pooled = sum-counts share")
    ap.add_argument("--start", default=None, help="Lower bound (YYYY-MM for M, YYYY-Qn or YYYY for Q, YYYY for Y)")
    ap.add_argument("--end",   default=None, help="Upper bound (same formats as --start)")
    ap.add_argument("--outdir", default="data/shares_tvc", help="Output directory")
    return ap.parse_args()

def main():
    args = parse_args()
    paths = args.paths or DEFAULT_FILES
    treated_set = {t.strip().upper() for t in args.treated.split(",") if t.strip()}
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    freqs = ["M","Q","Y"] if args.freq == "ALL" else [args.freq]

    for F in freqs:
        panel = build_panel(paths, F, args.conf)

        # optional date window
        def parseb(v): return parse_bound(F, v) if v else None
        start_dt = parseb(args.start)
        end_dt   = parseb(args.end)
        if start_dt is not None:
            panel = panel[panel["date"] >= start_dt]
        if end_dt is not None:
            panel = panel[panel["date"] <= end_dt]
        if panel.empty:
            print(f"[warn] no rows after date filtering for {F}; skipping.")
            continue

        grp = group_series(panel, treated_set, avg_mode=args.avg_mode)

        base = {"M":"monthly","Q":"quarterly","Y":"yearly"}[F]
        csv_path = outdir / f"group_{base}_shares_{args.avg_mode}.csv"
        csv_path.write_text(grp.to_csv(index=False))

        plot_groups(grp, "ai_share",  F, outdir / f"fig_group_{base}_ai_{args.avg_mode}.png")
        plot_groups(grp, "llm_share", F, outdir / f"fig_group_{base}_llm_{args.avg_mode}.png")
        print(f"[ok] {F}: wrote {csv_path} and figures to {outdir}")

if __name__ == "__main__":
    main()
