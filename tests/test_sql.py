"""Runs the files in sql/ on small tables in DuckDB, translated from Athena's dialect.

This checks the logic without an AWS account. It does not check S3 locations or table formats.
"""
import re
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import pytest
import sqlglot

ROOT = Path(__file__).parent.parent
# Everything before "else" is the names and the HI-Medium dates.
HI_MEDIUM = (ROOT / "infra" / "settings.example.ps1").read_text(encoding="utf-8").split("} else {")[0]
SETTINGS = dict(re.findall(r"^\s*\$env:(AML_\w+)\s*=\s*'([^']*)'", HI_MEDIUM, flags=re.MULTILINE))


def statements(path: Path) -> list[str]:
    text = re.sub(r"\$\{(AML_\w+)\}", lambda m: SETTINGS[m[1]], path.read_text(encoding="utf-8"))
    return [s.strip() for s in re.sub(r"--.*", "", text).split(";") if s.strip()]


def run(con: duckdb.DuckDBPyConnection, name: str) -> duckdb.DuckDBPyConnection:
    """Runs one file. The test itself supplies the tables that Athena would read from S3."""
    sql = statements(ROOT / "sql" / name)
    external = {m[1] for s in sql if (m := re.match(r"CREATE EXTERNAL TABLE (\w+)", s))}
    for statement in sql:
        if statement.startswith(("CREATE EXTERNAL", "MSCK")) or statement.split()[-1] in external:
            continue
        statement = re.sub(r"WITH \(format = .*?\) AS", "AS", statement, flags=re.DOTALL)
        con.execute(sqlglot.transpile(statement, read="athena", write="duckdb")[0])
    return con


def transaction(number, when, sender, receiver, amount=100.0, laundering=0, payment_format="ACH"):
    ts = datetime.fromisoformat(when)
    return {
        "transaction_id": f"T{number:03}", "row_num": number, "txn_ts": ts,
        "from_bank": sender[0], "from_account": sender[1], "to_bank": receiver[0], "to_account": receiver[1],
        "amount_received": amount, "receiving_currency": "Euro", "amount_paid": amount, "payment_currency": "Euro",
        "payment_format": payment_format, "is_laundering": laundering, "transaction_date": f"{ts:%Y-%m-%d}",
    }


def acct(name):
    return ("001", name)


def database(rows) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.register("rows", pd.DataFrame(rows))
    con.execute("CREATE TABLE transactions AS SELECT * FROM rows")
    return con


def pattern(attempt, row, pattern_type="STACK"):
    return {
        "attempt_id": attempt, "pattern_type": pattern_type, "detail": "",
        "ts_raw": f"{row['txn_ts']:%Y/%m/%d %H:%M}",
        **{c: row[c] for c in ("from_bank", "from_account", "to_bank", "to_account", "amount_received",
                               "receiving_currency", "amount_paid", "payment_currency", "payment_format",
                               "is_laundering")},
    }


def test_split_follows_the_published_dates_and_flags_attempts_that_began_earlier():
    days = ["01", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17"]
    rows = [transaction(int(d), f"2022-09-{d} 10:00", acct("A"), acct("B"), laundering=1) for d in days]
    by_day = {d: row for d, row in zip(days, rows)}
    con = database(rows)
    con.register("p", pd.DataFrame([pattern(1, by_day["08"]), pattern(1, by_day["11"]), pattern(2, by_day["12"])]))
    con.execute("CREATE TABLE patterns_raw AS SELECT * FROM p")
    run(con, "02_patterns.sql")
    run(con, "03_split_and_labels.sql")

    split = con.execute("SELECT transaction_id, split, is_new_attempt FROM gbm_split").df().set_index("transaction_id")
    assert split.split.to_dict() == {
        "T001": "train", "T008": "train", "T009": "gap1", "T010": "gap1", "T011": "val", "T012": "val",
        "T013": "gap2", "T014": "gap2", "T015": "test", "T016": "test", "T017": "tail",
    }
    assert split.is_new_attempt["T011"] == 0
    assert split.is_new_attempt["T012"] == 1


def test_account_is_illicit_only_in_the_period_where_it_sent_or_received_laundering():
    con = database([
        transaction(1, "2022-09-02 10:00", acct("A"), acct("B"), laundering=1),
        transaction(2, "2022-09-11 10:00", acct("A"), acct("C")),
        transaction(3, "2022-09-17 10:00", acct("A"), acct("C"), laundering=1),
    ])
    con.execute("CREATE TABLE pattern_transactions (transaction_id text, attempt_id int, pattern_type text, txn_ts timestamp)")
    run(con, "03_split_and_labels.sql")

    labels = con.execute("SELECT period, acct, is_illicit FROM gbm_account_labels").fetchall()
    assert set(labels) == {
        ("train", "001|A", 1), ("train", "001|B", 1), ("val", "001|A", 0), ("val", "001|C", 0),
        ("test_tail", "001|A", 1), ("test_tail", "001|C", 1),
    }


def test_transaction_in_two_attempts_is_kept_once():
    row = transaction(1, "2022-09-02 10:00", acct("A"), acct("B"), amount=5331.44, laundering=1)
    con = database([row, transaction(2, "2022-09-02 10:00", acct("A"), acct("B"), amount=5331.45, laundering=1)])
    con.register("p", pd.DataFrame([pattern(7, row), pattern(3, row)]))
    con.execute("CREATE TABLE patterns_raw AS SELECT * FROM p")
    run(con, "02_patterns.sql")

    assert con.execute("SELECT transaction_id, attempt_id FROM pattern_transactions").fetchall() == [("T001", 3)]


@pytest.fixture
def alerts():
    def build(rows):
        con = database(rows)
        run(con, "05_rule_alerts.sql")
        return con, dict(con.execute("SELECT transaction_id, rules FROM rule_alerts").fetchall())
    return build


def fan(senders, day="2022-09-05"):
    return [transaction(i, f"{day} 10:00", acct(f"S{i}"), acct("HUB"), amount=i) for i in range(1, senders + 1)]


def test_fan_in_needs_ten_senders_in_one_day(alerts):
    _, nine = alerts(fan(9))
    _, ten = alerts(fan(10))
    assert nine == {}
    assert set(ten.values()) == {"fan_in"} and len(ten) == 10


def hops(*steps):
    start = datetime(2022, 9, 5)
    return [
        transaction(i, (start + timedelta(hours=hour)).isoformat(), acct(src), acct(dst), amount)
        for i, (hour, src, dst, amount) in enumerate(steps, 1)
    ]


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        pytest.param([(0, "A", "B", 100), (1, "B", "C", 95), (2, "C", "D", 90)], "chain", id="chain"),
        pytest.param([(0, "A", "B", 100), (1, "B", "C", 95), (2, "C", "A", 90)], "cycle", id="three-cycle"),
        pytest.param([(0, "A", "B", 100), (1, "B", "A", 95)], "cycle", id="two-cycle"),
        pytest.param([(2, "A", "B", 100), (1, "B", "C", 95), (3, "C", "D", 90)], None, id="out-of-order"),
        pytest.param([(0, "A", "B", 100), (30, "B", "C", 95), (31, "C", "D", 90)], None, id="too-slow"),
        pytest.param([(0, "A", "B", 100), (1, "B", "C", 50), (2, "C", "D", 45)], None, id="amount-differs"),
    ],
)
def test_path_rules(alerts, steps, expected):
    _, found = alerts(hops(*steps))
    assert found == ({f"T{i:03}": expected for i in range(1, len(steps) + 1)} if expected else {})


def test_cashout_ranking_follows_money_to_the_account_where_it_stays(alerts):
    hub_pays_sink = [
        transaction(20 + i, f"2022-09-06 1{i}:00", acct("HUB"), acct("SINK"), amount=1000 + i, laundering=1)
        for i in range(3)
    ]
    con, _ = alerts(fan(10) + hub_pays_sink)
    run(con, "06_q1_cashout.sql")

    top = run(con, "reports/q1_top100.sql").df().set_index("acct")
    assert top.sink_score["001|SINK"] == 3.0 and top.min_hop["001|SINK"] == 1
    assert top.sink_score["001|HUB"] == 2.5
    precision = run(con, "reports/q1_precision.sql").df().iloc[0]
    assert (precision.ranked_accounts, precision.hits, precision.precision_pct) == (2, 1, 50.0)


def test_corridors_take_the_country_from_the_bank_name(alerts):
    con, _ = alerts([
        transaction(1, "2022-09-05 10:00", ("0011", "A"), ("22", "B"), laundering=1),
        transaction(2, "2022-09-05 11:00", ("33", "C"), ("44", "D")),
    ])
    con.execute("""CREATE TABLE accounts_raw AS SELECT * FROM (VALUES
        ('China Bank #1', '11'), ('Bank of Dallas', '22'), ('Crytpo Bank #3', '33'), ('Crypto Bank #4', '44')
        ) AS a(bank_name, bank_id)""")
    con.execute(f"CREATE TABLE basel_scores AS SELECT * FROM read_csv('{(ROOT / 'sql/reference/basel_scores.csv').as_posix()}', all_varchar = true)")
    run(con, "07_q2_corridors.sql")

    report = run(con, "reports/q2_corridors.sql").df()
    corridors = {(r.from_country, r.to_country): (r.txns, r.laundering) for r in report.itertuples()}
    assert corridors == {("China", "United States"): (1, 1), ("Crypto (no country)", "Crypto (no country)"): (1, 0)}
    assert report.set_index("from_country").from_basel_score["China"] == 6.69
    published = pd.read_csv(ROOT / "dashboard" / "data" / "q2_corridors.csv", nrows=0)
    assert list(report.columns) == list(published.columns)

    scopes = run(con, "reports/q2_summary.sql").df().query("dimension == 'scope'").set_index("grp").txns.to_dict()
    assert scopes == {"cross-border": 1, "involves crypto": 1}


def test_every_setting_used_in_a_template_exists():
    templates = [*ROOT.glob("sql/**/*.sql"), *ROOT.glob("jobs/*.json")]
    used = {name for t in templates for name in re.findall(r"\$\{(\w+)\}", t.read_text(encoding="utf-8"))}
    assert used and used <= set(SETTINGS)
