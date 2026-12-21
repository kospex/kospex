"""`kospex sca -out`: an existing file is only replaced with -overwrite, and
only once the new output is complete."""
import json

import pytest
from click.testing import CliRunner

import kospex_cli
from kospex_dependencies import KospexDependencies
from test_dependabot_enrich import StubDeps, _alert
from test_sca_output_and_save import PACKAGE_JSON, _stub_depsdev

OLD = "previous result\n"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("KOSPEX_DEPS_ENRICH", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(kospex_cli, "warn_if_behind", lambda *a, **kw: 0)


def _sca(monkeypatch, deps, *args):
    monkeypatch.setattr(kospex_cli.kospex, "dependencies", deps)
    return CliRunner().invoke(kospex_cli.cli, ["sca", *args])


@pytest.fixture(params=["file", "dependabot"])
def mode(request, monkeypatch, tmp_path):
    """(run(out, *extra), input path) for each way sca writes -out."""
    if request.param == "file":
        src = tmp_path / "package.json"
        src.write_text(PACKAGE_JSON)
        deps = _stub_depsdev(KospexDependencies())
        args = [str(src)]
    else:
        src = tmp_path / "alerts.jsonl"
        src.write_text(json.dumps(_alert()) + "\n")
        deps = StubDeps()
        args = ["-dependabot", str(src)]

    def run(out, *extra):
        return _sca(monkeypatch, deps, *args, "-out", str(out), *extra)
    return run, src


def test_existing_out_is_refused_before_anything_runs(mode, tmp_path):
    run, _ = mode
    out = tmp_path / "out.txt"
    out.write_text(OLD)
    result = run(out)
    assert result.exit_code == 2, result.output
    assert "already exists. Add -overwrite" in result.output
    assert out.read_text() == OLD


def test_overwrite_replaces_the_file_and_keeps_its_mode(mode, tmp_path):
    run, _ = mode
    out = tmp_path / "out.txt"
    out.write_text(OLD)
    out.chmod(0o640)
    result = run(out, "-overwrite")
    assert result.exit_code == 0, result.output
    assert out.read_text() != OLD
    assert out.stat().st_mode & 0o777 == 0o640
    assert not list(tmp_path.glob("*.tmp"))


def test_overwrite_through_a_symlink_writes_the_target(mode, tmp_path):
    run, _ = mode
    target = tmp_path / "target.txt"
    target.write_text(OLD)
    link = tmp_path / "link.txt"
    link.symlink_to(target)
    result = run(link, "-overwrite")
    assert result.exit_code == 0, result.output
    assert link.is_symlink()
    assert target.read_text() != OLD


def test_out_equal_to_the_input_is_refused_even_with_overwrite(mode):
    run, src = mode
    before = src.read_text()
    result = run(src, "-overwrite")
    assert result.exit_code == 1, result.output
    assert "differ" in result.stderr
    assert src.read_text() == before


def test_device_out_needs_no_overwrite(mode):
    run, _ = mode
    result = run("/dev/null")
    assert result.exit_code == 0, result.output


def test_missing_out_directory_names_out(mode, tmp_path):
    run, _ = mode
    out = tmp_path / "nodir" / "out.txt"
    result = run(out)
    assert result.exit_code == 1, result.output
    assert str(out) in result.stderr
    assert ".tmp" not in result.stderr


def test_overwrite_without_out_is_a_usage_error(monkeypatch, tmp_path):
    src = tmp_path / "package.json"
    src.write_text(PACKAGE_JSON)
    result = _sca(monkeypatch, KospexDependencies(), str(src), "-overwrite")
    assert result.exit_code == 2
    assert "-overwrite only applies to -out" in result.output


def test_failed_run_with_overwrite_keeps_the_old_file(monkeypatch, tmp_path):
    src = tmp_path / "alerts.jsonl"
    src.write_text(json.dumps(_alert()) + "\n{not json\n")
    out = tmp_path / "out.jsonl"
    out.write_text(OLD)
    result = _sca(monkeypatch, StubDeps(), "-dependabot", str(src), "-out", str(out),
                  "-overwrite")
    assert result.exit_code == 1
    assert out.read_text() == OLD
    assert not list(tmp_path.glob("*.tmp"))
