import sys

import numpy as np
import pandas as pd
import pytest

from steps import evaluate, train


@pytest.fixture
def inputs(tmp_path):
    """Files in the layout that `aws s3 sync` leaves behind, with usd_in as the only real signal."""
    rng = np.random.default_rng(0)
    for period in ("train", "val", "test"):
        n = 600
        features = pd.DataFrame(rng.random((n, len(train.FEATURES))), columns=train.FEATURES)
        features.insert(0, "acct", [f"001|{period}{i}" for i in range(n)])
        folder = tmp_path / "features" / f"period={period}"
        folder.mkdir(parents=True)
        features.to_parquet(folder / "part-0.parquet", index=False)
        is_illicit = (features.usd_in > 0.95).astype(int)
        pos_group = np.where(
            is_illicit == 0,
            "",
            np.where(features.usd_in > 0.98, "new", np.where(features.usd_in > 0.965, "old", "none")),
        )
        labels = features[["acct"]].assign(period=period, is_illicit=is_illicit, pos_group=pos_group)
        (tmp_path / "labels").mkdir(exist_ok=True)
        # Athena names its files without an extension.
        labels.to_parquet(tmp_path / "labels" / f"20221030_{period}", index=False)
        motifs = pd.DataFrame(rng.integers(0, 12, (n, 5)), columns=["gather", "scatter", "chains", "loops2", "loops3"])
        motifs.insert(0, "acct", features.acct)
        (tmp_path / "motifs" / f"period={period}").mkdir(parents=True)
        motifs.to_parquet(tmp_path / "motifs" / f"period={period}" / "motifs.parquet", index=False)
    return tmp_path


def run(monkeypatch, module, **options):
    flags = [part for name, value in options.items() for part in (f"--{name}", str(value))]
    monkeypatch.setattr(sys, "argv", [module.__name__, *flags])
    module.main()


def test_training_output_feeds_evaluation_and_the_dashboard(monkeypatch, inputs):
    run(monkeypatch, train, features=inputs / "features", labels=inputs / "labels", out=inputs / "scores")
    scores = pd.read_csv(inputs / "scores" / "account_scores.csv")
    assert list(scores.columns) == ["acct", "period", "model", "score", "label", "pos_group"]
    assert set(scores.period) == {"val"}

    run(monkeypatch, evaluate, scores=inputs / "scores" / "account_scores.csv", motifs=inputs / "motifs",
        out=inputs / "dashboard")
    summary = pd.read_csv(inputs / "dashboard" / "eval_summary.csv").set_index("model")
    assert summary.ap["m1_lgbm_no_taint"] > 0.9 > summary.ap["m3_random"]
    assert summary.precision_at_1000.isna().all()  # only 600 accounts
    by_group = pd.read_csv(inputs / "dashboard" / "eval_by_group.csv")
    lgb_groups = by_group[by_group.model == "m1_lgbm_no_taint"].set_index("pos_group")
    assert set(lgb_groups.index) == {"new", "old", "none"}
    assert lgb_groups.ap["new"] > 0.8 and lgb_groups.recall_top_10pct["new"] == 1.0
    top = pd.read_csv(inputs / "dashboard" / "q1_top_accounts.csv")
    assert len(top) == 500 and top.score.is_monotonic_decreasing
    shapes = pd.read_csv(inputs / "dashboard" / "q1_shapes_val.csv")
    assert shapes.accounts.sum() == 600


def test_training_stops_when_an_account_has_no_label(inputs):
    (inputs / "labels" / "20221030_val").unlink()
    with pytest.raises(ValueError, match="have no label"):
        train.load(inputs / "features", inputs / "labels")


def test_average_precision_treats_tied_scores_as_one_step():
    # Threshold 0.9 finds 1 of 2 at precision 1. Threshold 0.5 finds both at precision 2/3.
    label, score = np.array([0, 1, 1]), np.array([0.5, 0.5, 0.9])
    assert evaluate.average_precision(label, score) == pytest.approx(0.5 * 1 + 0.5 * 2 / 3)
