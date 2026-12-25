import pandas as pd

from steps.build_graph_features import flagged_accounts, schemes, shapes


def edges(*pairs):
    return pd.DataFrame([tuple(pair) for pair in pairs], columns=["src", "dst"])


def test_shape_counts_on_a_loop_with_a_return_payment_and_a_side_branch():
    counts = shapes(edges("AB", "BC", "CA", "BA", "CD")).set_index("acct")
    assert counts.loc["A"].to_dict() == {"gather": 2, "scatter": 1, "chains": 2, "loops2": 1, "loops3": 1}
    assert counts.loc["C"].to_dict() == {"gather": 1, "scatter": 2, "chains": 2, "loops2": 0, "loops3": 1}
    assert counts.loc["D"].to_dict() == {"gather": 1, "scatter": 0, "chains": 0, "loops2": 0, "loops3": 0}


def test_loop_of_four_is_not_a_loop_of_three():
    assert shapes(edges("AB", "BC", "CD", "DA")).loops3.sum() == 0


def test_flagging_compares_scores_on_one_scale():
    # A fan_ratio of 1.0 is the maximum. A flow_match of 60 is not, although 60 is the larger number.
    scores = {"fan_ratio": 0.0, "flow_match": 60.0, "chain_score": 0.0, "taint": 0.0}
    features = pd.DataFrame([{"acct": "FAN", **scores, "fan_ratio": 1.0, "flow_match": 0.0}]
                            + [{"acct": f"FLOW{i}", **scores} for i in range(99)])
    assert flagged_accounts(features) == {"FAN"}


def test_flagged_scheme_leaves_out_transfers_with_unflagged_accounts():
    groups = schemes(edges("AB", "BC", "DE"), flagged={"A", "B", "D"}).set_index("acct")
    assert groups.size_all.to_dict() == {"A": 3, "B": 3, "C": 3, "D": 2, "E": 2}
    assert groups.size_flagged.to_dict() == {"A": 2, "B": 2, "C": 0, "D": 0, "E": 0}
