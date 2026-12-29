"""Optional. Works out corrected timestamps for laundering hops that are out of order.

    python pilot/fix_timestamps.py data/raw/HI-Medium_Patterns.txt --out data/timestamp_fixes/fixes.csv

Upload the result and run pilot/optional_timestamp_fix.sql to add the corrections in Athena.
aml_common/timefix.py explains the rule. The corrections come from the labels, so never use
them as a model feature.
"""
import argparse
import csv
import json
from pathlib import Path

from aml_common.patterns import parse_file
from aml_common.timefix import fix_patterns, summarise

COLUMNS = [
    "attempt_id", "typology", "ts_raw", "from_bank", "from_account", "to_bank", "to_account",
    "amount_paid", "payment_currency", "payment_format", "fixed_ts",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Correct out-of-order laundering timestamps.")
    parser.add_argument("patterns", type=Path, help="the *_Patterns.txt file from Kaggle")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    rows = fix_patterns(parse_file(args.patterns))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summarise(rows), indent=2))
    print(f"Saved {len(rows):,} rows to {args.out}")


if __name__ == "__main__":
    main()
