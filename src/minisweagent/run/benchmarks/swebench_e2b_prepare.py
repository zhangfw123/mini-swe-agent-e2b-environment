#!/usr/bin/env python3

"""Prepare E2B templates for SWE-bench instances ahead of a benchmark run."""

import concurrent.futures
import json
import re
import traceback
from collections import Counter
from pathlib import Path

import typer

from minisweagent.config import builtin_config_dir, get_config_from_spec
from minisweagent.run.benchmarks.swebench import (
    DATASET_MAPPING,
    filter_instances,
    get_swebench_docker_image_name,
    prepare_swebench_e2b_template,
)
from minisweagent.utils.log import add_file_handler, logger
from minisweagent.utils.serialize import recursive_merge

_HELP_TEXT = """Prepare reusable E2B templates for SWE-bench instances.

[not dim]
This command resolves the official SWE-bench Docker image for each selected instance
and makes sure a matching E2B template exists before you start the actual benchmark run.
[/not dim]
"""

_CONFIG_SPEC_HELP_TEXT = """Path to config files, filenames, or key-value pairs.

This command defaults to [bold green]swebench_e2b_auto.yaml[/bold green].
That config should define your E2B credentials and sandbox settings, but it should
[bold red]not[/bold red] set `environment.template`.

Multiple configs will be recursively merged.
"""

DEFAULT_CONFIG_FILE = builtin_config_dir / "benchmarks" / "swebench_e2b_auto.yaml"

app = typer.Typer(rich_markup_mode="rich", add_completion=False)


def _validate_e2b_prepare_config(config: dict) -> dict:
    env_config = dict(config.get("environment", {}))
    env_class = env_config.get("environment_class", "e2b")
    if env_class != "e2b":
        raise ValueError(
            "The swebench-prebuild-e2b command requires `environment.environment_class: e2b`."
        )
    if env_config.get("template"):
        raise ValueError(
            "The swebench-prebuild-e2b command expects `environment.template` to be unset. "
            "Use `swebench_e2b_auto.yaml` or remove the explicit template from your config."
        )
    return env_config


def _prepare_instance(env_config: dict, instance: dict) -> dict:
    image_name = get_swebench_docker_image_name(instance)
    template_name, status = prepare_swebench_e2b_template(env_config, instance, image_name)
    return {
        "instance_id": instance["instance_id"],
        "image_name": image_name,
        "template_name": template_name,
        "status": status,
    }


def _write_summary(output_path: Path, payload: dict):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2))


def _sanitize_path_fragment(value: str) -> str:
    fragment = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")
    return fragment or "dataset"


def _get_default_output_path(subset: str, split: str) -> Path:
    subset_fragment = _sanitize_path_fragment(subset)
    split_fragment = _sanitize_path_fragment(split)
    return Path.cwd() / f"swebench_e2b_templates_{subset_fragment}_{split_fragment}.json"


# fmt: off
@app.command(help=_HELP_TEXT)
def main(
    subset: str = typer.Option("verified", "--subset", help="SWEBench subset to use or path to a dataset", rich_help_panel="Data selection"),
    split: str = typer.Option("test", "--split", help="Dataset split", rich_help_panel="Data selection"),
    slice_spec: str = typer.Option("", "--slice", help="Slice specification (e.g., '0:5' for first 5 instances)", rich_help_panel="Data selection"),
    filter_spec: str = typer.Option("", "--filter", help="Filter instance IDs by regex", rich_help_panel="Data selection"),
    shuffle: bool = typer.Option(False, "--shuffle", help="Shuffle instances", rich_help_panel="Data selection"),
    workers: int = typer.Option(1, "-w", "--workers", help="Number of concurrent template builds", rich_help_panel="Basic"),
    output: str = typer.Option("", "-o", "--output", help="JSON file for the prebuild summary. Defaults to the current working directory.", rich_help_panel="Basic"),
    config_spec: list[str] = typer.Option([str(DEFAULT_CONFIG_FILE)], "-c", "--config", help=_CONFIG_SPEC_HELP_TEXT, rich_help_panel="Basic"),
) -> None:
    # fmt: on
    logger.info(f"Building E2B prebuild config from specs: {config_spec}")
    configs = [get_config_from_spec(spec) for spec in config_spec]
    configs.append({"environment": {"environment_class": "e2b"}})
    config = recursive_merge(*configs)
    env_config = _validate_e2b_prepare_config(config)

    output_path = Path(output) if output else _get_default_output_path(subset, split)
    add_file_handler(output_path.with_suffix(".log"))

    from datasets import load_dataset

    dataset_path = DATASET_MAPPING.get(subset, subset)
    logger.info(f"Loading dataset {dataset_path}, split {split}...")
    instances = list(load_dataset(dataset_path, split=split))
    instances = filter_instances(instances, filter_spec=filter_spec, slice_spec=slice_spec, shuffle=shuffle)

    logger.info(f"Preparing E2B templates for {len(instances)} SWE-bench instances with {workers} worker(s)")
    results = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(_prepare_instance, env_config, instance): instance["instance_id"]
            for instance in instances
        }
        for future in concurrent.futures.as_completed(futures):
            instance_id = futures[future]
            try:
                result = future.result()
                logger.info(
                    f"Prepared {result['instance_id']}: {result['status']} -> {result['template_name']}"
                )
            except Exception as e:
                logger.error(f"Failed to prepare template for {instance_id}: {e}", exc_info=True)
                result = {
                    "instance_id": instance_id,
                    "status": "error",
                    "error": str(e),
                    "traceback": traceback.format_exc(),
                }
            results.append(result)

    results.sort(key=lambda item: item["instance_id"])
    status_counts = dict(sorted(Counter(item["status"] for item in results).items()))
    payload = {
        "summary": {
            "subset": subset,
            "split": split,
            "workers": workers,
            "instance_count": len(instances),
            "status_counts": status_counts,
        },
        "results": results,
    }

    _write_summary(output_path, payload)
    logger.info(f"Wrote E2B prebuild summary to '{output_path}'")

    logger.info(f"E2B prebuild summary: {status_counts}")
    if status_counts.get("error", 0) > 0:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
