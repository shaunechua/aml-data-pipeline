# Dashboard

The dashboard has three pages: an overview, Q1 (which accounts launder money), and Q2 (which corridors are risky). By default it reads the committed HI-Medium CSV files in `dashboard/data/`. Set `AML_DASHBOARD_DATA` to open outputs from another run (such as `data/local/dashboard` or `data/dashboard`). Start it from the root of the repo:

```bash
uv run streamlit run dashboard/app.py
```

| File in `data/` | Written by |
|---|---|
| `eval_summary.csv`, `eval_deciles.csv`, `q1_top_accounts.csv`, `q1_shapes_val.csv` | `steps/evaluate.py` |
| `q2_corridors.csv` | `sql/reports/q2_corridors.sql` |

The files here are the results for HI-Medium, the dataset with 32 million transactions. To make new ones, follow the [AWS CLI guide](../docs/aws-cli-guide.md).
