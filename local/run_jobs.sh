set -eo pipefail
# The settings file is for AWS, where the dataset is HI-Medium.
source <(sed 's/^export AML_DATASET=.*/export AML_DATASET=HI-Small/' infra/settings.example.sh)
source infra/helpers.sh

run_job() {
  local flags
  fill_in "jobs/$1.args.json" > /dev/null
  flags=$(sed -n 's/.*"\(--[A-Za-z_]*\)": "\([^"]*\)".*/\1 \2/p' "infra/rendered/$1.args.json" |
    sed "s#s3://$AML_BUCKET#file:///bucket#g")
  echo "=== $1"
  # $flags has no quotes so that it splits into separate arguments.
  spark-submit --master "local[4]" --driver-memory 3g "jobs/$1.py" --JOB_NAME "$1" $flags
}

run_job clean_transactions
run_job rule_features
run_job rule_taint
