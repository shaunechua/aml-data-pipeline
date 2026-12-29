import subprocess
import sys

import pytest

from infra.config import load_settings, local_job_args, parse_env_file, render_template


def test_parse_env_file_handles_comments_quotes_and_inline_comments(tmp_path):
    env_file = tmp_path / "settings.env"
    env_file.write_text(
        '# comment\nAML_BUCKET="my-bucket"\nAML_DATASET=HI-Small # inline note\nAML_PREFIX=\'aml\'\n',
        encoding="utf-8",
    )
    assert parse_env_file(env_file) == {
        "AML_BUCKET": "my-bucket",
        "AML_DATASET": "HI-Small",
        "AML_PREFIX": "aml",
    }


def test_load_settings_merges_dataset_preset_and_rejects_unknown_dataset(tmp_path):
    env_file = tmp_path / "settings.env"
    env_file.write_text("AML_BUCKET=test-bucket\nAML_DATASET=HI-Small\nAML_TRAIN_END=2022-09-06\n", encoding="utf-8")

    loaded = load_settings(env_path=env_file)
    assert loaded["AML_ID_PREFIX"] == "HI-SML-"
    assert loaded["AML_TRAIN_START"] == "2022-09-01"
    assert loaded["AML_TRAIN_END"] == "2022-09-06"

    with pytest.raises(ValueError, match="Unknown dataset"):
        load_settings(dataset="HI-Large", env_path=env_file)


def test_render_template_substitutes_and_raises_on_missing():
    assert render_template("s3://${AML_BUCKET}/${AML_DATASET}", {"AML_BUCKET": "b", "AML_DATASET": "HI-Small"}) == (
        "s3://b/HI-Small"
    )
    with pytest.raises(ValueError, match="AML_MISSING"):
        render_template("${AML_MISSING}", {})


def test_local_job_args_rewrites_bucket_uris_from_json():
    settings = load_settings(dataset="HI-Small")
    argv = local_job_args("clean_transactions", settings, "file:///bucket")
    assert argv == [
        "--input_path", "file:///bucket/raw/HI-Small/HI-Small_Trans.csv",
        "--output_path", "file:///bucket/processed/",
        "--id_prefix", "HI-SML-",
    ]


def test_cli_local_args_emits_nul_delimited_values():
    result = subprocess.run(
        [sys.executable, "-m", "infra.config", "local-args", "rule_taint", "--dataset", "HI-Small"],
        check=True,
        capture_output=True,
        text=True,
    )
    tokens = result.stdout.split("\0")[:-1]
    assert tokens == [
        "--input_path", "file:///bucket/results/rule-features/q1/",
        "--hit_quantile", "0.99",
        "--rounds", "3",
    ]
