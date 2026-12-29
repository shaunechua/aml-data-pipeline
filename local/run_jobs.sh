set -eo pipefail

run_job() {
  local -a args
  mapfile -d '' -t args < <(
    python3 -B -m infra.config local-args "$1" --dataset HI-Small --local-root file:///bucket
  )
  echo "=== $1"
  spark-submit --master "local[4]" --driver-memory 3g "jobs/$1.py" --JOB_NAME "$1" "${args[@]}"
}

run_job clean_transactions
run_job rule_features
run_job rule_taint
