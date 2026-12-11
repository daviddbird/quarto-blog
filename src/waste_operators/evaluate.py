"""Precision and recall of the operator matching, against a hand-labelled sample.

Step 1. Make the sample (after match.py has run):
    python src/waste_operators/evaluate.py --make-sample
  writes data/labels/waste_operators/label_sample.csv (gitignored: it holds operator
  names). It refuses to overwrite a file you may already have labelled unless --force.

Step 2. Label it. For each row, look the operator up (Companies House search, the
operator's own website, the EA public register if needed) and fill in:

  rows WITH a predicted company (predicted_number is filled):
      verdict = y   the predicted company IS the operator
                n   it is NOT (then put the right company number in true_company_number,
                    or "none" if the operator is not a live registered company)
                ?   cannot tell (the row is skipped)
  rows WITHOUT a prediction (unmatched, ambiguous, review_form_differs):
      true_company_number = the company number if a live company is the operator,
                            "none" if there is no live company, "?" to skip

Step 3. Evaluate:
    python src/waste_operators/evaluate.py

The sample is stratified by stage, so the overall figures re-weight each stage by how
many operators (or how many tonnes) it holds in the full data. With about 150 labels the
stage-level figures are rough: report them with that caveat.

Needs: duckdb, pandas.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

MATCHES = Path("data/interim/waste_operators/operator_matches.parquet")
LABELS = Path("data/labels/waste_operators/label_sample.csv")
SUMMARY = Path("data/interim/waste_operators/evaluation_summary.json")  # counts only, no names

NOT_ATTEMPTED = {"public_body", "individual_not_matched"}
TOP_N = 20          # always include the largest operators (tonnage matters most)
QUOTA = 12          # random operators per stage
QUOTA_BIG = {"unmatched": 25, "exact_unique": 20, "exact_tiebreak": 20, "squashed_unique": 15, "fuzzy_unique": 15}
SEED = 20261207


def read_matches() -> pd.DataFrame:
    import duckdb

    return duckdb.sql(f"SELECT * FROM '{MATCHES.as_posix()}'").df()


def site_examples() -> pd.DataFrame:
    """The operator's largest site (name and postcode) from the EA data, to help with labelling."""
    import duckdb

    f = "data/interim/waste_received_2025.parquet"
    try:
        cols = [r[0] for r in duckdb.sql(f"DESCRIBE SELECT * FROM '{f}'").fetchall()]
        site = "site_name" if "site_name" in cols else None
        post = next((c for c in cols if "post" in c), None)
        if not site:
            return pd.DataFrame(columns=["operator"])
        sel = f"arg_max({site}, tonnes_received) AS site_example"
        if post:
            sel += f", arg_max({post}, tonnes_received) AS site_postcode"
        return duckdb.sql(f"SELECT operator, {sel} FROM '{f}' GROUP BY operator").df()
    except Exception as exc:  # the sample is still useful without these columns
        print(f"(site columns skipped: {exc})")
        return pd.DataFrame(columns=["operator"])


def make_sample(force: bool) -> None:
    if LABELS.exists() and not force:
        sys.exit(f"{LABELS} already exists; refusing to overwrite possible labels (use --force)")
    m = read_matches()
    m = m[~m["stage"].isin(NOT_ATTEMPTED)].copy()
    top = m.nlargest(TOP_N, "tonnes_received")
    rest = m[~m["operator"].isin(top["operator"])]
    parts = [top.assign(sample_group="top_by_tonnes")]
    for stage, g in rest.groupby("stage"):
        n = min(len(g), QUOTA_BIG.get(stage, QUOTA))
        parts.append(g.sample(n=n, random_state=SEED).assign(sample_group="random"))
    s = pd.concat(parts, ignore_index=True)
    s = s.merge(site_examples(), on="operator", how="left")
    s = s.rename(columns={"company_number": "predicted_number", "matched_name": "predicted_name",
                          "ch_name": "current_name", "ch_status": "company_status",
                          "postcode": "ch_postcode"})
    keep = ["operator", "kind", "tonnes_received", "stage", "sample_group", "predicted_number",
            "predicted_name", "current_name", "company_status", "ch_postcode", "sic1",
            "site_example", "site_postcode", "note"]
    s = s[[c for c in keep if c in s.columns]].copy()
    s["tonnes_received"] = s["tonnes_received"].round(0)
    s["verdict"] = ""
    s["true_company_number"] = ""
    s["comment"] = ""
    # shuffle so labelling is not stage by stage (reduces anchoring)
    s = s.sample(frac=1, random_state=SEED).reset_index(drop=True)
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    s.to_csv(LABELS, index=False, encoding="utf-8")
    print(f"Wrote {LABELS}: {len(s)} rows to label")
    print(s["stage"].value_counts().to_string())


def usable(row) -> bool:
    pred = bool(str(row["predicted_number"]).strip()) and str(row["predicted_number"]) != "nan"
    if pred:
        return row["verdict"] in ("y", "n")
    return row["true_company_number"] not in ("", "?")


def evaluate() -> None:
    if not LABELS.exists():
        sys.exit(f"{LABELS} not found: run with --make-sample first")
    lab = pd.read_csv(LABELS, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    lab["tonnes_received"] = pd.to_numeric(lab["tonnes_received"], errors="coerce").fillna(0.0)
    lab["verdict"] = lab["verdict"].str.strip().str.lower()
    lab["true_company_number"] = lab["true_company_number"].str.strip()
    lab["pred"] = lab["predicted_number"].str.strip() != ""
    lab["usable"] = lab.apply(usable, axis=1)
    n_blank = int((~lab["usable"]).sum())
    print(f"{len(lab)} sampled; {int(lab['usable'].sum())} labelled; {n_blank} skipped or still blank")
    L = lab[lab["usable"]].copy()
    if L.empty:
        sys.exit("No usable labels yet")

    has_true = ~L["true_company_number"].str.lower().isin(["", "none", "?"])
    L["tp"] = L["pred"] & (L["verdict"] == "y")
    L["fp"] = L["pred"] & (L["verdict"] == "n")
    L["fn"] = has_true & (~L["pred"] | (L["verdict"] == "n"))

    # the largest operators are always sampled, so judge them separately and keep them out of
    # the stratified estimate (which assumes the rest of each stage was sampled at random)
    top = L[L["sample_group"] == "top_by_tonnes"]
    L = L[L["sample_group"] != "top_by_tonnes"].copy()
    top_ops = set(lab.loc[lab["sample_group"] == "top_by_tonnes", "operator"])

    by = L.groupby("stage").agg(
        labelled=("operator", "size"), predicted=("pred", "sum"), correct=("tp", "sum"),
        wrong=("fp", "sum"), missed=("fn", "sum"),
    )
    by["precision"] = (by["correct"] / by["predicted"].where(by["predicted"] > 0)).round(2)
    print("\n== By stage (labelled sample)")
    print(by.to_string())

    pop = read_matches()
    pop = pop[~pop["stage"].isin(NOT_ATTEMPTED) & ~pop["operator"].isin(top_ops)]
    popn = pop.groupby("stage").size()
    popt = pop.groupby("stage")["tonnes_received"].sum()

    def estimate(weights_pop, w_col):
        tp = fn = fp = pred = 0.0
        prec_num = prec_den = 0.0
        for stage, g in L.groupby("stage"):
            if stage not in weights_pop.index:
                continue
            w = g[w_col] if w_col else pd.Series(1.0, index=g.index)
            tot = w.sum()
            if tot <= 0:
                continue
            W = float(weights_pop[stage])
            tp += W * w[g["tp"]].sum() / tot
            fn += W * w[g["fn"]].sum() / tot
            fp += W * w[g["fp"]].sum() / tot
            pw = w[g["pred"]].sum()
            if pw > 0:
                prec_num += W * w[g["tp"]].sum() / tot
                prec_den += W * pw / tot
        precision = prec_num / prec_den if prec_den else float("nan")
        recall = tp / (tp + fn) if (tp + fn) else float("nan")
        return precision, recall

    missing = sorted(set(popn.index) - set(L["stage"]))
    if missing:
        print(f"\nNote: no usable labels for stages {missing}; they are left out of the overall estimates.")
    p1, r1 = estimate(popn, None)
    p2, r2 = estimate(popt, "tonnes_received")
    print("\n== Overall (stratified estimate)")
    print(f"  by operators : precision {p1:.2f}   recall {r1:.2f}")
    print(f"  by tonnes    : precision {p2:.2f}   recall {r2:.2f}")
    print("  Precision = of operators given a company, how many are right.")
    print("  Recall    = of operators that do have a live company, how many were matched to the right one.")

    if len(top):
        print(f"\n== The {len(lab[lab['sample_group'] == 'top_by_tonnes'])} largest operators (always sampled)")
        print(f"  labelled {len(top)}; matched correctly {int(top['tp'].sum())}; wrong {int(top['fp'].sum())}; "
              f"missed {int(top['fn'].sum())}; tonnes labelled {top['tonnes_received'].sum() / 1e6:,.1f}M")

    import json

    def _f(x):
        return None if x != x else float(x)

    summary = {
        "sampled": int(len(lab)),
        "labelled": int(lab["usable"].sum()),
        "by_stage": {
            st: {k: int(row[k]) for k in ("labelled", "predicted", "correct", "wrong", "missed")}
            for st, row in by.iterrows()
        },
        "stages_without_labels": list(missing),
        "overall": {"precision_operators": _f(p1), "recall_operators": _f(r1),
                    "precision_tonnes": _f(p2), "recall_tonnes": _f(r2)},
        "top": {
            "sampled": int((lab["sample_group"] == "top_by_tonnes").sum()), "labelled": int(len(top)),
            "correct": int(top["tp"].sum()), "wrong": int(top["fp"].sum()), "missed": int(top["fn"].sum()),
            "tonnes": float(top["tonnes_received"].sum()),
        },
    }
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"\nWrote {SUMMARY} (counts only)")

    bad = pd.concat([L, top])
    bad = bad[bad["fp"] | bad["fn"]]
    if len(bad):
        print("\n== Errors and misses to learn from")
        cols = ["operator", "stage", "predicted_name", "true_company_number", "comment"]
        print(bad[cols].to_string(index=False, max_colwidth=48))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--make-sample", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    make_sample(args.force) if args.make_sample else evaluate()
