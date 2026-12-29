# Earlier experiments

We used these to work out the approach before building the pipeline. They are kept for reference.

| File | What it is |
|---|---|
| `build_db.py`, `q1_pilot.py`, `q2_pilot.py` | A trial in DuckDB of the two questions in the main [README](../README.md) |
| `validate.py`, `audit.py`, `test_validate.py` | Checks on the raw data |
| `split_choice/` | How the train, validation, and test dates were chosen |
| `lightgbm_colab.ipynb` | The Colab notebook that `steps/train.py` is based on. It also has a breakdown of how well the model finds laundering schemes that began after training |
| `neo4j_setup.md` | How to run the Neo4j graph database on EC2. It was used to find chains and cycles of transfers |
| `fix_timestamps.py`, `optional_timestamp_fix.sql`, `aml_common/` | Out-of-order timestamp repair helper and shared pilot parsers/tracer |
| `basel_2025.csv` | Country risk scores from the 2025 Basel AML Index, used by the DuckDB trial |

Run the DuckDB trial from the root of the repo:

```bash
uv run python pilot/build_db.py /path/to/data
uv run python pilot/q2_pilot.py
uv run python pilot/q1_pilot.py
```

`/path/to/data` holds six files from [Kaggle](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml): `HI-Medium_Trans.csv`, `HI-Medium_accounts.csv`, `HI-Medium_Patterns.txt`, and the same three for `LI-Medium`. `build_db.py` takes about 4 minutes and 14 GB of memory, and writes `pilot/aml.duckdb`.
