# E2B

!!! note "E2B Environment class"

    - [Read on GitHub](https://github.com/swe-agent/mini-swe-agent/blob/main/src/minisweagent/environments/extra/e2b.py)
    - Requires an [E2B](https://e2b.dev) account, API key, and an existing template

    ??? note "Full source code"

        ```python
        --8<-- "src/minisweagent/environments/extra/e2b.py"
        ```

::: minisweagent.environments.extra.e2b

## Setup

1. Install the optional dependencies:
   ```bash
   pip install "mini-swe-agent[e2b]"
   ```

2. Authenticate with E2B:
   ```bash
   export E2B_API_KEY="your-e2b-api-key"
   ```

3. Make sure your E2B template already contains the repository, dependencies, and bash.

## Local vs Remote Runtime

When you use the E2B backend, there are two different runtimes involved:

- The [bold green]local launcher[/bold green] runs on your machine. This is where `mini`, `mini-extra`,
  dataset loading, model requests, and E2B API calls happen.
- The [bold green]remote sandbox[/bold green] runs inside E2B. This is where the shell commands proposed by
  the agent are actually executed.

For local use, it is recommended to run from the repository virtual environment:

```bash
cd /path/to/mini-swe-agent
source .venv/bin/activate
```

Or, without activating the shell environment:

```bash
.venv/bin/python -m minisweagent.run.utilities.mini_extra --help
```

## Usage

Run `mini` against an existing template:
```bash
mini \
  --environment-class e2b \
  -c mini.yaml \
  -c environment.template=my-template \
  -c environment.cwd=/testbed
```

For swe-bench style templates, it is recommended to set `environment.cwd` to `/testbed` explicitly.

When used from the SWE-bench runners, the E2B sandbox is reused for the whole instance and then
explicitly killed during runner cleanup.

{% include-markdown "../../_footer.md" %}
