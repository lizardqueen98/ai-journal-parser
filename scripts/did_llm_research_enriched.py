import os
import re
import argparse
import warnings
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
import matplotlib.pyplot as plt
from pathlib import Path
from datetime import datetime
import statsmodels.api as sm   # needed for GLM

warnings.filterwarnings("ignore", category=FutureWarning)

# ----------------------------- CLI -----------------------------

def parse_args():
    ap = argparse.ArgumentParser(description="DID / Event-study for AI- or LLM-related research shares")
    ap.add_argument("--freq", choices=["M","Q","Y"], default="M",
                    help="Time aggregation: M=monthly, Q=quarterly, Y=yearly")
    ap.add_argument("--event", choices=["ChatGPT","GPT-4","Llama2","BERT","GPT-3"], default="ChatGPT",
                    help="Milestone used for DID/post and event-study anchor")
    ap.add_argument("--treated", default="ISR,MISQ",
                    help="Comma-separated list of treated journals by code (e.g., ISR,MISQ or ISR,MISQ,MS)")
    ap.add_argument("--event-study", action="store_true",
                    help="Run and plot event-study (optional)")
    ap.add_argument("--year-post-includes-event", action="store_true",
                    help="In yearly mode, count the event's year as post (default: post starts next year)")
    ap.add_argument("--outdir", default="data",
                    help="Base output directory (figures/results subfolders will be created here)")
    ap.add_argument("--paths", nargs="*",
                    help="Override default file list. If omitted, script chooses based on --freq.")
    ap.add_argument("--outcome", choices=["ai_share", "llm_share"], default="ai_share",
                    help="Which outcome to model/plot.")
    ap.add_argument("--glm", choices=["ols","binomial"], default="ols",
                    help="Estimator for DID/ES: OLS on shares or Binomial GLM with freq weights")
    ap.add_argument("--min-n", type=int, default=1,
                    help="Drop journal×time cells with total papers < MIN_N before estimation")
    ap.add_argument("--buffer", type=int, default=0,
                    help="Drop a ±BUFFER window (in periods) around the event in the event-study (0 = none)")
    ap.add_argument("--K", type=int, default=None,
                    help="Half-window for event-study leads/lags; default: 12 (M), 8 (Q), 5 (Y)")
    ap.add_argument("--start", default=None,
                    help="Lower bound for date filter (inclusive). Use YYYY-MM (M), YYYY-Q# (Q), or YYYY (Y).")
    ap.add_argument("--end", default=None,
                    help="Upper bound for date filter (inclusive). Use YYYY-MM (M), YYYY-Q# (Q), or YYYY (Y).")
    return ap.parse_args()

# -------------------------- Milestones -------------------------

MILESTONES = {
    "BERT":    pd.Timestamp("2018-10-31"),
    "GPT-3":   pd.Timestamp("2020-06-11"),
    "ChatGPT": pd.Timestamp("2022-11-30"),
    "GPT-4":   pd.Timestamp("2023-03-14"),
    "Llama2":  pd.Timestamp("2023-07-18"),
}

# -------------------------- File config ------------------------

DEFAULT_MONTHLY_FILES = [
    "data/summaries/sum_isr.xlsx",
    "data/summaries/sum_misq.xlsx",
    "data/summaries/sum_mksc.xlsx",
    "data/summaries/sum_joc.xlsx",
    "data/summaries/sum_or.xlsx",
    "data/summaries/sum_msom.xlsx",
    "data/summaries/sum_orgsci.xlsx",
    "data/summaries/sum_ms.xlsx",
]
DEFAULT_YEARLY_FILES = DEFAULT_MONTHLY_FILES

JOURNAL_MAP = {
    "isr": "ISR",
    "misq": "MISQ",
    "mksc": "MKSC",
    "joc": "JOC",
    "ms": "MS",
    "or": "OR",
    "msom": "MSOM",
    "orgsci": "ORGSCI",
}

def file_slug(path: str) -> str:
    base = os.path.splitext(os.path.basename(path))[0]  # e.g., sum_provided_ms
    return re.sub(r'^sum_', '', base)

# -------------------------- Save Model -------------------------

def save_model_text(model, path: str):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(model.summary().as_text())

def save_model_table(model, path: str):
    """Save coef table with SE, p, and 95% CI as CSV."""
    ci = model.conf_int()
    tbl = (pd.DataFrame({
        "term": model.params.index,
        "coef": model.params.values,
        "se": model.bse.values,
        "pval": model.pvalues.values,
    })
    .assign(ci_lo=ci[0].values, ci_hi=ci[1].values))
    Path(path).parent.mkdir(parents=True, exist_ok=True
    )
    tbl.to_csv(path, index=False)

# -------------------------- Load & clean -----------------------

def to_bool(x):
    if isinstance(x, str):
        return x.strip().lower() in ("true","1","yes","y","t")
    return bool(x)

def load_one(path: str, freq: str) -> pd.DataFrame:
    """
    Load one journal file, normalize columns, and build a 'date' column
    consistent with freq:
      - M: monthly timestamps (drop rows with no month-level date)
      - Q: quarterly timestamps (drop rows without quarter-level date)
      - Y: yearly timestamps
    """
    jslug = file_slug(path).lower()
    journal = JOURNAL_MAP.get(jslug, jslug.upper())

    df = pd.read_excel(path)
    df["journal"] = journal

    low = {c.lower(): c for c in df.columns}

    # ai/llm flags
    if "ai_related" in low:
        df["ai_related"] = df[low["ai_related"]].map(to_bool)
    else:
        df["ai_related"] = False
    if "llm_related" in low:
        df["llm_related"] = df[low["llm_related"]].map(to_bool)
    else:
        df["llm_related"] = False

    # confidence
    conf_col = low.get("confidence")
    df["confidence"] = pd.to_numeric(df[conf_col], errors="coerce").fillna(0.0) if conf_col else 1.0

    # date detection
    date_col = None
    for cand in ("issued_date","pub_date","publication_date","date"):
        if cand in low:
            date_col = low[cand]
            break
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

    else:  # "Y"
        if date_col:
            d = pd.to_datetime(df[date_col], errors="coerce")
            df["date"] = d.dt.to_period("Y").dt.to_timestamp()
        elif year_col:
            y = pd.to_numeric(df[year_col], errors="coerce").astype("Int64")
            df["date"] = pd.to_datetime(
                dict(year=y.astype("float").fillna(method="ffill").fillna(method="bfill").astype(int),
                     month=1, day=1),
                errors="coerce"
            ).dt.to_period("Y").dt.to_timestamp()
        else:
            df["date"] = pd.NaT

    df = df.dropna(subset=["date"]).copy()
    return df[["journal","date","ai_related","llm_related","confidence"]]

def load_panel(paths, freq: str) -> pd.DataFrame:
    frames = []
    for p in paths:
        if not os.path.exists(p):
            print(f"[warn] Missing file: {p}")
            continue
        frames.append(load_one(p, freq))
    if not frames:
        raise SystemExit("No data files loaded. Check --paths or default file locations.")

    data = pd.concat(frames, ignore_index=True)

    # --- DROP: confidence <= 0.7 ---
    CONF_THRESH = 0.7
    data["confidence"] = pd.to_numeric(data["confidence"], errors="coerce").fillna(0.0)
    data = data[data["confidence"] > CONF_THRESH].copy()

    # Aggregate to journal × time
    panel = (data.groupby(["journal","date"])
                  .agg(n=("journal","size"),
                       ai_n=("ai_related","sum"),
                       llm_n=("llm_related","sum"))
                  .reset_index())
    panel["ai_share"]  = (panel["ai_n"]  / panel["n"]).fillna(0.0)
    panel["llm_share"] = (panel["llm_n"] / panel["n"]).fillna(0.0)
    return panel

# ------------------------- DID / plots ------------------------

def build_post_vars(panel: pd.DataFrame, event_date: pd.Timestamp, freq: str, year_post_includes_event: bool):
    if freq == "M":
        panel["post"] = (panel["date"] >= event_date).astype(int)
    elif freq == "Q":
        panel["post"] = (panel["date"].dt.to_period("Q") >= event_date.to_period("Q")).astype(int)
    else:
        event_year = event_date.year
        if year_post_includes_event:
            panel["post"] = (panel["date"].dt.year >= event_year).astype(int)
        else:
            panel["post"] = (panel["date"].dt.year >= event_year + 1).astype(int)
    return panel

def run_did(panel: pd.DataFrame, treated_set, outcome: str = "ai_share",
            glm: str = "ols", min_n: int = 1):
    """DID with journal & time FE. Supports OLS or Binomial GLM and cell dropping."""
    df = panel.copy()

    # drop tiny cells
    if min_n > 1 and "n" in df.columns:
        df = df[df["n"] >= min_n].copy()

    # build DID vars
    df["treated"] = df["journal"].isin(treated_set).astype(int)
    if "post" not in df:
        raise ValueError("panel is missing 'post'; call build_post_vars() first.")
    df["did"] = df["treated"] * df["post"]

    # ensure time_id present
    if "time_id" not in df:
        # infer a reasonable ID string
        per_m = df["date"].dt.to_period("M").astype(str)
        per_q = df["date"].dt.to_period("Q").astype(str)
        if per_m.nunique() == df["date"].nunique():
            df["time_id"] = df["date"].dt.strftime("%Y-%m")
        elif per_q.nunique() == df["date"].nunique():
            df["time_id"] = df["date"].dt.to_period("Q").astype(str)
        else:
            df["time_id"] = df["date"].dt.strftime("%Y")

    formula = f"{outcome} ~ did + C(journal) + C(time_id)"
    if glm == "binomial":
        mod = smf.glm(formula, data=df,
                      family=sm.families.Binomial(),
                      freq_weights=df["n"])\
                .fit(cov_type="cluster", cov_kwds={"groups": df["journal"]})
    else:
        mod = smf.ols(formula, data=df)\
                .fit(cov_type="cluster", cov_kwds={"groups": df["journal"]})
    return mod, df

def event_study(panel: pd.DataFrame, event_date: pd.Timestamp, treated_set, freq: str,
                K: int = 12, outcome: str = "ai_share",
                glm: str = "ols", min_n: int = 1, buffer: int = 0):
    """Event-study with journal & time FE; supports OLS or Binomial GLM; drops small cells; optional ±buffer."""
    df = panel.copy()
    df["treated"] = df["journal"].isin(treated_set).astype(int)

    # relative time index k and time_id
    if freq == "M":
        df["rel_k"] = ((df["date"].dt.year - event_date.year) * 12
                       + (df["date"].dt.month - event_date.month)).astype(int)
        df["time_id"] = df["date"].dt.strftime("%Y-%m")
    elif freq == "Q":
        df["rel_k"] = ((df["date"].dt.year - event_date.year) * 4
                       + (df["date"].dt.quarter - event_date.quarter)).astype(int)
        df["time_id"] = df["date"].dt.to_period("Q").astype(str)
    else:
        df["rel_k"] = (df["date"].dt.year - event_date.year).astype(int)
        df["time_id"] = df["date"].dt.strftime("%Y")

    # drop tiny cells
    if min_n > 1 and "n" in df.columns:
        df = df[df["n"] >= min_n].copy()

    # optional buffer around event; baseline becomes -(buffer+1)
    base_k = -1
    if buffer and buffer > 0:
        keep = (df["rel_k"] < -buffer) | (df["rel_k"] > buffer)
        df = df[keep].copy()
        base_k = -(buffer + 1)

    # clip window to [-K, K]
    df = df[(df["rel_k"] >= -K) & (df["rel_k"] <= K)].copy()

    # safe dummy names and RHS
    def kname(k: int) -> str:
        if k == 0: return "D0"
        return f"Dm{abs(k)}" if k < 0 else f"Dp{k}"

    term_names = []
    for k in range(-K, K+1):
        if k == base_k:
            continue  # omit the baseline bin
        nm = kname(k)
        term_names.append(nm)
        df[nm] = ((df["rel_k"] == k) & (df["treated"] == 1)).astype(int)

    rhs = " + ".join(term_names)
    formula = f"{outcome} ~ {rhs} + C(journal) + C(time_id)"

    if glm == "binomial":
        es = smf.glm(formula, data=df,
                     family=sm.families.Binomial(),
                     freq_weights=df.get("n", pd.Series(1, index=df.index)))\
                .fit(cov_type="cluster", cov_kwds={"groups": df["journal"]})
    else:
        es = smf.ols(formula, data=df)\
                .fit(cov_type="cluster", cov_kwds={"groups": df["journal"]})

    rows = []
    for k in range(-K, K+1):
        if k == base_k:
            continue
        nm = kname(k)
        b  = es.params.get(nm, np.nan)
        se = es.bse.get(nm, np.nan)
        rows.append({"k": k, "beta": b, "lo": b - 1.96*se, "hi": b + 1.96*se})
    es_df = pd.DataFrame(rows).sort_values("k").reset_index(drop=True)
    return es_df, es

def plot_trend(panel: pd.DataFrame, milestones: dict, event_name: str, outpath: str,
               treated_set, outcome: str = "ai_share"):
    label = "AI share" if outcome == "ai_share" else "LLM share"
    avg = (panel.assign(group=np.where(panel["journal"].isin(treated_set),
                                       f"Treated ({', '.join(sorted(treated_set))})",
                                       "Control"))
                 .groupby(["group","date"])
                 .agg(val=(outcome,"mean"))
                 .reset_index())

    plt.figure(figsize=(10,5))
    for g, sub in avg.groupby("group"):
        plt.plot(sub["date"], sub["val"], label=g)
    # milestone markers
    for name, d in milestones.items():
        plt.axvline(d, linestyle="--", linewidth=1)
        ymax = plt.ylim()[1]
        plt.text(d, ymax*0.95, name, rotation=90, va="top", ha="right")
    plt.ylabel(f"Share of {label}-related articles")
    plt.xlabel("Date")
    plt.title(f"{label.title()} by group, milestones (DID event: {event_name})")
    plt.legend()
    plt.tight_layout()
    plt.savefig(outpath, dpi=200)
    plt.close()

def plot_event_study(es_df: pd.DataFrame, outpath: str, freq_label: str, event_name: str, outcome: str):
    plt.figure(figsize=(8,4.5))
    plt.axhline(0, color="k", linewidth=1)
    plt.fill_between(es_df["k"], es_df["lo"], es_df["hi"], alpha=0.2, step="mid")
    plt.plot(es_df["k"], es_df["beta"], marker="o")
    if freq_label == "M":
        axis_label = "Months"
    elif freq_label == "Q":
        axis_label = "Quarters"
    else:
        axis_label = "Years"
    ylab = "Effect on AI share (treated vs control)" if outcome=="ai_share" else "Effect on LLM share (treated vs control)"
    plt.xlabel(f"{axis_label} relative to {event_name}")
    plt.ylabel(ylab)
    plt.title(f"Event-study ({axis_label})")
    plt.tight_layout()
    plt.savefig(outpath, dpi=200)
    plt.close()

# ----------------------------- Main ----------------------------

def main():
    args = parse_args()

    # timestamp and output dirs
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    base_out = Path(args.outdir)
    fig_dir  = base_out / "figures"
    res_dir  = base_out / "results"
    fig_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    event_name = args.event
    EVENT_DATE = MILESTONES[event_name]
    outcome = args.outcome  # "ai_share" or "llm_share"

    # Treated set
    treated_set = {t.strip().upper() for t in args.treated.split(",") if t.strip()}
    treated_tag = "-".join(sorted(treated_set))

    # Choose files
    if args.paths:
        paths = args.paths
    else:
        paths = DEFAULT_MONTHLY_FILES if args.freq in ("M","Q") else DEFAULT_YEARLY_FILES

    # Load and aggregate panel
    panel = load_panel(paths, freq=args.freq)

    # ---- optional date window filter (supports M, Q, Y) ----
    def _parse_bound(s: str, freq: str, kind: str) -> pd.Timestamp:
        s = str(s).strip()
        if freq == "M":
            dt = pd.to_datetime(s, format="%Y-%m", errors="coerce")
            if pd.isna(dt):
                dt = pd.to_datetime(s, errors="coerce")
            if pd.isna(dt):
                raise SystemExit(f"Invalid --{kind} for monthly. Use YYYY-MM (e.g., 2019-01).")
            return dt.to_period("M").to_timestamp()
        if freq == "Q":
            s_q = s.upper().replace(" ", "").replace("-Q", "Q")  # allow 'YYYY-Q#'
            try:
                per = pd.Period(s_q, freq="Q")  # e.g., 2021Q3
                return per.to_timestamp()
            except Exception:
                dt = pd.to_datetime(s, errors="coerce")
                if pd.isna(dt):
                    raise SystemExit(f"Invalid --{kind} for quarterly. Use YYYY-Q# (e.g., 2021-Q3) or YYYY-MM.")
                return dt.to_period("Q").to_timestamp()
        # yearly
        dt = pd.to_datetime(s, format="%Y", errors="coerce")
        if pd.isna(dt):
            dt = pd.to_datetime(s, errors="coerce")
        if pd.isna(dt):
            raise SystemExit(f"Invalid --{kind} for yearly. Use YYYY (e.g., 2019).")
        return dt.to_period("Y").to_timestamp()

    start_dt = _parse_bound(args.start, args.freq, "start") if args.start else None
    end_dt   = _parse_bound(args.end,   args.freq, "end")   if args.end   else None

    if start_dt is not None:
        panel = panel[panel["date"] >= start_dt]
    if end_dt is not None:
        panel = panel[panel["date"] <= end_dt]

    if panel.empty:
        raise SystemExit("After applying --start/--end there are no rows left.")

    # (re)index just in case
    panel = panel.sort_values(["journal","date"]).reset_index(drop=True)

    # Build post indicator based on freq
    panel = build_post_vars(panel, EVENT_DATE, freq=args.freq,
                            year_post_includes_event=args.year_post_includes_event)

    # time fixed effects id (string, avoids MonthEnd dtype issues)
    if args.freq == "M":
        panel["time_id"] = panel["date"].dt.strftime("%Y-%m")
    elif args.freq == "Q":
        panel["time_id"] = panel["date"].dt.to_period("Q").astype(str)  # e.g., 2021Q3
    else:  # Y
        panel["time_id"] = panel["date"].dt.strftime("%Y")

    # ---- DID ----
    did_model, panel_used = run_did(panel, treated_set,
                                    outcome=outcome, glm=args.glm, min_n=args.min_n)
    print(f"\n=== DID results ({outcome}, glm={args.glm}, min_n={args.min_n}) ===")
    print(did_model.summary().as_text())

    # Save DID outputs
    did_txt = res_dir / f"did_{outcome}_{args.freq}_{args.event}_{treated_tag}_{ts}.txt"
    did_csv = res_dir / f"did_{outcome}_{args.freq}_{args.event}_{treated_tag}_{ts}.csv"
    save_model_text(did_model, str(did_txt))
    save_model_table(did_model, str(did_csv))

    # Trend plot
    trend_path = fig_dir / f"fig_{outcome}_trend_{args.freq}_{ts}.png"
    plot_trend(panel_used, MILESTONES, event_name, str(trend_path), treated_set, outcome=outcome)
    print(f"Saved trend: {trend_path}")

    # ---- Event-study (optional) ----
    if args.event_study:
        if args.K is not None:
            K = args.K
        else:
            K = 12 if args.freq == "M" else (8 if args.freq == "Q" else 5)

        es_df, es_model = event_study(panel, EVENT_DATE, treated_set,
                                      freq=args.freq, K=K,
                                      outcome=outcome, glm=args.glm,
                                      min_n=args.min_n, buffer=args.buffer)

        es_fig = fig_dir / f"fig_event_study_{outcome}_{args.freq}_{ts}.png"
        plot_event_study(es_df, str(es_fig), args.freq, event_name, outcome=outcome)
        print(f"Saved event-study: {es_fig}")

        es_txt = res_dir / f"eventstudy_{outcome}_{args.freq}_{args.event}_{treated_tag}_{ts}.txt"
        es_csv = res_dir / f"eventstudy_betas_{outcome}_{args.freq}_{args.event}_{treated_tag}_{ts}.csv"
        save_model_text(es_model, str(es_txt))
        es_df.to_csv(es_csv, index=False)

    # (optional) save panel snapshot used in this run
    (res_dir / f"panel_{outcome}_{args.freq}_{treated_tag}_{ts}.csv").write_text(
        panel_used.to_csv(index=False)
    )

if __name__ == "__main__":
    main()
