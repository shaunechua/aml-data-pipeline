# Load from the repo root:
#   source infra/helpers.sh
#   load_settings                 # reads infra/settings.env and infra/datasets.json
#
# On Windows, the AWS CLI ends each line with a carriage return, which would become part of
# every ID it prints. "tr -d '\r'" removes it.

_aml_python() {
  if python3 -c "" 2>/dev/null; then
    python3 "$@"
  elif python -c "" 2>/dev/null; then
    python "$@"
  else
    uv run python "$@"
  fi
}

# Loads infra/settings.env (or a custom env path) merged with infra/datasets.json.
load_settings() {
  local env_file="${1:-infra/settings.env}" exports
  exports=$(_aml_python -m infra.config exports "$env_file") || return 1
  eval "$exports"
}

# Fills in ${AML_...} from the loaded settings and prints a file:// path for the AWS CLI.
fill_in() {
  local text name
  text=$(tr -d '\r' < "$1") || return 1
  for name in $(grep -oE '\$\{AML_[A-Z_]+\}' <<< "$text" | tr -d '${}' | sort -u); do
    if [ -z "${!name}" ]; then
      echo "$name is not set. Run: source infra/helpers.sh && load_settings" >&2
      return 1
    fi
    text=${text//"\${$name}"/${!name}}
  done
  mkdir -p infra/rendered
  printf '%s\n' "$text" > "infra/rendered/$(basename "$1")"
  echo "file://infra/rendered/$(basename "$1")"
}

# Starts a Glue job with its flags from jobs/<name>.args.json and waits for it to finish.
# Extra arguments go to "aws glue start-job-run", for example --number-of-workers 2.
start_job() {
  local job="$AML_PREFIX-$1" flags run state
  flags=$(fill_in "jobs/$1.args.json") || return 1
  shift
  run=$(aws glue start-job-run --job-name "$job" --arguments "$flags" --query JobRunId --output text "$@" | tr -d '\r')
  if [ -z "$run" ]; then
    echo "$job did not start" >&2
    return 1
  fi
  echo "$job started, run $run"
  while true; do
    sleep 15
    state=$(aws glue get-job-run --job-name "$job" --run-id "$run" --query JobRun.JobRunState --output text | tr -d '\r')
    echo "  $state"
    case "$state" in
      STARTING | RUNNING | STOPPING | WAITING) ;;
      SUCCEEDED) return 0 ;;
      *) break ;;
    esac
  done
  echo "$job failed: $(aws glue get-job-run --job-name "$job" --run-id "$run" --query JobRun.ErrorMessage --output text)" >&2
  return 1
}

# Runs every statement in a .sql file. Athena accepts one statement per call.
# With a second argument, saves the result of the last statement there as CSV.
run_sql() {
  local file statement folder id state number=0
  file=$(fill_in "$1") || return 1
  # The statements come in on descriptor 3, so that aws cannot read them from standard input.
  while IFS= read -r -d ';' statement <&3; do
    number=$((number + 1))
    # Athena refuses to create a table in a folder that still holds files from an earlier run.
    folder=$(sed -n "s/.*external_location *= *'\([^']*\)'.*/\1/p" <<< "$statement")
    if [ -n "$folder" ]; then
      aws s3 rm "$folder" --recursive --only-show-errors || return 1
    fi
    printf '%s\n' "$statement" > infra/rendered/statement.sql
    id=$(aws athena start-query-execution --work-group "$AML_WORKGROUP" \
      --query-execution-context "Database=$AML_DATABASE" \
      --query-string file://infra/rendered/statement.sql \
      --query QueryExecutionId --output text | tr -d '\r')
    if [ -z "$id" ]; then
      echo "statement $number of $1 did not start" >&2
      return 1
    fi
    while true; do
      sleep 2
      state=$(aws athena get-query-execution --query-execution-id "$id" --query QueryExecution.Status.State --output text | tr -d '\r')
      case "$state" in QUEUED | RUNNING) ;; *) break ;; esac
    done
    if [ "$state" != SUCCEEDED ]; then
      echo "statement $number of $1 failed: $(aws athena get-query-execution --query-execution-id "$id" --query QueryExecution.Status.StateChangeReason --output text)" >&2
      return 1
    fi
    echo "  statement $number done"
  done 3< <(sed '/^[[:space:]]*--/d' "${file#file://}")
  if [ -n "$2" ]; then
    aws s3 cp "$(aws athena get-query-execution --query-execution-id "$id" --query QueryExecution.ResultConfiguration.OutputLocation --output text | tr -d '\r')" "$2" --only-show-errors
  fi
}
