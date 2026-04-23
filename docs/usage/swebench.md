# SWE-bench

!!! abstract "Overview"

    * We provide two scripts to run on the [SWE-bench](https://www.swebench.com/) benchmark.
    * `mini-extra swebench` runs on all task instances in batch mode.
    * `mini-extra swebench-single` runs on a single task instance with interactivity (useful for debugging).
    * You can also take a look at the runscripts to figure out how to build your own batch processing pipeline.

<figure markdown="span">
  <div class="gif-container gif-container-styled" data-glightbox-disabled>
    <img src="https://github.com/SWE-agent/swe-agent-media/blob/main/media/mini/png/swebench.png?raw=true"
         data-gif="https://github.com/SWE-agent/swe-agent-media/blob/main/media/mini/gif/swebench.gif?raw=true"
         alt="swebench" data-glightbox="false" width="600" />
  </div>
</figure>

## Usage

!!! warning "Docker container availability"

    The docker containers for Linux assume an x86 Linux architecture;
    you might not be able to run them on other architectures.


!!! tip "Quickstart"

    We provide two different scripts: `swebench` and `swebench-single`:

    === "Batch mode"

        Batch mode runs on all task instances in parallel.

        ```bash
        mini-extra swebench --help
        # or
        python src/minisweagent/run/benchmarks/swebench.py --help
        # Example:
        mini-extra swebench \
            --model anthropic/claude-sonnet-4-5-20250929 \
            --subset verified \
            --split test \
            --workers 4
        ```

        Basic flags:

        - `-o`, `--output` - Output directory
        - `-m`, `--model` - Model to use
        - `-c`, `--config` - Path to a config file (default: `swebench.yaml` in the `config` directory)
        - `-w`, `--workers` - Number of worker threads for parallel processing (default: `1`)

        Data selection flags:

        - `--subset` - SWEBench subset to use or path to a dataset (default: `lite`)
        - `--split` - Dataset split (default: `dev`)
        - `--slice` - Slice specification (e.g., '0:5' for first 5 instances)
        - `--filter` - Filter instance IDs by regex
        - `--shuffle` - Shuffle instances (default: `False`)
        - `--redo-existing` - Redo existing instances (default: `False`)

        Advanced flags:

        - `--environment-class` - Environment type to use (recommended: `docker` or `singularity`)

    === "Single instance (for debugging)"

        Single instance mode runs on a single task instance with interactivity. This is meant for debugging, and so unlike the batch mode command above, this will not produce a preds.json file.

        ```bash
        mini-extra swebench-single --help
        # or
        python src/minisweagent/run/benchmarks/swebench_single.py --help
        # Example:
        mini-extra swebench-single \
            --subset verified \
            --split test \
            --model anthropic/claude-sonnet-4-5-20250929 \
            -i sympy__sympy-15599
        # or
        mini-extra swebench-single \
            --subset verified \
            --split test \
            -m anthropic/claude-sonnet-4-5-20250929 \
            -i 0  # instance index
        ```

        Note: If you want to run the script without prompting for confirmation at exit,
        add the `--exit-immediately` flag.

        Basic flags:

        - `-m`, `--model` - Model to use
        - `-c`, `--config` - Path to a config file (default: `swebench.yaml` in the `config` directory)
        - `-o`, `--output` - Output trajectory file (default: saves to global config directory)

        Data selection flags:

        - `--subset` - SWEBench subset to use or path to a dataset (default: `lite`)
        - `--split` - Dataset split (default: `dev`)
        - `-i`, `--instance` - SWE-Bench instance ID (default: `0`)

        Advanced flags:

        - `--environment-class` - Environment type to use (recommended: `docker` or `singularity`)
        - `--exit-immediately` - Exit immediately when the agent wants to finish instead of prompting (default: `False`)

!!! tip "Evaluating on SWE-bench"

    You have two options to evaluate on SWE-bench: Our free cloud-based evaluation or the SWE-bench CLI.

    === "Cloud-based evaluation"

        You can use the [sb-cli](https://www.swebench.com/sb-cli/) for extremely fast, cloud-based evaluations
        (and it's free!). After installing it and getting a token, simply run:

        ```bash
        sb-cli submit swe-bench_verified test --predictions_path preds.json --run_id some-id-for-your-run
        ```

        Typically you will have results within 20 minutes (this is not limited by how many instances you run,
        but by the slowest-to-evaluate instance in SWE-bench).

    === "Local evaluation"

        You can also use a local installation of [SWE-bench](https://github.com/SWE-bench/SWE-bench)
        for evaluation:

        ```bash
        python -m swebench.harness.run_evaluation \
            --dataset_name princeton-nlp/SWE-bench_Verified \
            --predictions_path preds.jsonl \
            --max_workers <num_workers> \
            --run_id <run_id>
        ```

## FAQ

> Can I set global cost limits?

Yes, you can set global cost limits with the `MSWEA_GLOBAL_CALL_LIMIT` and `MSWEA_GLOBAL_COST_LIMIT` environment variables/global config.
See [global configuration](../advanced/global_configuration.md) for more details.

> What happens to uncompleted tasks when I abort with KeyboardInterrupt?

Trajectories are only saved upon completion, so most likely, you can just rerun the script to complete the tasks next time.
However, you should still check for `KeyboardInterrupt` in `preds.json` in case some tasks were aborted but saved.

> Certain tasks are being stuck even though I deleted the trajectories.

The completed instances are inferred from `preds.json`. Remove the corresponding items from the file.

> How can I run on a different dataset?

As long as it follows the SWE-bench format, you can use `--subset /path/to/your/dataset` to run on a custom dataset.
The dataset needs to be loadable as `datasets.load_dataset(path, split=split)`.

> Some progress runners are stuck at 'initializing task' for a very long time / time out

They might be pulling docker containers -- the run should start immediately the next time.
If you see timeouts because of `docker pull` operations, you might want to increase `environment.pull_timeout`
from the default of `120` (seconds).

> I have some docker issues

Try running the docker command manually to see what's going on (it should be printed out in the console).
Confirm that it's running with `docker ps`, and that you can use `docker exec -it <container-id> ls` to get some output.

> Docker isn't available on my HPC cluster.

You can use the singularity/apptainer backend by setting `environment.environment_class` to `singularity`
in your [agent config file](../advanced/yaml_configuration.md)
or specify `--environment-class singularity` from the command line

> Can I run SWE-bench on E2B instead of Docker?

Yes. If you set `environment.environment_class: e2b`, the SWE-bench runner can now derive the
official SWE-bench Docker image for each instance and automatically build a reusable E2B template
when `environment.template` is not set.

We provide a ready-to-layer config at
`src/minisweagent/config/benchmarks/swebench_e2b_auto.yaml`.
For example:

```bash
mini-extra swebench \
    --subset verified \
    --split test \
    --workers 4 \
    -c src/minisweagent/config/benchmarks/swebench.yaml \
    -c src/minisweagent/config/benchmarks/swebench_e2b_auto.yaml
```

The first run will spend extra time building missing templates. Later runs reuse the same
deterministic template names, so they only need to start sandboxes. The provided E2B config
also runs commands as `root` to better match the default SWE-bench Docker image behavior.

> Which local Python or conda environment should I use for E2B benchmark runs?

Use the repository's local virtual environment on your machine. You do not need to activate a
special local conda environment for the benchmark itself.

From the project root:

```bash
cd /path/to/mini-swe-agent
source .venv/bin/activate
```

If you prefer not to activate the environment in your shell, you can call the entry point through:

```bash
.venv/bin/python -m minisweagent.run.utilities.mini_extra --help
```

The important distinction is:

- The [bold green]local[/bold green] process (`mini-extra`, dataset loading, model requests, E2B API calls) runs in your repo's `.venv`
- The [bold green]actual benchmark commands[/bold green] run inside the remote E2B sandbox created from each SWE-bench image/template

> Can I prebuild E2B templates before starting the benchmark?

Yes. You can prewarm a subset or the full dataset ahead of time with:

```bash
mini-extra swebench-prebuild-e2b \
    --subset verified \
    --split test \
    --workers 4 \
    -c src/minisweagent/config/benchmarks/swebench_e2b_auto.yaml
```

This command does not run the agent or call the model. It only makes sure the reusable E2B
templates exist for the selected instances and writes a JSON summary file with the build results.
If you do not pass `--output`, the summary is written to the current working directory as
`./swebench_e2b_templates_<subset>_<split>.json`.

For a full end-to-end E2B workflow from the project root, the commands are:

```bash
cd /path/to/mini-swe-agent
source .venv/bin/activate

mini-extra swebench-prebuild-e2b \
    --subset verified \
    --split test \
    --workers 8 \
    -c src/minisweagent/config/benchmarks/swebench_e2b_auto.yaml

mini-extra swebench \
    --subset verified \
    --split test \
    --workers 4 \
    -o /tmp/swebench_verified_e2b \
    -c src/minisweagent/config/benchmarks/swebench_e2b_full.yaml
```

If you want to debug a single instance first:

```bash
cd /path/to/mini-swe-agent
source .venv/bin/activate

mini-extra swebench-single \
    --subset verified \
    --split test \
    -i astropy__astropy-7166 \
    -c src/minisweagent/config/benchmarks/swebench_e2b_full.yaml \
    -y \
    --exit-immediately
```

> Where do the outputs go, and can I choose them explicitly?

Yes.

- `mini-extra swebench -o /path/to/output_dir` writes the batch results to that directory.
  The directory contains `preds.json`, `minisweagent.log`, and one per-instance trajectory directory.
- `mini-extra swebench-single -o /path/to/run.traj.json` writes the single-instance trajectory file there.
  If you omit `-o`, it defaults to the global config directory.
- `mini-extra swebench-prebuild-e2b -o /path/to/templates.json` writes the E2B prebuild summary there.
  If you omit `-o`, it defaults to `./swebench_e2b_templates_<subset>_<split>.json` in the current directory.

> Will E2B sandboxes be deleted after each instance finishes?

Yes. The SWE-bench runners now explicitly call environment cleanup after each instance finishes,
including failure paths and startup-command failures, so the E2B backend does not rely only on
Python object destruction to kill remote sandboxes.

> Can I package the current setup for a Linux server that serves a local vLLM endpoint?

Yes. This repo now includes a Linux deployment bundle and a rebuild script:

```bash
bash server_bundle/build_linux_vllm_bundle.sh
```

That command writes `dist/mini-swe-agent-linux-vllm-bundle.tar.gz`. The unpack / bootstrap / verify
instructions live in `server_bundle/README.md`.

> Can I run a startup command in the environment?

Yes, you can use the `run.env_startup_command` config option to run a command in the environment before the agent starts.
For example:

```yaml
run:
  env_startup_command: "apt-get update && apt-get install -y python3-pip"
```

The command is rendered with the instance variables as template variables using `jinja2`.
For example, you could use

```yaml
run:
  env_startup_command: "git clone {{ repo_url }} . --force"
```

which might be particularly useful when running with environments like [`bubblewrap`](../reference/environments/bubblewrap.md).

> What environment can I use for SWE-bench?

See [this guide](../advanced/environments.md) for more details.

## Implementation

??? note "Default config"

    - [Read on GitHub](https://github.com/swe-agent/mini-swe-agent/blob/main/src/minisweagent/config/benchmarks/swebench.yaml)

    ```yaml
    --8<-- "src/minisweagent/config/benchmarks/swebench.yaml"
    ```

??? note "`swebench.py` run script"

    - [Read on GitHub](https://github.com/swe-agent/mini-swe-agent/blob/main/src/minisweagent/run/benchmarks/swebench.py)
    - [API reference](../reference/run/swebench.md)

    ```python
    --8<-- "src/minisweagent/run/benchmarks/swebench.py"
    ```

??? note "`swebench_single.py` run script"

    - [Read on GitHub](https://github.com/swe-agent/mini-swe-agent/blob/main/src/minisweagent/run/benchmarks/swebench_single.py)
    - [API reference](../reference/run/swebench_single.md)

    ```python
    --8<-- "src/minisweagent/run/benchmarks/swebench_single.py"
    ```

{% include-markdown "../_footer.md" %}
