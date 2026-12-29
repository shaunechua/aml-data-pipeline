"""Compares LightGBM with two baselines on the validation accounts.

    python steps/evaluate.py --scores data/scores/account_scores.csv --motifs data/graph/motifs --out dashboard/data

The baselines are a fixed rule score built from graph shapes, and a random score.

Writes the four Q1 files that the dashboard reads, plus a scheme-group breakdown:
    eval_summary.csv      one row per model
    eval_deciles.csv      precision, recall and lift per tenth of each ranked list
    eval_by_group.csv     AP and recall split by positive group (new, old, none)
    q1_top_accounts.csv   LightGBM's top 500 accounts, with their rank under the fixed rules
    q1_shapes_val.csv     how often each graph shape is illicit
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
TOP_ACCOUNTS = 500


def rule_score(motifs: pd.DataFrame) -> np.ndarray:
    """0 to 100 points from fixed limits. Accounts with equal points rank by total activity."""
    loops = motifs.loops2 + motifs.loops3
    points = (
        50 * (loops > 5)
        + 30 * (motifs.chains > 3)
        + 20 * ((motifs.scatter > 10) | (motifs.gather > 10))
    )
    activity = (loops + motifs.chains + motifs.scatter + motifs.gather).to_numpy(float)
    return points.to_numpy(float) + activity / (activity.max() + 1)


def ranking(score: np.ndarray) -> np.ndarray:
    """Row positions from the highest score to the lowest. Ties keep their input order."""
    return np.argsort(-score, kind="stable")


def average_precision(label: np.ndarray, score: np.ndarray) -> float:
    order = ranking(score)
    ranked_score = score[order]
    last_of_tie = np.r_[np.flatnonzero(np.diff(ranked_score)), len(score) - 1]
    hits = np.cumsum(label[order])[last_of_tie]
    recall = hits / label.sum()
    return float(np.sum(np.diff(np.r_[0, recall]) * hits / (last_of_tie + 1)))


def evaluate(name: str, label: np.ndarray, score: np.ndarray) -> tuple[dict, list[dict]]:
    """One summary row and ten decile rows for a model."""
    n, positives = len(label), int(label.sum())
    rate = positives / n
    ranked = label[ranking(score)]
    hits = np.cumsum(ranked)
    ap = average_precision(label, score)
    summary = {"model": name, "rows": n, "positives": positives, "pos_rate": rate, "ap": ap, "x_random": ap / rate}
    for pct in (10, 25, 30, 50):
        k = max(1, round(n * pct / 100))
        summary[f"precision_top_{pct}pct"] = hits[k - 1] / k
        summary[f"recall_top_{pct}pct"] = hits[k - 1] / positives
        summary[f"lift_top_{pct}pct"] = hits[k - 1] / k / rate
    for k in (100, 500, 1000):
        # A trial dataset can hold fewer than k accounts.
        found = hits[k - 1] if k <= n else np.nan
        summary[f"precision_at_{k}"] = found / k
        summary[f"recall_at_{k}"] = found / positives

    deciles = []
    for number, rows in enumerate(np.array_split(np.arange(n), 10), start=1):
        found = int(ranked[rows].sum())
        deciles.append(
            {
                "model": name,
                "decile": number,
                "accounts": len(rows),
                "positives": found,
                "precision": found / len(rows),
                "lift": found / len(rows) / rate,
                "cum_recall": hits[rows[-1]] / positives,
            }
        )
    return summary, deciles


def evaluate_by_group(name: str, label: np.ndarray, score: np.ndarray, groups: np.ndarray) -> list[dict]:
    """Evaluate each positive group (new, old, none) against all negative accounts."""
    n = len(label)
    ranks = np.empty(n, dtype=int)
    ranks[ranking(score)] = np.arange(1, n + 1)
    top_10pct = max(1, round(n * 0.10))
    rows: list[dict] = []
    for group in sorted({str(g) for g in groups[label == 1] if g}):
        pg = (label == 1) & (groups == group)
        subset = (label == 0) | pg
        positives = int(pg.sum())
        ap = average_precision(label[subset], score[subset])
        rate = positives / int(subset.sum())
        row: dict[str, object] = {
            "model": name,
            "pos_group": group,
            "positives": positives,
            "ap": ap,
            "x_random": ap / rate,
            "recall_top_10pct": float((ranks[pg] <= top_10pct).mean()),
        }
        for k in (100, 500, 1000):
            row[f"recall_at_{k}"] = float((ranks[pg] <= k).mean()) if k <= n else np.nan
        rows.append(row)
    return rows


def top_accounts(accounts: pd.DataFrame, lightgbm: np.ndarray, rules: np.ndarray) -> pd.DataFrame:
    rules_rank = np.empty(len(accounts), dtype=int)
    rules_rank[ranking(rules)] = np.arange(1, len(accounts) + 1)
    top = ranking(lightgbm)[:TOP_ACCOUNTS]
    return pd.DataFrame(
        {
            "rank": np.arange(1, len(top) + 1),
            "acct": accounts.acct.to_numpy()[top],
            "score": lightgbm[top],
            "label": accounts.label.to_numpy()[top],
            "rules_rank": rules_rank[top],
        }
    )


def illicit_by_shape(accounts: pd.DataFrame) -> pd.DataFrame:
    """Counts each account once, under the first shape that fits it."""
    shapes = {
        "In a 3-account loop": accounts.loops3 > 0,
        "Two-way partner": accounts.loops2 > 0,
        "Receives from 10+ accounts": accounts.gather >= 10,
        "Sends to 10+ accounts": accounts.scatter >= 10,
    }
    shape = np.select(list(shapes.values()), list(shapes), default="None of these")
    counts = accounts.label.groupby(shape).agg(accounts="size", illicit="sum")
    return counts.reindex([*shapes, "None of these"], fill_value=0).rename_axis("shape").reset_index()


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare LightGBM with the baselines on validation accounts.")
    parser.add_argument("--scores", type=Path, required=True, help="account_scores.csv from steps/train.py")
    parser.add_argument("--motifs", type=Path, required=True, help="motifs/ from steps/build_graph_features.py")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    scores = pd.read_csv(args.scores, dtype={"acct": str, "pos_group": str})
    scores["pos_group"] = scores["pos_group"].fillna("")
    scores = scores[scores.period == "val"]
    lightgbm = {name: rows.set_index("acct").score for name, rows in scores.groupby("model")}
    accounts = scores.loc[scores.model == "no_taint", ["acct", "label", "pos_group"]].reset_index(drop=True)
    motifs = pd.read_parquet(args.motifs / "period=val")
    accounts = accounts.merge(motifs, on="acct", how="left", validate="one_to_one").fillna(0)

    models = {
        "m1_lgbm_no_taint": lightgbm["no_taint"].reindex(accounts.acct).to_numpy(),
        "m1_lgbm_with_taint": lightgbm["with_taint"].reindex(accounts.acct).to_numpy(),
        "m2_rules": rule_score(accounts),
        "m3_random": np.random.default_rng(SEED).random(len(accounts)),
    }
    label = accounts.label.to_numpy(int)
    pos_group = accounts.pos_group.to_numpy(str)
    summaries, deciles, by_group = [], [], []
    for name, score in models.items():
        summary, rows = evaluate(name, label, score)
        summaries.append(summary)
        deciles += rows
        by_group += evaluate_by_group(name, label, score, pos_group)

    args.out.mkdir(parents=True, exist_ok=True)
    summary_table = pd.DataFrame(summaries)
    summary_table.to_csv(args.out / "eval_summary.csv", index=False)
    pd.DataFrame(deciles).to_csv(args.out / "eval_deciles.csv", index=False)
    group_table = pd.DataFrame(by_group)
    group_table.to_csv(args.out / "eval_by_group.csv", index=False)
    top_accounts(accounts, models["m1_lgbm_no_taint"], models["m2_rules"]).to_csv(
        args.out / "q1_top_accounts.csv", index=False
    )
    illicit_by_shape(accounts).to_csv(args.out / "q1_shapes_val.csv", index=False)
    columns = ["model", "ap", "x_random", "recall_top_10pct", "precision_at_100", "precision_at_1000"]
    print(summary_table[columns].to_string(index=False, float_format="%.4f"))
    if not group_table.empty:
        print("\nBy positive group (new = schemes started after train):")
        print(
            group_table[["model", "pos_group", "positives", "ap", "x_random", "recall_top_10pct"]].to_string(
                index=False, float_format="%.4f"
            )
        )
    print(f"\nSaved five files to {args.out}")


if __name__ == "__main__":
    main()
