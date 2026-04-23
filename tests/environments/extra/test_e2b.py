from unittest.mock import MagicMock, patch

import pytest

from minisweagent.environments.extra.e2b import (
    E2BEnvironment,
    E2BEnvironmentConfig,
    _get_sandbox_class,
)
from minisweagent.exceptions import Submitted


def _make_env(**kwargs) -> E2BEnvironment:
    mock_sandbox = MagicMock()

    with patch("minisweagent.environments.extra.e2b._get_sandbox_class") as mock_get_sandbox:
        mock_get_sandbox.return_value.create.return_value = mock_sandbox
        env = E2BEnvironment(template="test-template", **kwargs)

    env.sandbox = mock_sandbox
    return env


def _emit_output(env: E2BEnvironment, stdout: str = "", stderr: str = ""):
    def _run(cmd, **kwargs):
        if kwargs.get("on_stdout") is not None and stdout:
            kwargs["on_stdout"](stdout)
        if kwargs.get("on_stderr") is not None and stderr:
            kwargs["on_stderr"](stderr)
        result = MagicMock()
        result.stdout = stdout
        result.stderr = stderr
        return result

    env.sandbox.commands.run.side_effect = _run


def test_e2b_environment_create_uses_expected_args():
    with patch("minisweagent.environments.extra.e2b._get_sandbox_class") as mock_get_sandbox:
        env = E2BEnvironment(
            template="template-id",
            api_key="test-api-key",
            sandbox_timeout=900,
            metadata={"repo": "mini"},
            env={"A": "1"},
            secure=False,
            allow_internet_access=False,
            request_timeout=12.5,
        )

    mock_get_sandbox.return_value.create.assert_called_once_with(
        template="template-id",
        api_key="test-api-key",
        timeout=900,
        metadata={"repo": "mini"},
        envs={"A": "1"},
        secure=False,
        allow_internet_access=False,
        request_timeout=12.5,
    )
    env.cleanup()


def test_e2b_environment_serialize():
    env = _make_env()
    result = env.serialize()

    assert "info" in result
    assert "config" in result["info"]
    assert "environment" in result["info"]["config"]
    assert "environment_type" in result["info"]["config"]
    assert result["info"]["config"]["environment"]["template"] == "test-template"
    assert "E2BEnvironment" in result["info"]["config"]["environment_type"]


def test_e2b_environment_execute_accepts_dict_action():
    env = _make_env()
    _emit_output(env, stdout="hello world\n\n__MSWEA_E2B_EXIT_CODE__=0\n")

    result = env.execute({"command": "echo hello world"})

    assert result["output"] == "hello world\n"
    assert result["returncode"] == 0
    assert result["exception_info"] == ""


def test_e2b_environment_execute_combines_stdout_and_stderr():
    env = _make_env()
    _emit_output(env, stdout="stdout\n\n__MSWEA_E2B_EXIT_CODE__=0\n", stderr="stderr\n")

    result = env.execute({"command": "cmd"})

    assert result["output"] == "stdout\nstderr\n"


def test_e2b_environment_execute_recovers_nonzero_exit_code():
    env = _make_env()
    _emit_output(env, stdout="\n__MSWEA_E2B_EXIT_CODE__=42\n", stderr="boom\n")

    result = env.execute({"command": "exit 42"})

    assert result["returncode"] == 42
    assert result["output"] == "boom\n"
    assert result["exception_info"] == ""


def test_e2b_environment_execute_passes_expected_run_args():
    env = _make_env(
        api_key="test-api-key",
        cwd="/workspace",
        timeout=99,
        user="sandbox",
        request_timeout=12.5,
        env={"CONFIG_VAR": "from_config"},
        forward_env=["HOST_VAR"],
    )
    _emit_output(env, stdout="\n__MSWEA_E2B_EXIT_CODE__=0\n")

    with patch.dict("os.environ", {"HOST_VAR": "from_host"}):
        env.execute({"command": "pwd"})

    env.sandbox.commands.run.assert_called_once()
    call_kwargs = env.sandbox.commands.run.call_args.kwargs
    assert call_kwargs["cwd"] == "/workspace"
    assert call_kwargs["timeout"] == 99
    assert call_kwargs["request_timeout"] == 12.5
    assert call_kwargs["user"] == "sandbox"
    assert call_kwargs["envs"] == {"HOST_VAR": "from_host", "CONFIG_VAR": "from_config"}
    assert "bash -lc" in env.sandbox.commands.run.call_args.args[0]


def test_e2b_environment_execute_overrides_cwd_parameter():
    env = _make_env(cwd="/workspace")
    _emit_output(env, stdout="\n__MSWEA_E2B_EXIT_CODE__=0\n")

    env.execute({"command": "pwd"}, cwd="/tmp")

    assert env.sandbox.commands.run.call_args.kwargs["cwd"] == "/tmp"


def test_e2b_environment_execute_missing_forward_env_passes_none():
    env = _make_env(forward_env=["MISSING"])
    _emit_output(env, stdout="\n__MSWEA_E2B_EXIT_CODE__=0\n")

    env.execute({"command": "echo test"})

    assert "envs" not in env.sandbox.commands.run.call_args.kwargs


def test_e2b_environment_execute_config_env_overrides_forward_env():
    env = _make_env(env={"CONFLICT": "from_config"}, forward_env=["CONFLICT"])
    _emit_output(env, stdout="\n__MSWEA_E2B_EXIT_CODE__=0\n")

    with patch.dict("os.environ", {"CONFLICT": "from_host"}):
        env.execute({"command": "echo $CONFLICT"})

    assert env.sandbox.commands.run.call_args.kwargs["envs"]["CONFLICT"] == "from_config"


def test_e2b_environment_execute_returns_structured_error_on_exception():
    env = _make_env()

    def _run(cmd, **kwargs):
        if kwargs.get("on_stdout") is not None:
            kwargs["on_stdout"]("partial stdout\n")
        if kwargs.get("on_stderr") is not None:
            kwargs["on_stderr"]("partial stderr\n")
        raise RuntimeError("connection lost")

    env.sandbox.commands.run.side_effect = _run

    result = env.execute({"command": "echo hello"})

    assert result["returncode"] == -1
    assert result["output"] == "partial stdout\npartial stderr\n"
    assert "connection lost" in result["exception_info"]
    assert result["extra"]["exception_type"] == "RuntimeError"


def test_e2b_environment_execute_returns_structured_error_when_sentinel_is_missing():
    env = _make_env()
    _emit_output(env, stdout="hello world\n")

    result = env.execute({"command": "echo hello world"})

    assert result["returncode"] == -1
    assert result["output"] == "hello world\n"
    assert "exit code sentinel" in result["exception_info"]


def test_e2b_environment_execute_raises_submitted():
    env = _make_env()
    _emit_output(env, stdout="COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\npatch\n\n__MSWEA_E2B_EXIT_CODE__=0\n")

    with pytest.raises(Submitted) as exc_info:
        env.execute({"command": "submit"})

    msg = exc_info.value.messages[0]
    assert msg["extra"]["exit_status"] == "Submitted"
    assert msg["extra"]["submission"] == "patch\n"


def test_e2b_environment_execute_ignores_submit_marker_on_nonzero_returncode():
    env = _make_env()
    _emit_output(env, stdout="COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT\n\n__MSWEA_E2B_EXIT_CODE__=1\n")

    result = env.execute({"command": "false"})

    assert result["returncode"] == 1


def test_e2b_environment_get_template_vars_includes_sandbox_id():
    env = _make_env()
    env.sandbox.sandbox_id = "sbx_123"

    result = env.get_template_vars(extra="value")

    assert result["template"] == "test-template"
    assert result["sandbox_id"] == "sbx_123"
    assert result["extra"] == "value"


def test_e2b_environment_cleanup_kills_sandbox():
    env = _make_env(api_key="test-api-key", request_timeout=3.5)
    sandbox = env.sandbox

    env.cleanup()

    sandbox.kill.assert_called_once_with(api_key="test-api-key", request_timeout=3.5)


def test_e2b_environment_cleanup_is_idempotent():
    env = _make_env(api_key="test-api-key")
    sandbox = env.sandbox

    env.cleanup()
    env.cleanup()

    sandbox.kill.assert_called_once_with(api_key="test-api-key")


def test_e2b_environment_import_error_message_is_helpful():
    original_import = __import__

    def _import(name, *args, **kwargs):
        if name == "e2b":
            raise ImportError("missing e2b")
        return original_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=_import):
        with pytest.raises(ImportError, match="mini-swe-agent\\[e2b\\]"):
            _get_sandbox_class()


def test_e2b_environment_config_defaults():
    config = E2BEnvironmentConfig(template="test-template")

    assert config.api_key is None
    assert config.cwd == ""
    assert config.env == {}
    assert config.forward_env == []
    assert config.timeout == 30
    assert config.sandbox_timeout == 300
    assert config.metadata == {}
    assert config.secure is True
    assert config.allow_internet_access is True
    assert config.user is None
    assert config.request_timeout is None
    assert config.interpreter == ["bash", "-lc"]
