import collections
import csv
import io
import re
import sys


def parse(text: str) -> tuple[str, dict]:
    """Patterns.txt as a headerless CSV, and counts of what was read.

    Each row starts with the attempt's number, type and details. The 11 columns of the
    transaction follow.
    """
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    attempt, pattern_type, detail = 0, None, None
    written, skipped, types = 0, 0, collections.Counter()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("BEGIN LAUNDERING ATTEMPT"):
            attempt += 1
            m = re.match(r"BEGIN LAUNDERING ATTEMPT\s*-\s*([A-Z\-]+)\s*:?\s*(.*)", line)
            pattern_type, detail = (m.group(1), m.group(2)) if m else ("UNKNOWN", line)
            types[pattern_type] += 1
            continue
        if line.startswith("END LAUNDERING ATTEMPT"):
            pattern_type = None
            continue
        fields = next(csv.reader([line]))
        if pattern_type is None or len(fields) != 11:
            skipped += 1
            continue
        writer.writerow([attempt, pattern_type, detail, *fields])
        written += 1
    counts = {
        "attempts": attempt,
        "lines_written": written,
        "lines_skipped": skipped,
        "attempts_by_type": dict(types),
    }
    return out.getvalue(), counts


def main() -> None:
    # awsglue only exists on Glue, so it is imported here to keep parse() usable elsewhere.
    import boto3
    from awsglue.utils import getResolvedOptions

    args = getResolvedOptions(sys.argv, ["BUCKET", "INPUT_KEY", "OUTPUT_KEY"])
    s3 = boto3.client("s3")
    text = s3.get_object(Bucket=args["BUCKET"], Key=args["INPUT_KEY"])["Body"].read().decode("utf-8")
    rows, counts = parse(text)
    s3.put_object(Bucket=args["BUCKET"], Key=args["OUTPUT_KEY"], Body=rows.encode("utf-8"))
    print(counts)


if __name__ == "__main__":
    main()
