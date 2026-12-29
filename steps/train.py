"""Trains LightGBM to rank accounts by how likely they are to be illicit.

    python steps/train.py --features data/rule-features/features --labels data/account_labels --out data/scores

Trains one model with the taint score and one without. Both learn from the train period and
use the validation period to decide when to stop.

Writes account_scores.csv with the columns acct, period, model, score, label and pos_group.
Test accounts are scored only with --score-test. Leave it off until the final run, because
tuning against test results makes them meaningless.

This replaces the Colab notebook in pilot/, with the same settings.
"""
import argparse
from pathlib import Path

import lightgbm as lgb
import pandas as pd

FEATURES = [
    "n_out", "d_out", "usd_out", "n_in", "d_in", "usd_in",
    "fan_ratio", "flow_match", "chain_score", "taint",
]
MODELS = {"with_taint": FEATURES, "no_taint": [f for f in FEATURES if f != "taint"]}
MAX_ROUNDS = 2000
EARLY_STOPPING_ROUNDS = 100


def load(features_path: Path, labels_path: Path) -> pd.DataFrame:
    """One row per account and period, with its features, is_illicit label and pos_group."""
    key = ["acct", "period"]
    features = pd.read_parquet(features_path).astype({"period": str})
    labels = pd.read_parquet(labels_path, columns=[*key, "is_illicit", "pos_group"]).astype({"period": str})
    data = features.merge(labels, on=key, how="left", validate="one_to_one")
    unlabelled = data.is_illicit.isna().sum()
    if unlabelled:
        raise ValueError(f"{unlabelled:,} of {len(data):,} feature rows have no label. Do both use the same dates?")
    data["pos_group"] = data["pos_group"].fillna("").astype(str)
    return data.astype({"is_illicit": int})


def train(data: pd.DataFrame, features: list[str]) -> lgb.Booster:
    train_rows, val_rows = data[data.period == "train"], data[data.period == "val"]
    illicit = train_rows.is_illicit.sum()
    if illicit == 0 or val_rows.is_illicit.sum() == 0:
        raise ValueError("train and val must both contain illicit accounts")
    params = {
        "objective": "binary",
        "metric": "average_precision",
        "learning_rate": 0.05,
        "num_leaves": 31,
        "min_data_in_leaf": 50,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq": 1,
        # Fewer than 1 account in 50 is illicit. This gives both classes equal weight.
        "scale_pos_weight": (len(train_rows) - illicit) / illicit,
        "seed": 42,
        "deterministic": True,
        "verbose": -1,
    }
    train_set = lgb.Dataset(train_rows[features], train_rows.is_illicit)
    return lgb.train(
        params,
        train_set,
        num_boost_round=MAX_ROUNDS,
        valid_sets=[lgb.Dataset(val_rows[features], val_rows.is_illicit, reference=train_set)],
        callbacks=[lgb.early_stopping(EARLY_STOPPING_ROUNDS, verbose=False)],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Train LightGBM and score every account.")
    parser.add_argument("--features", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--score-test", action="store_true", help="also score the test period")
    args = parser.parse_args()

    data = load(args.features, args.labels)
    print(data.groupby("period").is_illicit.agg(accounts="size", illicit="sum").to_string())

    scores = []
    for name, features in MODELS.items():
        model = train(data, features)
        gain = pd.Series(model.feature_importance("gain"), index=features).sort_values(ascending=False)
        print(f"\n{name}: stopped at round {model.best_iteration}. Share of gain per feature:")
        print((gain / gain.sum()).round(3).to_string())
        for period in ["val", "test"] if args.score_test else ["val"]:
            rows = data[data.period == period]
            scores.append(
                pd.DataFrame(
                    {
                        "acct": rows.acct,
                        "period": period,
                        "model": name,
                        "score": model.predict(rows[features], num_iteration=model.best_iteration),
                        "label": rows.is_illicit,
                        "pos_group": rows.pos_group,
                    }
                )
            )

    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "account_scores.csv"
    pd.concat(scores).to_csv(path, index=False)
    print(f"\nSaved {path}")


if __name__ == "__main__":
    main()
