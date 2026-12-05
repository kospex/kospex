"""kweb and run_fastapi.py check the auth settings, and generate any passphrase,
in the parent process before uvicorn starts.

Design: changes/202612-kweb-single-user-auth.md, "Startup"
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

import pytest
import uvicorn

import kweb2
from kospex import web_auth
from kospex.habitat_config import HabitatConfig

RUN_FASTAPI = Path(__file__).resolve().parents[1] / "run_fastapi.py"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway KOSPEX_HOME with no auth settings; os.environ restored after."""
    saved = dict(os.environ)
    for name in (web_auth.PASSPHRASE_VAR, web_auth.API_TOKEN_VAR, web_auth.HANDOVER_VAR,
                 "KOSPEX_CONFIG", "KOSPEX_DB", "KOSPEX_LOGS", "DOCKER_CONTAINER"):
        os.environ.pop(name, None)
    os.environ["KOSPEX_HOME"] = str(tmp_path)
    HabitatConfig.reset_instance()
    yield tmp_path
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def server(monkeypatch):
    """Stands in for uvicorn.run, recording what it was started with."""
    started = []

    def run(app, **kwargs):
        print("SERVER STARTED")
        started.append((app, os.environ.get(web_auth.HANDOVER_VAR)))

    monkeypatch.setattr(uvicorn, "run", run)
    return started


def run_kweb(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["kweb", *args])
    kweb2.main()


def run_fastapi(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["run_fastapi.py", *args])
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("run_fastapi", RUN_FASTAPI)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main()


def write_private(path, text):
    path.write_text(text)
    path.chmod(0o600)
    return path


def printed_passphrase(out):
    return re.search(r"For this run only:\n    (\S+)\n", out).group(1)


def test_main_prints_the_passphrase_before_the_server_line(home, server, capsys, monkeypatch):
    run_kweb(monkeypatch)
    out = capsys.readouterr().out
    assert out.index("No passphrase configured") < out.index("Starting Kospex web server")
    assert str(home / "kospex.auth.env") in out


def test_main_hands_it_to_the_child(home, server, capsys, monkeypatch):
    run_kweb(monkeypatch, "--debug")
    out = capsys.readouterr().out
    assert server == [("kweb2:app", printed_passphrase(out))]
    assert out.count("No passphrase configured") == 1


def test_main_does_not_print_a_configured_passphrase(home, server, capsys, monkeypatch):
    write_private(home / "kospex.auth.env", "KOSPEX_WEB_PASSPHRASE=configured-secret\n")
    run_kweb(monkeypatch)
    captured = capsys.readouterr()
    assert "configured-secret" not in captured.out + captured.err
    assert "No passphrase configured" not in captured.out
    assert server == [("kweb2:app", None)]


@pytest.mark.parametrize("entry_point", [run_kweb, run_fastapi])
def test_exits_with_one_line_on_bad_config(entry_point, home, server, capsys, monkeypatch):
    path = write_private(home / "kospex.auth.env", "KOSPEX_WEB_PASSPHRASE=short\n")
    with pytest.raises(SystemExit) as exit_info:
        entry_point(monkeypatch)
    message = exit_info.value.code
    assert message.startswith("Error: ")
    assert str(path) in message
    assert "\n" not in message
    assert server == []
    assert "Starting Kospex web server" not in capsys.readouterr().out


@pytest.mark.parametrize("args", [(), ("--no-reload",)])
def test_run_fastapi_does_the_same(args, home, server, capsys, monkeypatch):
    run_fastapi(monkeypatch, *args)
    out = capsys.readouterr().out
    assert out.index("No passphrase configured") < out.index("SERVER STARTED")
    assert server == [("src.kweb2:app", printed_passphrase(out))]
    # The file the message points to is there to edit.
    assert (home / "kospex.auth.env").is_file()


def test_run_fastapi_sees_a_passphrase_in_kospex_env(home, server, capsys, monkeypatch):
    # The app loads kospex.env into its environment, so the parent must too, or
    # it prints a passphrase the app then ignores.
    (home / "kospex.env").write_text("KOSPEX_WEB_PASSPHRASE=from-kospex-env\n")
    run_fastapi(monkeypatch)
    assert "No passphrase configured" not in capsys.readouterr().out
    assert server == [("src.kweb2:app", None)]


@pytest.fixture
def every_log_record():
    """Every record any logger emits, at any level, for the test's duration."""
    import logging

    records = []

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    handler = Keep(level=logging.DEBUG)
    loggers = [logging.getLogger()] + [
        logger for logger in logging.Logger.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)]
    saved = [(logger, logger.level) for logger in loggers]
    for logger in loggers:
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
    yield records
    for logger, level in saved:
        logger.removeHandler(handler)
        logger.setLevel(level)


@pytest.mark.parametrize("source", ["file", "environment"])
def test_api_token_is_never_printed_or_logged_at_startup(
        source, home, server, capsys, monkeypatch, every_log_record):
    import asyncio

    token = "api-token-never-print-" + "z" * 20
    if source == "file":
        write_private(home / "kospex.auth.env", f"KOSPEX_API_TOKEN={token}\n")
    else:
        monkeypatch.setenv("KOSPEX_API_TOKEN", token)

    # The parent process, then the app's own startup in the server process.
    run_kweb(monkeypatch, "--debug")
    web_auth.set_state(None)
    monkeypatch.setattr(kweb2, "external_auth", lambda: False)

    async def start_app():
        async with kweb2.lifespan(kweb2.app):
            pass

    try:
        asyncio.run(start_app())
        assert web_auth.get_state().settings.api_token == token
    finally:
        web_auth.set_state(None)

    captured = capsys.readouterr()
    logged = "\n".join(every_log_record)
    log_files = "".join(path.read_text(errors="replace")
                        for path in home.rglob("*.log"))
    leaked = [name for name, text in (("stdout", captured.out), ("stderr", captured.err),
                                      ("log records", logged), ("log files", log_files))
              if token in text]
    assert leaked == []
    # The startup did print: a generated passphrase, since none is configured.
    assert "No passphrase configured" in captured.out
