import pandas as pd

from steps.build_graph_features import shapes


def edges(*pairs):
    return pd.DataFrame([tuple(pair) for pair in pairs], columns=["src", "dst"])


def test_shape_counts_on_a_loop_with_a_return_payment_and_a_side_branch():
    counts = shapes(edges("AB", "BC", "CA", "BA", "CD")).set_index("acct")
    assert counts.loc["A"].to_dict() == {"gather": 2, "scatter": 1, "chains": 2, "loops2": 1, "loops3": 1}
    assert counts.loc["C"].to_dict() == {"gather": 1, "scatter": 2, "chains": 2, "loops2": 0, "loops3": 1}
    assert counts.loc["D"].to_dict() == {"gather": 1, "scatter": 0, "chains": 0, "loops2": 0, "loops3": 0}


def test_loop_of_four_is_not_a_loop_of_three():
    assert shapes(edges("AB", "BC", "CD", "DA")).loops3.sum() == 0
