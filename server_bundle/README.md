# Linux / vLLM Server Bundle

This bundle is the recommended way to move the current `mini-swe-agent` setup to a Linux server
that will run against a locally hosted vLLM endpoint.

## Bundle location

The generated archive lives at:

```bash
dist/mini-swe-agent-linux-vllm-bundle.tar.gz
```

If you need to rebuild it from the source checkout, run:

```bash
bash server_bundle/build_linux_vllm_bundle.sh
```

That rebuild step intentionally strips `__pycache__` / `.pyc` files and does not copy the
local secret-bearing E2B configs from `src/minisweagent/config/benchmarks/`.

## Important limitation

The current local environment was built on:

- macOS
- arm64
- Python 3.12

Because of the operating system and architecture mismatch, you should **not** copy the current
local `.venv` or conda directory directly to a Linux server and expect it to work.

To maximize reproducibility, this bundle uses:

- the current project source snapshot
- `pyproject.toml`
- `uv.lock`
- a Linux conda bootstrap file
- server-side setup and verification scripts

## Recommended layout on the server

Use **two separate environments** on the Linux server:

1. A `mini-swe-agent` environment for orchestration, dataset loading, E2B calls, and benchmark runs
2. A `vllm` environment for model serving

This separation reduces dependency conflicts between `vllm` / CUDA / PyTorch and the benchmark toolchain.

## What is included

- `pyproject.toml`
- `uv.lock`
- `src/minisweagent/`
- `server_bundle/environment.linux.yml`
- `server_bundle/bootstrap_mini_env.sh`
- `server_bundle/verify_mini_env.sh`
- `server_bundle/configs/swebench_e2b_vllm_override.example.yaml`
- `server_bundle/configs/vllm_registry.example.json`

## Server requirements

- Linux
- Conda or Miniconda installed
- Python 3.12 available through conda
- Network access to install Python dependencies
- If using local inference: a separate working vLLM deployment on the server
- If using E2B: a valid `E2B_API_KEY`

## Step 1: unpack the bundle

```bash
tar -xzf mini-swe-agent-linux-vllm-bundle.tar.gz
cd mini-swe-agent-linux-vllm-bundle
```

## Step 2: create the mini-swe-agent environment

```bash
bash server_bundle/bootstrap_mini_env.sh mini-swe-agent
```

This will:

- create or update a conda environment
- activate it
- install the project into the active conda environment with:
  - `uv sync --active --frozen --extra e2b --no-dev`

## Step 3: prepare local vLLM config

Copy the example files:

```bash
cp server_bundle/configs/swebench_e2b_vllm_override.example.yaml server_bundle/configs/swebench_e2b_vllm_override.yaml
cp server_bundle/configs/vllm_registry.example.json server_bundle/configs/vllm_registry.json
```

Then edit:

- `server_bundle/configs/swebench_e2b_vllm_override.yaml`
- `server_bundle/configs/vllm_registry.json`

Update:

- the local vLLM model name
- the model registry entry
- the vLLM endpoint, if not `http://127.0.0.1:8000/v1`

## Step 4: set required environment variables

If you are using E2B:

```bash
export E2B_API_KEY="your-e2b-api-key"
```

If you want mini-swe-agent logs and global state in a local writable directory:

```bash
export MSWEA_GLOBAL_CONFIG_DIR="$PWD/.mswea"
```

## Step 5: verify the environment

```bash
bash server_bundle/verify_mini_env.sh
```

Optional: verify your vLLM endpoint:

```bash
curl -fsS http://127.0.0.1:8000/v1/models
```

## Step 6: run template prebuild and benchmark

Prebuild E2B templates:

```bash
mini-extra swebench-prebuild-e2b \
  --subset verified \
  --split test \
  --workers 8 \
  -c server_bundle/configs/swebench_e2b_vllm_override.yaml
```

Run the benchmark:

```bash
mini-extra swebench \
  --subset verified \
  --split test \
  --workers 4 \
  -o ./runs/swebench_verified_e2b_vllm \
  -c src/minisweagent/config/benchmarks/swebench.yaml \
  -c server_bundle/configs/swebench_e2b_vllm_override.yaml
```

Run one instance first for smoke testing:

```bash
mini-extra swebench-single \
  --subset verified \
  --split test \
  -i astropy__astropy-7166 \
  -o ./runs/astropy__astropy-7166.traj.json \
  -c src/minisweagent/config/benchmarks/swebench.yaml \
  -c server_bundle/configs/swebench_e2b_vllm_override.yaml \
  -y \
  --exit-immediately
```

## Output locations

You can choose the output paths explicitly with `-o`.

- `mini-extra swebench-prebuild-e2b -o ./swebench_e2b_templates_verified_test.json`
- `mini-extra swebench -o ./runs/swebench_verified_e2b_vllm`
- `mini-extra swebench-single -o ./runs/astropy__astropy-7166.traj.json`

The batch output directory contains:

- `preds.json`
- `minisweagent.log`
- one subdirectory per instance, each with `<instance_id>.traj.json`

If you omit `-o` for `swebench-prebuild-e2b`, the summary defaults to the current directory as:

```bash
./swebench_e2b_templates_<subset>_<split>.json
```

## How to maximize the chance it works on the server

- Do not copy the macOS `.venv` or conda directory directly
- Rebuild the Python environment on the Linux server from `uv.lock`
- Use a separate conda env for vLLM and for mini-swe-agent
- Use Python 3.12 on the orchestration side
- Run `bash server_bundle/verify_mini_env.sh` before the first benchmark run
- Run one `swebench-single` instance before launching the full batch
- For E2B runs, each instance now explicitly calls `sandbox.kill()` during cleanup instead of
  relying only on Python object destruction
