import json
from pathlib import Path
from unittest.mock import patch

import pytest
import typer
from typer.testing import CliRunner

from minisweagent.run.benchmarks import swebench_e2b_prepare
from minisweagent.run.utilities import mini_extra


def test_swebench_e2b_prepare_writes_summary(tmp_path):
    output_path = tmp_path / "prebuild.json"
    instances = [
        {"instance_id": "repo__one"},
        {"instance_id": "repo__two"},
    ]

    with (
        patch("minisweagent.run.benchmarks.swebench_e2b_prepare.load_swebench_dataset", return_value=instances),
        patch("minisweagent.run.benchmarks.swebench_e2b_prepare.add_file_handler"),
        patch(
            "minisweagent.run.benchmarks.swebench_e2b_prepare.prepare_swebench_e2b_template",
            side_effect=[("template-one", "built"), ("template-two", "existing")],
        ),
    ):
        swebench_e2b_prepare.main(
            subset="_test",
            split="test",
            slice_spec="",
            filter_spec="",
            shuffle=False,
            workers=2,
            output=str(output_path),
            config_spec=['environment.api_key="test-key"'],
        )

    payload = json.loads(output_path.read_text())
    assert payload["summary"]["instance_count"] == 2
    assert payload["summary"]["status_counts"] == {"built": 1, "existing": 1}
    assert payload["results"][0]["instance_id"] == "repo__one"
    assert payload["results"][0]["template_name"] == "template-one"
    assert payload["results"][1]["instance_id"] == "repo__two"
    assert payload["results"][1]["template_name"] == "template-two"


def test_swebench_e2b_prepare_defaults_output_to_current_directory(tmp_path, monkeypatch):
    instances = [{"instance_id": "repo__one"}]
    monkeypatch.chdir(tmp_path)

    with (
        patch("minisweagent.run.benchmarks.swebench_e2b_prepare.load_swebench_dataset", return_value=instances),
        patch("minisweagent.run.benchmarks.swebench_e2b_prepare.add_file_handler"),
        patch(
            "minisweagent.run.benchmarks.swebench_e2b_prepare.prepare_swebench_e2b_template",
            return_value=("template-one", "built"),
        ),
    ):
        swebench_e2b_prepare.main(
            subset="verified",
            split="test",
            slice_spec="",
            filter_spec="",
            shuffle=False,
            workers=1,
            output="",
            config_spec=['environment.api_key="test-key"'],
        )

    output_path = Path(tmp_path) / "swebench_e2b_templates_verified_test.json"
    payload = json.loads(output_path.read_text())
    assert payload["summary"]["status_counts"] == {"built": 1}
    assert payload["results"][0]["template_name"] == "template-one"


def test_swebench_e2b_prepare_rejects_explicit_template():
    runner = CliRunner()

    result = runner.invoke(
        swebench_e2b_prepare.app,
        ["--config", 'environment.template="fixed-template"', "--config", 'environment.api_key="test-key"'],
    )

    assert result.exit_code != 0
    assert "expects `environment.template` to be unset" in str(result.exception)


def test_swebench_e2b_prepare_exits_nonzero_on_failures(tmp_path):
    output_path = tmp_path / "prebuild.json"
    instances = [{"instance_id": "repo__one"}]

    with (
        patch("minisweagent.run.benchmarks.swebench_e2b_prepare.load_swebench_dataset", return_value=instances),
        patch("minisweagent.run.benchmarks.swebench_e2b_prepare.add_file_handler"),
        patch(
            "minisweagent.run.benchmarks.swebench_e2b_prepare.prepare_swebench_e2b_template",
            side_effect=RuntimeError("build failed"),
        ),
    ):
        with pytest.raises(typer.Exit) as exc_info:
            swebench_e2b_prepare.main(
                subset="_test",
                split="test",
                slice_spec="",
                filter_spec="",
                shuffle=False,
                workers=1,
                output=str(output_path),
                config_spec=['environment.api_key="test-key"'],
            )

    assert exc_info.value.exit_code == 1
    payload = json.loads(output_path.read_text())
    assert payload["summary"]["status_counts"] == {"error": 1}
    assert payload["results"][0]["error"] == "build failed"


def test_mini_extra_docstring_lists_swebench_prebuild():
    docstring = mini_extra.get_docstring()

    assert "swebench-prebuild-e2b" in docstring
