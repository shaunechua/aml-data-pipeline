# Run the pipeline with the AWS CLI

This guide goes from the raw [Kaggle files](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml) to a finished dashboard.

Try it on HI-Small first. It has 5 million transactions, so setup mistakes are cheap to find. HI-Medium has 32 million, and it is the dataset behind the results in this repo. Based on AWS list prices in `us-east-1`, a full run should cost about $0.20 on HI-Small and $1 to $2 on HI-Medium.

## Before you start

You need:

- An AWS account.
- Access keys for CloudFormation, S3, Glue, Athena, and CloudWatch Logs. They must also let you create an IAM role and pass it to Glue.
- [AWS CLI version 2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html).
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python and the packages.

Run the commands from the root of this repo, one at a time. If one fails, fix it before you move on, because the later steps use its output.

## 1. Choose your settings

The bucket name, table names, and dates all come from one settings file. Make your own copy:

```bash
cp infra/settings.example.sh infra/settings.sh
```

Open `infra/settings.sh` and change `AML_BUCKET` to a name that nobody else uses. `AML_DATASET` is already set to `HI-Small`, and the dates are set to match.

Then load the settings and the helper commands. Do this again whenever you open a new terminal:

```bash
source infra/settings.sh
source infra/helpers.sh
```

Next, enter your access keys:

```bash
aws configure
```

If your keys came with a session token, add it with `aws configure set aws_session_token YOUR_TOKEN`. Then check that the keys work:

```bash
aws sts get-caller-identity
```

`InvalidClientTokenId` or `ExpiredToken` means that you need new keys.

## 2. Create the AWS resources

This creates a bucket, a role for the Glue jobs, a database for the table definitions, and an Athena workgroup:

```bash
aws cloudformation deploy --stack-name "$AML_PREFIX-base" --template-file infra/base.yaml \
  --capabilities CAPABILITY_NAMED_IAM --parameter-overrides BucketName="$AML_BUCKET" \
  DatabaseName="$AML_DATABASE" RoleName="$AML_ROLE" WorkgroupName="$AML_WORKGROUP"
```

Use a dedicated bucket because each run deletes and replaces files in it.

## 3. Upload the data

In the AWS console, open your bucket in S3 and upload the raw files. Keep the file names, and use these folders:

| File | Folder in the bucket |
|---|---|
| `HI-Small_Trans.csv` | `raw/HI-Small/` |
| `HI-Small_Patterns.txt` | `raw/HI-Small/` |
| `HI-Small_accounts.csv` | `raw/HI-Small/accounts/` |

For HI-Medium, replace `HI-Small` with `HI-Medium` in both the file and folder names. The accounts file needs a folder of its own because Athena reads every file it finds in a table's folder.

For local testing, put the same three HI-Small files directly in `data/raw/`. Git ignores that folder.

The pipeline also needs the Basel AML Index scores, which rate each country's money laundering risk. They are already in this repo:

```bash
aws s3 cp sql/reference/basel_scores.csv "s3://$AML_BUCKET/reference/basel_scores/"
```

## 4. Upload the job code and create the jobs

```bash
aws s3 sync jobs "s3://$AML_BUCKET/jobs/" --exclude "*" --include "*.py"

for job in clean_transactions parse_patterns rule_features rule_taint; do
  aws glue create-job --name "$AML_PREFIX-$job" --cli-input-json "$(fill_in "jobs/$job.json")"
done
```

`fill_in` puts your settings into a file, saves the result in `infra/rendered/`, and prints the path that the AWS CLI expects.

## 5. Clean the transactions

Run the job, then register its output as a table:

```bash
start_job clean_transactions
run_sql sql/01_transactions.sql
```

`start_job` starts a Glue job and waits for it to finish, printing the state every 15 seconds. To see the `aws` commands that it runs, go to [Start a job without the helper](#start-a-job-without-the-helper).

`run_sql` sends a file to Athena one statement at a time. You can run the same file again at any point. It clears the old output from S3 first.

## 6. Match the laundering patterns and split the data

The dataset lists the transfers in each laundering scheme without their transaction IDs. `parse_patterns` and `02_patterns.sql` match them up. `03_split_and_labels.sql` then splits the days into train, validation, and test periods, and labels the accounts that sent or received laundered money in each one.

```bash
start_job parse_patterns
run_sql sql/02_patterns.sql
run_sql sql/03_split_and_labels.sql
```

## 7. Score the accounts with rules

`rule_features` gives each account a score for how much it looks like a pass-through for money. `rule_taint` adds a taint score: how much of an account's incoming money traces back to accounts that already look suspicious.

Two workers are enough for HI-Small:

```bash
start_job rule_features --worker-type G.1X --number-of-workers 2
start_job rule_taint --worker-type G.1X --number-of-workers 2
```

For HI-Medium, leave out the extra options. The jobs then use 10 workers each:

```bash
start_job rule_features
start_job rule_taint
```

## 8. Count the graph shapes

This part runs on your computer. For each account, it counts how many accounts it pays, how many pay it, and how many loops of two or three accounts it belongs to. The code calls these counts motifs.

```bash
aws s3 sync "s3://$AML_BUCKET/results/rule-features/q1/" data/rule-features --delete
uv run python steps/build_graph_features.py --rule-features data/rule-features --out data/graph
aws s3 sync data/graph "s3://$AML_BUCKET/results/graph/" --delete
run_sql sql/04_graph_tables.sql
```

## 9. Train and evaluate the model

This also runs on your computer, and takes about 4 GB of free memory on HI-Medium. `train.py` trains LightGBM to rank the accounts. `evaluate.py` compares that ranking with a fixed score based on the graph shapes, and with a random order.

```bash
aws s3 sync "s3://$AML_BUCKET/results/q1b/account_labels/" data/account_labels --delete
uv run python steps/train.py --features data/rule-features/features --labels data/account_labels --out data/scores
uv run python steps/evaluate.py --scores data/scores/account_scores.csv --motifs data/graph/motifs --out dashboard/data
aws s3 cp data/scores/account_scores.csv "s3://$AML_BUCKET/results/scores/"
```

`evaluate.py` writes over the HI-Medium results in `dashboard/data`. Run `git restore dashboard/data` to get them back.

## 10. Rank cash-out accounts and compare corridors

`05_rule_alerts.sql` flags suspicious transactions. `06_q1_cashout.sql` follows that money and ranks the accounts where it ends up, and `07_q2_corridors.sql` compares laundering between pairs of countries. The last command saves the corridor table for the dashboard, in place of the HI-Medium one. `q1` and `q2` in the file names are the two questions in the [README](../README.md).

```bash
run_sql sql/05_rule_alerts.sql
run_sql sql/06_q1_cashout.sql
run_sql sql/07_q2_corridors.sql
run_sql sql/reports/q2_corridors.sql dashboard/data/q2_corridors.csv
```

There are four more reports in `sql/reports`:

| File | What it shows |
|---|---|
| `q1_top100.sql` | The 100 accounts where flagged money most likely ends up |
| `q1_hops.sql` | How many transfers away from the flagged activity those accounts are |
| `q1_precision.sql` | How many of the top 100 really received laundered money |
| `q2_summary.sql` | Laundering by type of corridor and by Basel score |

To save one, add a file name after the report, as in the last command above:

```bash
run_sql sql/reports/q1_top100.sql data/q1_top100.csv
```

## 11. Open the dashboard

```bash
uv run streamlit run dashboard/app.py
```

The dashboard reads its charts and tables from `dashboard/data`. The dates and totals in the page descriptions refer to HI-Medium.

## Job flags

Each job reads its flags from `jobs/<job>.args.json`. Values that look like `${AML_BUCKET}` come from `infra/settings.sh`, so change them there. You can edit everything else in the file directly. Start the job again to use the new values.

| Job | Flag | Meaning |
|---|---|---|
| `clean_transactions` | `--BUCKET` | Bucket name, without `s3://` |
| | `--INPUT_KEY` | Path of the raw transactions CSV in the bucket |
| | `--OUTPUT_PREFIX` | Folder for the `transactions/`, `rejected/`, and `dq_report/` output |
| | `--ID_PREFIX` | Text at the start of every transaction ID |
| `parse_patterns` | `--BUCKET` | Bucket name, without `s3://` |
| | `--INPUT_KEY` | Path of the raw patterns file in the bucket |
| | `--OUTPUT_KEY` | Path of the CSV that it writes |
| `rule_features` | `--transactions_path` | Folder of cleaned transactions |
| | `--periods` | Dates of each period, as `train=2022-09-01:2022-09-08,val=...,test=...`. Put train first, because it sets the exchange rates |
| | `--output_path` | Folder for the rule scores (`features_abd/`) and the totals per sender and receiver (`edges/`) |
| `rule_taint` | `--input_path` | The `--output_path` of `rule_features`. The job writes `features/` there too |
| | `--hit_quantile` | Taint starts from accounts with a rule score above this quantile. `0.99` means the top 1% |
| | `--rounds` | How many transfers away taint can spread |

The number of workers, the Glue version, and the timeout are in `jobs/<job>.json`.

## Start a job without the helper

Start the job and keep its run ID:

```bash
run=$(aws glue start-job-run --job-name "$AML_PREFIX-clean_transactions" \
  --arguments "$(fill_in jobs/clean_transactions.args.json)" --query JobRunId --output text | tr -d '\r')
```

Then check on it until it prints `SUCCEEDED`. If it fails, the error is on the same line:

```bash
aws glue get-job-run --job-name "$AML_PREFIX-clean_transactions" --run-id "$run" \
  --query "JobRun.[JobRunState,ErrorMessage]" --output text
```

## Change something and run it again

If you edited a job's Python file, repeat the `aws s3 sync jobs` command from step 4.

If you edited `jobs/<job>.json`, send the new settings to Glue. For example:

```bash
aws glue update-job --job-name "$AML_PREFIX-rule_taint" --job-update "$(fill_in jobs/rule_taint.json)"
```

To switch datasets, change `AML_DATASET` in `infra/settings.sh` and load the file again. The dates change with it. Repeat step 3, then carry on from step 5. The jobs from step 4 work for both datasets.

If you only changed the dates, load `infra/settings.sh` again and carry on from step 6.

## When something fails

`start_job` prints the run ID and the error when a job fails. To read the full log, replace `RUN_ID` with it:

```bash
MSYS_NO_PATHCONV=1 aws logs tail /aws-glue/jobs/output --log-stream-name-prefix RUN_ID --since 1d
```

`MSYS_NO_PATHCONV=1` stops Git Bash from turning the log name into a Windows path. It has no effect on other systems. Spark's own messages are in `/aws-glue/jobs/error`, and `parse_patterns` writes to `/aws-glue/python-jobs/output`.

If a command says that a setting is not set, or that `start_job` was not found, load `infra/settings.sh` and `infra/helpers.sh` again.

If Athena cancels a query for scanning too much data, it reached the workgroup's limit of 10 GiB, or about 5 cents. To raise it, repeat step 2 with `AthenaScanLimitBytes=` and a number of bytes at the end.

## Delete everything

AWS charges for the files in the bucket until you delete them. These commands remove the jobs, **every file in the bucket**, and the resources from step 2:

```bash
for job in clean_transactions parse_patterns rule_features rule_taint; do
  aws glue delete-job --job-name "$AML_PREFIX-$job"
done
aws s3 rm "s3://$AML_BUCKET" --recursive
aws cloudformation delete-stack --stack-name "$AML_PREFIX-base"
```
