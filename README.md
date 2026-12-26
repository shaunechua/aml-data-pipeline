# AML blind spots

This project looks for money laundering in 32 million bank transfers. The data is cleaned and scored with AWS Glue and Athena, a LightGBM model ranks the accounts, and a Streamlit dashboard shows the results.

The data is IBM's synthetic [Transactions for Anti Money Laundering](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml). The results here use HI-Medium, which covers September 2022. We asked two questions:

1. **Can we spot the accounts that launder money?** Yes. Checking the 10% of accounts that LightGBM ranks highest finds 45% of the launderers. A simple score based on how many accounts each one deals with finds 26%, and picking at random finds 10%.
2. **Which money corridors are risky?** Transfers between countries are 3.5 times as likely to be laundering as transfers within one country. The Basel AML Index, which rates countries by risk, turned out to be a poor guide to which corridors are risky.

The model was trained on 1 to 8 September and measured on 11 and 12 September. 15 and 16 September are saved for a final test, which hasn't been run yet.

## Pipeline steps

In this diagram, "taint" is how much of an account's incoming money traces back to suspicious accounts, and a "cash-out" account is where suspicious money arrives and stays.

```mermaid
flowchart TD
    raw[Kaggle files in S3] --> clean[jobs/clean_transactions]
    raw --> parse[jobs/parse_patterns]
    clean --> transactions[(sql/01: transactions table)]
    parse --> split[sql/02 and 03: patterns, split, labels]
    transactions --> split
    transactions --> features[jobs/rule_features]
    features --> taint[jobs/rule_taint]
    features --> graph_step[steps/build_graph_features]
    taint --> graph_step
    taint --> train[steps/train]
    split --> train
    train --> evaluate[steps/evaluate]
    graph_step --> evaluate
    transactions --> alerts[sql/05: rule alerts]
    alerts --> q1[sql/06: Q1 cash-out ranking]
    alerts --> q2[sql/07: Q2 corridors]
    evaluate --> dashboard[dashboard]
    q2 --> dashboard
```

| Folder | Contents |
|---|---|
| `infra/` | Settings, a CloudFormation template, and Bash helpers |
| `jobs/` | Glue jobs, each with its settings (`<job>.json`) and flags (`<job>.args.json`) |
| `sql/` | Athena queries, numbered in the order they run, and reports in `reports/` |
| `steps/` | Python scripts that run on your computer, using files copied from S3 |
| `local/` | DuckDB queries and Python steps for the HI-Small demo |
| `dashboard/` | The Streamlit app and the HI-Medium results |
| `pilot/` | Earlier experiments, kept for reference |

## See the results

**Windows users:** Open the repository root in WSL to run the Bash commands in this README and the AWS CLI guide.

```bash
uv run streamlit run dashboard/app.py
```

## Run the pipeline

The [AWS CLI guide](docs/aws-cli-guide.md) covers setup, each step, and the flags for each job.

## Test it on your computer

Use Docker Compose with Linux containers. From the repository root, build the `jobs` image once:

```bash
docker compose build jobs
```

[AWS's Glue 5.0 image](https://docs.aws.amazon.com/glue/latest/dg/develop-local-docker-image.html) includes Java and Spark. The [Dockerfile](local/Dockerfile) gives `hadoop` ownership of `/bucket` for new volumes.

To explore the code, choose a shell:

```bash
docker compose run --rm jobs           # Bash
docker compose run --rm jobs pyspark   # PySpark
```

### Run the HI-Small demo

Download the HI-Small files from Kaggle, about 510 MB in total.

```bash
mkdir -p data/raw
for file in Trans.csv Patterns.txt accounts.csv; do
  curl --fail -L -o "data/raw/HI-Small_$file" \
    "https://www.kaggle.com/api/v1/datasets/download/ealtman2019/ibm-transactions-for-anti-money-laundering-aml/HI-Small_$file"
done
```

The Glue container sees `data/raw/` as `/bucket/raw/HI-Small/`.

Run all three Spark jobs in order with their settings from `jobs/*.args.json`:

```bash
docker compose run --rm jobs local/run_jobs.sh
```

The script runs only when you call it. Docker keeps the Parquet files in the `spark-data` volume between runs.

<details>
<summary>Run individual jobs with spark-submit</summary>

For a fresh dataset, run these in order. Wait for each job to finish before starting the next.

```bash
docker compose run --rm jobs spark-submit --driver-memory 3g jobs/clean_transactions.py \
  --JOB_NAME clean_transactions \
  --input_path file:///bucket/raw/HI-Small/HI-Small_Trans.csv \
  --output_path file:///bucket/processed/ \
  --id_prefix HI-SML-
```

```bash
docker compose run --rm jobs spark-submit --driver-memory 3g jobs/rule_features.py \
  --JOB_NAME rule_features \
  --transactions_path file:///bucket/processed/transactions/ \
  --periods 'train=2022-09-01:2022-09-05,val=2022-09-07:2022-09-08,test=2022-09-10:2022-09-10' \
  --output_path file:///bucket/results/rule-features/q1/
```

```bash
docker compose run --rm jobs spark-submit --driver-memory 3g jobs/rule_taint.py \
  --JOB_NAME rule_taint \
  --input_path file:///bucket/results/rule-features/q1/ \
  --hit_quantile 0.99 --rounds 3
```

</details>

To run the SQL, build graph features and train the models, start the optional `steps` container:

```bash
docker compose run --rm steps
```

Find the dashboard CSVs in `data/local/dashboard/` and the reports in `data/local/reports/`.

## Run the checks

```bash
uv run ruff check
uv run pyrefly check
uv run pytest
```

The Spark tests need Java 17. To skip them, add `--ignore tests/test_clean_transactions.py --ignore tests/test_rule_features.py --ignore tests/test_rule_taint.py`.

The SQL tests translate the files in `sql/` and run them in DuckDB on small tables. This catches logic errors, though you still need an AWS run to be sure that Athena accepts every statement.

## Known limits

The dataset has no country column, so we took each bank's country from names like "China Bank #561". Banks named after a city are grouped under the United States, which may be wrong for some of them.

## Credits

This started as a group project for the course IS459.
