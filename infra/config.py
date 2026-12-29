"""Shared configuration loader and template renderer for Bash, Python, and Docker."""
import argparse
import json
import re
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).parent.parent
DEFAULT_ENV = ROOT / "infra" / "settings.example.env"
DATASETS_FILE = ROOT / "infra" / "datasets.json"
PLACEHOLDER_RE = re.compile(r"\$\{(AML_[A-Z_]+)\}")


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines, stripping comments and optional matching quotes."""
    values: dict[str, str] = {}
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"{path}:{line_no}: expected KEY=VALUE, got {raw!r}")
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        values[key] = val
    return values


def load_datasets(path: Path = DATASETS_FILE) -> dict[str, dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): {str(dk): str(dv) for dk, dv in v.items()} for k, v in data.items()}


def load_settings(dataset: str | None = None, env_path: Path = DEFAULT_ENV) -> dict[str, str]:
    """Merge deployment settings from an env file with the chosen dataset preset."""
    values = parse_env_file(env_path)
    chosen = dataset or values.get("AML_DATASET")
    datasets = load_datasets()
    if chosen not in datasets:
        valid = ", ".join(sorted(datasets))
        raise ValueError(f"Unknown dataset {chosen!r}; expected one of: {valid}")
    # Dataset preset fills defaults; explicit overrides in env_path win.
    return datasets[chosen] | values | {"AML_DATASET": chosen}


def render_template(text: str, settings: Mapping[str, str]) -> str:
    """Substitute ${AML_...} placeholders and fail loudly if any key is missing."""
    missing = sorted({name for name in PLACEHOLDER_RE.findall(text) if not settings.get(name)})
    if missing:
        raise ValueError(f"Missing required setting(s): {', '.join(missing)}")
    return PLACEHOLDER_RE.sub(lambda m: settings[m[1]], text)


def local_job_args(job_name: str, settings: Mapping[str, str], local_root: str) -> list[str]:
    """Render jobs/<job_name>.args.json into a spark-submit argv list for local runs."""
    raw = (ROOT / "jobs" / f"{job_name}.args.json").read_text(encoding="utf-8")
    rendered = render_template(raw, settings)
    flag_map = json.loads(rendered)
    bucket_prefix = f"s3://{settings['AML_BUCKET']}"
    argv: list[str] = []
    for flag, value in flag_map.items():
        text = str(value).replace(bucket_prefix, local_root)
        argv.extend((str(flag), text))
    return argv


def main() -> None:
    parser = argparse.ArgumentParser(description="Read shared AML pipeline configuration.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    exp = sub.add_parser("exports", help="Print shell export commands for an env file.")
    exp.add_argument("env_file", type=Path, nargs="?", default=ROOT / "infra" / "settings.env")
    exp.add_argument("--dataset", default=None)

    loc = sub.add_parser("local-args", help="Print NUL-delimited spark-submit flags for a Glue job.")
    loc.add_argument("job_name")
    loc.add_argument("--dataset", default="HI-Small")
    loc.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    loc.add_argument("--local-root", default="file:///bucket")

    args = parser.parse_args()
    if args.cmd == "exports":
        if not args.env_file.exists():
            sys.exit(f"{args.env_file} not found. Copy infra/settings.example.env to infra/settings.env first.")
        values = load_settings(dataset=args.dataset, env_path=args.env_file)
        for key, value in values.items():
            print(f"export {key}={shlex.quote(value)}")
    elif args.cmd == "local-args":
        values = load_settings(dataset=args.dataset, env_path=args.env_file)
        for item in local_job_args(args.job_name, values, args.local_root):
            sys.stdout.write(f"{item}\0")


if __name__ == "__main__":
    main()
