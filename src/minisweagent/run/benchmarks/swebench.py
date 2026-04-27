#!/usr/bin/env python3

"""Run mini-SWE-agent on SWE-bench instances in batch mode."""
# Read this first: https://mini-swe-agent.com/latest/usage/swebench/  (usage docs)

import concurrent.futures
import hashlib
import json
import random
import re
import threading
import time
import traceback
from pathlib import Path

import typer
from jinja2 import StrictUndefined, Template
from rich.live import Live

from minisweagent import Environment
from minisweagent.agents.default import DefaultAgent
from minisweagent.config import builtin_config_dir, get_config_from_spec
from minisweagent.environments import get_environment
from minisweagent.models import get_model
from minisweagent.run.benchmarks.utils.batch_progress import RunBatchProgressManager
from minisweagent.utils.log import add_file_handler, logger
from minisweagent.utils.serialize import UNSET, recursive_merge

_HELP_TEXT = """Run mini-SWE-agent on SWEBench instances.

[not dim]
More information about the usage: [bold green]https://mini-swe-agent.com/latest/usage/swebench/[/bold green]
[/not dim]
"""

_CONFIG_SPEC_HELP_TEXT = """Path to config files, filenames, or key-value pairs.

[bold red]IMPORTANT:[/bold red] [red]If you set this option, the default config file will not be used.[/red]
So you need to explicitly set it e.g., with [bold green]-c swebench.yaml <other options>[/bold green]

Multiple configs will be recursively merged.

Examples:

[bold red]-c model.model_kwargs.temperature=0[/bold red] [red]You forgot to add the default config file! See above.[/red]

[bold green]-c swebench.yaml -c model.model_kwargs.temperature=0.5[/bold green]

[bold green]-c swebench.yaml -c agent.max_iterations=50[/bold green]
"""

DEFAULT_CONFIG_FILE = builtin_config_dir / "benchmarks" / "swebench.yaml"

DATASET_MAPPING = {
    "full": "princeton-nlp/SWE-Bench",
    "verified": "princeton-nlp/SWE-Bench_Verified",
    "lite": "princeton-nlp/SWE-Bench_Lite",
    "multimodal": "princeton-nlp/SWE-Bench_Multimodal",
    "multilingual": "swe-bench/SWE-Bench_Multilingual",
    "smith": "SWE-bench/SWE-smith",
    "_test": "klieret/swe-bench-dummy-test-dataset",
    "rebench": "nebius/SWE-rebench",
    "multi-swe-bench": "ByteDance-Seed/Multi-SWE-bench",
    "pro": "ScaleAI/SWE-bench_Pro",
    "swe-bench-pro": "ScaleAI/SWE-bench_Pro",
}

MULTI_LANGUAGE_DATASETS = {
    "multi-swe-bench": ["c", "cpp", "go", "java", "js", "python", "rust", "ts"],
}

DEFAULT_SPLITS = {
    "multi-swe-bench": "train",
    "ByteDance-Seed/Multi-SWE-bench": "train",
    "multilingual": "test",
    "swe-bench/SWE-Bench_Multilingual": "test",
    "pro": "test",
    "swe-bench-pro": "test",
    "ScaleAI/SWE-bench_Pro": "test",
}

app = typer.Typer(rich_markup_mode="rich", add_completion=False)
_OUTPUT_FILE_LOCK = threading.Lock()
_E2B_TEMPLATE_CACHE_LOCK = threading.Lock()
_E2B_TEMPLATE_READY: set[str] = set()
_E2B_TEMPLATE_BUILD_LOCKS: dict[str, threading.Lock] = {}


class ProgressTrackingAgent(DefaultAgent):
    """Simple wrapper around DefaultAgent that provides progress updates."""

    def __init__(self, *args, progress_manager: RunBatchProgressManager, instance_id: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self.progress_manager: RunBatchProgressManager = progress_manager
        self.instance_id = instance_id

    def step(self) -> dict:
        """Override step to provide progress updates."""
        self.progress_manager.update_instance_status(self.instance_id, f"Step {self.n_calls + 1:3d} (${self.cost:.2f})")
        return super().step()


def _mark_dataset_type(instances: list[dict], dataset_type: str) -> list[dict]:
    marked_instances = []
    for instance in instances:
        instance_dict = dict(instance)
        instance_dict["_dataset_type"] = dataset_type
        marked_instances.append(instance_dict)
    return marked_instances


def _resolve_multi_language_dataset_type(subset: str, dataset_path: str) -> str | None:
    if subset in MULTI_LANGUAGE_DATASETS:
        return subset

    dataset_path_obj = Path(dataset_path)
    if dataset_path_obj.is_dir():
        for dataset_type, languages in MULTI_LANGUAGE_DATASETS.items():
            if any((dataset_path_obj / language).is_dir() for language in languages):
                return dataset_type
    return None


def _get_default_split(subset: str, dataset_path: str, multi_language_dataset_type: str | None = None) -> str | None:
    if multi_language_dataset_type is not None:
        return DEFAULT_SPLITS.get(multi_language_dataset_type, "train")

    for candidate in (subset, dataset_path):
        if candidate in DEFAULT_SPLITS:
            return DEFAULT_SPLITS[candidate]
    return None


def _resolve_dataset_split(
    requested_split: str,
    available_splits: list[str],
    *,
    dataset_label: str,
    fallback_split: str | None = None,
) -> str:
    if requested_split in available_splits:
        return requested_split

    if fallback_split and fallback_split in available_splits:
        logger.info(f"{dataset_label} does not provide split {requested_split}; loading {fallback_split} instead")
        return fallback_split

    if len(available_splits) == 1:
        only_split = available_splits[0]
        logger.info(f"{dataset_label} only provides split {only_split}; loading {only_split} instead of {requested_split}")
        return only_split

    return requested_split


def _is_missing_split_error(error: Exception) -> bool:
    message = str(error).lower()
    return "unknown split" in message or "bad split" in message or "corresponds to no data" in message


def get_problem_statement(instance: dict) -> str:
    """Get problem statement from an instance, handling different dataset formats."""
    if "problem_statement" in instance:
        return instance["problem_statement"]

    title = instance.get("title", "")
    body = instance.get("body", "")
    if title and body:
        return f"{title}\n\n{body}"
    return title or body


def get_swebench_workdir(instance: dict, default_cwd: str = "/testbed") -> str:
    """Get the repository working directory for a SWE-bench instance."""
    if instance.get("dockerhub_tag"):
        return "/app"

    if instance.get("_dataset_type") != "multi-swe-bench":
        return default_cwd

    repo_name = instance.get("repo", "")
    if "/" in repo_name:
        repo_name = repo_name.rsplit("/", maxsplit=1)[-1]
    if not repo_name:
        parts = instance["instance_id"].split("__", maxsplit=1)
        if len(parts) == 2:
            repo_and_number = parts[1]
            last_hyphen_idx = repo_and_number.rfind("-")
            repo_name = repo_and_number[:last_hyphen_idx] if last_hyphen_idx > 0 else repo_and_number

    if repo_name:
        return f"/home/{repo_name}"
    return default_cwd


def _get_startup_commands(config: dict, instance: dict, *, workdir: str) -> list[str]:
    commands = []
    if startup_command := config.get("run", {}).get("env_startup_command"):
        commands.append(Template(startup_command, undefined=StrictUndefined).render(**instance, workdir=workdir))
    if before_repo_set_cmd := instance.get("before_repo_set_cmd"):
        commands.append(before_repo_set_cmd)
    return commands


def load_swebench_dataset(dataset_path: str, subset: str, split: str) -> list[dict]:
    """Load a SWE-bench compatible dataset, handling special cases like Multi-SWE-bench."""
    from datasets import load_dataset, load_from_disk

    dataset_path_obj = Path(dataset_path)
    multi_language_dataset_type = _resolve_multi_language_dataset_type(subset, dataset_path)
    fallback_split = _get_default_split(subset, dataset_path, multi_language_dataset_type)

    # Support local Hugging Face datasets saved via save_to_disk().
    if dataset_path_obj.is_dir() and (dataset_path_obj / "dataset_dict.json").exists():
        ds = load_from_disk(str(dataset_path_obj))
        resolved_split = _resolve_dataset_split(
            split,
            list(ds.keys()),
            dataset_label=str(dataset_path_obj),
            fallback_split=fallback_split,
        )

        instances = list(ds[resolved_split])
        if multi_language_dataset_type is not None:
            return _mark_dataset_type(instances, multi_language_dataset_type)
        return instances

    if multi_language_dataset_type is not None:
        languages = MULTI_LANGUAGE_DATASETS[multi_language_dataset_type]
        if split != "train":
            logger.info(
                f"{multi_language_dataset_type} only provides a train split; loading train instead of requested {split}"
            )

        all_instances: list[dict] = []
        for language in languages:
            try:
                logger.info(f"Loading {language} subset...")
                if dataset_path_obj.is_dir():
                    data_files = sorted(str(path) for path in (dataset_path_obj / language).glob("*.jsonl"))
                    if not data_files:
                        logger.warning(f"No JSONL files found for {language} subset in {dataset_path_obj}")
                        continue
                    ds = load_dataset("json", data_files=data_files, split="train")
                else:
                    ds = load_dataset(dataset_path, data_files=f"{language}/*.jsonl", split="train")

                language_instances = _mark_dataset_type(list(ds), multi_language_dataset_type)
                all_instances.extend(language_instances)
                logger.info(f"Loaded {len(language_instances)} instances from {language}")
            except Exception:
                logger.warning(f"Standard loading failed for {language}, trying direct JSONL loading...")
                try:
                    from huggingface_hub import HfApi, hf_hub_download

                    api = HfApi()
                    jsonl_files = [
                        file_name
                        for file_name in api.list_repo_files(dataset_path, repo_type="dataset")
                        if file_name.startswith(f"{language}/") and file_name.endswith(".jsonl")
                    ]
                    if not jsonl_files:
                        logger.warning(f"No remote JSONL files found for {language} subset")
                        continue

                    language_instances = []
                    for jsonl_file in jsonl_files:
                        local_path = hf_hub_download(dataset_path, jsonl_file, repo_type="dataset")
                        with Path(local_path).open(encoding="utf-8") as f:
                            for line in f:
                                if not line.strip():
                                    continue
                                language_instances.append(json.loads(line))

                    all_instances.extend(_mark_dataset_type(language_instances, multi_language_dataset_type))
                    logger.info(f"Loaded {len(language_instances)} instances from {language} via direct JSONL loading")
                except Exception as fallback_error:
                    logger.warning(f"Failed to load {language} subset: {fallback_error}")

        logger.info(f"Total loaded: {len(all_instances)} instances")
        return all_instances

    try:
        return list(load_dataset(dataset_path, split=split))
    except Exception as e:
        if fallback_split is None or split == fallback_split or not _is_missing_split_error(e):
            raise

        logger.info(f"{dataset_path} does not provide split {split}; loading {fallback_split} instead")
        return list(load_dataset(dataset_path, split=fallback_split))


def get_swebench_docker_image_name(instance: dict) -> str:
    """Get the image name for a SWEBench instance."""
    image_name = instance.get("image_name", None) or instance.get("docker_image", None)
    if image_name is None:
        if dockerhub_tag := instance.get("dockerhub_tag"):
            return f"jefzda/sweap-images:{dockerhub_tag}"

        iid = instance["instance_id"]
        if instance.get("_dataset_type") == "multi-swe-bench":
            parts = iid.split("__")
            if len(parts) == 2:
                org = parts[0]
                repo_and_number = parts[1]
                last_hyphen_idx = repo_and_number.rfind("-")
                if last_hyphen_idx > 0:
                    repo = repo_and_number[:last_hyphen_idx]
                    number = repo_and_number[last_hyphen_idx + 1 :]
                    return f"mswebench/{org}_m_{repo}:pr-{number}".lower()

        # Docker doesn't allow double underscore, so we replace them with a magic token
        id_docker_compatible = iid.replace("__", "_1776_")
        image_name = f"docker.io/swebench/sweb.eval.x86_64.{id_docker_compatible}:latest".lower()
    return image_name


def get_swebench_e2b_template_name(instance: dict, image_name: str) -> str:
    """Get a deterministic E2B template name for a SWEBench instance image."""
    instance_slug = re.sub(r"[^a-z0-9]+", "-", instance["instance_id"].lower()).strip("-")
    instance_slug = instance_slug[:40].rstrip("-") or "instance"
    image_hash = hashlib.sha1(image_name.encode("utf-8")).hexdigest()[:10]
    return f"mswea-{instance_slug}-{image_hash}"


def _get_e2b_template_class():
    try:
        from e2b import Template as E2BTemplate
    except ImportError as e:
        msg = "E2B benchmark support requires the optional dependency `mini-swe-agent[e2b]`."
        raise ImportError(msg) from e
    return E2BTemplate


def _get_e2b_api_kwargs(env_config: dict) -> dict:
    opts = {}
    if api_key := env_config.get("api_key"):
        opts["api_key"] = api_key
    if request_timeout := env_config.get("request_timeout"):
        opts["request_timeout"] = request_timeout
    return opts


def _get_e2b_template_build_lock(template_name: str) -> threading.Lock:
    with _E2B_TEMPLATE_CACHE_LOCK:
        return _E2B_TEMPLATE_BUILD_LOCKS.setdefault(template_name, threading.Lock())


def _e2b_template_exists(template_name: str, **api_kwargs) -> bool:
    E2BTemplate = _get_e2b_template_class()
    exists_method = getattr(E2BTemplate, "exists", None)
    if exists_method is not None:
        return exists_method(template_name, **api_kwargs)
    return E2BTemplate.alias_exists(template_name, **api_kwargs)


def prepare_swebench_e2b_template(env_config: dict, instance: dict, image_name: str) -> tuple[str, str]:
    """Resolve or build the E2B template for a SWE-Bench instance image."""
    if template_name := env_config.get("template"):
        return template_name, "configured"

    template_name = get_swebench_e2b_template_name(instance, image_name)
    with _E2B_TEMPLATE_CACHE_LOCK:
        if template_name in _E2B_TEMPLATE_READY:
            return template_name, "cached"

    api_kwargs = _get_e2b_api_kwargs(env_config)
    template_lock = _get_e2b_template_build_lock(template_name)
    with template_lock:
        with _E2B_TEMPLATE_CACHE_LOCK:
            if template_name in _E2B_TEMPLATE_READY:
                return template_name, "cached"

        if _e2b_template_exists(template_name, **api_kwargs):
            logger.info(f"Reusing existing E2B template '{template_name}'")
            status = "existing"
        else:
            logger.info(f"Building E2B template '{template_name}' from image '{image_name}'")
            E2BTemplate = _get_e2b_template_class()
            E2BTemplate.build(
                E2BTemplate().from_image(image_name),
                name=template_name,
                **api_kwargs,
            )
            logger.info(f"Built E2B template '{template_name}'")
            status = "built"

        with _E2B_TEMPLATE_CACHE_LOCK:
            _E2B_TEMPLATE_READY.add(template_name)
        return template_name, status


def ensure_swebench_e2b_template(env_config: dict, instance: dict, image_name: str) -> str:
    """Resolve or build the E2B template for a SWE-Bench instance image."""
    template_name, _ = prepare_swebench_e2b_template(env_config, instance, image_name)
    return template_name


def cleanup_environment(env: Environment | None, *, context: str = "") -> None:
    """Best-effort environment cleanup without masking the original failure."""
    if env is None:
        return
    cleanup = getattr(env, "cleanup", None)
    if cleanup is None:
        return
    try:
        cleanup()
    except Exception as e:
        context_msg = f" for {context}" if context else ""
        logger.warning(f"Failed to cleanup environment{context_msg}: {e}", exc_info=True)


def get_sb_environment(config: dict, instance: dict) -> Environment:
    env_config = dict(config.get("environment", {}))
    env_config["environment_class"] = env_config.get("environment_class", "docker")
    default_cwd = env_config.get("cwd") or "/testbed"
    if default_cwd in ["", "/testbed"]:
        env_config["cwd"] = get_swebench_workdir(instance, default_cwd)
    image_name = get_swebench_docker_image_name(instance)
    if env_config["environment_class"] in ["docker", "swerex_modal"]:
        env_config["image"] = image_name
    elif env_config["environment_class"] in ["singularity", "contree"]:
        env_config["image"] = "docker://" + image_name
    elif env_config["environment_class"] == "e2b":
        env_config["template"] = ensure_swebench_e2b_template(env_config, instance, image_name)
        env_config["user"] = env_config.get("user") or "root"

    env = get_environment(env_config)
    try:
        for startup_command in _get_startup_commands(config, instance, workdir=env_config.get("cwd", "")):
            out = env.execute({"command": startup_command})
            if out["returncode"] != 0:
                raise RuntimeError(f"Error executing startup command: {out}")
        return env
    except Exception:
        cleanup_environment(env, context=f"startup for {instance['instance_id']}")
        raise


def update_preds_file(output_path: Path, instance_id: str, model_name: str, result: str):
    """Update the output JSON file with results from a single instance."""
    with _OUTPUT_FILE_LOCK:
        output_data = {}
        if output_path.exists():
            output_data = json.loads(output_path.read_text())
        output_data[instance_id] = {
            "model_name_or_path": model_name,
            "instance_id": instance_id,
            "model_patch": result,
        }
        output_path.write_text(json.dumps(output_data, indent=2))


def remove_from_preds_file(output_path: Path, instance_id: str):
    """Remove an instance from the predictions file."""
    if not output_path.exists():
        return
    with _OUTPUT_FILE_LOCK:
        output_data = json.loads(output_path.read_text())
        if instance_id in output_data:
            del output_data[instance_id]
            output_path.write_text(json.dumps(output_data, indent=2))


def process_instance(
    instance: dict,
    output_dir: Path,
    config: dict,
    progress_manager: RunBatchProgressManager,
) -> None:
    """Process a single SWEBench instance."""
    instance_id = instance["instance_id"]
    instance_dir = output_dir / instance_id
    # avoid inconsistent state if something here fails and there's leftover previous files
    remove_from_preds_file(output_dir / "preds.json", instance_id)
    (instance_dir / f"{instance_id}.traj.json").unlink(missing_ok=True)
    model = get_model(config=config.get("model", {}))
    task = get_problem_statement(instance)

    progress_manager.on_instance_start(instance_id)
    progress_manager.update_instance_status(instance_id, "Pulling/starting environment")

    agent = None
    env = None
    exit_status = None
    result = None
    extra_info = {}

    try:
        env = get_sb_environment(config, instance)
        agent = ProgressTrackingAgent(
            model,
            env,
            progress_manager=progress_manager,
            instance_id=instance_id,
            **config.get("agent", {}),
        )
        info = agent.run(task)
        exit_status = info.get("exit_status")
        result = info.get("submission")
    except Exception as e:
        logger.error(f"Error processing instance {instance_id}: {e}", exc_info=True)
        exit_status, result = type(e).__name__, ""
        extra_info = {"traceback": traceback.format_exc(), "exception_str": str(e)}
    finally:
        if agent is not None:
            traj_path = instance_dir / f"{instance_id}.traj.json"
            agent.save(
                traj_path,
                {
                    "info": {
                        "exit_status": exit_status,
                        "submission": result,
                        **extra_info,
                    },
                    "instance_id": instance_id,
                },
            )
            logger.info(f"Saved trajectory to '{traj_path}'")
        cleanup_environment(env, context=instance_id)
        update_preds_file(output_dir / "preds.json", instance_id, model.config.model_name, result)
        progress_manager.on_instance_end(instance_id, exit_status)


def filter_instances(
    instances: list[dict], *, filter_spec: str, slice_spec: str = "", shuffle: bool = False
) -> list[dict]:
    """Filter and slice a list of SWEBench instances."""
    if shuffle:
        instances = sorted(instances.copy(), key=lambda x: x["instance_id"])
        random.seed(42)
        random.shuffle(instances)
    before_filter = len(instances)
    instances = [instance for instance in instances if re.match(filter_spec, instance["instance_id"])]
    if (after_filter := len(instances)) != before_filter:
        logger.info(f"Instance filter: {before_filter} -> {after_filter} instances")
    if slice_spec:
        values = [int(x) if x else None for x in slice_spec.split(":")]
        instances = instances[slice(*values)]
        if (after_slice := len(instances)) != before_filter:
            logger.info(f"Instance slice: {before_filter} -> {after_slice} instances")
    return instances


# fmt: off
@app.command(help=_HELP_TEXT)
def main(
    subset: str = typer.Option("lite", "--subset", help="SWEBench subset to use or path to a dataset", rich_help_panel="Data selection"),
    split: str = typer.Option("dev", "--split", help="Dataset split", rich_help_panel="Data selection"),
    slice_spec: str = typer.Option("", "--slice", help="Slice specification (e.g., '0:5' for first 5 instances)", rich_help_panel="Data selection"),
    filter_spec: str = typer.Option("", "--filter", help="Filter instance IDs by regex", rich_help_panel="Data selection"),
    shuffle: bool = typer.Option(False, "--shuffle", help="Shuffle instances", rich_help_panel="Data selection"),
    output: str = typer.Option("", "-o", "--output", help="Output directory", rich_help_panel="Basic"),
    workers: int = typer.Option(1, "-w", "--workers", help="Number of worker threads for parallel processing", rich_help_panel="Basic"),
    model: str | None = typer.Option(None, "-m", "--model", help="Model to use", rich_help_panel="Basic"),
    model_class: str | None = typer.Option(None, "--model-class", help="Model class to use (e.g., 'anthropic' or 'minisweagent.models.anthropic.AnthropicModel')", rich_help_panel="Advanced"),
    redo_existing: bool = typer.Option(False, "--redo-existing", help="Redo existing instances", rich_help_panel="Data selection"),
    config_spec: list[str] = typer.Option([str(DEFAULT_CONFIG_FILE)], "-c", "--config", help=_CONFIG_SPEC_HELP_TEXT, rich_help_panel="Basic"),
    environment_class: str | None = typer.Option(None, "--environment-class", help="Environment type to use. Recommended are docker or singularity", rich_help_panel="Advanced"),
) -> None:
    # fmt: on
    output_path = Path(output)
    output_path.mkdir(parents=True, exist_ok=True)
    logger.info(f"Results will be saved to {output_path}")
    add_file_handler(output_path / "minisweagent.log")

    dataset_path = DATASET_MAPPING.get(subset, subset)
    logger.info(f"Loading dataset {dataset_path}, split {split}...")
    instances = load_swebench_dataset(dataset_path, subset, split)

    instances = filter_instances(instances, filter_spec=filter_spec, slice_spec=slice_spec, shuffle=shuffle)
    if not redo_existing and (output_path / "preds.json").exists():
        existing_instances = list(json.loads((output_path / "preds.json").read_text()).keys())
        logger.info(f"Skipping {len(existing_instances)} existing instances")
        instances = [instance for instance in instances if instance["instance_id"] not in existing_instances]
    logger.info(f"Running on {len(instances)} instances...")

    logger.info(f"Building agent config from specs: {config_spec}")
    configs = [get_config_from_spec(spec) for spec in config_spec]
    configs.append({
        "environment": {"environment_class": environment_class or UNSET},
        "model": {"model_name": model or UNSET, "model_class": model_class or UNSET},
    })
    config = recursive_merge(*configs)

    progress_manager = RunBatchProgressManager(len(instances), output_path / f"exit_statuses_{time.time()}.yaml")

    def process_futures(futures: dict[concurrent.futures.Future, str]):
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except concurrent.futures.CancelledError:
                pass
            except Exception as e:
                instance_id = futures[future]
                logger.error(f"Error in future for instance {instance_id}: {e}", exc_info=True)
                progress_manager.on_uncaught_exception(instance_id, e)

    with Live(progress_manager.render_group, refresh_per_second=4):
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(process_instance, instance, output_path, config, progress_manager): instance[
                    "instance_id"
                ]
                for instance in instances
            }
            try:
                process_futures(futures)
            except KeyboardInterrupt:
                logger.info("Cancelling all pending jobs. Press ^C again to exit immediately.")
                for future in futures:
                    if not future.running() and not future.done():
                        future.cancel()
                process_futures(futures)


if __name__ == "__main__":
    app()
