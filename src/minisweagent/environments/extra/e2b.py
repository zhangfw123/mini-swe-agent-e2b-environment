import logging
import os
import platform
import re
import shlex
from typing import Any

from pydantic import BaseModel

from minisweagent.exceptions import Submitted
from minisweagent.utils.serialize import recursive_merge

_EXIT_SENTINEL = "__MSWEA_E2B_EXIT_CODE__="


class E2BEnvironmentConfig(BaseModel):
    template: str
    api_key: str | None = None
    """E2B API key. If omitted, falls back to the E2B_API_KEY environment variable."""
    cwd: str = ""
    """Working directory in which to execute commands."""
    env: dict[str, str] = {}
    """Environment variables to set in the sandbox."""
    forward_env: list[str] = []
    """Environment variables to forward to the sandbox.
    Variables are only forwarded if they are set in the host environment.
    In case of conflict with `env`, the `env` variables take precedence.
    """
    timeout: int = 30
    """Timeout for executing commands in the sandbox."""
    sandbox_timeout: int = 300
    """Timeout for keeping the sandbox alive."""
    metadata: dict[str, str] = {}
    """Metadata to attach to the sandbox."""
    secure: bool = True
    """Whether the sandbox should require an access token."""
    allow_internet_access: bool = True
    """Whether the sandbox can access the internet."""
    user: str | None = None
    """User to run commands as inside the sandbox."""
    request_timeout: float | None = None
    """Timeout for control plane requests in seconds."""
    interpreter: list[str] = ["bash", "-lc"]
    """Interpreter to use to execute commands inside the sandbox."""


def _get_sandbox_class():
    try:
        from e2b import Sandbox
    except ImportError as e:
        msg = "E2B support requires the optional dependency `mini-swe-agent[e2b]`."
        raise ImportError(msg) from e
    return Sandbox


class E2BEnvironment:
    def __init__(
        self,
        *,
        config_class: type = E2BEnvironmentConfig,
        logger: logging.Logger | None = None,
        **kwargs,
    ):
        """This class executes bash commands in an E2B sandbox."""
        self.logger = logger or logging.getLogger("minisweagent.environment")
        self.config = config_class(**kwargs)
        self.sandbox = self._create_sandbox()

    def _create_sandbox(self):
        sandbox_kwargs: dict[str, Any] = {}
        if self.config.api_key is not None:
            sandbox_kwargs["api_key"] = self.config.api_key
        if self.config.request_timeout is not None:
            sandbox_kwargs["request_timeout"] = self.config.request_timeout

        Sandbox = _get_sandbox_class()
        return Sandbox.create(
            template=self.config.template,
            timeout=self.config.sandbox_timeout,
            metadata=self.config.metadata or None,
            envs=self.config.env or None,
            secure=self.config.secure,
            allow_internet_access=self.config.allow_internet_access,
            **sandbox_kwargs,
        )

    def _get_command_env(self) -> dict[str, str] | None:
        env = {key: value for key in self.config.forward_env if (value := os.getenv(key)) is not None}
        env.update(self.config.env)
        return env or None

    def _wrap_command(self, command: str) -> str:
        interpreter_command = shlex.join([*self.config.interpreter, command])
        outer_script = "\n".join(
            [
                interpreter_command,
                "__mswea_rc=$?",
                f"printf '\\n{_EXIT_SENTINEL}%s\\n' \"$__mswea_rc\"",
                "exit 0",
            ]
        )
        return shlex.join(["bash", "-lc", outer_script])

    def _split_output_and_returncode(self, stdout: str) -> tuple[str, int]:
        match = re.search(rf"(?:^|\n){re.escape(_EXIT_SENTINEL)}(?P<code>\d+)\n?\Z", stdout)
        if match is None:
            raise RuntimeError("E2B command output did not contain an exit code sentinel.")
        command_stdout = stdout[: match.start()]
        returncode = int(match.group("code"))
        return command_stdout, returncode

    def execute(self, action: dict, cwd: str = "", *, timeout: int | None = None) -> dict[str, Any]:
        """Execute a command in the E2B sandbox and return the result as a dict."""
        command = action.get("command", "")
        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        wrapped_command = self._wrap_command(command)

        try:
            run_kwargs = {
                "timeout": timeout or self.config.timeout,
                "on_stdout": stdout_chunks.append,
                "on_stderr": stderr_chunks.append,
            }
            if (env := self._get_command_env()) is not None:
                run_kwargs["envs"] = env
            if (user := self.config.user) is not None:
                run_kwargs["user"] = user
            if (workdir := cwd or self.config.cwd) != "":
                run_kwargs["cwd"] = workdir
            if self.config.request_timeout is not None:
                run_kwargs["request_timeout"] = self.config.request_timeout

            result = self.sandbox.commands.run(
                wrapped_command,
                **run_kwargs,
            )
            if not stdout_chunks and (stdout := getattr(result, "stdout", None)):
                stdout_chunks.append(stdout)
            if not stderr_chunks and (stderr := getattr(result, "stderr", None)):
                stderr_chunks.append(stderr)
            clean_stdout, returncode = self._split_output_and_returncode("".join(stdout_chunks))
            output = {
                "output": clean_stdout + "".join(stderr_chunks),
                "returncode": returncode,
                "exception_info": "",
            }
        except Exception as e:
            raw_output = "".join(stdout_chunks) + "".join(stderr_chunks)
            output = {
                "output": raw_output,
                "returncode": -1,
                "exception_info": f"An error occurred while executing the command: {e}",
                "extra": {"exception_type": type(e).__name__, "exception": str(e)},
            }
        self._check_finished(output)
        return output

    def _check_finished(self, output: dict):
        """Raises Submitted if the output indicates task completion."""
        lines = output.get("output", "").lstrip().splitlines(keepends=True)
        if lines and lines[0].strip() == "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT" and output["returncode"] == 0:
            submission = "".join(lines[1:])
            raise Submitted(
                {
                    "role": "exit",
                    "content": submission,
                    "extra": {"exit_status": "Submitted", "submission": submission},
                }
            )

    def cleanup(self):
        sandbox = getattr(self, "sandbox", None)
        if sandbox is None:
            return
        self.sandbox = None
        try:
            kill_kwargs: dict[str, Any] = {}
            if self.config.api_key is not None:
                kill_kwargs["api_key"] = self.config.api_key
            if self.config.request_timeout is not None:
                kill_kwargs["request_timeout"] = self.config.request_timeout
            if not kill_kwargs:
                sandbox.kill()
            else:
                sandbox.kill(**kill_kwargs)
        except Exception:
            pass

    def __del__(self):
        """Cleanup sandbox when object is destroyed."""
        self.cleanup()

    def get_template_vars(self, **kwargs) -> dict[str, Any]:
        return recursive_merge(
            self.config.model_dump(),
            platform.uname()._asdict(),
            {"sandbox_id": getattr(self.sandbox, "sandbox_id", "")},
            kwargs,
        )

    def serialize(self) -> dict:
        return {
            "info": {
                "config": {
                    "environment": self.config.model_dump(mode="json"),
                    "environment_type": f"{self.__class__.__module__}.{self.__class__.__name__}",
                }
            }
        }
