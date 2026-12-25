"""Counts the graph shapes around each account, and groups the test accounts into schemes.

    python steps/build_graph_features.py --rule-features data/rule-features --out data/graph

Reads    edges/period=*/ and features/period=test/ from the output of jobs/rule_features.py
         and jobs/rule_taint.py.
Writes   motifs/period=*/motifs.parquet  one row per account
             gather   distinct accounts that send to it
             scatter  distinct accounts it sends to
             chains   gather x scatter, so money sent straight back (A to B to A) counts too
             loops2   accounts it both sends to and receives from
             loops3   loops of three accounts that it is in
         schemes/schemes.parquet         one row per test account
             scheme_all      connected group over all test transfers
             scheme_flagged  connected group over transfers between rule-flagged accounts only
         graph_summary.json

The shapes ignore transaction times, because some laundering hops in the source data are
stamped earlier than the money that funds them. steps/fix_timestamps.py measures this.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

PERIODS = ("train", "val", "test")
# Highest value each rule score can take. Dividing by it lets the four be compared.
SCORE_MAX = {"fan_ratio": 1, "flow_match": 100, "chain_score": 100, "taint": 1}


def index_accounts(edges: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, pd.Index]:
    """Numbers the accounts, so that each edge becomes a pair of integers."""
    codes, accounts = pd.factorize(pd.concat([edges.src, edges.dst], ignore_index=True))
    return codes[: len(edges)].astype(np.int64), codes[len(edges) :].astype(np.int64), accounts


def count_three_loops(src: np.ndarray, dst: np.ndarray, n: int) -> np.ndarray:
    sends_to, receives_from = defaultdict(set), defaultdict(set)
    for u, v in zip(src.tolist(), dst.tolist(), strict=True):
        sends_to[u].add(v)
        receives_from[v].add(u)
    loops = np.zeros(n, dtype=np.int64)
    for u, v in zip(src.tolist(), dst.tolist(), strict=True):
        closing = sends_to.get(v, set()) & receives_from.get(u, set())
        loops[u] += len(closing)
        loops[v] += len(closing)
        for w in closing:
            loops[w] += 1
    return loops // 3  # each loop is found once from each of its three edges


def read_edges(rule_features: Path, period: str) -> pd.DataFrame:
    return pd.read_parquet(rule_features / "edges" / f"period={period}", columns=["src", "dst"])


def shapes(edges: pd.DataFrame) -> pd.DataFrame:
    """Shape counts per account. `edges` holds unique src, dst pairs without self-transfers."""
    src, dst, accounts = index_accounts(edges)
    n = len(accounts)
    scatter = np.bincount(src, minlength=n)
    gather = np.bincount(dst, minlength=n)
    has_reverse = np.isin(dst * n + src, src * n + dst)
    return pd.DataFrame(
        {
            "acct": accounts,
            "gather": gather,
            "scatter": scatter,
            "chains": gather * scatter,
            "loops2": np.bincount(src[has_reverse], minlength=n),
            "loops3": count_three_loops(src, dst, n),
        }
    )


def connected_groups(src: np.ndarray, dst: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Group number and group size for each account."""
    graph = coo_matrix((np.ones(len(src), dtype=np.int8), (src, dst)), shape=(n, n))
    _, group = connected_components(graph, directed=True, connection="weak")
    return group, np.bincount(group)[group]


def flagged_accounts(features: pd.DataFrame) -> set[str]:
    """The top 1% of accounts by their strongest rule score."""
    strongest = (features[list(SCORE_MAX)] / pd.Series(SCORE_MAX)).max(axis=1)
    return set(features.loc[(strongest >= strongest.quantile(0.99)) & (strongest > 0), "acct"])


def schemes(edges: pd.DataFrame, flagged: set[str]) -> pd.DataFrame:
    src, dst, accounts = index_accounts(edges)
    n = len(accounts)
    group_all, size_all = connected_groups(src, dst, n)

    is_flagged = accounts.isin(flagged)
    keep = is_flagged[src] & is_flagged[dst]
    group_flagged, size_flagged = connected_groups(src[keep], dst[keep], n)
    involved = np.zeros(n, dtype=bool)
    involved[src[keep]] = True
    involved[dst[keep]] = True
    return pd.DataFrame(
        {
            "acct": accounts,
            "scheme_all": group_all.astype(np.int64),
            "size_all": size_all,
            "scheme_flagged": np.where(involved, group_flagged, -1).astype(np.int64),
            "size_flagged": np.where(involved, size_flagged, 0),
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Count graph shapes and group test accounts into schemes.")
    parser.add_argument("--rule-features", type=Path, required=True, help="folder with edges/ and features/")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    summary = {}
    for period in PERIODS:
        edges = read_edges(args.rule_features, period)
        motifs = shapes(edges)
        folder = args.out / "motifs" / f"period={period}"
        folder.mkdir(parents=True, exist_ok=True)
        motifs.to_parquet(folder / "motifs.parquet", index=False)
        summary[period] = {
            "accounts": len(motifs),
            "edges": len(edges),
            "accounts_in_loops2": int((motifs.loops2 > 0).sum()),
            "accounts_in_loops3": int((motifs.loops3 > 0).sum()),
        }
        print(period, summary[period], flush=True)

    features = pd.read_parquet(
        args.rule_features / "features" / "period=test", columns=["acct", *SCORE_MAX]
    )
    flagged = flagged_accounts(features)
    groups = schemes(read_edges(args.rule_features, "test"), flagged)
    (args.out / "schemes").mkdir(parents=True, exist_ok=True)
    groups.to_parquet(args.out / "schemes" / "schemes.parquet", index=False)
    summary["schemes"] = {
        "groups_all": int(groups.scheme_all.nunique()),
        "largest_all": int(groups.size_all.max()),
        "flagged_accounts": len(flagged),
        "groups_flagged": int(groups.loc[groups.size_flagged > 0, "scheme_flagged"].nunique()),
        "largest_flagged": int(groups.size_flagged.max()),
    }
    print("schemes", summary["schemes"])
    (args.out / "graph_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
